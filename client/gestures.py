"""Bounded input gestures. Each batch owns and releases its own inputs."""
import threading
import time
from collections.abc import Callable, Mapping
from functools import partial
from typing import Any

if __package__:
    from .i18n import tr  # noqa: E402
else:
    from i18n import tr  # noqa: E402

MAX_GESTURE_MS = 5000
MAX_HOLD_S = 6.0
MAX_DELTA = 5000
MAX_COORD = 1000
MOVE_MS = 100
DRAG_MS = 350
STEP_MS = 10
POLL_S = 0.015
MAX_BATCH_MS = 16000
MIN_WAIT_MS = 40
MAX_WAIT_MS = 1200
DEFAULT_WAIT_MS = 400

Action = Mapping[str, Any]
Token = tuple[str, int | str]


GESTURES = {
    "key_down", "key_up", "key_hold", "mouse_down", "mouse_up", "mouse_hold",
    "mouse_move_relative", "drag", "release_all",
}


def integer(action: Action, field: str, low: int, high: int, default: int | None = None) -> int:
    value = action.get(field, default)
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{field} must be an integer in [{low}, {high}]")
    return value


def duration_ms(act: str, action: Action) -> int:
    if act == "wait":
        raw_ms = action.get("ms")
        ms_val = DEFAULT_WAIT_MS if raw_ms is None else int(raw_ms)
        return max(MIN_WAIT_MS, min(MAX_WAIT_MS, ms_val))
    if act not in ("key_hold", "mouse_hold", "drag", "mouse_move_relative"):
        return 0
    default = {"drag": DRAG_MS, "mouse_move_relative": MOVE_MS}.get(act)
    return integer(action, "duration_ms", 1, MAX_GESTURE_MS, default)


class Gestures:
    def __init__(
        self,
        abort: threading.Event,
        corner: Callable[[], bool],
        foreground: Callable[[], int],
        keys: Mapping[str, int],
        keyboard: Callable[[int, bool], None],
        mouse: Callable[[str, bool], None],
        move: Callable[[int, int], None],
        absolute: Callable[[int, int], None],
        batch_deadline: float | None = None,
    ) -> None:
        self.batch_deadline = batch_deadline
        self.abort = abort
        self.corner = corner
        self.foreground = foreground
        self.keys = keys
        self.keyboard = keyboard
        self.mouse = mouse
        self.move = move
        self.absolute = absolute
        self.window: int | None = None
        self.held: dict[Token, Callable[[], None]] = {}
        self.deadline: float | None = None

    def check_batch(self) -> None:
        if self.abort.is_set() or self.corner():
            raise RuntimeError(tr('已急停'))
        if self.batch_deadline is not None and time.monotonic() >= self.batch_deadline:
            raise TimeoutError(tr('输入批次超时'))

    def check(self) -> None:
        self.check_batch()
        if self.window is None:
            self.window = self.foreground()
        if not self.window or self.foreground() != self.window:
            raise RuntimeError(tr('前台窗口已切换，已停止输入'))
        if self.deadline is not None and time.monotonic() >= self.deadline:
            raise TimeoutError(f"{tr('按住时间超过 ')}{MAX_HOLD_S:g}{tr(' 秒')}")

    def pause(self, seconds: float, *, watch_focus: bool = True) -> None:
        end = time.monotonic() + seconds
        while True:
            if watch_focus:
                self.check()
            else:
                self.check_batch()
            remaining = end - time.monotonic()
            if remaining <= 0:
                return
            self.abort.wait(min(remaining, POLL_S))

    def release(self, token: Token) -> None:
        if token not in self.held:
            raise ValueError(f"Input not held: {token}")
        self.held[token]()
        del self.held[token]
        if not self.held:
            self.deadline = None

    def release_all(self) -> None:
        errors = []
        for token in reversed(list(self.held)):
            try:
                self.release(token)
            except Exception as exc:
                errors.append(str(exc))
        if errors:
            raise RuntimeError(tr('释放输入失败: ') + ", ".join(errors))

    def press(self, token: Token) -> None:
        if token in self.held:
            raise ValueError(f"Input already held: {token}")
        self.check()
        value = token[1]
        if isinstance(value, int):
            self.keyboard(value, False)
            self.held[token] = partial(self.keyboard, value, True)
        else:
            self.mouse(value, False)
            self.held[token] = partial(self.mouse, value, True)
        if self.deadline is None:
            self.deadline = time.monotonic() + MAX_HOLD_S

    def run(self, act: str, a: Action) -> None:
        token: Token
        if act == "release_all":
            self.release_all()
            return
        self.check()
        if act in ("mouse_move_relative", "drag"):
            drag = act == "drag"
            ms = duration_ms(act, a)
            if drag:
                x, y, tx, ty = (integer(a, k, 0, MAX_COORD) for k in ("x", "y", "x2", "y2"))
                token = ("mouse", "left")
                if token in self.held:
                    raise ValueError("Left button already held")
                self.absolute(x, y)
                self.press(token)
            else:
                dx = integer(a, "dx", -MAX_DELTA, MAX_DELTA)
                dy = integer(a, "dy", -MAX_DELTA, MAX_DELTA)
                prev_x = prev_y = 0
            start = time.monotonic()
            steps = (ms + STEP_MS - 1) // STEP_MS
            for i in range(1, steps + 1):
                ratio = i / steps
                self.pause(start + ms * ratio / 1000 - time.monotonic())
                if drag:
                    self.absolute(round(x + (tx - x) * ratio), round(y + (ty - y) * ratio))
                else:
                    nx, ny = round(dx * ratio), round(dy * ratio)
                    if (nx, ny) != (prev_x, prev_y):
                        self.move(nx - prev_x, ny - prev_y)
                    prev_x, prev_y = nx, ny
            if drag:
                self.release(token)
            return

        kind, mode = act.split("_")
        if kind == "key":
            key = str(a.get("key", "")).lower()
            if key not in self.keys:
                raise ValueError(f"Unknown key: {key}")
            token = (kind, self.keys[key])
        else:
            button = a.get("button", "left")
            if button not in ("left", "right"):
                raise ValueError("Expected left or right mouse button")
            token = (kind, button)
        if mode == "up":
            self.release(token)
            return
        if mode == "hold":
            ms = duration_ms(act, a)
        self.press(token)
        if mode == "hold":
            self.pause(ms / 1000)
            self.release(token)
