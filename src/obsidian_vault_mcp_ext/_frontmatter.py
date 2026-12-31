"""Set frontmatter fields in a note's text and leave the rest of the note as it is.

python-frontmatter reads YAML 1.1 and writes its own formatting: setting ``status`` in a
note turned an untouched ``time: 12:30`` into 750 and ``code: 01234`` into 668, dropped
comments, sorted the keys and stripped the indent of the body's first line. The host's
``frontmatter_io`` (ruamel, round trip) keeps all of that.
"""

import frontmatter
from ruamel.yaml.scalarstring import DoubleQuotedScalarString, SingleQuotedScalarString

from obsidian_vault_mcp import frontmatter_io
from obsidian_vault_mcp.serialization import dumps

_QUOTED = (DoubleQuotedScalarString, SingleQuotedScalarString)


def set_fields(content: str, fields: dict) -> str | None:
    """``content`` with ``fields`` set, or None when it already reads that way.

    Raises when the opening block is malformed, unclosed or not a set of fields; writing
    over it would lose what it holds.
    """
    # What the index and vault_read see, so "unchanged" means unchanged for a client. It
    # also refuses `title: {{title}}`, which ruamel would read as nested mappings.
    current, _ = frontmatter.parse(content)
    metadata, body = frontmatter_io.loads(content)
    if not isinstance(metadata, dict):
        raise ValueError("The note starts with a '---' block that is not a set of fields; nothing was changed")

    # Compared as JSON, the form clients read: 1 is not true there, and a date equals its ISO string.
    changed = {k: v for k, v in fields.items() if k not in current or dumps(current[k]) != dumps(v)}
    if not changed:
        return None

    # python-frontmatter writes the new values because it reads them back: it quotes a string
    # such as "12:30" or "yes" that it would otherwise take for a number or a boolean.
    new = frontmatter.Post("")
    new.metadata = changed
    rendered, _ = frontmatter_io.loads(frontmatter.dumps(new, sort_keys=False) + "\n")
    for key, value in rendered.items():
        if isinstance(value, str) and isinstance(metadata.get(key), _QUOTED):
            value = str(value)  # ruamel then keeps the quotes the note already uses
        metadata[key] = value
    return frontmatter_io.dumps(metadata, body)
