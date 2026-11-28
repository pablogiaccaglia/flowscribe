# The dictation stream

Every dictation in the Wispr Flow app is one bidirectional gRPC stream. The client sends the account's
settings and then the audio, and the server answers with progress and finally the text. flowscribe uses the
same stream to transcribe files. This page describes it as observed in app version 1.6.1655 and in live
calls on 28 Nov 2026. The complete message definitions are in
[flow_api.proto](../../src/flowscribe/proto/flow_api.proto), rebuilt from the app.

## Service and connection

The service is `flow_api.v1.TranscriptionService`, with two methods.

| Method | Kind | State |
|---|---|---|
| `TranscribeStream(stream Request) returns (stream Response)` | bidirectional | used by the app for every dictation |
| `Transcribe(Request) returns (Response)` | unary | defined, but the server answers `UNIMPLEMENTED: only transcribe_stream is supported` (live, 28 Nov) |

The host is `inference.wisprflow.com:443` over TLS. Before each dictation the app also fetches
`https://inference-info.wisprflow.com/dictation_url.txt`. It accepts the host named there only if it is one
of two allowed names, the default above or `wispr-ai-prod--prod-grpc-server-flowgrpcserver.us-east.modal.direct`.
Each call carries two metadata entries:

| Metadata | Value |
|---|---|
| `authorization` | `Bearer <access token>` (unlike the REST API, the prefix is required here) |
| `disable-formatting` | `true` for raw text only, `false` for Wispr's formatting pass |

Nothing else is needed. In particular, the Baseten keys and model ids that older clients sent are gone
from version 1.6.

## Request sequence

A dictation is a series of `Request` messages, each with a `commit` value: `COMMIT_FALSE` (2) while more
is coming, `COMMIT_TRUE` (1) on the last.

1. **Init.** `Request{init, commit: FALSE}`. `init.metadata` identifies the request and the client;
   `init.preferences` carries the account's settings (see [Account settings](#account-settings)).
2. **Context, optional.** `Request{context}`: the app's name, URL and type, the text around the cursor,
   and words read from the screen. These help the formatter continue in place.
3. **Audio.** `Request{payload.audio_packets.items: [...]}`, where each item is 40 ms of 16 kHz mono 16-bit
   PCM (1,280 bytes) when `metadata.audio_encoding` is `AUDIO_ENCODING_WAV`. The app also supports Opus
   packets behind a feature flag. flowscribe sends 25 packets (one second) per request.
4. **Commit.** The last audio request carries `commit: TRUE`, and the client then closes its side.

`Metadata` requires three UUIDs: `user_id` (the account's), `session_id` (the app's session) and a fresh
`request_id`. The server validates the UUID format. `client` names the client: the app sends
`{name: "Wispr Flow", platform: PLATFORM_MACOS, version: 1.6.x}`. flowscribe sends
`{name: "flowscribe", platform: PLATFORM_API, version: 0.1.x}`, and the server answered identically on
28 Nov.

## Responses

The server sends a stream of `Response` messages, each holding one of four things.

| Field | Content | When |
|---|---|---|
| `heartbeat` | `audio_received_seconds`, `commit_ack` | Regularly while audio arrives; `commit_ack` after the commit |
| `state` | `progress.transcriber` (audio transcribed so far), `raw_text`, `formatted_text`, `confidence` | As transcription and formatting advance |
| `all_states` | A list of states | Not observed |
| `result` | `output.plaintext`, `output.html`, `status`, `transcript_origin`, `format_skip_reason`, `audio_duration` | Once, at the end |

`result.status` is `RESULT_STATUS_FORMATTED`, `RESULT_STATUS_RAW_TRANSCRIPT` (formatting disabled or
skipped) or `RESULT_STATUS_ERROR`. `transcript_origin` names the model that answered. The server chooses it
and the client cannot: on 28 Nov the history dictations came back as `canto_2.0` and a synthetic clip as
`external`. The heartbeat's `audio_received_seconds` and the state's progress together show how much of the
audio the server handled. flowscribe compares them with what it sent and warns when a piece falls short.

## Limits

- **Length.** A 606-second stream uploaded at full speed failed with `DEADLINE_EXCEEDED: no result received
  within commit deadline`, and pieces of 240 seconds worked (28 Nov). flowscribe therefore cuts files at the
  longest pause in each 240-second window.
- **Speed.** An 85-minute meeting went through as 27 consecutive streams in 4 minutes 52 seconds.
- **Fidelity.** On the ten most recent dictations stored by the app, re-sent through flowscribe, word
  similarity to the app's own text was 0.981 for raw text and 0.967 for formatted text (28 Nov).

## Account settings

The app fills `init.preferences` from the account, and flowscribe reads the same values from the API.

| Preference field | Source |
|---|---|
| `user` (first and last name, email) | `GET /api/v1/user/profile` |
| `language` | `GET /api/v1/user/preferences` → `preferences.output_languages`, mapped through the app's code table ([language_codes.json](../../src/flowscribe/proto/language_codes.json), 105 codes such as `en`, `engb`, `it`, `hien`) |
| `vocabulary.dictionary_personal`, `dictionary_personal_starred` | `GET /api/v1/dictionary/personal`, entries without a replacement |
| `replacements.replacements_personal`, `snippets_personal` | The same entries with a replacement, split by `is_snippet` |
| `style_config.editing_strength` | `preferences.auto_cleanup_level`: `high` → `MEDIUM`, `medium` → `LIGHT`, anything else → `VERBATIM` |
| `style_config.general_style` | `preferences.personalization_styles`, used only when `personalizationOnboardingCompleted` is true; otherwise unspecified |

The metadata's `user_id` is the profile's `user_id`, a UUID. `session_id` is any UUID the client keeps for
its session.

## Feature flags that affect dictation

These flags (see [feature-flags.md](feature-flags.md)) change how the app dictates. The account's values
come from the flag service, and all of them ship turned off.

| Flag key | Effect in the app |
|---|---|
| `use-candidate-asr` | Sends the stream to an A/B test host (a `wispr-ai-abtest--…modal.direct` name) instead of the default |
| `grpc-http-race` | Races the stream against an HTTP fallback for short dictations |
| `use-opus`, `opus-desktop-experiment` | Sends Opus packets instead of PCM |
| `grpc-timeouts` | Sets the commit and keepalive timeouts from the flag's payload |
| `canto-2-launch` | Introduces the `canto_2.0` model to the account |

## A second route: one-call transcription

`POST /llm/asr` with `{"audio": <base64 WAV>, "language": "en", "prompt": ""}` transcribes a whole file
in one HTTP call and answers `{content, detected_language}`. The app uses it as a fallback when the stream
fails. It worked on a 4-second clip on 28 Nov; its length limit has not been tested.
