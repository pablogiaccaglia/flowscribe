"""Describe what changed between two inventories and two schemas, for the per-version change log."""

from __future__ import annotations

import re


def _proto_fields(text: str) -> set[str]:
    """`Message.field = N` lines from a rendered proto, ignoring comments."""
    fields, stack = set(), []
    for line in text.splitlines():
        line = line.split("//")[0].strip()
        if m := re.match(r"(message|enum|oneof) (\w+) \{", line):
            stack.append(m.group(2) if m.group(1) != "oneof" else stack[-1] if stack else "")
            if m.group(1) == "oneof":
                stack[-1] = stack[-2] if len(stack) > 1 else stack[-1]
        elif line == "}":
            if stack:
                stack.pop()
        elif m := re.match(r"(?:repeated |optional )?([\w.<>, ]+?) (\w+) = (\d+);", line):
            fields.add(f"{'.'.join(stack)}.{m.group(2)} ({m.group(1)}) = {m.group(3)}")
        elif m := re.match(r"(\w+) = (-?\d+);", line):
            fields.add(f"{'.'.join(stack)}.{m.group(1)} = {m.group(2)}")
    return fields


def describe_changes(old_inv: dict, new_inv: dict, old_proto: str, new_proto: str) -> list[str]:
    lines: list[str] = []

    def section(title: str, added: set[str], removed: set[str]) -> None:
        if added or removed:
            lines.append(f"### {title}")
            lines.extend(f"- added: `{x}`" for x in sorted(added))
            lines.extend(f"- removed: `{x}`" for x in sorted(removed))
            lines.append("")

    key = lambda e: f"{e['method']} {e['path']}"  # noqa: E731
    old_e = {key(e): e for e in old_inv.get("endpoints", [])}
    new_e = {key(e): e for e in new_inv.get("endpoints", [])}
    section("Endpoints", set(new_e) - set(old_e), set(old_e) - set(new_e))
    body_changes = []
    for k in sorted(set(old_e) & set(new_e)):
        a, b = set(old_e[k]["body_fields"]), set(new_e[k]["body_fields"])
        if a != b:
            body_changes.append(f"- `{k}` body: +{sorted(b - a)} -{sorted(a - b)}")
    if body_changes:
        lines += ["### Request bodies", *body_changes, ""]
    old_f = {f["key"] for f in old_inv.get("feature_flags", [])}
    new_f = {f["key"] for f in new_inv.get("feature_flags", [])}
    section("Feature flags", new_f - old_f, old_f - new_f)
    for sock in new_inv.get("sockets", []):
        prev = next((s for s in old_inv.get("sockets", []) if s["name"] == sock["name"]), {})
        for side in ("client_frames", "server_frames"):
            section(
                f"Socket {sock['name']} {side.replace('_', ' ')}",
                set(sock.get(side, [])) - set(prev.get(side, [])),
                set(prev.get(side, [])) - set(sock.get(side, [])),
            )
    a, b = _proto_fields(old_proto), _proto_fields(new_proto)
    section("Protocol schema", b - a, a - b)
    return lines
