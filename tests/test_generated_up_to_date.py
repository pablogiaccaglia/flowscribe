"""The generated files match what their generators produce from the committed inventory.

Regenerating is `uv run python -m tools.extract.gen_api` and `uv run python -m tools.extract.gen_reference`.
A failure here means one of them was not rerun after the inventory or the probe data changed. For the two
Markdown pages only the table rows are compared, because their prose may be reworded by hand.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tools.extract.gen_api import render
from tools.extract.gen_reference import flags_page, rest_page

ROOT = Path(__file__).resolve().parent.parent
GEN = ROOT / "docs/reference/generated"


def load(name: str) -> dict:
    return json.loads((GEN / name).read_text())


def table_rows(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("| ") and not line.startswith("|---")]


def test_endpoint_methods_are_regenerated() -> None:
    ruff = shutil.which("ruff") or str(Path(ROOT / ".venv/bin/ruff"))
    if not Path(ruff).exists():
        pytest.skip("ruff is needed to format the generated module")
    observed = load("observed-reads.json")
    observed.setdefault("app_version", load("app.json")["app_version"])
    raw = render(load("endpoints.json"), observed)
    formatted = subprocess.run(
        [ruff, "format", "--stdin-filename", "src/flowscribe/api/endpoints.py", "-"],
        input=raw,
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=True,
    ).stdout
    assert formatted == (ROOT / "src/flowscribe/api/endpoints.py").read_text()


def test_reference_tables_are_regenerated() -> None:
    inv, meta, observed = load("endpoints.json"), load("app.json"), load("observed-reads.json")
    assert table_rows(rest_page(inv, observed, meta)) == table_rows(
        (ROOT / "docs/reference/rest-api.md").read_text()
    )
    assert table_rows(flags_page(inv, meta)) == table_rows(
        (ROOT / "docs/reference/feature-flags.md").read_text()
    )
