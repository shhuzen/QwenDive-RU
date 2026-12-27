"""UI localization for QwenDive (Russian / Chinese).

Source strings in the code stay Chinese; ``tr()`` maps them to the active
language. Language resolution order:
    QWENDIVE_LANG env  ->  ~/.qwendive/settings.json {"lang": "ru"|"zh"}  ->  "ru"
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

_PROFILE_DIR = Path.home() / ".qwendive"
_SETTINGS_PATH = _PROFILE_DIR / "settings.json"
LANGS = ("ru", "zh")
DEFAULT_LANG = "ru"
LANG_LABELS = {"ru": "Русский", "zh": "中文"}

_lang: str | None = None
_cache: dict[str, str] | None = None


def normalize_lang(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    v = value.strip().lower().replace("_", "-")
    if v.startswith("ru"):
        return "ru"
    if v.startswith("zh") or v in ("cn", "chinese", "中文"):
        return "zh"
    return None


def _read_settings() -> dict:
    try:
        data = json.loads(_SETTINGS_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_settings(patch: dict) -> None:
    try:
        _PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        data = _read_settings()
        data.update(patch)
        _SETTINGS_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def get_lang() -> str:
    global _lang
    if _lang is None:
        _lang = (
            normalize_lang(os.environ.get("QWENDIVE_LANG"))
            or normalize_lang(_read_settings().get("lang"))
            or DEFAULT_LANG
        )
    return _lang


def set_lang(lang: str, *, persist: bool = True) -> str:
    global _lang
    _lang = normalize_lang(lang) or DEFAULT_LANG
    if persist:
        _write_settings({"lang": _lang})
    return _lang


def _catalog() -> dict[str, str]:
    global _cache
    if _cache is None:
        try:
            from .i18n_catalog import RU
        except ImportError:
            from i18n_catalog import RU
        _cache = RU
    return _cache


def tr(text: str) -> str:
    """Translate a Chinese source string into the active UI language."""
    if not text or get_lang() == "zh":
        return text
    return _catalog().get(text, text)


def tr_lang(lang: str, text: str) -> str:
    if not text or normalize_lang(lang) == "zh":
        return text
    return _catalog().get(text, text)
