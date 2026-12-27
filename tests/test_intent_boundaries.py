"""Cross-layer checks. Speech content stays separate from commands at every stage."""
import asyncio
import json
import os
import sys
import unittest
from unittest.mock import AsyncMock, Mock, patch

# These tests check the upstream full-duplex semantics (actuator + qa in
# parallel). Production on a single-slot local model runs QWENDIVE_MAX_LANES=1;
# pin 2 here so the .env value cannot shrink the lane manager under test.
os.environ.setdefault("QWENDIVE_MAX_LANES", "2")

from client.feedback import feedback_signal, command_after_feedback
from client.stop_intent import is_stop_intent
from server.approval import voice_decision
from server.desktop_policy import search_term
from server.duplex_lanes import classify_duplex_intent
from server.utterance import parse_request
from server.voice_pipeline import has_early_preempt


class SentenceTests(unittest.TestCase):
    def test_payload_words_never_cancel_correct_or_grant(self):
        for prefix in ("请在当前页面搜索", "请你帮我搜一下", "在备注中输入", "帮我输入", "写下", "search ", "type "):
            for payload in ("取消订阅", "停一下", "你错了", "别再点了", "确认执行", "你怎么这么笨啊", "stop now"):
                text = prefix + "“" + payload + "”"
                with self.subTest(text=text):
                    self.assertIsNone(voice_decision(text))
                    self.assertFalse(feedback_signal(text))
                    self.assertEqual(classify_duplex_intent(text, actuator_busy=True,
                                                           has_early_preempt_flag=True), "queued_action")
                    for n in range(1, len(text) + 1):
                        self.assertFalse(has_early_preempt(text[:n]))
                        self.assertNotEqual(classify_duplex_intent(text[:n], actuator_busy=True,
                                                                   partial=True), "abort")

    def test_scope_is_a_modifier_not_a_keyword_in_the_argument(self):
        for phrase in ("帮我在这里搜一下", "仅在这页里查找", "就在当前窗口内搜索", "请你继续在这个网站里搜索"):
            for arg in ("搜索引擎", "停止营业", "全网速度", "如何上网", "Graph API"):
                self.assertEqual(search_term(phrase + arg), arg)
                self.assertTrue(parse_request(phrase + arg).current_view)
        self.assertEqual(search_term("到网上搜一下资料"), "")

    def test_question_vs_command_vs_correction(self):
        cases = {
            "为什么你又按错了？": "parallel_qa",
            "你刚才为什么打开了一个新页面": "parallel_qa",
            "请查找怎么关闭窗口": "queued_action",
            "麻烦在这里搜一下怎么停止同步": "queued_action",
            "方向弄错了，应该向左": "steering",
            "不是上一项，而是最后那一项": "steering",
            "先别动鼠标": "abort",
            "请将正在处理的请求终止": "abort",
            "暂停这次操作": "abort",
        }
        for q, want in cases.items():
            self.assertEqual(classify_duplex_intent(q, actuator_busy=True), want, q)

    def test_neutralize_a_separate_rejection_only(self):
        for phrase in ("你做错了，拒绝", "你刚才操作错了，别执行", "太差了，取消"):
            self.assertIs(voice_decision(command_after_feedback(phrase)), False)
        for phrase in ("输入不要", "停止按钮在哪里", "搜索如何取消订单", "你刚才说的‘同意’是什么意思"):
            self.assertIsNone(voice_decision(phrase))
        for phrase in ("你的回答太差了", "你上次给的建议根本没用"):
            self.assertEqual(feedback_signal(phrase), "pure")

    def test_ambiguous_fragment_deferred_until_final(self):
        for text in ("取消", "停止", "暂停", "停"):
            self.assertFalse(is_stop_intent(text, partial=True))
            self.assertTrue(is_stop_intent(text))
            self.assertNotEqual(classify_duplex_intent(text, actuator_busy=True, partial=True), "abort")
            self.assertEqual(classify_duplex_intent(text, actuator_busy=True), "abort")
        self.assertTrue(is_stop_intent("不要继续了", partial=True))


class SessionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        with patch.dict(os.environ, NO_PROXY="*", no_proxy="*"):
            try:
                from server import gateway
            except ModuleNotFoundError as exc:
                if exc.name in {"av", "fastapi", "httpx", "numpy", "PIL"}:
                    self.skipTest("Install requirements-server.txt")
                raise
        self.gw = gateway
        self.s = gateway.NativeSkydiveSession(AsyncMock(), None, None)
        self.started = asyncio.Event()
        self.release = asyncio.Event()

        async def act(*args, **kwargs):
            self.started.set()
            await self.release.wait()

        self.s.run_turn = AsyncMock(side_effect=act)
        self.s._run_qa_lane = AsyncMock()

    async def begin(self):
        await self.s.dispatch_utterance("打开一个本地应用", force_direct=True)
        await asyncio.wait_for(self.started.wait(), 1)

    async def asyncTearDown(self):
        self.s.closed = True
        tasks = [lane.task for lane in self.s.lanes.active_lanes()]
        self.s.lanes.cancel_all()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def test_stop_has_no_inference_dependency_even_with_pending_approval(self):
        await self.begin()
        self.s.pending_approval_ev = asyncio.Event()
        with patch.object(self.gw, "_review_interruption", AsyncMock()) as model:
            await self.s.dispatch_utterance("你别再操作了", force_direct=True)
            model.assert_not_awaited()
        self.assertFalse(self.s.lanes.active_count)
        self.assertFalse(self.s.pending_approval_ok)

    async def test_correction_invalidates_approval_but_quoted_text_cannot_decide(self):
        await self.begin()
        self.s.pending_approval_ev = asyncio.Event()
        event = self.s.pending_approval_ev
        await self.s.dispatch_utterance("帮我输入‘取消’", force_direct=True)
        self.assertFalse(event.is_set())
        await self.s.dispatch_utterance("你点错了，应该选第一项", force_direct=True)
        self.assertTrue(event.is_set())
        self.assertFalse(self.s.pending_approval_ok)
        self.assertFalse(self.s.turn_queue)
        self.assertEqual(self.s.lanes.active_count, 0)

    async def test_partial_does_not_treat_search_content_as_interruption(self):
        await self.begin()
        for q in ("搜索停车场", "查找暂停键", "输入不要继续了"):
            for n in range(1, len(q) + 1):
                await self.s.handle_partial_utterance(q[:n])
        self.assertTrue(self.s.lanes.has_active_role("actuator"))
        await self.s.handle_partial_utterance("立刻停")
        self.assertFalse(self.s.lanes.active_count)

    async def test_distinct_review_classifications_cannot_grant_a_click(self):
        await self.begin()
        for label in ("queued_action", "clarify", "parallel_qa"):
            with patch.object(self.gw, "_review_interruption", AsyncMock(return_value=label)) as model:
                await self.s.dispatch_utterance("那个呢再想想吧", force_direct=True)
                slot, = self.s.lanes.active_lanes("qa")
                await asyncio.wait_for(slot.task, 1)
                model.assert_awaited_once()
        self.s._run_qa_lane.assert_awaited_once()
        self.assertFalse(self.s.turn_queue)
        self.s.run_turn.assert_awaited_once()

    async def test_review_cannot_cancel_a_later_command(self):
        await self.begin()
        gate = asyncio.Event()
        async def slow(text):
            await gate.wait()
            return "abort"
        with patch.object(self.gw, "_review_interruption", slow):
            await self.s.dispatch_utterance("不用管那件事情了", force_direct=True)
            slot, = self.s.lanes.active_lanes("qa")
            await self.s.dispatch_utterance("然后查找下午的资料", force_direct=True)
            gate.set()
            await asyncio.wait_for(slot.task, 1)
        self.assertTrue(self.s.lanes.has_active_role("actuator"))
        self.assertEqual(len(self.s.turn_queue), 1)

    async def test_review_does_not_block_emergency_stop(self):
        await self.begin()
        entered = asyncio.Event()
        async def slow(text):
            entered.set()
            await asyncio.Event().wait()
        with patch.object(self.gw, "_review_interruption", slow):
            await self.s.dispatch_utterance("感觉差不多了", force_direct=True)
            await asyncio.wait_for(entered.wait(), 1)
            await asyncio.wait_for(self.s.dispatch_utterance("立刻停", force_direct=True), .25)
        self.assertFalse(self.s.lanes.active_count)

    async def test_reviewed_stop_reaches_client_and_releases_all_slots(self):
        await self.begin()
        with patch.object(self.gw, "_review_interruption", AsyncMock(return_value="abort")):
            await self.s.dispatch_utterance("不用管那件事情了", force_direct=True)
            slot, = self.s.lanes.active_lanes("qa")
            await asyncio.wait_for(slot.task, 1)
        self.assertFalse(self.s.lanes.active_count)
        self.assertIn("barge_in", [c.args[0]["type"] for c in self.s.ws.send_json.await_args_list])

    async def test_semantic_review_is_bounded_read_only_and_handles_bad_output(self):
        response = Mock()
        with patch.object(self.gw._http, "post", AsyncMock(return_value=response)) as post:
            for answer,want in (("abort","abort"),("approved","clarify"),("click","clarify")):
                response.json.return_value = {"choices":[{"message":{"content":json.dumps({"intent":answer})}}]}
                self.assertEqual(await self.gw._review_interruption("暂时这样吧"), want)
                payload = post.await_args.kwargs["json"]
                self.assertNotIn("tools",payload)
                self.assertFalse(payload["chat_template_kwargs"]["enable_thinking"])
                self.assertNotIn("image_url",str(payload))
            post.side_effect = asyncio.TimeoutError
            self.assertEqual(await self.gw._review_interruption("暂时这样吧"),"clarify")
