# Semantic Search

Back to [README](../README.md).

`SemanticExtension` adds hybrid semantic + keyword search over the vault's
markdown notes through the host's extension seam. It exposes two MCP tools:

| Tool | Annotation | Purpose |
|---|---|---|
| `vault_semantic_search` | read-only | Hybrid semantic + BM25 keyword retrieval for a natural-language query. |
| `vault_reindex` | write | Rebuild the search cache (full or incremental) from current vault contents. |

The heavy machinery (FAISS vector index, embeddings, BM25) lives behind an
optional dependency extra and is **lazy-imported**, so the package loads and the
tools register even when the extra is not installed — they just fail soft.

## The `[semantic]` extra

The embedding stack is **not** a hard dependency. Install it explicitly:

```bash
pip install "obsidian-vault-mcp-ext[semantic]"
```

The extra pulls in `faiss-cpu`, `numpy` (pinned `<2.0`), `fastembed` and
`rank-bm25`. None of these are imported at module load — `engine.py` imports them
inside methods only when a search or reindex actually runs. Importing the
extension without the extra is safe (a test asserts that `faiss`, `fastembed`,
`sentence_transformers` and `numpy` stay out of `sys.modules` after import).

Fail-soft behavior without the extra (or before an index is built): both tools
return `{"error": "..."}` rather than crashing. The full reindex + search round
trip is verified by the test suite on Python 3.12 with the extra installed
(`tests/test_semantic_extension.py::test_full_reindex_and_search`, gated to run
only when the deps are present).

> The embedding-backend code in `engine.py` can also fall back to
> `sentence-transformers` and references a `[semantic-sentence]` extra in its
> error messages, but **that extra is not declared in `pyproject.toml`**. The
> shipped, tested path is `fastembed` via `[semantic]`. Treat the
> sentence-transformers backend as undocumented/unsupported unless you add the
> dependency yourself.

## Enabling search

Semantic search is **off by default**. Two things must be true to get results:

1. `VAULT_SEMANTIC_SEARCH_ENABLED=1` (otherwise the tool returns
   "Semantic search is disabled").
2. A built cache on disk — or `VAULT_SEMANTIC_BUILD_ON_DEMAND=1` so the engine
   builds one on first use. Without either, search returns
   "Semantic cache is not initialized ...".

Typical first-time setup:

```bash
export VAULT_SEMANTIC_SEARCH_ENABLED=1
# build the index once
vault-mcp-ext-semantic reindex --mode full
```

## Environment variables

All read at import time from the `VAULT_SEMANTIC_*` namespace.

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `VAULT_SEMANTIC_SEARCH_ENABLED` | bool | `false` | Master switch. Tools fail soft until set. |
| `VAULT_SEMANTIC_EMBED_BACKEND` | `auto` \| `fastembed` \| `sentence` | `fastembed` | Embedding backend selection. `fastembed` is the supported/tested path. |
| `VAULT_SEMANTIC_EMBED_MODEL` | string | `BAAI/bge-small-en-v1.5` | Embedding model name passed to the backend. |
| `VAULT_SEMANTIC_BUILD_ON_DEMAND` | bool | `false` | If true, build a full index on first use when no cache exists. If false, a missing cache stays unavailable until a reindex has run and the server has been restarted. |
| `VAULT_SEMANTIC_AUTO_REINDEX` | bool | `false` | Reindex changed notes from inside the server. Every burst of changes writes and verifies a whole generation. |
| `VAULT_SEMANTIC_ALLOW_MCP_REINDEX` | bool | `false` | Allow the `vault_reindex` tool (incremental). |
| `VAULT_SEMANTIC_ALLOW_MCP_FULL_REINDEX` | bool | `false` | In addition, allow `vault_reindex(full=true)`. |
| `VAULT_SEMANTIC_CHUNK_SIZE` | int | `900` | Target characters per chunk. |
| `VAULT_SEMANTIC_CHUNK_OVERLAP` | int | `150` | Character overlap between adjacent chunks. |
| `VAULT_SEMANTIC_EMBED_BATCH_SIZE` | int | `64` | Chunks embedded per batch during index build. |
| `VAULT_SEMANTIC_MAX_RESULTS` | int | `20` | Hard cap on results; a tool call's `max_results` is clamped to this. |
| `VAULT_SEMANTIC_UPDATE_DEBOUNCE_SECONDS` | int | `4` | Debounce window for incremental updates fed by the host change listener. |
| `VAULT_SEMANTIC_CACHE_PATH` | string | _(derived)_ | Explicit cache directory. When empty, the cache lives at `<VAULT_PATH>/.obsidian-vault-mcp`. |

Boolean parsing accepts `1/true/yes/on`. `VAULT_PATH` and the cache path are
resolved dynamically from the host config (not snapshotted), so a monkeypatched
vault in tests gets an isolated cache under the temp vault.

## Cache location and contents

By default the cache is `<VAULT_PATH>/.obsidian-vault-mcp/`, overridable with
`VAULT_SEMANTIC_CACHE_PATH`. Since 0.8.0 it is written as complete generations:

```
<cache>/
  CURRENT                         id of the generation readers use
  generations/<id>/               generation.json (the seal), faiss.index, chunks.jsonl,
                                  path_index.json, manifest.json
  generations/.staging-<id>/      being written; never read
  .writer.lock                    one writer at a time, across processes
```

- A writer builds the whole generation in a staging directory, writes the seal last, reads
  the result back as a reader would, and only then replaces `CURRENT`. A writer killed at
  any point leaves the previous generation in place; the next writer removes what it left.
  Until 0.7.0 the files were written one after the other under fixed names, and a run
  killed in between left vectors and chunks of different runs.
- The seal records the embedder, dimension, counts, the SHA-256 of every file and of the
  ordered chunk ids. A generation that fails any check is refused; the server then serves
  the previous one and logs why, or switches semantic search off with the reason. It never
  builds an index on its own, unless `VAULT_SEMANTIC_BUILD_ON_DEMAND` is set and there is
  no cache at all.
- Kept: `CURRENT` and its parent. A generation a reader is loading is not removed (the locks
  need `fcntl`, so not on Windows).
- Every readable note is in the manifest, an empty one included, so an unchanged empty note
  is not a change. A note that is not valid UTF-8 is neither indexed nor reported changed.
- `vault-mcp-ext-semantic verify` checks the generation `CURRENT` names (`--shallow`: sizes
  and structure only) and exits 1 if it fails. The host's `/health` has no field for this
  package, so monitoring should use this command.

The format is the one of the fork (`mleitnercom/obsidian-web-mcp`, 0.19.0 and later):
`generations.py` is the same file in both. A cache written by one is served and updated by
the other, without embedding the vault again, as long as the embedding model is the same.

**Upgrading from 0.7 or earlier.** The flat files (`faiss.index`, `chunks.json`,
`manifest.json`, `path_index.json`, `index_meta.json`) are served as they are until the
first `vault-mcp-ext-semantic reindex`, which writes them out as the first generation. A
flat cache has no seal, so before its vectors are served or reused, 32 evenly spread chunks
are embedded again and must match; a cache whose rows are shifted against its chunks fails
that and is rebuilt. The flat files are never changed. Remove them once you no longer need
to go back.

## Indexing model

`vault_reindex(full=True)` walks every `*.md` under `VAULT_PATH`, skipping
non-indexable paths (excluded dirs `.obsidian`, `.trash`, `.git`, `.DS_Store`,
`.obsidian-vault-mcp`, and anything that does not resolve safely inside the vault
via the host's `resolve_vault_path`). Each file is split: frontmatter is parsed
off, the body is divided on top-level `#` headings, and long sections are split
into overlapping character windows (`CHUNK_SIZE` / `CHUNK_OVERLAP`). Each chunk
carries the note title, section heading and tags; the words for BM25 are derived from them.

`vault_reindex(full=False)` does an incremental refresh: it loads the existing
cache, detects changed/new/deleted files by comparing content hashes against the
manifest (or uses an explicit path list), removes stale chunks, re-chunks updated
files, and writes a new generation; vectors of unchanged notes are copied from the previous
one. Without changes it writes nothing. If there is no valid cache, the
`vault-mcp-ext-semantic` command promotes an incremental run to a full rebuild; inside the
server the call returns an error instead.

The normal writer is `vault-mcp-ext-semantic reindex`, run from a timer. It loads neither
the FAISS index nor BM25 and waits up to `--lock-timeout` seconds (default 3600) for
another writer. A running server keeps the generation it has loaded: restart it after the
job.

### Incremental reindex via the host index listener

Off by default; switched on with `VAULT_SEMANTIC_AUTO_REINDEX=1` (until 0.7.0 it was always
on). If the host frontmatter index exposes `add_change_listener`, the extension then
attaches one in `after_indexes_start`. The host calls back with
`(abs_path, exists)`; the extension maps that to a vault-relative path and a
`modify`/`delete` action and queues it on the engine. Queued changes are
**debounced** by `VAULT_SEMANTIC_UPDATE_DEBOUNCE_SECONDS`; when the timer fires
the engine runs an incremental reindex over just the queued paths. The listener
is best-effort: it never loads heavy deps on its own (the engine stays unbuilt
until a real search/reindex), and any listener exception is swallowed so it can
never crash the host's index loop.

## Searching

```python
vault_semantic_search(
    query,
    path_prefix=None,      # restrict to chunks whose path starts with this prefix
    filter_tags=None,      # require all listed tags (case-insensitive) on the chunk
    search_mode="hybrid",  # "hybrid" | "semantic" | "keyword"
    max_results=10,        # clamped to VAULT_SEMANTIC_MAX_RESULTS
    min_score=0.0,         # drop results below this combined score
)
```

Scoring:

- **semantic** — cosine/inner-product similarity from the FAISS index over
  normalized embeddings.
- **keyword** — BM25 over the query's words, tokenized exactly like the notes
  (runs of letters, digits and underscores in any script, lowercased), normalized to
  the top score in the vault.
- **hybrid** (default) — `0.75 * semantic + 0.25 * keyword`, over the top 200
  candidates of each signal. A keyword candidate outside the semantic top 200 gets its
  real similarity, so a chunk's score depends only on the chunk and the query, and
  asking for more results extends the list without reordering it.

Each result returns `path`, `title`, `section`, `tags`, the combined `score` plus
the component `semantic_score` / `keyword_score`, and a 280-char `excerpt`. The
payload also includes `candidate_counts` (semantic/keyword/merged) and a
`truncated` flag.

Result shape:

```json
{
  "mode": "hybrid",
  "results": [
    {"path": "...", "title": "...", "section": "...", "tags": ["..."],
     "score": 0.8123, "semantic_score": 0.91, "keyword_score": 0.42,
     "excerpt": "..."}
  ],
  "total": 5,
  "truncated": true,
  "candidate_counts": {"semantic": 40, "keyword": 12, "merged": 47}
}
```

Every error path is soft: a missing engine, missing deps, disabled search, or an
unbuilt index all return `{"error": "..."}` rather than raising.
