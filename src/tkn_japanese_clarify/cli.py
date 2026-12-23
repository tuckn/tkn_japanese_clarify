"""Command-line interface for clarifying Japanese text."""

import argparse
import sys
from importlib.metadata import version
from pathlib import Path

from . import check, config, console, pipeline

HELP = "run・check はJSON、config は一覧（--json でJSON）を標準出力に表示。ログは標準エラー。完了0、停止2。"


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def add_source(command):
    # --draft is the former name; Skills already handed out still use it.
    command.add_argument(
        "--source",
        "--draft",
        dest="source",
        required=True,
        type=Path,
        help="UTF-8の元の文章（--draft は前の名前）",
    )


def parser():
    common = Parser(add_help=False, argument_default=argparse.SUPPRESS)
    common.add_argument("--json", action="store_true", help="結果をJSONで表示")
    common.add_argument("-q", "--quiet", action="store_true", help="エラーだけをログに表示")
    common.add_argument("-v", "--verbose", action="store_true", help="診断ログも表示")
    options = {"parents": [common], "allow_abbrev": False, "epilog": HELP}
    root = Parser(
        prog="tkn-japanese-clarify", description="日本語の文章を整え、元の文章と比較する", **options
    )
    root.add_argument(
        "--version", action="version", version="%(prog)s " + version("tkn-japanese-clarify")
    )
    commands = root.add_subparsers(dest="command", required=True)
    group = commands.add_parser("config", help="設定を作成・確認する", **options)
    configs = group.add_subparsers(dest="operation", required=True)
    init = configs.add_parser("init", help="ユーザー設定の見本を新規作成する", **options)
    init.add_argument("--dry-run", action="store_true", help="書き込まずに確認する")
    listing = configs.add_parser("list", help="解決した設定と設定元を表示する", **options)
    run = commands.add_parser("run", help="外部のAIに送信し、結果を比較する", **options)
    for cmd in (listing, run):
        cmd.add_argument("--config", help="追加の設定ファイル")
        cmd.add_argument("--genai-profile", help="使う接続先の名前（genai_profiles の名前）")
        cmd.add_argument("--model", help="今回使うモデル")
        cmd.add_argument("--reasoning-effort", help="今回の推論の強さ（接続先が対応する値）")
        cmd.add_argument("--max-chars", type=int, help="分割の目安の文字数（初期値 3000）")
        cmd.add_argument(
            "--context-max-chars",
            type=int,
            help="参照用に送る前後の文章の文字数の上限（初期値 12000。0なら送らない）",
        )
        cmd.add_argument("--jobs", type=int, help="同時に呼ぶ数（初期値 4）")
        cmd.add_argument("--timeout-seconds", type=int, help="AIを1回呼ぶときの制限秒数")
        cmd.add_argument("--rules-profile", help="使う規約の組の名前（rules_profiles の名前）")
        cmd.add_argument("--no-rules", action="store_true", help="書き方の規約を送らない")
        cmd.add_argument(
            "--rule", action="append", help="今回だけ足す規約のファイルのパス（繰り返し指定可）"
        )
    add_source(run)
    run.add_argument(
        "--context",
        type=Path,
        help="元の文章の前後を含む文書のファイル。参照用に送り、整えない",
    )
    run.add_argument("--audience", required=True, help="読み手と目的")
    run.add_argument("--document-type", required=True, help="文書の種類")
    run.add_argument("--terms", required=True, help="変えてはいけない用語。なければ「なし」")
    run.add_argument("--work-dir", type=Path, help="新規作成して残すフォルダ（既定は一時領域内）")
    run.add_argument(
        "--dry-run", action="store_true", help="送信も書き込みもせず、送信先と依頼文を表示"
    )
    compare = commands.add_parser(
        "check", help="元の文章と、答えまたは修正済みの文章を比較する", **options
    )
    add_source(compare)
    target = compare.add_mutually_exclusive_group(required=True)
    target.add_argument("--answer", type=Path, help="revised と questions を持つ答えのJSON")
    target.add_argument("--revised", type=Path, help="修正済みの文章（比較のみ）")
    compare.add_argument(
        "--out-dir", type=Path, help="--answer のときだけ必須。文章と問いを新規保存"
    )
    return root


def execute(args, log):
    if args.command == "check":
        return check.check(
            args.source.expanduser(),
            answer=args.answer.expanduser() if args.answer else None,
            revised=args.revised.expanduser() if args.revised else None,
            out_dir=args.out_dir.expanduser() if args.out_dir else None,
        )
    if args.command == "config" and args.operation == "init":
        return config.initialize(args.dry_run)
    settings = config.resolve(
        **{
            key: getattr(args, key)
            for key in (
                "config",
                "genai_profile",
                "rules_profile",
                "no_rules",
                "rule",
                *config.LIMITS,
                *config.OVERRIDES,
            )
        }
    )
    log.debug("設定ファイル %d 件", len(settings["loaded"]))
    if args.command == "config":
        log.info("解決した設定を表示します")
        return settings
    config.require_profile(settings)
    fields = {key: getattr(args, key) for key in ("audience", "document_type", "terms")}
    for key, value in fields.items():
        config.require_text(value, key)
    return pipeline.run(
        args.source.expanduser(),
        settings,
        log,
        context=args.context.expanduser() if args.context else None,
        work_dir=args.work_dir,
        dry_run=args.dry_run,
        **fields,
    )


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace", newline="\n")
    argv = sys.argv[1:] if argv is None else argv
    log = console.logger()
    # argparse records the command before it parses that command's arguments.
    args = argparse.Namespace(command=None)
    try:
        parser().parse_args(argv, namespace=args)
        quiet, verbose = hasattr(args, "quiet"), hasattr(args, "verbose")
        if quiet and verbose:
            raise ValueError("--quiet と --verbose は同時に指定できません")
        log = console.logger(quiet, verbose)
        result = execute(args, log)
    except (OSError, ValueError, RuntimeError, OverflowError) as exc:
        result = {"status": "error", "errors": [str(exc)]}
        if getattr(exc, "config_errors", None):
            result["config_errors"] = exc.config_errors
    return console.output(result, args.command != "config" or "--json" in argv, log)
