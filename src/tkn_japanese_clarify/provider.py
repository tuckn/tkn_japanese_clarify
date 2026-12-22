"""Render one request and generate its answer through GenAI Bridge."""

import json
from contextlib import ExitStack, contextmanager
from pathlib import Path
from queue import SimpleQueue

from tkn_genai_bridge import GenAIError, GenerationRequest, Profile, Runtime

from .check import write_new
from .config import ROOT

TEMPLATE = ROOT.joinpath("request-template.md").read_text(encoding="utf-8")
RULE_OPEN = "=====RULE: {}====="
RULE_CLOSE = "=====END_RULE====="
DRAFT_MARKS = ("=====DRAFT=====", "=====END_DRAFT=====")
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


def read_rules(settings) -> dict[str, str]:
    """The rule texts by name. Every provider gets them inside the request."""
    folder = settings["rules_dir"]
    if not folder or not Path(folder).is_dir():
        return {}
    texts = {}
    for name in settings["rules_files"]:
        path = Path(folder) / name
        if not path.is_file():
            raise ValueError(f"規約が見つかりません: {path}")
        try:
            text = path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError(f"規約がUTF-8ではありません: {path}") from None
        if has_mark(text):
            raise ValueError(f"規約に埋め込み用の目印があります: {name}")
        texts[name] = text
    return texts


def has_mark(text):
    return any(
        line.strip() in DRAFT_MARKS
        or line.strip() == RULE_CLOSE
        or line.strip().startswith("=====RULE: ")
        for line in text.splitlines()
    )


def request(part, *, rules, audience, document_type, terms):
    template = TEMPLATE
    if not rules:
        template = "".join(
            line for line in template.splitlines(keepends=True) if "{rules}" not in line
        )
    labels = {
        "japanese-terms.md": "（言葉の使い分け）",
        "markdown-style.md": "（Markdownの書き方）",
    }
    names = "と".join(f"`{name}`{labels.get(name, '')}" for name in rules)
    text = template.format(rules=names, audience=audience, document_type=document_type, terms=terms)
    # The newlines of the source come back in check.encode_revision.
    draft = part.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if has_mark(draft):
        raise ValueError(
            "元の文章に埋め込み用の目印（=====DRAFT===== など）だけの行があります。"
            "文中のコードにするなど、目印だけの行にならないように書き換えてください"
        )
    blocks = [(RULE_OPEN.format(name), body, RULE_CLOSE) for name, body in rules.items()]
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
