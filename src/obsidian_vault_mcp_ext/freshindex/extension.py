"""FreshIndexExtension: a note is findable by its frontmatter as soon as it is written.

The host updates its frontmatter index from file system events, five seconds after the last
one. A client that creates a note and then searches for it by a frontmatter field finds
nothing in that time, and one that searches first to avoid a duplicate creates it twice.

Every tool that changes a note announces it with the host's write event, before it returns.
This extension listens and re-reads exactly the files named. The host's own watcher keeps
running: it covers changes from outside the server and corrects anything missed here.

The index has no public method to refresh one path, so this uses four private members of
FrontmatterIndex. They are checked at start. A host without them stops the start, because a
server that quietly went back to the delay would only show it as an occasional duplicate.
"""

import logging
import os
import threading
from pathlib import Path

from obsidian_vault_mcp import config as host_config
from obsidian_vault_mcp.extensions import Extension
from obsidian_vault_mcp.vault import resolve_vault_path
from obsidian_vault_mcp.write_events import register_write_listener

logger = logging.getLogger(__name__)

_NEEDED = ("_index", "_lock", "_is_excluded", "_parse_frontmatter")


class FreshIndexExtension(Extension):
    """Keeps the frontmatter index in step with the server's own writes."""

    def before_indexes_start(self, frontmatter_index) -> None:
        missing = [name for name in _NEEDED if not hasattr(frontmatter_index, name)]
        if missing:
            raise RuntimeError(
                f"FreshIndexExtension does not fit this host: FrontmatterIndex has no {', '.join(missing)}. "
                "Load the server without it, or use a matching version of obsidian-vault-mcp-ext."
            )
        refresher = _Refresher(frontmatter_index)
        register_write_listener(lambda operation, paths: refresher.refresh(paths))


class _Refresher:
    def __init__(self, index) -> None:
        self._index = index
        # Reading a file and storing the result is one step here: of two writes to one note
        # at the same time, the later read has to win.
        self._one_at_a_time = threading.Lock()

    def refresh(self, paths: list[str]) -> None:
        with self._one_at_a_time:
            for path in paths:
                try:
                    self._refresh(path)
                except Exception as exc:  # noqa: BLE001 - the other paths still count
                    logger.warning("Frontmatter index refresh failed for %s: %s", path, exc)

    def _refresh(self, path: str) -> None:
        vault = host_config.VAULT_PATH
        # Index keys are relative to the vault, with links inside it resolved.
        rel = resolve_vault_path(path).relative_to(vault.resolve())
        target = vault / rel
        if target.suffix == ".md" and not target.is_dir():
            self._read(target, rel)
            return
        if target.is_file():
            return  # not a note, so not in the index
        # A folder that was moved or deleted takes its notes with it, and brings them along
        # at its destination.
        inside = str(rel) + os.sep
        with self._index._lock:
            for key in [key for key in self._index._index if key.startswith(inside)]:
                del self._index._index[key]
        if target.is_dir():
            for note in target.rglob("*.md"):
                self._read(note, note.relative_to(vault))

    def _read(self, note: Path, rel: Path) -> None:
        found = None
        if note.exists() and not self._index._is_excluded(note):
            found = self._index._parse_frontmatter(note)
        with self._index._lock:
            if found is None:
                self._index._index.pop(str(rel), None)
            else:
                self._index._index[str(rel)] = found
