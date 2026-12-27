"""Tests for Windows UIPI privilege-boundary detection and frame-safe physical clicks."""
from __future__ import annotations

import os
os.environ.setdefault("QWENDIVE_LANG", "zh")  # error text asserted below is the Chinese source string
import sys
import threading
import unittest
from unittest.mock import Mock, patch


@unittest.skipUnless(sys.platform == "win32", "Windows input executor")
class UIPIInputTests(unittest.TestCase):
    def test_uipi_blocked_window_reports_clear_error_instead_of_silent_drop(self):
        from client import qwendive_app as app

        move = Mock()
        send_mouse = Mock()
        with patch.multiple(
            app,
            get_screen_size=lambda: (1920, 1080),
            get_window_context=lambda **kw: {},
            is_failsafe_corner=lambda: False,
            _target_hwnd_for_point=lambda px, py: 99999,
            is_uipi_blocked=lambda hwnd: hwnd == 99999,
            move_cursor_smooth=move,
            _send_mouse=send_mouse,
        ):
            res = app.execute_action_batch(
                [{"act": "click", "x": 500, "y": 500}],
                threading.Event(),
            )
        self.assertFalse(res["ok"])
        self.assertTrue(res.get("uipi_blocked"))
        self.assertIn("管理员权限", res.get("error", ""))
        move.assert_not_called()
        send_mouse.assert_not_called()

    def test_non_blocked_click_uses_hover_settle_and_frame_safe_hold(self):
        from client import qwendive_app as app

        sleeps: list[float] = []
        buttons: list[tuple[str, bool]] = []
        with patch.multiple(
            app,
            get_screen_size=lambda: (1920, 1080),
            get_window_context=lambda **kw: {},
            is_failsafe_corner=lambda: False,
            _target_hwnd_for_point=lambda px, py: 12345,
            is_uipi_blocked=lambda hwnd: False,
            move_cursor_smooth=Mock(),
            _button=lambda btn, up: buttons.append((btn, up)),
        ), patch.object(app.time, "sleep", side_effect=lambda s: sleeps.append(s)):
            res = app.execute_action_batch(
                [{"act": "click", "x": 500, "y": 500}],
                threading.Event(),
            )
        self.assertTrue(res["ok"])
        self.assertEqual(buttons, [("left", False), ("left", True)])
        # Verify hover settle + >16.6ms (60Hz frame) press hold
        self.assertTrue(any(s >= 0.04 for s in sleeps), f"Expected >=40ms hold, got {sleeps}")


if __name__ == "__main__":
    unittest.main()
