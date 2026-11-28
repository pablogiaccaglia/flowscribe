# Websockets and server-sent events

Some Wispr Flow services push data as it happens instead of answering once. Account changes, live meeting
evidence and realtime voice actions travel over websockets. Long text transforms and the device sign-in
stream their answers as server-sent events. This page describes both, from the desktop app version
1.6.1655. The frame vocabularies are extracted from the app's message handlers, and the full lists are in
[generated/endpoints.json](generated/endpoints.json). The sync socket was exercised live on 28 Nov 2026,
and the two others have not been (phase 10 of [program/STATUS.md](../../program/STATUS.md)).

## Connecting

All three websockets are on `wss://api.wisprflow.ai` and authenticate the same way. The client offers two
subprotocols, `access_token` and then the token itself, so the handshake carries
`Sec-WebSocket-Protocol: access_token, <token>`. Every frame is a JSON object with a `type` field.

| Path | What it carries | Gate in the app |
|---|---|---|
| `/api/v1/sync/ws` | Change events for the account's synced data | flag `enable-sync-ws` |
| `/api/v1/sync/ws/meeting` | Live speaker evidence while a meeting records | notetaker recording |
| `/api/v1/voice-actions/realtime` | Realtime voice actions: audio in, text and tool calls out | instruct-mode experiment |

## The sync socket

The server tells the client that something changed, and the client then fetches it with the matching REST
call. After connecting, the client sends `{"type": "subscribe"}`, or `{"type": "subscribe", "since": <seq>}`
to replay what it missed after a reconnect. It then pings every 25 seconds with `{"type": "ping", "ts": ...}`.
The app treats 60 seconds without a frame as a lost connection. Every event has `seq` and `ts` and the id of
what changed. Live on 28 Nov 2026, a subscribe was answered with a `heartbeat`, and creating and deleting a
folder produced two `folders.changed` events, each with a `folder_id`. In flowscribe these events are
`flow.events()` and `flowscribe events`.

Server events: `access.changed`, `automations.changed`, `calendar.changed`,
`enterprise.membership_changed`, `enterprise.settings_changed`, `enterprise.subscription_changed`,
`entitlements.changed`, `flow_state_job.completed`, `folders.changed`, `gap_too_large`, `heartbeat`,
`incident_banner.updated`, `learned_preferences.changed`, `meeting.changed`, `meeting.speaker_map_changed`,
`meeting.transcript_changed`, `meeting_import.changed`, `meetings_shared.changed`, `notes.changed`,
`notification.created`, `preferences.changed`, `reconnect_resync`, `shared_dictionary.changed`,
`subscription.changed`, `todos.changed`, `unread_shares.changed` and `voice_profile.ready`.

## The meeting evidence socket

While the notetaker records, the app streams speaker evidence and receives the server's current speaker
map. On opening, the client sends `resume` with the meeting id, an outbox generation, its map version and
the surfaces it can show nudges on. It also sends `finish` and `autostop_disarm`. The server answers with
`ack` and `reject` (per batch sequence number), `speaker_map` (`version`, `assignments`, `people`,
`lines`), `heartbeat`, `nudge` and `nudge_feedback_ack`.

## The realtime voice-actions socket

This socket runs the app's experimental realtime instruct mode. Audio goes in as `audio.append` frames
(`encoding: "pcm16"`, `sample_rate: 24000`, `channels: 1`, base64 audio), followed by `audio.commit`.

| Direction | Frames |
|---|---|
| Client to server | `session.update`, `audio.append`, `audio.commit`, `text.input`, `tool.result`, `session.close` |
| Server to client | `session.ready`, `transcript.delta`, `transcript.final`, `text.delta`, `text.final`, `tool.call`, `error`, `done` |

## Server-sent events

Streamed REST calls are POSTs with `Accept: text/event-stream`. The server writes events in the standard
format: an `event:` line naming the event, one or more `data:` lines, and a blank line to end it. Lines
starting with `:` are keepalives. A transform stream ends with exactly one `event: result`, whose data is
the JSON answer, or `event: error`, whose data is `{"detail": ...}`. The device sign-in's
`GET /device/stream` uses the same format. flowscribe parses these events in
`src/flowscribe/transport/rest.py` (`parse_sse`).
