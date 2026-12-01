# Notes, todos, skills and account values

Besides meetings and the dictionary, the account holds scratchpad notes, todos, skills (saved instructions
the assistant can run) and account-wide values such as preferences and the profile. This page describes how
each is written. The REST catalogue ([rest-api.md](rest-api.md)) gives every call with what was done on the
live service; this page gives the formats. Everything here was observed on 1 Dec 2026 against app version
1.6.1655.

## Notes and todos

Notes and todos have no create or delete calls of their own. The app keeps them in a local database and sends
its changes through a sync call, which also returns what changed on the server. A record is created by
sending it with a new id, and deleted by sending it again with `is_deleted: true` and a later `modified_at`;
the server keeps deleted records and returns them with `is_deleted` set. Times are milliseconds since 1970,
written as strings.

| Call | Record fields | Other body fields | Answer |
|---|---|---|---|
| `POST /api/v1/notes/sync` | `id`, `title`, `content`, `created_at`, `modified_at`, `is_deleted`, optional `image_keys` | `notes`, `last_sync_time`, `hard_refresh`, `image_uploads`, `refresh_image_ids`, optional `cursor` | `{acked, pull, sync_time, upload_urls, refreshed_images, next_cursor}` |
| `POST /api/v1/todos/sync` | `id`, `meeting_id`, `title`, `status`, `is_archived`, `is_deleted`, `created_at`, `modified_at` | `todos`, `last_sync_time`, `page_cursor`, `hard_refresh` | `{acked, todos, sync_time, ...}` |

A todo's `status` is `open`, `in_progress` or `done`; any other value is refused with HTTP 422. In flowscribe,
`flow.notes.create(title, content)` and `flow.todos.create(title, status=..., meeting_id=...)` send a new
record and return it, and `delete(record)` marks it deleted. The live write tests create and delete one note
and one todo named `flowscribe-test-…`.

## Skills

`GET /api/v1/skills` returns `{skills, user_skills, team_skills}`. Only `skills` is a list of skills; the
other two describe what the account may do, for example `user_skills: {supported, max}`. A skill has `id`,
`name`, `command`, `instructions`, `description`, `category`, `scope`, `source`, `version` and timestamps.

`POST /api/v1/skills` creates one and requires `id` (chosen by the client), `name`, `command` and
`instructions`. `PATCH /api/v1/skills/{id}` changes fields, and `DELETE /api/v1/skills/{id}` removes it. The
live write test creates a `flowscribe-test-skill`, changes its instructions and deletes it. Sharing a skill
(`POST /api/v1/skills/{id}/share`) reaches other people, so it is guarded and was not called.

## Account values

These calls change state that belongs to the whole account, so the live tests only write back, unchanged, a
value they have just read (a decision recorded in `program/STATUS.md`).

- **Preferences.** `POST /api/v1/user/preferences` takes `{preferences: {...}}`, the same object that
  `GET /api/v1/user/preferences` returns under `preferences` (19 keys for the account tested). Written back
  unchanged, it answered with the full preferences record.
- **Profile.** `PUT /api/v1/user/profile` takes `first_name` and `last_name` and answers `{message}`. Every
  field is optional, so an empty body is accepted and changes nothing.
- **User context.** `PUT /api/v1/user_context` answered 404 "User context not found", and
  `GET /api/v1/user_context` returned nothing: the account tested has no user context to write back.
- **Contacts.** `PATCH /api/v1/contacts/{id}` needs at least one contact detail and refuses `email`. The
  account's only contact (its owner) has no company or job title to write back, and writing the name might
  change its recorded source, so no change was sent.

## Uploads of local history

The app uploads parts of its local history in batches. Sent with an empty batch, two calls accept it and
save nothing; the others refuse it, and a real record would add history that no call can delete.

| Call | Empty batch |
|---|---|
| `POST /api/v1/instruct_history/upload` (`user_id`, `instruct_chat_sessions`, `instruct_history_records`) | accepted: `{ids, num_rows_saved: 0, session_ids}` |
| `POST /api/v1/user_voice_preferences/upload` (`voice_preferences`) | accepted: `{ids, num_rows_saved: 0}` |
| `POST /history/upload` (`history`) | HTTP 400 "No records found in the request" |
| `POST /api/v1/polish/upload` (`user_id`, `polish_records`) | HTTP 400 "No records found in the request" |
| `POST /api/v1/notetaker-chats/upload` (`chats`) | HTTP 422: at least one chat |
