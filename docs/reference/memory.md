# Wispr Memory

Wispr Memory is where Wispr's assistant keeps what it has learned about the person using it: facts about them, the people and projects they deal with, and their preferences. Each item is stored as a small text file with a version history. Background runs read the person's dictations and meetings and use them to fill and curate these files. The service sits under `/api/v1/wispr-memory` on the usual API host and uses the usual authentication. In flowscribe the service is `flow.memory`, and on the command line it is `flowscribe memory`. This page describes the service as it appears in the desktop app at version 1.6.1655 and in live calls made on 28 Nov 2026.

## Reading

| Call | What it returns |
|---|---|
| `GET /onboarding` | `{state, sources, items_left, onboarded, writable, curator, dreamer, ...}`: whether memory is set up, and the state of its two background workers |
| `GET /tree` | `{entries: [{path, family, version, size_bytes, updated_at, title, is_self}], truncated}`: every memory file |
| `GET /file?path=` | one file with its content |
| `GET /blame?path=`, `GET /versions?path=&before=` | who or what changed each line, and the file's earlier versions |
| `GET /runs`, `GET /runs/{id}`, `GET /runs/{id}/diff?path=` | `{runs: [{run_id, kind, started_at, files_changed, outcome, ...}], next_cursor}`: the background runs and what each changed |
| `GET /artifacts` | `{artifacts, next_cursor}` |
| `GET /events?after&run_id&agent&status` | the activity log; answered HTTP 403 for the account tested |
| `POST /grep {query, prefix, cursor, limit}` | `{matches: [{path, version, line, text}], token, truncated, next_cursor}`; the query is 2 to 100 characters |

A run id starts with one of four prefixes: `start:…`, `fill:…`, `curate:…` or `dream:…`. In the live calls of 28 Nov 2026, the onboarding, tree, runs, artifacts and grep calls answered for the account tested.

## Writing

A write has three steps: the client reads the current state, changes it, and commits the change. `POST /checkout` returns entries with their current versions, and a grep answer carries a `token` as well. The client then sends `POST /commits` with a list of `operations` under an `operation_id` and passes that `token` back. When `strict_versions` is set, the service refuses a commit if a file changed in the meantime. The app has two debug actions. `POST /debug/curator` starts the curator, one of the two background workers that `GET /onboarding` reports on, right away, and `POST /debug/reset` erases the memory. flowscribe requires `confirm=True` before it sends the reset. None of the live calls made a write.
