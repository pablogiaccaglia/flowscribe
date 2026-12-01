# Rules for agents working in flowscribe

flowscribe is a public repository, so anyone can read whatever is committed to it. Before you start any work, read `program/STATUS.md`, which holds the plan, the table of steps, the decisions taken so far and the open questions. Update it after every task you finish.

## Secrets and private data

- Never print, log, commit or paste a token. The tests use fake tokens such as `test-token` instead.
- flowscribe reads Wispr's sign-in client ID and the legacy backend key from the installed app at run time
  (`src/flowscribe/auth/app_constants.py`). Never write their values into the repository.
- The extractor reads the app's archive in place and writes none of the app's code to disk. Never copy the
  app's code into the repository; commit only what the extractor derives (schema, inventory, tables).
- Never commit audio, transcripts, dictation history or anything read from the user's Wispr account.
  The tests synthesise their audio with `say` each time they run.
- Before every push, run `uv run python tools/check_tree.py`. The script rejects any token, key, audio
  file or extracted code it finds among the tracked files.

## Account safety

- Live write tests only create, change and delete objects whose name starts with `flowscribe-test-`, so they leave everything else in the account untouched. The one exception is account-wide state (preferences, profile, user context, an existing contact): a test may write back, unchanged, a value it has just read, and an upload call may be sent with an empty batch. A call with no way back, such as one that regenerates, archives or disconnects something, is not called.
- Calls that reach other people or Wispr staff (email, calendar invitations and notices, sharing, folder members and grants, feedback and reports), or may reach them (the notetaker's calendar controls, a shared note's summary language), are guarded like the calls below and are never called live.
- Never refresh the desktop app's own token: WorkOS rotates refresh tokens, so an outside refresh would sign
  the app out. flowscribe refreshes only its own, separate session.
- Calls that spend money, change the account's plan, use referral, promo or trial codes, erase data, delete
  the account, or act on an enterprise or a team run only with `confirm=True`, and the MCP server does not
  expose them. The `GUARDED` pattern in `tools/extract/gen_api.py` decides this for generated methods, and
  `tests/test_review_fixes.py` checks it.
- The `sandbox-user/*` endpoints and the staff-only endpoints are documented, but flowscribe never implements them.

## Done means

- The test suite (`uv run pytest -q`) and the linter (`uv run ruff check src tests tools`) both pass.
- Generated files are regenerated, never edited: after the inventory or the probe data change, run
  `uv run python -m tools.extract.gen_api` and `uv run python -m tools.extract.gen_reference`;
  `tests/test_generated_up_to_date.py` fails otherwise.
- A call written by hand (one the app makes through its own wrapper code) is added to
  `tools/extract/handwritten.py`, so the REST catalogue names it; `tests/test_handwritten_map.py` checks the
  names.
- Every unguarded write call has a line in `tools/extract/write_checks.py` saying what was done with it on the
  live service, or why it was not called; `tests/test_write_checks.py` fails when a regeneration adds one
  without a line.
- No unit test reaches the network. Tests that call the live service are marked `live`, `live_write` or `live_voice`, and they run only when someone asks for them. `live_voice` uses a feature the app keeps behind a flag that is off for the account, so it runs only when asked for by name (Pablo, 1 Dec 2026).
- Every endpoint you touched has a reference page that says what was observed on the live service and which app version it was observed on.
