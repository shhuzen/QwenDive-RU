"""Local desktop shortcuts and installed application launches."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import re
import subprocess
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

if __package__:
    from .app_catalog import LaunchResult, installed_apps, prewarm_app_catalog
    from .i18n import tr
    from .launch_intent import (
        is_app_name, parse_launch_goal, parse_open_request, resolve_web_search, resolve_web_site,
    )
else:
    from app_catalog import LaunchResult, installed_apps, prewarm_app_catalog
    from i18n import tr
    from launch_intent import (
        is_app_name, parse_launch_goal, parse_open_request, resolve_web_search, resolve_web_site,
    )

user32 = ctypes.windll.user32
ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_WHEEL = 0x0800
KEYEVENTF_KEYUP = 0x0002

VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_PLAY_PAUSE = 0xB3
VK_SNAPSHOT = 0x2C

FAST_APP_MAP: dict[str, list[str] | str] = {
    "notepad": ["notepad.exe"],
    "记事本": ["notepad.exe"],
    "блокнот": ["notepad.exe"],
    "calc": ["calc.exe"],
    "calculator": ["calc.exe"],
    "计算器": ["calc.exe"],
    "калькулятор": ["calc.exe"],
    "msedge": "msedge.exe",
    "edge": "msedge.exe",
    "浏览器": "msedge.exe",
    "браузер": "msedge.exe",
    "microsoft edge": "msedge.exe",
    "chrom": "chrome.exe",
    "chrome": "chrome.exe",
    "谷歌浏览器": "chrome.exe",
    "хром": "chrome.exe",
    "гугл хром": "chrome.exe",
    "google chrome": "chrome.exe",
    "explorer": ["explorer.exe"],
    "文件管理器": ["explorer.exe"],
    "资源管理器": ["explorer.exe"],
    "我的电脑": ["explorer.exe"],
    "проводник": ["explorer.exe"],
    "этот компьютер": ["explorer.exe"],
    "мой компьютер": ["explorer.exe"],
    "cmd": ["cmd.exe"],
    "命令提示符": ["cmd.exe"],
    "командная строка": ["cmd.exe"],
    "powershell": ["powershell.exe"],
    "终端": ["powershell.exe"],
    "терминал": ["powershell.exe"],
    "повер шелл": ["powershell.exe"],
    "терминал powershell": ["powershell.exe"],
    "settings": "ms-settings:",
    "设置": "ms-settings:",
    "系统设置": "ms-settings:",
    "настройки": "ms-settings:",
    "параметры": "ms-settings:",
    "настройки системы": "ms-settings:",
    "taskmgr": ["taskmgr.exe"],
    "任务管理器": ["taskmgr.exe"],
    "диспетчер задач": ["taskmgr.exe"],
    "paint": ["mspaint.exe"],
    "画图": ["mspaint.exe"],
    "пейнт": ["mspaint.exe"],
    "паинт": ["mspaint.exe"],
}

VK_MAP: dict[str, int] = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "shift": 0x10, "ctrl": 0x11,
    "alt": 0x12, "esc": 0x1B, "space": 0x20, "pageup": 0x21, "pagedown": 0x22,
    "end": 0x23, "home": 0x24, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "delete": 0x2E, "win": 0x5B, "f4": 0x73, "f5": 0x74, "f11": 0x7A,
    "vol_mute": VK_VOLUME_MUTE, "vol_down": VK_VOLUME_DOWN, "vol_up": VK_VOLUME_UP,
    "media_play": VK_MEDIA_PLAY_PAUSE, "prtsc": VK_SNAPSHOT,
}
for _c in "abcdefghijklmnopqrstuvwxyz0123456789":
    VK_MAP[_c] = ord(_c.upper())


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("union", _UNION)]


def _tap_vk(vk: int, repeat: int = 1) -> None:
    for _ in range(repeat):
        arr = (_INPUT * 2)(
            _INPUT(type=INPUT_KEYBOARD, union=_UNION(ki=_KEYBDINPUT(vk, 0, 0, 0, 0))),
            _INPUT(type=INPUT_KEYBOARD, union=_UNION(ki=_KEYBDINPUT(vk, 0, KEYEVENTF_KEYUP, 0, 0))),
        )
        user32.SendInput(2, arr, ctypes.sizeof(_INPUT))
        if repeat > 1:
            time.sleep(0.015)


def _hotkey(keys: list[str]) -> None:
    vks = [VK_MAP[k] for k in keys if k in VK_MAP]
    if not vks:
        return
    for vk in vks:
        inp = _INPUT(type=INPUT_KEYBOARD, union=_UNION(ki=_KEYBDINPUT(vk, 0, 0, 0, 0)))
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))
        time.sleep(0.008)
    time.sleep(0.015)
    for vk in reversed(vks):
        inp = _INPUT(type=INPUT_KEYBOARD, union=_UNION(ki=_KEYBDINPUT(vk, 0, KEYEVENTF_KEYUP, 0, 0)))
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))
        time.sleep(0.008)


def _scroll(dy: int) -> None:
    inp = _INPUT(type=INPUT_MOUSE, union=_UNION(mi=_MOUSEINPUT(0, 0, ctypes.c_uint32(dy).value, MOUSEEVENTF_WHEEL, 0, 0)))
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))


def launch_known_app(spec: str) -> bool:
    """Handle fixed aliases and explicit web navigation; never accept arbitrary URI schemes."""
    key = spec.strip().lower()
    target = FAST_APP_MAP.get(key)
    if key.startswith(("https://", "http://")):
        try:
            url = urlsplit(key)
            if not url.hostname or url.username is not None or any(c.isspace() for c in key):
                return False
        except ValueError:
            return False
        target = spec.strip()
    if target is None:
        return False
    if isinstance(target, str):
        os.startfile(target)
    else:
        subprocess.Popen(target, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


def launch_local_app(name: str) -> LaunchResult:
    """Launch mapped local apps, installed Start Menu apps, or well-known site aliases."""
    name = name.strip()
    if not is_app_name(name):
        return LaunchResult("blocked", "")
    if name.lower() in FAST_APP_MAP:
        try:
            launch_known_app(name)
        except (OSError, ValueError):
            return LaunchResult("failed", name)
        return LaunchResult("launched", name)
    res = installed_apps.launch(name)
    if res.status == "launched":
        return res
    site_url = resolve_web_site(name)
    if site_url:
        try:
            if launch_known_app(site_url):
                return LaunchResult("launched", name)
        except (OSError, ValueError):
            return LaunchResult("failed", name)
    return res


@dataclass
class ShortcutResult:
    matched: bool
    label: str = ""
    speak: str = ""
    elapsed_ms: float = 0.0
    launch: LaunchResult | None = None


# Strip polite wake prefixes so "QwenDive 帮我打开计算器" matches cleanly!
_PREFIX_RE = re.compile(
    r"^(?:hey\s*)?(?:qwendive|skydive|千跃|问跃|天问|小云|助手|请|麻烦|帮我|给我|帮忙|能不能|可以|把|一下|"
    r"квендайв|кьюэндайв|скайдайв|ассистент|помощник|пожалуйста|плиз|будь\s+добр(?:а|ы)?|"
    r"можешь|можете|помоги(?:те)?|подскажи(?:те)?|давай(?:те)?|мне|нам|сейчас|быстро|"
    r"ты|вы|ну|а|слушай(?:те)?)[\s,]+",
    re.I,
)
_SUFFIX_RE = re.compile(r"(?:吧|啊|呀|一下|好吗|行吗|谢谢|了|пожалуйста|плиз|пжлст|сейчас|быстренько|поскорее)+\s*$", re.I)


def _normalize_cmd(text: str) -> str:
    s = re.sub(r"[\s，。！？、,.!?;；：:]+", "", text.strip()).lower()
    prev = None
    while prev != s:
        prev = s
        s = _PREFIX_RE.sub("", s)
        s = _SUFFIX_RE.sub("", s)
    return s


def try_execute_local_shortcut(text: str, annotate_only: bool = False) -> ShortcutResult:
    """Handle simple local actions and direct website/search launches; leave compound visual tasks to the gateway."""
    if annotate_only:
        return ShortcutResult(matched=False)

    t0 = time.perf_counter()
    raw = text.strip()

    # 1. Instant direct web search ("打开B站搜索何子桥" / "搜索何子桥，打开B站" / "百度搜XXX")
    ws = resolve_web_search(raw)
    if ws is not None:
        site_label, q, url, has_followup = ws
        if not has_followup:
            try:
                if launch_known_app(url):
                    return ShortcutResult(
                        True,
                        tr("{site}搜索:{q}").format(site=site_label, q=q),
                        tr("已打开{site}搜{q}。").format(site=site_label, q=q[:10]),
                        (time.perf_counter() - t0) * 1000.0,
                    )
            except (OSError, ValueError):
                pass

    # 2. Local app or well-known website launch ("打开计算器" / "打开B站")
    # If not found locally, return matched=False so the gateway VLM can still handle it!
    name = parse_open_request(raw)
    if name:
        result = launch_local_app(name)
        if result.status == "launched":
            return ShortcutResult(
                True,
                tr("启动:{name}").format(name=result.name),
                tr("已打开{name}。").format(name=result.name),
                (time.perf_counter() - t0) * 1000.0,
                result,
            )
        return ShortcutResult(matched=False)

    cmd = _normalize_cmd(raw)
    if not cmd or len(cmd) > 28:
        return ShortcutResult(matched=False)

    # Volume & media controls
    if cmd in ("静音", "取消静音", "声音关掉", "关声音", "静音电脑",
               "выключизвук", "отключизвук", "убавьзвукнаглухо", "беззвучныйрежим", "беззвучно",
               "выключитьзвук", "отключитьзвук", "заглушизвук", "вырубизвук", "немойрежим", "тишина"):
        _tap_vk(VK_VOLUME_MUTE)
        return ShortcutResult(True, tr("切换静音"), tr("已切换静音。"), (time.perf_counter() - t0) * 1000.0)
    if cmd in ("音量调大", "声音大一点", "大声点", "调大音量", "声音放大", "加音量",
               "сделайгромче", "сделатьгромче", "громче", "погромче", "прибавьзвук", "прибавьгромкость",
               "увеличьгромкость", "увеличьзвук", "увеличитьгромкость", "увеличитьзвук", "добавьзвук",
               "громкостьвыше", "поднимигромкость", "звукпогромче", "громчезвук"):
        _tap_vk(VK_VOLUME_UP, repeat=5)
        return ShortcutResult(True, tr("音量+10%"), tr("音量调大了。"), (time.perf_counter() - t0) * 1000.0)
    if cmd in ("音量调小", "声音小一点", "小声点", "调小音量", "声音放小", "减音量",
               "сделайтише", "сделатьтише", "тише", "потише", "убавьзвук", "убавьгромкость",
               "уменьшигромкость", "уменьшизвук", "уменьшитьгромкость", "уменьшитьзвук", "сбавьзвук",
               "громкостьниже", "опустигромкость", "звуктише"):
        _tap_vk(VK_VOLUME_DOWN, repeat=5)
        return ShortcutResult(True, tr("音量-10%"), tr("音量调小了。"), (time.perf_counter() - t0) * 1000.0)
    if cmd in ("暂停播放", "继续播放", "播放暂停",
               "паузавоспроизведения", "поставьнапаузу", "поставитьнапаузу", "остановиплеер",
               "продолжитьвоспроизведение", "продолживоспроизведение", "продолжиплеер", "возобнови",
               "возобновитьвоспроизведение", "плейпауза", "паузаплеер", "плейилипауза"):
        _tap_vk(VK_MEDIA_PLAY_PAUSE)
        return ShortcutResult(True, tr("播放/暂停"), tr("好的。"), (time.perf_counter() - t0) * 1000.0)

    # Scrolling
    if cmd in ("往下滑", "向下滚动", "往下滚", "下一页", "往下翻",
               "прокрутивниз", "прокрутитьвниз", "пролистнивниз", "пролистатьвниз", "листнивниз",
               "вниз", "опустиниже", "скроллвниз", "прокрутиниже", "следующаястраница", "внизстраницы"):
        _scroll(-540)
        return ShortcutResult(True, tr("向下滚动"), "", (time.perf_counter() - t0) * 1000.0)
    if cmd in ("往上滑", "向上滚动", "往上滚", "上一页", "往上翻",
               "прокрутивверх", "прокрутитьвверх", "пролистнивверх", "пролистатьвверх", "листнивверх",
               "вверх", "поднимивыше", "скроллвверх", "прокрутивыше", "предыдущаястраница", "вверхстраницы"):
        _scroll(540)
        return ShortcutResult(True, tr("向上滚动"), "", (time.perf_counter() - t0) * 1000.0)
    if cmd in ("滑到底部", "滚到底部", "去最下面",
               "всамыйниз", "прокрутидоконца", "пролистайдоконца", "прокрутитьдоконца",
               "доконца", "вконец", "вниздоконца", "скроллдоконца", "перейдивниз"):
        _hotkey(["end"])
        return ShortcutResult(True, tr("跳到底部"), "", (time.perf_counter() - t0) * 1000.0)
    if cmd in ("回到顶部", "滚到顶部", "去最上面",
               "всамыйверх", "прокрутидоначала", "пролистайдоначала", "прокрутитьдоначала",
               "доначала", "вначало", "наверх", "скроллнаверх", "перейдивверх", "вверхдоначала"):
        _hotkey(["home"])
        return ShortcutResult(True, tr("回到顶部"), "", (time.perf_counter() - t0) * 1000.0)

    # Instant editing / window hotkeys
    hotkeys: dict[str, tuple[list[str], str, str]] = {
        "复制": (["ctrl", "c"], "复制", ""),
        "скопируй": (["ctrl", "c"], "复制", ""),
        "скопировать": (["ctrl", "c"], "复制", ""),
        "粘贴": (["ctrl", "v"], "粘贴", ""),
        "вставь": (["ctrl", "v"], "粘贴", ""),
        "вставить": (["ctrl", "v"], "粘贴", ""),
        "剪切": (["ctrl", "x"], "剪切", ""),
        "вырежи": (["ctrl", "x"], "剪切", ""),
        "вырезать": (["ctrl", "x"], "剪切", ""),
        "全选": (["ctrl", "a"], "全选", ""),
        "выделивсё": (["ctrl", "a"], "全选", ""),
        "выделивсе": (["ctrl", "a"], "全选", ""),
        "выделитьвсё": (["ctrl", "a"], "全选", ""),
        "выделитьвсе": (["ctrl", "a"], "全选", ""),
        "撤销": (["ctrl", "z"], "撤销", ""),
        "撤回": (["ctrl", "z"], "撤销", ""),
        "отменидействие": (["ctrl", "z"], "撤销", ""),
        "отменитьдействие": (["ctrl", "z"], "撤销", ""),
        "откати": (["ctrl", "z"], "撤销", ""),
        "откатить": (["ctrl", "z"], "撤销", ""),
        "保存": (["ctrl", "s"], "保存", "已保存。"),
        "сохрани": (["ctrl", "s"], "保存", "已保存。"),
        "сохранить": (["ctrl", "s"], "保存", "已保存。"),
        "刷新": (["f5"], "刷新", ""),
        "обнови": (["f5"], "刷新", ""),
        "обновить": (["f5"], "刷新", ""),
        "刷新页面": (["ctrl", "r"], "刷新页面", ""),
        "обновистраницу": (["ctrl", "r"], "刷新页面", ""),
        "обновитьстраницу": (["ctrl", "r"], "刷新页面", ""),
        "перезагрузистраницу": (["ctrl", "r"], "刷新页面", ""),
        "全屏": (["f11"], "切换全屏", ""),
        "развернинавесьэкран": (["f11"], "切换全屏", ""),
        "навесьэкран": (["f11"], "切换全屏", ""),
        "вовесвесьэкран": (["f11"], "切换全屏", ""),
        "退出全屏": (["f11"], "退出全屏", ""),
        "выйдиизполноэкрана": (["f11"], "退出全屏", ""),
        "выйтиизполноэкрана": (["f11"], "退出全屏", ""),
        "выходизполноэкрана": (["f11"], "退出全屏", ""),
        "回到桌面": (["win", "d"], "显示桌面", "已回到桌面。"),
        "显示桌面": (["win", "d"], "显示桌面", "已回到桌面。"),
        "свернивсё": (["win", "d"], "显示桌面", "已回到桌面。"),
        "свернутьвсё": (["win", "d"], "显示桌面", "已回到桌面。"),
        "свернутьвсе": (["win", "d"], "显示桌面", "已回到桌面。"),
        "свернивсе": (["win", "d"], "显示桌面", "已回到桌面。"),
        "свернутьокна": (["win", "d"], "显示桌面", "已回到桌面。"),
        "покажирабочийстол": (["win", "d"], "显示桌面", "已回到桌面。"),
        "нарабочийстол": (["win", "d"], "显示桌面", "已回到桌面。"),
        "切换窗口": (["alt", "tab"], "切换窗口", ""),
        "上一个窗口": (["alt", "tab"], "切换窗口", ""),
        "переключиокно": (["alt", "tab"], "切换窗口", ""),
        "переключиокна": (["alt", "tab"], "切换窗口", ""),
        "следующееокно": (["alt", "tab"], "切换窗口", ""),
        "смениокно": (["alt", "tab"], "切换窗口", ""),
        "другоеокно": (["alt", "tab"], "切换窗口", ""),
        "关闭标签页": (["ctrl", "w"], "关闭标签页", ""),
        "закройвкладку": (["ctrl", "w"], "关闭标签页", ""),
        "закрытьвкладку": (["ctrl", "w"], "关闭标签页", ""),
        "新建标签页": (["ctrl", "t"], "新建标签页", ""),
        "новаявкладка": (["ctrl", "t"], "新建标签页", ""),
        "новуювкладку": (["ctrl", "t"], "新建标签页", ""),
        "откройновуювкладку": (["ctrl", "t"], "新建标签页", ""),
        "恢复标签页": (["ctrl", "shift", "t"], "恢复标签页", "已恢复刚关的标签页。"),
        "вернивкладку": (["ctrl", "shift", "t"], "恢复标签页", "已恢复刚关的标签页。"),
        "восстановизакрытуювкладку": (["ctrl", "shift", "t"], "恢复标签页", "已恢复刚关的标签页。"),
        "откройзакрытуювкладку": (["ctrl", "shift", "t"], "恢复标签页", "已恢复刚关的标签页。"),
        "截屏": (["win", "shift", "s"], "系统截图", "已打开截图工具。"),
        "截图": (["win", "shift", "s"], "系统截图", "已打开截图工具。"),
        "сделайскриншот": (["win", "shift", "s"], "系统截图", "已打开截图工具。"),
        "скриншот": (["win", "shift", "s"], "系统截图", "已打开截图工具。"),
        "снимиэкран": (["win", "shift", "s"], "系统截图", "已打开截图工具。"),
        "сделайснимокэкрана": (["win", "shift", "s"], "系统截图", "已打开截图工具。"),
        "захватиэкран": (["win", "shift", "s"], "系统截图", "已打开截图工具。"),
    }
    if cmd in hotkeys:
        ks, lbl, spk = hotkeys[cmd]
        _hotkey(ks)
        return ShortcutResult(
            True,
            tr("本地快捷键:{label}").format(label=tr(lbl)),
            tr(spk),
            (time.perf_counter() - t0) * 1000.0,
        )

    return ShortcutResult(matched=False)
