# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Split a long draft at its headings, and join the polished parts again.

Usage:
    uv run split_draft.py split --draft <draft.md> --request <request.md> --out-dir <folder> [--max-chars 3000]
    uv run split_draft.py join --dir <folder> --out <final.md>

split writes <folder>/part01/draft.md, part02/draft.md, ... and a copy of the request beside each one.
A part ends only before a heading, so a section longer than --max-chars stays whole. The parts put
together are the draft, byte for byte. <folder>/parts.json records their names and hashes.

join reads the polished text of every part (<folder>/partNN/out/revised.md, as check_polish.py wrote it
and the AI then corrected it) and puts back the blank lines between the parts. It compares every part with
its own draft and reports the result, because a comparison of the whole text does not see two parts that
changed places. It stops when a part is gone, has no polished text or has a changed draft, and never
writes over an existing file.

Both print a JSON report. Exit codes: 0 = done, 2 = stopped (see "errors").
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

sys.dont_write_bytecode = True  # no __pycache__ in the folder the Skill is deployed to
from check_polish import (FENCE_RE, FRONTMATTER_RE, HEADING_RE, SETEXT_RE, SETEXT_TEXT_RE,  # noqa: E402
                          file_warnings, result)

MAX_CHARS = 3000
BOM = b"\xef\xbb\xbf"
BLANK = "\r\n\t "
RECORD = "parts.json"  # what split made, so that join notices a part that is gone or mixed up


def sections(text: str) -> list[str]:
    """The text cut before every heading that is not in the frontmatter or a code block."""
    body = text.removeprefix("\ufeff")
    bom = text[:len(text) - len(body)]
    lines = body.split("\n")
    bare = [line.rstrip("\r") for line in lines]
    frontmatter = FRONTMATTER_RE.match("\n".join(bare))
    start = frontmatter.group(0).count("\n") if frontmatter else 0
    cuts = [0]
    fence = ""
    text_line = -1  # the last line outside code blocks that an underline (=== or ---) can make a heading
    for index in range(start, len(bare)):
        match = FENCE_RE.match(bare[index])
        cut = None
        if fence:
            if match and match.group(1)[0] == fence[0] and len(match.group(1)) >= len(fence) \
                    and not match.group(2).strip():
                fence = ""
            continue
        if match:
            fence = match.group(1)
            continue
        if HEADING_RE.match(bare[index]):
            cut = index
        elif SETEXT_RE.match(bare[index]) and text_line == index - 1 \
                and (text_line == start or not bare[text_line - 1].strip()):  # a heading of one line
            cut = text_line
        elif SETEXT_TEXT_RE.match(bare[index]):
            text_line = index
        # Blank lines alone are not a part of their own.
        if cut is not None and any(line.strip() for line in bare[cuts[-1]:cut]):
            cuts.append(cut)
    ends = [*cuts[1:], len(lines)]
    found = ["\n".join(lines[first:end]) + ("\n" if end < len(lines) else "") for first, end in zip(cuts, ends)]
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
    return sorted((path for path in folder.glob("part*") if path.name[4:].isdigit()), key=lambda path: int(path.name[4:]))


def split(draft: Path, request: Path, out_dir: Path, max_chars: int) -> dict[str, object]:
    if max_chars < 1:
        raise ValueError("--max-chars must be 1 or more")
    if part_dirs(out_dir) or (out_dir / RECORD).exists():
        raise ValueError(f"{out_dir} already holds parts; use a new folder")
    text = draft.read_bytes().decode("utf-8")
    if not text.strip("\ufeff" + BLANK):
        raise ValueError("the draft is empty")
    request_bytes = request.read_bytes()
    report = []
    record = []
    for number, part in enumerate(pack(sections(text), max_chars), 1):
        folder = out_dir / f"part{number:02d}"
        folder.mkdir(parents=True)
        (folder / "draft.md").write_bytes(part.encode("utf-8"))
        (folder / "request.md").write_bytes(request_bytes)
        report.append({"folder": str(folder), "chars": len(part)})
        record.append({"name": folder.name, "sha256": hashlib.sha256(part.encode("utf-8")).hexdigest()})
    (out_dir / RECORD).write_bytes(json.dumps(record, indent=2).encode("utf-8"))
    return {"parts": report}


def closeness(one: str, other: str) -> float:
    """How much two texts share, from 0 to 1, by their pairs of neighbouring characters."""
    pairs = [Counter(zip(text, text[1:])) for text in (one, other)]
    return 2 * (pairs[0] & pairs[1]).total() / max(1, pairs[0].total() + pairs[1].total())


def join(folder: Path, out: Path) -> dict[str, object]:
    record = json.loads((folder / RECORD).read_text(encoding="utf-8"))
    names = [part["name"] for part in record]
    if [path.name for path in part_dirs(folder)] != names:
        raise ValueError(f"the parts in {folder} are not the ones split made: {', '.join(names)}")
    missing = [name for name in names if not (folder / name / "out" / "revised.md").is_file()]
    if missing:
        raise ValueError(f"no polished text (out/revised.md) in: {', '.join(missing)}")
    joined = ""
    report = []
    drafts = {name: (folder / name / "draft.md").read_bytes().decode("utf-8") for name in names}
    for part in record:
        name = part["name"]
        draft_bytes = (folder / name / "draft.md").read_bytes()
        revised_bytes = (folder / name / "out" / "revised.md").read_bytes()
        if hashlib.sha256(draft_bytes).hexdigest() != part["sha256"]:
            raise ValueError(f"the draft of {name} changed after the split")
        if draft_bytes.startswith(BOM) != revised_bytes.startswith(BOM):
            raise ValueError(f"only one of the draft and the polished text of {name} has a BOM")
        draft, revised = draft_bytes.decode("utf-8"), revised_bytes.decode("utf-8")
        if not revised.strip("\ufeff" + BLANK):
            raise ValueError(f"the polished text of {name} is empty")
        compared = result(draft.removeprefix("\ufeff"), revised.removeprefix("\ufeff"),
                          file_warnings(draft_bytes, revised_bytes))
        # Parts that changed places may hold the same headings and numbers, so compare the wording too.
        nearest = max(names, key=lambda other: (closeness(revised, drafts[other]), other == name))
        if nearest != name:
            compared["warnings"] = [*compared["warnings"], f"the text is closer to the draft of {nearest}"]
            compared["status"] = "review"
        report.append({"name": name, **{key: compared[key] for key in ("status", "differences", "warnings")}})
        joined += revised.rstrip(BLANK) + draft[len(draft.rstrip(BLANK)):]
    with out.open("xb") as file:
        file.write(joined.encode("utf-8"))
    return {"out": str(out), "parts": report}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("split")
    one.add_argument("--draft", required=True, type=Path)
    one.add_argument("--request", required=True, type=Path)
    one.add_argument("--out-dir", required=True, type=Path)
    one.add_argument("--max-chars", type=int, default=MAX_CHARS)
    two = commands.add_parser("join")
    two.add_argument("--dir", required=True, type=Path)
    two.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.command == "split":
            report = split(args.draft, args.request, args.out_dir.resolve(), args.max_chars)
        else:
            report = join(args.dir.resolve(), args.out.resolve())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"errors": [str(exc)]}, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps({"errors": [], **report}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
