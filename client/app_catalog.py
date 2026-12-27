"""Read the Windows Start menu's AppsFolder in the background, keeping it local."""
from __future__ import annotations

import ntpath
import os
import re
import subprocess
import threading
import time
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

if __package__:
    from .i18n import tr  # noqa: E402
else:
    from i18n import tr  # noqa: E402

if __package__:
    from .launch_intent import is_app_name
else:
    from launch_intent import is_app_name


@dataclass(frozen=True)
class LaunchResult:
    status: str
    name: str
    candidates: tuple[str, ...] = ()

    @property
    def message(self) -> str:
        if self.status == "ambiguous":
            if self.candidates == (self.name,):
                return f"{tr('找到多个同名的')}{self.name}{tr('，请在开始菜单中选择。')}"
            return f"{tr('找到相似应用 ')}{'、'.join(self.candidates)}{tr('。请说“打开”加完整名称。')}"
        return {
            "launched": f"{tr('已请求启动')}{self.name}。",
            "not_found": f"{tr('开始菜单中没找到')}{self.name}{tr('。请核对应用名称。')}",
            "unavailable": tr('暂时无法读取开始菜单，请稍后重试。'),
            "blocked": tr('请只提供本机应用名称。'),
            "failed": f"{tr('未能启动')}{self.name}{tr('，请检查应用是否仍可用。')}",
        }[self.status]


@dataclass(frozen=True)
class AppEntry:
    name: str
    target: str


_PACKAGE_ID = re.compile(r"[a-zA-Z0-9._-]+![a-zA-Z0-9._-]+")
_EXCLUDED_EXE = re.compile(
    r"install|setup|unins|update|upgrade|repair|^(?:cmd|powershell|pwsh|wscript|cscript|"
    r"rundll32|regsvr32|mshta|msiexec)\.exe$", re.I,
)


def _registered_app(name: str, app_id: str, package: str, target: str, args: str) -> AppEntry | None:
    # Only accept Shell-registered packaged apps or argument-free local executables.
    # Do not run arbitrary .lnk / .url files, protocol handlers or shortcut arguments.
    if not is_app_name(name) or args:
        return None
    if package:
        if _PACKAGE_ID.fullmatch(app_id) and app_id.startswith(package + "!"):
            return AppEntry(name, "shell:AppsFolder\\" + app_id)
    elif (re.fullmatch(r'[a-zA-Z]:\\[^:*?"<>|]+\.exe', target, re.I)
          and not _EXCLUDED_EXE.search(ntpath.basename(target))):
        return AppEntry(name, target)
    return None


def _read_apps() -> tuple[AppEntry, ...]:
    import comtypes.client

    comtypes.CoInitialize()
    try:
        shell = comtypes.client.CreateObject("Shell.Application", dynamic=True)
        folder = shell.NameSpace("shell:AppsFolder")
        apps = []
        for item in folder.Items():
            try:
                entry = _registered_app(
                    item.Name, item.Path or "",
                    item.ExtendedProperty("System.AppUserModel.PackageFamilyName") or "",
                    item.ExtendedProperty("System.Link.TargetParsingPath") or "",
                    item.ExtendedProperty("System.Link.Arguments") or "",
                )
                if entry:
                    apps.append(entry)
            except (OSError, AttributeError, TypeError, comtypes.COMError):
                continue  # A broken shortcut must not hide the other applications.
        return tuple(apps)
    finally:
        comtypes.CoUninitialize()


def _key(name: str) -> str:
    return re.sub(r"[\s._·-]+", "", unicodedata.normalize("NFKC", name).casefold())


def _suggest(query: str, apps: tuple[AppEntry, ...]) -> tuple[str, ...]:
    scores = {}
    for app in apps:
        label = _key(app.name)
        matcher = SequenceMatcher(None, query, label, autojunk=False)
        score = matcher.ratio()
        if score >= .6 or (len(query) >= 2 and query in label):
            scores[app.name] = score
    return tuple(sorted(scores, key=scores.get, reverse=True)[:3])


class AppCatalog:
    """Serve immutable snapshots. Never block the speech worker on Shell COM."""

    def __init__(self) -> None:
        self._apps: tuple[AppEntry, ...] | None = None
        self._lock = threading.Lock()
        self._loading = False
        self._refresh_at = 0.0

    def prewarm(self) -> None:
        with self._lock:
            if self._loading or time.monotonic() < self._refresh_at:
                return
            self._loading = True
            threading.Thread(target=self._refresh, name="StartMenuIndex", daemon=True).start()

    def _refresh(self) -> None:
        try:
            apps = _read_apps()
        except Exception:
            # Missing COM support or a locked-down desktop. Never fall through to web search.
            apps = None
        with self._lock:
            self._apps = apps
            self._refresh_at = time.monotonic() + (300 if apps is not None else 10)
            self._loading = False

    def launch(self, name: str) -> LaunchResult:
        if not is_app_name(name):
            return LaunchResult("blocked", "")
        self.prewarm()
        apps = self._apps
        if apps is None:
            return LaunchResult("unavailable", name)
        key = _key(name)
        exact = {app.target.casefold(): app for app in apps if _key(app.name) == key}
        if len(exact) > 1:
            return LaunchResult("ambiguous", name, (name,))
        if not exact:
            candidates = _suggest(key, apps)
            if candidates:
                return LaunchResult("ambiguous", name, candidates)
            return LaunchResult("not_found", name)
        app = next(iter(exact.values()))
        try:
            if app.target.startswith("shell:AppsFolder\\"):
                os.startfile(app.target)
            else:
                subprocess.Popen([app.target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, ValueError):
            return LaunchResult("failed", app.name)
        return LaunchResult("launched", app.name)


installed_apps = AppCatalog()
prewarm_app_catalog = installed_apps.prewarm
