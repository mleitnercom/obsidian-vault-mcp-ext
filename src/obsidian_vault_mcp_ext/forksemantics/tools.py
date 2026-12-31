"""vault_search_frontmatter, vault_append and vault_batch_frontmatter_update as in the fork.

The host has tools of the same names. Clients written against the fork call them with
arguments the host does not know, and an unknown argument is dropped without an error:

- ``vault_search_frontmatter``: ``filters``, ``offset`` and ``fields`` disappear, so a search
  for "waiting, scope pbs" returns notes of every scope and the second page is the first one
  again. Seven of the eleven match types are refused.
- ``vault_append``: the host puts a blank line before the text and creates a missing file.
  A CSV gets empty rows, and a mistyped path becomes a new file instead of an error.
- ``vault_batch_frontmatter_update``: the host rewrites the whole note, so setting one field
  sorts the others, drops comments and can change values; see ``_frontmatter.py``. Upstream
  PR #130 proposes the same fix. Once the host has it, only ``unchanged`` is left here.

Reading, writing, the audit record and the write event stay the host's.
"""

import logging
from pathlib import Path

from obsidian_vault_mcp.serialization import dumps
from obsidian_vault_mcp.vault import read_file, write_file_atomic
from obsidian_vault_mcp.write_events import fire_write

from .._frontmatter import set_fields
from . import _config as config
from .matching import matches

logger = logging.getLogger(__name__)


def _index():
    # Imported on call: the server module imports half the host, and tests swap the index.
    from obsidian_vault_mcp.server import frontmatter_index

    return frontmatter_index


def vault_search_frontmatter(
    field: str,
    value="",
    match_type: str = "exact",
    filters: list[dict] | None = None,
    path_prefix: str | None = None,
    max_results: int = 20,
    offset: int = 0,
    fields: list[str] | None = None,
) -> str:
    """One page of the notes whose frontmatter meets every condition."""
    try:
        conditions = [{"field": field, "value": value, "match_type": match_type}, *(filters or [])]
        found = []
        # Every match type needs the field to be there, so "exists" is a complete first cut
        # and the only question the host's index has to answer.
        for item in _index().search_by_field(field, "", "exists"):
            path = Path(item["path"]).as_posix()
            if path_prefix and not path.startswith(path_prefix):
                continue
            if all(matches(item["frontmatter"], c["field"], c["match_type"], c["value"]) for c in conditions):
                found.append((path, item["frontmatter"]))
        return _page(found, max_results, offset, fields)
    except Exception as exc:  # noqa: BLE001 - the tool answers, it does not raise
        logger.error("vault_search_frontmatter error: %s", exc)
        return dumps({"error": str(exc)})


def _page(found: list[tuple[str, dict]], max_results: int, offset: int, fields: list[str] | None) -> str:
    # An empty list means "no projection": empty frontmatter would look like lost data.
    projection = [key for key in fields if key] if fields else None
    total = len(found)

    def envelope(results: list, by_size: bool) -> dict:
        end = offset + len(results)
        return {
            "results": results,
            "total": len(results),
            "returned": len(results),
            "total_matches": total,
            "offset": offset,
            "max_results": max_results,
            "next_offset": end if end < total else None,
            "truncated": end < total,
            "truncated_by_response_size": by_size,
        }

    overhead = len(dumps(envelope([], True)).encode("utf-8")) + 40  # the counters grow by a few digits
    results: list[dict] = []
    size, by_size = overhead, False
    for path, frontmatter in found[offset : offset + max_results]:
        title = frontmatter.get("title", Path(path).stem)
        if projection:
            frontmatter = {key: frontmatter[key] for key in projection if key in frontmatter}
        entry = {"path": path, "frontmatter": frontmatter, "title": title}
        size += len(dumps(entry).encode("utf-8")) + 1
        if results and size > config.MAX_FRONTMATTER_RESPONSE_BYTES:
            by_size = True
            break
        results.append(entry)
    return dumps(envelope(results, by_size))


def vault_append(path: str, content: str, create_if_missing: bool = False) -> str:
    """Append content on a new line, adding nothing else."""
    try:
        created = False
        try:
            existing, _ = read_file(path)
        except FileNotFoundError:
            if not create_if_missing:
                return dumps({"error": f"File not found: {path}", "path": path})
            existing, created = "", True
        if existing and content and not existing.endswith("\n"):
            content = "\n" + content
        _, size = write_file_atomic(path, existing + content, create_dirs=create_if_missing)
        fire_write("created" if created else "updated", [path])
        return dumps({"path": path, "appended": True, "created": created, "size": size})
    except ValueError as exc:
        return dumps({"error": str(exc), "path": path})
    except Exception as exc:  # noqa: BLE001
        logger.error("vault_append error for %s: %s", path, exc)
        return dumps({"error": str(exc), "path": path})


def vault_batch_frontmatter_update(updates: list[dict]) -> str:
    """Set frontmatter fields on several notes; each one succeeds or fails on its own."""
    results = []
    for update in updates:
        path = update["path"]
        try:
            content, _ = read_file(path)
            changed = set_fields(content, update["fields"])
            if changed is None:
                results.append({"path": path, "updated": False, "unchanged": True})
                continue
            write_file_atomic(path, changed, create_dirs=False)
            results.append({"path": path, "updated": True})
        except FileNotFoundError:
            results.append({"path": path, "updated": False, "error": "File not found"})
        except Exception as exc:  # noqa: BLE001 - one bad note must not stop the others
            results.append({"path": path, "updated": False, "error": str(exc)})
    written = [result["path"] for result in results if result["updated"]]
    if written:
        fire_write("updated", written)
    return dumps({"results": results})
