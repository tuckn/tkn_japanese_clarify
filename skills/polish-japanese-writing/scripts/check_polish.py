# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Split a polishing model's answer into the revised text and its questions, and compare it with the draft.

The model that polishes a Japanese draft does not know the work behind it, so it must not change
what the draft says. This script checks the parts that can be compared mechanically: the frontmatter,
code blocks, inline code, links, numbers, headings and table rows. Wording is left to the AI that
wrote the draft, which reads the difference afterwards.

The answer must hold these three lines, each alone on its line, in this order:

    =====REVISED=====
    <the whole revised text>
    =====QUESTIONS=====
    <places whose meaning was unclear, or the single word "なし">
    =====END=====

Usage:
    uv run check_polish.py --draft <draft.md> --answer <answer.json or .txt> --out-dir <folder>
    uv run check_polish.py --draft <draft.md> --revised <final.md>

--answer is the JSON that `agy --output-format json` ("response") or `claude --output-format json`
("result") printed, or the answer as plain text. The script writes revised.md and questions.md into
--out-dir (never over the draft) and prints a JSON report.

--revised compares a finished text (corrected after the answer, or joined from parts) with the draft in
the same way. It writes nothing.

Exit codes: 0 = the report was made ("status" is "ok" or "review"), 2 = stopped (see "errors").
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

MARKS = ("=====REVISED=====", "=====QUESTIONS=====", "=====END=====")
# A fence may be indented in a list item, follow its marker or sit in a quote: "    ```", "- ```", "> ```".
FENCE_RE = re.compile(r"^[\s>]*(?:(?:[-*+]|\d+[.)])\s+)?(`{3,}|~{3,})(.*)$")
INLINE_CODE_RE = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)", re.S)  # within a paragraph, across lines
# A link target may hold one level of parentheses: [x](docs/func(x)/old.md)
# The closing parenthesis is required, so that a link broken by rewording is reported as missing.
LINK_RE = re.compile(r"\]\(\s*(<[^>\n]*>|(?:[^()\s]|\([^()\s]*\))+)(?:\s+\"[^\"\n]*\")?\s*\)")
REFERENCE_RE = re.compile(r"^[ \t>]*(\[[^\]\n]+\]:[ \t]*(?:<[^>\n]*>|\S+))", re.M)  # [id]: target
REFERENCE_USE_RE = re.compile(r"\[([^\]\n]*)\]\[([^\]\n]*)\]")  # [text][id], or [id][] where the text is the id
WIKILINK_RE = re.compile(r"\[\[([^\]\n]+)\]\]")
URL_RE = re.compile(r"https?://(?:[^\s<>()\]」』）、。]|\([^\s()]*\))+")
# A sign counts when it does not follow a number or a Latin letter (10-20 is a range, v2-3 a name),
# except in an exponent (1e-6) and a time offset (UTC+9, 09:00+09:00).
NUMBER_RE = re.compile(
    r"(?:(?:(?<![0-9A-Za-z.])|(?<=\d[eE])|(?<=UTC)|(?<=GMT)|(?<=:\d\d))[-+\u2212\u00b1])?\d+(?:[.,]\d+)*")
HEADING_RE = re.compile(r"^(#{1,6})\s")
SETEXT_RE = re.compile(r"^ {0,3}(=+|-+)\s*$")
# A paragraph line a Setext underline can follow: not a list item, a quote, a table row or a heading.
SETEXT_TEXT_RE = re.compile(r"^ {0,3}(?!\d+[.)]\s)[^\s|>#=+*-]")
CELL_BORDER_RE = re.compile(r"(?<!\\)\|")  # \| is a pipe inside a cell
FRONTMATTER_RE = re.compile(r"\A---\n.*?\n---\n", re.S)
LENGTH_RANGE = (0.7, 1.3)  # outside this, the model probably cut or added content


def answer_text(raw: str) -> str:
    """The model's answer: the "response" (agy) or "result" (claude) of a JSON object, or the text itself."""
    try:
        data = json.loads(raw)
    except ValueError:
        return raw
    if isinstance(data, dict):
        for key in ("response", "result"):
            if isinstance(data.get(key), str):
                return data[key]
        raise ValueError('the answer JSON has neither "response" nor "result" as a string')
    return raw


def split_answer(text: str) -> tuple[str, str]:
    lines = text.replace("\r\n", "\n").split("\n")
    places = []
    for mark in MARKS:
        found = [index for index, line in enumerate(lines) if line.strip() == mark]
        if len(found) != 1:
            raise ValueError(f"the answer must hold the line {mark} exactly once (found {len(found)})")
        places.append(found[0])
    if not places[0] < places[1] < places[2]:
        raise ValueError("the marker lines are out of order")
    revised = "\n".join(lines[places[0] + 1:places[1]]).strip("\n")
    questions = "\n".join(lines[places[1] + 1:places[2]]).strip()
    if not revised.strip():
        raise ValueError("the revised text is empty")
    return revised + "\n", questions


def parts(text: str) -> dict[str, Counter[str]]:
    """What must be the same before and after polishing, as multisets."""
    text = text.replace("\r\n", "\n")
    found: dict[str, Counter[str]] = {name: Counter() for name in
                                      ("frontmatter", "code_blocks", "inline_code", "links", "numbers",
                                       "headings", "table_rows")}
    frontmatter = FRONTMATTER_RE.match(text)
    if frontmatter:
        found["frontmatter"][frontmatter.group(0)] += 1
        text = text[frontmatter.end():]
    prose: list[str] = []
    block: list[str] | None = None
    fence = ""
    for line in text.split("\n"):
        match = FENCE_RE.match(line)
        if block is None:
            if match:
                block, fence = [line.strip()], match.group(1)
                prose.append("")  # the lines before and after a code block are not one paragraph
            else:
                prose.append(line)
        else:
            block.append(line)
            if match and match.group(1)[0] == fence[0] and len(match.group(1)) >= len(fence) \
                    and not match.group(2).strip():
                found["code_blocks"]["\n".join(block)] += 1
                block = None
    if block is not None:  # a fence that is never closed runs to the end
        found["code_blocks"]["\n".join(block)] += 1
    previous = ""
    for line in prose:
        heading = HEADING_RE.match(line)
        if heading:
            found["headings"][heading.group(1)] += 1
        underline = SETEXT_RE.match(line)
        if underline and SETEXT_TEXT_RE.match(previous):
            found["headings"]["#" if underline.group(1)[0] == "=" else "##"] += 1
        # A table row, with or without the outer pipes: a line with a pipe that is not in code.
        cells = CELL_BORDER_RE.split(re.sub(r"`[^`\n]*`", "x", line.strip()))
        if len(cells) > 1:
            columns = len(cells) - (not cells[0].strip()) - (not cells[-1].strip())
            found["table_rows"][str(columns)] += 1
        previous = line
    for paragraph in re.split(r"\n[ \t>]*\n", "\n".join(prose)):
        for match in INLINE_CODE_RE.finditer(paragraph):
            # A line break in a code span reads as one space; the indentation of the next line is not content.
            found["inline_code"][re.sub(r"\n[ \t>]*", " ", match.group(2))] += 1
        rest = INLINE_CODE_RE.sub(" ", paragraph)
        for regex in (LINK_RE, REFERENCE_RE, WIKILINK_RE, URL_RE):
            for match in regex.finditer(rest):
                found["links"][match.group(1) if regex is not URL_RE else match.group(0)] += 1
        for match in REFERENCE_USE_RE.finditer(rest):
            found["links"][f"[{match.group(2) or match.group(1)}]"] += 1
        plain = REFERENCE_USE_RE.sub(r"[\1]", REFERENCE_RE.sub(" ", LINK_RE.sub("](", rest)))
        plain = URL_RE.sub(" ", WIKILINK_RE.sub(" ", plain))
        for match in NUMBER_RE.finditer(unicodedata.normalize("NFKC", plain)):
            found["numbers"][match.group(0).replace("\u2212", "-")] += 1
    return found


def compare(draft: str, revised: str) -> dict[str, dict[str, list[str]]]:
    before, after = parts(draft), parts(revised)
    differences: dict[str, dict[str, list[str]]] = {}
    for name in before:
        missing = sorted((before[name] - after[name]).elements())
        added = sorted((after[name] - before[name]).elements())
        if missing or added:
            differences[name] = {"missing": missing, "added": added}
    return differences


def file_warnings(draft: bytes, revised: bytes) -> list[str]:
    """The newline and BOM must stay as they are in the draft."""
    warnings = []
    if draft.startswith(b"\xef\xbb\xbf") != revised.startswith(b"\xef\xbb\xbf"):
        warnings.append("only one of the draft and the revised text has a BOM")
    inside = [data.count(b"\xef\xbb\xbf") - data.startswith(b"\xef\xbb\xbf") for data in (draft, revised)]
    if inside[1] > inside[0]:
        warnings.append("a BOM was added inside the text")
    names = {b"\r\n": "CRLF", b"\n": "LF", b"\r": "CR"}
    kinds = [sorted({names[newline] for newline in re.findall(rb"\r\n|\n|\r", data)}) for data in (draft, revised)]
    if len(kinds[0]) > 1:  # which line had which newline is not compared
        warnings.append(f"the draft mixes newlines ({', '.join(kinds[0])}); check them by hand")
    elif len(kinds[1]) > 1 or (kinds[0] and kinds[0] != kinds[1]):
        warnings.append(f"the newlines differ: {kinds[0]} in the draft, {kinds[1]} in the revised text")
    return warnings


def result(draft: str, revised: str, warnings: list[str]) -> dict[str, object]:
    differences = compare(draft, revised)
    ratio = round(len(revised.strip()) / max(1, len(draft.strip())), 2)
    if not LENGTH_RANGE[0] <= ratio <= LENGTH_RANGE[1]:
        warnings = [*warnings, f"the revised text is {ratio} times as long as the draft"]
    return {
        "status": "review" if differences or warnings else "ok",
        "errors": [],
        "differences": differences,
        "warnings": warnings,
        "lengthRatio": ratio,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--draft", required=True, type=Path)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--answer", type=Path)
    source.add_argument("--revised", type=Path)
    parser.add_argument("--out-dir", type=Path)
    args = parser.parse_args()
    if (args.answer is None) != (args.out_dir is None):
        parser.error("--out-dir goes with --answer, and only with it")
    report: dict[str, object] = {"status": "error", "errors": []}
    try:
        draft_bytes = args.draft.read_bytes()
        draft = draft_bytes.decode("utf-8-sig")
        if args.revised:
            revised_bytes = args.revised.read_bytes()
            revised = revised_bytes.decode("utf-8-sig")
            if not revised.strip():
                raise ValueError("the revised text is empty")
            print(json.dumps(result(draft, revised, file_warnings(draft_bytes, revised_bytes)),
                             ensure_ascii=False, indent=2))
            return 0
        revised, questions = split_answer(answer_text(args.answer.read_text(encoding="utf-8-sig")))
        out_dir = args.out_dir.resolve()
        if out_dir == args.draft.resolve().parent:
            raise ValueError("--out-dir must not be the folder of the draft")
        out_dir.mkdir(parents=True, exist_ok=True)
        # The revised file keeps the draft's newline and BOM, so that it can replace the draft as it is.
        out = revised.replace("\n", "\r\n") if b"\r\n" in draft_bytes else revised
        encoding = "utf-8-sig" if draft_bytes.startswith(b"\xef\xbb\xbf") else "utf-8"
        (out_dir / "revised.md").write_bytes(out.encode(encoding))
        (out_dir / "questions.md").write_bytes((questions + "\n").encode("utf-8"))
    except (OSError, ValueError) as exc:
        report["errors"] = [str(exc)]
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2
    no_questions = questions in ("", "なし", "なし。")
    report = {
        **result(draft, revised, []),
        "hasQuestions": not no_questions,
        "revised": str(out_dir / "revised.md"),
        "questions": str(out_dir / "questions.md"),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
