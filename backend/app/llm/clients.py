"""LLM clients behind one streaming interface, so answers run live, recorded, or fully offline.

* ``AnthropicClient`` - the official SDK: streaming, search-result citations, adaptive thinking,
  explicit effort, server-side refusal fallbacks.
* ``ReplayClient``    - streams a recorded response; zero network, zero cost (CI and the demo).
* ``RecordingClient`` - live calls that also save replay fixtures.
* ``ScriptedClient``  - canned responses for unit tests.

Every client yields the same events: ``{"type": "text", "index", "text"}``,
``{"type": "citation", "index", "citation"}`` and finally ``{"type": "message", "message"}`` with
the complete response in wire format (a dict), which is what fixtures store.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, Protocol

import structlog

log = structlog.get_logger("llm")

FALLBACK_BETA = "server-side-fallback-2026-07-01"
Event = dict[str, Any]


class LLMError(RuntimeError):
    pass


class ReplayMissError(LLMError):
    def __init__(self, key: str) -> None:
        super().__init__(f"No recorded response for this question and context (replay key {key[:12]}).")
        self.key = key


class LLMClient(Protocol):
    mode: str

    def stream(self, request: dict[str, Any], replay_key: str) -> AsyncIterator[Event]: ...


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip().lower())


def replay_key(prompt_version: str, question: str, chunk_ids: list[int]) -> str:
    """What the answer depends on: prompt version, the question, and the passages in order.

    Chunk ids are stable across re-seeding as long as the corpus loads in the same order (the seed
    is deterministic); a changed corpus is a changed context, so it should miss and re-record.
    """
    blob = json.dumps([prompt_version, _norm(question), chunk_ids], separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


async def stream_message(message: dict[str, Any], piece: int = 24) -> AsyncIterator[Event]:
    """Re-emit a complete message as stream events (replay and scripted clients)."""
    for index, block in enumerate(message.get("content", [])):
        if block.get("type") != "text":
            continue
        for citation in block.get("citations") or []:
            yield {"type": "citation", "index": index, "citation": citation}
        text = block.get("text", "")
        for start in range(0, len(text), piece):
            yield {"type": "text", "index": index, "text": text[start : start + piece]}
    yield {"type": "message", "message": message}


class AnthropicClient:
    mode = "live"

    def __init__(self, model: str, effort: str, max_tokens: int, timeout_s: float = 120.0) -> None:
        import anthropic  # imported lazily so replay and test modes need no credentials

        # The zero-argument client resolves ANTHROPIC_API_KEY or an `ant auth login` profile.
        self._client = anthropic.AsyncAnthropic(timeout=timeout_s, max_retries=2)
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens

    async def stream(self, request: dict[str, Any], replay_key: str) -> AsyncIterator[Event]:
        params = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": self.effort},
            "betas": [FALLBACK_BETA],
            "fallbacks": "default",
            **request,
        }
        async with self._client.beta.messages.stream(**params) as stream:
            index = -1
            async for event in stream:
                if event.type == "content_block_start":
                    index = event.index
                elif event.type == "text":
                    yield {"type": "text", "index": index, "text": event.text}
                elif event.type == "citation":
                    yield {"type": "citation", "index": index, "citation": event.citation.to_dict()}
            message = await stream.get_final_message()
        data: dict[str, Any] = message.to_dict()
        log.info(
            "llm_call",
            model=data.get("model"),
            stop_reason=data.get("stop_reason"),
            request_id=getattr(message, "_request_id", None),
            usage=data.get("usage"),
            replay_key=replay_key[:12],
        )
        yield {"type": "message", "message": data}


class ReplayClient:
    mode = "replay"

    def __init__(self, fixtures_dir: Path) -> None:
        self.dir = fixtures_dir

    def path_for(self, key: str) -> Path:
        return self.dir / f"{key}.json"

    def has(self, key: str) -> bool:
        return self.path_for(key).exists()

    async def stream(self, request: dict[str, Any], replay_key: str) -> AsyncIterator[Event]:
        path = self.path_for(replay_key)
        if not path.exists():
            raise ReplayMissError(replay_key)
        message: dict[str, Any] = json.loads(path.read_text())["response"]
        async for event in stream_message(message):
            yield event


class RecordingClient:
    mode = "record"

    def __init__(self, live: AnthropicClient, replay: ReplayClient) -> None:
        self.live = live
        self.replay = replay

    async def stream(self, request: dict[str, Any], replay_key: str) -> AsyncIterator[Event]:
        async for event in self.live.stream(request, replay_key):
            if event["type"] == "message":
                self.replay.dir.mkdir(parents=True, exist_ok=True)
                question = request["messages"][0]["content"][-1].get("text", "")[:160]
                self.replay.path_for(replay_key).write_text(
                    json.dumps(
                        {"key": replay_key, "label": question, "response": event["message"]},
                        indent=1,
                        sort_keys=True,
                        default=str,
                    )
                )
            yield event


class ScriptedClient:
    """Streams pre-baked messages in order and records the requests it saw."""

    mode = "scripted"

    def __init__(self, messages: list[dict[str, Any]]) -> None:
        self.messages = list(messages)
        self.requests: list[dict[str, Any]] = []

    async def stream(self, request: dict[str, Any], replay_key: str) -> AsyncIterator[Event]:
        self.requests.append(json.loads(json.dumps(request, default=str)))
        if not self.messages:
            raise LLMError("ScriptedClient exhausted")
        async for event in stream_message(self.messages.pop(0)):
            yield event


def build_client(mode: str, *, model: str, effort: str, max_tokens: int, fixtures_dir: Path) -> LLMClient:
    replay = ReplayClient(fixtures_dir)
    if mode == "replay":
        return replay
    live = AnthropicClient(model, effort, max_tokens)
    return RecordingClient(live, replay) if mode == "record" else live
