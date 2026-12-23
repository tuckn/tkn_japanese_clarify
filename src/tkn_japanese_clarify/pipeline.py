"""Run isolated parts concurrently, then verify and assemble them in draft order."""

import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic

from . import check, frontmatter, provider, split
from . import context as surroundings


def clarify_part(folder, runtimes, part, request, log):
    errors = []
    model = None
    for attempt in (1, 2):
        log.info("%s を処理中（%d回目）", folder.name, attempt)
        try:
            answer, model = provider.generate(runtimes, request, folder, attempt, log)
            text, questions = check.read_answer(answer)
            revised = check.encode_revision(part, text)
            break
        except (OSError, ValueError) as exc:
            errors.append(str(exc))
            log.warning("%s: %s", folder.name, exc)
    else:
        revised, questions = part, "なし"
    paths = check.save_answer(folder / "out", revised, questions)
    return {
        **paths,
        "attempts": attempt,
        "attemptErrors": errors,
        "responseModel": model,
        "fallback": len(errors) == 2,
    }


def run(draft, settings, log, *, context, work_dir, dry_run, **fields):
    start = monotonic()
    original = draft.read_bytes()
    front, body, about, readable = frontmatter.cut(original.decode("utf-8"))
    parts = split.pieces(body.encode(), settings["max_chars"], body=True)
    rules = provider.read_rules(settings)
    limit = settings["context_max_chars"]
    # With the limit 0, the file is not even read: nothing of it is sent.
    document = None
    if context is not None and limit:
        document, around_about, context_readable = provider.read_context(context)
        about = {**around_about, **about}
        readable = readable and context_readable
    if not readable:
        log.warning("FrontmatterをYAMLとして読めません。その題名と説明は送りません")
    contexts, matches = surroundings.build(parts, document, limit)
    requests = [
        provider.request(part, context=around, about=about, rules=rules, **fields)
        for part, around in zip(parts, contexts, strict=True)
    ]
    if matches > 1:
        log.warning(
            "--context のファイルに元の文章と同じ文章が%dか所あります。最初の位置の前後を渡します",
            matches,
        )
    elif not matches:
        log.warning(
            "--context のファイルに元の文章が見つかりません。"
            "元の文章は、そのファイルの後に続くものとして扱います"
        )
    if work_dir is not None:
        root = work_dir.expanduser().absolute()
        if root.exists() or root.is_symlink():
            raise ValueError(f"--work-dir は未使用のパスを指定してください: {root}")
    elif dry_run:
        root = Path("<work-dir>")
    else:
        root = Path(tempfile.mkdtemp(prefix="japanese-clarify-")).absolute()
    info = {
        "workDir": str(root),
        "genaiProfile": settings["genai_profile"],
        "provider": settings["connection"]["provider"],
        "model": settings["connection"]["model"],
        "dryRun": dry_run,
        "failedParts": [],
        "differences": {},
        "warnings": [],
        "errors": [],
    }
    try:
        folders = [root / f"part{i:02d}" for i in range(1, len(parts) + 1)]
        if dry_run:
            info.update(
                status="ok",
                parts=[
                    {
                        "name": folder.name,
                        "folder": str(folder),
                        "chars": len(part),
                        "contextChars": len(around or ""),
                        "request": request,
                    }
                    for folder, part, around, request in zip(folders, parts, contexts, requests)
                ],
            )
        else:
            if work_dir is not None:
                root.mkdir(parents=True)
            check.write_new(root / "draft.md", original)
            plan = split.split(parts, requests, root)
            info["draft"] = str(root / "draft.md")
            stop = threading.Event()

            def guarded(*args):
                # After a fatal error, do not send the parts that have not started yet.
                if stop.is_set():
                    raise RuntimeError("ほかの部分のエラーで中断しました")
                try:
                    return clarify_part(*args)
                except BaseException:
                    stop.set()
                    raise

            workers = provider.worker_count(settings, len(parts))
            with (
                provider.open_runtimes(settings, workers) as runtimes,
                ThreadPoolExecutor(max_workers=workers) as pool,
            ):
                futures = [
                    pool.submit(guarded, folder, runtimes, part.encode(), request, log)
                    for folder, part, request in zip(folders, parts, requests)
                ]
                reports = [future.result() for future in futures]
            if draft.read_bytes() != original or (root / "draft.md").read_bytes() != original:
                raise ValueError("実行中に元の文章が変わりました")
            for item, around in zip(plan["parts"], contexts, strict=True):
                item["contextChars"] = len(around or "")
            info.update(
                assemble(root, original, plan["parts"], reports, front, parts, contexts, about)
            )
    except (ValueError, OSError, RuntimeError) as exc:
        info.update(status="error", errors=[str(exc)])
    return {**info, "elapsedSeconds": round(monotonic() - start, 3)}


def assemble(root, original, plan, reports, front, parts, contexts, about):
    failed = []
    questions = []
    for item, report in zip(plan, reports, strict=True):
        name = Path(item["folder"]).name
        item.update(name=name, **report)
        if report["fallback"]:
            failed.append(name)
            item.update(status="error", errors=report["attemptErrors"], differences={}, warnings=[])
        elif report["hasQuestions"]:
            text = Path(report["questions"]).read_text(encoding="utf-8").strip()
            questions.append(f"## {name}\n\n{text}" if len(plan) > 1 else text)
    info = {"parts": plan, "failedParts": failed}
    if len(failed) == len(plan):
        return {**info, "status": "error", "errors": ["すべての部分で整えられませんでした"]}
    revision = root / "revised.md"
    joined = split.join(root, revision, front)
    for item, comparison, part, around in zip(plan, joined["parts"], parts, contexts, strict=True):
        if item["fallback"]:
            continue
        item.update(comparison)
        text = Path(item["revised"]).read_bytes().decode()
        copied = surroundings.copied(part, text, "\n".join([around or "", *about.values()]))
        if copied:
            item["warnings"] = [
                *item["warnings"],
                *(f"the text has a sentence of the context: {sentence}" for sentence in copied),
            ]
            item["status"] = "review"
    target = root / "questions.md"
    check.write_new(target, (("\n\n".join(questions) or "なし") + "\n").encode())
    info.update(check.compare_bytes(original, revision.read_bytes()))
    if any(item["status"] != "ok" for item in plan):
        info["status"] = "review"
    return {
        **info,
        "revised": str(revision),
        "questions": str(target),
        "hasQuestions": bool(questions),
    }
