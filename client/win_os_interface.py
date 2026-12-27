"""Windows Power-User Semantic OS Interface for open-weight VLMs.

Elevates raw pixel clicking into deterministic OS primitives so an unmodified open-weight
VLM can operate Windows reliably like a power user:
  - `window_op`: maximize / minimize / restore / close / snap_left / snap_right / switch_prev / show_desktop
  - `browser_op`: new_tab / close_tab / reopen_tab / next_tab / prev_tab / switch_tab / back / forward / refresh / find / goto
  - `system_op`: settings (ms-settings:*) / clipboard_copy / clipboard_paste / clipboard_set / clipboard_read /
                 explorer_path / volume_up / volume_down / volume_mute / media_play_pause
"""
from __future__ import annotations

import os
import re
import time
from collections.abc import Callable
from typing import Any

if __package__:
    from .i18n import tr  # noqa: E402
else:
    from i18n import tr  # noqa: E402

# Official Windows 10/11 ms-settings: URI catalog (instant, deterministic navigation).
SETTINGS_URI_MAP: dict[str, str] = {
    "home": "ms-settings:",
    "main": "ms-settings:",
    "设置": "ms-settings:",
    "wifi": "ms-settings:network-wifi",
    "wi-fi": "ms-settings:network-wifi",
    "无线": "ms-settings:network-wifi",
    "network": "ms-settings:network-status",
    "网络": "ms-settings:network-status",
    "proxy": "ms-settings:network-proxy",
    "代理": "ms-settings:network-proxy",
    "vpn": "ms-settings:network-vpn",
    "bluetooth": "ms-settings:bluetooth",
    "蓝牙": "ms-settings:bluetooth",
    "display": "ms-settings:display",
    "显示": "ms-settings:display",
    "屏幕": "ms-settings:display",
    "分辨率": "ms-settings:display",
    "sound": "ms-settings:sound",
    "audio": "ms-settings:sound",
    "声音": "ms-settings:sound",
    "音频": "ms-settings:sound",
    "麦克风": "ms-settings:privacy-microphone",
    "apps": "ms-settings:appsfeatures",
    "应用": "ms-settings:appsfeatures",
    "卸载": "ms-settings:appsfeatures",
    "defaultapps": "ms-settings:defaultapps",
    "默认应用": "ms-settings:defaultapps",
    "startup": "ms-settings:startupapps",
    "开机启动": "ms-settings:startupapps",
    "storage": "ms-settings:storagesense",
    "存储": "ms-settings:storagesense",
    "update": "ms-settings:windowsupdate",
    "更新": "ms-settings:windowsupdate",
    "power": "ms-settings:powersleep",
    "电源": "ms-settings:powersleep",
    "battery": "ms-settings:batterysaver",
    "电池": "ms-settings:batterysaver",
    "personalize": "ms-settings:personalization",
    "个性化": "ms-settings:personalization",
    "壁纸": "ms-settings:personalization-background",
    "time": "ms-settings:dateandtime",
    "时间": "ms-settings:dateandtime",
    "language": "ms-settings:regionlanguage",
    "语言": "ms-settings:regionlanguage",
    "input": "ms-settings:typing",
    "输入法": "ms-settings:typing",
    "privacy": "ms-settings:privacy",
    "隐私": "ms-settings:privacy",
    "about": "ms-settings:about",
    "关于": "ms-settings:about",
    "系统信息": "ms-settings:about",
    # --- Russian ---
    "настройки": "ms-settings:",
    "параметры": "ms-settings:",
    "главная": "ms-settings:",
    "вайфай": "ms-settings:network-wifi",
    "вай-фай": "ms-settings:network-wifi",
    "вайфая": "ms-settings:network-wifi",
    "беспроводнаясеть": "ms-settings:network-wifi",
    "wi-fi": "ms-settings:network-wifi",
    "сеть": "ms-settings:network-status",
    "сети": "ms-settings:network-status",
    "сетевое": "ms-settings:network-status",
    "интернет": "ms-settings:network-status",
    "прокси": "ms-settings:network-proxy",
    "впн": "ms-settings:network-vpn",
    "vpn": "ms-settings:network-vpn",
    "блютуз": "ms-settings:bluetooth",
    "блюпуп": "ms-settings:bluetooth",
    "дисплей": "ms-settings:display",
    "экран": "ms-settings:display",
    "разрешение": "ms-settings:display",
    "звук": "ms-settings:sound",
    "звука": "ms-settings:sound",
    "аудио": "ms-settings:sound",
    "громкость": "ms-settings:sound",
    "динамик": "ms-settings:sound",
    "микрофон": "ms-settings:privacy-microphone",
    "приложенияпоумолчанию": "ms-settings:defaultapps",
    "приложениепоумолчанию": "ms-settings:defaultapps",
    "приложения": "ms-settings:appsfeatures",
    "приложение": "ms-settings:appsfeatures",
    "программы": "ms-settings:appsfeatures",
    "удалениепрограмм": "ms-settings:appsfeatures",
    "автозагрузка": "ms-settings:startupapps",
    "автозапуск": "ms-settings:startupapps",
    "хранилище": "ms-settings:storagesense",
    "накопитель": "ms-settings:storagesense",
    "память": "ms-settings:storagesense",
    "диск": "ms-settings:storagesense",
    "обновление": "ms-settings:windowsupdate",
    "обновления": "ms-settings:windowsupdate",
    "центробновлений": "ms-settings:windowsupdate",
    "питание": "ms-settings:powersleep",
    "электропитание": "ms-settings:powersleep",
    "энергосбережение": "ms-settings:powersleep",
    "батарея": "ms-settings:batterysaver",
    "аккумулятор": "ms-settings:batterysaver",
    "персонализация": "ms-settings:personalization",
    "оформление": "ms-settings:personalization",
    "обои": "ms-settings:personalization-background",
    "фонрабочегостола": "ms-settings:personalization-background",
    "время": "ms-settings:dateandtime",
    "дата": "ms-settings:dateandtime",
    "датаивремя": "ms-settings:dateandtime",
    "язык": "ms-settings:regionlanguage",
    "языки": "ms-settings:regionlanguage",
    "регион": "ms-settings:regionlanguage",
    "раскладка": "ms-settings:regionlanguage",
    "ввод": "ms-settings:typing",
    "клавиатура": "ms-settings:typing",
    "конфиденциальность": "ms-settings:privacy",
    "приватность": "ms-settings:privacy",
    "осистеме": "ms-settings:about",
    "сведенияосистеме": "ms-settings:about",
    "информацияосистеме": "ms-settings:about",
}

WINDOW_OPS = {
    "maximize", "minimize", "restore", "close",
    "snap_left", "snap_right", "switch_prev", "show_desktop", "task_view",
}
BROWSER_OPS = {
    "new_tab", "close_tab", "reopen_tab", "next_tab", "prev_tab",
    "switch_tab", "back", "forward", "refresh", "find", "goto",
}
SYSTEM_OPS = {
    "settings", "clipboard_copy", "clipboard_paste", "clipboard_set", "clipboard_read",
    "explorer_path", "volume_up", "volume_down", "volume_mute", "media_play_pause",
}

# Standard Win32 virtual keys for media / volume control
_VK_VOLUME_MUTE = 0xAD
_VK_VOLUME_DOWN = 0xAE
_VK_VOLUME_UP = 0xAF
_VK_MEDIA_PLAY_PAUSE = 0xB3


def resolve_settings_uri(topic: str) -> str:
    key = re.sub(r"[\s_\-]+", "", (topic or "").strip().lower())
    if key.startswith("ms-settings:"):
        return topic.strip()
    if key in SETTINGS_URI_MAP:
        return SETTINGS_URI_MAP[key]
    for k, uri in SETTINGS_URI_MAP.items():
        if k and k in key:
            return uri
    return "ms-settings:"


def _set_clipboard_text(text: str) -> bool:
    try:
        import win32clipboard
        import win32con

        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)
            return True
        finally:
            win32clipboard.CloseClipboard()
    except Exception:
        pass
    # Pure stdlib ctypes fallback (zero pywin32 dependency on fresh Windows installs, 64-bit pointer safe)
    try:
        import ctypes
        import ctypes.wintypes as wt

        user32 = ctypes.WinDLL("user32")
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
        kernel32.GlobalAlloc.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
        user32.SetClipboardData.argtypes = [wt.UINT, ctypes.c_void_p]
        user32.SetClipboardData.restype = ctypes.c_void_p

        raw = (text + "\x00").encode("utf-16-le")
        if not user32.OpenClipboard(0):
            return False
        try:
            user32.EmptyClipboard()
            hmem = kernel32.GlobalAlloc(0x0042, len(raw))  # GHND
            if not hmem:
                return False
            ptr = kernel32.GlobalLock(hmem)
            if not ptr:
                kernel32.GlobalFree(hmem)
                return False
            try:
                ctypes.memmove(ptr, raw, len(raw))
            finally:
                kernel32.GlobalUnlock(hmem)
            if not user32.SetClipboardData(13, hmem):  # CF_UNICODETEXT
                kernel32.GlobalFree(hmem)
                return False
            return True
        finally:
            user32.CloseClipboard()
    except Exception:
        return False


def _get_clipboard_text(max_chars: int = 800) -> str:
    try:
        import win32clipboard
        import win32con

        win32clipboard.OpenClipboard()
        try:
            if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                data = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
                return str(data or "")[:max_chars]
            return ""
        finally:
            win32clipboard.CloseClipboard()
    except Exception:
        pass
    try:
        import ctypes
        import ctypes.wintypes as wt

        user32 = ctypes.WinDLL("user32")
        kernel32 = ctypes.WinDLL("kernel32")
        user32.GetClipboardData.argtypes = [wt.UINT]
        user32.GetClipboardData.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]

        if not user32.OpenClipboard(0):
            return ""
        try:
            if not user32.IsClipboardFormatAvailable(13):
                return ""
            hmem = user32.GetClipboardData(13)
            if not hmem:
                return ""
            ptr = kernel32.GlobalLock(hmem)
            if not ptr:
                return ""
            try:
                return str(ctypes.wstring_at(ptr))[:max_chars]
            finally:
                kernel32.GlobalUnlock(hmem)
        finally:
            user32.CloseClipboard()
    except Exception:
        return ""


def execute_window_op(
    op: str,
    *,
    app: str = "",
    focus_window_fn: Callable[[str], tuple[bool, str]] | None = None,
    hotkey_fn: Callable[[list[str]], None],
    user32: Any = None,
) -> tuple[bool, str]:
    op_k = (op or "").strip().lower()
    if op_k not in WINDOW_OPS:
        return False, f"{tr('不支持的窗口操作: ')}{op}"
    if app and focus_window_fn is not None:
        ok_f, desc_f = focus_window_fn(app)
        if not ok_f:
            return False, desc_f
        time.sleep(0.12)

    if op_k in ("maximize", "minimize", "restore") and user32 is not None:
        hwnd = user32.GetForegroundWindow()
        if hwnd:
            cmd_map = {"maximize": 3, "minimize": 6, "restore": 9}  # SW_MAXIMIZE / SW_MINIMIZE / SW_RESTORE
            user32.ShowWindow(hwnd, cmd_map[op_k])
            return True, f"window:{op_k}"

    hk_map = {
        "maximize": ["win", "up"],
        "minimize": ["win", "down"],
        "restore": ["win", "down"],
        "close": ["alt", "f4"],
        "snap_left": ["win", "left"],
        "snap_right": ["win", "right"],
        "switch_prev": ["alt", "tab"],
        "show_desktop": ["win", "d"],
        "task_view": ["win", "tab"],
    }
    hotkey_fn(hk_map[op_k])
    time.sleep(0.08)
    return True, f"window:{op_k}"


def execute_browser_op(
    op: str,
    *,
    url: str = "",
    query: str = "",
    tab_index: int = 0,
    hotkey_fn: Callable[[list[str]], None],
    type_fn: Callable[[str], None],
    open_url_fn: Callable[[str], bool] | None = None,
) -> tuple[bool, str]:
    op_k = (op or "").strip().lower()
    if op_k not in BROWSER_OPS:
        return False, f"{tr('不支持的浏览器操作: ')}{op}"

    if op_k == "goto":
        target = (url or query or "").strip()
        if not target:
            return False, tr('缺少目标网址')
        if target.lower().startswith(("https://", "http://")) and open_url_fn is not None:
            if open_url_fn(target):
                return True, f"browser:goto:{target[:40]}"
        hotkey_fn(["ctrl", "l"])
        time.sleep(0.06)
        type_fn(target)
        time.sleep(0.04)
        hotkey_fn(["enter"])
        return True, f"browser:goto:{target[:40]}"

    if op_k == "find":
        q = (query or url or "").strip()
        hotkey_fn(["ctrl", "f"])
        time.sleep(0.08)
        if q:
            hotkey_fn(["ctrl", "a"])
            time.sleep(0.02)
            type_fn(q)
            time.sleep(0.04)
            hotkey_fn(["enter"])
        return True, f"browser:find:{q[:24]}"

    if op_k == "switch_tab":
        idx = max(1, min(9, int(tab_index or 1)))
        hotkey_fn(["ctrl", str(idx)])
        return True, f"browser:tab#{idx}"

    hk_map = {
        "new_tab": ["ctrl", "t"],
        "close_tab": ["ctrl", "w"],
        "reopen_tab": ["ctrl", "shift", "t"],
        "next_tab": ["ctrl", "tab"],
        "prev_tab": ["ctrl", "shift", "tab"],
        "back": ["alt", "left"],
        "forward": ["alt", "right"],
        "refresh": ["f5"],
    }
    hotkey_fn(hk_map[op_k])
    time.sleep(0.08)
    return True, f"browser:{op_k}"


def execute_system_op(
    op: str,
    *,
    value: str = "",
    hotkey_fn: Callable[[list[str]], None],
    send_vk_fn: Callable[[int, bool], None] | None = None,
    startfile_fn: Callable[[str], Any] | None = None,
) -> tuple[bool, str, str]:
    """Execute a high-level Windows system primitive. Returns (ok, detail, extra_note)."""
    op_k = (op or "").strip().lower()
    if op_k not in SYSTEM_OPS:
        return False, f"{tr('不支持的系统操作: ')}{op}", ""
    starter = startfile_fn or getattr(os, "startfile", None)

    if op_k == "settings":
        uri = resolve_settings_uri(value)
        if starter is None:
            return False, tr('当前平台不支持打开 Windows 设置'), ""
        starter(uri)
        return True, f"system:settings({uri})", ""

    if op_k == "explorer_path":
        raw_path = (value or "").strip() or os.path.expanduser("~")
        expanded = os.path.expandvars(os.path.expanduser(raw_path))
        if not os.path.exists(expanded):
            return False, f"{tr('路径不存在: ')}{expanded}", ""
        if starter is None:
            return False, tr('当前平台不支持打开资源管理器'), ""
        starter(expanded)
        return True, f"system:explorer({expanded[:48]})", ""

    if op_k == "clipboard_copy":
        hotkey_fn(["ctrl", "c"])
        time.sleep(0.08)
        copied = _get_clipboard_text(300)
        return True, "system:clipboard_copy", f"{tr('剪贴板内容: ')}{copied}" if copied else ""

    if op_k == "clipboard_paste":
        if value:
            _set_clipboard_text(value)
            time.sleep(0.04)
        hotkey_fn(["ctrl", "v"])
        return True, "system:clipboard_paste", ""

    if op_k == "clipboard_set":
        if _set_clipboard_text(value):
            return True, f"system:clipboard_set({len(value)} chars)", ""
        return False, tr('写入剪贴板失败'), ""

    if op_k == "clipboard_read":
        txt = _get_clipboard_text(600)
        return True, f"system:clipboard_read({len(txt)} chars)", f"{tr('剪贴板内容: ')}{txt or tr('(空)')}"

    vk_map = {
        "volume_up": _VK_VOLUME_UP,
        "volume_down": _VK_VOLUME_DOWN,
        "volume_mute": _VK_VOLUME_MUTE,
        "media_play_pause": _VK_MEDIA_PLAY_PAUSE,
    }
    if op_k in vk_map and send_vk_fn is not None:
        vk = vk_map[op_k]
        repeats = 3 if op_k in ("volume_up", "volume_down") else 1
        for _ in range(repeats):
            send_vk_fn(vk, False)
            time.sleep(0.02)
            send_vk_fn(vk, True)
            time.sleep(0.02)
        return True, f"system:{op_k}", ""

    return False, f"{tr('系统操作未完成: ')}{op_k}", ""
