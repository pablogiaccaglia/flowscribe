"""Regenerate flowscribe's protocol files from the installed Wispr Flow app.

Usage, from the repository root:

    uv run python -m tools.extract            # regenerate and show what changed
    uv run python -m tools.extract --check    # fail if the committed files are out of date

Outputs:
  src/flowscribe/proto/flow_api.proto     the wire schema, rebuilt from the app's protobuf-ts descriptors
  src/flowscribe/proto/flow_api_pb2.py    compiled with grpcio-tools
  docs/reference/generated/endpoints.json the REST, socket and host inventory (see tools/extract/endpoints.py)
  docs/reference/generated/app.json       app version and bundle fingerprint the outputs come from

Nothing copied from the app's code is written: only the schema and inventory derived from it.
"""

from __future__ import annotations

import argparse
import datetime as dt
import difflib
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from flowscribe.appbundle import DesktopApp
from tools.extract.protos import extract_language_codes, extract_schema, render_proto

ROOT = Path(__file__).resolve().parents[2]
PROTO = ROOT / "src/flowscribe/proto/flow_api.proto"
GENERATED = ROOT / "docs/reference/generated"


def proto_header(version: str) -> str:
    return (
        "// flow_api.v1: the wire schema of Wispr Flow's transcription service.\n"
        f"// Rebuilt by tools/extract from Wispr Flow {version} (desktop app) protobuf descriptors.\n"
        "// Regenerate with `uv run python -m tools.extract`; do not edit by hand."
    )


def compile_proto() -> None:
    subprocess.run(
        [
            sys.executable,
            "-m",
            "grpc_tools.protoc",
            f"-I{PROTO.parent}",
            f"--python_out={PROTO.parent}",
            str(PROTO),
        ],
        check=True,
    )


def show_diff(path: Path, new: str) -> bool:
    old = path.read_text() if path.exists() else ""
    if old == new:
        return False
    rel = path.relative_to(ROOT).as_posix()
    sys.stdout.writelines(difflib.unified_diff(old.splitlines(True), new.splitlines(True), rel, rel, n=1))
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if regenerating would change a file")
    args = ap.parse_args()

    app = DesktopApp.locate()
    source = app.main_bundle
    schema = extract_schema(source)
    if schema.unresolved:
        print("unresolved references:", *schema.unresolved, sep="\n  ", file=sys.stderr)
        return 1
    proto = render_proto(schema, "flow_api.v1", proto_header(app.version))

    from tools.extract.endpoints import extract_inventory

    inventory = extract_inventory(source)
    codes = extract_language_codes(source)
    enum_names = {name for name, _ in schema.enums["flow_api.v1.Language"].values}
    unknown = sorted(v for v in codes.values() if v not in enum_names)
    if not codes or unknown:
        print(f"language table missing or names unknown to the schema: {unknown[:5]}", file=sys.stderr)
        return 1
    meta = {
        "app_version": app.version,
        "bundle_sha256": hashlib.sha256(source.encode()).hexdigest(),
        "extracted": dt.date.today().isoformat(),
        "messages": len(schema.messages),
        "enums": len(schema.enums),
        "rpc_methods": sum(len(m) for m in schema.services.values()),
        "rest_endpoints": len(inventory["endpoints"]),
        "language_codes": len(codes),
    }
    outputs = {
        PROTO.with_name("language_codes.json"): json.dumps(codes, indent=1, sort_keys=True) + "\n",
        PROTO: proto,
        GENERATED / "endpoints.json": json.dumps(inventory, indent=1, sort_keys=True) + "\n",
    }
    changed = [path for path, text in outputs.items() if show_diff(path, text)]
    if args.check:
        print("up to date" if not changed else f"{len(changed)} file(s) out of date", file=sys.stderr)
        return 1 if changed else 0
    if changed:
        from tools.extract.changes import describe_changes

        old_inv_path = GENERATED / "endpoints.json"
        old_inv = json.loads(old_inv_path.read_text()) if old_inv_path.exists() else {}
        old_meta_path = GENERATED / "app.json"
        old_version = (
            json.loads(old_meta_path.read_text())["app_version"] if old_meta_path.exists() else "none"
        )
        notes = describe_changes(old_inv, inventory, PROTO.read_text() if PROTO.exists() else "", proto)
        if notes and old_version != app.version:
            log = ROOT / "docs/reference/changelog-by-app-version.md"
            head = (
                log.read_text()
                if log.exists()
                else (
                    "# Changes between Wispr Flow app versions\n\n"
                    "Each section lists what `tools/extract` found changed in the app's protocol and API\n"
                    "when it was rerun on a new desktop app version. Newest first.\n\n"
                )
            )
            title, _, rest = head.partition("\n\n")
            intro, _, older = rest.partition("\n\n")
            entry = f"## {old_version} to {app.version} ({meta['extracted']})\n\n" + "\n".join(notes)
            page = f"{title.strip()}\n\n{intro.strip()}\n\n{entry.rstrip()}\n\n{older}"
            log.write_text(page.rstrip() + "\n")
    for path, text in outputs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    (GENERATED / "app.json").write_text(json.dumps(meta, indent=1) + "\n")
    compile_proto()
    print(json.dumps(meta, indent=1), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
