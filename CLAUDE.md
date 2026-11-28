# Rules for agents working in flowscribe

flowscribe is a public repository. Before anything else, read `program/STATUS.md`: it holds the plan, the
step table, the decisions taken and the open questions. Update it after every task you finish.

## Secrets and private data

- Never print, log, commit or paste a token. Tests use fake tokens such as `test-token`.
- Wispr's sign-in client ID and the legacy backend key are read from the installed app at run time
  (`src/flowscribe/auth/app_constants.py`). Never write their values into the repository.
- Extracted app code lives in `~/Library/Caches/flowscribe/`, never in the repository.
- Never commit audio, transcripts, dictation history or anything read from the user's Wispr account.
  Test audio is synthesised with `say` when the tests run.
- Before every push, run `uv run python tools/check_tree.py`; it refuses tokens, keys, audio and
  extracted code in the tracked files.

## Account safety

- Live write tests only create, change and delete objects whose name starts with `flowscribe-test-`.
- Never refresh the desktop app's own token. flowscribe's own session is separate.
- Calls that spend money, change the plan, erase data or leave an enterprise need `confirm=True`, and the
  MCP server does not expose them.
- `sandbox-user/*` and staff-only endpoints are documented, never implemented.

## Done means

- `uv run pytest -q` and `uv run ruff check src tests tools` pass.
- No unit test reaches the network; live tests are marked `live` or `live_write` and run only on request.
- The reference page for every endpoint you touched states what was observed live and on which app version.
