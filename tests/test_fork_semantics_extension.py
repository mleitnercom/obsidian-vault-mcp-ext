"""ForkSemanticsExtension: three host tools as the fork answered them.

Called through a FastMCP server that already holds host tools of the same names, the way
the host registers its own before it loads an extension.
"""

import asyncio
import json
import os

import pytest
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from obsidian_vault_mcp import config as host_config
from obsidian_vault_mcp import server as host_server
from obsidian_vault_mcp import write_events
from obsidian_vault_mcp.frontmatter_index import FrontmatterIndex

from obsidian_vault_mcp_ext.forksemantics import ForkSemanticsExtension
from obsidian_vault_mcp_ext.forksemantics import _config as config

NOTES = {
    "tasks/a.md": "status: waiting\nscope: pbs\npriority: 1\ndue: 2026-12-01\ntags: [mcp, it]\n",
    "tasks/b.md": "status: waiting\nscope: privat\npriority: 2\ndue: 2027-01-15\ntags: [haus]\n",
    "tasks/c.md": "status: waiting\nscope: pbs\npriority: 3\ndue: 2027-02-01\ntags: [mcp]\ntitle: Größe\n",
    "tasks/d.md": "status: next\nscope: pbs\npriority: '2'\ndue: bald\ntags: mcp\n",
    "notes/e.md": "status: waiting\nscope: pbs\nflag: true\ndue: 2026-12-31T10:00:00\n",
}


@pytest.fixture
def vault(tmp_path, monkeypatch):
    v = tmp_path / "vault"
    v.mkdir()
    for path, head in NOTES.items():
        (v / path).parent.mkdir(exist_ok=True)
        (v / path).write_text(f"---\n{head}---\n# x\n", encoding="utf-8")
    monkeypatch.setattr(host_config, "VAULT_PATH", v)
    monkeypatch.setattr(host_config, "VAULT_AUDIT_LOG_PATH", "")
    index = FrontmatterIndex()
    index.rebuild()
    monkeypatch.setattr(host_server, "frontmatter_index", index)
    return v


@pytest.fixture
def mcp():
    server = FastMCP("fork-semantics")
    server.tool(name="vault_append")(host_server.vault_append)
    server.tool(name="vault_search_frontmatter")(host_server.vault_search_frontmatter)
    server.tool(name="vault_batch_frontmatter_update")(host_server.vault_batch_frontmatter_update)
    ForkSemanticsExtension().register_tools(server)
    return server


def call(mcp, name, **arguments):
    result = asyncio.run(mcp.call_tool(name, arguments))
    if isinstance(result, tuple):
        result = result[0]
    return json.loads("".join(getattr(block, "text", "") for block in result))


def hits(mcp, **arguments):
    result = call(mcp, "vault_search_frontmatter", **arguments)
    assert "error" not in result, result
    return sorted(item["path"].replace("\\", "/").split("/")[-1][0] for item in result["results"])


def test_the_host_tools_are_replaced_not_joined(mcp):
    tools = {tool.name: tool for tool in asyncio.run(mcp.list_tools())}

    assert len(tools) == 3
    assert {"filters", "offset", "fields"} <= set(tools["vault_search_frontmatter"].inputSchema["properties"])
    assert set(tools["vault_append"].inputSchema["properties"]) == {"path", "content", "create_if_missing"}


# --- vault_search_frontmatter -------------------------------------------------------------

def test_without_the_extension_the_host_ignores_filters(vault):
    """The problem itself: the host answers a filtered search with unfiltered notes."""
    server = FastMCP("host-only")
    server.tool(name="vault_search_frontmatter")(host_server.vault_search_frontmatter)

    found = hits(server, field="status", value="waiting", filters=[{"field": "scope", "value": "pbs"}])

    assert found == ["a", "b", "c", "e"], "the host learned filters; this extension may be obsolete"


@pytest.mark.parametrize("arguments, expected", [
    ({"field": "status", "value": "waiting", "filters": [{"field": "scope", "value": "pbs"}]}, "ace"),
    ({"field": "status", "value": "waiting", "filters": [{"field": "scope", "value": "pbs"}], "path_prefix": "tasks/"}, "ac"),
    ({"field": "status", "value": "waiting", "filters": [{"field": "fehlt", "value": "x"}]}, ""),
    ({"field": "due", "value": "2026-12-31", "match_type": "lte"}, "ae"),
    ({"field": "due", "value": "2026-12-31", "match_type": "lt"}, "a"),
    ({"field": "due", "value": "2027-01-15", "match_type": "gte"}, "bc"),
    ({"field": "due", "value": "2027-01-15", "match_type": "gt"}, "c"),
    ({"field": "due", "value": "irgendwann", "match_type": "lte"}, ""),
    ({"field": "due", "value": "2026-12-01"}, "a"),
    ({"field": "priority", "value": 2, "match_type": "lte"}, "abd"),
    ({"field": "priority", "value": 2}, "b"),
    ({"field": "priority", "value": "2"}, "d"),
    ({"field": "flag", "value": 0, "match_type": "gte"}, ""),
    ({"field": "scope", "value": ["privat", "ceo"], "match_type": "in"}, "b"),
    ({"field": "scope", "value": "privat", "match_type": "in"}, ""),
    ({"field": "tags", "value": "mcp", "match_type": "list_contains"}, "ac"),
    ({"field": "tags", "value": ["haus", "it"], "match_type": "list_any"}, "ab"),
    ({"field": "tags", "value": ["mcp", "it"], "match_type": "list_all"}, "a"),
    ({"field": "tags", "value": "MCP", "match_type": "contains"}, "acd"),
    ({"field": "title", "value": "größe", "match_type": "contains"}, "c"),
    ({"field": "flag", "match_type": "exists"}, "e"),
    ({"field": " status ", "value": " next "}, "d"),
])
def test_conditions(vault, mcp, arguments, expected):
    assert "".join(hits(mcp, **arguments)) == expected


@pytest.mark.parametrize("arguments", [
    {"field": "status", "match_type": "falsch"},
    {"field": "status", "filters": [{"field": "scope", "match_type": "falsch"}]},
    {"field": "status", "filters": [{"field": "scope", "wert": "pbs"}]},
    {"field": "status", "filters": [{"field": "scope"}] * 11},
    {"field": "", "value": "x"},
    {"field": "status", "max_results": 0},
    {"field": "status", "max_results": 501},
    {"field": "status", "offset": -1},
])
def test_a_condition_that_cannot_be_honoured_is_an_error(vault, mcp, arguments):
    with pytest.raises(ToolError):
        call(mcp, "vault_search_frontmatter", **arguments)


def test_pages_cover_every_hit_exactly_once(vault, mcp):
    seen, offset = [], 0
    while offset is not None:
        page = call(mcp, "vault_search_frontmatter", field="status", match_type="exists", max_results=2, offset=offset)
        assert page["total_matches"] == 5 and page["truncated"] is (page["next_offset"] is not None)
        seen += [item["path"] for item in page["results"]]
        offset = page["next_offset"]

    assert sorted(seen) == sorted(NOTES), seen
    beyond = call(mcp, "vault_search_frontmatter", field="status", match_type="exists", offset=99)
    assert beyond["results"] == [] and beyond["truncated"] is False and beyond["total_matches"] == 5


def test_fields_cut_the_answer_not_the_match(vault, mcp):
    result = call(mcp, "vault_search_frontmatter", field="scope", value="privat", fields=["due", "fehlt"])
    assert result["results"] == [{"path": "tasks/b.md", "frontmatter": {"due": "2027-01-15"}, "title": "b"}]

    full = call(mcp, "vault_search_frontmatter", field="scope", value="privat", fields=[])
    assert full["results"][0]["frontmatter"]["status"] == "waiting"


def test_a_large_answer_ends_early_and_says_where_to_go_on(vault, mcp, monkeypatch):
    monkeypatch.setattr(config, "MAX_FRONTMATTER_RESPONSE_BYTES", 600)
    page = call(mcp, "vault_search_frontmatter", field="status", match_type="exists")

    assert 0 < page["returned"] < 5 and page["truncated_by_response_size"] is True, page
    assert page["next_offset"] == page["returned"]
    assert len(json.dumps(page, ensure_ascii=False, separators=(",", ":")).encode()) <= 600

    monkeypatch.setattr(config, "MAX_FRONTMATTER_RESPONSE_BYTES", 1)
    assert call(mcp, "vault_search_frontmatter", field="status", match_type="exists")["returned"] == 1


# --- vault_append -------------------------------------------------------------------------

def test_without_the_extension_the_host_breaks_a_csv(vault):
    """The problem itself."""
    server = FastMCP("host-only")
    server.tool(name="vault_append")(host_server.vault_append)
    (vault / "log.csv").write_bytes(b"a;b\n1;2\n")

    call(server, "vault_append", path="log.csv", content="3;4\n")

    assert b"\n\n" in (vault / "log.csv").read_bytes(), "the host appends cleanly now; this extension may be obsolete"


@pytest.mark.parametrize("before, added, after", [
    (b"a;b\n1;2\n", "3;4\n", b"a;b\n1;2\n3;4\n"),
    (b"a;b\n1;2", "3;4\n", b"a;b\n1;2\n3;4\n"),
    (b"", "3;4\n", b"3;4\n"),
    (b"x\n", "\n## Neu\n", b"x\n\n## Neu\n"),
    (b"x", "", b"x"),
    (b"x\n", "Größe", "x\nGröße".encode()),
])
def test_append_adds_nothing_of_its_own(vault, mcp, before, added, after):
    (vault / "log.csv").write_bytes(before)

    result = call(mcp, "vault_append", path="log.csv", content=added)

    assert (vault / "log.csv").read_bytes() == after
    assert result == {"path": "log.csv", "appended": True, "created": False, "size": len(after)}


def test_append_creates_a_file_only_when_asked(vault, mcp):
    refused = call(mcp, "vault_append", path="neu/log.md", content="x\n")
    assert "not found" in refused["error"] and not (vault / "neu").exists()

    created = call(mcp, "vault_append", path="neu/log.md", content="x\n", create_if_missing=True)
    assert created["created"] is True and (vault / "neu" / "log.md").read_bytes() == b"x\n"


@pytest.mark.parametrize("path", ["../raus.md", ".obsidian/app.json", "tasks", "/etc/raus.md"])
def test_append_stays_inside_the_vault(vault, mcp, path):
    result = call(mcp, "vault_append", path=path, content="x", create_if_missing=True)

    assert "error" in result, result
    assert not (vault.parent / "raus.md").exists()


def test_append_refuses_binaries_and_hardlinks(vault, mcp, tmp_path):
    pdf = b"%PDF-1.4\nnur ascii\n"
    (vault / "scan.pdf").write_bytes(pdf)
    assert "error" in call(mcp, "vault_append", path="scan.pdf", content="x")
    assert (vault / "scan.pdf").read_bytes() == pdf

    outside = tmp_path / "aussen.md"
    outside.write_bytes(b"geheim\n")
    try:
        os.link(outside, vault / "linked.md")
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"hardlinks unavailable: {exc}")
    assert "error" in call(mcp, "vault_append", path="linked.md", content="x")
    assert outside.read_bytes() == b"geheim\n"


def test_append_is_one_event_and_one_audit_record(vault, mcp, tmp_path, monkeypatch):
    log = tmp_path / "audit.jsonl"
    monkeypatch.setattr(host_config, "VAULT_AUDIT_LOG_PATH", str(log))
    events = []
    monkeypatch.setattr(write_events, "_write_listeners", [lambda op, paths: events.append((op, paths))])

    call(mcp, "vault_append", path="tasks/a.md", content="mehr\n")
    call(mcp, "vault_append", path="fehlt.md", content="mehr\n")

    assert events == [("updated", ["tasks/a.md"])]
    records = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert [(r["operation"], r["operation_status"]) for r in records] == [
        ("vault_append", "success"), ("vault_append", "error")], records
    assert records[0]["checksum_before"] != records[0]["checksum_after"]


# --- vault_batch_frontmatter_update -------------------------------------------------------

NOTE = """\
---
title: "Größe"
status: next # next, waiting oder done
time: 12:30
code: 01234
publish: yes
created: 2026-12-01
tags: [mcp, it]
leer:
lang: eine Zeile, die weit über die achtzig Zeichen hinausgeht, bei denen PyYAML sie auf zwei Zeilen umbrechen würde
---

    eingerückt

letzte Zeile

"""


def update(server, path, **fields):
    return call(server, "vault_batch_frontmatter_update", updates=[{"path": path, "fields": fields}])["results"][0]


def test_without_the_extension_the_host_changes_other_fields(vault):
    """The problem itself: setting the status changes a time, a code and the body."""
    server = FastMCP("host-only")
    server.tool(name="vault_batch_frontmatter_update")(host_server.vault_batch_frontmatter_update)
    (vault / "n.md").write_text(NOTE, encoding="utf-8")

    update(server, "n.md", status="done")

    text = (vault / "n.md").read_text(encoding="utf-8")
    assert "time: 750" in text and "code: 668" in text and "# next" not in text, (
        "the host keeps other fields now; this replacement may be obsolete")


def test_only_the_given_field_changes(vault, mcp):
    (vault / "n.md").write_text(NOTE, encoding="utf-8")

    assert update(mcp, "n.md", status="done") == {"path": "n.md", "updated": True}

    assert (vault / "n.md").read_text(encoding="utf-8") == NOTE.replace("status: next #", "status: done #")


def test_a_changed_value_keeps_the_quotes_of_the_note(vault, mcp):
    (vault / "n.md").write_text("---\na: \"x\"\nb: 'x'\nc: x\nd: \"x\"\n---\n", encoding="utf-8")

    update(mcp, "n.md", a='12:30 "y"', b="it's", c="12:30", d=7)

    assert (vault / "n.md").read_text(encoding="utf-8") == (
        "---\na: \"12:30 \\\"y\\\"\"\nb: 'it''s'\nc: '12:30'\nd: 7\n---\n")


def test_new_fields_go_to_the_end_and_a_note_without_fields_gets_a_block(vault, mcp):
    (vault / "n.md").write_text("---\nz: 1\n---\nText\n", encoding="utf-8")
    (vault / "ohne.md").write_text("    eingerückt\n", encoding="utf-8")

    update(mcp, "n.md", tags=["x", "y"], area="haus")
    update(mcp, "ohne.md", status="next")

    assert (vault / "n.md").read_text(encoding="utf-8") == "---\nz: 1\ntags:\n  - x\n  - y\narea: haus\n---\nText\n"
    assert (vault / "ohne.md").read_text(encoding="utf-8") == "---\nstatus: next\n---\n    eingerückt\n"


def test_values_read_back_as_given(vault, mcp):
    """Including strings a YAML 1.1 reader would take for another type."""
    (vault / "n.md").write_text("---\na: 1\n---\nText\n", encoding="utf-8")
    fields = {
        "time": "12:30", "answer": "yes", "zahl": "007", "leer": "", "nichts": None, "flag": True, "a": True,
        "link": "[[Notiz|Name]]", "colon": "a: b # c", "zeilen": "eins\n\n  zwei\n", "emoji": "Größe 🎯",
        "due": "2026-12-31", "lang": "wort " * 60 + "ende", "nested": {"liste": [1, 2.5, "3"], "leer": []},
    }

    assert update(mcp, "n.md", **fields)["updated"] is True

    assert json.loads(host_server.vault_read("n.md"))["frontmatter"] == fields


@pytest.mark.parametrize("fields", [
    {"status": "next"}, {"created": "2026-12-01"}, {"tags": ["mcp", "it"], "leer": None}, {}])
def test_a_note_that_already_has_the_values_is_not_written(vault, mcp, monkeypatch, fields):
    (vault / "n.md").write_text(NOTE, encoding="utf-8")
    before = (vault / "n.md").stat().st_mtime_ns
    events = []
    monkeypatch.setattr(write_events, "_write_listeners", [lambda op, paths: events.append(paths)])

    assert update(mcp, "n.md", **fields) == {"path": "n.md", "updated": False, "unchanged": True}

    assert (vault / "n.md").stat().st_mtime_ns == before
    assert events == []


def test_unchanged_is_about_the_value_not_python_equality(vault, mcp):
    (vault / "n.md").write_text("---\npriority: 1\n---\n", encoding="utf-8")

    assert update(mcp, "n.md", priority=True)["updated"] is True
    assert update(mcp, "n.md", neu=None)["updated"] is True

    assert (vault / "n.md").read_text(encoding="utf-8").splitlines()[1:3] == ["priority: true", "neu:"]


@pytest.mark.parametrize("note", [
    "---\n\nText zwischen zwei Linien.\n\n---\n\nMehr Text.\n",
    "---\n- a\n- b\n---\nText\n",
    "---\nstatus: next\n\nNie geschlossen.\n",
    "---\nstatus: [next\n---\nText\n",
    "---\nstatus: next\nstatus: done\n---\nText\n",
    "---\ntitle: {{title}}\n---\nText\n",
], ids=["Text zwischen Linien", "Liste", "offen", "kaputt", "doppelt", "Vorlage"])
def test_a_note_whose_fields_cannot_be_read_is_left_alone(vault, mcp, note):
    (vault / "n.md").write_text(note, encoding="utf-8")

    result = update(mcp, "n.md", status="waiting")

    assert result["updated"] is False and result["error"], result
    assert (vault / "n.md").read_text(encoding="utf-8") == note


def test_each_note_of_a_batch_stands_alone_with_one_event(vault, mcp, tmp_path, monkeypatch):
    log = tmp_path / "audit.jsonl"
    monkeypatch.setattr(host_config, "VAULT_AUDIT_LOG_PATH", str(log))
    events = []
    monkeypatch.setattr(write_events, "_write_listeners", [lambda op, paths: events.append((op, paths))])
    (vault / "scan.pdf").write_bytes(b"%PDF-1.4 \xff")
    fields = {"status": "done"}

    results = call(mcp, "vault_batch_frontmatter_update", updates=[
        {"path": path, "fields": fields} for path in ("tasks/a.md", "fehlt.md", "../raus.md", "scan.pdf", "tasks/b.md")
    ])["results"]

    assert [r["updated"] for r in results] == [True, False, False, False, True]
    assert all(r.get("error") for r in results[1:4])
    assert (vault / "scan.pdf").read_bytes() == b"%PDF-1.4 \xff"
    assert events == [("updated", ["tasks/a.md", "tasks/b.md"])]
    records = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert {r["operation"] for r in records} == {"vault_batch_frontmatter_update"}
    assert [(r["target_path"], r["operation_status"]) for r in records] == [
        ("tasks/a.md", "success"), ("fehlt.md", "error"), ("../raus.md", "error"), ("scan.pdf", "error"),
        ("tasks/b.md", "success")], records


@pytest.mark.parametrize("updates", [[], [{"path": "tasks/a.md"}], [{"fields": {"a": 1}}], [{"path": "tasks/a.md", "fields": "x"}]])
def test_malformed_updates_are_refused_as_by_the_host(vault, mcp, updates):
    before = (vault / "tasks/a.md").read_bytes()

    with pytest.raises(ToolError):
        call(mcp, "vault_batch_frontmatter_update", updates=updates)

    assert (vault / "tasks/a.md").read_bytes() == before
