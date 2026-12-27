"""Feedback uses only local enum signals. Tests never record user data."""
import os
os.environ.setdefault("QWENDIVE_LANG", "zh")  # these tests assert the Chinese source labels
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from client.feedback import FeedbackStore, feedback_signal, command_after_feedback
from server.approval import voice_decision


class FeedbackDetectionTests(unittest.TestCase):
    def test_consume_only_standalone_complaints(self):
        for text in ("太笨了", "你太傻了！", "你这啥也不会", "助手，你什么都不会。",
                     "你怎么这么笨啊", "你真笨", "你这也太不好用了吧", "你怎么那么傻呀？",
                     "QwenDive, you are useless!", "That didn't work."):
            self.assertEqual(feedback_signal(text), "pure", text)

    def test_complaint_does_not_mask_a_launch_or_stop(self):
        self.assertEqual(command_after_feedback("太笨了，打开我的编辑器"), "打开我的编辑器")
        self.assertEqual(command_after_feedback("你太傻了！停一下"), "停一下")
        self.assertEqual(command_after_feedback("搜索太笨了，打开第二个"), "搜索太笨了，打开第二个")

    def test_extract_only_explicit_requests_and_preserve_their_case(self):
        for text, expected in (
            ("太笨了帮我打开日历", "帮我打开日历"),
            ("助手，你太笨了，打开相册", "打开相册"),
            ("你怎么这么笨啊请帮我启动VS Code", "请帮我启动VS Code"),
            ("太傻了 打开提醒事项", "打开提醒事项"),
            ("你这也太慢了！先别动", "先别动"),
            ("千跃，太难用了，再搜索“跨平台 UI”", "再搜索“跨平台 UI”"),
        ):
            self.assertEqual(feedback_signal(text), "mixed", text)
            self.assertEqual(command_after_feedback(text), expected)

    def test_corrections_and_negative_instructions_are_not_rewritten(self):
        for text in ("你没按对，应该点第三个", "你刚刚选错了，打开下面那个",
                     "你操作错了，应该回到上一页", "你输入错了，别确认",
                     "太笨了，不要打开相册", "太难用了，打开日历都不会",
                     "太笨了，打开了一个错误窗口", "你真笨，启动相册失败了",
                     "你真笨，打开日历的时候", "太笨了，打开日历吗？"):
            self.assertEqual(feedback_signal(text), "mixed", text)
            self.assertEqual(command_after_feedback(text), text)

    def test_quoted_or_negated_phrases_are_never_extracted_as_commands(self):
        for text in ("“你怎么这么笨啊，打开相册”怎么翻译", "帮我输入‘太笨了帮我打开日历’",
                     "搜索太笨了，打开第二个", "太笨了，这句话什么意思", "太笨了，翻译这句话",
                     "太笨了，帮我打开日历这句话怎么翻译", "太傻了，这句歌词出自哪首歌",
                     "你太笨了这个词是什么意思", "你不是什么都不会", "你没点错，继续",
                     "你别说人家太傻了", "我怎么这么笨啊", "小云，写下你真笨"):
            self.assertEqual(feedback_signal(text), "", text)
            self.assertEqual(command_after_feedback(text), text)

    def test_complaint_cannot_authorize_a_pending_batch(self):
        for suffix in ("确认", "确认执行！", "批准", "同意", "执行", "可以", "行", "好", "好的", "OK", "yes"):
            self.assertTrue(voice_decision(suffix))
            for prefix in ("助手，你怎么这么笨啊！", "太难用了，", "That didn't work, "):
                text = prefix + suffix
                self.assertEqual(command_after_feedback(text), text)
                self.assertIsNone(voice_decision(command_after_feedback(text)), text)
        for text in ("太笨了，别执行", "你按错了，取消", "你太慢了，不同意"):
            self.assertIs(voice_decision(command_after_feedback(text)), False)

    def test_preserve_commands_corrections_and_stops(self):
        for text in ("太笨了，打开菜单", "你这啥也不会，停一下", "太傻了别动",
                     "按错了", "你又点错了，左边", "You clicked the wrong button",
                     "That didn't work, cancel"):
            self.assertEqual(feedback_signal(text), "mixed", text)
        for text in ("取消", "不要执行", "不是那个", "打开记事本", "输入你太笨了",
                     "搜索太傻了", "他说我啥也不会", "太笨了这句话怎么翻译",
                     "你不笨", "我太傻了", "Explain 'you are useless'"):
            self.assertEqual(feedback_signal(text), "", text)


class FeedbackStoreTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "feedback.db"
        self.store = FeedbackStore(self.path)

    def test_keep_intent_and_action_categories_only(self):
        secret = "unique-private-value"
        self.store.observe("打开" + secret)
        self.store.observe("搜索" + secret)
        self.store.batch([{"act": "type", "text": secret}, {"act": "wait"}],
                         {"ok": True, "win_ctx": {"foreground_title": secret}, "detail": secret})
        self.assertFalse(self.store.recent())
        self.assertEqual(self.store.observe("太笨了，重新打开" + secret), "mixed")
        self.store.outcome(secret, secret)
        self.assertFalse(self.store.record(secret))
        self.assertTrue(self.store.record())
        manual, mixed = self.store.recent()
        self.assertEqual((mixed.previous, mixed.task, mixed.action, mixed.result),
                         ("launch", "search", "type", "ok"))
        self.assertEqual((manual.action, manual.result), ("other", "unverified"))
        self.assertIn("启动应用 → 搜索", mixed.markdown())
        self.assertNotIn(secret.encode(), self.path.read_bytes())
        self.assertNotIn(secret, manual.markdown() + mixed.markdown())

    def test_repeated_failure_requires_consecutive_signals(self):
        actions = [{"act": "click", "x": 100}, {"act": "wait"}]
        failure = {"ok": False, "error": "输入批次超时"}
        for result in (failure, {"ok": True}, failure, {"ok": False, "error": "已急停"},
                       {"ok": False, "error": "已急停"}, failure):
            self.store.batch(actions, result)
        self.assertFalse(self.store.recent())
        self.store.batch(actions, failure)
        row, = self.store.recent()
        self.assertEqual((row.reason, row.action, row.result), ("repeat", "click", "timeout"))

    def test_launch_status_and_unverified_keypad(self):
        for status, expected in (("ambiguous", "ambiguous"), ("not_found", "not_found"),
                                 ("unavailable", "unavailable"), ("blocked", "blocked"),
                                 ("launched", "ok"), ("private-value", "failed")):
            self.store.batch([{"act": "open_app"}], {"launch_status": status})
            self.store.record()
            row = self.store.recent()[0]
            self.assertEqual((row.action, row.result), ("launch", expected))
        for _ in range(2):
            self.store.batch([{"act": "keypad", "keys": "private-value"}], {"ok": True, "verified": False})
        row = self.store.recent()[0]
        self.assertEqual((row.reason, row.action, row.result), ("repeat", "key", "unverified"))
        self.assertNotIn(b"private-value", self.path.read_bytes())

    def test_context_and_failure_window_expire(self):
        with patch("client.feedback.time.monotonic", return_value=0):
            self.store.observe("启动程序")
            self.store.outcome("launch", "not_found")
        with patch("client.feedback.time.monotonic", return_value=46):
            self.store.outcome("launch", "not_found")
            self.assertFalse(self.store.recent())
        with patch("client.feedback.time.monotonic", return_value=140):
            self.store.observe("不好使")
        row, = self.store.recent()
        self.assertEqual((row.task, row.action, row.result), ("", "", ""))

    def test_persist_opt_out_and_clear_without_reenabling(self):
        self.store.observe("太笨了")
        self.store.set_enabled(False)
        reopened = FeedbackStore(self.path)
        self.assertFalse(reopened.enabled)
        self.assertEqual(reopened.observe("你太傻了"), "pure")
        reopened.outcome("launch", "failed")
        reopened.outcome("launch", "failed")
        self.assertFalse(reopened.record())
        self.assertEqual(len(reopened.recent()), 1)
        reopened.clear()
        self.assertFalse(reopened.recent())
        self.assertFalse(FeedbackStore(self.path).enabled)
        reopened.set_enabled(True)
        reopened.record()
        self.assertEqual(reopened.recent()[0].action, "")

    def test_dedup_and_rate_limits(self):
        with patch("client.feedback.time.time", return_value=1000):
            self.store.observe("你太笨了")
            self.store.observe("太傻了")
            self.assertEqual(len(self.store.recent()), 1)
            for status in ("ok", "failed", "interrupted", "timeout", "not_found", "ambiguous", "unverified", ""):
                self.store.outcome("launch", status)
                self.store.record()
            self.assertEqual(len(self.store.recent()), 8)
        with patch("client.feedback.time.time", return_value=1061):
            self.assertTrue(self.store.record())

    @patch("client.feedback.MAX_EVENTS", 4)
    def test_event_count_and_age_bound(self):
        with patch("client.feedback.time.time") as clock:
            for n in range(6):
                clock.return_value = 1000 + n * 61
                self.store.record()
            self.assertEqual(len(self.store.recent()), 4)
            clock.return_value += 31 * 86400
            self.assertFalse(self.store.recent())

    def test_unavailable_database_does_not_break_speech(self):
        bad = FeedbackStore(self.path / "child.db")
        self.assertTrue(bad.unavailable)
        self.assertEqual(bad.observe("你这啥也不会"), "pure")
        self.assertFalse(bad.record())
        self.assertFalse(bad.recent())
