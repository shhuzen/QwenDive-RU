"""Approval rules shared by fast and multi-step gateway plans."""
import re

from client.stop_intent import is_stop_intent
from client.feedback import feedback_signal


DANGEROUS_PATTERNS = (
    r"\bremove-item\b", r"\brm\b", r"\bdel\b", r"\berase\b", r"\brmdir\b", r"\bformat-volume\b", r"\bformat\s+[a-z]:",
    r"\bshutdown\b", r"\brestart-computer\b", r"\bstop-process\b", r"\btaskkill\b",
    r"\breg\s+delete\b", r"\bnet\s+user\b", r"\bset-executionpolicy\b", r"\bcurl\b.*\|",
    r"\biwr\b.*\|", r"\binvoke-expression\b", r"\biex\b",
)


def is_command_destructive(cmd: str) -> bool:
    low = cmd.lower()
    return any(re.search(pat, low) for pat in DANGEROUS_PATTERNS)


def contains_sensitive_command(actions: list[dict]) -> bool:
    # Check every shell action, including those mixed with clicks or keystrokes.
    return any(
        str(action.get("act", "")).lower() == "bg_subtask"
        and is_command_destructive(str(action.get("cmd", "")))
        for action in actions
    )


def voice_decision(text: str) -> bool | None:
    """Only an explicit, standalone affirmative can authorize a pending batch."""
    reply = text.casefold().strip(" \t\r\n。！.!，,?？…")
    reply = re.sub(r"^(?:ну|так|а|ой|да\s+ладно|хорошо)\s+", "", reply).strip()
    compact = re.sub(r"\s*[,，]\s*", " ", reply)
    if reply in {
        "确认", "确认执行", "批准", "同意", "执行", "可以", "行", "好", "好的", "ok", "yes", "okay",
        # Russian explicit / standalone affirmative
        "да", "дада", "да-да", "ага", "угу", "подтверждаю", "подтвердить", "подтверждение",
        "выполняй", "выполняй давай", "выполни", "исполняй", "разрешаю", "разрешить",
        "согласен", "согласна", "согласны", "действуй", "запускай", "поехали", "вперёд", "вперед",
        "можно", "верно", "точно", "конечно да", "да конечно", "да подтверждаю",
        "да выполняй", "да делай", "да разрешаю", "давай", "го", "гоу", "ок", "окей", "оке",
    } or compact in {
        "да подтверждаю", "да выполняй", "да разрешаю", "да конечно", "да давай", "да можно",
        "да действуй", "да запускай", "да поехали", "подтверждаю выполнение",
    }:
        return True
    # A separate rejection can follow criticism. Never strip a prefix to grant approval.
    if feedback_signal(reply) == "mixed":
        reply = re.split(r"[，,。；;！!]", reply)[-1].strip()
    if is_stop_intent(reply) or reply in {
        "no", "拒绝", "不要", "不行", "不同意", "不可以", "别执行", "不执行", "不要执行", "不用了",
        # Russian explicit / standalone rejection
        "нет", "неа", "не-а", "не", "отмена", "отмени", "отменить", "отказ", "отклоняю", "отклонить",
        "запрещаю", "запретить", "не надо", "ненадо", "не нужно", "ненужно", "не хочу", "не буду",
        "не разрешаю", "не подтверждаю", "не согласен", "не согласна", "не выполняй", "не выполнять",
        "не делай", "не выполняется", "отставить", "отбой", "ни в коем случае", "никогда",
        "нет не надо", "нет не выполняй", "нет отмена", "нет отмени",
    } or compact in {"нет не надо", "нет не выполняй", "нет отмена", "нет отмени", "нет отбой", "нет отставить"}:
        return False
    return None
