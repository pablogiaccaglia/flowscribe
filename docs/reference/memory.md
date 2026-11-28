# Wispr Memory

Wispr Memory holds what Wispr's assistant has learned about the person: facts, people, projects and
preferences, kept as small text files with a version history. Background runs fill and curate these files
from the person's dictations and meetings. The service lives under `/api/v1/wispr-memory` on the usual API
host, and uses the usual authentication. This page is written from the desktop app version 1.6.1655 and from
live calls on 28 Nov 2026. In flowscribe the service is `flow.memory`, and on the command line
`flowscribe memory`.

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

Run ids take the form `start:…`, `fill:…`, `curate:…` or `dream:…`. Live on 28 Nov 2026, the onboarding,
tree, runs, artifacts and grep calls answered for the account tested.

## Writing

Writes follow a read, change, commit pattern. `POST /checkout` returns entries with their current versions,
and a grep answer carries a `token` too. `POST /commits` then applies a list of `operations` under an
`operation_id`, passing that `token` back. With `strict_versions`, a commit is refused when a file changed
in the meantime. The app's two debug actions are `POST /debug/curator`, which starts the curator at once,
and `POST /debug/reset`, which erases the memory. flowscribe requires `confirm=True` for the reset. No write
was made live.
