"""QwenDive Auto-Scaling Multi-Lane Full-Duplex Runtime (up to 8 parallel lanes).

Enables true system-level full-duplex interaction where the runtime automatically
scales active concurrent vLLM connections on demand (1..8 lanes, no fixed 4-lane
cap) while keeping context coherent across all parallel lanes:

  - `SharedDuplexContext`: unified rolling cross-lane memory & live in-flight
    lane awareness so Lane 2/3/... always share consistent context with Lane 1.
  - `LaneManager(max_lanes=8)`: automatically spawns concurrent lanes on demand:
      * `actuator` lane (at most 1 active; owns mouse/keyboard `_input_lock`)
      * `qa` lanes (1..7 concurrent lock-free visual QA / chat / callout streams)
      * `speculative` lane (mid-sentence partial prefill before End-of-Speech)
  - `VllmBackendPool`: least-inflight load balancing across 1..N Linux vLLM URLs.
  - `extract_partial_json_string`: progressive token-by-token streaming extraction.
"""
from __future__ import annotations

import asyncio
import re
import time
import uuid
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from client.stop_intent import is_stop_intent

if __package__:
    from .utterance import parse_request
else:
    from utterance import parse_request


MIN_LANES = 1  # single-slot local models (llama.cpp behind a 1-client gate) serialize best with 1 lane
MAX_LANES = 8
DEFAULT_LANES = 8  # Auto-scale dynamically on demand up to 8 concurrent lanes!


def clamp_max_lanes(value: Any, default: int = DEFAULT_LANES) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = default
    return max(MIN_LANES, min(MAX_LANES, n))


def parse_vllm_urls(urls_csv: str | None, fallback_url: str) -> list[str]:
    raw = (urls_csv or "").strip()
    items = [u.strip().rstrip("/") for u in raw.split(",") if u.strip()] if raw else []
    if not items:
        fb = (fallback_url or "http://127.0.0.1:8145/v1").strip().rstrip("/")
        items = [fb]
    seen: set[str] = set()
    out: list[str] = []
    for u in items:
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


class VllmBackendPool:
    """Least-inflight backend selector supporting 1..N vLLM servers on Linux."""

    def __init__(self, urls: list[str]):
        cleaned = [u.strip().rstrip("/") for u in urls if u and u.strip()]
        if not cleaned:
            cleaned = ["http://127.0.0.1:8145/v1"]
        self._urls: list[str] = cleaned
        self._inflight: dict[str, int] = {u: 0 for u in cleaned}
        self._rr: int = 0

    @property
    def urls(self) -> list[str]:
        return list(self._urls)

    def inflight_counts(self) -> dict[str, int]:
        return dict(self._inflight)

    def acquire(self) -> str:
        n = len(self._urls)
        best_url = self._urls[self._rr % n]
        best_load = self._inflight[best_url]
        for offset in range(1, n):
            cand = self._urls[(self._rr + offset) % n]
            load = self._inflight[cand]
            if load < best_load:
                best_url = cand
                best_load = load
        self._rr = (self._urls.index(best_url) + 1) % n
        self._inflight[best_url] += 1
        return best_url

    def release(self, url: str) -> None:
        if url in self._inflight and self._inflight[url] > 0:
            self._inflight[url] -= 1


class SharedDuplexContext:
    """Unified rolling context ledger shared across all concurrent lanes.

    Ensures that when Lane 1 is executing Task A and the user simultaneously
    speaks Task B on Lane 2 (or Task C on Lane 3), every lane sees:
      1. Consistent recent chronological dialogue & action history across lanes
      2. Live in-flight goals of all peer lanes currently running in parallel
    """

    def __init__(self, max_entries: int = 16) -> None:
        self._entries: deque[dict[str, Any]] = deque(maxlen=max_entries)

    def record_user(self, lane_id: str, role: str, text: str) -> None:
        clean = (text or "").strip()
        if not clean:
            return
        self._entries.append(
            {
                "ts": time.perf_counter(),
                "lane_id": lane_id,
                "role": role,
                "kind": "user",
                "text": clean[:160],
            }
        )

    def record_assistant(self, lane_id: str, role: str, summary: str) -> None:
        clean = (summary or "").strip()
        if not clean:
            return
        self._entries.append(
            {
                "ts": time.perf_counter(),
                "lane_id": lane_id,
                "role": role,
                "kind": "assistant",
                "text": clean[:180],
            }
        )

    def clear(self) -> None:
        self._entries.clear()

    def recent_lines(self, limit: int = 10) -> list[str]:
        out: list[str] = []
        for item in list(self._entries)[-limit:]:
            who = "用户" if item["kind"] == "user" else "助手"
            out.append(f"[{item['lane_id']}:{who}] {item['text']}")
        return out

    def format_for_prompt(
        self,
        *,
        self_lane_id: str = "",
        active_lanes: list["LaneSlot"] | None = None,
        limit: int = 10,
    ) -> str:
        peers = []
        for slot in active_lanes or []:
            if slot.lane_id == self_lane_id or slot.role == "speculative":
                continue
            peers.append(f"{slot.lane_id}({slot.role}/{slot.status}):{slot.prompt[:36]}")
        peer_str = " ; ".join(peers) if peers else "none"
        turns = self.recent_lines(limit=limit)
        turns_str = " | ".join(turns) if turns else "none"
        return f"ACTIVE_PEER_LANES:{peer_str}\nSHARED_CONTEXT:{turns_str}"


def extract_partial_json_string(raw_buf: str, field_name: str) -> str:
    """Extract a possibly-incomplete JSON string value for `field_name` during streaming."""
    if not raw_buf:
        return ""
    pattern = rf'"{re.escape(field_name)}"\s*:\s*"'
    m = re.search(pattern, raw_buf)
    if not m:
        return ""
    i = m.end()
    n = len(raw_buf)
    chars: list[str] = []
    while i < n:
        ch = raw_buf[i]
        if ch == '"':
            break
        if ch == "\\":
            if i + 1 >= n:
                break
            nxt = raw_buf[i + 1]
            if nxt == "u":
                if i + 6 > n:
                    break
                hex_part = raw_buf[i + 2 : i + 6]
                try:
                    chars.append(chr(int(hex_part, 16)))
                except ValueError:
                    break
                i += 6
                continue
            esc_map = {
                '"': '"',
                "\\": "\\",
                "/": "/",
                "b": "\b",
                "f": "\f",
                "n": "\n",
                "r": "\r",
                "t": "\t",
            }
            chars.append(esc_map.get(nxt, nxt))
            i += 2
            continue
        chars.append(ch)
        i += 1
    return "".join(chars)


def is_abort_utterance(text: str, *, has_early_preempt_flag: bool = False) -> bool:
    # Kept for callers of the older API. A stale substring flag never grants a stop.
    return is_stop_intent(text)


def is_steering_utterance(text: str) -> bool:
    return parse_request(text).kind == "correction"


def is_readonly_qa_request(text: str) -> bool:
    return parse_request(text).kind == "question"


def classify_duplex_intent(
    text: str,
    *,
    actuator_busy: bool,
    qa_busy_count: int = 0,
    annotate_only: bool = False,
    has_early_preempt_flag: bool = False,
    partial: bool = False,
    review_unclear: bool = False,
) -> str:
    """Keep control signals independent of search, dictation and quoted content."""
    clean = (text or "").strip()
    if not clean:
        return "parallel_qa"
    if is_stop_intent(clean, partial=partial):
        return "abort"
    request = parse_request(clean)
    if annotate_only or request.kind == "question":
        return "parallel_qa"
    if actuator_busy and request.kind == "correction":
        return "steering"
    if request.kind == "unclear":
        if review_unclear and not partial:
            return "review"
        if actuator_busy:
            return "parallel_qa"
    return "queued_action" if actuator_busy else "actuator"


@dataclass
class SpeculativeResult:
    partial_text: str
    frame_ts: float
    plan: dict[str, Any]
    plan_ms: float
    track: str
    created_at: float = field(default_factory=time.perf_counter)


@dataclass
class LaneSlot:
    lane_id: str
    role: str  # "actuator" | "qa" | "speculative"
    prompt: str
    status: str = "thinking"  # "speculating" | "thinking" | "streaming" | "acting" | "done"
    backend_url: str = ""
    started_at: float = field(default_factory=time.perf_counter)
    ttft_ms: float | None = None
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task[Any] | None = None

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "lane_id": self.lane_id,
            "role": self.role,
            "status": self.status,
            "prompt": self.prompt[:28],
            "backend": self.backend_url,
            "elapsed_ms": round((time.perf_counter() - self.started_at) * 1000.0, 1),
            "ttft_ms": round(self.ttft_ms, 1) if self.ttft_ms is not None else None,
        }


class LaneManager:
    """Auto-scaling multi-lane scheduler (automatically scales 1..8 concurrent lanes on demand)."""

    def __init__(
        self,
        max_lanes: int = DEFAULT_LANES,
        on_change: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> None:
        self.max_lanes: int = clamp_max_lanes(max_lanes)
        self._on_change = on_change
        self.on_available: Callable[[], None] | None = None
        self._seq: int = 0
        self._lanes: dict[str, LaneSlot] = {}
        self.spec_cache: SpeculativeResult | None = None

    def set_max_lanes(self, max_lanes: int) -> int:
        self.max_lanes = clamp_max_lanes(max_lanes)
        return self.max_lanes

    def _prune_done(self) -> None:
        for lid in list(self._lanes):
            slot = self._lanes[lid]
            if slot.task is not None and slot.task.done():
                self._lanes.pop(lid, None)

    @property
    def active_count(self) -> int:
        self._prune_done()
        return len(self._lanes)

    def active_lanes(self, role: str | None = None) -> list[LaneSlot]:
        self._prune_done()
        if role is None:
            return list(self._lanes.values())
        return [s for s in self._lanes.values() if s.role == role]

    def has_active_role(self, role: str) -> bool:
        return bool(self.active_lanes(role))

    def snapshot(self) -> dict[str, Any]:
        self._prune_done()
        return {
            "type": "lane_status",
            "active_count": len(self._lanes),
            "max_lanes": self.max_lanes,
            "lanes": [s.to_public_dict() for s in self._lanes.values()],
        }

    async def notify(self) -> None:
        if self._on_change is not None:
            try:
                await self._on_change(self.snapshot())
            except Exception:
                pass

    def _next_lane_id(self, role: str) -> str:
        self._seq += 1
        prefix = {"actuator": "A", "qa": "Q", "speculative": "S"}.get(role, "L")
        return f"{prefix}{self._seq}-{uuid.uuid4().hex[:4]}"

    def spawn_lane(
        self,
        role: str,
        prompt: str,
        runner: Callable[[LaneSlot], Awaitable[None]],
        backend_url: str = "",
    ) -> LaneSlot | None:
        """Auto-scale a new concurrent lane up to `max_lanes` (8), preempting speculative lanes if full."""
        self._prune_done()
        if role == "actuator" and self.has_active_role("actuator"):
            return None
        if role == "speculative":
            self.cancel_role("speculative")

        if len(self._lanes) >= self.max_lanes:
            if role != "speculative":
                spec_slots = self.active_lanes("speculative")
                if spec_slots:
                    self.cancel_lane(spec_slots[0].lane_id)
            if len(self._lanes) >= self.max_lanes:
                return None

        slot = LaneSlot(
            lane_id=self._next_lane_id(role),
            role=role,
            prompt=prompt,
            status="speculating" if role == "speculative" else "thinking",
            backend_url=backend_url,
        )
        self._lanes[slot.lane_id] = slot

        async def _wrapped() -> None:
            try:
                await self.notify()
                await runner(slot)
            except asyncio.CancelledError:
                slot.cancel_event.set()
            finally:
                slot.status = "done"
                self._lanes.pop(slot.lane_id, None)
                if self.on_available:
                    self.on_available()
                await self.notify()

        slot.task = asyncio.create_task(_wrapped())
        return slot

    def update_status(self, lane_id: str, status: str, *, ttft_ms: float | None = None, backend_url: str | None = None) -> None:
        slot = self._lanes.get(lane_id)
        if slot is None:
            return
        slot.status = status
        if ttft_ms is not None and slot.ttft_ms is None:
            slot.ttft_ms = ttft_ms
        if backend_url:
            slot.backend_url = backend_url

    def cancel_lane(self, lane_id: str) -> bool:
        slot = self._lanes.pop(lane_id, None)
        if slot is None:
            return False
        slot.cancel_event.set()
        if slot.task is not None and slot.task is not asyncio.current_task() and not slot.task.done():
            slot.task.cancel()
        return True

    def cancel_role(self, role: str) -> int:
        targets = [lid for lid, s in self._lanes.items() if s.role == role]
        for lid in targets:
            self.cancel_lane(lid)
        return len(targets)

    def cancel_all(self) -> int:
        targets = list(self._lanes.keys())
        for lid in targets:
            self.cancel_lane(lid)
        self.spec_cache = None
        return len(targets)

    def store_speculative(self, res: SpeculativeResult) -> None:
        self.spec_cache = res

    def consume_speculative(self, final_text: str, *, max_age_s: float = 3.5) -> SpeculativeResult | None:
        cached = self.spec_cache
        if cached is None:
            return None
        if (time.perf_counter() - cached.created_at) > max_age_s:
            self.spec_cache = None
            return None
        a = re.sub(r"[\s，。！？,.!?]+", "", cached.partial_text).lower()
        b = re.sub(r"[\s，。！？,.!?]+", "", final_text).lower()
        if not a or not b:
            return None
        if b.startswith(a) and len(a) >= 4 and (len(a) / len(b)) >= 0.80:
            self.spec_cache = None
            return cached
        self.spec_cache = None
        return None
