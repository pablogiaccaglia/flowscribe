"""The extractor against small synthetic bundles written in the style webpack and protobuf-ts produce."""

from __future__ import annotations

import pytest

from tools.extract.endpoints import extract_inventory
from tools.extract.jsparse import Ref, Thunk, balanced, parse_literal
from tools.extract.protos import extract_schema, render_proto

# Two webpack modules: 100 defines an enum and exports it as T; 200 imports it as Xe and defines messages
# and a service that refer to it, to a local enum and to each other.
BUNDLE = (
    '{100(e,t,n){"use strict";n.d(t,{T:()=>r});let r=function(e){return e[e.UNSPECIFIED=0]="UNSPECIFIED",'
    'e[e.ENGLISH=1]="ENGLISH",e[e.ITALIAN=18]="ITALIAN",e}({})},'
    '200(e,t,n){"use strict";var Xe=n(100);let Pe=function(e){return e[e.UNSPECIFIED=0]="UNSPECIFIED",'
    'e[e.WAV=1]="WAV",e}({});'
    'const Ze=new class extends Oe{constructor(){super("demo.v1.Inner",'
    '[{no:1,name:"data",kind:"scalar",T:12}])}},'
    'Ye=new class extends Oe{constructor(){super("demo.v1.Outer",['
    '{no:1,name:"encoding",kind:"enum",T:()=>["demo.v1.AudioEncoding",Pe,"AUDIO_ENCODING_"]},'
    '{no:2,name:"languages",kind:"enum",repeat:1,T:()=>["demo.v1.Language",Xe.T,"LANGUAGE_"],'
    'options:{"buf.validate.field":{repeated:{unique:!0}}}},'
    '{no:3,name:"inner",kind:"message",oneof:"audio",T:()=>Ze},'
    '{no:4,name:"raw",kind:"scalar",oneof:"audio",T:9},'
    '{no:5,name:"tags",kind:"map",K:9,V:{kind:"scalar",T:9}},'
    '{no:6,name:"note",kind:"scalar",opt:!0,T:9}])}};'
    'const Svc=new St("demo.v1.Demo",[{name:"Run",options:{},I:Ye,O:Ze},'
    '{name:"RunStream",serverStreaming:!0,clientStreaming:!0,options:{},I:Ye,O:Ze}]);}}'
)


def test_parse_literal_subset() -> None:
    value = parse_literal('[{no:1,name:"a",opt:!0,T:()=>["x.Y",Xe.T,"P_"],n:-2.5}]')
    assert value == [{"no": 1, "name": "a", "opt": True, "T": Thunk(["x.Y", Ref("Xe.T"), "P_"]), "n": -2.5}]


def test_parse_literal_rejects_code() -> None:
    with pytest.raises(ValueError):
        parse_literal("[foo(1)]")


def test_balanced_skips_brackets_in_strings() -> None:
    src = 'x=[1,"]",{a:"}"}],y'
    assert balanced(src, 2) == '[1,"]",{a:"}"}]'


def test_schema_resolves_local_and_imported_types() -> None:
    schema = extract_schema(BUNDLE)
    assert not schema.unresolved
    outer = {f.name: f for f in schema.messages["demo.v1.Outer"].fields}
    assert outer["encoding"].type == "demo.v1.AudioEncoding"
    assert outer["languages"].label == "repeated"
    assert outer["inner"].type == "demo.v1.Inner" and outer["inner"].oneof == "audio"
    assert outer["tags"].type == "map<string, string>"
    assert outer["note"].label == "optional"
    assert schema.enums["demo.v1.Language"].values == [
        ("LANGUAGE_UNSPECIFIED", 0),
        ("LANGUAGE_ENGLISH", 1),
        ("LANGUAGE_ITALIAN", 18),
    ]
    methods = {m.name: m for m in schema.services["demo.v1.Demo"]}
    assert methods["RunStream"].client_streaming and methods["RunStream"].server_streaming
    assert not methods["Run"].client_streaming and methods["Run"].output == "demo.v1.Inner"


def test_rendered_proto_compiles(tmp_path) -> None:
    from grpc_tools import protoc

    text = render_proto(extract_schema(BUNDLE), "demo.v1", "// test")
    assert "oneof audio {" in text and "rpc RunStream(stream Outer) returns (stream Inner);" in text
    (tmp_path / "demo.proto").write_text(text)
    args = ["protoc", f"-I{tmp_path}", f"--python_out={tmp_path}", str(tmp_path / "demo.proto")]
    assert protoc.main(args) == 0


def test_inventory_reads_calls_bodies_and_queries() -> None:
    src = (
        "class Ne{static async polishText(e,t){const o={selected_text:e,instructions:t,...r&&{app_name:r.a}},"
        'a=await Ne.request("post","/llm/polish_text",o);return a.data}'
        'static async listChats(e){const n=await Ne.request("get","/api/v1/notetaker-chats",void 0,'
        "{urlParams:{limit:String(e.limit),scope:e.scope},expectedStatuses:[404]});return n}"
        'static async getMeeting(e){return Ne.request("get",'
        "`/api/v1/meetings/${encodeURIComponent(e)}/status`)}"
        'static async feedback(e){return Ne.requestWithoutAuth("post",'
        '"/api/v1/support/pre-login-feedback",e)}'
        'static async other(){log("/api/v1/meetings/[id]/people response time 3ms");x("/api/v1/sync/ws")}}'
    )
    inv = extract_inventory(src)
    by_path = {e["path"]: e for e in inv["endpoints"]}
    assert by_path["/llm/polish_text"]["body_fields"] == ["selected_text", "instructions", "app_name"]
    assert by_path["/llm/polish_text"]["app_functions"] == ["polishText"]
    assert by_path["/api/v1/notetaker-chats"]["query"] == ["limit", "scope"]
    assert by_path["/api/v1/notetaker-chats"]["expected_statuses"] == [404]
    assert "/api/v1/meetings/{id}/status" in by_path
    assert by_path["/api/v1/support/pre-login-feedback"]["auth"] is False
    assert [o["path"] for o in inv["other_paths"]] == ["/api/v1/sync/ws"]


def test_flags_and_changes() -> None:
    from tools.extract.changes import describe_changes
    from tools.extract.endpoints import extract_flags

    src = (
        'X=function(e){return e.Alpha="alpha",e.UseCandidateAsr="use-candidate-asr",e}({});'
        'D={[et.TO.Alpha]:{enabled:!0,variant:"test"},[et.TO.UseCandidateAsr]:{enabled:!1}}'
    )
    flags = extract_flags(src)
    assert flags == [
        {"name": "Alpha", "key": "alpha", "default_enabled": True, "default_variant": "test"},
        {
            "name": "UseCandidateAsr",
            "key": "use-candidate-asr",
            "default_enabled": False,
            "default_variant": None,
        },
    ]
    old = {"endpoints": [{"method": "GET", "path": "/a", "body_fields": []}], "feature_flags": flags[:1]}
    new = {"endpoints": [{"method": "GET", "path": "/b", "body_fields": []}], "feature_flags": flags}
    old_proto, new_proto = "message M {\n  string a = 1;\n}\n", "message M {\n  string b = 2;\n}\n"
    notes = describe_changes(old, new, old_proto, new_proto)
    assert "- added: `GET /b`" in notes and "- removed: `GET /a`" in notes
    assert "- added: `use-candidate-asr`" in notes
    assert "- added: `M.b (string) = 2`" in notes and "- removed: `M.a (string) = 1`" in notes
