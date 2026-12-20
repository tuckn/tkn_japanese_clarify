"""Render one request and run its configured command without a shell."""

import json
import os
import signal
import subprocess
import tempfile
from contextlib import ExitStack, suppress
from pathlib import Path

from .config import ROOT, TOKEN

FILE_PROMPT = "依頼は request.md にある。読んで、そのとおりに答える。"
TEMPLATE = ROOT.joinpath("request-template.md").read_text(encoding="utf-8")
LOG_TAIL_BYTES = 2048


RULE_OPEN = "=====RULE: {}====="
RULE_CLOSE = "=====END_RULE====="
DRAFT_MARKS = ("=====DRAFT=====", "=====END_DRAFT=====")


def rules_for(settings, provider):
    """The folder to show a file provider, the rule names, and the rule texts to paste inline."""
    folder = settings["rules_dir"]
    names = settings["rules_files"]
    if not folder or not Path(folder).is_dir() or not names:
        return None, [], {}
    for name in names:
        if not (Path(folder) / name).is_file():
            raise ValueError(f"規約が見つかりません: {Path(folder) / name}")
    if provider["input"] != "inline":
        return folder, names, {}
    # An inline provider cannot read files, so the rules travel inside the request.
    texts = {}
    for name in names:
        try:
            text = (Path(folder) / name).read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError(f"規約がUTF-8ではありません: {Path(folder) / name}") from None
        if has_mark(text):
            raise ValueError(f"規約に埋め込み用の目印があります: {name}")
        texts[name] = text
    return None, names, texts


def has_mark(text):
    return any(
        line.strip() in DRAFT_MARKS
        or line.strip() == RULE_CLOSE
        or line.strip().startswith("=====RULE: ")
        for line in text.splitlines()
    )


def request(part, *, inline, rules, rule_texts, audience, document_type, terms):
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
    source = "同じフォルダの `draft.md` を読み"
    rules_source = "追加で読めるフォルダの"
    if inline:
        source = "末尾の =====DRAFT===== と =====END_DRAFT===== の間にある `draft.md` を読み"
        rules_source = "下書きの前の =====RULE: <ファイル名>===== と =====END_RULE===== の間にある"
    text = template.format(
        source=source,
        rules_source=rules_source,
        rules=names,
        audience=audience,
        document_type=document_type,
        terms=terms,
    )
    if inline:
        draft = part.removeprefix("\ufeff")
        if has_mark(draft):
            raise ValueError("元の文章に埋め込み用の目印があります")
        for name in rules:
            body = rule_texts[name]
            text += (
                "\n"
                + RULE_OPEN.format(name)
                + "\n"
                + body
                + ("" if body.endswith("\n") else "\n")
                + RULE_CLOSE
                + "\n"
            )
        text += (
            "\n=====DRAFT=====\n"
            + draft
            + ("" if draft.endswith("\n") else "\n")
            + "=====END_DRAFT=====\n"
        )
    return text


def command(provider, model, folder, rules_dir, text):
    values = {
        "model": model,
        "work_dir": str(folder),
        "rules_dir": rules_dir,
        "prompt": text if provider["input"] == "inline" else FILE_PROMPT,
    }
    argv = [
        TOKEN.sub(lambda match: values[match[1]], arg.removeprefix("?"))
        for arg in provider["command"]
        if rules_dir or not arg.startswith("?")
    ]
    exe = Path(argv[0]).expanduser()
    if exe.parent != Path(".") or "/" in argv[0] or "\\" in argv[0]:
        argv[0] = str(exe.absolute())
    if os.name == "nt":
        if exe.suffix.lower() in (".cmd", ".bat"):
            raise ValueError("シェルを介さずに実行できる .exe を指定してください")
        check_windows_length(argv)
    return argv


def check_windows_length(argv):
    units = len(subprocess.list2cmdline(argv).encode("utf-16-le")) // 2
    if units >= 32767:
        raise ValueError(
            "Windows の引数長の上限です。--max-chars を下げるか、長い節を分けてください"
        )


def executable(name: str) -> str:
    """Resolve a bare name without the Windows implicit current-directory search."""
    path = Path(name).expanduser()
    if path.anchor or "/" in name or "\\" in name:
        return str(path.absolute())
    filename = name
    if os.name == "nt" and not name.lower().endswith(".exe"):
        filename += ".exe"
    cwd = Path.cwd()
    for entry in os.get_exec_path():
        directory = Path(entry.strip('"') if os.name == "nt" else entry)
        # Empty and relative PATH entries are controlled by the caller's cwd.
        if not directory.is_absolute():
            continue
        candidate = directory / filename
        try:
            if not candidate.is_file() or directory.samefile(cwd):
                continue
            if os.access(candidate, os.X_OK):
                return str(candidate)
        except OSError:
            continue
    raise ValueError(
        f"実行ファイル {name} が PATH に見つかりません。"
        "実行元以外の絶対パスのフォルダを PATH に追加するか、設定でパスを指定してください"
    )


def failure(message, folder, result) -> ValueError:
    """Keep potentially sensitive output out of JSON and console diagnostics."""
    if not result.stderr and not result.stdout:
        return ValueError(message)
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=folder,
            prefix="failure-",
            suffix=".log",
            delete=False,
        ) as log:
            for name, data in (("stderr", result.stderr), ("stdout", result.stdout)):
                if data:
                    tail = data[-LOG_TAIL_BYTES:].decode("utf-8", errors="replace")
                    log.write(f"[{name}]\n")
                    log.write(tail.replace("\r\n", "\n").replace("\r", "\n") + "\n")
    except OSError:
        return ValueError(f"{message}（ログを保存できませんでした）")
    return ValueError(f"{message}（ログ: {log.name}）")


def run_process(argv, folder, timeout):
    """Limit the whole attempt, including descendants still holding either pipe."""
    if os.name == "nt":
        from . import windows_job

        options = {"creationflags": windows_job.CREATE_SUSPENDED}
    else:
        options = {"start_new_session": True}
    with (
        subprocess.Popen(
            argv,
            cwd=folder,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            **options,
        ) as process,
        ExitStack() as stack,
    ):
        if os.name == "nt":
            try:
                stop = stack.enter_context(windows_job.start(process))
            except BaseException:
                # Never wait for an unstarted, suspended process on setup failure.
                process.kill()
                raise
        else:

            def stop():
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)

        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            stop()
            # Bound the final drain even if a descendant detached from its POSIX group.
            with suppress(subprocess.TimeoutExpired):
                exc.output, exc.stderr = process.communicate(timeout=0.5)
            raise
        return subprocess.CompletedProcess(argv, process.returncode, stdout, stderr)


def invoke(argv, folder, provider, timeout):
    argv = [executable(argv[0]), *argv[1:]]
    if os.name == "nt":
        check_windows_length(argv)
    try:
        done = run_process(argv, folder, timeout)
    except subprocess.TimeoutExpired as exc:
        raise failure(f"時間切れ ({timeout}秒)", folder, exc) from None
    if done.returncode:
        raise failure(f"{argv[0]} の終了コード {done.returncode}", folder, done)
    raw = done.stdout.decode("utf-8-sig")
    key = provider.get("response_key")
    if not key:
        return raw, None
    obj = json.loads(raw)
    response = obj.get(key) if isinstance(obj, dict) else None
    if type(response) is not str:
        raise ValueError(f"答えのJSONに文字列の {key} がありません")
    conversation = obj.get(provider.get("conversation_id_key"))
    if conversation is not None and not isinstance(conversation, str):
        raise ValueError("会話のIDが文字列ではありません")
    return response, conversation
