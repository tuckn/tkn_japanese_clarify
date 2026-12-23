"""Split drafts at headings and check each part before joining."""

import hashlib
import itertools
import json
import re
from collections import Counter
from pathlib import Path

from .check import (
    FRONTMATTER_RE,
    HEADING_RE,
    SETEXT_RE,
    SETEXT_TEXT_RE,
    code_ranges,
    file_warnings,
    result,
    write_new,
)

BOM = b"\xef\xbb\xbf"
BLANK = "\r\n\t "
RECORD = "parts.json"  # what split made, so that join notices a part that is gone or mixed up


def sections(text: str, *, body: bool = False) -> list[str]:
    """The text cut before every heading that is not in the frontmatter or a code block.

    A body has no frontmatter: one that starts with a horizontal rule is cut like any other."""
    rest = text.removeprefix("\ufeff")
    bom = text[: len(text) - len(rest)]
    lines = re.split(r"(?<=\n)|(?<=\r)(?!\n)", rest)
    bare = [line.rstrip("\r\n") for line in lines]
    frontmatter = None if body else FRONTMATTER_RE.match("\n".join(bare))
    start = frontmatter.group(0).count("\n") if frontmatter else 0
    cuts = [0]
    for first, end in code_ranges(bare[start:]):
        bare[start + first : start + end] = [""] * (end - first)
    # Last line eligible for a Setext underline.
    text_line = -1
    for index in range(start, len(bare)):
        cut = None
        if HEADING_RE.match(bare[index]):
            cut = index
        elif (
            text_line >= start
            and SETEXT_RE.match(bare[index])
            and text_line == index - 1
            and (text_line == start or not bare[text_line - 1].strip())
        ):  # a heading of one line
            cut = text_line
        elif SETEXT_TEXT_RE.match(bare[index]):
            text_line = index
        # Blank lines alone are not a part of their own.
        if cut is not None and any(line.strip() for line in lines[cuts[-1] : cut]):
            cuts.append(cut)
    ends = [*cuts[1:], len(lines)]
    found = ["".join(lines[first:end]) for first, end in zip(cuts, ends)]
    return [bom + found[0], *found[1:]]


def pack(pieces: list[str], max_chars: int) -> list[str]:
    packed: list[str] = []
    for piece in pieces:
        if packed and len(packed[-1]) + len(piece) <= max_chars:
            packed[-1] += piece
        else:
            packed.append(piece)
    return packed


def part_dirs(folder: Path) -> list[Path]:
    return sorted(
        (path for path in folder.glob("part*") if path.name[4:].isdigit()),
        key=lambda path: int(path.name[4:]),
    )


def pieces(draft: bytes, max_chars: int, *, body: bool = False) -> list[str]:
    if max_chars < 1:
        raise ValueError("--max-chars must be 1 or more")
    text = draft.decode("utf-8")
    if not text.strip("\ufeff" + BLANK):
        raise ValueError("the source is empty")
    return pack(sections(text, body=body), max_chars)


def split(parts: list[str], requests: list[str], out_dir: Path) -> dict:
    if part_dirs(out_dir) or (out_dir / RECORD).exists():
        raise ValueError(f"{out_dir} already holds parts; use a new folder")
    report = []
    record = []
    for number, (part, request) in enumerate(zip(parts, requests, strict=True), 1):
        folder = out_dir / f"part{number:02d}"
        folder.mkdir(parents=True)
        write_new(folder / "draft.md", part.encode("utf-8"))
        write_new(folder / "request.md", request.encode())
        report.append({"folder": str(folder), "chars": len(part)})
        record.append(
            {"name": folder.name, "sha256": hashlib.sha256(part.encode("utf-8")).hexdigest()}
        )
    write_new(out_dir / RECORD, json.dumps(record, indent=2).encode("utf-8"))
    return {"parts": report}


def closeness(one: str, other: str) -> float:
    """How much two texts share, from 0 to 1, by their pairs of neighbouring characters."""
    pairs = [Counter(itertools.pairwise(text)) for text in (one, other)]
    return 2 * (pairs[0] & pairs[1]).total() / max(1, pairs[0].total() + pairs[1].total())


def join(folder: Path, out: Path, front: str = "") -> dict[str, object]:
    """Put the parts together after front, the frontmatter that was not sent."""
    record = json.loads((folder / RECORD).read_text(encoding="utf-8"))
    if (
        not isinstance(record, list)
        or not record
        or any(
            not isinstance(item, dict)
            or item.get("name") != f"part{i:02d}"
            or not isinstance(item.get("sha256"), str)
            for i, item in enumerate(record, 1)
        )
    ):
        raise ValueError("invalid parts.json")
    names = [part["name"] for part in record]
    if [path.name for path in part_dirs(folder)] != names:
        raise ValueError(f"the parts in {folder} are not the ones split made: {', '.join(names)}")
    missing = [name for name in names if not (folder / name / "out" / "revised.md").is_file()]
    if missing:
        raise ValueError(f"no revised text (out/revised.md) in: {', '.join(missing)}")
    joined = front
    report = []
    drafts = {name: (folder / name / "draft.md").read_bytes().decode("utf-8") for name in names}
    for part in record:
        name = part["name"]
        draft_bytes = drafts[name].encode()
        revised_bytes = (folder / name / "out" / "revised.md").read_bytes()
        if hashlib.sha256(draft_bytes).hexdigest() != part["sha256"]:
            raise ValueError(f"the source of {name} changed after the split")
        if draft_bytes.startswith(BOM) != revised_bytes.startswith(BOM):
            raise ValueError(f"only one of the source and the revised text of {name} has a BOM")
        draft, revised = draft_bytes.decode("utf-8"), revised_bytes.decode("utf-8")
        if not revised.strip("\ufeff" + BLANK):
            raise ValueError(f"the revised text of {name} is empty")
        compared = result(
            # A part has no frontmatter: one that starts with a horizontal rule is only text.
            "\n" + draft.removeprefix("\ufeff"),
            "\n" + revised.removeprefix("\ufeff"),
            file_warnings(draft_bytes, revised_bytes),
        )
        # Parts that changed places may hold the same headings and numbers, so compare the wording too.
        nearest = max(names, key=lambda other: (closeness(revised, drafts[other]), other == name))
        if nearest != name:
            compared["warnings"] = [
                *compared["warnings"],
                f"the text is closer to the source of {nearest}",
            ]
            compared["status"] = "review"
        report.append(
            {"name": name, **{key: compared[key] for key in ("status", "differences", "warnings")}}
        )
        joined += revised.rstrip(BLANK) + draft[len(draft.rstrip(BLANK)) :]
    write_new(out, joined.encode())
    return {"out": str(out), "parts": report}
