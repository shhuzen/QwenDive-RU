"""Local feedback is a separate, bounded store of categories, never transcripts.

No model calls, episode lookups, free-form metadata or network access.  The last
two intent hints and last batch are temporal clues, not proof of task identity.
"""
from __future__ import annotations

import re
import sqlite3
import threading
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if __package__:
    from .i18n import tr
    from .stop_intent import is_stop_intent
else:
    from i18n import tr
    from stop_intent import is_stop_intent

MAX_EVENTS = 200
KEEP_DAYS = 30
CONTEXT_SECONDS = 90

REASONS = {
    "pure": "口头不满", "mixed": "不满或纠正", "repeat": "同类操作连续失败",
    "unverified": "结果未确认", "manual": "手动标记", "target": "操作对象有误", "lost": "没有接上上文",
    "input": "输入或点击有误", "speech": "语音理解有误", "slow": "响应太慢",
}
TASKS = {
    "launch": "启动应用", "search": "搜索", "input": "输入", "click": "选择目标",
    "navigate": "切换或滚动", "qa": "提问", "other": "其他请求", "": "未知",
}
ACTIONS = {
    "launch": "启动", "focus": "切换焦点", "click": "点击", "pointer": "鼠标操作",
    "type": "文本输入", "key": "按键", "scroll": "滚动", "background": "后台任务",
    "shortcut": "快捷操作", "other": "其他操作", "": "暂无",
}
RESULTS = {
    "ok": "执行器未报错", "failed": "执行失败", "not_found": "未找到目标",
    "ambiguous": "候选需要确认", "timeout": "执行超时", "interrupted": "已中断",
    "unverified": "结果未确认", "unavailable": "本机目录不可用", "blocked": "已拦截", "": "暂无",
}

# Only consume whole, unambiguous complaints. Never swallow an attached
# instruction, stop, negative approval or corrective utterance.
_VOCATIVE = re.compile(
    r"^(?:hey\s+|эй\s*,?\s+)?(?:qwendive|skydive|千跃|问跃|天问|小云|助手|"
    r"квендайв|кьюэндайв|квен\s*дайв|скайдайв|скай\s*дайв|ассистент|помощник)[\s,，。:：]*",
    re.I,
)
_COMPLAINT = re.compile(
    r"(?:(?:你(?:这个?)?|这个?|这款)?(?:助手|软件|程序)?(?:真是|真的|实在|也)?"
    r"(?:(?:太|好|真|怎么这么|怎么那么)[笨傻差慢]|(?:啥|什么)(?:也|都)不会|"
    r"一点用都没有|(?:根本|太)?不好[用使]|根本没用|太难用|真没用)(?:了|啊|呀|吧|啦|呢|哎)*)"
    r"|(?:(?:you(?:'re| are) |that's |that is )?(?:so |too |really )?(?:stupid|useless|dumb)"
    r"|that (?:didn't|did not|doesn't) work)\b"
    r"|(?:(?:ты|вы)\s+)?(?:(?:совсем|вообще|опять|снова|очень|такой|такая|такое|просто|реально|такая\s+уж)\s+)*"
    r"(?:бесполезн\w*|глуп\w*|туп(?:ой|ая|ое|ишь|ите)|тупиц\w*|тупиш\w*|дебил\w*|идиот\w*|тормоз\w*|медленн\w*|"
    r"крив\w*|ужасн\w*|отвратительн\w*|никуда\s+не\s+год\w*|"
    r"ничего\s+не\s+(?:умеешь|понимаешь|работает|получается|выходит)|"
    r"не\s+(?:работает|помогает|справляешься|понимаешь|слышишь|слушаешь|видишь)|"
    r"плохо\s+(?:работает|справляешься|сделал|сделала|выполнил|выполнила)|"
    r"не\s+выполнил|не\s+выполнила|не\s+сделал|не\s+сделала|"
    r"(?:это\s+)?(?:фигня|ерунда|бред|чушь|лажа|отстой|кошмар|ужас|капец|жесть|бесполезно\s+вс[её])|"
    r"(?:ты\s+)?(?:просто\s+)?(?:ломаешь|сломал|сломала|испортил|испортила)\s+вс[её])",
    re.I,
)
_CORRECTION = re.compile(
    r"^(?:(?:你|刚才|刚刚|又|还是|一直|都|根本|这次|完全)*"
    r"(?:(?:打开|输入|选择|操作|[按点输选搜找开做答])错了?|"
    r"没(?:打开|输入|[按点输选搜找开做答])(?:对|到|中)|没弄对|没成功)|"
    r"(?:you )?(?:clicked|opened|selected|pressed|typed) (?:the )?wrong\b|"
    r"(?:(?:ты|вы|оно|это|опять|снова|всё|все|сейчас|тут|там|совсем|совершенно|абсолютно)\s+){0,3}"
    r"(?:неправильно|неверно|не\s+так|не\s+туда|не\s+тот|не\s+та|не\s+то|не\s+там|не\s+там\s+нажал\w*|"
    r"ошиб(?:ся|лась|лись)|ошибк\w*|косяк\w*|промах\w*|мимо|"
    r"не\s+(?:работает|сработало|получилось|удалось|вышло|запустилось|открылось|нажалось))"
    r"(?=\s|$|[,.!?;:，。])|"
    r"(?:ты|вы)\s+(?:нажал\w*|кликнул\w*|открыл\w*|выбрал\w*|написал\w*|ввёл|ввел\w*)\s+не\s+т[оуае]\b)", re.I,
)
_FOLLOW_UP = re.compile(
    r"^[，,、。.!！?？;；\s]|^(?:请|重新|再|帮我|给我|应该|我要|换|不是|别|停|取消|你|"
    r"点|按|打开|启动|搜|输入|在|要|去|我说|不用|不要|左边|右边|没|刚才|刚刚|先|不对|"
    r"пожалуйста|давай(?:те)?|переделай|исправь|попробуй|повтори|заново|сначала|снова|опять|"
    r"открой|закрой|запусти|нажми|кликни|введи|напиши|найди|поищи|выбери|перейди|переключи|"
    r"скопируй|вставь|удали|покажи|отправь|переведи|сделай|надо|нужно|лучше|вот|это|ты|вы|"
    r"я|мы|мне|нам|вместо|нет|не\b|а\b|стоп|отмена|отмени|отменить|хватит|подожди|"
    r"слева|справа|сверху|снизу|выше|ниже|туда|сюда|там|тут)", re.I,
)
_SEPARATORS = " \t\r\n。！？!?,，.；;、"
_REFERENCE = re.compile(
    r"^(?:这(?:句话|几个字|个词|个说法|首歌|句歌词)|谁唱的|的意思|是什么意思|怎么说|怎么翻译|"
    r"(?:请你?|帮我)?(?:解释|翻译|输入|写下|搜索|读出)(?:一下)?(?:这句话|这几个字|这个词))"
    r"|(?:这句话|这几个字|这个词)(?:是什么|什么意思|怎么读|怎么说|怎么翻译)|"
    r"(?:что\s+(?:это\s+)?значит|что\s+это\s+такое|как\s+(?:это\s+)?(?:перевести|сказать|пишется|читается)|"
    r"в\s+смысле|переведи\s+(?:это|слово|фразу|предложение)|объясни\s+(?:это|слово|фразу))", re.I,
)
# A pause is often missing in speech recognition. Only peel off a complaint
# before an explicit request or stop. A bare reply like “确认执行” must never
# become a standalone voice approval, and a correction needs its original text.
_REQUEST = re.compile(
    r"^(?:(?:请你?|麻烦你?|重新|再|先|帮我|给我)\s*){0,3}"
    r"(?:打开|启动|搜索|搜一下|查找|点击|点一下|按一下|切换到|输入|选择)\s*(?!了|过|的是)\S|"
    r"^(?:(?:пожалуйста|давай|снова|опять|заново|сначала|быстро|сейчас|мне|нам)\s+){0,3}"
    r"(?:открой|закрой|запусти|найди|поищи|нажми|кликни|введи|напиши|выбери|перейди|переключи|"
    r"скопируй|вставь|удали|покажи|отправь|переведи|исправь|переделай|повтори|попробуй|сделай)\b", re.I,
)
_OUTPUT = re.compile(
    r"^(?:你|助手)(?:(?:刚刚|刚才|上一[个条次]|上次|这次|之前|刚)?(?:给(?:我)?|生成|提供|做|输出|返回)?的?)"
    r"(?:结果|操作|回复|回答|答复|解释|答案|建议|方案|输出)[，,\s]*|"
    r"^(?:твой|твоя|твоё|твое|ваш|ваша|ваше)?\s*(?:результат|ответ|объяснение|решение|действи[ея]|вывод|ответ\s+на)\b[,\s]*",
    re.I,
)
_DESCRIPTIVE = re.compile(
    r"(?:都不会|都不行|没成功|没反应|失败了?|还是不行|不对|错了|这句话|这个词|之前|的时候|[吗呢么])$|"
    r"(?:не\s+работает|не\s+сработало|не\s+получилось|не\s+удалось|не\s+вышло|не\s+правильно|не\s+так|"
    r"не\s+то|не\s+верно|ошиб(?:ся|лась|лись)|опять|снова|до\s+сих\s+пор|вс[её]\s+ещ[её]|как\s+раньше)$", re.I,
)


def _split_feedback(text: str) -> tuple[str, str]:
    # Anchor at the start, so complaints *inside* a query or dictation are data.
    phrase = _VOCATIVE.sub("", text.strip())
    # Evaluate criticism of this assistant's output, without matching arbitrary quoted material.
    without_target = _OUTPUT.sub("", phrase, count=1)
    complaint = _COMPLAINT.match(without_target)
    if complaint:
        phrase = without_target
    match = complaint or _CORRECTION.match(phrase)
    if match is None:
        return "", text
    suffix = phrase[match.end():]
    rest = suffix.strip(_SEPARATORS)
    if not rest:
        return ("pure" if complaint else "mixed"), text
    if not _FOLLOW_UP.match(suffix) or _REFERENCE.search(rest):
        return "", text
    request = _REQUEST.match(rest) and not _DESCRIPTIVE.search(rest) and not phrase.endswith(("？", "?"))
    if is_stop_intent(rest) or (complaint and request):
        return "mixed", suffix.lstrip(_SEPARATORS)
    return "mixed", text


def feedback_signal(text: str) -> str:
    """Return 'pure', 'mixed' or ''. Search/dictation content is not scanned."""
    return _split_feedback(text)[0]


def command_after_feedback(text: str) -> str:
    """Return an explicit follow-up, preserving ambiguous and corrective wording."""
    return _split_feedback(text)[1]


def _task(text: str) -> str:
    for category, pattern in (
        ("search", r"搜|查找|search|find"),
        ("launch", r"打开|启动|运行|open|launch"),
        ("input", r"输入|填写|粘贴|键入|type|paste"),
        ("click", r"点击|点一下|点开|选中|按下|click|press"),
        ("navigate", r"切换|滚动|翻页|scroll|switch"),
        ("qa", r"怎么|什么|为什么|解释|多少|[?？]|explain|why|what"),
    ):
        if re.search(pattern, text, re.I):
            return category
    return "other"


_ACTION_FAMILY = {
    "open_app": "launch", "focus_window": "focus", "click": "click",
    "double_click": "click", "right_click": "click", "type": "type",
    "hotkey": "key", "keypad": "key", "scroll": "scroll", "drag": "pointer", "bg_subtask": "background",
    "mouse_move_relative": "pointer", "mouse_hold": "pointer", "mouse_down": "pointer",
    "mouse_up": "pointer", "key_down": "key", "key_up": "key", "key_hold": "key",
}


@dataclass(frozen=True)
class Incident:
    ts: float
    reason: str
    previous: str
    task: str
    action: str
    result: str

    def labels(self) -> tuple[str, str, str, str]:
        intents = [tr(TASKS.get(v, "未知")) for v in (self.previous, self.task) if v]
        return (tr(REASONS.get(self.reason, "未知")), " → ".join(intents) or tr("未知"),
                tr(ACTIONS.get(self.action, "未知")), tr(RESULTS.get(self.result, "未知")))

    def markdown(self) -> str:
        reason, tasks, action, result = self.labels()
        return (
            f"{tr('## QwenDive 使用反馈 · ')}{reason}\n\n"
            f"{tr('\n\n- 近期请求类别（推测）  ')}{tasks}\n"
            f"{tr('\n- 最近操作  ')}{action}\n"
            f"{tr('\n- 执行器状态  ')}{result}\n\n"
            + tr(
                "以上为时间相近的事件，执行器未报错也可能没有达成目标。\n\n"
                "### 复现步骤\n1. [请用虚构的输入描述操作]\n\n"
                "### 实际表现\n[请描述看到的结果]\n\n"
                "### 期望表现\n[请描述应当发生的行为]\n"
            )
        )


class FeedbackStore:
    def __init__(self, path: Path | None = None):
        self.path = path or Path.home() / ".qwendive" / "feedback.db"
        self._lock = threading.RLock()
        self.enabled = False
        self.unavailable = False
        self.reset_context()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(self._connect()) as db, db:
                db.execute("CREATE TABLE IF NOT EXISTS events "
                           "(ts REAL, reason TEXT, previous TEXT, task TEXT, action TEXT, result TEXT)")
                db.execute("CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY, enabled INTEGER)")
                db.execute("INSERT OR IGNORE INTO settings VALUES (1, 1)")
                self.enabled = bool(db.execute("SELECT enabled FROM settings WHERE id=1").fetchone()[0])
                self._prune(db)
        except (OSError, sqlite3.Error):
            self.unavailable = True

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=0.05)

    @staticmethod
    def _prune(db: sqlite3.Connection) -> None:
        db.execute("DELETE FROM events WHERE ts < ?", (time.time() - KEEP_DAYS * 86400,))
        db.execute("DELETE FROM events WHERE rowid IN "
                   "(SELECT rowid FROM events ORDER BY rowid DESC LIMIT -1 OFFSET ?)", (MAX_EVENTS,))

    def reset_context(self) -> None:
        with self._lock:
            self._previous = self._task = self._action = self._result = ""
            self._previous_at = self._task_at = self._action_at = float("-inf")

    def observe(self, text: str) -> str:
        kind = feedback_signal(text)
        with self._lock:
            if self.enabled:
                if kind:
                    self.record(kind)
                elif text.strip():
                    now = time.monotonic()
                    self._previous, self._previous_at = self._task, self._task_at
                    self._task, self._task_at = _task(text), now
        return kind

    def outcome(self, action: str, result: str) -> None:
        """Remember only enum values. Two similar failures are a stronger signal."""
        with self._lock:
            if not self.enabled:
                return
            now = time.monotonic()
            action = action if action in ACTIONS else "other"
            if result == "launched":
                result = "ok"
            result = result if result in RESULTS else "unverified"
            repeated = (action == self._action and result == self._result
                        and result in ("failed", "timeout", "not_found", "unavailable", "unverified")
                        and now - self._action_at <= 45)
            self._action, self._result, self._action_at = action, result, now
            if repeated:
                self.record("repeat")

    def batch(self, actions: list[dict[str, Any]], res: dict[str, Any]) -> None:
        # Ignore arguments, free-form details, and frame/window context.
        last = next((str(a.get("act", "")).lower() for a in reversed(actions)
                     if isinstance(a, dict) and a.get("act") not in ("wait", "release_all")), "")
        launch = str(res.get("launch_status", ""))
        if launch and launch not in ("launched", "ok"):
            self.outcome("launch", launch if launch in RESULTS else "failed")
            return
        if not last and not launch:
            return
        error = str(res.get("error", "")).lower()
        if any(x in error for x in ("急停", "cancel", "abort", "已中断")):
            result = "interrupted"
        elif any(x in error for x in ("超时", "timeout", "timed out")):
            result = "timeout"
        elif res.get("verified") is False:
            result = "unverified"
        elif res.get("ok") is True or (launch and "ok" not in res):
            result = "ok"
        else:
            result = "failed"
        self.outcome(_ACTION_FAMILY.get(last, "launch" if launch else "other"), result)

    def record(self, reason: str = "manual") -> bool:
        with self._lock:
            if not self.enabled or reason not in REASONS:
                return False
            now, ts = time.monotonic(), time.time()
            tasks = (self._previous if now - self._previous_at <= CONTEXT_SECONDS else "",
                     self._task if now - self._task_at <= CONTEXT_SECONDS else "")
            last = (self._action, self._result) if now - self._action_at <= CONTEXT_SECONDS else ("", "")
            values = (reason, *tasks, *last)
            try:
                with closing(self._connect()) as db, db:
                    if not db.execute("SELECT enabled FROM settings WHERE id=1").fetchone()[0]:
                        self.enabled = False
                        self.reset_context()
                        return False
                    if db.execute("SELECT 1 FROM events WHERE ts>? AND reason=? AND previous=? "
                                  "AND task=? AND action=? AND result=?", (ts - 12, *values)).fetchone():
                        return False
                    if db.execute("SELECT COUNT(*) FROM events WHERE ts>?", (ts - 60,)).fetchone()[0] >= 8:
                        return False
                    db.execute("INSERT INTO events VALUES (?, ?, ?, ?, ?, ?)", (ts, *values))
                    self._prune(db)
                self.unavailable = False
                return True
            except sqlite3.Error:
                self.unavailable = True
                return False

    def recent(self) -> list[Incident]:
        with self._lock:
            try:
                with closing(self._connect()) as db, db:
                    self._prune(db)
                    rows = db.execute("SELECT * FROM events ORDER BY rowid DESC").fetchall()
                self.unavailable = False
                return [Incident(*row) for row in rows]
            except sqlite3.Error:
                self.unavailable = True
                return []

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            self.reset_context()
            with closing(self._connect()) as db, db:
                db.execute("UPDATE settings SET enabled=? WHERE id=1", (int(enabled),))
            self.enabled = enabled

    def clear(self) -> None:
        with self._lock:
            self.reset_context()
            with closing(self._connect()) as db, db:
                db.execute("DELETE FROM events")
