# The dictation stream

The Wispr Flow app sends every dictation over one bidirectional gRPC stream. The client sends the account's settings and then the audio, and the server answers with progress messages and, at the end, the text. flowscribe transcribes files over the same stream. What this page describes was observed in app version 1.6.1655 and in live calls made on 28 Nov 2026. The complete message definitions, rebuilt from the app, are in
[flow_api.proto](../../src/flowscribe/proto/flow_api.proto).

## Service and connection

The service is `flow_api.v1.TranscriptionService`, and it has two methods.

| Method | Kind | State |
|---|---|---|
| `TranscribeStream(stream Request) returns (stream Response)` | bidirectional | used by the app for every dictation |
| `Transcribe(Request) returns (Response)` | unary | defined, but the server answers `UNIMPLEMENTED: only transcribe_stream is supported` (live, 28 Nov) |

The app connects to `inference.wisprflow.com:443` over TLS. Before each dictation it also fetches
`https://inference-info.wisprflow.com/dictation_url.txt`, which names a host. The app uses that host only if it is one of two allowed names: the default above or `wispr-ai-prod--prod-grpc-server-flowgrpcserver.us-east.modal.direct`.
Each call carries two metadata entries:

| Metadata | Value |
|---|---|
| `authorization` | `Bearer <access token>` (unlike the REST API, the prefix is required here) |
| `disable-formatting` | `true` for raw text only, `false` for Wispr's formatting pass |

A call needs no other metadata. Version 1.6 does not send the Baseten keys and model ids that older clients included.

## Request sequence

A dictation is a series of `Request` messages. Each one carries a `commit` value, which is `COMMIT_FALSE` (2) while more messages are coming and `COMMIT_TRUE` (1) on the last one.

1. **Init.** The client first sends `Request{init, commit: FALSE}`. Its `init.metadata` identifies the request and the client, and `init.preferences` carries the account's settings, which [Account settings](#account-settings) lists.
2. **Context, optional.** A `Request{context}` gives the app's name, URL and type, the text around the cursor, and words read from the screen. The formatter uses them to continue the text in place.
3. **Audio.** The audio follows as `Request{payload.audio_packets.items: [...]}`. When `metadata.audio_encoding` is `AUDIO_ENCODING_WAV`, each item is 40 ms of 16 kHz mono 16-bit PCM (1,280 bytes). The app can also send Opus packets, but only when a feature flag turns them on. flowscribe sends 25 packets (one second) per request.
4. **Commit.** The last audio request carries `commit: TRUE`, and after it the client closes its side of the stream.

`Metadata` requires three UUIDs, and the server rejects any value that is not in UUID format. `user_id` is the account's ID, `session_id` is the app's session, and `request_id` is a fresh UUID for each request. The `client` field names the client. The app sends `{name: "Wispr Flow", platform: PLATFORM_MACOS, version: 1.6.x}`, while flowscribe sends
`{name: "flowscribe", platform: PLATFORM_API, version: 0.1.x}`. On 28 Nov the server answered flowscribe the same way it answers the app.

## Responses

The server answers with a stream of `Response` messages, and each message holds one of four fields.

| Field | Content | When |
|---|---|---|
| `heartbeat` | `audio_received_seconds`, `commit_ack` | Regularly while audio arrives; `commit_ack` after the commit |
| `state` | `progress.transcriber` (audio transcribed so far), `raw_text`, `formatted_text`, `confidence` | As transcription and formatting advance |
| `all_states` | A list of states | Not observed |
| `result` | `output.plaintext`, `output.html`, `status`, `transcript_origin`, `format_skip_reason`, `audio_duration` | Once, at the end |

`result.status` is `RESULT_STATUS_FORMATTED`, `RESULT_STATUS_RAW_TRANSCRIPT` when formatting was disabled or skipped, or `RESULT_STATUS_ERROR`. `transcript_origin` names the model that produced the text. The server picks this model, and the client has no way to choose it. On 28 Nov the dictations taken from the app's history came back as `canto_2.0`, and a synthetic clip came back as
`external`. To see how much of the audio the server handled, read the heartbeat's `audio_received_seconds` together with the state's progress. flowscribe compares both values with the audio it sent and warns when the server handled less than flowscribe sent for a piece of the file.

## Limits

- **Length.** On 28 Nov a 606-second stream uploaded at full speed failed with `DEADLINE_EXCEEDED: no result received
  within commit deadline`, while 240-second pieces went through. For that reason flowscribe cuts each file at the longest pause in every 240-second window.
- **Speed.** An 85-minute meeting was transcribed as 27 consecutive streams in 4 minutes 52 seconds.
- **Fidelity.** On 28 Nov, flowscribe re-sent the ten most recent dictations stored by the app and compared its text with the app's own. Word similarity was 0.981 for raw text and 0.967 for formatted text.

## Account settings

The app fills `init.preferences` from the account, and flowscribe reads the same values from the API endpoints in this table.

| Preference field | Source |
|---|---|
| `user` (first and last name, email) | `GET /api/v1/user/profile` |
| `language` | `GET /api/v1/user/preferences` → `preferences.output_languages`, mapped through the app's code table ([language_codes.json](../../src/flowscribe/proto/language_codes.json), 105 codes such as `en`, `engb`, `it`, `hien`) |
| `vocabulary.dictionary_personal`, `dictionary_personal_starred` | `GET /api/v1/dictionary/personal`, entries without a replacement |
| `replacements.replacements_personal`, `snippets_personal` | The same entries with a replacement, split by `is_snippet` |
| `style_config.editing_strength` | `preferences.auto_cleanup_level`: `high` → `MEDIUM`, `medium` → `LIGHT`, anything else → `VERBATIM` |
| `style_config.general_style` | `preferences.personalization_styles`, used only when `personalizationOnboardingCompleted` is true; otherwise unspecified |

The metadata's `user_id` is the `user_id` from the profile, which is a UUID. `session_id` can be any UUID, as long as the client keeps it for the whole session.

## Feature flags that affect dictation

The feature flags in this table change how the app dictates, and [feature-flags.md](feature-flags.md) describes them. The flag service supplies each account's values, and all of these flags ship turned off.

| Flag key | Effect in the app |
|---|---|
| `use-candidate-asr` | Sends the stream to an A/B test host (a `wispr-ai-abtest--…modal.direct` name) instead of the default |
| `grpc-http-race` | Races the stream against an HTTP fallback for short dictations |
| `use-opus`, `opus-desktop-experiment` | Sends Opus packets instead of PCM |
| `grpc-timeouts` | Sets the commit and keepalive timeouts from the flag's payload |
| `canto-2-launch` | Introduces the `canto_2.0` model to the account |

## Two more routes: one-call transcription

Two HTTP endpoints transcribe a whole short file in one call. The app falls back to them when the stream
fails. Their length limits have not been tested, so flowscribe uses the stream for recordings.

- **`POST /llm/dictation`** is the app's own fallback for a dictation. The body is `{"request": {...}}`:
  `access_token`, `audio` (a base64 WAV) or `audio_packets`, and `pipeline`, the processing steps
  (`["transcribe", "align", "format"]`, or without `"format"` for raw text). It also carries `language`,
  `app`, `context` (app, words on screen, dictionary, the person's name), `user: {uuid}` and `metadata`
  (`session_id`, `environment`). The answer has `status`, `asr_text` (raw), `llm_text` (formatted),
  `detected_language` and timings. On 28 Nov 2026 a 3-second clip came back `formatted`. In flowscribe this
  route is `flow.dictation.transcribe_http`, and `flowscribe transcribe --http` on the command line.
- **`POST /llm/asr`** with `{"audio": <base64 WAV>, "language": "en", "prompt": ""}` answers
  `{content, detected_language}`. It worked on a 4-second clip on 28 Nov. In flowscribe it is
  `flow.text.transcribe_wav`.
