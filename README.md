# obsidian-vault-mcp-ext

Personal and optional-dependency extensions for
[`jimprosser/obsidian-web-mcp`](https://github.com/jimprosser/obsidian-web-mcp), loaded
through its `serve(extensions=...)` seam (#57) **without forking the host**.

Each feature is its own `Extension` subclass so an operator loads only what they want and
installs only the dependencies that feature needs (heavy embedding deps are an optional
extra, lazy-imported). Compose them at your own entry point:

```python
from obsidian_vault_mcp.server import serve
from obsidian_vault_mcp_ext import TemplatesExtension

serve([TemplatesExtension()])
```

## Installation

The host server ([`jimprosser/obsidian-web-mcp`](https://github.com/jimprosser/obsidian-web-mcp))
provides the `serve(extensions=...)` seam this package plugs into. Neither package is on PyPI
yet, so install both from git — **the host first** (its dependency must already be present when
pip resolves this package):

```bash
# 1. Host server, v0.4.0 or later (the public audit API for extensions, #93):
pip install "obsidian-web-mcp @ git+https://github.com/jimprosser/obsidian-web-mcp@v0.4.0"
#    Sidecar search (#96) and binary types decided by extension (#95) are on main since
#    2026-10-07 but in no release yet; for them install the host from a main commit instead.

# 2. This package — base (Templates + Recurring + Import + Maintenance, no heavy deps):
pip install "obsidian-vault-mcp-ext @ git+https://github.com/mleitnercom/obsidian-vault-mcp-ext@main"

# ...or with semantic search (also pulls faiss-cpu / fastembed / numpy<2 / rank-bm25):
pip install "obsidian-vault-mcp-ext[semantic] @ git+https://github.com/mleitnercom/obsidian-vault-mcp-ext@main"
```

Python 3.12+. The `[semantic]` extra needs a Python with faiss/numpy<2 wheels (3.12 or 3.13).
Requires host `0.4.0` or later. Verified on Python 3.12 against host `0.4.0`, with and
without the `[semantic]` extra.

## Running

First configure the **host** per its README (at least `VAULT_PATH` and `VAULT_MCP_TOKEN`, plus
its OAuth settings for remote use), then set the extension knobs you need
(see [Configuration](#configuration)). Then start the server with the extensions loaded.

Bundled entry point — serves all three (semantic fails soft without its extra):

```bash
vault-mcp-ext
```

To load only a subset, use your own one-line entry point:

```python
# run_vault.py
from obsidian_vault_mcp.server import serve
from obsidian_vault_mcp_ext import TemplatesExtension, RecurringExtension

serve([TemplatesExtension(), RecurringExtension()])   # e.g. without semantic
```
```bash
python run_vault.py
```

## Extensions

All eleven are shipped and tested (the semantic full reindex + search round trip is
verified on Python 3.12 with the `[semantic]` extra installed).

- **TemplatesExtension** — `{{token}}` rendering (not full Templater; `<% %>` is rejected)
  and Dataview `TABLE` DQL via the Obsidian Local REST API. Tools: `vault_template_list`,
  `vault_template_render`, `vault_template_apply`, `vault_dataview_query`. Fail-soft: the
  Dataview tool returns a capability error when `VAULT_OBSIDIAN_REST_URL` is unset; the
  template tools work from vault files regardless. No optional extra. See
  [docs/templates.md](docs/templates.md).

- **SemanticExtension** — hybrid embedding + BM25 search (`vault_semantic_search`,
  `vault_reindex`) with a persistent FAISS cache. Heavy deps (`faiss-cpu`, `fastembed`,
  `numpy`, `rank-bm25`) are an optional extra and lazy-imported, so the package loads
  without them and the search tools fail soft until
  `pip install obsidian-vault-mcp-ext[semantic]`. Reindexed by a command
  from a timer; reindexing inside the server is opt-in. See [docs/semantic.md](docs/semantic.md).

- **RecurringExtension** — materializes `recurring-template` notes into concrete task
  instances (`recurring_materialize`); strictly idempotent via an on-disk scan of the
  instance folder. The deepest of the three (the Task-OS engine: calendar anchors, relative
  intervals, bootstrap and catch-up semantics). No extra dependencies. See
  [docs/recurring.md](docs/recurring.md).

- **ImportExtension** — bring binary files into the vault by URL (`vault_import_url`) or from a
  local allowlisted path (`vault_import_file`). URL import is **SSRF-hardened**: it resolves the
  host once and pins the connection to the validated IP (no DNS-rebinding window), re-validates
  every redirect hop, denies non-public targets by default, restricts ports, and caps size.
  Secure-by-default: URL import is off until `VAULT_IMPORT_URL_ENABLED`, file import off until
  `VAULT_IMPORT_FILE_ALLOWED_ROOTS`. No extra dependencies (stdlib only). See
  [docs/import.md](docs/import.md).

- **MaintenanceExtension** — vault housekeeping: detect markdown files that are not valid
  UTF-8 (`vault_scan_encoding`), repair them by re-decoding from a chosen source encoding and
  rewriting atomically (`vault_repair_encoding`), and soft-delete directories into the vault's
  trash folder (`vault_delete_directory`). Vault-confined, skips hidden dirs/symlinks, no extra
  dependencies (stdlib only). See [docs/maintenance.md](docs/maintenance.md).

- **OcrExtension** - OCR text for screenshots and scanned PDFs through the host's own
  `vault_read` / `vault_batch_read`, no new tool. Registers a content extractor with the
  host's `register_content_extractor` seam (jimprosser#63), so it needs a host that has
  that seam; on an older host it logs once and stays off. The host consults extractors only
  from the read tools, so OCR text can never be written back over the original by
  `vault_edit` / `vault_append` / frontmatter updates. External commands run without a
  shell, `{path}` is substituted as a single argument, results are cached by size and
  mtime. Off until `VAULT_OCR_ENABLED`. See [docs/ocr.md](docs/ocr.md).
  OCR text is also persisted next to its source as `<file>.ocr.txt`, in the fork's exact
  format, so it survives a restart and fork-era sidecars are reused without re-running
  OCR. The OCR command runs with a scrubbed environment: no server token or secrets.
  With OCR and sidecars on, the extension registers `*.ocr.txt` with the host's
  `register_search_pattern` (jimprosser#96, on upstream main since 2026-10-07, not yet in a
  release), so a plain `vault_search` finds sidecar text; name matches stay on notes. On a
  host without that seam it logs once, and sidecars are found with `file_pattern="*.ocr.txt"`.
  With `VAULT_OCR_PDF_PARTIAL` on, a mixed PDF (a scan with an e-signature trail, say)
  gets its pages without text OCR'd and merged in by page label; see the OCR table.

- **PdfTextExtension** - the text layer of a PDF through `vault_read`, with pypdf (optional
  `[pdf]` extra). The host reads no PDF on its own. Declines scans (so OCR gets them next),
  PDFs that need a password (an owner-only password is fine) and damaged files. Load it
  before `OcrExtension`: extractors are consulted in registration order.

- **CompatExtension** - the fork's tool names for clients and skills written against it:
  `vault_str_replace`, `vault_patch`, `vault_batch_replace` (all through the host's
  `vault_edit`, so every upstream protection applies) and `vault_tree`. Same result fields
  as the fork.

- **ForkSemanticsExtension** - replaces three host tools with the fork's version of the same
  name, because a call written for the fork is answered differently by the host without an
  error. `vault_search_frontmatter` gets `filters`, `offset`, `fields`, `total_matches` and the
  match types `lte`, `gte`, `lt`, `gt`, `in`, `list_contains`, `list_any`, `list_all` (the host
  drops the unknown arguments, so a filtered search returns unfiltered notes). `vault_append`
  adds the text on a new line and nothing else, and creates a missing file only with
  `create_if_missing` (the host inserts a blank line, which breaks a CSV, and always creates).
  The host's `separator` and `create_dirs` arguments are gone while it is loaded.
  `vault_batch_frontmatter_update` sets the given fields and keeps the other fields, comments,
  key order and the body; the host rewrites the note, which sorts the fields, drops comments
  and turns values such as `12:30` or `01234` into numbers (upstream PR #130 proposes a fix).
  A note that already has the values is not written and comes back with `unchanged`.

- **FreshIndexExtension** - a note is findable with `vault_search_frontmatter` as soon as the
  tool that wrote it returns, instead of about five seconds later. It listens to the host's
  write events and re-reads the files they name, folders included. No tool, no setting. The
  host has no public method for this, so it uses private members of `FrontmatterIndex` and
  stops the start with a clear message on a host that no longer has them.

- **CreateNoteExtension** - `vault_create_note`: add a Markdown note, never replace one,
  also under concurrent calls. Works unconfigured, as in the fork since v0.15.0; the
  `VAULT_CREATE_NOTE_*` variables optionally narrow it.

### Audit and write events

Every extension tool is declared to the host's audit log with
`register_audit_operation` (host 0.4.0, #93), as a `read` or a `mutation` according to its
`readOnlyHint`, so the host applies its own rules:

- Writes get one record per file with before/after size and checksum whenever
  `VAULT_AUDIT_LOG_PATH` is set, plus a write event (`created`, `updated` or `deleted`) for
  every listener registered with `register_write_listener`. That covers template apply,
  recurring instances with their alert and report notes, URL and file import, encoding
  repair, directory soft-delete, the compat edit tools, created notes and OCR sidecars
  (operation `ocr_sidecar`).
- Read tools (`vault_tree`, `vault_scan_encoding`, `vault_semantic_search`, the template
  and Dataview reads) go through the host's `run_audited` and are recorded only with
  `VAULT_AUDIT_LOG_INCLUDE_READS` on, exactly like `vault_read`.

The operation name in the audit record is the tool's name. Auditing uses only public host API.

### Hardlinks

Every extension that reads or enumerates vault files skips files with more than one hard
link (`st_nlink > 1`): semantic indexing, the encoding scan and repair, template listing and
rendering, and recurring template enumeration. A hardlink to a file outside the vault is a
real directory entry, so containment checks cannot see it. Upstream #79 guards the host's
own read paths; the extensions read files directly or walk the tree themselves, which that
guard does not reach, and on a host older than #79 there is no host guard at all. Tested
against both host states. Legitimate in-vault hardlinks are unsupported as a consequence.

### Command line

- `vault-mcp-ext` - the server with all eleven extensions.
- `vault-mcp-ext-semantic reindex --mode full|incremental`, `status` and `verify` - the
  nightly semantic rebuild for a systemd timer, and an integrity check of its result; exits
  non-zero when the rebuild or the check failed.
- `vault-mcp-ext-recurring run` - one recurring materialization, as an alternative to the
  in-process scheduler (`VAULT_RECURRING_INTERVAL`).

## Configuration

Every knob is an environment variable, namespaced per extension and read at import time.
Booleans accept `1/true/yes/on`. `VAULT_PATH` comes from the host server config.

### OAuth

| Variable | Default | Meaning |
|---|---|---|
| `VAULT_OAUTH_ACCESS_TOKEN_TTL_SECONDS` | _(empty)_ | Lifetime of the access tokens the host issues, `3600` to `31536000` (one year). Empty keeps the host's 24 hours. An invalid value stops the start. |

The host ends an access token after 24 hours and expects the client to use its refresh token.
claude.ai does not do that reliably
([228](https://github.com/anthropics/claude-ai-mcp/issues/228),
[1194](https://github.com/anthropics/claude-ai-mcp/issues/1194)), so a connector has to be signed
in again every day. A longer lifetime avoids that. The price is that a leaked token stays valid
as long, until its client is revoked (`vault-mcp-oauth clients revoke <client-id>`). The value
applies to tokens issued from then on, for every client and grant type. The bundled entry point
applies it; your own entry point calls `apply_access_token_ttl()` from
`obsidian_vault_mcp_ext.token_lifetime` before `serve()`.

### Templates

| Variable | Default | Meaning |
|---|---|---|
| `VAULT_TEMPLATER_FOLDER` | _(empty)_ | Vault-relative folder holding templates. |
| `VAULT_DATAVIEW_TIMEOUT` | `15` | Default timeout (s) for `vault_dataview_query`. |
| `VAULT_OBSIDIAN_REST_URL` | _(empty)_ | Obsidian Local REST API base URL; Dataview fails soft when unset. |
| `VAULT_OBSIDIAN_REST_API_KEY` | _(empty)_ | Bearer token for the REST API. |
| `VAULT_OBSIDIAN_REST_VERIFY_TLS` | `false` | Verify TLS certs (default suits self-signed local HTTPS). |
| `VAULT_OBSIDIAN_REST_TIMEOUT` | `15` | Default timeout (s) for REST requests. |

### Semantic

| Variable | Default | Meaning |
|---|---|---|
| `VAULT_SEMANTIC_SEARCH_ENABLED` | `false` | Master switch; tools fail soft until set. |
| `VAULT_SEMANTIC_EMBED_BACKEND` | `fastembed` | `auto` \| `fastembed` \| `sentence` (`fastembed` is the supported path). |
| `VAULT_SEMANTIC_EMBED_MODEL` | `BAAI/bge-small-en-v1.5` | Embedding model name. |
| `VAULT_SEMANTIC_BUILD_ON_DEMAND` | `false` | Build a full index on first use when no cache exists. |
| `VAULT_SEMANTIC_AUTO_REINDEX` | `false` | Reindex changed notes from inside the server. |
| `VAULT_SEMANTIC_ALLOW_MCP_REINDEX` | `false` | Allow the `vault_reindex` tool (incremental). |
| `VAULT_SEMANTIC_ALLOW_MCP_FULL_REINDEX` | `false` | In addition, allow `vault_reindex(full=true)`. |
| `VAULT_SEMANTIC_CHUNK_SIZE` | `900` | Target characters per chunk. |
| `VAULT_SEMANTIC_CHUNK_OVERLAP` | `150` | Character overlap between chunks. |
| `VAULT_SEMANTIC_EMBED_BATCH_SIZE` | `64` | Chunks embedded per batch. |
| `VAULT_SEMANTIC_MAX_RESULTS` | `20` | Hard cap on results (clamps a call's `max_results`). |
| `VAULT_SEMANTIC_UPDATE_DEBOUNCE_SECONDS` | `4` | Debounce for change-listener incremental updates. |
| `VAULT_SEMANTIC_CACHE_PATH` | `<VAULT_PATH>/.obsidian-vault-mcp` | Explicit cache directory override. |

### Recurring

| Variable | Default | Meaning |
|---|---|---|
| `VAULT_RECURRING_ENABLED` | `true` | Master switch; tool returns `recurring_disabled` when false. |
| `VAULT_RECURRING_TEMPLATES_FOLDER` | _(empty)_ | Vault-relative folder of template notes. Required. |
| `VAULT_RECURRING_DONE_STATUS` | `done` | `status` value marking an instance completed (relative mode). |
| `VAULT_RECURRING_CATCHUP_MODE` | `next` | `next` (most recent pending period) or `all` (one per missed period). |
| `VAULT_RECURRING_INTERVAL` | `0` | Seconds between runs of the in-process scheduler (first run after one interval). `0` means no scheduler; use the CLI. |

### Import

| Variable | Default | Meaning |
|---|---|---|
| `VAULT_IMPORT_URL_ENABLED` | `false` | Master switch for `vault_import_url`; fails soft until set. |
| `VAULT_IMPORT_URL_ALLOW_PRIVATE` | `false` | Allow non-public (private/loopback/link-local) URL targets. Opt-in only. |
| `VAULT_IMPORT_URL_TIMEOUT` | `30` | Per-connection timeout (s). |
| `VAULT_IMPORT_URL_MAX_REDIRECTS` | `5` | Max redirect hops; each hop is re-validated and re-pinned. |
| `VAULT_IMPORT_URL_ALLOWED_PORTS` | `80,443` | Comma-separated allowed ports for URL targets. |
| `VAULT_IMPORT_MAX_BYTES` | `10485760` | Hard size cap (bytes) for URL and file import. |
| `VAULT_IMPORT_ALLOWED_MEDIA_TYPES_JSON` | _(the host's list)_ | JSON `{media_type: [".ext"]}` used for imports instead of the host's binary allowlist (images, PDF and `VAULT_EXTRA_BINARY_MEDIA_TYPES_JSON`). |
| `VAULT_IMPORT_FILE_ALLOWED_ROOTS` | _(empty)_ | OS-pathsep list of roots `vault_import_file` may read from. Empty disables it. |

### OCR

| Variable | Default | Meaning |
|---|---|---|
| `VAULT_OCR_ENABLED` | `false` | Master switch; nothing is registered until set. |
| `VAULT_OCR_IMAGE_EXTENSIONS` | `.png,.jpg,.jpeg,.webp,.tif,.tiff` | Suffixes sent to the image command. |
| `VAULT_OCR_IMAGE_CMD` | `tesseract {path} - -l eng` | Image OCR command; must print text to stdout. |
| `VAULT_OCR_PDF_CMD` | _(empty)_ | PDF OCR command (renders pages first, e.g. the pdftoppm + tesseract wrapper in [docs/deploy/pdf-ocr-wrapper.sh](docs/deploy/pdf-ocr-wrapper.sh)). Empty disables PDFs. |
| `VAULT_OCR_PDF_PARTIAL` | `false` | Mixed PDFs: OCR only the pages without a text layer, named in `VAULT_PDF_OCR_PAGES`. The command labels each page with a form feed and `PAGE <n>` (or `PAGE <n> FAILED`); output that breaks the labels is ignored and the text layer served. The wrapper above does this. |
| `VAULT_OCR_TIMEOUT` | `120` | Seconds before a command is killed and the read declines. |
| `VAULT_OCR_MAX_FILE_BYTES` | `52428800` | Larger files are not OCR'd. |
| `VAULT_OCR_CACHE_ENTRIES` | `256` | In-memory results keyed by path, size and mtime; `0` disables. |
| `VAULT_OCR_SIDECAR_ENABLED` | `true` | Persist OCR text as `<file>.ocr.txt` and reuse it. |
| `VAULT_OCR_SIDECAR_SUFFIX` | `.ocr.txt` | Sidecar suffix; keep the default to reuse fork-era sidecars. |

### Fork semantics

| Variable | Default | Meaning |
|---|---|---|
| `VAULT_MAX_FRONTMATTER_SEARCH_RESULTS` | `500` | Largest `max_results` a `vault_search_frontmatter` call may ask for. |
| `VAULT_MAX_FRONTMATTER_RESPONSE_BYTES` | `200000` | A page ends early beyond this size and says so (`truncated_by_response_size`, `next_offset`). |

### Create note

| Variable | Default | Meaning |
|---|---|---|
| `VAULT_CREATE_NOTE_PATH_PATTERN` | _(empty)_ | Regex the vault-relative path must fully match. Empty: any `.md` path. |
| `VAULT_CREATE_NOTE_REQUIRED_FRONTMATTER` | _(empty)_ | JSON `{field: regex or true}`. |
| `VAULT_CREATE_NOTE_ALLOWED_FRONTMATTER` | _(empty)_ | Comma-separated field allowlist; empty allows any. |
| `VAULT_CREATE_NOTE_ID_FIELD` | _(empty)_ | Field whose value must equal the filename stem. |
| `VAULT_CREATE_NOTE_REQUIRE_BODY_SECTION` | _(empty)_ | Literal text the body must contain. |
| `VAULT_CREATE_NOTE_MAX_BYTES` | `0` | Per-note size limit; `0` means the host's `MAX_CONTENT_SIZE`. |

### Maintenance

| Variable | Default | Meaning |
|---|---|---|
| `VAULT_MAINTENANCE_SCAN_MAX_RESULTS` | `100` | Default cap on issues returned by `vault_scan_encoding`. |
| `VAULT_MAINTENANCE_REPAIR_MAX_FILES` | `50` | Default cap on files touched by one `vault_repair_encoding` call. |
| `VAULT_MAINTENANCE_REPAIR_SOURCE_ENCODING` | `cp1252` | Default source encoding assumed when repairing. |
| `VAULT_MAINTENANCE_TRASH_DIR` | `.trash` | Vault-root folder soft-deleted directories are moved into. |

## Development

```
pip install -e ../obsidian-web-mcp   # the host (provides the seam)
pip install -e .[dev] --no-deps
pytest
```
