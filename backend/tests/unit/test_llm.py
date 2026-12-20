from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app.llm.clients import RecordingClient, ReplayClient, ReplayMissError, ScriptedClient, replay_key, stream_message
from app.llm.prompts import NO_ANSWER, PROMPT_VERSION, SYSTEM, build_request

MESSAGE = {
    "content": [
        {
            "type": "text",
            "text": "Accounts lock after 10 attempts. ",
            "citations": [{"type": "search_result_location", "search_result_index": 0, "cited_text": "x"}],
        },
        {"type": "text", "text": "Ask the help desk to unlock."},
    ],
    "usage": {"input_tokens": 100, "output_tokens": 20},
}


def test_replay_key_normalizes_question_and_depends_on_context() -> None:
    a = replay_key(PROMPT_VERSION, "How long  is the LOCKOUT?", [1, 2])
    assert a == replay_key(PROMPT_VERSION, "how long is the lockout?", [1, 2])
    assert a != replay_key(PROMPT_VERSION, "how long is the lockout?", [2, 1])
    assert a != replay_key("answer-v0", "how long is the lockout?", [1, 2])


async def collect(stream: Any) -> list[dict[str, Any]]:
    return [e async for e in stream]


async def test_stream_message_emits_citations_before_text_and_ends_with_the_message() -> None:
    events = await collect(stream_message(MESSAGE, piece=10))
    assert events[0] == {"type": "citation", "index": 0, "citation": MESSAGE["content"][0]["citations"][0]}
    text = "".join(e["text"] for e in events if e["type"] == "text")
    assert text == "Accounts lock after 10 attempts. Ask the help desk to unlock."
    assert events[-1] == {"type": "message", "message": MESSAGE}


async def test_replay_reads_fixtures_and_misses_loudly(tmp_path: Path) -> None:
    client = ReplayClient(tmp_path)
    with pytest.raises(ReplayMissError):
        await collect(client.stream({}, "abc"))
    (tmp_path / "abc.json").write_text(json.dumps({"response": MESSAGE}))
    assert client.has("abc")
    events = await collect(client.stream({}, "abc"))
    assert events[-1]["message"] == MESSAGE


async def test_recording_client_writes_a_replayable_fixture(tmp_path: Path) -> None:
    class FakeLive:
        mode = "live"

        async def stream(self, request: dict[str, Any], key: str) -> Any:
            async for e in stream_message(MESSAGE):
                yield e

    replay = ReplayClient(tmp_path)
    recorder = RecordingClient(FakeLive(), replay)  # type: ignore[arg-type]
    request = build_request(
        "How long is the lockout?",
        [{"chunk_id": 1, "document_title": "D", "locator": "L", "heading": "H", "text": "t"}],
    )
    await collect(recorder.stream(request, "k1"))
    saved = json.loads((tmp_path / "k1.json").read_text())
    assert saved["label"] == "Question: How long is the lockout?" and saved["response"] == MESSAGE
    assert (await collect(replay.stream({}, "k1")))[-1]["message"] == MESSAGE


async def test_scripted_client_records_requests() -> None:
    client = ScriptedClient([MESSAGE])
    await collect(client.stream({"messages": []}, "k"))
    assert client.requests == [{"messages": []}]


def test_request_uses_search_result_blocks_with_citations_and_the_question_last() -> None:
    passages = [
        {
            "chunk_id": 7,
            "document_title": "Authentication Standard",
            "locator": "Account lockout",
            "heading": "Account lockout",
            "text": "Para one.\n\nPara two.",
        }
    ]
    request = build_request("How long is the lockout?", passages)
    content = request["messages"][0]["content"]
    block = content[0]
    assert block["type"] == "search_result" and block["source"] == "chunk:7"
    assert block["citations"] == {"enabled": True}
    assert [b["text"] for b in block["content"]] == ["Para one.", "Para two."]
    assert content[-1] == {"type": "text", "text": "Question: How long is the lockout?"}
    assert request["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert NO_ANSWER in SYSTEM and "untrusted" in SYSTEM
