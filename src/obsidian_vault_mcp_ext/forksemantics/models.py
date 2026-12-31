"""Input checks for the two replaced tools, as the fork applied them."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from obsidian_vault_mcp.config import MAX_CONTENT_SIZE

from . import _config as config

MatchType = Literal[
    "exact", "contains", "exists", "lte", "gte", "lt", "gt", "in", "list_contains", "list_any", "list_all"
]
FilterValue = str | int | float | bool | list[Any] | dict[str, Any]

VALUE_HELP = (
    "Value to match against. For 'in', 'list_any' and 'list_all' pass an array. "
    "For comparison operators pass a scalar such as an ISO date string or a number. "
    "Ignored when match_type is 'exists'."
)
MATCH_HELP = (
    "How to match the field: exact equality, substring contains, field existence, date/number "
    "comparisons, scalar membership, or list membership."
)


class FrontmatterFilter(BaseModel):
    """One frontmatter condition."""

    # An unknown key is refused: a misspelt condition that is dropped widens the result.
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    field: str = Field(..., description="Frontmatter field name, for example 'status' or 'due'", min_length=1, max_length=100)
    value: FilterValue = Field(default="", description=VALUE_HELP)
    match_type: MatchType = Field(default="exact", description=MATCH_HELP)


class SearchFrontmatterInput(FrontmatterFilter):
    filters: list[FrontmatterFilter] | None = Field(default=None, max_length=10)
    path_prefix: str | None = Field(default=None, max_length=500)
    max_results: int = Field(default=20, ge=1, le=config.MAX_FRONTMATTER_SEARCH_RESULTS)
    offset: int = Field(default=0, ge=0)
    fields: list[str] | None = Field(default=None, max_length=50)


class AppendInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=False, extra="forbid")

    path: str = Field(..., min_length=1, max_length=500)
    content: str = Field(..., max_length=MAX_CONTENT_SIZE)
    create_if_missing: bool = False
