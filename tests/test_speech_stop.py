"""Stop/restart races with fake audio, desktop and gateway only."""
import os
os.environ.setdefault("QWENDIVE_LANG", "zh")  # transcript fixtures below use Chinese source strings
import asyncio
import json
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch


@unittest.skipUnless(sys.platform == "win32", "Windows client")
class SpeechStopTests(unittest.TestCase):
    def setUp(self):
        from client import qwendive_app as app
        self.app = app
        mocks = patch.multiple(
            app, **{name: Mock() for name in (
                "LocalMemoryStore", "FeedbackStore", "LocalSenseVoiceEngine", "create_edge_asr_engine", "LocalSileroVAD",
                "InstantWindowsSpeaker", "BackgroundSubtaskRunner", "prewarm_app_catalog",
                "get_window_context", "try_execute_local_shortcut", "execute_action_batch",
                "user32", "_send_vk",
            )},
        )
        mocks.start()
        self.addCleanup(mocks.stop)
        overlay = Mock(draw_mode=False)
        overlay.has_user_strokes.return_value = False
        self.worker = app.QwenDiveWorker("wss://unused", "unused", overlay)
        self.worker.session_active.set()
        self.worker.memory.recent_summary.return_value = []
        self.worker.feedback.observe.return_value = None
        app.get_window_context.return_value = {}
        app.try_execute_local_shortcut.return_value = None
        self.result = SimpleNamespace(
            text="下一条指令", voiceprint_pass=True, is_non_speech_event=False,
            embedding=None, voiceprint_zone="owner", voiceprint_score=0.9,
            asr_ms=10, aed_tags=[], emotion="",
        )
        self.worker.edge_asr.transcribe_and_verify.return_value = self.result

    def pending(self):
        items = []
        while not self.worker.out_q.empty():
            epoch, entry = self.worker.out_q.get_nowait()
            self.assertEqual(epoch, self.worker._speech_epoch)
            items.append(entry)
        return items

    def test_pure_complaint_is_consumed_and_mixed_keeps_task(self):
        self.result.text = "太笨了"
        self.worker.feedback.observe.return_value = "pure"
        self.worker._process_local_utterance(None, 0.3)
        self.assertFalse(self.pending())
        self.app.try_execute_local_shortcut.assert_not_called()
        self.result.text = "太笨了，打开素材管理器"
        self.worker.feedback.observe.return_value = "mixed"
        self.worker._gateway_launch = True
        self.worker._process_local_utterance(None, 0.3)
        self.assertEqual(self.pending()[0]["text"], "打开素材管理器")
        self.app.try_execute_local_shortcut.assert_not_called()

    def test_final_interrupt_precedes_shortcuts_and_keeps_literal_content(self):
        w = self.worker
        w.active_lanes_count = 1
        for request in ("搜索停车场", "输入“别再点击了”", "打开停车助手", "请搜索如何取消订阅"):
            self.result.text = request
            w._process_local_utterance(None, 0.3)
            events = self.pending()
            self.assertEqual([(a["type"], a["text"]) for a in events], [("local_transcript", request)])
        for request in ("你别再操作了", "暂停当前任务", "把手头的任务停下来"):
            self.result.text = request
            w._process_local_utterance(None, 0.3)
            self.assertEqual(self.pending(), [{"type": "manual_barge_in"}])
            self.assertTrue(w.abort_ev.is_set())
        self.app.try_execute_local_shortcut.assert_not_called()

    def test_feedback_plus_wake_word_keeps_addressing(self):
        w = self.worker
        w.listen_mode = "wake"
        w._gateway_launch = True
        w.feedback.observe.return_value = "mixed"
        self.result.text = "助手，你太笨了，打开日历"
        w._process_local_utterance(None, 0.3)
        self.assertEqual(self.pending()[0]["text"], "千跃，打开日历")

    def test_stop_has_priority_even_with_a_full_queue(self):
        w = self.worker
        old = w._speech_epoch
        w._asr_q.put_nowait((old, object(), 0.4))
        w.enqueue({"type": "config", "annotate_only": True})
        w.enqueue({"type": "approval_decision", "approved": True})
        while not w.out_q.full():
            w.enqueue({"type": "local_transcript", "text": "old"})
        w.trigger_stop()
        w.enqueue({"type": "local_transcript_partial", "text": "late"}, epoch=old)
        w.trigger_stop(epoch=old)  # Late partial recognizing Stop a second time.
        self.assertTrue(w.abort_ev.is_set())
        self.assertTrue(w._asr_q.empty())
        self.assertEqual(self.pending(), [
            {"type": "manual_barge_in"}, {"type": "config", "annotate_only": True},
        ])

    def test_inflight_asr_cannot_execute_shortcut_after_stop(self):
        w = self.worker

        def finish(*args, **kw):
            w.trigger_stop()
            return self.result

        w.edge_asr.transcribe_and_verify.side_effect = finish
        w._process_local_utterance(None, 0.3)
        self.app.try_execute_local_shortcut.assert_not_called()
        w.feedback.observe.assert_not_called()
        self.assertEqual(self.pending(), [{"type": "manual_barge_in"}])

    def test_stop_during_context_capture_preserves_only_new_speech(self):
        w = self.worker
        self.app.get_window_context.side_effect = lambda **kw: w.trigger_stop() or {}
        w._process_local_utterance(None, 0.3)
        self.app.get_window_context.side_effect = None
        w._process_local_utterance(None, 0.3)
        items = self.pending()
        self.assertEqual([x["type"] for x in items], ["manual_barge_in", "local_transcript"])
        self.assertEqual(list(w._utterances), [items[-1]["utt_id"]])

    def test_standby_invalidates_transcriptions_even_if_reactivated(self):
        w = self.worker
        epoch = w._speech_epoch
        w._asr_q.put_nowait((epoch, object(), 0.3))
        w.enqueue({"type": "local_transcript"})
        w.set_active(False)
        w.feedback.reset_context.assert_called_once()
        self.assertTrue(w.out_q.empty() and w._asr_q.empty())
        w.set_active(True)
        w._process_local_utterance(None, 0.3, epoch)
        self.app.try_execute_local_shortcut.assert_not_called()
        self.assertEqual([i["type"] for i in self.pending()], ["config"])

    def test_stop_mid_sentence_discards_buffer_and_tail_until_the_next_pause(self):
        w, app = self.worker, self.app
        w.local_vad.is_speech_frame.return_value = False
        w.edge_asr.ready = False
        now = [1.0]

        class FakeStream:
            def __init__(self, callback, **kw):
                self.callback = callback

            def __enter__(self):
                def feed(level, count):
                    audio = app.np.full((512, 1), level, dtype=app.np.int16)
                    for _ in range(count):
                        now[0] += 0.032
                        self.callback(audio, 512, None, None)

                feed(4000, 6)
                w.trigger_stop()
                feed(4000, 10)
                feed(0, 12)
                feed(2000, 5)
                feed(0, 12)
                w._stop_all = True

            def __exit__(self, *args):
                pass

        with patch.object(app.sd, "InputStream", FakeStream), patch.object(
            app.time, "perf_counter", side_effect=lambda: now[0],
        ):
            w._run_local_edge_mic()
        self.assertEqual(w._asr_q.qsize(), 1)
        epoch, audio, _ = w._asr_q.get_nowait()
        self.assertEqual(epoch, w._speech_epoch)
        self.assertEqual(audio.max(), 2000 / 32768)

    def test_stop_ack_does_not_drop_subsequent_audio_or_execute_an_old_batch(self):
        w = self.worker
        sent = []

        class Socket:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def send(self, raw):
                sent.append(json.loads(raw))

            async def __aiter__(self):
                w.trigger_stop()
                w.enqueue({"type": "local_transcript", "text": "new"}, epoch=w._speech_epoch)
                yield json.dumps({"type": "exec_batch", "req_id": "old", "actions": []})
                yield json.dumps({"type": "barge_in", "reason": "user_esc"})
                for _ in range(50):
                    await asyncio.sleep(0.005)
                    if len(sent) == 2:
                        break
                w._stop_all = True

        with patch.object(self.app.websockets, "connect", return_value=Socket()):
            asyncio.run(w._ws_main())
        self.app.execute_action_batch.assert_not_called()
        self.assertEqual(sent, [{"type": "manual_barge_in"}, {"type": "local_transcript", "text": "new"}])

    def test_keypad_escape_is_serialized_and_real_escape_still_stops(self):
        w = self.worker
        w.ai_playing = True
        pulses = []

        def record(vk, up=False):
            pulses.append((vk, up, w._keypad_escape.locked()))

        self.app._send_vk.side_effect = record
        w._clear_keypad(lambda: None)
        self.assertEqual(pulses, [(27, False, True), (27, True, True)])
        self.assertFalse(w._keypad_escape.locked())

        def poll(vk):
            w._stop_all = True
            return 0x8000 if vk == 27 else 0

        self.app.user32.GetAsyncKeyState.side_effect = poll
        w._run_hotkey_watcher()
        self.assertEqual(self.pending(), [{"type": "manual_barge_in"}])
