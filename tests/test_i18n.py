"""Language switch RU/ZH: catalog coverage and no raw CJK in RU UI strings.

Never force QWENDIVE_LANG here: other test modules pin it with
``setdefault("zh")`` at import. This module drives the language through
``set_lang`` on a temporary settings file instead of the real profile.
"""
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from client import i18n  # noqa: E402
from client.i18n import tr, get_lang, set_lang, tr_lang  # noqa: E402
from client.i18n_catalog import RU as CATALOG  # noqa: E402


class I18nTests(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self._orig_path = i18n._SETTINGS_PATH
        self._orig_lang = i18n._lang
        i18n._SETTINGS_PATH = Path(self._tmp.name) / "settings.json"
        i18n._lang = None
        set_lang("ru", persist=False)

    def tearDown(self):
        i18n._lang = self._orig_lang
        i18n._SETTINGS_PATH = self._orig_path
        self._tmp.cleanup()

    def test_default_and_switch(self):
        self.assertEqual(get_lang(), "ru")
        set_lang("zh")
        self.assertEqual(get_lang(), "zh")
        set_lang("ru")
        self.assertEqual(get_lang(), "ru")

    def test_tr_ru_translates(self):
        self.assertEqual(tr("聆听中"), "Слушаю")
        self.assertEqual(tr("已打开{name}。").format(name="Блокнот"), "Открыл Блокнот.")

    def test_tr_zh_passthrough(self):
        set_lang("zh")
        self.assertEqual(tr("聆听中"), "聆听中")

    def test_tr_lang_independent(self):
        self.assertEqual(tr_lang("ru", "聆听中"), "Слушаю")
        self.assertEqual(tr_lang("zh", "聆听中"), "聆听中")

    def test_unknown_key_falls_back(self):
        self.assertEqual(tr("不存在的键123"), "不存在的键123")

    def test_catalog_no_cjk_values(self):
        """Every RU value must actually be Russian (no untranslated CJK left)."""
        import re
        bad = [k for k, v in CATALOG.items() if re.search(r"[\u4e00-\u9fff]", v)]
        self.assertEqual(bad, [], f"catalog values still contain CJK: {bad[:5]}")

    def test_key_user_facing_strings_covered(self):
        """Sample of user-facing literals from client and server must resolve to Russian."""
        import re
        samples = [
            "已停止", "正在处理：", "好的，已取消。", "聆听中", "没听清，请再说一次",
            "就绪 · 直接说话或按住右Alt", "异常: ", "已完成。", "步骤有点多，我先停一下，你可以直接告诉我接下来做什么。",
            "本地快捷键:{label}", "启动:{name}", "切换静音", "已保存。", "系统截图",
            "## QwenDive 使用反馈 · ", "口头不满", "执行失败", "选择目标", "未知",
        ]
        for s in samples:
            v = tr(s)
            self.assertFalse(re.search(r"[\u4e00-\u9fff]", v), f"untranslated CJK in tr({s!r}) -> {v!r}")

    def test_switch_persists_to_settings(self):
        import json
        set_lang("zh")
        data = json.loads(i18n._SETTINGS_PATH.read_text(encoding="utf-8"))
        self.assertEqual(data.get("lang"), "zh")
        i18n._lang = None  # re-read from the temp settings file
        self.assertEqual(get_lang(), "zh")
        set_lang("ru")
        data = json.loads(i18n._SETTINGS_PATH.read_text(encoding="utf-8"))
        self.assertEqual(data.get("lang"), "ru")


if __name__ == "__main__":
    unittest.main()
