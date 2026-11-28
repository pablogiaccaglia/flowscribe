#!/usr/bin/env python3
"""Call every parameterless GET endpoint once and record the structure of each answer.

    uv run python tools/probe_reads.py            # writes docs/reference/generated/observed-reads.json

Only the structure is kept: field names and value types, never values. An object whose keys are not
identifiers (user content such as instruction labels or names used as keys) is recorded as `<map>`, so
nothing personal enters the repository. Staff-only, admin, sandbox and download paths are skipped, and so is
anything that is not a GET.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from flowscribe.auth import Credentials  # noqa: E402
from flowscribe.errors import FlowError  # noqa: E402
from flowscribe.transport.rest import RestClient  # noqa: E402

SKIP = re.compile(r"/internal/|/admin|sandbox|/download|/device/|/stream|/geo$|/ws")
IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def shape(value, depth: int = 0):
    if isinstance(value, dict):
        if not value:
            return {}
        looks_like_ids = any(re.fullmatch(r"[0-9a-fA-F-]{16,}", k) for k in value)
        if len(value) > 40 or looks_like_ids or not all(IDENT.match(k) for k in value):
            sample = next(iter(value.values()))
            return {"<map>": shape(sample, depth + 1) if depth < 6 else type(sample).__name__}
        return {k: shape(v, depth + 1) if depth < 6 else type(v).__name__ for k, v in value.items()}
    if isinstance(value, list):
        return [shape(value[0], depth + 1)] if value else []
    return None if value is None else type(value).__name__


def main() -> int:
    inv = json.loads((ROOT / "docs/reference/generated/endpoints.json").read_text())
    meta = json.loads((ROOT / "docs/reference/generated/app.json").read_text())
    targets = [
        e
        for e in inv["endpoints"]
        if e["method"] == "GET"
        and "{" not in e["path"]
        and "<" not in e["path"]
        and not SKIP.search(e["path"])
    ]
    results = {}
    with RestClient(Credentials()) as rest:
        for e in targets:
            path = e["path"]
            try:
                results[path] = {"status": 200, "shape": shape(rest.get(path))}
            except FlowError as exc:
                # Only the status: the server's message can describe the account (plan, team, eligibility).
                results[path] = {"status": exc.status}
            print(f"{results[path]['status']!s:>4} {path}", file=sys.stderr)
    out = {
        "app_version": meta["app_version"],
        "observed": dt.date.today().isoformat(),
        "note": "Structure only (field names and types, statuses); values and messages are never recorded.",
        "reads": results,
    }
    target = ROOT / "docs/reference/generated/observed-reads.json"
    target.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
    ok = sum(1 for r in results.values() if r["status"] == 200)
    print(f"{ok}/{len(results)} answered 200; wrote {target.relative_to(ROOT)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
