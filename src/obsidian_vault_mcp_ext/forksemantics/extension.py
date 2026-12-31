"""ForkSemanticsExtension: replaces three host tools with the fork's version of them."""

from typing import Annotated

from mcp.server.fastmcp.exceptions import ToolError
from pydantic import Field

from obsidian_vault_mcp.audit import run_audited
from obsidian_vault_mcp.extensions import Extension
from obsidian_vault_mcp.models import VaultBatchFrontmatterUpdateInput

from . import _config as config
from . import tools
from .models import MATCH_HELP, VALUE_HELP, AppendInput, FilterValue, FrontmatterFilter, MatchType, SearchFrontmatterInput


def vault_search_frontmatter(
    field: Annotated[str, Field(description="Frontmatter field name, for example 'status', 'scope' or 'due'.")],
    value: Annotated[FilterValue, Field(description=VALUE_HELP)] = "",
    match_type: Annotated[MatchType, Field(description=MATCH_HELP)] = "exact",
    filters: Annotated[
        list[FrontmatterFilter] | None,
        Field(description="Further conditions that must also hold, each {field, match_type, value}. At most 10."),
    ] = None,
    path_prefix: Annotated[str | None, Field(description="Only notes under this path prefix.")] = None,
    max_results: Annotated[
        int, Field(ge=1, le=config.MAX_FRONTMATTER_SEARCH_RESULTS, description="Largest number of notes to return.")
    ] = 20,
    offset: Annotated[int, Field(ge=0, description="Number of matching notes to skip; see next_offset.")] = 0,
    fields: Annotated[
        list[str] | None,
        Field(
            description=(
                "Return only these frontmatter keys per note. Matching is unaffected. "
                "A key a note does not have is left out. Omit for the full frontmatter."
            )
        ),
    ] = None,
) -> str:
    """Search notes by frontmatter."""
    inp = SearchFrontmatterInput(
        field=field, value=value, match_type=match_type, filters=filters, path_prefix=path_prefix,
        max_results=max_results, offset=offset, fields=fields,
    )
    return run_audited("vault_search_frontmatter", lambda: tools.vault_search_frontmatter(**inp.model_dump()))


def vault_append(path: str, content: str, create_if_missing: bool = False) -> str:
    """Append text to a file."""
    inp = AppendInput(path=path, content=content, create_if_missing=create_if_missing)
    return run_audited("vault_append", lambda: tools.vault_append(**inp.model_dump()), path=inp.path)


def vault_batch_frontmatter_update(updates: list[dict]) -> str:
    """Set frontmatter fields on several notes."""
    inp = VaultBatchFrontmatterUpdateInput(updates=updates)
    return run_audited(
        "vault_batch_frontmatter_update",
        lambda: tools.vault_batch_frontmatter_update(inp.updates),
        paths=[update["path"] for update in inp.updates],
    )


class ForkSemanticsExtension(Extension):
    """vault_search_frontmatter, vault_append and vault_batch_frontmatter_update as the fork
    answered them, in place of the host's tools of the same names; see forksemantics/tools.py
    for what differs."""

    def register_tools(self, mcp) -> None:
        _replace(
            mcp,
            vault_search_frontmatter,
            description=(
                "Search notes by YAML frontmatter. Conditions can be combined with 'filters' (all must hold). "
                "lte, gte, lt and gt compare ISO dates and numbers; list_contains, list_any and list_all look "
                "into list fields. Page with offset and next_offset; total_matches is the number of all matches."
            ),
            annotations={"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
        )
        _replace(
            mcp,
            vault_append,
            description=(
                "Append content to the end of a file, starting on a new line and adding nothing else; include a "
                "leading blank line yourself if you want one. A missing file is an error unless create_if_missing=true."
            ),
            annotations={"readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": False},
        )
        _replace(
            mcp,
            vault_batch_frontmatter_update,
            description=(
                "Set YAML frontmatter fields on several notes, each update {path, fields}. Other fields, comments, "
                "key order and the body stay as they are. A note that already has the values is not written and "
                "comes back with unchanged=true; one whose frontmatter cannot be read is refused."
            ),
            annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
        )


def _replace(mcp, func, **tool) -> None:
    # FastMCP keeps the first tool registered under a name and only logs the second, so the
    # host's has to go first. No host tool of that name is fine: then this simply adds one.
    try:
        mcp.remove_tool(func.__name__)
    except ToolError:
        pass
    mcp.tool(name=func.__name__, **tool)(func)
