"""FreshIndexExtension: a note is found by its frontmatter as soon as the write returns.

The first tests run the real server process, once as the host ships it and once with this
package, because the delay comes from the host's own watcher and timer. The others drive
the listener directly for what a single request cannot show: folders, links, failures.
"""

import json
import os
import threading

import pytest

from obsidian_vault_mcp import config as host_config
from obsidian_vault_mcp import write_events
from obsidian_vault_mcp.frontmatter_index import FrontmatterIndex

from obsidian_vault_mcp_ext.freshindex import FreshIndexExtension
from test_end_to_end_http import live_package, session


def note(source: str) -> str:
    return f"---\nsource: {source}\n---\n# x\n"


def find(source: str):
    return ("vault_search_frontmatter", {"field": "source", "value": source})


def paths(result: dict) -> list[str]:
    return [item["path"].replace("\\", "/") for item in result["results"]]


def test_the_host_alone_does_not_find_a_note_it_just_wrote(tmp_path):
    """The problem itself: without this the next test would prove nothing."""
    vault = tmp_path / "vault"
    vault.mkdir()

    with live_package(tmp_path, vault, {}, module="obsidian_vault_mcp.server") as (base, _):
        _, (written, found) = session(base, [("vault_write", {"path": "a.md", "content": note("neu-1")}), find("neu-1")])

    assert written["created"] is True
    assert paths(found) == [], "the host refreshes at once now; this extension may be obsolete"


def test_every_writing_tool_is_visible_to_the_next_search(tmp_path):
    vault = tmp_path / "vault"
    (vault / "import").mkdir(parents=True)
    (vault / "vorlagen").mkdir()
    (vault / "vorlagen" / "v.md").write_text(note("vorlage-neu"), encoding="utf-8")
    env = {"VAULT_TEMPLATER_FOLDER": "vorlagen"}
    steps = [
        # (write, search value, where it must be found afterwards)
        (("vault_write", {"path": "a.md", "content": note("s1")}), "s1", ["a.md"]),
        (("vault_create_note", {"path": "b.md", "content": note("s2")}), "s2", ["b.md"]),
        (("vault_append", {"path": "c.md", "content": note("s3"), "create_if_missing": True}), "s3", ["c.md"]),
        (("vault_edit", {"path": "a.md", "edits": [{"old_text": "s1", "new_text": "s4"}]}), "s4", ["a.md"]),
        (("vault_str_replace", {"path": "a.md", "old_string": "s4", "new_string": "s5"}), "s5", ["a.md"]),
        (("vault_patch", {"path": "a.md", "old_text": "s5", "new_text": "s6"}), "s6", ["a.md"]),
        (("vault_batch_replace", {"updates": [{"path": "a.md", "old_str": "s6", "new_str": "s7"}]}), "s7", ["a.md"]),
        (("vault_batch_frontmatter_update", {"updates": [{"path": "a.md", "fields": {"source": "s8"}}]}), "s8", ["a.md"]),
        (("vault_template_apply", {"template_path": "v", "target_path": "t/d.md"}), "vorlage-neu", ["t/d.md", "vorlagen/v.md"]),
        (("vault_daily_note_append", {"content": note("s9")}), "s9", None),
        (("vault_move", {"source": "a.md", "destination": "t/e.md"}), "s8", ["t/e.md"]),
        (("vault_move", {"source": "t", "destination": "u"}), "s8", ["u/e.md"]),
        (("vault_delete", {"path": "b.md", "confirm": True}), "s2", []),
        (("vault_delete_directory", {"path": "u", "confirm": True, "only_if_empty": False}), "s8", []),
    ]
    calls = [step for write, value, _ in steps for step in (write, find(value))]

    with live_package(tmp_path, vault, env) as (base, _):
        _, answers = session(base, calls)

    wrong = {}
    for number, (write, _, expected) in enumerate(steps):
        done, found = answers[2 * number], answers[2 * number + 1]
        if "error" in done or "results" not in found:
            wrong[write[0]] = (done, found)
        elif expected is None:
            if len(paths(found)) != 1:
                wrong[write[0]] = paths(found)
        elif sorted(paths(found)) != expected:
            wrong[write[0]] = (paths(found), expected)
    assert wrong == {}, json.dumps(wrong, ensure_ascii=False, indent=1)


@pytest.fixture
def index(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setattr(host_config, "VAULT_PATH", vault)
    monkeypatch.setattr(write_events, "_write_listeners", [])
    built = FrontmatterIndex()
    FreshIndexExtension().before_indexes_start(built)
    built.rebuild()  # no watcher: only the write event can change what the index holds
    return built


def keys(index):
    return sorted(key.replace("\\", "/") for key in index._index)


def put(path: str, text: str):
    target = host_config.VAULT_PATH / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def test_a_moved_folder_takes_only_its_own_notes(index):
    for path in ("a/eins.md", "a/b/zwei.md", "ab/drei.md", "a.md"):
        put(path, note("x"))
    index.rebuild()
    (host_config.VAULT_PATH / "a").rename(host_config.VAULT_PATH / "c")

    write_events.fire_write("moved", ["a", "c"])

    assert keys(index) == ["a.md", "ab/drei.md", "c/b/zwei.md", "c/eins.md"]


def test_other_spellings_of_a_path_reach_the_same_entry(index):
    put("a/eins.md", note("alt"))
    index.rebuild()
    put("a/eins.md", note("neu"))

    write_events.fire_write("updated", ["./a//eins.md"])

    assert keys(index) == ["a/eins.md"]
    assert index.search_by_field("source", "neu", "exact")


def test_what_the_host_hides_stays_hidden(index, tmp_path):
    put(".trash/weg.md", note("weg"))
    (tmp_path / "aussen.md").write_text(note("aussen"), encoding="utf-8")
    try:
        os.link(tmp_path / "aussen.md", host_config.VAULT_PATH / "link.md")
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"hardlinks unavailable: {exc}")

    write_events.fire_write("created", [".trash/weg.md", "../aussen.md", "link.md", "", "bild.png"])

    assert keys(index) == []


def test_a_header_that_no_longer_parses_drops_the_note(index):
    put("a.md", note("x"))
    index.rebuild()
    put("a.md", "---\nsource: [offen\n---\n")

    write_events.fire_write("updated", ["a.md"])

    assert keys(index) == []


def test_one_bad_path_does_not_stop_the_others(index):
    put("gut.md", note("x"))

    write_events.fire_write("updated", ["x\x00y.md", "gut.md"])

    assert keys(index) == ["gut.md"]


def test_parallel_writes_leave_the_last_state(index):
    def write(number):
        for turn in range(20):
            put(f"n{number}.md", note(f"{number}-{turn}"))
            write_events.fire_write("updated", [f"n{number}.md"])

    threads = [threading.Thread(target=write, args=(n,)) for n in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]

    assert [index._index[f"n{n}.md"]["source"] for n in range(6)] == [f"{n}-19" for n in range(6)]


def test_a_host_without_the_needed_members_stops_the_start():
    class Other:
        pass

    with pytest.raises(RuntimeError, match="does not fit this host.*_index"):
        FreshIndexExtension().before_indexes_start(Other())
