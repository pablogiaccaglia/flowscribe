# Text services

Besides transcription, Wispr Flow offers a set of text tools. The app uses them to rewrite a selection, to
act on a spoken instruction, to format raw dictation and to run its assistant. Each tool is a single REST call
that takes text and returns text, and none of them changes the data stored in the account. The required
fields in the table come from the server's own validation responses. Every response shape was observed in
live calls on 28 Nov 2026 with app version 1.6.1655.

## Overview

| Call | Required fields | Answer | flowscribe |
|---|---|---|---|
| `POST /llm/command_mode` | `full_text`, `selected_text`, `instruction` | `{content}` | `text.command()` |
| `POST /llm/command_mode_route` | same | `{name, arguments}`, for example `name: "edit_text"` | `text.route_command()` |
| `POST /llm/polish_text` | `selected_text`, `instructions` (an object) | `{status, polished_text, model_version, used_provider}` | `text.polish()` |
| `POST /llm/instruct_mode` | `instruction`, `screen_context` | `{content}` | `text.instruct()` |
| `POST /llm/format_non_english` | `content`, `app_type` | `{content}` | `text.format_text()` |
| `POST /llm/formatting` | `content`, `model_name` | HTTP 500 "Connection error" on 28 Nov | `text.format_english()` |
| `POST /llm/check_sensibility` | `transcript` | `{score}` between 0 and 1 | `text.sensibility()` |
| `POST /api/v1/transform/suggestions` | `content`, `count` | `{suggestions: [{id, label, category, prompt, ...}]}` | `text.suggestions()` |
| `POST /api/v1/transform/apply/suggestion` | `content`, `trajectory`, `suggestion_id` | `{steps, suggestions, toast}` | `text.apply_suggestion()` |
| `POST /api/v1/transform/apply/dynamic/stream` | `content`, `trajectory`, `allowed_tools` | server-sent events; see below | `text.transform()` |
| `POST /api/v1/transform/apply/stream` | `source`, `editable_content`, `read_only_content`, `suggestion_id`, `suggestions_count` (at least 1) | server-sent events: `{steps, transformed_text, suggestions, ...}` | `text.apply_suggestion_stream()` |
| `GET /llm/voice_profile` | optional `word_count_milestone` | the voice profile | `text.voice_profile()` |
| `POST /llm/completion` | `model`, `messages` | `{content}` | `text.completion()` |
| `POST /llm/chat` | `workflow`, `messages` | `{content}` | `text.demo_chat()` |
| `POST /llm/classify_intent` | `config`, `routes`, `context` | not observed | `text.classify_intent()` |
| `POST /llm/asr` | `audio` | `{content, detected_language}` | `text.transcribe_wav()` |

## Polish

Polish rewrites a selection. The `instructions` field is an object of toggles with the shape
`{"default": {<label>: true|false}, "custom": {<free-text instruction>: true}}`. The app ships with five
default toggles switched on ("Make more concise", "Reword for clarity", "Reorder for readability", "Add
structure for readability", "Maintain your tone") and two switched off ("Clarify main point", "Refine
phrasing for impact"). Instructions that the user writes go under `custom`. When both objects are empty,
the server applies its default cleanup.

On 28 Nov the response named its model as `used_provider: {kind: "openai", model: "gpt-5-nano"}`. The same
request with the custom instruction "Translate into Italian" was sent twice. One call translated the text
and the other left it in English, so the model does not reliably follow a custom instruction.

## Transforms

Transforms rewrite named blocks of text. The request puts them in a `content` field of the form
`{"editable": [...], "read_only": [...]}`, and each block has the shape `{name, description, content}`. The
`trajectory` field is a list of items, and each item's `kind` is one of `user_prompt`, `chat`, `rewrite`,
`replace` and `new_tab`. A `user_prompt` item carries the instruction in its `message` field.

The `apply/suggestion` call applies one of the server's suggestions, chosen by its id (such as `concise`),
and takes an empty trajectory. On 28 Nov it returned the shortened block as
`steps: [{kind: "rewrite", documents: [{name, text}]}]`.

The `apply/dynamic/stream` call is the free-form variant. It answers with server-sent events, and the last
event is `event: result`, whose data is `{steps, ...}` (the format is described in
[sockets.md](sockets.md#server-sent-events)). Besides `content` and `trajectory`, the request needs
`allowed_tools`, the list of step kinds the model may return. Without it the server answers with an empty
`steps` list. The app's scratchpad sends `allowed_tools: ["rewrite"]` and `source: "scratchpad_chat"`; the
`source` field is optional. The server accepts five tools, and each returns a different step:

| Tool | Step returned | Observed on 1 Dec 2026 |
|---|---|---|
| `rewrite` | `{kind: "rewrite", documents: [{name, text}]}`, the new text of a block | "Make this more formal" rewrote the block |
| `replace` | `{kind: "replace", edits: [{name, old_string, new_string}]}`, exact substitutions in a block | "Replace nine with ten" returned one edit |
| `chat` | `{kind: "chat", text}`, an answer that leaves the blocks alone | a one-sentence answer about the text |
| `new_tab` | `{kind: "new_tab", text, ...}`, a new document | a Markdown meeting agenda |
| `append` | not observed | the server answered "Transform did not return a tool result" to the one prompt tried |

When several tools are allowed, the model picks one: with `rewrite` and `chat` allowed, a question about the
text came back as a `chat` step. Any other tool name is refused with HTTP 422. In flowscribe,
`text.transform(instruction, text, tools=[...])` sends the list (default `["rewrite"]`), applies `replace`
edits to the input text, and returns `chat` and `new_tab` text in `messages`.

`apply/stream` applies a suggestion through a stream, with the blocks in an older format: `editable_content`
and `read_only_content` instead of `content.editable` and `content.read_only`. `suggestions_count` must be
at least 1. On 28 Nov 2026 the `concise` suggestion answered with a `rewrite` step, the `transformed_text`
and a list of follow-up suggestions. On 1 Dec, 1 of 9 identical calls answered with an `error` event,
`{"detail": "Transform request failed"}`, and the tenth call within the same minute got HTTP 429 with a
`Retry-After` of 38 s; a caller should retry such an error once and keep to a few calls a minute.

The voice profile (`GET /llm/voice_profile`) describes how the person writes. The app asks for it at
word-count milestones, and the server accepts only 2,000, 12,000, 37,000, 87,000, 162,000, 262,000,
362,000, 462,000, 562,000 and 662,000.

## Completion and the demo chat

The `/llm/completion` call forwards a chat completion request to OpenRouter with the body `{"model", "messages", "max_tokens",
"client_type": "OPENROUTER", "tools"}`. The app's extensions name four models:
`google/gemini-3.5-flash`, `google/gemini-3.5-flash-lite`, `google/gemini-3-flash-preview` and
`openai/gpt-oss-120b`. A request that names an unknown model gets HTTP 400 "Upstream LLM rejected the request".

The `/llm/chat` call runs the onboarding demo, and despite its name it is not a general chat endpoint. Its
`workflow` field is one of `slack_demo`, `whatsapp_demo` or `chat_gpt_demo`, and each message has the shape
`{speaker, message}`.

## Formatting raw dictation

The `/llm/format_non_english` call formats raw text in the language given by its `detected_language` and
`user_languages` fields. On 28 Nov it took raw Italian text and returned it with punctuation and
capitalisation. The `/llm/formatting` call is the app's older English formatter, and its request names two
fine-tuned models. On 28 Nov it answered HTTP 500. The cause is not known, and one possible explanation is
that the two models it names have been retired.
