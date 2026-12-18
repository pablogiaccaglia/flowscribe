# flowscribe program status

flowscribe is an unofficial Python client, CLI and MCP server for the Wispr Flow API, built from the
prototype in `~/Desktop/wisprflow-transcribe` (28 Nov 2026). This file is the single place where the plan,
its progress, the decisions and the open questions live. Resume any session from here.

## Where things stand (1 Dec 2026)

flowscribe 0.2.0 is released (https://github.com/pablogiaccaglia/flowscribe/releases/tag/v0.2.0; 0.1.0 came out
on 28 Nov), and every phase is done. Phase 15 closed the four items left after the release:

- **5.2.** `flowscribe dictate` works from a real microphone: Pablo's run gave 0.933 word similarity to the
  sentence he read (step 15.1).
- **6.3.** The free-form transform works once `allowed_tools` is sent (step 15.2).
- **8.1.** Every unguarded write call is either live-tested or recorded as not called, with the reason, in the
  catalogue's Live column; calls that reach other people are guarded (step 15.3).
- **10.2.** The voice-actions socket works and has a client; the meeting socket is switched off on the server
  for this account (`not_enabled`), so it cannot be observed (step 15.4).

What is still unknown is recorded where it applies: the `append` transform tool, the summary-language calls
(404 for every meeting tried), the folder rule calls (404 on a personal folder), the length limit of
`/llm/asr`, and the calls the catalogue marks as not called. After seven test meetings were uploaded and
deleted on 28 Nov, the weekly quota still showed `counted: 0`; deleted meetings appear not to count.

An audit later on 28 Nov (`program/AUDIT-2026-11-28.md`) checked every request, decision and commitment
against the real state and fixed what it found, including a missing live write suite.

An independent review on 28 Nov found one high-severity issue (an unguarded account deletion) and several
bugs; all are fixed, each with a regression test. Before the release, the 64 unit tests and the 13 live
checks passed.

## Decisions

| Topic | Decision | Source |
|---|---|---|
| Visibility | Public repo `pablogiaccaglia/flowscribe` on Pablo's personal GitHub | Pablo, 28 Nov |
| Name | `flowscribe` for repo, package, command and MCP server | Pablo, 28 Nov |
| Scope | Document every service; implement every user-facing call | Pablo, 28 Nov |
| Auth | Read the desktop app's token, plus flowscribe's own login and refresh in a separate session | Pablo, 28 Nov |
| Write tests | On Pablo's account, only `flowscribe-test-*` objects, deleted afterwards | Pablo, 28 Nov |
| Voice actions | Keep `flowscribe voice-action` and `flow.voice_action`; the live check runs only with `-m live_voice`, because the app keeps the feature behind a flag that is off for the account | Pablo, 1 Dec |
| Possible reach to others | `set_event_notetaker_controls` and `set_summary_language` on a shared note are guarded, because they may reach other people | Pablo, 1 Dec (second audit) |
| Release 0.2.0 | Cut after the second audit: version bump, tag `v0.2.0`, GitHub release | Pablo, 1 Dec (second audit) |
| Account-wide writes | Tested by writing back, unchanged, a value just read (preferences, profile, user context, a contact); uploads are sent empty; calls with no way back are not called | Pablo, 1 Dec |
| Outward calls | Calls that reach other people or Wispr staff (email, calendar invitations, sharing, folder members and grants, feedback, reports) are guarded and never called live | Pablo, 1 Dec |
| Install | GitHub only: `uv tool install git+https://github.com/pablogiaccaglia/flowscribe` (PyPI name taken) | Pablo, 28 Nov |
| Wispr identifiers | Sign-in client ID and legacy backend key read from the installed app at run time; never committed | Pablo, 28 Nov |
| Long recordings | `flowscribe transcribe` uses the dictation route; `--speakers` (and `flowscribe meetings upload`) uses the meeting pipeline, keeping the meeting unless `--no-keep` | Pablo, 28 Nov |
| Not implemented | `sandbox-user/*` and staff-only endpoints (`api/v1/internal/*`, `admin.wisprflow.ai`, sync `admin/test-publish`, `notification/create`, `notification/send-ios`) are documented only; no bulk or multi-account helpers for referral, promo or trial | Claude's limit, told to Pablo 28 Nov |

Defaults chosen without Pablo (revisit freely):

- **Location and identity.** Checkout at `~/Desktop/flowscribe`; commits as
  `Pablo <73782244+pablogiaccaglia@users.noreply.github.com>`, ending with
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **Licence.** MIT with an unofficial-project notice.
- **Toolchain.** Python `>=3.12`, hatchling, src layout, uv, ruff (110), pytest with pytest-asyncio, no mock
  library (in-process fakes only).
- **Libraries.** grpcio and protobuf, httpx, websockets, `mcp>=2.3,<3` (`MCPServer`, stdio); `sounddevice`
  as the optional `mic` extra.
- **Own session store.** `~/.config/flowscribe/session.json`, mode 600.
- **Never in git.** The app's code (the extractor reads the archive in place and writes none of it to disk),
  tokens, Wispr's identifiers, the account's email, name and user UUID, personal audio, transcripts and
  history. `tools/check_tree.py` runs before every push.
- **In git.** What the extractor derives: the `.proto` schema, the language codes, the endpoint inventory,
  the generated endpoint methods and reference tables, and the structure (never the values) of live answers.
- **Guarded calls.** Spending, plan changes, referral, promo and trial codes, erasure, account deletion, and
  enterprise and team actions need `confirm=True` (`--yes`); none of them is exposed through MCP.
- **Reference stopping rule.** An endpoint is complete when method, host, path, request fields and auth
  are known from the code, and its response was seen live or is marked "not observed" with the reason.

## Steps

States: `todo`, `doing`, `done`, `blocked`. Evidence names the check that showed the step worked.

### Phase 1: bootstrap

| # | Step | State | Evidence |
|---|---|---|---|
| 1.1 | Local repo, src layout, pyproject, ruff, pytest, LICENSE, .gitignore, CLAUDE.md, STATUS.md | done | `uv sync` builds; `flowscribe --version` prints 0.1.0.dev0 |
| 1.2 | `tools/check_tree.py`: refuse tokens, keys, audio and extracted code in tracked files | done | Planted fake JWT and real client ID both failed the check; clean tree passes |
| 1.3 | Package skeleton imports; `uv sync`, `pytest`, `ruff` pass | done | 3 tests pass (ASAR reader on a built archive); ruff clean; app identifiers found on the Mac |
| 1.4 | Create the public GitHub repo; first push after the tree check passes | done | https://github.com/pablogiaccaglia/flowscribe is PUBLIC, `main` pushed 28 Nov |

### Phase 2: extractor and inventory

| # | Step | State | Evidence |
|---|---|---|---|
| 2.1 | Read `app.asar` without npx (`src/flowscribe/appbundle.py`) | done | Reads the 1.6.1655 archive directly; unpacking to disk turned out unnecessary |
| 2.2 | Generate the complete `flow.proto` from the protobuf-ts definitions (messages, enums, service) | done | `src/flowscribe/proto/flow_api.proto`: 36 messages, 14 enums, 2 RPCs, 0 unresolved; 70/70 prototype fields match; same 184 request bytes |
| 2.3 | Endpoint table: method, host, path, path params, body fields, calling function | done | `docs/reference/generated/endpoints.json`: 211 calls with method; 55 further paths without a method yet (wrappers, sockets), resolved per area in phases 6-10 |
| 2.4 | Headers the app sends on REST calls, and how each host is chosen | done | Live 28 Nov: `/api/v1/user/profile` and `/meetings/weekly-quota` give 200 with the plain token, 401 with `Bearer` |
| 2.5 | Socket protocols: sync websocket, realtime voice actions, SSE stream endpoints | done | `endpoints.json` `sockets`: sync (27 server events), meeting evidence (6), voice-actions realtime (6 client, 8 server); SSE `result`/`error` |
| 2.6 | Feature flags that change routing or behaviour | done | 239 flags with shipped defaults in `endpoints.json`; routing-relevant ones noted below |
| 2.7 | Meeting-upload investigation: can an uploaded file get the notetaker's speaker-labelled transcript | done | Yes, in code: sync meeting, `refine/reset` reserves a job, `upload-url` or multipart Ogg upload, poll `status`, fetch `refined-transcript`; quota 150/week. Live proof is step 8.2 |
| 2.8 | Version diff: rerun on a new app version and report what changed | done | `tools/extract/changes.py` writes `docs/reference/changelog-by-app-version.md` on a version change; logic covered by a unit test, first real entry on the next app update |

### Phase 3: auth

| # | Step | State | Evidence |
|---|---|---|---|
| 3.1 | App-token reader (WorkOS and Supabase sessions), expiry, identifiers | done | `auth/app_session.py`; unit tests on fake folders; never refreshes (test checks the files stay unchanged) |
| 3.2 | Reverse the app's WorkOS sign-in, code exchange, refresh and Supabase migration | done | Device code flow and both refresh paths read from 1.6.1655; implemented in `auth/login.py` with unit tests; live proof in 3.4 |
| 3.3 | Recovery path documented; back up the app's `session.json` | done | `flowscribe auth backup-app-session` copied it (mode 600) before the live login; restore = quit app, copy back |
| 3.4 | Own login and refresh with the separate store; live test | done | 28 Nov: Pablo signed in via device code; separate WorkOS `sid`, same account; REST and dictation work; refresh rotated both tokens; app file fingerprint unchanged, app token still works |
| 3.5 | `auth status` | done | Shows both sources, expiry and which one is in use |

### Phase 4: transport

| # | Step | State | Evidence |
|---|---|---|---|
| 4.1 | gRPC stream client and a fake gRPC server for tests | done | `transport/grpc.py`; fake server tests; live 28 Nov: synthetic clip transcribed via the generated schema |
| 4.2 | REST client: headers, hosts, error mapping; httpx MockTransport fakes | done | `transport/rest.py`; header, retry and error tests; live `GET /api/v1/user/profile` 200 |
| 4.3 | SSE reader for `*/stream` endpoints | done | `parse_sse`, `stream_result`; unit tests; first live use in phase 6 (transform stream) |
| 4.4 | Websocket client and fake | done | `transport/sockets.py`; local websocket test checks the `access_token, <token>` subprotocol; first live use in phase 10 |

### Phase 5: dictation

| # | Step | State | Evidence |
|---|---|---|---|
| 5.1 | File transcription: chunking at pauses, heartbeat coverage, retries | done | `dictation.py`, `audio.py`; fake-server tests; live English and Italian clips pass |
| 5.2 | Live sessions from microphone or PCM source | done | `LiveSession` tested on the fake; on 1 Dec Pablo ran `flowscribe dictate --seconds 15` with a Bluetooth headset and read a fixed 16-word sentence: 15.0 s captured, 0.933 word similarity ("Please" and one "the" missing; cause not known) |
| 5.3 | Context, dictionary, replacements, snippets, styles, languages, raw or formatted | done | Settings read from the API (`account/settings.py`); language table generated (105 codes); raw mode live-checked |
| 5.4 | Opus encoding, if the server accepts it from Python | dropped | Decision (Claude, 28 Nov): PCM works and is verified; Opus would only save upload bandwidth and needs a native Opus library. Revisit if uploads become the bottleneck |
| 5.5 | Regression: app-history comparison stays at or above 0.93 on the ten reference dictations | done | 28 Nov, 10 latest dictations: raw 0.981, final 0.967 (worst 0.926), with API settings and the flowscribe identity |

### Phase 6: text services

| # | Step | State | Evidence |
|---|---|---|---|
| 6.1 | Command mode | done | `text.command`, `route_command`; live 28 Nov |
| 6.2 | Polish | done | `text.polish` with toggle instructions; live 28 Nov (custom toggle followed in 1 of 2 calls) |
| 6.3 | Transform: apply, stream, suggestions, voice prompts | done | Suggestions and apply work live; the free-form stream works once `allowed_tools` is sent (found 1 Dec in the scratchpad's request, step 15.2) |
| 6.4 | Instruct mode and the remaining `llm/*` endpoints | done | instruct, format_non_english, check_sensibility, completion, demo chat, `/llm/asr` live; `/llm/formatting` answers 500; `classify_intent`, `asr_audio_chunks`, `voice_profile` not yet exercised |

### Phase 7: account data, read paths

| # | Step | State | Evidence |
|---|---|---|---|
| 7.1 | Profile, preferences, usage and quota, access | done | `flow.account`; live 28 Nov |
| 7.2 | Dictionary personal, team, shared | done | `flow.dictionary.list()` live (2 entries); team answered 404 (no team) |
| 7.3 | Notes, todos, folders | done | Read by syncing with no local changes; live 28 Nov (0 notes, 0 todos, folders listed) |
| 7.4 | Meetings: list, transcript, refined transcript, summary, media, speakers | done | `flow.meetings.list()` live: 8 meetings, 7 with speaker-labelled transcripts rendered via the speaker map |
| 7.5 | Contacts, calendar, insights, memory and user context, skills, connectors | done | Generated `flow.api` methods (197 then; 196 since the review); `tools/probe_reads.py`: 39 of 53 parameterless reads answer 200, rest 404/422/403 recorded |
| 7.6 | Shares, notifications, data-export status | done | Same generated layer; `flow.account.data_export_status()` |

### Phase 8: account data, write paths

| # | Step | State | Evidence |
|---|---|---|---|
| 8.1 | Writes for every area of phase 7 | doing | Dictionary, folders (with their sync events) and the meeting upload are covered by `tests/live_write` (passed 28 Nov); other areas' writes reachable via `flow.api`, not yet live-tested |
| 8.2 | Meeting and live-transcript upload flows | done | `flow.meetings.upload()`, `transcribe --speakers`, `meetings upload`, MCP `speakers=true`; live 28 Nov: two-voice test clip came back as Speaker 1 / Speaker 2 with summary in under a minute; all 3 test meetings deleted. Live-transcript upload not done |
| 8.3 | `flowscribe cleanup-tests` for `flowscribe-test-*` leftovers | done | `flowscribe cleanup-tests [--dry-run]`: dictionary words, meetings, folders; live 28 Nov |

### Phase 9: billing, referral, promo, trial, enterprise

| # | Step | State | Evidence |
|---|---|---|---|
| 9.1 | Thin single calls with `confirm=True`; read calls tested live, spending calls marked not observed | done | Generated layer: guarded writes need `confirm=True`/`--yes` (unit test); reads probed live (subscription, pricing by IP, portal, promos, referral 200; leaderboard 403); no spending call run |

### Phase 10: sockets

| # | Step | State | Evidence |
|---|---|---|---|
| 10.1 | Sync websocket (`sync/check`, `sync/ws`, meeting channel) | done | `flowscribe.events`, `flow.events()`, `flowscribe events`; live 28 Nov: subscribe → heartbeat, folder create/delete → 2 `folders.changed`; reconnect and resume tested on a local server. Meeting channel not exercised (needs a live recording) |
| 10.2 | Realtime voice actions | todo | |

### Phase 11: CLI and MCP

| # | Step | State | Evidence |
|---|---|---|---|
| 11.1 | Full CLI tree with `--json` and `--yes` | done | transcribe, polish, command, instruct, meetings, dictionary, account, api (all generated methods), auth; live 28 Nov; guarded call refused without `--yes` |
| 11.2 | MCP server with background transcription jobs and agent instructions | done | 11 tools (10 at the stdio test; `flow_dictionary_add` added in phase 8); in-process tests against fakes; live over real stdio (handshake, tool list, a live call, a refused call) |
| 11.3 | Plugin manifest and `claude mcp add` instructions; fresh-session agent test | done | Install lines verified from GitHub; 28 Nov a fresh `claude -p` session (Haiku) given only the MCP server read the sign-in and quota and transcribed a clip word for word via the job tools |

### Phase 12: docs

| # | Step | State | Evidence |
|---|---|---|---|
| 12.1 | `docs/reference/*` complete to the stopping rule | done | Index with conventions; auth, dictation-stream, meetings, text-services, sockets written; rest-api and feature-flags generated (`tools/extract/gen_reference.py`); 53 internal links resolve |
| 12.2 | Library, CLI and MCP guides | done | Folded into the README's usage sections (default chosen by Claude: separate guides would repeat them) |
| 12.3 | README; checked as GitHub renders it | done | 20 internal links resolve; GitHub Markdown API renders it (12 sections, 2 tables, 7 code blocks) |

### Phase 13: audit and release

| # | Step | State | Evidence |
|---|---|---|---|
| 13.1 | Independent review of code and docs | done | 28 Nov review: 1 high, 7 medium, 8 low, privacy and docs findings; all fixed with regression tests (`tests/test_review_fixes.py`) except the free-form transform item already open |
| 13.2 | Tree check, tag v0.1.0, end-to-end install from GitHub | done | 28 Nov: tag v0.1.0 and GitHub release; clean install of the tag ran version, status, a text call, a transcription and the MCP server (11 tools) |
| 13.3 | Pointer from the prototype folder to the repo | done | `~/Desktop/wisprflow-transcribe/README.md` points to the repo; prototype files untouched |

### Phase 14: calls outside the app's API client (Pablo, 28 Nov: implement all)

About 30 calls the app makes through wrapper code instead of its standard request method (audit finding
F2). Each is read from the app's code, implemented in `src/flowscribe/api/extra.py`, unit-tested on a mock
transport, and checked live where that is safe. Calls that send email, file a report with Wispr, claim a
trial, change the onboarding state or confirm an import get client code but no live call; the reference marks
them "not called" with the reason.

| # | Step | State | Evidence |
|---|---|---|---|
| 14.1 | Read the wrapper code of every call; record method, path, body, query and answer handling | done | Facts below (28 Nov); safe reads and compute calls checked live |
| 14.2 | Zoom and Fireflies meeting imports (14 calls) | done | Extractor learned `meetingImportCall`: 12 generated methods; `flow.imports(p)` adds the two catalogs; live: both connections answer `{status}`; connect and import not called (they need a provider account or create meetings) |
| 14.3 | Meeting summary language (meeting and shared note) | done | `flow.meetings.summary_language`, `set_summary_language`; live: "isn't available for this meeting" (404) on every meeting tried |
| 14.4 | Multipart audio upload for long recordings | done | `upload(multipart=True)`, `--multipart`; unit test of checksums and ETags; live: two-voice test meeting uploaded in parts came back with both speakers, then deleted |
| 14.5 | Live-transcript and speaker-observation upload URLs; refine diagnostics; meeting report | done | Live: both upload links and diagnostics answered on a test meeting; `send_report` guarded, never called (it sends meeting data to Wispr) |
| 14.6 | Suggestion transform stream; `/llm/dictation`; voice profile with status | done | `text.apply_suggestion_stream`, `dictation.transcribe_http` (`transcribe --http`), `text.voice_profile`; live: stream rewrote text, HTTP dictation transcribed a clip; milestone values from the validator |
| 14.7 | `wispr-memory`; onboarding completion; trial extension (guarded) | done | `flow.memory` (16 calls) and `flowscribe memory`; live: onboarding, tree, runs, artifacts, grep answered, events 403; onboarding and trial guarded, never called |
| 14.8 | Gmail send; enterprise consent notices and seat requests (guarded) | done | `flow.account.gmail_send`, `consent_notice`, `request_full_seat` guarded and never called; `seat_request_status` live: 403 outside an enterprise |
| 14.9 | CLI and docs: reference pages, README, catalogue marks these calls as reached | done | `memory.md` added; meetings, text-services, dictation-stream pages extended; catalogue column "In flowscribe": 0 not reached, 0 without a method; README counts 228 calls, 211 methods |

### Phase 15: the open items (Pablo, 1 Dec: "lets tackle the open things, guide me step by step")

| # | Step | State | Evidence |
|---|---|---|---|
| 15.1 | Microphone dictation with a person speaking | done | `dictate` fixed first: end of input no longer stops the recording, `--seconds` added, the input device is named, a silent recording fails with the Microphone permission message (`tests/test_dictate_cli.py`). Pablo's run on 1 Dec: 15.0 s from the headset, 0.933 word similarity to the sentence read (14 of 16 words) |
| 15.2 | Free-form transform returns no steps | done | The scratchpad sends `allowed_tools: ["rewrite"]`; without it the answer is `{steps: []}`. Live 1 Dec: `rewrite`, `replace`, `chat`, `new_tab` answered, `append` gave "Transform did not return a tool result", unknown tools get 422. `text.transform(tools=...)`, live check `test_free_form_transform` |
| 15.3 | Unguarded write methods: classify all 104, live-test the safe ones | done | 21 outward calls guarded (Pablo), leaving 83; each has a line in `tools/extract/write_checks.py`, shown in the catalogue's Live column, checked by `tests/test_write_checks.py`. New live write tests: skills, notes, todos, folder membership, speaker reassignment, chips, preferences and profile written back, empty uploads; 8 pass, nothing left, other objects unchanged. Model calls checked live (`test_calls_that_compute_and_store_nothing`). Not called, with reasons: calls with no way back, no delete, or a provider not connected. The empty-body probe of `PUT user/profile` was accepted (204) and changed nothing (checked) |
| 15.4 | Realtime voice-actions and meeting sockets: check what enables them, exercise what the account allows | done | Voice actions: the account's `instruct-mode-experiment` flag is off, yet the server accepted sessions (`gpt-realtime-2`, openai); a typed and a spoken question answered with `text.final` + `done`; no tools offered. New `flowscribe.voice_actions`, `flow.voice_action`, `flowscribe voice-action`, unit tests against a local server, live check. Meeting socket: the app opens it only when `notetaker-streaming-speaker-labels-desktop` or `ask-anything-nudges` is on, and both are off for the account; the server closed `resume` with 1008 `not_enabled` for a finished test meeting and for one registered as recording, so not observable on this account. `cleanup-tests` checked on a real test note, todo and skill (all removed) |
| 15.5 | Docs, status, commit and push | done | `87f309b`, `c6c1ee1` and the commit closing 15.1 |

## Protocol facts established

Observed on Wispr Flow 1.6.1631 for macOS, 28 Nov 2026, with Pablo's account.

- **Dictation stream.** gRPC `flow_api.v1.TranscriptionService/TranscribeStream` on `inference.wisprflow.com:443`
  (or the allowlisted Modal host returned by `https://inference-info.wisprflow.com/dictation_url.txt`).
  Metadata: `authorization: Bearer <access token>`, `disable-formatting: true|false`. Nothing else is needed.
- **Request sequence.** `Request{init, commit=FALSE}`, then `Request{payload.audio_packets}` batches with
  `commit=FALSE`, the last with `commit=TRUE` (`Commit` enum: TRUE=1, FALSE=2). Audio is 16 kHz mono PCM16
  in 40 ms packets (`AudioEncoding.WAV=1`).
- **Responses.** `heartbeat{audio_received_seconds, commit_ack}`, `state{progress, raw_text, formatted_text}`,
  then `result{output.plaintext, output.html, status, transcript_origin, format_skip_reason}`.
- **Identifiers.** `Metadata.user_id` and `session_id` are UUIDs from the app's `config.json`
  (`prefs.user.uuid`, `prefs.sessionId`); `request_id` is a fresh UUID.
- **Token.** In `~/Library/Application Support/Wispr Flow/session.json`; `authProviderId` is `workos`, token in
  `workosSession.accessToken`, valid about 24 h.
- **Limits.** A 606 s stream uploaded at full speed hit `DEADLINE_EXCEEDED` ("no result received within
  commit deadline"); 240 s pieces work. Model chosen by the server (`canto_2.0`).
- **Fidelity.** On 6 English and 4 Italian history dictations, word similarity to the app's stored text was
  0.93-1.00 (final) and 0.93-1.00 (raw).

## Findings to carry forward

- **App version moves.** The app updated itself from 1.6.1631 to 1.6.1655 on 28 Nov during the work; the
  extractor reads whatever is installed, and `uv run python -m tools.extract --check` shows when the committed
  schema is stale.
- **Unary `Transcribe` is switched off.** The schema defines it, but the server answers `UNIMPLEMENTED: only
  transcribe_stream is supported` (live, 28 Nov). Long files stay on the chunked stream.
- **Client identity.** The stream answered identically for `Wispr Flow`/`PLATFORM_MACOS` and for
  `flowscribe`/`PLATFORM_API` (28 Nov), so flowscribe identifies itself honestly by default
  (`Dictation(identity="app")` mimics the app if ever needed).
- **Dictation needs no desktop app.** User UUID, languages, cleanup level, styles and dictionary all come from
  the API (`/user/profile`, `/user/preferences`, `/dictionary/personal`).
- **The model varies per request.** A synthetic clip on 28 Nov came back with `transcript_origin: external`,
  where the history dictations gave `canto_2.0`. The client cannot choose.
- **REST conventions.** Base URL `https://api.wisprflow.ai` (production; the app maps "staging" to
  `api-east.wisprflow.ai` and "local" to `127.0.0.1:8000`). Headers: `Content-Type: application/json`,
  `Authorization: <access token>` with no `Bearer` prefix (the gRPC stream does use `Bearer`), and
  `Cache-Control: no-cache, no-store, must-revalidate`, `Pragma: no-cache`, `Expires: 0`. The app also adds
  Sentry trace headers, which flowscribe leaves out. Bodies are sent only for POST, PUT, PATCH and DELETE.
- **Device-code sign-in exists.** `GET /device/poll?device_code=…` and `/device/stream?device_code=…`, both
  unauthenticated, always on the production host. Phase 3 starts from these.
- **Meeting pipeline.** Server-side refine (Soniox appears in its error codes) gives a speaker map, a refined
  transcript and a summary. Steps seen in the app: `POST /api/v1/meetings/sync` registers the meeting (client
  UUID); `refine/reset` reserves a job; `POST meetings/{id}/upload-url` with `{content_type, size_bytes, job_id,
  context?, dictation_context?}` returns a presigned URL, or multipart via `audio-uploads/{start,urls,complete}`
  with `content_type: audio/ogg`, `mode: primary`, parts carrying `sha256_b64`; then poll
  `GET meetings/{id}/status?client_status=…` and `GET meetings/{id}/refined-transcript` (returns a URL).
  `GET meetings/weekly-quota` gave `{counted: 0, limit: 150}` for Pablo on 28 Nov.
- **Sockets.** Websockets authenticate with the subprotocol pair `access_token, <token>`. Frame vocabularies are
  in `docs/reference/generated/endpoints.json`. The meeting socket's `finish` and `autostop_disarm` frames are
  sent outside the methods the extractor scopes to; phase 10 completes that list.
- **Flags that matter for flowscribe.** `use-candidate-asr` (A/B ASR host), `grpc-http-race` (HTTP fallback
  racing the stream), `use-opus` and `opus-desktop-experiment` (Opus audio), `grpc-timeouts` (commit and ping
  timeouts), `enable-sync-ws`, `canto-2-launch`. The app keeps the account's current values in
  `feature-flags-cache.json` in its data folder (private; never commit).
- **Sign-in (from 1.6.1655).** Device code: client UUID; browser opens
  `https://wisprflow.ai/login?device_code=…&auto_signin=…&workos_capable=true` (the app also adds
  `skip_default_trial=true&grant_weekly_bonus=true`, which flowscribe leaves out); poll
  `GET https://api.wisprflow.ai/device/poll?device_code=…` (no auth, the app polls every 10 s and also listens on
  `/device/stream` as server-sent events) until `{status: "complete", access_token, refresh_token, provider,
  first_name, last_name, …}`. The device code lives 15 min; the app gives up after 5 min.
- **Refresh.** WorkOS: `POST https://api.workos.com/user_management/authenticate`
  `{grant_type: "refresh_token", client_id, refresh_token}`, public client, `User-Agent: wispr-desktop-main/<v>`
  in the app. The client ID is the access token's `client_id` claim (the bundle's fallback is empty). Refresh
  tokens rotate, so refreshing the app's session from outside would break the app.

- **Text services (28 Nov, live).** Required fields were read from the server's validation answers (it is
  a FastAPI-style backend; no public OpenAPI schema at the usual paths). Polish `instructions` is
  `{default: {label: bool}, custom: {instruction: true}}`; transforms take named blocks
  `{name, description, content}` and a `trajectory` of items tagged by `kind` (`user_prompt` takes `message`).
  `/llm/completion` proxies OpenRouter models; `/llm/chat` is the onboarding demo (`slack_demo`,
  `whatsapp_demo`, `chat_gpt_demo`); `/llm/asr` transcribes a base64 WAV in one call.
- **Empty-body probing is only for compute endpoints.** An endpoint without required fields would run on
  `{}` (for example archiving every notification), so writes are learned from the app's code instead.

- **Meetings.** `POST /api/v1/meetings/sync {meetings: []}` returns every meeting with its `summary`,
  `notes`, `speaker_map` and `refined_transcript` inlined as JSON Lines (`{id, timestamp, text, speaker: {id,
  source, name}}` per line). Speaker names: `speaker_map.assignments[<speaker id>].consensus` keys into
  `speaker_map.people[...].name`. `GET meetings/{id}/refined-transcript` gives `{url, expires_at}`.
- **Generated endpoint layer.** `tools/extract/gen_api.py` writes `src/flowscribe/api/endpoints.py`: 211
  methods (since phase 14 taught the extractor the app's `meetingImportCall` and `dataExportCall` wrappers)
  named after the app's functions, one for each absolute path whose placeholders are whole segments. Guarded
  calls (payment, promos, referral, trial, erasure, account deletion, enterprise and team writes, team
  dictionary writes, seat requests, HIPAA agreement, and since 1 Dec the 21 calls that reach other people or
  Wispr staff, and since the second audit the calendar notetaker controls) need `confirm=True`; 55 methods in all. The calls made through other
  wrappers are hand-written in `src/flowscribe/api/extra.py`, `areas.py`, `text.py` and `dictation.py`, and
  `tools/extract/handwritten.py` maps each to its method for the catalogue.
- **Default ordering decided (Claude):** CLI and MCP (phase 11) come before writes (phase 8), because they
  make the finished read and dictation work usable; writes follow with the `flowscribe-test-` safeguards.

- **Meeting upload (live 28 Nov).** Register with `POST meetings/sync` (`id`, `title`, `created_at`,
  `modified_at` required); `POST meetings/{id}/refine/reset {job_id, audio_stop_seq: 1}`;
  `POST meetings/{id}/upload-url {content_type: "audio/ogg", size_bytes, job_id, audio_snapshot_identity}`
  where the identity is `sha256:<hex digest of the bytes>:stop:1` (job id and identity must come together);
  the answer is an S3 presigned POST `{url, fields, expires_at}`; then `GET meetings/{id}/status?
  client_status=…` (one of `awaiting_audio`, `transcribing`, `summarizing`, `complete`, `failed`,
  `abandoned`) until `refine_status` is `complete`. The status answer links to the transcript (presigned
  URL); the sync pull inlines it. Summaries contain `<@speaker:N>` placeholders, rendered with names.
  `DELETE meetings/{id}` marks the meeting deleted.

- **Dictionary writes (live 28 Nov).** `POST /api/v1/dictionary/personal` takes a bare list of the changed
  entries and upserts them by `id`. Required per entry: `id`, `word`, `is_manual`, `created_at`, `modified_at`,
  `is_deleted`, `frequency_used`, `is_snippet`, `team_dictionary_id` (the all-zero UUID for personal words).
  Removing is an upsert with `is_deleted: true`.

- **Calls outside the API client (read 28 Nov, phase 14).**
  - *Meeting imports.* `meetingImportCall(method, path, body)` wraps the standard request for Zoom and
    Fireflies: `GET …/{zoom,fireflies}/connection` (live: `{status}`), `POST …/connect` (Fireflies body
    `{api_key}`, Zoom none), `POST …/disconnect`, `GET …/catalog` (Fireflies `?skip=`, Zoom `?before=`),
    `POST …/runs` (confirms an import; body from the catalog choice), `GET …/runs/{id}`, `POST …/runs/{id}/cancel`.
  - *Summary language.* `GET|PUT /api/v1/meetings/{id}/summary-language` or `/meetings/shared/{slug}/…`,
    query `supports_name_chips`, PUT body `{language}`; answer `{default_language, chosen_language,
    supported_languages, can_choose, can_generate, versions, pending_until, body}`. Live: 404 on the meeting tried.
  - *Upload links.* `POST meetings/{id}/live-transcript/upload-url` and `…/speaker-observations/upload-url`,
    body `{content_type: "application/x-ndjson", size_bytes}`. `GET meetings/{id}/refine/canary-diagnostics`
    (live: `{enabled, controls, markers}`).
  - *Multipart upload.* `POST meetings/{id}/audio-uploads/start {job_id, content_type: "audio/ogg", mode:
    "primary"}` → `{s3_upload_id}`; `…/urls {job_id, …, s3_upload_id, parts: [{number, sha256_b64, size}]}` →
    `{parts: [{number, url, expires_at}]}`; each part `PUT` with header `x-amz-checksum-sha256`, keeping the
    answer's `etag`; `…/complete {content_type, size_bytes, job_id, audio_snapshot_identity, s3_upload_id,
    parts: [{number, etag}], mode}` → `outcome` (`completed`, `stitching_ongoing`, `missing_parts`).
  - *Meeting report.* `POST meetings/{id}/report`, multipart form (`report_id`, `purpose`, `reported_at`,
    `feedback`, `report_category`, `context_envelope`, client transcripts, notes, todos, meta, optional
    `audio`). It sends meeting data to Wispr; never called live.
  - *HTTP dictation.* `POST /llm/dictation {"request": {access_token, audio (base64 WAV), pipeline:
    ["transcribe", "align", "format"], language, app, context, user: {uuid}, metadata}}`. Live: a synthetic
    clip came back `status: formatted` with `asr_text`, `llm_text`, `detected_language`.
  - *Suggestion stream.* `POST /api/v1/transform/apply/stream {source, editable_content, read_only_content,
    suggestion_id, suggestions_count >= 1}` (server-sent events). Live: a `rewrite` step plus
    `transformed_text` and new suggestions.
  - *Voice profile.* `GET /llm/voice_profile?word_count_milestone=` with one of 2000, 12000, 37000, 87000,
    162000, 262000, 362000, 462000, 562000, 662000.
  - *Wispr Memory* (`/api/v1/wispr-memory`). `GET /onboarding`, `POST /onboarding/start`, `GET /tree`,
    `GET /file?path=`, `GET /runs`, `GET /runs/{id}`, `GET /runs/{id}/diff?path=`, `GET /blame?path=`,
    `GET /versions?path=&before=`, `GET /artifacts`, `GET /events` (live: 403), `POST /grep {query, prefix,
    cursor, limit}`, `POST /checkout`, `POST /commits {operation_id, token, operations, strict_versions}`,
    `POST /debug/curator`, `POST /debug/reset`. Live: onboarding, tree, runs, artifacts and grep answer 200.
  - *Account and enterprise.* `POST /api/v1/user/onboarding_complete?trial_variant&platform&fbp&fbc`,
    `POST /api/v1/user/claim_trial_extension?variant=`, `GET /api/v1/me/active-cost-center`,
    `POST|GET /api/v1/enterprise/seat-requests[/me]` (live `/me`: 403), `POST /api/v1/enterprise/consent/
    notice/{claim,confirm,release}` (body from the caller), `POST /api/v1/automations/actions/gmail/send`.

- **Review fixes (28 Nov).** `delete_account` (`DELETE /api/v1/support/users`), team joins and team-dictionary
  writes are now guarded; generated methods exist only for absolute paths with whole-segment placeholders;
  a full live session finishes with the audio up to the limit; refreshes take a file lock and reuse a session
  another process refreshed; a plain dictionary add keeps an existing replacement; the event stream survives
  refused handshakes and reconnects after 60 s of silence; `--yes` is refused on unguarded calls; synced
  pages are deduplicated; presigned links stay out of error messages; the read probe no longer records
  server messages; `tools/check_tree.py` also refuses the account's email, name and user UUID.
- **History rewritten (28 Nov, Pablo's decision).** Three small private values that early commits contained
  were replaced throughout the history with `git filter-repo`, and `main` and `v0.1.0` were force-pushed; the
  newest content was unchanged. A fresh clone contains none of them. GitHub still serves the replaced commits
  by their full ids until its garbage collection runs. A backup of the old history is kept outside the
  repository, at `~/Desktop/flowscribe-history-backup-2026-11-28.bundle`, and must never be pushed.

## Open items

Nothing here waits on Pablo. Each item says what it would take to close it.

- **`/llm/asr` and `/llm/dictation` length limits.** Both were tested on clips of a few seconds only; test 1, 5
  and 20 minutes before offering either as a file route.
- **The `append` transform tool.** The server accepts it but answered "Transform did not return a tool result"
  to the one prompt tried; a request that asks to add text at the end of a block may show what it needs.
- **Summary language.** The read answered 404 "isn't available for this meeting" for every meeting tried, and the
  write was not tried; a meeting recorded in the app, or a longer one, may be needed.
- **Folder rules.** The meeting-rule calls answered 404 "Folder not found" on a new personal folder; a shared or
  team folder may be what they need.
- **Meeting uploads longer than 3 h 5 min.** The app stops its own recordings at 2 h 58 min (10,800 s minus
  120 s, in the app's code), and Wispr's help pages give the same cap, but that cap is the app's: on 18 Dec 2026
  the server processed an uploaded 3 h 5 min recording in full, with four speakers. The help pages also name an
  upload size limit without a number. A longer test file (5 or 8 hours) would show where the server stops; if it
  refuses or cuts one, flowscribe would need to split the file into meetings and join the transcripts, with
  speaker numbers that do not carry across pieces.
- **Choosing the upload route automatically.** `--multipart` is still opt-in; the single-form route has not been
  tried on a file above a few MB. Making multipart the default above one part (5 MiB) would match the app.
- **Calls not called.** The REST catalogue's Live column gives, for each write call never made, why not.

## Open questions

None yet.

## Log

- 28 Nov 2026: plan approved (plan file `~/.claude/plans/then-lets-deeply-plan-hazy-frog.md`); repo created
  locally.
- 1 Dec 2026: phase 15 opened for the four open items; the free-form transform fixed (`allowed_tools`).
- 1 Dec 2026: phase 15 closed: dictation from the microphone confirmed by Pablo, writes recorded, voice-actions client added, meeting socket off for the account.
- 1 Dec 2026: second audit (`program/AUDIT-2026-12-01.md`): 9 findings of its own and 17 from an independent review fixed, read probe rerun, two questions for Pablo.
- 1 Dec 2026: 0.2.0 released (tag `v0.2.0`), after the second audit; `set_event_notetaker_controls` and the shared-note summary language guarded.
- 18 Dec 2026: multipart part size fixed to 5 MiB (the server refused 8 MiB parts with HTTP 422); a 3 h 5 min recording then went through the meeting pipeline in full. Two open items added on meeting length and the upload route.
