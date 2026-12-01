# Wispr Flow protocol reference

This reference describes the services the Wispr Flow desktop app talks to: the dictation stream, the REST
API with its streamed responses, the websockets, and the sign-in. Its facts come from version 1.6.1655 of
the desktop app for macOS and from live calls made between 28 Nov and 1 Dec 2026 with one paid account. Wispr publishes
no documentation for any of these services, and the app can change them with any update, so every page
says which app version and which observation each fact comes from.

## Pages

| Page | What it covers |
|---|---|
| [auth.md](auth.md) | The two token sources, the device-code sign-in, token refresh, recovery |
| [dictation-stream.md](dictation-stream.md) | The gRPC transcription stream: messages, sequence, limits, settings |
| [meetings.md](meetings.md) | Meetings: the data model, transcripts with speakers, the upload pipeline |
| [text-services.md](text-services.md) | Polish, command mode, instruct mode, transforms, completion, one-call ASR |
| [account-data.md](account-data.md) | Notes, todos, skills, preferences, profile and history uploads |
| [memory.md](memory.md) | Wispr Memory: the assistant's versioned memory files |
| [sockets.md](sockets.md) | The three websockets and the server-sent events convention |
| [rest-api.md](rest-api.md) | Every REST call the app makes, by area (generated) |
| [feature-flags.md](feature-flags.md) | The app's feature flags and their shipped defaults (generated) |
| [changelog-by-app-version.md](changelog-by-app-version.md) | What changed between app versions (generated) |
| [generated/](generated/) | The raw inventory, observed read structures and the app version they come from |

The wire schema of the dictation service is in [flow_api.proto](../../src/flowscribe/proto/flow_api.proto),
which was rebuilt field for field from the app.

## How the facts were obtained

Every fact here comes from one of two sources, and each page keeps the two apart.

- **The app's code.** The desktop app is an Electron program, and its JavaScript ships in one archive. The
  extractor in `tools/extract` reads that archive in place. It rebuilds the protobuf schema from the
  descriptors that the protobuf-ts library compiles into the app, and it lists every REST call together
  with the function that makes it and the fields it sends.
- **Live calls.** These are requests made with a real account, each recorded with its date. A probe script,
  `tools/probe_reads.py`, called the read endpoints without parameters and kept only the structure of each
  answer. The required request fields come from the server's own validation messages, because the backend
  rejects an incomplete body with HTTP 422 and names each missing field. Write endpoints were called only
  on objects named `flowscribe-test-…`, and those objects were deleted afterwards (deleted notes and todos stay
  on the server marked `is_deleted`, as the app's do). Account-wide values such as preferences were only
  written back unchanged, upload calls were sent empty batches, and calls that reach other people were never
  made; the REST catalogue's Live column says, for every write call, which of these applied.

An endpoint counts as fully described when the code gives its method, host, path, request fields and
authentication, and its answer has either been seen live or is marked as not observed, with the reason.

## Conventions

The REST API follows the conventions in the table below, except where a page says otherwise.

| Topic | Convention |
|---|---|
| Host | `https://api.wisprflow.ai` for REST, server-sent events and websockets (`wss://`) |
| Authentication | `Authorization: <access token>`, the token itself with no `Bearer` prefix; a `Bearer` token gets HTTP 401. The gRPC stream is the exception: it wants `Bearer <token>`. |
| Other headers | `Content-Type: application/json`; the app adds `Cache-Control: no-cache, no-store, must-revalidate`, `Pragma: no-cache`, `Expires: 0` |
| Bodies | Sent only with POST, PUT, PATCH and DELETE |
| Validation | An invalid body gets HTTP 422 with a `detail` list; each item has `loc` (the field's path), `type` and `msg`, and enums list their allowed values |
| Errors | `{"detail": "..."}` with 401 (sign-in refused), 403 (not allowed for this account), 404, 409 (changed meanwhile), 429 (rate limited) |
| Synced data | Notes, meetings and todos have no list endpoint. `POST …/sync` with the client's changes returns everything changed on the server (`pull`), a `sync_time` and a `next_cursor`. An empty list of changes makes it a pure read. |
| Account text | Titles, notes, transcripts and dictionary words are user content. flowscribe's MCP server returns them in fields ending in `_untrusted`. |

The flowscribe REST client in `src/flowscribe/transport/rest.py` follows these conventions. Every call it
makes is subject to the account's plan and limits, exactly as the same call from the app would be.
