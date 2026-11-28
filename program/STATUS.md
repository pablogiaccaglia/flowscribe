# flowscribe program status

flowscribe is an unofficial Python client, CLI and MCP server for the Wispr Flow API, built from the
prototype in `~/Desktop/wisprflow-transcribe` (28 Nov 2026). This file is the single place where the plan,
its progress, the decisions and the open questions live. Resume any session from here.

## Where things stand (28 Nov 2026)

Phase 1 (bootstrap) is done and pushed to https://github.com/pablogiaccaglia/flowscribe. Phase 2 (extractor
and inventory) is under way: the schema and the endpoint inventory are generated; headers, sockets, flags and
the meeting-upload question remain. The protocol facts the work rests on are in
[Protocol facts established](#protocol-facts-established).

## Decisions

| Topic | Decision | Source |
|---|---|---|
| Visibility | Public repo `pablogiaccaglia/flowscribe` on Pablo's personal GitHub | Pablo, 28 Nov |
| Name | `flowscribe` for repo, package, command and MCP server | Pablo, 28 Nov |
| Scope | Document every service; implement every user-facing call | Pablo, 28 Nov |
| Auth | Read the desktop app's token, plus flowscribe's own login and refresh in a separate session | Pablo, 28 Nov |
| Write tests | On Pablo's account, only `flowscribe-test-*` objects, deleted afterwards | Pablo, 28 Nov |
| Install | GitHub only: `uv tool install git+https://github.com/pablogiaccaglia/flowscribe` (PyPI name taken) | Pablo, 28 Nov |
| Wispr identifiers | Sign-in client ID and legacy backend key read from the installed app at run time; never committed | Pablo, 28 Nov |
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
- **Never in git.** Extracted app code (kept in `~/Library/Caches/flowscribe/app-<version>/`), tokens, Wispr's
  identifiers, personal audio, transcripts and history. `tools/check_tree.py` runs before every push.
- **In git.** The generated `.proto` and endpoint tables, which describe the wire protocol.
- **Billing-type calls.** Spending, plan changes, erasure and leaving an enterprise need `confirm=True`;
  none of them is exposed through MCP.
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
| 2.4 | Headers the app sends on REST calls, and how each host is chosen | todo | |
| 2.5 | Socket protocols: sync websocket, realtime voice actions, SSE stream endpoints | todo | |
| 2.6 | Feature flags that change routing or behaviour | todo | |
| 2.7 | Meeting-upload investigation: can an uploaded file get the notetaker's speaker-labelled transcript | todo | |
| 2.8 | Version diff: rerun on a new app version and report what changed | todo | |

### Phase 3: auth

| # | Step | State | Evidence |
|---|---|---|---|
| 3.1 | App-token reader (WorkOS and Supabase sessions), expiry, identifiers | todo | |
| 3.2 | Reverse the app's WorkOS sign-in, code exchange, refresh and Supabase migration | todo | |
| 3.3 | Recovery path documented; back up the app's `session.json` | todo | |
| 3.4 | Own login and refresh with the separate store; live test | todo | |
| 3.5 | `auth status` | todo | |

### Phase 4: transport

| # | Step | State | Evidence |
|---|---|---|---|
| 4.1 | gRPC stream client and a fake gRPC server for tests | todo | |
| 4.2 | REST client: headers, hosts, error mapping; httpx MockTransport fakes | todo | |
| 4.3 | SSE reader for `*/stream` endpoints | todo | |
| 4.4 | Websocket client and fake | todo | |

### Phase 5: dictation

| # | Step | State | Evidence |
|---|---|---|---|
| 5.1 | File transcription: chunking at pauses, heartbeat coverage, retries | todo | |
| 5.2 | Live sessions from microphone or PCM source | todo | |
| 5.3 | Context, dictionary, replacements, snippets, styles, languages, raw or formatted | todo | |
| 5.4 | Opus encoding, if the server accepts it from Python | todo | |
| 5.5 | Regression: app-history comparison stays at or above 0.93 on the ten reference dictations | todo | |

### Phase 6: text services

| # | Step | State | Evidence |
|---|---|---|---|
| 6.1 | Command mode | todo | |
| 6.2 | Polish | todo | |
| 6.3 | Transform: apply, stream, suggestions, voice prompts | todo | |
| 6.4 | Instruct mode and the remaining `llm/*` endpoints | todo | |

### Phase 7: account data, read paths

| # | Step | State | Evidence |
|---|---|---|---|
| 7.1 | Profile, preferences, usage and quota, access | todo | |
| 7.2 | Dictionary personal, team, shared | todo | |
| 7.3 | Notes, todos, folders | todo | |
| 7.4 | Meetings: list, transcript, refined transcript, summary, media, speakers | todo | |
| 7.5 | Contacts, calendar, insights, memory and user context, skills, connectors | todo | |
| 7.6 | Shares, notifications, data-export status | todo | |

### Phase 8: account data, write paths

| # | Step | State | Evidence |
|---|---|---|---|
| 8.1 | Writes for every area of phase 7 | todo | |
| 8.2 | Meeting and live-transcript upload flows | todo | |
| 8.3 | `flowscribe debug cleanup` for `flowscribe-test-*` leftovers | todo | |

### Phase 9: billing, referral, promo, trial, enterprise

| # | Step | State | Evidence |
|---|---|---|---|
| 9.1 | Thin single calls with `confirm=True`; read calls tested live, spending calls marked not observed | todo | |

### Phase 10: sockets

| # | Step | State | Evidence |
|---|---|---|---|
| 10.1 | Sync websocket (`sync/check`, `sync/ws`, meeting channel) | todo | |
| 10.2 | Realtime voice actions | todo | |

### Phase 11: CLI and MCP

| # | Step | State | Evidence |
|---|---|---|---|
| 11.1 | Full CLI tree with `--json` and `--yes` | todo | |
| 11.2 | MCP server with background transcription jobs and agent instructions | todo | |
| 11.3 | Plugin manifest and `claude mcp add` instructions; fresh-session agent test | todo | |

### Phase 12: docs

| # | Step | State | Evidence |
|---|---|---|---|
| 12.1 | `docs/reference/*` complete to the stopping rule | todo | |
| 12.2 | Library, CLI and MCP guides | todo | |
| 12.3 | README; checked as GitHub renders it | todo | |

### Phase 13: audit and release

| # | Step | State | Evidence |
|---|---|---|---|
| 13.1 | Independent review of code and docs | todo | |
| 13.2 | Tree check, tag v0.1.0, end-to-end install from GitHub | todo | |
| 13.3 | Pointer from the prototype folder to the repo | todo | |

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
- **Unary `Transcribe`.** The service also has a unary `Transcribe(Request) returns (Response)`. It may avoid the
  stream's commit deadline for long files; test it in phase 5.
- **Possible device-code login.** `/device/poll` is called without auth; it may be a device-code sign-in, which
  would simplify flowscribe's own login (phase 3).

## Open questions

None yet.

## Log

- 28 Nov 2026: plan approved (plan file `~/.claude/plans/then-lets-deeply-plan-hazy-frog.md`); repo created
  locally.
