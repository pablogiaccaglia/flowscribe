"""Wispr Flow's text services: command mode, Polish, instructions, formatting, transforms and LLM calls.

Every call here sends text to Wispr's servers and returns text; none changes data stored in the account.
The request fields follow the desktop app (1.6.1655) and the server's own validation answers, and each
method's docstring says what was observed live and when (28 Nov or 1 Dec 2026).
"""

from __future__ import annotations

import base64
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from flowscribe.errors import ProtocolError
from flowscribe.transport.rest import RestClient

# The app's Polish toggles: these five are on by default, the last two off.
POLISH_DEFAULTS_ON = [
    "Make more concise",
    "Reword for clarity",
    "Reorder for readability",
    "Add structure for readability",
    "Maintain your tone",
]
POLISH_DEFAULTS_OFF = ["Clarify main point", "Refine phrasing for impact"]
# Models the app names for `/llm/completion` (routed through OpenRouter).
COMPLETION_MODELS = [
    "google/gemini-3.5-flash",
    "google/gemini-3.5-flash-lite",
    "google/gemini-3-flash-preview",
    "openai/gpt-oss-120b",
]
DEMO_CHAT_WORKFLOWS = ["slack_demo", "whatsapp_demo", "chat_gpt_demo"]


@dataclass
class PolishResult:
    text: str
    status: str
    model_version: str | None = None
    provider: dict = field(default_factory=dict)


@dataclass
class CommandRoute:
    """What command mode decided to do: `name` is the action (for example `edit_text`)."""

    name: str
    arguments: Any


@dataclass
class Suggestion:
    id: str
    label: str
    category: str | None
    prompt: str | None
    raw: dict


# The tools the free-form transform accepts in `allowed_tools` (from the server's validation, 1 Dec 2026).
TRANSFORM_TOOLS = ("chat", "append", "rewrite", "replace", "new_tab")


@dataclass
class TransformResult:
    """What a transform returned.

    `documents` maps each editable block's name to its new text, from `rewrite` steps and from `replace` edits
    applied to the input. `messages` holds the text of `chat` and `new_tab` steps, and `steps` the raw steps.
    """

    documents: dict[str, str]
    steps: list[dict]
    suggestions: list[dict] | None = None
    messages: list[str] = field(default_factory=list)


def _blocks(text: str | dict[str, str]) -> dict[str, str]:
    """The editable text as named blocks; a plain string is the block `draft`."""
    return {"draft": text} if isinstance(text, str) else dict(text)


def content_blocks(text: str | dict[str, str], description: str = "Text to transform") -> list[dict]:
    """Transform endpoints take named blocks: `{name, description, content}`."""
    items = _blocks(text)
    return [{"name": name, "description": description, "content": body} for name, body in items.items()]


def _documents(result: dict, original: dict[str, str] | None = None) -> TransformResult:
    steps = result.get("steps") or []
    docs: dict[str, str] = {}
    messages: list[str] = []
    for step in steps:
        for doc in step.get("documents") or []:
            if doc.get("name") is not None:
                docs[doc["name"]] = doc.get("text", "")
        for edit in step.get("edits") or []:  # `replace` steps: exact substitutions in a named block
            name, old, new = edit.get("name"), edit.get("old_string"), edit.get("new_string")
            current = docs.get(name, (original or {}).get(name))
            # An edit that cannot be applied exactly (no such block, a missing or empty `old_string`, a
            # missing `new_string`, text not found) is left out of `documents`; it stays in `steps`.
            if (
                isinstance(current, str)
                and isinstance(old, str)
                and isinstance(new, str)
                and old
                and old in current
            ):
                docs[name] = current.replace(old, new, 1)
        if step.get("kind") in ("chat", "new_tab") and step.get("text"):
            messages.append(step["text"])
    return TransformResult(docs, steps, result.get("suggestions"), messages)


class TextTools:
    """Usually reached as `Flow().text`."""

    def __init__(self, rest: RestClient) -> None:
        self.rest = rest

    def command(self, instruction: str, text: str, *, selected: str | None = None) -> str:
        """Apply a spoken-style instruction ("make it formal") to text (`POST /llm/command_mode`).

        Live 28 Nov: returned `{content}` with the rewritten text.
        """
        body = {
            "full_text": text,
            "selected_text": text if selected is None else selected,
            "instruction": instruction,
        }
        return (self.rest.post("/llm/command_mode", body) or {}).get("content", "")

    def route_command(self, instruction: str, text: str, *, selected: str | None = None) -> CommandRoute:
        """Let command mode pick an action and its argument (`POST /llm/command_mode_route`).

        Live 28 Nov: returned `{name: "edit_text", arguments: <new text>}`.
        """
        body = {
            "full_text": text,
            "selected_text": text if selected is None else selected,
            "instruction": instruction,
        }
        out = self.rest.post("/llm/command_mode_route", body) or {}
        return CommandRoute(out.get("name", ""), out.get("arguments"))

    def polish(
        self,
        text: str,
        *,
        instructions: list[str] | None = None,
        defaults: dict[str, bool] | None = None,
        custom_prompt: dict | None = None,
        writing_samples: list | None = None,
    ) -> PolishResult:
        """Rewrite text with Polish (`POST /llm/polish_text`).

        `instructions` are free-text toggles switched on (the app's "custom" instructions); `defaults` sets
        the built-in toggles (`POLISH_DEFAULTS_ON`, `POLISH_DEFAULTS_OFF`). With neither, the server applies
        its own default. Live 28 Nov: `{status: "succeeded", polished_text, model_version, used_provider}`.
        """
        body: dict[str, Any] = {
            "selected_text": text,
            "instructions": {
                "default": dict(defaults or {}),
                "custom": {i: True for i in instructions or []},
            },
        }
        if custom_prompt is not None:
            body["custom_prompt"] = custom_prompt
        if writing_samples is not None:
            body["writing_samples"] = writing_samples
        out = self.rest.post("/llm/polish_text", body, timeout=90) or {}
        if out.get("polished_text") is None and out.get("status") != "succeeded":
            raise ProtocolError(f"Polish did not succeed: {out.get('status')!r}")
        return PolishResult(
            out.get("polished_text") or "",
            out.get("status", ""),
            out.get("model_version"),
            out.get("used_provider") or {},
        )

    def instruct(
        self,
        instruction: str,
        *,
        selected: str | None = None,
        before: str | None = None,
        after: str | None = None,
        app_name: str | None = None,
        app_url: str | None = None,
        screen_context: str = "",
        session_history: list | None = None,
    ) -> str:
        """Run a free instruction on optional selected text (`POST /llm/instruct_mode`).

        Live 28 Nov: "translate the selection into Italian" returned `{content}` with the translation.
        """
        body: dict[str, Any] = {
            "instruction": instruction,
            "screen_context": screen_context,
            "session_history": session_history or [],
        }
        for key, value in (
            ("selected_text", selected),
            ("before_text", before),
            ("after_text", after),
            ("app_name", app_name),
            ("app_url", app_url),
        ):
            if value is not None:
                body[key] = value
        return (self.rest.post("/llm/instruct_mode", body, timeout=90) or {}).get("content", "")

    def format_text(
        self,
        content: str,
        *,
        language: str | None = None,
        app_type: str = "other",
        user_languages: list[str] | None = None,
    ) -> str:
        """Format raw dictated text in a language (`POST /llm/format_non_english`).

        Live 28 Nov: Italian raw text came back punctuated and capitalised in `{content}`.
        """
        body: dict[str, Any] = {"content": content, "app_type": app_type}
        if language:
            body["detected_language"] = language
        if user_languages:
            body["user_languages"] = user_languages
        return (self.rest.post("/llm/format_non_english", body) or {}).get("content", "")

    def format_english(self, content: str, *, email: bool = False) -> str:
        """Format English text with the app's legacy formatter (`POST /llm/formatting`).

        Live 28 Nov: HTTP 500 "Connection error"; the formatter models the app names appear retired.
        """
        model = "openpipe:llama3-1-05-21-data-email" if email else "openpipe:llama3-1-8b-12-09-2024"
        return (self.rest.post("/llm/formatting", {"content": content, "model_name": model}) or {}).get(
            "content", ""
        )

    def sensibility(
        self,
        transcript: str,
        *,
        before: str | None = None,
        after: str | None = None,
        app_context: str | None = None,
    ) -> float | None:
        """How plausible a transcript is in its context, from 0 to 1 (`POST /llm/check_sensibility`)."""
        body: dict[str, Any] = {"transcript": transcript}
        for key, value in (("before_text", before), ("after_text", after), ("app_context", app_context)):
            if value is not None:
                body[key] = value
        return (self.rest.post("/llm/check_sensibility", body) or {}).get("score")

    def suggestions(self, content: str, count: int = 6) -> list[Suggestion]:
        """Ready-made transforms for a text (`POST /api/v1/transform/suggestions`)."""
        out = self.rest.post("/api/v1/transform/suggestions", {"content": content, "count": count}) or {}
        return [
            Suggestion(s.get("id", ""), s.get("label", ""), s.get("category"), s.get("prompt"), s)
            for s in out.get("suggestions") or []
        ]

    def apply_suggestion(
        self,
        suggestion_id: str,
        text: str | dict[str, str],
        *,
        read_only: str | dict[str, str] | None = None,
        source: str = "scratchpad",
    ) -> TransformResult:
        """Apply a suggestion by id (`POST /api/v1/transform/apply/suggestion`).

        Live 28 Nov: `concise` on one block returned a `rewrite` step with the shortened document.
        """
        body = {
            "content": {
                "editable": content_blocks(text),
                "read_only": content_blocks(read_only, "Context") if read_only else [],
            },
            "trajectory": [],
            "suggestion_id": suggestion_id,
            "source": source,
        }
        return _documents(
            self.rest.post("/api/v1/transform/apply/suggestion", body, timeout=120) or {}, _blocks(text)
        )

    def transform(
        self,
        instruction: str,
        text: str | dict[str, str],
        *,
        read_only: str | dict[str, str] | None = None,
        tools: Sequence[str] = ("rewrite",),
        source: str | None = "scratchpad_chat",
    ) -> TransformResult:
        """Free-form transform (`POST /api/v1/transform/apply/dynamic/stream`, server-sent events).

        `tools` lists what the model may do (`TRANSFORM_TOOLS`): `rewrite` returns new text for a block,
        `replace` exact edits, `chat` an answer and `new_tab` a new document. The server returns no steps
        when the list is empty. Live 1 Dec 2026: `rewrite`, `replace`, `chat` and `new_tab` each answered;
        `append` answered "Transform did not return a tool result".
        """
        unknown = [t for t in tools if t not in TRANSFORM_TOOLS]
        if not tools or unknown:
            raise ValueError(f"tools must be a non-empty subset of {TRANSFORM_TOOLS}, got {list(tools)}")
        blocks = _blocks(text)
        body: dict[str, Any] = {
            "content": {
                "editable": content_blocks(blocks),
                "read_only": content_blocks(read_only, "Context") if read_only else [],
            },
            "trajectory": [{"kind": "user_prompt", "message": instruction}],
            "allowed_tools": list(tools),
        }
        if source:
            body["source"] = source
        return _documents(self.rest.stream_result("/api/v1/transform/apply/dynamic/stream", body), blocks)

    def apply_suggestion_stream(
        self,
        suggestion_id: str,
        text: str | dict[str, str],
        *,
        read_only: str | dict[str, str] | None = None,
        source: str = "scratchpad",
        suggestions_count: int = 1,
    ) -> TransformResult:
        """Apply a suggestion through the streamed endpoint (`POST /api/v1/transform/apply/stream`).

        Same effect as `apply_suggestion`, in the older block format (`editable_content`,
        `read_only_content`); `suggestions_count` (at least 1) asks for that many follow-up suggestions.
        Live 28 Nov: `concise` returned a `rewrite` step, `transformed_text` and new suggestions.
        """
        body = {
            "source": source,
            "editable_content": content_blocks(text),
            "read_only_content": content_blocks(read_only, "Context") if read_only else [],
            "suggestion_id": suggestion_id,
            "suggestions_count": max(1, suggestions_count),
        }
        return _documents(self.rest.stream_result("/api/v1/transform/apply/stream", body), _blocks(text))

    def voice_profile(self, word_count_milestone: int | None = None) -> Any:
        """The account's voice profile (`GET /llm/voice_profile`), optionally the one built at a milestone.

        The server accepts only the milestones in `flowscribe.api.extra.VOICE_PROFILE_MILESTONES`.
        """
        from flowscribe.api.extra import VOICE_PROFILE_MILESTONES

        if word_count_milestone is not None and word_count_milestone not in VOICE_PROFILE_MILESTONES:
            raise ValueError(f"word_count_milestone must be one of {VOICE_PROFILE_MILESTONES}")
        return self.rest.get("/llm/voice_profile", word_count_milestone=word_count_milestone)

    def voice_prompts(self) -> Any:
        """Prompts the app shows when building a voice profile.

        `GET /api/v1/transform/transforms-voice-prompts`.
        """
        return self.rest.get("/api/v1/transform/transforms-voice-prompts")

    def completion(
        self,
        messages: list[dict],
        *,
        model: str = COMPLETION_MODELS[1],
        max_tokens: int | None = None,
        tools: list | None = None,
    ) -> dict:
        """A raw LLM completion through Wispr's proxy (`POST /llm/completion`, OpenRouter models).

        Live 28 Nov: `google/gemini-3.5-flash-lite` returned `{content: "ok"}`.
        """
        body: dict[str, Any] = {"model": model, "messages": messages, "client_type": "OPENROUTER"}
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        if tools is not None:
            body["tools"] = tools
        return self.rest.post("/llm/completion", body, timeout=120) or {}

    def demo_chat(self, workflow: str, messages: list[dict]) -> str:
        """The onboarding demo chat (`POST /llm/chat`); messages are `{speaker, message}`."""
        if workflow not in DEMO_CHAT_WORKFLOWS:
            raise ValueError(f"workflow must be one of {DEMO_CHAT_WORKFLOWS}")
        return (self.rest.post("/llm/chat", {"workflow": workflow, "messages": messages}) or {}).get(
            "content", ""
        )

    def classify_intent(self, config: dict, routes: list, context: dict) -> dict | None:
        """The router that decides what a spoken instruction should do (`POST /llm/classify_intent`)."""
        return self.rest.post(
            "/llm/classify_intent", {"config": config, "routes": routes, "context": context}
        )

    def transcribe_wav(self, wav: bytes, *, language: str = "", prompt: str = "") -> dict:
        """Transcribe a whole WAV file in one HTTP call (`POST /llm/asr`), the app's fallback route.

        Live 28 Nov: a 4 s clip returned `{content, detected_language}`. Length limits are untested.
        """
        body = {"audio": base64.b64encode(wav).decode(), "language": language, "prompt": prompt}
        return self.rest.post("/llm/asr", body, timeout=300) or {}
