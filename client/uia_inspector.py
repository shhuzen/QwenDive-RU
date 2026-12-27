"""UI Automation targets for the foreground window on the primary Windows display.

Only the worker touches COM. Its queries are read-only, so a provider that returns
after the caller's deadline can never generate desktop input.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import hashlib
import queue
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

if __package__:
    from .i18n import tr  # noqa: E402
else:
    from i18n import tr  # noqa: E402

if hasattr(ctypes, "WinDLL"):
    user32 = ctypes.WinDLL("user32")
    user32.GetForegroundWindow.restype = wt.HWND
    user32.WindowFromPoint.argtypes = [wt.POINT]
    user32.WindowFromPoint.restype = wt.HWND
    user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
    user32.GetAncestor.restype = wt.HWND
else:
    user32 = None

CTYPE_SHORT = {
    50000: "Btn", 50002: "Chk", 50003: "Combo", 50004: "Input", 50005: "Link",
    50007: "Item", 50011: "Menu", 50013: "Radio", 50019: "Tab",
}
_STALE = tr('控件缓存已过期，将回退到坐标点击')
_MAX_AGE_S = 30.0


@dataclass(frozen=True)
class _Target:
    uid: str
    hwnd: int
    kind: str
    name: str
    point: tuple[int, int]
    automation_id: str
    document: bool | None

    def public(self, sw: int, sh: int) -> dict[str, Any]:
        x, y = self.point
        row = {"id": self.uid, "t": self.kind, "n": self.name,
               "aid": self.automation_id,
               "x": round(x * 1000 / sw), "y": round(y * 1000 / sh)}
        if self.document is not None:
            row["doc"] = self.document
        return row


def _target(el: Any, hwnd: int, sw: int, sh: int, documents: Any) -> _Target | None:
    if el.CachedIsOffscreen or not el.CachedIsEnabled or el.CachedIsPassword:
        return None
    cid = int(el.CachedControlType)
    name = " ".join((el.CachedName or "").split())
    if cid not in CTYPE_SHORT or (not name and cid != 50004):
        return None
    rc = el.CachedBoundingRectangle
    rect = left, top, right, bottom = (rc.left, rc.top, rc.right, rc.bottom)
    if right - left < 8 or bottom - top < 8:
        return None
    point = ((left + right) // 2, (top + bottom) // 2)
    if not (0 <= point[0] < sw and 0 <= point[1] < sh):
        return None
    runtime_id = tuple(el.GetRuntimeId())
    if not runtime_id:
        return None
    doc = None
    if cid in (50003, 50004):
        try:
            doc = bool(documents.GetParentElement(el))
        except Exception:
            pass  # Unknown ancestry must not be reported as a page input.
    aid = el.CachedAutomationId or ""
    safe_aid = aid if re.fullmatch(r"[\w.:-]{1,48}", aid) else ""
    # A row number can silently change meaning after reordering. Bind the ID to
    # identity, semantics and geometry so a recycled or moved row fails closed.
    key = (hwnd, el.CachedProcessId, runtime_id, cid, aid, name, rect, doc)
    uid = "u" + hashlib.blake2s(repr(key).encode("utf-8"), digest_size=6).hexdigest()
    return _Target(uid, hwnd, CTYPE_SHORT[cid], (name or "Input")[:40], point, safe_aid, doc)


class _Inspector:
    """Cache one visible set, then hit-test a single point just before input."""

    def __init__(self) -> None:
        from comtypes import client

        core = client.GetModule("UIAutomationCore.dll")
        self.uia = client.CreateObject(core.CUIAutomation, interface=core.IUIAutomation)
        self.cache = self.uia.CreateCacheRequest()
        self.documents = self.uia.CreateTreeWalker(self.uia.CreatePropertyCondition(
            core.UIA_ControlTypePropertyId, core.UIA_DocumentControlTypeId,
        ))
        for prop in ("BoundingRectangle", "ProcessId", "ControlType", "Name",
                     "IsEnabled", "IsPassword", "IsOffscreen", "AutomationId"):
            self.cache.AddProperty(getattr(core, f"UIA_{prop}PropertyId"))
        conds = [self.uia.CreatePropertyCondition(core.UIA_ControlTypePropertyId, cid)
                 for cid in CTYPE_SHORT]
        self.condition = conds[0]
        for cond in conds[1:]:
            self.condition = self.uia.CreateOrCondition(self.condition, cond)
        self.visible: dict[str, _Target] = {}
        self.scanned_at = 0.0

    def scan(self, hwnd: int, limit: int, budget_ms: float) -> list[dict[str, Any]]:
        self.visible.clear()
        if not hwnd or user32.GetForegroundWindow() != hwnd:
            return []
        sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        self.scanned_at = time.monotonic()
        root = self.uia.ElementFromHandle(hwnd)
        # TreeScope_Descendants. Fetch properties in one provider round trip.
        arr = root.FindAllBuildCache(4, self.condition, self.cache)
        deadline = time.monotonic() + budget_ms / 1000.0
        ambiguous: set[str] = set()
        for i in range(min(260, arr.Length)):
            if time.monotonic() >= deadline:
                break
            try:
                el = arr.GetElement(i)
                # Long tab strips can otherwise crowd page search fields out of
                # the prompt. Continue looking for inputs within the same budget.
                if len(self.visible) >= limit and el.CachedControlType not in (50003, 50004):
                    continue
                control = _target(el, hwnd, sw, sh, self.documents)
            except Exception:  # A provider may remove a row mid-scan.
                continue
            if control:
                if control.uid in self.visible:
                    ambiguous.add(control.uid)
                self.visible[control.uid] = control
        for uid in ambiguous:
            del self.visible[uid]
        if len(self.visible) > limit:
            ordered = sorted(self.visible.values(), key=lambda c: c.kind not in ("Input", "Combo"))
            self.visible = {c.uid: c for c in ordered[:limit]}
        if user32.GetForegroundWindow() != hwnd:
            self.visible.clear()
        return [c.public(sw, sh) for c in self.visible.values()]

    def resolve(self, uid: str, *, focused: bool = False) -> _Target | None:
        target = self.visible.get(uid)
        if not target or time.monotonic() - self.scanned_at > _MAX_AGE_S:
            return None
        if focused:
            if user32.GetForegroundWindow() != target.hwnd:
                return None
            if target.kind not in ("Input", "Combo"):
                return None
            el = self.uia.GetFocusedElementBuildCache(self.cache)
            if el and _target(el, target.hwnd, user32.GetSystemMetrics(0),
                              user32.GetSystemMetrics(1), self.documents) == target:
                return target
            return None
        # Do not reject dynamic web controls (rolling placeholders, CSS hover shifts,
        # nested DOM children, or transparent overlays) when clicking a cached UIA center.
        return target


class _PersistentUIAWorker:
    def __init__(self) -> None:
        self._requests: queue.Queue = queue.Queue(maxsize=4)
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def _run(self) -> None:
        try:
            import comtypes

            comtypes.CoInitialize()
            inspector = _Inspector()
        except Exception:
            inspector = None
        while True:
            op, reply = self._requests.get()
            try:
                result = op(inspector) if inspector else None
            except Exception:
                result = None
            reply.put(result)

    def query(self, op: Callable[[_Inspector], Any], timeout: float = 0.6) -> Any:
        if user32 is None:
            return None
        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, daemon=True)
                self._thread.start()
        reply: queue.Queue = queue.Queue(maxsize=1)
        try:
            self._requests.put_nowait((op, reply))
            return reply.get(timeout=timeout)
        except (queue.Full, queue.Empty):
            return None


_UIA_WORKER = _PersistentUIAWorker()


def extract_foreground_uia(
    max_elements: int = 60,
    max_depth: int = 16,
    time_budget_ms: float = 150.0,
    *,
    expected_hwnd: int | None = None,
) -> list[dict[str, Any]]:
    """Return labeled controls with stable IDs and normalized preview coordinates."""
    if user32 is None:
        return []
    hwnd = expected_hwnd if expected_hwnd is not None else user32.GetForegroundWindow()
    return _UIA_WORKER.query(
        lambda ui: ui.scan(hwnd, max_elements, time_budget_ms),
        timeout=time_budget_ms / 1000.0 + 0.6,
    ) or []


def _check_window(control: _Target) -> None:
    hit = user32.WindowFromPoint(wt.POINT(*control.point))
    if (not hit or user32.GetAncestor(hit, 2) != control.hwnd  # GA_ROOT
            or user32.GetForegroundWindow() != control.hwnd):
        raise RuntimeError(_STALE)


def _validate_id(target_id: str) -> None:
    if not isinstance(target_id, str) or not re.fullmatch(r"u[0-9a-f]{12}", target_id):
        raise ValueError(tr('无效的控件 ID，请重新获取前台控件'))


def verify_uia_focus(target_id: str) -> None:
    """Require keyboard focus on the requested, still-visible input before typing."""
    _validate_id(target_id)
    target = _UIA_WORKER.query(lambda ui: ui.resolve(target_id, focused=True))
    if not target or user32.GetForegroundWindow() != target.hwnd:
        raise RuntimeError(tr('无法确认输入焦点，已停止输入，请重新定位输入框'))


def click_uia_target(
    target_id: str,
    move: Callable[[int, int], None],
    button: Callable[[bool], None],
    check: Callable[[], None],
) -> tuple[int, int]:
    """Click a cached UIA control center cleanly, honoring only explicit abort checks."""
    _validate_id(target_id)
    check()
    target = _UIA_WORKER.query(lambda ui: ui.resolve(target_id))
    if not target:
        raise RuntimeError(_STALE)
    check()
    move(*target.point)
    time.sleep(0.025)
    check()
    button(False)
    try:
        time.sleep(0.042)
    finally:
        button(True)
    return target.point
