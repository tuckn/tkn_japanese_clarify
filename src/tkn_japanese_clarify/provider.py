"""Render one request and generate its answer through GenAI Bridge."""

import json
from contextlib import ExitStack, contextmanager
from pathlib import Path
from queue import SimpleQueue

from tkn_genai_bridge import GenAIError, GenerationRequest, Profile, Runtime

from . import frontmatter
from .check import write_new
from .config import ROOT
from .context import POSITION, plain

TEMPLATE = ROOT.joinpath("request-template.md").read_text(encoding="utf-8")
RULE_OPEN = "=====RULE: {}====="
RULE_CLOSE = "=====END_RULE====="
DRAFT_MARKS = ("=====DRAFT=====", "=====END_DRAFT=====")
CONTEXT_MARKS = ("=====CONTEXT=====", "=====END_CONTEXT=====")
MARKS = (*DRAFT_MARKS, *CONTEXT_MARKS, POSITION, RULE_CLOSE)
# No length limits here: not every provider accepts them. check.read_answer rejects an empty text.
ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "revised": {"type": "string"},
        "questions": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["revised", "questions"],
    "additionalProperties": False,
}


def read_rules(settings) -> list[tuple[str, str]]:
    """The names and texts of the rules. Every provider gets them inside the request."""
    texts = []
    for path in map(Path, settings["rules_files"]):
        if not path.is_file():
            raise ValueError(f"規約が見つかりません: {path}")
        try:
            text = path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError(f"規約がUTF-8ではありません: {path}") from None
        if path.name.splitlines() != [path.name]:  # possible on Linux; it could forge a mark
            raise ValueError(f"規約のファイル名に改行があります: {path}")
        if has_mark(text):
            raise ValueError(f"規約に埋め込み用の目印があります: {path}")
        texts.append((path.name, text))
    return texts


def has_mark(text):
    return any(
        line.strip() in MARKS or line.strip().startswith("=====RULE: ")
        for line in text.splitlines()
    )


def read_context(path: Path) -> tuple[str, dict[str, str], bool]:
    """The document around the source, from the file of --context, without its frontmatter;
    the values of the frontmatter to send, and whether it could be read."""
    if not path.is_file():
        raise ValueError(f"--context のファイルが見つかりません: {path}")
    try:
        _, text, about, readable = frontmatter.cut(path.read_bytes().decode("utf-8"))
    except UnicodeDecodeError:
        raise ValueError(f"--context のファイルがUTF-8ではありません: {path}") from None
    text = plain(text)
    if has_mark(text):
        raise ValueError(f"--context のファイルに埋め込み用の目印だけの行があります: {path}")
    return text, about, readable


def request(part, *, context, about, rules, audience, document_type, terms):
    # A line of the template with one of these names is there only when it has something to say.
    title, description = about.get("title"), about.get("description")
    optional = {
        "{rules}": rules,
        "{context}": context,
        "{about}": about,
        "{title}": title,
        "{description}": description,
    }
    unused = [name for name, used in optional.items() if not used]
    template = "".join(
        line
        for line in TEMPLATE.splitlines(keepends=True)
        if not any(name in line for name in unused)
    )
    names = "と".join(f"`{name}`" for name, _ in rules)
    text = template.format(
        rules=names,
        context="",
        about="",
        title=title,
        description=description,
        also=("と、参照用の文章" if context else "") + ("と、文書の題名・説明" if about else ""),
        audience=audience,
        document_type=document_type,
        terms=terms,
    )
    # The newlines of the source come back in check.encode_revision.
    draft = plain(part)
    if has_mark(draft):
        raise ValueError(
            "元の文章に埋め込み用の目印（=====DRAFT===== など）だけの行があります。"
            "文中のコードにするなど、目印だけの行にならないように書き換えてください"
        )
    blocks = [(RULE_OPEN.format(name), body, RULE_CLOSE) for name, body in rules]
    if context:
        blocks.append((CONTEXT_MARKS[0], context, CONTEXT_MARKS[1]))
    for opening, body, closing in [*blocks, (DRAFT_MARKS[0], draft, DRAFT_MARKS[1])]:
        text += f"\n{opening}\n{body}" + ("" if body.endswith("\n") else "\n") + closing + "\n"
    return text


def save_record(record, folder, attempt, log):
    if record is None:
        return
    path = folder / f"generation-{attempt}.json"
    try:
        data = json.dumps(record.model_dump(mode="json"), ensure_ascii=False, indent=2)
        write_new(path, (data + "\n").encode())
    except (OSError, ValueError) as exc:  # ValueError: a name that UTF-8 cannot hold
        # The answer is here. Failing would send, and charge for, the same text again.
        log.warning("呼び出しの記録を保存できませんでした: %s（%s）", path, exc)


def failure(exc: GenAIError, folder, attempt, timeout) -> ValueError:
    """Keep potentially sensitive output out of JSON and console diagnostics."""
    if exc.code == "timeout":
        message = f"時間切れ ({timeout:g}秒)"
    else:
        message = f"AIの呼び出しに失敗しました（{exc.code}）: {exc}"
    found = exc.process_diagnostics
    if found is None:
        return ValueError(message)
    path = folder / f"failure-{attempt}.log"
    text = f"exit_code: {found.exit_code}\n[stderr]\n{found.stderr}\n"
    if found.error_events:
        text += f"[error_events]\n{found.error_events}\n"
    try:
        write_new(path, text.encode("utf-8", errors="replace"))
    except OSError:
        return ValueError(f"{message}（ログを保存できませんでした）")
    return ValueError(f"{message}（ログ: {path}）")


def worker_count(settings, parts: int) -> int:
    azure = settings["connection"]["azure"]
    if azure and azure["auth"] == "interactive_browser":
        return 1  # One sign-in window, not one for each part.
    return min(settings["jobs"], parts)


@contextmanager
def open_runtimes(settings, count: int):
    """Runtimes to borrow: one does not support parallel calls, but keeps a sign-in between calls."""
    profile = Profile.model_validate(settings["connection"])
    idle = SimpleQueue()
    with ExitStack() as stack:
        for _ in range(count):
            idle.put(stack.enter_context(Runtime(profile, profile_name=settings["genai_profile"])))
        yield idle


def generate(runtimes, text, folder, attempt, log) -> tuple[dict, str | None]:
    """The answer, and the model that the provider reports, if it does."""
    request = GenerationRequest(
        prompt=text, output_schema=ANSWER_SCHEMA, schema_name="japanese_clarify"
    )
    runtime = runtimes.get()
    try:
        result = runtime.generate(request)
    except GenAIError as exc:
        save_record(exc.record, folder, attempt, log)
        raise failure(exc, folder, attempt, runtime.profile.timeout_seconds) from None
    finally:
        runtimes.put(runtime)
    save_record(result.record, folder, attempt, log)
    return result.data, result.record.response_model
