"""Recognize direct requests to interrupt the desktop assistant, not quoted words.

Use partial=True for unfinished ASR. A fragment such as "取消" can grow into
"取消订阅", so defer it until the final transcript. Explicit imperatives can
interrupt early. This is a small bilingual grammar, not a speaker detector.
Only the leading command is examined. ASR that drops a dictation prefix or
rewrites an earlier hypothesis can still change the apparent intent.
"""
from __future__ import annotations

import re
import unicodedata

_SEPARATOR = re.compile(r"[,。.!?;:、…]+")
_PREFIX = re.compile(
    r"^(?:(?:hey\s+)?(?:qwen\s*dive|sky\s*dive|千跃|问跃|天问|小云|(?:电脑|ai|小)?助手)"
    r"|请你?|麻烦你?|你好|你|给我|帮我|哎呀?|喂|不对|错了|太[笨傻]了"
    r"|(?:эй|слушай|ну|так|а|ты|пожалуйста|помощник|дружок|квендайв|кьюэндайв|квен\s*дайв|скайдайв|скай\s*дайв|джвендайв|qwendive|skydive)\b"
    r"|please\b|(?:can|could|would) you\b)[\s,。.!?;:、…]*"
)
_URGENT = re.compile(r"^(?:现在就?|先|立刻|马上|立即|赶紧|赶快|快点?|暂时|紧急|千万|全部|全都|都|сейчас|немедленно|быстро|срочно|живо|сразу|давай|давайте|вообще|прямо\s+сейчас)")
_RU = re.compile(
    r"(?:"
    r"(?:(?:пожалуйста|сейчас|немедленно|быстро|срочно|живо|сразу|давай|давайте|вообще)\s+){0,2}"
    r"(?:поставь(?:те)?\s+на\s+паузу|на\s+паузу|поставить\s+на\s+паузу"
    r"|не\s+(?:продолжай(?:те)?|продолжать|делай(?:те)?(?:\s+это)?|делать(?:\s+это)?|надо|нужно|трогай(?:те)?|пиши(?:те)?|печатай(?:те)?|жми(?:те)?|нажимай(?:те)?|кликай(?:те)?|двигайся|выполняй(?:те)?)(?:\s+(?:больше|это|дальше|ничего))?"
    r"|ничего\s+не\s+делай(?:те)?|больше\s+не\s+(?:надо|нужно|делай(?:те)?)"
    r"|(?:полностью\s+)?(?:стоп(?:-стоп)?|стой(?:те)?|замри(?:те)?|останови(?:сь|те)?|остановить(?:ся)?|прекрати(?:те)?|прекратить|перестань(?:те)?|перестать|хватит|отмена|отмени(?:те)?|отменить|отбой|тормозни(?:те)?|брейк|пауза|паузу|выключись|отключись|отставить|достаточно)"
    r"(?:\s+(?:это|всё|все|делать|работать|печатать|кликать|двигаться|дальше|продолжать|уже|пожалуйста)){0,3}"
    r")"
    r"(?:\s+(?:пожалуйста|уже|быстро|сейчас|немедленно|совсем|всё|все)){0,2}"
    r")"
)
_OBJECT = (
    r"(?:(?:现在|当前|这[个次]|那[个次]|所有|全部|刚[才刚]|手头|眼下|正(?:在)?(?:做|处理|执行|进行|运行))的?){0,2}"
    r"(?:操作|任务|命令|指令|动作|步骤|请求)"
)
_ACTION = (
    r"(?:操作|动手|动|按|点(?:击|开)?|输入|打字|修改|执行|运行|做|弄|滑动|滚动|拖动|控制|移动|发送|提交|打开|说话|说)"
    rf"(?:鼠标|键盘|屏幕|电脑|这[个里]|那[个里]|它|下去|{_OBJECT})?"
)
_ZH = re.compile(
    r"(?:"
    r"停(?:一停|下(?:来)?|住|手|一会儿?)?|暂停|停止|取消掉?|中止|终止|急停|打住|到此为止"
    rf"|(?:把|将){_OBJECT}(?:先|立刻|马上)?(?:停下(?:来)?|暂停|停止|终止|中止|取消掉?)"
    r"|算了|我操|等(?:一下|一等|一会儿?|会儿?|等)"
    rf"|(?:停止|暂停|取消|中止|终止)(?:{_OBJECT}|{_ACTION})"
    r"|(?:不要|不用|别|不许|不准|不必|禁止)(?:再|给我|先|继续){0,3}"
    rf"(?:继续(?:下去|{_OBJECT})?|{_ACTION})"
    r")(?:了|啦|吧|啊|呀|哈|哦|好吗|好不好|一下|谢谢){0,3}"
)
_EN = re.compile(
    r"(?:(?:stop|pause|wait|halt|abort|cancel)"
    r"(?: (?:it|that|this|here|everything|all|(?:the |this |all |current )?(?:operation|task|command)s?"
    r"|typing|clicking|moving|scrolling|doing that|what you(?:'re| are) doing))?"
    r"|wait (?:a |one )?(?:sec(?:ond)?|minute|moment)|hold on|hang on|never ?mind"
    r"|(?:don't|do not) (?:continue|proceed|click|type|move|keep (?:clicking|typing)"
    r"|(?:click|touch|do|execute) (?:it|that|anything)))"
    r"(?: (?:now|right now|immediately|please|anymore)){0,2}"
)
_DEFER = {"停", "暂停", "停止", "取消", "中止", "终止", "我操", "算了", "等会", "等会儿",
          "stop", "pause", "wait", "cancel", "halt", "abort",
          "стоп", "пауза", "отмена", "хватит", "стой", "паузу", "брейк", "достаточно"}
_MENTION = re.compile(r"^(?:这个(?:词|字|按钮)|是什么|什么意思|怎么|为什么|如何|在哪|what does|what is|how do|что\s+(?:значит|такое|означает)|как\s+(?:перевести|правильно|пишется)|почему|зачем|где\b)")


def is_stop_intent(text: str, *, partial: bool = False) -> bool:
    """True for an imperative stop. Never scan arbitrary substrings for stop words."""
    if not isinstance(text, str):
        return False
    s = unicodedata.normalize("NFKC", text).casefold().replace("’", "'").strip()
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"(?<=[\u3400-\u9fff]) (?=[\u3400-\u9fff])", "", s)
    urgent = False
    for _ in range(8):
        prefix = _PREFIX.match(s)
        if prefix:
            s = s[prefix.end():]
            continue
        adverb = _URGENT.match(s)
        if not adverb:
            break
        urgent = True
        s = s[adverb.end():].lstrip(" ,。!")
    parts = _SEPARATOR.split(s, maxsplit=1)
    clause = parts[0].strip()
    if not clause or (clause in _DEFER and len(parts) > 1 and _MENTION.match(parts[1].strip())):
        return False
    if re.fullmatch(r"停{2,}|stop(?: stop)+", clause):
        return True
    if partial and clause in _DEFER and not (urgent and clause in ("停", "стоп")):
        return False
    return bool(_ZH.fullmatch(clause) or _EN.fullmatch(clause) or _RU.fullmatch(clause))
