"""The rest of the document around a part, sent only for reading."""

import itertools
import re

from .check import HEADING_RE, SETEXT_RE
from .split import sections

POSITION = "=====DRAFT_POSITION====="
OMITTED = "（省略）"
COPIED_CHARS = 20  # a shorter sentence may be the same by chance


def plain(text: str) -> str:
    return text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")


def surroundings(texts: list[str], head: str, tail: str):
    """The text before and after each part, one by one: together they would be very long."""
    source = "".join(texts)
    start = 0
    for text in texts:
        end = start + len(text)
        yield head + source[:start], source[end:] + tail
        start = end


def heading(text: str) -> str:
    """The heading that a section starts with, if it has one."""
    lines = text.split("\n")
    if HEADING_RE.match(lines[0]):
        return f"{lines[0]}\n\n"
    # A heading of the other form has its underline in the next line.
    if len(lines) > 1 and lines[0].strip() and SETEXT_RE.match(lines[1]):
        return f"{lines[0]}\n{lines[1]}\n\n"
    return ""


def clip(text: str, size: int, *, keep_end: bool) -> str:
    """At most size characters of one end of the text. The cut line never looks like a mark."""
    if len(text) <= size:
        return text
    if keep_end:
        opening = f"{heading(text)}{OMITTED}\n…"
        if len(opening) > size // 2:  # the text next to the part matters more than its heading
            opening = f"{OMITTED}\n…"
        room = size - len(opening)
        return opening + text[len(text) - room :] if room > 0 else ""
    closing = f"…\n{OMITTED}\n"
    room = size - len(closing)
    return text[:room] + closing if room > 0 else ""


def shorten(before: str, after: str, limit: int) -> tuple[str, str]:
    """Keep the nearest text and the opening, and the headings of the other sections."""
    if len(before) + len(after) <= limit:
        return before, after
    sides = [sections(before) if before else [], sections(after) if after else []]
    count = len(sides[0])
    texts = sides[0] + sides[1]
    near = sorted(range(len(texts)), key=lambda i: count - i if i < count else i - count + 1)
    # The neighbours show how the text runs on, and the opening often defines the terms.
    first = {index for index in (count - 1, count, 0) if 0 <= index < len(texts)}

    def end(index: int, size: int) -> str:
        return clip(texts[index], size, keep_end=index == count - 1)

    kept = {index: end(index, limit // 4) for index in first}
    left = limit - sum(map(len, kept.values()))
    for index in near:
        short = f"{heading(texts[index])}{OMITTED}\n\n"
        if index not in first and len(short) <= left:
            kept[index] = short
            left -= len(short)
    # What is left goes to the nearest text: more of the first ones, or a whole section.
    for index in near:
        size = len(kept.get(index, ""))
        if index in first:
            kept[index] = end(index, size + left)
        elif len(texts[index]) <= size + left:
            kept[index] = texts[index]
        left -= len(kept.get(index, "")) - size
    return tuple(
        "".join(
            text or f"{OMITTED}\n\n"
            for text, run in itertools.groupby(kept.get(index, "") for index in side)
            for _ in (run if text else [None])  # one note for sections that are gone in a row
        )
        for side in (range(count), range(count, len(texts)))
    )


def build(parts: list[str], document: str | None, limit: int) -> tuple[list[str | None], int]:
    """The context of each part (None when there is nothing around it), and how many times
    the document holds the source (1 without a document)."""
    if limit == 0:
        return [None] * len(parts), 1
    texts = [plain(part) for part in parts]
    head = tail = ""
    matches = 1
    if document is not None:
        # Whole lines only, so that a short source does not match inside another sentence.
        source = "".join(texts).strip("\n")
        # Looking ahead also finds places that overlap.
        places = list(re.finditer(rf"^(?={re.escape(source)}$)", document, re.MULTILINE))
        matches = len(places)
        if places:
            head, tail = document[: places[0].start()], document[places[0].start() + len(source) :]
        else:
            head = document.rstrip("\n") + "\n\n"
    contexts = []
    for before, after in surroundings(texts, head, tail):
        if not (before + after).strip():
            contexts.append(None)
            continue
        before, after = shorten(before, after, limit)
        if before and not before.endswith("\n"):
            before += "\n"
        context = f"{before}{POSITION}\n{after.removeprefix(chr(10))}"
        contexts.append(context if context.endswith("\n") else context + "\n")
    return contexts, matches


def sentences(text: str) -> set[str]:
    return {
        piece.strip()
        for piece in re.split(r"(?<=。)|\n", plain(text))
        if len(piece.strip()) >= COPIED_CHARS
    }


def copied(draft: str, revised: str, context: str | None) -> list[str]:
    """Sentences of the revised text that are in the context but not in the source."""
    if context is None:
        return []
    return sorted(sentences(revised) & sentences(context) - sentences(draft))
