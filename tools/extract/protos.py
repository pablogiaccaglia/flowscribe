"""Rebuild the `.proto` definition of every protobuf message, enum and service in the app bundle.

The desktop app uses protobuf-ts, which compiles `.proto` files into JavaScript classes whose
constructors carry a full field descriptor list. Reading those descriptors back gives the original wire
schema: field numbers, names, scalar types, enum and message references, `repeated`, `optional`,
`oneof` and `map` fields, plus each service's methods and streaming flags.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from tools.extract.jsparse import Ref, Thunk, balanced, parse_literal
from tools.extract.webpack import Bundle

# protobuf-ts ScalarType numbers (they follow descriptor.proto's FieldDescriptorProto.Type).
SCALARS = {
    1: "double",
    2: "float",
    3: "int64",
    4: "uint64",
    5: "int32",
    6: "fixed64",
    7: "fixed32",
    8: "bool",
    9: "string",
    12: "bytes",
    13: "uint32",
    15: "sfixed32",
    16: "sfixed64",
    17: "sint32",
    18: "sint64",
}
WELL_KNOWN = {
    "google.protobuf.Duration": "google/protobuf/duration.proto",
    "google.protobuf.Timestamp": "google/protobuf/timestamp.proto",
    "google.protobuf.Struct": "google/protobuf/struct.proto",
    "google.protobuf.Value": "google/protobuf/struct.proto",
    "google.protobuf.Empty": "google/protobuf/empty.proto",
    "google.protobuf.Any": "google/protobuf/any.proto",
}
_MESSAGE = re.compile(r'([\w$]+)=new class extends [\w$]+\{constructor\(\)\{super\("([\w.]+)",\[')
_ENUM = re.compile(
    r"(?<![\w$.])([\w$]+)=function\(e\)\{return "
    r'(e\[e\.\w+=-?\d+\]="\w+"(?:,e\[e\.\w+=-?\d+\]="\w+")*),e\}\(\{\}\)'
)
_ENUM_VALUE = re.compile(r"e\[e\.(\w+)=(-?\d+)\]")
_SERVICE = re.compile(r'\("([\w.]+)",\[\{name:"\w+",(?:serverStreaming|clientStreaming|options)')


@dataclass
class Field:
    number: int
    name: str
    type: str
    label: str = ""  # "repeated", "optional" or ""
    oneof: str | None = None
    validate: object = None  # buf.validate rules, kept for the reference


@dataclass
class Message:
    name: str
    fields: list[Field] = field(default_factory=list)


@dataclass
class Enum:
    name: str
    values: list[tuple[str, int]]


@dataclass
class Method:
    name: str
    input: str
    output: str
    client_streaming: bool
    server_streaming: bool


@dataclass
class Schema:
    messages: dict[str, Message]
    enums: dict[str, Enum]
    services: dict[str, list[Method]]
    unresolved: list[str]


class _Resolver:
    def __init__(self, bundle: Bundle) -> None:
        self.bundle = bundle
        self.message_by_var: dict[tuple[str | None, str], str] = {}
        self.enum_by_var: dict[tuple[str | None, str], list[tuple[str, int]]] = {}
        src = bundle.source
        for m in _MESSAGE.finditer(src):
            self.message_by_var[(bundle.module_at(m.start()), m.group(1))] = m.group(2)
        for m in _ENUM.finditer(src):
            values = [(n, int(v)) for n, v in _ENUM_VALUE.findall(m.group(2))]
            self.enum_by_var[(bundle.module_at(m.start()), m.group(1))] = values

    def _follow(self, mid: str | None, name: str) -> tuple[str | None, str]:
        """Turn `Xe.T` used in module `mid` into (module, local name) where it is defined."""
        if "." in name and mid is not None:
            local, export = name.split(".", 1)
            target = self.bundle.import_of(mid, local)
            if target:
                exported = self.bundle.export_local(target, export)
                if exported:
                    return self._follow(target, exported)
        return mid, name

    def message(self, mid: str | None, ref: Ref) -> str | None:
        key = self._follow(mid, ref.name)
        return self.message_by_var.get(key)

    def enum_values(self, mid: str | None, ref: Ref) -> list[tuple[str, int]] | None:
        key = self._follow(mid, ref.name)
        return self.enum_by_var.get(key)


def extract_schema(source: str) -> Schema:
    bundle = Bundle(source)
    resolver = _Resolver(bundle)
    messages: dict[str, Message] = {}
    enums: dict[str, Enum] = {}
    unresolved: list[str] = []

    def type_of(spec: dict, mid: str | None, where: str) -> str:
        kind = spec.get("kind")
        t = spec.get("T")
        if kind == "scalar":
            return SCALARS.get(t, f"unknown_scalar_{t}")
        if kind == "enum":
            tup = t.value if isinstance(t, Thunk) else t
            enum_name, ref, prefix = tup[0], tup[1], tup[2] if len(tup) > 2 else ""
            if enum_name not in enums:
                values = resolver.enum_values(mid, ref) if isinstance(ref, Ref) else None
                if values is None:
                    unresolved.append(f"{where}: enum {enum_name} ({getattr(ref, 'name', ref)})")
                    values = []
                full = [(n if n.startswith(prefix) else prefix + n, v) for n, v in values]
                enums[enum_name] = Enum(enum_name, full)
            return enum_name
        if kind == "message":
            ref = t.value if isinstance(t, Thunk) else t
            name = resolver.message(mid, ref) if isinstance(ref, Ref) else None
            if name is None:
                unresolved.append(f"{where}: message {getattr(ref, 'name', ref)}")
                return "bytes"
            return name
        raise ValueError(f"{where}: unsupported kind {kind}")

    for m in _MESSAGE.finditer(source):
        type_name = m.group(2)
        mid = bundle.module_at(m.start())
        literal = balanced(source, m.end() - 1)
        specs = parse_literal(literal)
        msg = Message(type_name)
        for spec in specs:
            where = f"{type_name}.{spec.get('name')}"
            if spec.get("kind") == "map":
                key = SCALARS[spec["K"]]
                val = type_of(spec["V"], mid, where)
                ftype, label = f"map<{key}, {val}>", ""
            else:
                ftype = type_of(spec, mid, where)
                label = "repeated" if spec.get("repeat") else ("optional" if spec.get("opt") else "")
            validate = (
                (spec.get("options") or {}).get("buf.validate.field")
                if isinstance(spec.get("options"), dict)
                else None
            )
            msg.fields.append(Field(spec["no"], spec["name"], ftype, label, spec.get("oneof"), validate))
        messages[type_name] = msg

    services: dict[str, list[Method]] = defaultdict(list)
    for m in _SERVICE.finditer(source):
        mid = bundle.module_at(m.start())
        literal = balanced(source, source.index("[", m.start()))
        for spec in parse_literal(literal):
            inp = resolver.message(mid, spec["I"]) or f"?{spec['I'].name}"
            out = resolver.message(mid, spec["O"]) or f"?{spec['O'].name}"
            services[m.group(1)].append(
                Method(
                    spec["name"],
                    inp,
                    out,
                    bool(spec.get("clientStreaming")),
                    bool(spec.get("serverStreaming")),
                )
            )
    return Schema(messages, enums, dict(services), unresolved)


def _local(name: str, package: str) -> str:
    return name[len(package) + 1 :] if name.startswith(package + ".") else name


def render_proto(schema: Schema, package: str, header: str) -> str:
    """Write the schema for one package as a proto3 file, nesting `Outer.Inner` types."""
    lines = [header.rstrip(), "", 'syntax = "proto3";', "", f"package {package};", ""]
    imports = sorted(
        {
            WELL_KNOWN[f.type]
            for m in schema.messages.values()
            if m.name.startswith(package)
            for f in m.fields
            if f.type in WELL_KNOWN
        }
        | {
            WELL_KNOWN[t]
            for m in schema.messages.values()
            if m.name.startswith(package)
            for f in m.fields
            for t in re.findall(r"[\w.]+", f.type)
            if t in WELL_KNOWN
        }
    )
    lines += [f'import "{i}";' for i in imports] + ([""] if imports else [])

    own_msgs = {n: m for n, m in schema.messages.items() if n.startswith(package + ".")}
    own_enums = {n: e for n, e in schema.enums.items() if n.startswith(package + ".")}
    children: dict[str, list[str]] = defaultdict(list)
    for name in list(own_msgs) + list(own_enums):
        parent = name.rsplit(".", 1)[0]
        children[parent if parent in own_msgs else package].append(name)

    def emit_enum(e: Enum, indent: str) -> None:
        lines.append(f"{indent}enum {e.name.rsplit('.', 1)[1]} {{")
        values = e.values or [("UNSPECIFIED", 0)]
        if all(v != 0 for _, v in values):
            values = [(values[0][0].rsplit("_", 1)[0] + "_UNSPECIFIED", 0), *values]
        for vname, number in values:
            lines.append(f"{indent}  {vname} = {number};")
        lines.append(f"{indent}}}")

    def ref(t: str) -> str:
        if t in WELL_KNOWN:
            return t
        if t.startswith("map<"):
            k, v = t[4:-1].split(", ")
            return f"map<{k}, {ref(v)}>"
        return _local(t, package) if t.startswith(package + ".") else t

    def emit_msg(m: Message, indent: str) -> None:
        lines.append(f"{indent}message {m.name.rsplit('.', 1)[1]} {{")
        for child in sorted(children.get(m.name, [])):
            if child in own_enums:
                emit_enum(own_enums[child], indent + "  ")
            else:
                emit_msg(own_msgs[child], indent + "  ")
        groups: dict[str, list[Field]] = defaultdict(list)
        for f in m.fields:
            if f.oneof:
                groups[f.oneof].append(f)
        done: set[str] = set()
        for f in sorted(m.fields, key=lambda x: x.number):
            if f.oneof:
                if f.oneof in done:
                    continue
                done.add(f.oneof)
                lines.append(f"{indent}  oneof {f.oneof} {{")
                for g in groups[f.oneof]:
                    lines.append(f"{indent}    {ref(g.type)} {g.name} = {g.number};")
                lines.append(f"{indent}  }}")
                continue
            label = f"{f.label} " if f.label else ""
            lines.append(f"{indent}  {label}{ref(f.type)} {f.name} = {f.number};")
        lines.append(f"{indent}}}")

    for name in sorted(children.get(package, [])):
        if name in own_enums:
            emit_enum(own_enums[name], "")
        else:
            emit_msg(own_msgs[name], "")
        lines.append("")
    for service, methods in sorted(schema.services.items()):
        if not service.startswith(package + "."):
            continue
        lines.append(f"service {service.rsplit('.', 1)[1]} {{")
        for meth in methods:
            cs = "stream " if meth.client_streaming else ""
            ss = "stream " if meth.server_streaming else ""
            lines.append(f"  rpc {meth.name}({cs}{ref(meth.input)}) returns ({ss}{ref(meth.output)});")
        lines.append("}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def extract_language_codes(source: str) -> dict[str, str]:
    """The app's language codes (as stored in its preferences) mapped to `Language` enum value names.

    The app keeps a table `{af:X.T.AFRIKAANS, ..., en:X.T.ENGLISH_US, engb:X.T.ENGLISH_UK, ...}` and turns
    each selected code into the enum through it before a dictation.
    """
    anchor = re.search(r"(?<![\w$])en:[\w$]+\.T\.ENGLISH_US", source)
    if not anchor:
        return {}
    start = source.rfind("{", 0, anchor.start())
    body = balanced(source, start)
    pairs = re.findall(r'"?([a-z]{2,8})"?:[\w$]+\.T\.([A-Z_]+)', body)
    return {code: f"LANGUAGE_{name}" for code, name in pairs}
