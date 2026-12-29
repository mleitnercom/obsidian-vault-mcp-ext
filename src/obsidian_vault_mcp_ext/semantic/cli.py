"""Command line for the nightly semantic rebuild, the extension's counterpart of the fork's
``vault-semantic``.

Production rebuilds the semantic index nightly from a systemd timer
(``vault-semantic reindex --mode full``) and restarts the server afterwards so it loads
the fresh cache. With the index living in this package, the timer needs a command here:

    vault-mcp-ext-semantic reindex --mode full
    vault-mcp-ext-semantic status
    vault-mcp-ext-semantic verify

A reindex writes a new generation of the cache and switches to it only once it is complete
and verified; another writer is waited for up to --lock-timeout seconds. ``verify`` checks
the generation readers use and exits 1 if it fails; it needs none of the [semantic]
dependencies.

It reads the same environment as the server (VAULT_PATH, VAULT_SEMANTIC_*), prints the
result as JSON on stdout and exits non-zero when the rebuild did not happen, so the timer's
failure shows up in systemd.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys

from . import _config as config
from . import generations


def cli_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vault-mcp-ext-semantic", description="Semantic index maintenance.")
    sub = parser.add_subparsers(dest="command", required=True)
    reindex = sub.add_parser("reindex", help="Rebuild the semantic cache.")
    reindex.add_argument("--mode", choices=("full", "incremental"), default="full")
    reindex.add_argument(
        "--lock-timeout",
        type=float,
        default=3600.0,
        help="Seconds to wait for another index writer before giving up (default 3600).",
    )
    verify = sub.add_parser("verify", help="Verify the generation readers use; exit 1 if it fails.")
    verify.add_argument("--shallow", action="store_true", help="Check structure and sizes only, no checksums.")
    sub.add_parser("status", help="Show the engine status without building anything.")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s", stream=sys.stderr)

    if args.command == "verify":
        facts = generations.check_current(config.SEMANTIC_CACHE_PATH, deep=not args.shallow)
        sys.stdout.write(json.dumps(facts) + "\n")
        return 0 if facts["ok"] else 1

    if not config.SEMANTIC_SEARCH_ENABLED:
        sys.stdout.write(json.dumps({"error": "VAULT_SEMANTIC_SEARCH_ENABLED is off; nothing to do"}) + "\n")
        return 2

    from .engine import SemanticSearchEngine

    # A reindex never answers a query: no FAISS index and no BM25 in memory.
    engine = SemanticSearchEngine(maintenance=args.command == "reindex")
    if args.command == "status":
        status = dict(engine.status)
        status["current_generation"] = generations.read_pointer_or_none(status["cache_path"])
        status["generations"] = generations.list_generations(status["cache_path"])
        sys.stdout.write(json.dumps(status) + "\n")
        return 0

    try:
        result = engine.reindex(full=args.mode == "full", lock_timeout=args.lock_timeout)
    except Exception as exc:  # noqa: BLE001 - reported, and the exit code says it failed
        logging.getLogger(__name__).error("Semantic reindex failed: %s", exc)
        sys.stdout.write(json.dumps({"error": str(exc)}) + "\n")
        return 1
    sys.stdout.write(json.dumps(result) + "\n")
    return 0


def main() -> None:  # console-script entry point
    raise SystemExit(cli_main())


if __name__ == "__main__":  # python -m ... must run, not import and exit 0
    main()
