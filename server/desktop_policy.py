"""Session-scoped desktop intent, distinct from parallel chat and episodic recall."""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from decimal import Decimal

from client.launch_intent import parse_launch_goal, resolve_web_search, resolve_web_site
from client.grounding import has_keypad
from client.i18n import tr

if __package__:
    from .utterance import parse_request
else:
    from utterance import parse_request

_ADDRESS = re.compile(r"地址|网址|搜索引擎|address|omnibox|urlbar|locationbar|editandsearch|search or|"
                      r"адресн\w*|адрес\w*|поиск\w*|строка\s+поиска|строка\s+адреса", re.I)
_BROWSER = re.compile(r"^(?:msedge|chrome|firefox|brave|opera|vivaldi|iexplore|browser)\.exe\b", re.I)
_READ = {"wait", "annotate", "callout", "recall_memory"}
_POINTER = {"click", "double_click", "right_click"}
_ARITHMETIC = re.compile(
    r"(?:(?:请|帮我|给我|算一下|计算一下|计算|算算|算|输入|求|[\s，,])|"
    r"(?:(?:пожалуйста|посчитай(?:те)?|вычисли(?:те)?|сколько\s+будет|сколько|реши(?:те)?|[\s,])+))*"
    r"([0-9]{1,12})\s*((?:加上?|减去?|乘以?|除以|[+*/×÷-])|"
    r"(?:плюс|прибавить|минус|отнять|вычесть|умножить(?:\s+на)?|разделить(?:\s+на)?|делить(?:\s+на)?))\s*([0-9]{1,12})"
    r"(?:(?:等于多少|是多少|等于几|[=？?。！!\s])|(?:(?:равно|будет|получится|итого|[=？?。!.\s])+))*"
)


class Reobserve(ValueError):
    """The proposed desktop action is unsupported by the current evidence."""


def simple_expression(text: str) -> tuple[str, str]:
    m = _ARITHMETIC.fullmatch(text.strip())
    if not m:
        return "", ""
    a, op, b = m.groups()
    mapped = {"加": "+", "减": "-", "乘": "*", "×": "*", "除": "/", "÷": "/"}
    if op in mapped:
        op = mapped[op]
    elif op[:1] in mapped:
        op = mapped[op[:1]]
    low = op.lower()
    if low.startswith("плюс") or low.startswith("прибавить"):
        op = "+"
    elif low.startswith(("минус", "отнять", "вычесть")):
        op = "-"
    elif low.startswith("умнож"):
        op = "*"
    elif low.startswith(("раздел", "делит")):
        op = "/"
    if op == "/" and not int(b):
        return "", ""
    x, y = Decimal(a), Decimal(b)
    value = {"+": x.__add__, "-": x.__sub__, "*": x.__mul__, "/": x.__truediv__}[op](y)
    return a + op + b, format(value, "f")


def search_fields(ctx: dict) -> list[dict]:
    """Prefer verified document inputs over browser chrome, independent of site."""
    out = []
    for c in ctx.get("uia") or []:
        if c.get("t") not in {"Input", "Combo"} or not c.get("id"):
            continue
        label = str(c.get("n", "")) + " " + str(c.get("aid", ""))
        if _BROWSER.match(ctx.get("foreground_title", "")) and c.get("doc") is not True:
            continue
        if not _ADDRESS.search(label) and re.search(r"搜索|搜一搜|查找|search|find|поиск|найти|искать", label, re.I):
            out.append(c)
    return out


def search_term(text: str) -> str:
    return parse_request(text).query


@dataclass
class DesktopScope:
    goal: str = ""
    window: str = ""
    hwnd: str = ""
    updated: float = 0.0
    blocked: bool = False

    def invalidate(self) -> None:
        self.goal = self.window = self.hwnd = ""
        self.updated = time.monotonic()
        self.blocked = False

    def pending_failure(self) -> bool:
        return False

    def remember(self, goal: str, ctx: dict) -> None:
        self.goal = goal[:120]
        self.window = str(ctx.get("foreground_title", ""))[:120]
        self.hwnd = str(ctx.get("foreground_id") or "")
        self.updated = time.monotonic()
        self.blocked = False

    def current(self) -> bool:
        return bool(self.goal and time.monotonic() - self.updated < 120)

    def changed(self, ctx: dict) -> bool:
        return False

    def hint(self, scoped: bool) -> str:
        last = {"previous_task": self.goal, "observed_window": self.window} if self.current() else {}
        return json.dumps({**last, "prefer_in_current_view": scoped}, ensure_ascii=False)


def plan_action(action: dict, *, done: bool = False, speak: str = "") -> dict:
    return {"addressed": True, "sensitive": False, "done": done, "speak": speak, "actions": [action]}


def local_step(text: str, ctx: dict, launched: bool, scoped: bool) -> dict | None:
    if not launched:
        ws = resolve_web_search(text)
        if ws is not None:
            site_label, q, url, has_followup = ws
            return plan_action(
                {"act": "open_app", "app": url, "label": tr("{site}搜索:{q}").format(site=site_label, q=q[:16])},
                done=not has_followup,
                speak=tr("已打开{site}搜索{q}。").format(site=site_label, q=q[:12]) if not has_followup else "",
            )
    app, tail = parse_launch_goal(text)
    if app and not launched:
        if re.search(r"(?:设置|settings|настройк|параметр)$", app, re.I):
            return plan_action(
                {"act": "system_op", "op": "settings", "value": app, "label": tr("打开{name}").format(name=app)},
                done=not tail,
                speak=tr("已打开{name}。").format(name=app) if not tail else "",
            )
        site_url = resolve_web_site(app)
        if site_url:
            return plan_action(
                {"act": "open_app", "app": site_url, "label": tr("打开{name}").format(name=app)},
                done=not tail,
                speak=tr("已打开{name}。").format(name=app) if not tail else "",
            )
        return plan_action({"act": "open_app", "app": app, "label": tr("打开{name}").format(name=app)},
                           done=not tail, speak=tr("已请求打开{name}。").format(name=app) if not tail else "")
    task = tail if launched and tail else text
    expr, _ = simple_expression(task)
    if has_keypad(ctx):
        if expr:
            return plan_action({"act": "keypad", "text": expr, "label": tr("输入算式")},
                               done=True, speak=tr("已输入{expr}。").format(expr=expr))
        # Unknown speech between two operands is not permission to guess a key.
        if re.fullmatch(r"(?:请|帮我|给我|算一下|计算一下|计算|算算|算|求|[\s，,])*"
                        r"\d{1,12}\s*[^0-9\s]{1,4}\s*\d{1,12}[？?。！!\s]*|"
                        r"(?:пожалуйста|посчитай|сколько\s+будет|сколько|вычисли)?\s*"
                        r"\d{1,12}\s*[^0-9\s]{1,12}\s*\d{1,12}[?？。.!]*", task, re.I):
            return {"addressed": True, "sensitive": False, "done": True, "actions": [],
                    "speak": tr("这条算式没听清，请再说一遍数字和运算符。")}
    term = search_term(task)
    candidates = search_fields(ctx)
    if (scoped and term and len(candidates) == 1 and len(term) <= 160
            and not re.search(r"[\n\r，,；;]|然后|接着|并且|再点|再打开|并打开|并播放|and then|"
                              r"потом|затем|и\s+откр|и\s+нажм|и\s+перейд|и\s+включ|после\s+этого", term, re.I)):
        c = candidates[0]
        return {"addressed": True, "done": True, "sensitive": False,
                "speak": tr("已在当前页面搜索{q}。").format(q=term[:12]), "actions": [
            {"act": "click", "target_id": c["id"], "label": tr("选择搜索框")},
            {"act": "type", "click_first": False, "text": term, "clear": True,
             "press_enter": True, "label": tr("在当前页面搜索")},
        ]}
    return None


def bind_actions(actions: list[dict], ctx: dict, scoped: bool, *, keypad: str = "") -> list[dict]:
    """Bind compact model target_ids to observed UIA coordinates without blocking valid visual actions."""
    controls = (ctx.get("uia") or [])[:60]
    by_id = {str(c["id"]): c for c in controls if c.get("id")}
    bound = []
    selected = None
    for raw in actions:
        action = {k: v for k, v in raw.items() if not k.startswith("_")}
        act = action["act"] = str(action.get("act", "")).lower()
        if "target_id" in action:
            ident = str(action["target_id"]).lstrip("#")
            if ident.isdigit() and 0 < int(ident) <= len(controls):
                ident = str(controls[int(ident) - 1].get("id", ""))
            c = by_id.get(ident)
            if c and act == "click" and ident.startswith("u"):
                action.update(target_id=ident, x=c["x"], y=c["y"])
                selected = c if c.get("t") in {"Input", "Combo"} else None
            else:
                # Gracefully fall back to visual (x, y) if provided instead of blocking execution
                action.pop("target_id", None)
                selected = None
        elif act == "type" and selected and not action.get("click_first", True):
            action["_focus_id"] = selected["id"]
        elif act not in _READ:
            selected = None
        if act == "keypad" and (not keypad or action.get("text") != keypad or not has_keypad(ctx)):
            raise Reobserve("当前窗口没有可确认的数字键盘。")
        if act in _POINTER or (act == "type" and action.get("click_first", True)):
            if any(type(action.get(k)) is not int or not 0 <= action[k] <= 1000 for k in ("x", "y")):
                continue
        bound.append(action)
        if act in ("open_app", "focus_window"):
            break
    return bound
