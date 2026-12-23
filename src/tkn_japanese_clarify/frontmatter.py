"""Keep the frontmatter here, and take from it only what helps to read the document."""

import itertools
import re

import yaml

SENT = ("title", "description")
# An item may be indented, in a list or in braces: "  id: 1", "- id: 1", "{id: 1".
ITEM_RE = re.compile(r"""[\s{\["'?-]*\w[\w. /-]*["']?\s*:""")
BLANK_LINES_RE = re.compile(r"(?:[ \t]*(?:\r\n|\n|\r))*")


def has_items(lines: list[str]) -> bool:
    """Whether broken YAML still has a line like an item, so that it is not sent as sentences.
    Code blocks are for the text: their lines often look like items."""
    before_code = itertools.takewhile(
        lambda line: not line.startswith(("```", "~~~")), (line.lstrip() for line in lines)
    )
    return any(ITEM_RE.match(line) for line in before_code if not line.startswith("#"))


def cut(text: str) -> tuple[str, str, dict[str, str], bool]:
    """The frontmatter with the blank lines after it, the rest of the text, the values to
    send, and whether the frontmatter could be read. The two texts together are the text."""
    lines = re.split(r"(?<=\n)|(?<=\r)(?!\n)", text)
    if lines[0].removeprefix("\ufeff").rstrip() != "---":
        return "", text, {}, True
    end = next((i for i, line in enumerate(lines[1:], 1) if line.rstrip() == "---"), None)
    if end is None:
        return "", text, {}, True
    inside = lines[1:end]
    try:
        # BaseLoader keeps every value as it is written, also a date that does not exist.
        data = yaml.load("".join(inside), Loader=yaml.BaseLoader)
    except (yaml.YAMLError, RecursionError):
        data = ""
    readable = data is None or isinstance(data, dict)
    if not readable:
        if not has_items(inside):
            return "", text, {}, True  # sentences between two horizontal rules
        data = None
    size = sum(map(len, lines[: end + 1]))
    size = BLANK_LINES_RE.match(text, size).end()
    values = {}
    for name in SENT:
        value = (data or {}).get(name)
        # One line each, so that a value cannot look like a mark or a heading of the request.
        if isinstance(value, str) and value.lower() not in ("", "~", "null") and value.split():
            values[name] = " ".join(value.split())
    return text[:size], text[size:], values, readable
