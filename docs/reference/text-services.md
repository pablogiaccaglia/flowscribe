# Text services

Besides transcription, Wispr Flow offers a set of text tools. The app uses them to rewrite a selection, to
act on a spoken instruction, to format raw dictation and to run its assistant. Each tool is one REST call
that takes text and returns text, and none of them changes data stored in the account. The required fields
below come from the server's validation answers, and every answer shape was observed live on
28 Nov 2026 (app version 1.6.1655).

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
| `POST /api/v1/transform/apply/dynamic/stream` | `content`, `trajectory` | server-sent events; see below | `text.transform()` |
| `POST /llm/completion` | `model`, `messages` | `{content}` | `text.completion()` |
| `POST /llm/chat` | `workflow`, `messages` | `{content}` | `text.demo_chat()` |
| `POST /llm/classify_intent` | `config`, `routes`, `context` | not observed | `text.classify_intent()` |
| `POST /llm/asr` | `audio` | `{content, detected_language}` | `text.transcribe_wav()` |

## Polish

Polish rewrites a selection. Its `instructions` field is an object of toggles,
`{"default": {<label>: true|false}, "custom": {<free-text instruction>: true}}`. The app ships five default
toggles switched on ("Make more concise", "Reword for clarity", "Reorder for readability", "Add structure
for readability", "Maintain your tone") and two switched off ("Clarify main point", "Refine phrasing for
impact"). A person's own instructions go under `custom`. With empty objects the server applies its default
cleanup.

On 28 Nov the answer reported `used_provider: {kind: "openai", model: "gpt-5-nano"}`. With the custom
instruction "Translate into Italian", the same request translated the text in one of two calls and left it
in English in the other. A custom instruction is therefore a hint that the model may not follow.

## Transforms

Transforms rewrite named blocks of text. `content` is `{"editable": [...], "read_only": [...]}`, and each
block is `{name, description, content}`. `trajectory` is a list of items tagged by `kind`, one of
`user_prompt`, `chat`, `rewrite`, `replace` and `new_tab`. A `user_prompt` item carries the instruction in
`message`.

`apply/suggestion` applies one of the server's suggestions by id, such as `concise`, with an empty
trajectory. On 28 Nov it returned `steps: [{kind: "rewrite", documents: [{name, text}]}]` with the
shortened block.

`apply/dynamic/stream` is the free-form variant. It answers with server-sent events and ends with
`event: result`, whose data is `{steps, ...}` (see [sockets.md](sockets.md#server-sent-events)). On
28 Nov it validated a request with one block and one `user_prompt` but returned no steps, with and without
a `source` field. Why is not known. The candidates are an account flag, a block format only the app's
scratchpad uses, or a field the app adds from the scratchpad's state.

## Completion and the demo chat

`/llm/completion` forwards a chat completion to OpenRouter: `{"model", "messages", "max_tokens",
"client_type": "OPENROUTER", "tools"}`. The app's extensions name four models,
`google/gemini-3.5-flash`, `google/gemini-3.5-flash-lite`, `google/gemini-3-flash-preview` and
`openai/gpt-oss-120b`. An unknown model gets HTTP 400 "Upstream LLM rejected the request".

`/llm/chat` is the onboarding demo, not a general chat. `workflow` is one of `slack_demo`, `whatsapp_demo`
or `chat_gpt_demo`, and each message is `{speaker, message}`.

## Formatting raw dictation

`/llm/format_non_english` formats raw text in a given language (`detected_language`, `user_languages`).
On 28 Nov it returned Italian raw text punctuated and capitalised. `/llm/formatting` is the app's older
English formatter, which names two fine-tuned models in its request. On 28 Nov it answered HTTP 500, so the
models it names appear to be retired.
