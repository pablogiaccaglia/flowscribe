# Meetings

Wispr Flow's notetaker records meetings and turns each one into a transcript with speaker labels and a summary. The work happens on Wispr's servers. The app uploads the recording, and the server separates the speakers, transcribes the audio and writes the summary. The server's error codes name Soniox, a third-party speech recognition service. The pipeline accepts any recording, and `flowscribe transcribe --speakers` uses it that way, sending a recording through the same steps the app uses. The behaviour described here was observed in app version 1.6.1655 and tested live on 28 Nov 2026.

## Reading meetings

The server has no endpoint that lists meetings. The app keeps its meetings in step with the server through `POST /api/v1/meetings/sync` instead. It sends its local changes as `{"meetings": [...]}` and receives everything that changed on the server. A call with an empty list only reads, and on 28 Nov such a call returned all 8 meetings of the test account and changed nothing.

The answer holds the meetings in `pull`, together with `acked`, `rejected`, `sync_time`, `next_cursor` and `has_prior_ios_notetaker_meeting`. Each meeting in `pull` has the following fields, among others:

| Field | Meaning |
|---|---|
| `id`, `title`, `created_at`, `modified_at`, `ended_at`, `is_deleted` | Identity and dates |
| `summary` | The summary in Markdown, with speaker placeholders such as `<@speaker:1>` |
| `notes` | Notes written during the meeting |
| `refine_status` | `complete` once processing finished |
| `refined_transcript` | The transcript, inlined as JSON Lines (one utterance per line) |
| `speaker_map` | Who each speaker number is |
| `current_job_id`, `refined_uploaded_at`, `slug`, `visibility` | Processing and sharing state |

Each line of the transcript is a JSON object of the form `{"id", "timestamp", "text", "speaker": {"id", "source", "name"}}`. The speaker's name comes from the meeting's speaker map, where `speaker_map.assignments["<speaker number>"].consensus` is a key into `speaker_map.people` and the matching entry holds the `name`. A speaker who is not linked to a person keeps only a number, which flowscribe prints as "Speaker 2". The summary refers to speakers by the same numbers, through placeholders written as `<@speaker:N>`. A person the summary names who is not a speaker in the meeting comes as `<@personN:n=Name>` (seen 18 Dec 2026), and flowscribe prints the name alone.

Two more read calls are available. A call to `GET /api/v1/meetings/{id}/refined-transcript` returns `{url, expires_at}`, a short-lived link to the same transcript. A call to `GET /api/v1/meetings/weekly-quota` returns the account's weekly meeting quota as `{counted, limit, remaining, week_started_at, resets_at}`, and the test account's limit was 150 meetings a week. After seven test meetings had been uploaded and deleted on 28 Nov 2026, the quota still showed `counted: 0`, so deleted meetings appear not to count.

## Uploading a recording

The steps in the list that follows copy the way the app uploads a recorded call. They were tested live on 28 Nov with a 23-second test recording of two voices. The server returned the voices as Speaker 1 and Speaker 2, with an accurate summary, in under a minute.

1. **Encode the audio.** The recording is encoded as Ogg Opus, which the app uploads with the content type `audio/ogg`. flowscribe encodes mono audio at 48 kHz and 32 kbit/s.
2. **Register the meeting.** Send `POST /api/v1/meetings/sync` with one new meeting in the list. The meeting needs `id` (a new UUID), `title`, `created_at` and `modified_at`, and flowscribe also sends `ended_at`, `finalized: true` and `is_recording: false`. The answer lists the meeting's id in `acked`.
3. **Reserve a job.** Send `POST /api/v1/meetings/{id}/refine/reset` with `{"job_id": <new UUID>, "audio_stop_seq": 1}`. The stop sequence counts how many times the recording stopped, so a single recording has 1.
4. **Ask for the upload target.** Send `POST /api/v1/meetings/{id}/upload-url` with `content_type: "audio/ogg"`, `size_bytes`, `job_id` and `audio_snapshot_identity`. The snapshot identity is `sha256:<hex SHA-256 of the exact bytes>:stop:1`, and the server rejects a job id sent without it, answering "Job ID and audio snapshot identity must be supplied together". The answer is an S3 presigned POST made of `url`, `fields` (which include a SHA-256 checksum of the bytes) and `expires_at`.
5. **Upload the file.** Post it to `url` as a multipart form that holds the `fields` and the file. S3 answers 204.
6. **Wait for processing.** Poll `GET /api/v1/meetings/{id}/status?client_status=transcribing`. The `client_status` parameter is required and must be one of `awaiting_audio`, `transcribing`, `summarizing`, `complete`, `failed` or `abandoned`. The answer's `refine_status` moved from `awaiting_audio` through `summarizing` to `complete`. The finished answer holds the summary, the speaker map and `refined_transcript`, which in this answer is a presigned link to the JSON Lines file. The sync, by contrast, inlines the text itself.
7. **Delete the meeting** if it is no longer needed. Send `DELETE /api/v1/meetings/{id}`. After that the sync reports the meeting with `is_deleted: true`, and the server no longer serves its transcript.

### Uploading in parts

For long recordings the app sends the audio in parts instead of one form. flowscribe does the same with
`upload(multipart=True)` (`--multipart` on the command line). Steps 4 and 5 above are then replaced by
three calls:

1. `POST /api/v1/meetings/{id}/audio-uploads/start` with `{job_id, content_type: "audio/ogg", mode:
   "primary"}` answers `{s3_upload_id}`.
2. To get an upload link for each part, send `POST …/audio-uploads/urls` with the same fields, the `s3_upload_id` and `parts: [{number, sha256_b64, size}]`. The server answers with a presigned `url` for each part. Every part except the last must be exactly 5 MiB (5,242,880 bytes). S3 requires parts of at least that size, and in a live test on 18 Dec 2026 Wispr's server answered HTTP 422 to a larger part. The app (version 1.6.1869) uses the same part size, and so does flowscribe.
3. Each part is sent with `PUT` to its link, with its base64 SHA-256 in the `x-amz-checksum-sha256` header.
   S3 answers with an `etag`. `POST …/audio-uploads/complete` then sends `content_type`, `size_bytes`,
   `job_id`, `audio_snapshot_identity`, `s3_upload_id` and `parts: [{number, etag}]`, and answers with an
   `outcome` (`completed`, `stitching_ongoing` or `missing_parts`).

Live on 28 Nov 2026, a two-voice test recording uploaded this way came back with both speakers.

## Summary language, upload links, diagnostics and reports

- **Summary language.** `GET /api/v1/meetings/{id}/summary-language?supports_name_chips=true` returns
  `{default_language, chosen_language, supported_languages, can_choose, can_generate, versions,
  pending_until, body}`, and `PUT` with `{language}` asks for the summary in another language. A shared
  note has the same calls under `/api/v1/meetings/shared/{slug}/summary-language`. On 28 Nov 2026 the server
  answered "Summary language isn't available for this meeting" (HTTP 404) for every meeting tried, including
  a fresh test meeting, so when the option applies is not known. Changing a shared note's language may
  reach the note's owner and recipients, so in flowscribe `set_summary_language(share_slug=...)` needs
  `confirm=True`.
- **Upload links.** While recording, the app uploads its own live transcript and its speaker observations
  as NDJSON files. `POST meetings/{id}/live-transcript/upload-url` and `…/speaker-observations/upload-url`,
  with `{content_type: "application/x-ndjson", size_bytes}`, return the upload target. Both answered on a
  test meeting on 28 Nov.
- **Diagnostics.** `GET meetings/{id}/refine/canary-diagnostics` returned `{enabled, controls, markers}`.
- **Reports.** `POST meetings/{id}/report` sends a meeting package to Wispr as a multipart form, for
  feedback or for model training (the `purpose` field). The form carries the meeting's transcripts, notes,
  todos and optionally its audio. Because it shares the meeting's content with Wispr, flowscribe requires
  `confirm=True`, and it was never called live.

## Importing from Zoom and Fireflies

The notetaker can import meetings recorded by Zoom or Fireflies. In flowscribe these calls are
`flow.imports("zoom")` and `flow.imports("fireflies")`, and on the command line `flowscribe imports`.

| Call | Meaning |
|---|---|
| `GET /api/v1/meeting-import/{provider}/connection` | `{status}`; both answered `disconnected` on 28 Nov 2026 |
| `POST …/connect` | Fireflies takes `{api_key}`; Zoom takes no body and answers with what the app needs to finish the sign-in |
| `POST …/disconnect` | removes the connection |
| `GET …/catalog` | the meetings that can be imported; Fireflies pages with `?skip=`, Zoom with `?before=` |
| `POST …/runs` | imports the chosen meetings into the account |
| `GET …/runs/{id}`, `POST …/runs/{id}/cancel` | follows or cancels an import |

Only the connection status was called live, because connecting needs an account at the provider and
importing creates meetings.

## Editing a meeting

- **Moving lines to another speaker.** `PATCH /api/v1/meetings/{id}/transcript-speakers` takes `entry_ids`
  (the `id` of each line in the refined transcript), the target speaker as `target_refined_speaker_id`, and
  two fields that name the version being edited: `expected_refined_uploaded_at` and `current_job_id`, both
  from the meeting record. The server answers `{changed_entry_count, target_speaker_id, refined_uploaded_at}`
  and the app reads HTTP 409 as a stale version (not seen live). In flowscribe this is `flow.meetings.reassign_lines(meeting,
  entry_ids, speaker_id)`, and `TranscriptLine.entry_id` holds each line's id. On 1 Dec 2026 one line of a
  two-speaker test meeting moved to the other speaker.
- **Splitting a speaker.** `POST …/transcript-speakers/split` takes the same version fields, `speaker_id` and
  `partitions` (groups of voices). It was not called live.
- **Folders.** `POST /api/v1/folders/{id}/meetings` with `{meeting_id}` puts a meeting in a folder and
  `DELETE /api/v1/folders/{id}/meetings/{meeting_id}` takes it out; both worked on test objects on 1 Dec.
  The folder rule calls (`/meeting-rules`, `/meeting-rules/series`) answered 404 "Folder not found" on a new
  personal folder, so what kind of folder they need is not known.
- **Post-meeting chips.** `POST meetings/{id}/post-meeting-chips` takes no body and answered
  `{chips, outcome}` on a test meeting.

## Other meeting calls

The meeting area of the API has 68 REST calls in all, listed in [rest-api.md](rest-api.md#meetings-and-the-notetaker). They cover sharing and recipients, reassigning and splitting speakers, quick summaries, folder suggestions, media images, the imports and the notetaker chat, and flowscribe reaches each of them through `flow.api` or the methods above. Only the calls described on this page have been exercised live.
