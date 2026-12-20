"""Extract answers and compare the mechanically verifiable parts of a draft."""

import json
import re
import unicodedata
from collections import Counter
from pathlib import Path

MARKS = ("=====REVISED=====", "=====QUESTIONS=====", "=====END=====")
# A fence may be indented in a list item, follow its marker or sit in a quote: "    ```", "- ```", "> ```".
FENCE_RE = re.compile(r"^[\s>]*(?:(?:[-*+]|\d+[.)])\s+)?(`{3,}|~{3,})(.*)$")
LIST_MARKER_RE = re.compile(r"([-+*]|[0-9]{1,9}[.)])( +|$)")
INLINE_CODE_RE = re.compile(
    r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)", re.DOTALL
)  # within a paragraph, across lines
# A link target may hold one level of parentheses: [x](docs/func(x)/old.md)
# The closing parenthesis is required, so that a link broken by rewording is reported as missing.
LINK_RE = re.compile(
    r"\]\(\s*(<[^>\n]*>|(?:[^()\s]|\([^()\s]*\))+)(?:\s+(?:\"[^\"\n]*\"|'[^'\n]*'|\([^()\n]*\)))?\s*\)"
)
REFERENCE_RE = re.compile(
    r"^[ \t>]*(\[([^\]\n]+)\]:[ \t]*(?:\n[ \t]*)?(?:<[^>\n]*>|\S+))", re.MULTILINE
)  # [id]: target
SHORTCUT_RE = re.compile(r"(?<![\\\[])\[([^\[\]\n]+)\](?![\](])")
REFERENCE_USE_RE = re.compile(
    r"\[([^\]\n]*)\]\[([^\]\n]*)\]"
)  # [text][id], or [id][] where the text is the id
WIKILINK_RE = re.compile(r"\[\[([^\]\n]+)\]\]")
URL_RE = re.compile(r"https?://(?:[^\s<>()\]」』）、。]|\([^\s()]*\))+")
# A sign counts when it does not follow a number or a Latin letter (10-20 is a range, v2-3 a name),
# except in an exponent (1e-6) and a time offset (UTC+9, 09:00+09:00).
NUMBER_RE = re.compile(
    r"(?:(?:(?<![0-9A-Za-z.])|(?<=UTC)|(?<=GMT)|(?<=:\d\d))[-+\u2212\u00b1])?(?:\d+(?:[.,]\d+)*|\.\d+)(?:[eE][-+\u2212]?\d+)?"
)
HEADING_RE = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]|$)")
SETEXT_RE = re.compile(r"^ {0,3}(=+|-+)\s*$")
# A paragraph line a Setext underline can follow: not a list item, a quote, a table row or a heading.
SETEXT_TEXT_RE = re.compile(r"^ {0,3}(?!\d+[.)]\s)[^\s|>#=+*-]")
CELL_BORDER_RE = re.compile(r"(?<!\\)\|")  # \| is a pipe inside a cell
FRONTMATTER_RE = re.compile(r"\A---\n.*?^---(?:\n|\Z)", re.DOTALL | re.MULTILINE)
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


def reject_marks(draft: str):
    """Stop before sending: a polished copy of such a line cannot be told from the answer's own."""
    lines = draft.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for number, line in enumerate(lines, 1):
        if line.strip() in MARKS:
            raise ValueError(
                f"元の文章の{number}行目が、答えの目印 {line.strip()} と同じです。"
                "文中のコードにするなど、目印だけの行にならないように書き換えてください"
            )


def split_answer(text: str) -> tuple[str, str]:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    places = []
    for mark in MARKS:
        found = [index for index, line in enumerate(lines) if line.strip() == mark]
        if len(found) != 1:
            raise ValueError(
                f"the answer must hold the line {mark} exactly once (found {len(found)})"
            )
        places.append(found[0])
    if not places[0] < places[1] < places[2]:
        raise ValueError("the marker lines are out of order")
    revised = "\n".join(lines[places[0] + 1 : places[1]])
    questions = "\n".join(lines[places[1] + 1 : places[2]]).strip()
    if not revised.removeprefix("\ufeff").strip():
        raise ValueError("the revised text is empty")
    return revised + "\n", questions


def code_ranges(lines: list[str]):
    """Yield half-open blocks so comparison and splitting skip the same lines."""
    # Each open list item contributes its content column, including the marker
    # and its padding. An unindented continuation still belongs to the paragraph.
    columns = [0]
    in_paragraph = False
    i = 0
    while i < len(lines):
        if not lines[i].strip():
            in_paragraph = False
            i += 1
            continue
        start = i
        expanded = lines[i].expandtabs(4)
        indent = len(expanded) - len(expanded.lstrip(" "))
        content = expanded[indent:]
        marker = LIST_MARKER_RE.match(expanded, indent)
        rule = re.fullmatch(r"(?:[-*_] *){3,}", content)
        opening = FENCE_RE.match(lines[i])
        block = rule or opening or content.startswith(">") or HEADING_RE.match(content)
        if not in_paragraph or marker or block:
            while indent < columns[-1]:
                columns.pop()
        code_indent = columns[-1] + 4
        if indent < code_indent and marker and not rule:
            # Empty items and items starting with code use one space of padding.
            padding = len(marker[2])
            columns.append(marker.end(1) + (padding if 1 <= padding <= 4 else 1))
            content = expanded[marker.end() :]
        after_paragraph = in_paragraph
        in_paragraph = False
        if opening:
            fence = opening[1]
            i += 1
            while i < len(lines):
                closing = FENCE_RE.match(lines[i])
                i += 1
                if closing and closing[1].startswith(fence) and not closing[2].strip():
                    break
        elif not after_paragraph and not marker and indent >= code_indent:
            # Indented code may follow a blank line or a block such as a heading.
            prefix = " " * code_indent
            while i < len(lines) and (
                not lines[i].strip() or lines[i].expandtabs(4).startswith(prefix)
            ):
                i += 1
            while not lines[i - 1].strip():
                i -= 1
        else:
            in_paragraph = bool(content and not block and not HEADING_RE.match(content))
            i += 1
            continue
        yield start, i


def parts(text: str) -> dict[str, Counter[str]]:
    """What must be the same before and after polishing, as multisets."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    found: dict[str, Counter[str]] = {
        name: Counter()
        for name in (
            "frontmatter",
            "code_blocks",
            "inline_code",
            "links",
            "numbers",
            "headings",
            "table_rows",
        )
    }
    frontmatter = FRONTMATTER_RE.match(text)
    if frontmatter:
        found["frontmatter"][frontmatter.group(0)] += 1
        text = text[frontmatter.end() :]
    lines = text.split("\n")
    for start, end in code_ranges(lines):
        found["code_blocks"]["\n".join(lines[start:end])] += 1
        lines[start:end] = [""] * (end - start)
    in_table = False
    previous_columns = 0
    previous = ""
    for line in lines:
        heading = HEADING_RE.match(line)
        if heading:
            found["headings"][heading.group(1)] += 1
        underline = SETEXT_RE.match(line)
        if underline and SETEXT_TEXT_RE.match(previous):
            found["headings"]["#" if underline.group(1)[0] == "=" else "##"] += 1
        # Retain the count of standalone pipe rows. After a GFM delimiter,
        # a line with just the first cell is also a row until the next block.
        cells = CELL_BORDER_RE.split(re.sub(r"`[^`\n]*`", "x", line.strip()))
        has_pipe = len(cells) > 1
        if not cells[0].strip():
            cells.pop(0)
        if cells and not cells[-1].strip():
            cells.pop()
        if (
            has_pipe
            and len(cells) == previous_columns
            and cells
            and all(re.fullmatch(r":?-+:?", cell.strip()) for cell in cells)
        ):
            in_table = True
        elif (
            not line.strip()
            or heading
            or re.match(r"^ {0,3}(?:>|[-+*]\s|\d+[.)]\s|(?:[-*_]\s*){3,}$)", line)
        ):
            in_table = False
        if has_pipe or in_table:
            found["table_rows"][str(len(cells))] += 1
        previous_columns = len(cells)
        previous = line
    paragraphs = re.split(r"\n[ \t>]*\n", "\n".join(lines))
    definitions = {
        m[2].casefold()
        for paragraph in paragraphs
        for m in REFERENCE_RE.finditer(INLINE_CODE_RE.sub(" ", paragraph))
    }
    for paragraph in paragraphs:
        for match in INLINE_CODE_RE.finditer(paragraph):
            # A line break in a code span reads as one space; the indentation of the next line is not content.
            found["inline_code"][re.sub(r"\n[ \t>]*", " ", match.group(2))] += 1
        rest = INLINE_CODE_RE.sub(" ", paragraph)
        for regex in (LINK_RE, REFERENCE_RE, WIKILINK_RE, URL_RE):
            for match in regex.finditer(rest):
                found["links"][match.group(1) if regex is not URL_RE else match.group(0)] += 1
        for match in REFERENCE_USE_RE.finditer(rest):
            found["links"][f"[{match.group(2) or match.group(1)}]"] += 1
        shortcuts = REFERENCE_USE_RE.sub(" ", REFERENCE_RE.sub(" ", rest))
        for match in SHORTCUT_RE.finditer(LINK_RE.sub("](", shortcuts)):
            if match[1].casefold() in definitions:
                found["links"][match[0]] += 1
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
        warnings.append("only one of the source and the revised text has a BOM")
    inside = [
        data.count(b"\xef\xbb\xbf") - data.startswith(b"\xef\xbb\xbf") for data in (draft, revised)
    ]
    if inside[1] > inside[0]:
        warnings.append("a BOM was added inside the text")
    names = {b"\r\n": "CRLF", b"\n": "LF", b"\r": "CR"}
    kinds = [
        sorted({names[newline] for newline in re.findall(rb"\r\n|\n|\r", data)})
        for data in (draft, revised)
    ]
    if len(kinds[0]) > 1:  # which line had which newline is not compared
        warnings.append(f"the source mixes newlines ({', '.join(kinds[0])}); check them by hand")
    elif len(kinds[1]) > 1 or (kinds[0] and kinds[0] != kinds[1]):
        warnings.append(
            f"the newlines differ: {kinds[0]} in the source, {kinds[1]} in the revised text"
        )
    return warnings


def result(draft: str, revised: str, warnings: list[str]) -> dict[str, object]:
    differences = compare(draft, revised)
    ratio = round(len(revised.strip()) / max(1, len(draft.strip())), 2)
    if not LENGTH_RANGE[0] <= ratio <= LENGTH_RANGE[1]:
        warnings = [*warnings, f"the revised text is {ratio} times as long as the source"]
    return {
        "status": "review" if differences or warnings else "ok",
        "errors": [],
        "differences": differences,
        "warnings": warnings,
        "lengthRatio": ratio,
    }


def write_new(path: Path, data: bytes):
    with path.open("xb") as stream:
        stream.write(data)


def compare_bytes(draft: bytes, revised: bytes) -> dict:
    text = revised.decode("utf-8-sig")
    if not text.strip():
        raise ValueError("the revised text is empty")
    return result(draft.decode("utf-8-sig"), text, file_warnings(draft, revised))


def encode_revision(draft: bytes, text: str) -> bytes:
    # The marker needs a line break even for a draft without a final newline.
    if not draft.endswith((b"\n", b"\r")):
        text = text.removesuffix("\n")
    newline = re.search(rb"\r\n|\n|\r", draft)
    if newline:
        text = text.replace("\n", newline[0].decode())
    encoding = "utf-8-sig" if draft.startswith(b"\xef\xbb\xbf") else "utf-8"
    return text.removeprefix("\ufeff").encode(encoding)


def has_questions(questions: str) -> bool:
    return questions not in ("", "なし", "なし。")


def save_answer(out: Path, revised: bytes, questions: str) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    revision = out / "revised.md"
    inquiry = out / "questions.md"
    for path in (revision, inquiry):
        if path.exists() or path.is_symlink():
            raise ValueError(f"already exists: {path}")
    write_new(revision, revised)
    write_new(inquiry, (questions + "\n").encode())
    return {
        "revised": str(revision),
        "questions": str(inquiry),
        "hasQuestions": has_questions(questions),
    }


def check(draft: Path, *, answer=None, revised=None, out_dir=None) -> dict:
    if (answer is None) != (out_dir is None):
        raise ValueError("--out-dir goes with --answer, and only with it")
    data = draft.read_bytes()
    if revised is not None:
        return compare_bytes(data, revised.read_bytes())
    out = out_dir.resolve()
    if out == draft.resolve().parent:
        raise ValueError("--out-dir must not be the folder of the source")
    text, questions = split_answer(answer_text(answer.read_text(encoding="utf-8-sig")))
    encoded = encode_revision(data, text)
    return {**compare_bytes(data, encoded), **save_answer(out, encoded, questions)}
