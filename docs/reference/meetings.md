# Meetings

Wispr Flow's notetaker records meetings and turns them into a transcript with speaker labels and a summary.
The processing happens on Wispr's servers: the app uploads the recording, and the server separates the
speakers, transcribes the audio and writes the summary. Its error codes name Soniox, a third-party speech
recogniser. Any recording can be sent through the same pipeline, which is how `flowscribe transcribe
--speakers` works. Observed in app version 1.6.1655 and live on 28 Nov 2026.

## Reading meetings

There is no list endpoint. The app keeps meetings in step with `POST /api/v1/meetings/sync`, sending its
local changes as `{"meetings": [...]}` and receiving everything changed on the server. With an empty list
the call is a pure read. On 28 Nov it returned all 8 meetings of the test account and changed nothing.

The answer holds `pull` (the meetings), `acked`, `rejected`, `sync_time`, `next_cursor` and
`has_prior_ios_notetaker_meeting`. Each meeting in `pull` has, among others:

| Field | Meaning |
|---|---|
| `id`, `title`, `created_at`, `modified_at`, `ended_at`, `is_deleted` | Identity and dates |
| `summary` | The summary in Markdown, with speaker placeholders such as `<@speaker:1>` |
| `notes` | Notes written during the meeting |
| `refine_status` | `complete` once processing finished |
| `refined_transcript` | The transcript, inlined as JSON Lines (one utterance per line) |
| `speaker_map` | Who each speaker number is |
| `current_job_id`, `refined_uploaded_at`, `slug`, `visibility` | Processing and sharing state |

Each transcript line is `{"id", "timestamp", "text", "speaker": {"id", "source", "name"}}`. Speaker names
come from the speaker map. `speaker_map.assignments["<speaker number>"].consensus` is a key into
`speaker_map.people`, whose entries hold the `name`. A speaker without a person stays a number, and
flowscribe prints it as "Speaker 2". The same placeholders appear in the summary as `<@speaker:N>`.

`GET /api/v1/meetings/{id}/refined-transcript` gives `{url, expires_at}`, a short-lived link to the same
transcript. `GET /api/v1/meetings/weekly-quota` gives `{counted, limit, remaining, week_started_at,
resets_at}`; the test account's limit was 150 meetings a week.

## Uploading a recording

These steps follow the app's own upload of a recorded call. They worked live on 28 Nov with a 23-second,
two-voice test recording, which came back as Speaker 1 and Speaker 2 with an accurate summary in under a
minute.

1. **Encode** the audio as Ogg Opus. The app uploads `audio/ogg`; flowscribe uses mono, 48 kHz, 32 kbit/s.
2. **Register** the meeting: `POST /api/v1/meetings/sync` with one new meeting. The required fields are
   `id` (a new UUID), `title`, `created_at` and `modified_at`; flowscribe also sends `ended_at`,
   `finalized: true` and `is_recording: false`. The answer's `acked` lists the id.
3. **Reserve a job:** `POST /api/v1/meetings/{id}/refine/reset` with `{"job_id": <new UUID>,
   "audio_stop_seq": 1}`. The stop sequence counts the times the recording stopped; a single recording
   has 1.
4. **Ask for the upload target:** `POST /api/v1/meetings/{id}/upload-url` with `content_type:
   "audio/ogg"`, `size_bytes`, `job_id` and `audio_snapshot_identity`. The identity is
   `sha256:<hex SHA-256 of the exact bytes>:stop:1`, and the server rejects a job id without it ("Job ID
   and audio snapshot identity must be supplied together"). The answer is an S3 presigned POST: `url`,
   `fields` (including a SHA-256 checksum of the bytes) and `expires_at`.
5. **Upload** the file to `url` as a multipart form with the `fields` and the file. S3 answers 204.
6. **Wait:** `GET /api/v1/meetings/{id}/status?client_status=transcribing`. `client_status` is required,
   and must be one of `awaiting_audio`, `transcribing`, `summarizing`, `complete`, `failed` or
   `abandoned`. The answer's `refine_status` moved from `awaiting_audio` through `summarizing` to
   `complete`. The finished answer has the summary, the speaker map and `refined_transcript`. Here
   `refined_transcript` is a presigned link to the JSON Lines file, not the inlined text.
7. **Delete**, if wanted: `DELETE /api/v1/meetings/{id}`. The meeting is then reported with
   `is_deleted: true` by the sync, and its transcript is no longer served.

The app also has a multipart route for long recordings (`POST /api/v1/meetings/{id}/audio-uploads/start`,
`/urls` with per-part SHA-256 checksums, `/complete`). It was not exercised.

## Other meeting calls

The meeting area has 54 REST calls in all ([rest-api.md](rest-api.md#meetings-and-the-notetaker)):
sharing and recipients, speaker reassignment and splitting, quick summaries, folder suggestions, media
images, imports from Zoom and Fireflies, and the notetaker chat. flowscribe reaches each through `flow.api`.
The ones described on this page are the ones exercised live.
