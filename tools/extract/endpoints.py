"""Inventory the REST endpoints, hosts and sockets the desktop app calls.

Most REST calls go through one client class (`AriaWebClient` in the app), always in the form
`X.request("<method>", <path>, <body>, <options>)` or `X.requestWithoutAuth(...)` inside a named static
method. For each call this module records:

- the HTTP method and the path, with `${...}` template parts turned into `{param}` placeholders,
- whether the call is authenticated,
- the name of the app method that makes it (a good hint of what the endpoint does),
- the body fields, when the body is an object literal or a variable assigned one in the same method,
- the query parameters (`urlParams`), and the status codes the app treats as expected.

Path strings that appear outside such calls are listed separately as `other_paths`, with the function
they sit in, so nothing the bundle names is silently dropped.
"""

from __future__ import annotations

import re
from collections import defaultdict

from tools.extract.jsparse import balanced

_CALL = re.compile(
    # The standard request method, and the app's wrappers that take the same (method, path, body) arguments.
    r"[\w$]+\.(request|requestWithoutAuth|requestStream|streamRequest|meetingImportCall|dataExportCall)"
    r'\("(get|post|put|patch|delete)",'
)
_METHOD_DEF = re.compile(r"(?:static\s+)?(?:async\s+)?([A-Za-z_$][\w$]*)\(([\w$,{}=:.\s]*)\)\{")
_PATH = re.compile(r'["`](/(?:api/v\d|llm|history|aria|warmup|v\d)/[^"`]*)["`]')
_HOSTS = re.compile(
    r'"((?:https?|wss?)://[a-z0-9.-]+\.(?:wisprflow\.(?:ai|com)|wispr\.ai|flowvoice\.ai)/?[^"]*)"'
)
_BODY_KEYS = re.compile(r"(?:^|[{,])\s*(?:\.\.\.[\w$.?&]+&&\{)?([A-Za-z_$][\w$]*)\s*:")


def _template_to_path(raw: str) -> str:
    """`/api/v1/meetings/${e}/share` becomes `/api/v1/meetings/{id}/share`."""
    out = re.sub(r"\$\{encodeURIComponent\(([^)]*)\)\}", "{id}", raw)
    out = re.sub(r"\$\{[^}]*\}", "{id}", out)
    return out


def _enclosing_method(source: str, pos: int, window: int = 6000) -> str:
    start = max(0, pos - window)
    names = [
        m.group(1)
        for m in _METHOD_DEF.finditer(source, start, pos)
        if m.group(1) not in {"if", "for", "while", "switch", "catch", "function", "return"}
    ]
    return names[-1] if names else ""


def _split_args(text: str) -> list[str]:
    """Split the argument text of a call at top-level commas."""
    args, depth, cur, quote = [], 0, [], ""
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            cur.append(ch)
            if ch == "\\" and i + 1 < len(text):
                cur.append(text[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = ""
        elif ch in "\"'`":
            quote = ch
            cur.append(ch)
        elif ch in "([{":
            depth += 1
            cur.append(ch)
        elif ch in ")]}":
            depth -= 1
            cur.append(ch)
        elif ch == "," and depth == 0:
            args.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        i += 1
    if cur:
        args.append("".join(cur))
    return [a.strip() for a in args]


def _object_keys(literal: str) -> list[str]:
    if not literal.startswith("{"):
        return []
    inner = literal[1:-1]
    keys, depth, buf = [], 0, []
    # Keep only top-level keys of the literal.
    for ch in inner:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if depth == 0:
            buf.append(ch)
        elif depth == 1 and ch in "{":
            buf.append(ch)
    flat = "".join(buf)
    for match in _BODY_KEYS.finditer("{" + flat):
        if match.group(1) not in keys:
            keys.append(match.group(1))
    spreads = re.findall(r"\.\.\.[\w$.?]+&&\{([^{}]*)\}", inner)
    for group in spreads:
        for key in re.findall(r"([A-Za-z_$][\w$]*):", group):
            if key not in keys:
                keys.append(key)
    return keys


def _body_fields(source: str, call_pos: int, arg: str) -> list[str]:
    if arg.startswith("{"):
        return _object_keys(arg)
    if not re.fullmatch(r"[\w$]+", arg) or arg in {"void", "undefined", "null"}:
        return []
    window = source[max(0, call_pos - 2500) : call_pos]
    matches = list(re.finditer(rf"(?<![\w$.]){re.escape(arg)}=\{{", window))
    if not matches:
        return []
    start = matches[-1].end() - 1
    try:
        literal = balanced(window, start)
    except ValueError:
        return []
    return _object_keys(literal)


def extract_inventory(source: str) -> dict:
    endpoints: dict[tuple[str, str], dict] = {}
    covered: set[int] = set()
    for m in _CALL.finditer(source):
        open_paren = m.end() - len('"' + m.group(2) + '",') - 1
        try:
            call = balanced(source, open_paren)
        except ValueError:
            continue
        args = _split_args(call[1:-1])
        if len(args) < 2:
            continue
        raw_path = args[1]
        if raw_path[:1] in '"`':
            path = _template_to_path(raw_path[1:-1])
            covered.add(m.start())
        else:
            path = f"<computed: {raw_path[:60]}>"
        path = path.split("?")[0]
        options = args[3] if len(args) > 3 else ""
        query = re.findall(r"urlParams:\{([^}]*)\}", options)
        query_keys = re.findall(r"([A-Za-z_$][\w$]*):", query[0]) if query else []
        if not query_keys and "urlParams:" in options:
            query_keys = ["<computed>"]
        expected = re.findall(r"expectedStatuses:\[([\d,]+)\]", options)
        key = (m.group(2).upper(), path)
        entry = endpoints.setdefault(
            key,
            {
                "method": key[0],
                "path": path,
                "auth": m.group(1) != "requestWithoutAuth",
                "app_functions": [],
                "body_fields": [],
                "query": [],
                "expected_statuses": [],
                "streaming": m.group(1) in {"requestStream", "streamRequest"},
            },
        )
        fn = _enclosing_method(source, m.start())
        if fn and fn not in entry["app_functions"]:
            entry["app_functions"].append(fn)
        for field in _body_fields(source, m.start(), args[2] if len(args) > 2 else ""):
            if field not in entry["body_fields"]:
                entry["body_fields"].append(field)
        for q in query_keys:
            if q not in entry["query"]:
                entry["query"].append(q)
        for code in expected[0].split(",") if expected else []:
            if int(code) not in entry["expected_statuses"]:
                entry["expected_statuses"].append(int(code))

    known = {e["path"] for e in endpoints.values()}
    other: dict[str, list[str]] = defaultdict(list)
    for m in _PATH.finditer(source):
        path = _template_to_path(m.group(1)).split("?")[0]
        # Log messages reuse paths with spaces or redaction markers such as "[id]"; they are not calls.
        if path in known or " " in path or "[" in path:
            continue
        fn = _enclosing_method(source, m.start())
        if fn not in other[path]:
            other[path].append(fn)
    hosts = sorted({h.rstrip("/") for h in _HOSTS.findall(source)})
    return {
        "sockets": extract_sockets(source),
        "server_sent_events": {
            "request_headers": {"Accept": "text/event-stream"},
            "events": ["result", "error"],
            "note": "The stream ends with one `event: result` (JSON body) or `event: error` "
            "(JSON with detail).",
        },
        "feature_flags": extract_flags(source),
        "endpoints": sorted(endpoints.values(), key=lambda e: (e["path"], e["method"])),
        "other_paths": [
            {"path": p, "app_functions": [f for f in fns if f]} for p, fns in sorted(other.items())
        ],
        "hosts": hosts,
    }


# Websocket clients: where each lives in the bundle and how far its message handling reaches.
SOCKETS = [
    {"name": "sync", "path": "/api/v1/sync/ws", "anchor": "[SyncSocketClient] Starting", "scope": "module"},
    {
        "name": "meeting_evidence",
        "path": "/api/v1/sync/ws/meeting",
        "anchor": "[MeetingEvidenceSocket] Closing",
        "scope": "handleMessage",
    },
    {
        "name": "voice_actions_realtime",
        "path": "/api/v1/voice-actions/realtime",
        "anchor": '"/api/v1/voice-actions/realtime"',
        "scope": "module",
    },
]


def _socket_scope(source: str, bundle, spec: dict) -> str | None:
    pos = source.find(spec["anchor"])
    if pos < 0:
        return None
    if spec["scope"] == "module":
        return bundle.module_body(bundle.module_at(pos))
    # Search outward from the anchor for the class methods that send and receive frames.
    lo, hi = max(0, pos - 20000), pos + 20000
    region = source[lo:hi]
    parts = []
    for name in ("handleMessage(e){", "handleOpen(){"):
        at = region.find(name)
        if at >= 0:
            parts.append(balanced(region, at + len(name) - 1))
    return "".join(parts) or None


def extract_sockets(source: str) -> list[dict]:
    from tools.extract.webpack import Bundle

    bundle = Bundle(source)
    out = []
    for spec in SOCKETS:
        scope = _socket_scope(source, bundle, spec)
        if scope is None:
            out.append({"name": spec["name"], "path": spec["path"], "found": False})
            continue
        sent = sorted(set(re.findall(r'send\((?:JSON\.stringify\()?\{type:"([\w.:-]+)"', scope)))
        received = sorted(set(re.findall(r'case"([\w.:-]+)":', scope)))
        out.append(
            {
                "name": spec["name"],
                "path": spec["path"],
                "found": True,
                "auth": "Sec-WebSocket-Protocol: access_token, <token>",
                "client_frames": sent,
                "server_frames": received,
            }
        )
    return out


_FLAG_ENUM_ANCHOR = 'e.UseCandidateAsr="use-candidate-asr"'


def extract_flags(source: str) -> list[dict]:
    """Feature flag names, their wire keys and the defaults the app ships with."""
    pos = source.find(_FLAG_ENUM_ANCHOR)
    if pos < 0:
        return []
    start = source.rfind("function(e){return ", 0, pos)
    end = source.find(",e}", pos)
    names = re.findall(r'e\.(\w+)="([\w.:-]+)"', source[start:end])
    defaults: dict[str, dict] = {}
    for m in re.finditer(r"\[[\w$]+\.TO\.(\w+)\]:(\{)", source):
        try:
            body = balanced(source, m.start(2))
        except ValueError:
            continue
        if len(body) < 200 and "enabled:" in body:
            enabled = re.search(r"enabled:!([01])", body)
            variant = re.search(r'variant:"([\w-]+)"', body)
            defaults.setdefault(
                m.group(1),
                {
                    "default_enabled": (enabled.group(1) == "0") if enabled else None,
                    "default_variant": variant.group(1) if variant else None,
                },
            )
    return [{"name": n, "key": k, **defaults.get(n, {})} for n, k in names]
