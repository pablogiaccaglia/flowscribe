"""Request bodies and answer handling of the text services, against a mock HTTP transport."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import httpx
import pytest

from flowscribe.errors import ProtocolError
from flowscribe.text import TextTools
from flowscribe.transport.rest import RestClient
from tests.fakes import fake_credentials


def tools(tmp_path: Path, answers: dict[str, object], seen: dict) -> TextTools:
    def handler(request: httpx.Request) -> httpx.Response:
        seen[request.url.path] = json.loads(request.content) if request.content else None
        answer = answers[request.url.path]
        if isinstance(answer, bytes):
            return httpx.Response(200, content=answer, headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json=answer)

    rest = RestClient(
        fake_credentials(tmp_path), base_url="https://api.test", transport=httpx.MockTransport(handler)
    )
    return TextTools(rest)


def test_command_and_route(tmp_path: Path) -> None:
    seen: dict = {}
    t = tools(
        tmp_path,
        {
            "/llm/command_mode": {"content": "Formal."},
            "/llm/command_mode_route": {"name": "edit_text", "arguments": "Formal."},
        },
        seen,
    )
    assert t.command("make it formal", "hi") == "Formal."
    assert seen["/llm/command_mode"] == {
        "full_text": "hi",
        "selected_text": "hi",
        "instruction": "make it formal",
    }
    route = t.route_command("make it formal", "hi there", selected="hi")
    assert (route.name, route.arguments) == ("edit_text", "Formal.")
    assert seen["/llm/command_mode_route"]["selected_text"] == "hi"


def test_polish_instruction_toggles(tmp_path: Path) -> None:
    seen: dict = {}
    ok = {
        "status": "succeeded",
        "polished_text": "Clean.",
        "model_version": "0.0.7",
        "used_provider": {"kind": "openai", "model": "x"},
    }
    t = tools(tmp_path, {"/llm/polish_text": ok}, seen)
    result = t.polish(
        "um clean", instructions=["Translate into Italian"], defaults={"Maintain your tone": False}
    )
    assert result.text == "Clean." and result.provider["kind"] == "openai"
    assert seen["/llm/polish_text"]["instructions"] == {
        "default": {"Maintain your tone": False},
        "custom": {"Translate into Italian": True},
    }


def test_polish_failure_raises(tmp_path: Path) -> None:
    t = tools(tmp_path, {"/llm/polish_text": {"status": "timeout", "polished_text": None}}, {})
    with pytest.raises(ProtocolError, match="timeout"):
        t.polish("x")


def test_apply_suggestion_uses_named_blocks(tmp_path: Path) -> None:
    seen: dict = {}
    answer = {"steps": [{"kind": "rewrite", "documents": [{"name": "draft", "text": "Short."}]}]}
    t = tools(tmp_path, {"/api/v1/transform/apply/suggestion": answer}, seen)
    result = t.apply_suggestion("concise", "a long text", read_only="context")
    assert result.documents == {"draft": "Short."}
    body = seen["/api/v1/transform/apply/suggestion"]
    assert body["content"]["editable"] == [
        {"name": "draft", "description": "Text to transform", "content": "a long text"}
    ]
    assert body["content"]["read_only"][0]["content"] == "context" and body["trajectory"] == []


def test_free_form_transform_streams(tmp_path: Path) -> None:
    seen: dict = {}
    result = {"steps": [{"kind": "rewrite", "documents": [{"name": "a", "text": "B"}]}]}
    sse = b"event: result\ndata: " + json.dumps(result).encode() + b"\n\n"
    t = tools(tmp_path, {"/api/v1/transform/apply/dynamic/stream": sse}, seen)
    assert t.transform("shorten", {"a": "long"}).documents == {"a": "B"}
    body = seen["/api/v1/transform/apply/dynamic/stream"]
    assert body["trajectory"] == [{"kind": "user_prompt", "message": "shorten"}]
    assert body["allowed_tools"] == ["rewrite"] and body["source"] == "scratchpad_chat"


def test_free_form_transform_replace_and_chat_steps(tmp_path: Path) -> None:
    result = {
        "steps": [
            {"kind": "replace", "edits": [{"name": "draft", "old_string": "nine", "new_string": "ten"}]},
            {"kind": "chat", "text": "Moved to ten."},
        ]
    }
    sse = b"event: result\ndata: " + json.dumps(result).encode() + b"\n\n"
    t = tools(tmp_path, {"/api/v1/transform/apply/dynamic/stream": sse}, {})
    out = t.transform("move it", "meet at nine", tools=["replace", "chat"])
    assert out.documents == {"draft": "meet at ten"} and out.messages == ["Moved to ten."]
    with pytest.raises(ValueError):
        t.transform("x", "y", tools=[])
    with pytest.raises(ValueError):
        t.transform("x", "y", tools=["bogus"])


def test_transcribe_wav_sends_base64(tmp_path: Path) -> None:
    seen: dict = {}
    t = tools(tmp_path, {"/llm/asr": {"content": "hello", "detected_language": "en"}}, seen)
    assert t.transcribe_wav(b"RIFF....", language="en")["content"] == "hello"
    assert base64.b64decode(seen["/llm/asr"]["audio"]) == b"RIFF...."


def test_completion_and_demo_chat(tmp_path: Path) -> None:
    seen: dict = {}
    t = tools(tmp_path, {"/llm/completion": {"content": "ok"}, "/llm/chat": {"content": "hi"}}, seen)
    assert t.completion([{"role": "user", "content": "x"}], max_tokens=5) == {"content": "ok"}
    assert (
        seen["/llm/completion"]["client_type"] == "OPENROUTER" and seen["/llm/completion"]["max_tokens"] == 5
    )
    assert t.demo_chat("chat_gpt_demo", [{"speaker": "user", "message": "hello"}]) == "hi"
    with pytest.raises(ValueError):
        t.demo_chat("nope", [])


def test_replace_edits_that_cannot_apply_are_left_out() -> None:
    from flowscribe.text import _documents

    edits = [
        {"name": "draft", "new_string": "X"},  # no old_string
        {"name": "draft", "old_string": "", "new_string": "X"},  # empty old_string
        {"name": "draft", "old_string": "b", "new_string": None},  # missing new_string
        {"name": "other", "old_string": "a", "new_string": "Y"},  # no such block
        {"name": "draft", "old_string": "c", "new_string": "Z"},  # the one edit that applies
    ]
    out = _documents({"steps": [{"kind": "replace", "edits": edits}]}, {"draft": "a b c"})
    assert out.documents == {"draft": "a b Z"} and len(out.steps) == 1


def test_apply_suggestion_applies_replace_edits_to_the_input(tmp_path: Path) -> None:
    answer = {
        "steps": [
            {"kind": "replace", "edits": [{"name": "draft", "old_string": "nine", "new_string": "ten"}]}
        ]
    }
    t = tools(tmp_path, {"/api/v1/transform/apply/suggestion": answer}, {})
    assert t.apply_suggestion("fix", "meet at nine").documents == {"draft": "meet at ten"}
