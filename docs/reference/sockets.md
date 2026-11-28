# Websockets and server-sent events

Some Wispr Flow services push data to the client as it happens, instead of answering a single request. Account changes, live speaker evidence from meetings and realtime voice actions travel over websockets. Long text transforms and the device sign-in stream their answers as server-sent events. Both mechanisms are described as they work in version 1.6.1655 of the desktop app. The frame vocabularies were extracted from the app's message handlers, and the full lists are in [generated/endpoints.json](generated/endpoints.json). The sync socket was exercised live on 28 Nov 2026,
and the two others have not been (phase 10 of [program/STATUS.md](../../program/STATUS.md)).

## Connecting

All three websockets are on `wss://api.wisprflow.ai`, and all three authenticate the same way. The client offers two subprotocols, first `access_token` and then the token itself, so the handshake carries `Sec-WebSocket-Protocol: access_token, <token>`. Every frame on these sockets is a JSON object with a `type` field. The table lists the three paths, what each carries, and the condition under which the app opens it.

| Path | What it carries | Gate in the app |
|---|---|---|
| `/api/v1/sync/ws` | Change events for the account's synced data | flag `enable-sync-ws` |
| `/api/v1/sync/ws/meeting` | Live speaker evidence while a meeting records | notetaker recording |
| `/api/v1/voice-actions/realtime` | Realtime voice actions: audio in, text and tool calls out | instruct-mode experiment |

## The sync socket

On the sync socket, the server tells the client what changed in the account's synced data, and the client then fetches the new state with the matching REST call. After connecting, the client sends `{"type": "subscribe"}`, or `{"type": "subscribe", "since": <seq>}`
to replay what it missed after a reconnect. It then pings every 25 seconds with `{"type": "ping", "ts": ...}`.
The app treats 60 seconds without a frame as a lost connection. Every event has `seq` and `ts` and the id of
what changed. Live on 28 Nov 2026, a subscribe was answered with a `heartbeat`, and creating and deleting a
folder produced two `folders.changed` events, each with a `folder_id`. In flowscribe these events are
`flow.events()` and `flowscribe events`.

The app's handlers recognise these server events on the sync socket: `access.changed`, `automations.changed`, `calendar.changed`, `enterprise.membership_changed`, `enterprise.settings_changed`, `enterprise.subscription_changed`, `entitlements.changed`, `flow_state_job.completed`, `folders.changed`, `gap_too_large`, `heartbeat`, `incident_banner.updated`, `learned_preferences.changed`, `meeting.changed`, `meeting.speaker_map_changed`, `meeting.transcript_changed`, `meeting_import.changed`, `meetings_shared.changed`, `notes.changed`, `notification.created`, `preferences.changed`, `reconnect_resync`, `shared_dictionary.changed`, `subscription.changed`, `todos.changed`, `unread_shares.changed` and `voice_profile.ready`.

## The meeting evidence socket

The app uses the meeting evidence socket while the notetaker records a meeting. Over this socket the app streams evidence about who is speaking, and it receives the server's current speaker map in return. When the socket opens, the client sends a `resume` frame with the meeting id, an outbox generation, the version of the speaker map it holds and the surfaces on which it can show nudges. The client also sends `finish` and `autostop_disarm`. The server answers each batch with `ack` or `reject`, identifying the batch by its sequence number. It also sends `speaker_map` (with `version`, `assignments`, `people` and `lines`), `heartbeat`, `nudge` and `nudge_feedback_ack`.

## The realtime voice-actions socket

The app uses the realtime voice-actions socket for its experimental realtime instruct mode. The client sends audio as `audio.append` frames, each holding base64 audio with `encoding: "pcm16"`, `sample_rate: 24000` and `channels: 1`, and follows them with `audio.commit`. The table lists the frames that travel in each direction.

| Direction | Frames |
|---|---|
| Client to server | `session.update`, `audio.append`, `audio.commit`, `text.input`, `tool.result`, `session.close` |
| Server to client | `session.ready`, `transcript.delta`, `transcript.final`, `text.delta`, `text.final`, `tool.call`, `error`, `done` |

## Server-sent events

A streamed REST call is a POST request with the header `Accept: text/event-stream`. The server writes its events in the standard server-sent events format. Each event is an `event:` line that names it, then one or more `data:` lines, then a blank line that ends it. Lines that start with `:` are keepalives. A transform stream ends with exactly one final event. That event is either `event: result`, whose data is the JSON answer, or `event: error`, whose data is `{"detail": ...}`. The device sign-in's `GET /device/stream` uses the same format. In flowscribe, `parse_sse` in `src/flowscribe/transport/rest.py` parses these events.
