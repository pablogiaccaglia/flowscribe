# Notes, todos, skills and account values

Besides meetings and the dictionary, the account holds scratchpad notes, todos, skills (saved instructions
the assistant can run) and account-wide values such as preferences and the profile. Each of these has its own
way of being written, and the sections that follow give the request and record formats for each one. The REST
catalogue ([rest-api.md](rest-api.md)) lists every call together with what was done with it on the live
service. All the behaviour described here was observed on 1 Dec 2026 against app version 1.6.1655.

## Notes and todos

Notes and todos have no create or delete calls of their own. The app keeps them in a local database and sends
its changes through a sync call, which also returns what changed on the server. To create a record, the client
sends it with a new id. To delete one, it sends the record again with `is_deleted: true` and a later
`modified_at`. The server keeps deleted records and returns them with `is_deleted` set. Times are milliseconds
since 1970, written as strings.

| Call | Record fields | Other body fields | Answer |
|---|---|---|---|
| `POST /api/v1/notes/sync` | `id`, `title`, `content`, `created_at`, `modified_at`, `is_deleted`, optional `image_keys` | `notes`, `last_sync_time`, `hard_refresh`, `image_uploads`, `refresh_image_ids`, optional `cursor` | `{acked, pull, sync_time, upload_urls, refreshed_images, next_cursor}` |
| `POST /api/v1/todos/sync` | `id`, `meeting_id`, `title`, `status`, `is_archived`, `is_deleted`, `created_at`, `modified_at` | `todos`, `last_sync_time`, `page_cursor`, `hard_refresh` | `{acked, todos, sync_time, ...}` |

A todo's `status` is `open`, `in_progress` or `done`, and the server refuses any other value with HTTP 422. In
flowscribe, `flow.notes.create(title, content)` and `flow.todos.create(title, status=..., meeting_id=...)` send
a new record and return it, and `delete(record)` marks it deleted. The live write tests create and delete one
note and one todo, each named `flowscribe-test-…`.

## Skills

`GET /api/v1/skills` returns `{skills, user_skills, team_skills}`. Only `skills` holds a list of skills. The
other two describe what the account is allowed to do, for example `user_skills: {supported, max}`. Each skill
has `id`, `name`, `command`, `instructions`, `description`, `category`, `scope`, `source`, `version` and
timestamps.

`POST /api/v1/skills` creates a skill and requires `id` (chosen by the client), `name`, `command` and
`instructions`. `PATCH /api/v1/skills/{id}` changes its fields, and `DELETE /api/v1/skills/{id}` removes it.
The live write test creates a `flowscribe-test-skill`, changes its instructions and then deletes it. Sharing a
skill (`POST /api/v1/skills/{id}/share`) reaches other people, so that call is guarded and was not made.

## Account values

The calls in this section change values that belong to the whole account. For that reason the live tests only
write back a value they have just read, without changing it, as decided in `program/STATUS.md`.

- **Preferences.** `POST /api/v1/user/preferences` takes `{preferences: {...}}`, the same object that
  `GET /api/v1/user/preferences` returns under `preferences` (19 keys for the account tested). When the object
  was written back unchanged, the call answered with the full preferences record.
- **Profile.** `PUT /api/v1/user/profile` takes `first_name` and `last_name` and answers `{message}`. Every
  field is optional, so the call accepts an empty body and changes nothing.
- **User context.** `PUT /api/v1/user_context` answered 404 "User context not found", and
  `GET /api/v1/user_context` returned nothing, which means the account tested has no user context to write
  back.
- **Contacts.** `PATCH /api/v1/contacts/{id}` needs at least one contact detail and refuses `email`. The
  account's only contact is its owner, who has no company or job title to write back. Writing the name might
  change the contact's recorded source, so no change was sent.

## Uploads of local history

The app uploads parts of its local history in batches through the calls in the table. A real record sent to
any of them would add history that no call can delete, so they were sent only an empty batch. Two of the calls
accept an empty batch and save nothing, and the others refuse it.

| Call | Empty batch |
|---|---|
| `POST /api/v1/instruct_history/upload` (`user_id`, `instruct_chat_sessions`, `instruct_history_records`) | accepted: `{ids, num_rows_saved: 0, session_ids}` |
| `POST /api/v1/user_voice_preferences/upload` (`voice_preferences`) | accepted: `{ids, num_rows_saved: 0}` |
| `POST /history/upload` (`history`) | HTTP 400 "No records found in the request" |
| `POST /api/v1/polish/upload` (`user_id`, `polish_records`) | HTTP 400 "No records found in the request" |
| `POST /api/v1/notetaker-chats/upload` (`chats`) | HTTP 422: at least one chat |
