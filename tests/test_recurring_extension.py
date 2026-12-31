"""Tests for RecurringExtension on the host's extension seam.

The vault is a temp dir; obsidian_vault_mcp.config.VAULT_PATH is monkeypatched to it
(the ext _config proxies VAULT_PATH from the host dynamically). The recurring _config
knobs are set via monkeypatch.setattr, mirroring the templates extension tests.
"""

import json

import pytest
from mcp.server.fastmcp import FastMCP

from obsidian_vault_mcp import config as host_config
from obsidian_vault_mcp_ext.recurring import RecurringExtension, _config, tools as recurring


@pytest.fixture
def vault(tmp_path, monkeypatch):
    v = tmp_path / "vault"
    (v / "templates").mkdir(parents=True)
    (v / "tasks").mkdir(parents=True)
    # An absolute, fixed-date template with a `created` baseline so it fires.
    (v / "templates" / "vat.md").write_text(
        "---\n"
        "type: recurring-template\n"
        "id: vat-return\n"
        "title: VAT Return\n"
        "recurrence_anchor_mode: absolute\n"
        "recurrence_anchor: fixed-07-31\n"
        "created: 2026-01-01\n"
        "target_folder: tasks\n"
        "due_offset_days: 0\n"
        "priority_initial: A\n"
        "frontmatter_to_inherit:\n"
        "  scope: pbs\n"
        "  area: finance\n"
        "tags_to_inherit:\n"
        "  - vat\n"
        "---\n"
        "## Next Action (Template)\n"
        "Prepare and submit the VAT return.\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(host_config, "VAULT_PATH", v)
    monkeypatch.setattr(_config, "VAULT_RECURRING_ENABLED", True)
    monkeypatch.setattr(_config, "VAULT_RECURRING_TEMPLATES_FOLDER", "templates")
    monkeypatch.setattr(_config, "VAULT_RECURRING_CATCHUP_MODE", "next")
    monkeypatch.setattr(_config, "VAULT_RECURRING_DONE_STATUS", "done")
    return v


def test_register_tools_registers_recurring_materialize(vault):
    mcp = FastMCP("test")
    RecurringExtension().register_tools(mcp)
    assert mcp._tool_manager.get_tool("recurring_materialize") is not None


def test_materialize_creates_instance_with_inherited_frontmatter(vault):
    res = json.loads(recurring.recurring_materialize(as_of="2026-08-01"))
    assert res["errors"] == [], res
    assert len(res["created"]) == 1, res
    item = res["created"][0]
    assert item["template_id"] == "vat-return"
    assert item["period"] == "fixed-07-31-2026"

    instance_path = vault / item["path"]
    assert instance_path.is_file()

    import frontmatter

    post = frontmatter.loads(instance_path.read_text(encoding="utf-8"))
    fm = post.metadata
    # Idempotency identity fields.
    assert fm["recurrence_template"] == "vat-return"
    assert fm["recurrence_period"] == "fixed-07-31-2026"
    # Anchor feature: fixed-07-31 -> trigger 2026-07-31, due_offset 0.
    assert fm["due"] == "2026-07-31"
    # Inherited frontmatter (dict form) is copied verbatim.
    assert fm["scope"] == "pbs"
    assert fm["area"] == "finance"
    # priority_initial -> priority.
    assert fm["priority"] == "A"
    # Marker tag + inherited tag.
    assert "recurring-instance" in fm["tags"]
    assert "vat" in fm["tags"]


def test_materialize_is_idempotent(vault):
    first = json.loads(recurring.recurring_materialize(as_of="2026-08-01"))
    assert len(first["created"]) == 1, first

    second = json.loads(recurring.recurring_materialize(as_of="2026-08-01"))
    # Strict idempotency: a second run creates nothing new.
    assert second["created"] == [], second

    # Exactly one instance file on disk.
    instances = list((vault / "tasks").glob("*.md"))
    assert len(instances) == 1


def test_disk_lookup_detects_preexisting_instance(vault, monkeypatch):
    # The disk-based idempotency lookup must detect an instance written by a
    # prior process (no last_run advanced yet), independent of the index.
    # catchup='all' so the absolute anchor is re-derived without a last_run gate.
    monkeypatch.setattr(_config, "VAULT_RECURRING_CATCHUP_MODE", "all")
    (vault / "tasks" / "recurring-vat-return-fixed-07-31-2026.md").write_text(
        "---\n"
        "recurrence_template: vat-return\n"
        "recurrence_period: fixed-07-31-2026\n"
        "---\n"
        "pre-existing\n",
        encoding="utf-8",
    )
    res = json.loads(recurring.recurring_materialize(as_of="2026-08-01"))
    assert res["created"] == [], res
    already = [s for s in res["skipped"] if s.get("reason") == "already_exists"]
    assert len(already) == 1, res
    assert already[0]["existing_path"] == "tasks/recurring-vat-return-fixed-07-31-2026.md"


def test_relative_mode_bootstrap_and_idempotency(vault, monkeypatch):
    (vault / "templates" / "weekly.md").write_text(
        "---\n"
        "type: recurring-template\n"
        "id: weekly-review\n"
        "title: Weekly Review\n"
        "recurrence_anchor_mode: relative\n"
        "recurrence_interval: 7d\n"
        "target_folder: tasks\n"
        "---\n"
        "Weekly.\n",
        encoding="utf-8",
    )
    first = json.loads(
        recurring.recurring_materialize(template_id="weekly-review", as_of="2026-08-01")
    )
    assert len(first["created"]) == 1, first
    assert first["created"][0]["period"] == "2026-08-01"

    # Second run: no done instance, last_run now set -> next trigger is in the
    # future, so nothing new is created.
    second = json.loads(
        recurring.recurring_materialize(template_id="weekly-review", as_of="2026-08-01")
    )
    assert second["created"] == [], second


def test_disabled_returns_capability_error(vault, monkeypatch):
    monkeypatch.setattr(_config, "VAULT_RECURRING_ENABLED", False)
    res = json.loads(recurring.recurring_materialize(as_of="2026-08-01"))
    assert res["error_code"] == "recurring_disabled"


def test_unset_folder_returns_capability_error(vault, monkeypatch):
    monkeypatch.setattr(_config, "VAULT_RECURRING_TEMPLATES_FOLDER", "")
    res = json.loads(recurring.recurring_materialize(as_of="2026-08-01"))
    assert res["error_code"] == "recurring_folder_unset"


# --------------------------------------------------------------------------
# Instances are schema-complete tasks (title / status / updated / body)
# --------------------------------------------------------------------------


def _instance(vault, rel):
    import frontmatter

    post = frontmatter.loads((vault / rel).read_text(encoding="utf-8"))
    return post.metadata, post.content


def _absolute_template(vault, name, template_id, extra_fm="", body="## Next Action (Template)\nDo it.\n"):
    (vault / "templates" / name).write_text(
        "---\n"
        "type: recurring-template\n"
        f"id: {template_id}\n"
        "title: Some Recurring Thing\n"
        "recurrence_anchor_mode: absolute\n"
        "recurrence_anchor: fixed-07-31\n"
        "created: 2026-01-01\n"
        "target_folder: tasks\n"
        + extra_fm
        + "---\n"
        + body,
        encoding="utf-8",
    )


def test_instance_carries_title_status_updated_and_body(vault):
    res = json.loads(recurring.recurring_materialize(as_of="2026-08-01"))
    assert res["errors"] == [], res
    fm, body = _instance(vault, res["created"][0]["path"])
    assert fm["title"] == "VAT Return"
    assert fm["status"] == "next"
    assert fm["updated"] == "2026-08-01"
    # body opens with the H1 title, per the Tasks-Schema v0.8 body convention
    assert body.startswith("# VAT Return\n")
    assert "## Next Action" in body
    assert "Prepare and submit the VAT return." in body
    assert "## Verlauf" in body
    assert "## Bezug" in body
    assert "[[vat]]" in body


def test_frontmatter_to_inherit_overrides_status(vault):
    _absolute_template(
        vault, "wv.md", "wv-tpl", extra_fm="frontmatter_to_inherit:\n  status: wv\n"
    )
    res = json.loads(recurring.recurring_materialize(template_id="wv-tpl", as_of="2026-08-01"))
    fm, _ = _instance(vault, res["created"][0]["path"])
    assert fm["status"] == "wv"


def test_body_action_overrides_next_action_section(vault):
    _absolute_template(
        vault,
        "ba.md",
        "ba-tpl",
        extra_fm="body_action: Do exactly this.\n",
        body="## Next Action (Template)\nShould NOT appear.\n",
    )
    res = json.loads(recurring.recurring_materialize(template_id="ba-tpl", as_of="2026-08-01"))
    _, body = _instance(vault, res["created"][0]["path"])
    assert "Do exactly this." in body
    assert "Should NOT appear" not in body


def test_missing_next_action_section_uses_placeholder_and_warns(vault):
    _absolute_template(vault, "nosec.md", "nosec-tpl", body="Just prose, no heading.\n")
    res = json.loads(recurring.recurring_materialize(template_id="nosec-tpl", as_of="2026-08-01"))
    fm, body = _instance(vault, res["created"][0]["path"])
    assert "## Next Action" in body
    assert "Some Recurring Thing" in body  # placeholder = title
    assert any("placeholder" in w.get("warning", "") for w in res["warnings"])


def test_template_without_title_errors_and_writes_nothing(vault):
    (vault / "templates" / "notitle.md").write_text(
        "---\n"
        "type: recurring-template\n"
        "id: notitle-tpl\n"
        "recurrence_anchor_mode: absolute\n"
        "recurrence_anchor: fixed-07-31\n"
        "created: 2026-01-01\n"
        "target_folder: tasks\n"
        "---\n"
        "## Next Action (Template)\nX.\n",
        encoding="utf-8",
    )
    res = json.loads(recurring.recurring_materialize(template_id="notitle-tpl", as_of="2026-08-01"))
    assert res["created"] == [], res
    assert any("title" in e.get("error", "") for e in res["errors"]), res
    assert not (vault / "tasks" / "recurring-notitle-tpl-fixed-07-31-2026.md").exists()


def test_dry_run_returns_planned_frontmatter(vault):
    res = json.loads(recurring.recurring_materialize(dry_run=True, as_of="2026-08-01"))
    entry = res["created"][0]
    assert entry["dry_run"] is True
    planned = entry["planned_frontmatter"]
    assert planned["title"] == "VAT Return"
    assert planned["status"] == "next"
    assert planned["updated"] == "2026-08-01"
    assert list((vault / "tasks").glob("*.md")) == []


# --------------------------------------------------------------------------
# Run observability (alert task + run report)
# --------------------------------------------------------------------------


def _titleless_template(vault, name, template_id):
    (vault / "templates" / name).write_text(
        "---\n"
        "type: recurring-template\n"
        f"id: {template_id}\n"
        "recurrence_anchor_mode: absolute\n"
        "recurrence_anchor: fixed-07-31\n"
        "created: 2026-01-01\n"
        "target_folder: tasks\n"
        "---\n"
        "## Next Action (Template)\nX.\n",
        encoding="utf-8",
    )


def test_report_note_written_every_run(vault, monkeypatch):
    monkeypatch.setattr(_config, "VAULT_RECURRING_REPORT_PATH", "tasks/_recurring-report.md")
    recurring.recurring_materialize(as_of="2026-08-01")
    report = vault / "tasks" / "_recurring-report.md"
    assert report.is_file()
    raw = report.read_text(encoding="utf-8")
    assert "type: recurring-run-report" in raw
    assert "last_run:" in raw


def test_alert_written_on_error_and_self_clears(vault, monkeypatch):
    monkeypatch.setattr(_config, "VAULT_RECURRING_ALERT_PATH", "tasks/_recurring-alert.md")
    _titleless_template(vault, "broken.md", "broken-tpl")
    res = json.loads(recurring.recurring_materialize(template_id="broken-tpl", as_of="2026-08-01"))
    assert res["errors"], res
    alert = vault / "tasks" / "_recurring-alert.md"
    assert alert.is_file()
    raw = alert.read_text(encoding="utf-8")
    assert "status: next" in raw
    assert "source: recurring-materialize" in raw
    assert "broken-tpl" in raw

    # Give it a title -> clean run -> alert self-clears.
    (vault / "templates" / "broken.md").write_text(
        "---\ntype: recurring-template\nid: broken-tpl\ntitle: Now Fixed\n"
        "recurrence_anchor_mode: absolute\nrecurrence_anchor: fixed-07-31\n"
        "created: 2026-01-01\ntarget_folder: tasks\n---\n## Next Action (Template)\nX.\n",
        encoding="utf-8",
    )
    res2 = json.loads(recurring.recurring_materialize(template_id="broken-tpl", as_of="2026-08-01"))
    assert res2["errors"] == [], res2
    assert not alert.exists()


def test_dry_run_writes_no_alert_or_report(vault, monkeypatch):
    monkeypatch.setattr(_config, "VAULT_RECURRING_ALERT_PATH", "tasks/_a.md")
    monkeypatch.setattr(_config, "VAULT_RECURRING_REPORT_PATH", "tasks/_r.md")
    _titleless_template(vault, "brk.md", "brk")
    recurring.recurring_materialize(dry_run=True, template_id="brk", as_of="2026-08-01")
    assert not (vault / "tasks" / "_a.md").exists()
    assert not (vault / "tasks" / "_r.md").exists()


def test_clear_alert_never_deletes_a_foreign_file(vault, monkeypatch):
    monkeypatch.setattr(_config, "VAULT_RECURRING_ALERT_PATH", "tasks/_recurring-alert.md")
    foreign = vault / "tasks" / "_recurring-alert.md"
    foreign.write_text("---\ntitle: Mine\n---\nkeep me\n", encoding="utf-8")
    res = json.loads(recurring.recurring_materialize(template_id="vat-return", as_of="2026-08-01"))
    assert res["errors"] == []
    assert foreign.exists()
    assert "keep me" in foreign.read_text(encoding="utf-8")


def test_multiyear_cadence_biennial(vault):
    (vault / "templates" / "mm.md").write_text(
        "---\n"
        "type: recurring-template\n"
        "id: mm\n"
        "title: Biennial\n"
        "recurrence_anchor_mode: absolute\n"
        "recurrence_anchor: fixed-04-15\n"
        "recurrence_year_cycle: 2\n"
        "recurrence_year_base: 2027\n"
        "created: 2026-01-01\n"
        "target_folder: tasks\n"
        "---\n"
        "## Next Action (Template)\nHautcheck.\n",
        encoding="utf-8",
    )
    # 2026 off-year, 2027 on, 2028 off, 2029 on
    assert json.loads(recurring.recurring_materialize(template_id="mm", as_of="2026-05-01"))["created"] == []
    r27 = json.loads(recurring.recurring_materialize(template_id="mm", as_of="2027-05-01"))
    assert len(r27["created"]) == 1
    assert "2027" in r27["created"][0]["period"]
    assert json.loads(recurring.recurring_materialize(template_id="mm", as_of="2028-05-01"))["created"] == []
    r29 = json.loads(recurring.recurring_materialize(template_id="mm", as_of="2029-05-01"))
    assert len(r29["created"]) == 1
    assert "2029" in r29["created"][0]["period"]


def test_a_run_changes_only_last_run_in_the_template(vault):
    """The template is the user's file: it used to come back sorted, without comments and
    with `12:30` turned into 750."""
    template = vault / "templates" / "weekly.md"
    head = (
        "---\n"
        "type: recurring-template\n"
        "id: weekly-review\n"
        "title: Weekly Review # bleibt\n"
        "recurrence_anchor_mode: relative\n"
        "recurrence_interval: 7d\n"
        "zeit: 12:30\n"
        "target_folder: tasks\n"
    )
    template.write_text(head + "---\n\n    Weekly.\n\n", encoding="utf-8")

    result = json.loads(recurring.recurring_materialize(template_id="weekly-review", as_of="2026-08-01"))

    assert len(result["created"]) == 1 and result["errors"] == [], result
    assert template.read_text(encoding="utf-8") == head + "last_run: '2026-08-01'\n---\n\n    Weekly.\n\n"
    created = (vault / result["created"][0]["path"]).read_text(encoding="utf-8")
    assert created.splitlines()[1].startswith("id: "), "identity first, not sorted by name"


RELATIVE = (
    "---\ntype: recurring-template\nid: bett\ntitle: Bettwäsche\nrecurrence_anchor_mode: relative\n"
    "recurrence_interval: 28d\nlast_run: {last_run}\ntarget_folder: tasks\n---\n"
)


def _put_instance(path, period, status, closed=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"---\nrecurrence_template: bett\nrecurrence_period: {period}\nstatus: {status}\n{closed}---\n", encoding="utf-8")


def test_a_closed_instance_counts_wherever_it_was_archived(vault):
    """Closing a task moves it out of the target folder. Looking only there, the run took
    last_run for the last completion and created a second task beside the open one."""
    (vault / "templates" / "bett.md").write_text(RELATIVE.format(last_run="2026-10-03"), encoding="utf-8")
    _put_instance(vault / "archiv/_done/2026-09/a.md", "2026-07-26", "done", "closed: 2026-09-05\n")
    _put_instance(vault / "tasks/offen.md", "2026-10-03", "next")

    result = json.loads(recurring.recurring_materialize(template_id="bett", as_of="2026-12-31"))

    assert result["created"] == [], result
    assert result["skipped"] == [{"template_id": "bett", "period": "2026-10-03", "reason": "already_exists",
                                  "existing_path": "tasks/offen.md"}]


def test_the_next_relative_period_starts_at_the_archived_completion(vault):
    (vault / "templates" / "bett.md").write_text(RELATIVE.format(last_run="2026-09-13"), encoding="utf-8")
    _put_instance(vault / "archiv/_done/a.md", "2026-09-13", "done", "closed: 2026-09-20\n")

    result = json.loads(recurring.recurring_materialize(template_id="bett", as_of="2026-12-31"))

    assert [item["period"] for item in result["created"]] == ["2026-10-18"], result


def test_the_trash_does_not_count(vault):
    (vault / "templates" / "bett.md").write_text(RELATIVE.format(last_run="2026-09-13"), encoding="utf-8")
    _put_instance(vault / ".trash/a.md", "2026-10-11", "done", "closed: 2026-12-01\n")

    result = json.loads(recurring.recurring_materialize(template_id="bett", as_of="2026-12-31"))

    assert [item["period"] for item in result["created"]] == ["2026-10-11"], result
