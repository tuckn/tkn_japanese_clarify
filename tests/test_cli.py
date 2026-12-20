import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import yaml

from tkn_japanese_polish.config import RELATIVE
from tkn_japanese_polish.provider import check_windows_length

SCHEMA = 'schema_version: "1.0.0"\n'
REQUEST = [
    "run",
    "--source",
    "draft.md",
    "--audience",
    "初めて使う人が手順を知る",
    "--document-type",
    "説明",
    "--terms",
    "ABC {model}",
]
RUN = [*REQUEST, "--provider", "fake"]
FAKE = Path(__file__).with_name("fake_provider.py").resolve()


class CliTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cwd = self.root / "work"
        self.home = self.root / "home"
        self.history = self.root / "calls"
        for folder in (self.cwd, self.home, self.history):
            folder.mkdir()
        self.user = self.home / RELATIVE
        self.local = self.cwd / RELATIVE
        self.draft = self.cwd / "draft.md"
        self.draft.write_bytes("古い説明です。123\n".encode())
        self.env = {
            **os.environ,
            "USERPROFILE": str(self.home),
            "HOME": str(self.home),
            "PATH": str(self.history),
            "TMP": tmp.name,
            "TEMP": tmp.name,
            "TMPDIR": tmp.name,
            "PYTHONIOENCODING": "cp932",
        }
        self.exe = Path(sys.executable).with_name(
            "tkn-japanese-polish.exe" if os.name == "nt" else "tkn-japanese-polish"
        )

    def invoke(self, *args, code=0, cwd=None):
        if "run" in args and "--dry-run" not in args:
            self.assertEqual(args.count("--provider"), 1)
            self.assertEqual(args[args.index("--provider") + 1], "fake")
            self.assertTrue(self.user.is_file())
        before = self.draft.read_bytes()
        proc = subprocess.run(
            [self.exe, *args],
            cwd=cwd or self.cwd,
            capture_output=True,
            encoding="utf-8",
            env=self.env,
            check=False,
            timeout=25,
        )
        self.assertEqual(before, self.draft.read_bytes())
        self.assertEqual(code, proc.returncode, (proc.stdout, proc.stderr))
        self.assertNotIn("Traceback", proc.stderr)
        self.assertNotIn("\033", proc.stderr)
        return proc

    def cli(self, *args, **kwargs):
        return json.loads(self.invoke(*args, **kwargs).stdout)

    def fake(self, inline=True, executable=sys.executable):
        profile = {
            "model": "normal",
            "input": "inline" if inline else "file",
            "command": [
                executable,
                str(FAKE),
                "{model}",
                "{work_dir}",
                "{prompt}",
                str(self.history),
            ],
        }
        if not inline:
            profile.update(response_key="body", conversation_id_key="id")
        self.user.parent.mkdir(parents=True, exist_ok=True)
        self.user.write_bytes(
            (
                SCHEMA
                + yaml.safe_dump({"default_provider": "fake", "providers": {"fake": profile}})
            ).encode()
        )

    def test_init_and_console(self):
        self.assertIn("--json", self.invoke("--help").stdout)
        self.assertIn("tkn-japanese-polish ", self.invoke("--version").stdout)
        self.assertIn(f"user_config={self.user}", self.invoke("config", "list").stdout)
        self.assertEqual("", self.invoke("-q", "config", "list").stderr)
        self.assertIn("[DEBUG]", self.invoke("config", "list", "-v").stderr)
        self.assertEqual(self.cli("config", "init", "--dry-run", "--json")["result"], "planned")
        self.assertFalse(self.user.exists())
        self.assertIn("[SUCCESS]", self.invoke("config", "init").stderr)
        self.assertTrue(self.user.read_bytes().startswith(SCHEMA.encode()))
        self.assertEqual(self.cli("config", "init", "--json")["result"], "unchanged")
        self.user.write_bytes(SCHEMA.encode())
        self.assertFalse(self.cli("config", "init", "--json", code=2)["written"])
        self.assertEqual(self.user.read_bytes(), SCHEMA.encode())

    def test_five_layers(self):
        self.user.parent.mkdir(parents=True)
        self.local.parent.mkdir(parents=True)
        self.user.write_bytes(
            (SCHEMA + "max_chars: 42\njobs: 2\ndefault_provider: copilot\n").encode()
        )
        self.local.write_bytes(
            (SCHEMA + "max_chars: 48\nproviders:\n  copilot:\n    model: local\n").encode()
        )
        extra = self.cwd / "extra.yaml"
        extra.write_bytes(b'schema_version: "1.0.9"\nmax_chars: 54\nrules_dir: docs\n')
        base = ["config", "list", "--json"]
        self.assertEqual(len(self.cli(*base, cwd=self.home)["loaded"]), 1)
        self.assertEqual(self.cli(*base)["max_chars"], 48)
        self.assertEqual(self.cli(*base, "--config", extra)["max_chars"], 54)
        result = self.cli(*base, "--config", extra, "--model", "cli", "--max-chars", "60")
        self.assertEqual([s["source"] for s in result["loaded"]], ["user", "workspace", "--config"])
        self.assertEqual(result["schema_version"], "1.0.0")
        self.assertEqual(result["rules_dir"], str(self.cwd / "docs"))
        self.assertEqual(result["max_chars"], 60)
        self.assertEqual(result["jobs"], 2)
        self.assertEqual(result["provider"], "copilot")
        self.assertEqual(result["model"], "cli")
        self.assertEqual(result["sources"]["model"], "--model")
        self.assertEqual(result["sources"]["jobs"], "user")
        self.assertEqual(result["sources"]["providers"]["copilot"]["model"], "workspace")
        self.assertEqual(result["sources"]["providers"]["copilot"]["command"], "default")

    def test_workspace_cannot_supply_command_or_rules_dir(self):
        self.fake()
        self.local.parent.mkdir(parents=True)
        command = 'command: [example, "{model}", "{prompt}"]'
        for key, setting in (
            ("rules_dir", "rules_dir: docs"),
            ("rules_dir", "rules_dir:"),
            ("providers.fake.command", f"providers:\n  fake:\n    {command}"),
            ("providers.other.command", f"providers:\n  other:\n    {command}"),
        ):
            with self.subTest(setting=setting):
                self.local.write_bytes((SCHEMA + setting + "\n").encode())
                # Even a higher priority file must not hide a forbidden workspace setting.
                report = self.cli(*RUN, "--dry-run", "--config", self.user, code=2)
                error = report["errors"][0]
                for message in (
                    key,
                    str(self.local),
                    "~/.tkn/japanese_polish/config.yaml",
                    "--config",
                ):
                    self.assertIn(message, error)
        self.assertFalse(list(self.history.iterdir()))

    def test_workspace_selection_and_explicit_command(self):
        self.fake()
        self.local.parent.mkdir(parents=True)
        self.local.write_bytes(
            (SCHEMA + "default_provider: fake\nproviders: {fake: {model: local}}\n").encode()
        )
        extra = self.cwd / "explicit.yaml"
        extra.write_bytes(
            (
                SCHEMA + "rules_dir: docs\nproviders:\n  fake:\n"
                '    command: [example, "{model}", "{prompt}"]\n'
            ).encode()
        )
        result = self.cli("config", "list", "--json", "--config", extra)
        self.assertEqual(result["sources"]["provider"], "workspace")
        self.assertEqual(result["model"], "local")
        self.assertEqual(result["sources"]["providers"]["fake"]["command"], "--config")
        self.assertEqual(result["sources"]["rules_dir"], "--config")
        self.assertEqual(result["providers"]["fake"]["command"][0], "example")

    def test_invalid_layer_is_not_hidden(self):
        self.local.parent.mkdir(parents=True)
        for bad in (
            "",
            "schema_version: 1.0.0",
            'schema_version: "1.1.0"',
            'schema_version: "2.0.0"',
            "schema_version: []",
            SCHEMA + "jobs: true",
            SCHEMA + "jobs: 0",
            SCHEMA + "unknown: x",
            SCHEMA + "jobs: 1\njobs: 2",
            SCHEMA + "providers: []",
            SCHEMA + "providers: {agy: {unknown: x}}",
            SCHEMA + "providers: {agy: {model: 6}}",
            SCHEMA + "providers: {agy: {command: foo}}",
            SCHEMA + "providers: {agy: {input: x}}",
            SCHEMA + "rules_files: [../a.md]",
            SCHEMA + "rules_files: [1]",
        ):
            with self.subTest(bad=bad):
                self.local.write_bytes(bad.encode())
                report = self.cli("config", "list", "--json", "--jobs", "4", code=2)
                self.assertIn(str(self.local), report["errors"][0])
        self.local.unlink()
        for flags in (("--config", "missing"), ("--provider", "unknown"), ("--max-chars", "-1")):
            self.assertTrue(self.cli("config", "list", "--json", *flags, code=2)["errors"])

    def test_builtin_previews_and_rules(self):
        args = [*REQUEST, "--dry-run"]
        self.user.parent.mkdir(parents=True)
        self.user.write_bytes((SCHEMA + "rules_dir: ~/rules\n").encode())
        part = self.cli(*args)["parts"][0]
        self.assertNotIn("書き方の規約", part["request"])
        self.assertNotIn("--add-dir", part["command"])
        rules = self.home / "rules"
        rules.mkdir()
        for name in ("japanese-terms.md", "markdown-style.md", "extra.md"):
            (rules / name).write_bytes(f"# {name}\n「下記」と書かない。\n".encode())
        part = self.cli(*args, "--rule", "extra.md")["parts"][0]
        self.assertIn("extra.md", part["request"])
        self.assertIn(str(rules), part["command"])
        self.assertIn("gemini-4-neon-high", part["command"])
        part = self.cli(*args, "--provider", "copilot")["parts"][0]
        self.assertIn("gemini-4-neon", part["command"])
        self.assertIn("古い説明", part["request"])
        # An inline provider cannot read files: the rules are pasted before the draft.
        self.assertIn("書き方の規約：下書きの前の =====RULE:", part["request"])
        for name in ("japanese-terms.md", "markdown-style.md"):
            self.assertIn(
                f"=====RULE: {name}=====\n# {name}\n「下記」と書かない。\n=====END_RULE=====\n",
                part["request"],
            )
        self.assertLess(
            part["request"].rindex("\n=====END_RULE=====\n"),
            part["request"].rindex("\n=====DRAFT=====\n"),
        )
        self.assertNotIn(str(rules), part["command"])
        self.assertNotIn("--add-dir", part["command"])
        (rules / "marked.md").write_bytes(b"a\n=====END_DRAFT=====\n")
        report = self.cli(*args, "--provider", "copilot", "--rule", "marked.md", code=2)
        self.assertIn("目印", report["errors"][0])
        (rules / "marked.md").unlink()
        (self.home / "rules" / "japanese-terms.md").unlink()
        report = self.cli(*args, "--provider", "copilot", code=2)
        self.assertIn("規約が見つかりません", report["errors"][0])
        (self.home / "rules" / "japanese-terms.md").touch()
        self.assertEqual(part["command"].count("--deny-tool"), 3)
        self.assertIn(part["request"], part["command"])
        self.assertIn("ABC {model}", part["request"])

    def test_dry_run_and_existing_folder(self):
        self.fake()
        report = self.cli(*RUN, "--dry-run", "--work-dir", "new")
        self.assertTrue(report["dryRun"])
        self.assertFalse((self.cwd / "new").exists())
        self.cli(*RUN, "--work-dir", ".", code=2)
        self.assertEqual(list(self.history.iterdir()), [])

    def test_single_inline_then_check(self):
        self.fake()
        report = self.cli(*RUN)
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["provider"], "fake")
        self.assertTrue(report["hasQuestions"])
        self.assertEqual(Path(report["questions"]).read_bytes(), "読み手は誰？\n".encode())
        self.assertEqual(Path(report["revised"]).read_bytes(), "新しい説明です。123\n".encode())
        self.assertEqual(
            self.cli("check", "--source", self.draft, "--revised", report["revised"])["status"],
            "ok",
        )
        self.assertEqual(self.cli(*RUN, "--model", "changed")["status"], "review")

    def test_split_file_json(self):
        draft = "\ufeff# 題\r\n古い説明。\r\n\r\n  ## 次\r\n古い手順。"
        self.draft.write_bytes(draft.encode())
        self.fake(inline=False)
        report = self.cli(*RUN, "--max-chars", "1", "--work-dir", "new")
        self.assertEqual(report["status"], "ok")
        self.assertEqual(
            [p["conversationId"] for p in report["parts"]], ["session-part01", "session-part02"]
        )
        self.assertEqual(
            Path(report["revised"]).read_bytes(), draft.replace("古い", "新しい").encode()
        )
        self.assertEqual(
            Path(report["questions"]).read_text(encoding="utf-8").count("読み手は誰？"), 2
        )
        self.assertEqual(Path(report["draft"]).read_bytes(), self.draft.read_bytes())

    def test_retry_with_leftover_files_is_isolated(self):
        self.fake(inline=False)
        self.draft.write_bytes(
            "# 最初\n古い説明。\n\n## 再試行\n古い手順。\n\n## 失敗\n古い説明。\n".encode()
        )
        result = self.cli(*RUN, "--model", "log-retry", "--max-chars", "1")
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["failedParts"], ["part03"])
        self.assertEqual([p["attempts"] for p in result["parts"]], [1, 2, 2])
        self.assertEqual([p["status"] for p in result["parts"]], ["ok", "ok", "error"])
        self.assertEqual(
            Path(result["revised"]).read_bytes(),
            "# 最初\n新しい説明。\n\n## 再試行\n新しい手順。\n\n## 失敗\n古い説明。\n".encode(),
        )
        for name in ("part02", "part03"):
            self.assertEqual(len((self.history / name).read_bytes().splitlines()), 2)
            self.assertEqual(
                (Path(result["workDir"]) / name / "provider.log").read_bytes(), b"leftover"
            )

    def test_modified_input_still_stops_retry(self):
        self.fake()
        result = self.cli(*RUN, "--model", "modified", code=2)
        self.assertIn("変わりました", result["errors"][0])
        self.assertEqual(len((self.history / "part01").read_bytes().splitlines()), 1)

    def test_former_draft_option_still_works(self):
        dry = [*REQUEST[2:], "--dry-run"]
        former, current = (self.cli("run", name, *dry) for name in ("--draft", "--source"))
        for report in (former, current):
            del report["elapsedSeconds"]
        self.assertEqual(former, current)
        report = self.cli("check", "--draft", self.draft, "--revised", self.draft)
        self.assertEqual(report["status"], "ok")

    def test_answer_mark_in_draft_stops_before_sending(self):
        self.fake()
        marks = ("=====REVISED=====", "=====QUESTIONS=====", "=====END=====")
        for mark, newline in zip(marks, ("\n", "\r\n", "\r")):
            self.draft.write_bytes(f"説明{newline}{newline}  {mark} {newline}".encode())
            for extra in (["--dry-run"], ["--work-dir", "out"]):
                with self.subTest(mark=mark, newline=newline, extra=extra):
                    report = self.cli(*RUN, *extra, code=2)
                    self.assertEqual("error", report["status"])
                    self.assertIn("3行目", report["errors"][0])
                    self.assertIn(mark, report["errors"][0])
        self.assertFalse((self.cwd / "out").exists())
        self.assertEqual([], list(self.history.iterdir()))

    def test_answer_mark_inside_a_line_is_sent(self):
        self.fake()
        self.draft.write_bytes("古い説明です。\n\n- `=====REVISED=====`：目印。\n".encode())
        report = self.cli(*RUN)
        self.assertEqual("ok", report["status"])
        self.assertIn("`=====REVISED=====`", Path(report["revised"]).read_text(encoding="utf-8"))

    def test_parts_not_started_are_not_sent_after_a_fatal_error(self):
        self.fake()
        self.draft.write_bytes("# 一\n古い。\n\n## 二\n古い。\n\n## 三\n古い。\n".encode())
        result = self.cli(*RUN, "--model", "modified", "--max-chars", "1", "--jobs", "1", code=2)
        self.assertIn("変わりました", result["errors"][0])
        self.assertEqual([p.name for p in self.history.iterdir()], ["part01"])

    def test_failure_diagnostics_stay_local(self):
        self.fake()
        proc = self.invoke(*RUN, "--model", "failure", code=2)
        result = json.loads(proc.stdout)
        self.assertNotIn("login required", proc.stdout + proc.stderr)
        self.assertNotIn("利用制限", proc.stdout + proc.stderr)
        errors = result["parts"][0]["attemptErrors"]
        logs = list(Path(result["workDir"]).rglob("*.log"))
        self.assertEqual(len(logs), 2)
        for path in logs:
            self.assertTrue(any(str(path) in error for error in errors))
            text = path.read_text(encoding="utf-8")
            self.assertIn("login required", text)
            self.assertIn("利用制限", text)
            self.assertNotIn("prefix", text)

    def test_argument_error_uses_subcommand_format(self):
        self.fake()
        for args in (
            ("run", "--source", "config", "--provider", "fake"),
            ("-q", "check", "--source", "config"),
        ):
            with self.subTest(args=args):
                self.assertEqual(self.cli(*args, code=2)["status"], "error")
        self.assertIn("status=error", self.invoke("config", "list", "--jobs", "x", code=2).stdout)
        self.assertEqual(
            self.cli("config", "list", "--json", "--jobs", "x", code=2)["status"], "error"
        )
        self.assertFalse(list(self.history.iterdir()))

    def test_retry_success(self):
        self.fake()
        report = self.cli(*RUN, "--model", "retry")
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["parts"][0]["attempts"], 2)
        self.assertEqual(len(report["parts"][0]["attemptErrors"]), 1)

    def test_parallel_differences_are_not_hidden_by_join(self):
        self.fake()
        self.draft.write_bytes("# 題\n1件\n\n## 次\n2件\n".encode())
        result = self.cli(*RUN, "--model", "parallel", "--max-chars", "1", "--jobs", "2")
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["differences"], {})
        for part in result["parts"]:
            self.assertEqual(part["attempts"], 1)
            self.assertIn("numbers", part["differences"])

    def test_missing_fake_cannot_invoke_an_external_provider(self):
        with self.assertRaises(AssertionError):
            self.invoke(*RUN)

    def test_partial_retry_and_fallback(self):
        self.fake()
        self.draft.write_bytes("# 題\n古い手順。\n\n## 次\n失敗 古い説明。\n".encode())
        report = self.cli(*RUN, "--max-chars", "1")
        self.assertEqual(report["status"], "review")
        self.assertEqual(report["failedParts"], ["part02"])
        self.assertEqual([p["status"] for p in report["parts"]], ["ok", "error"])
        self.assertEqual([p["attempts"] for p in report["parts"]], [1, 2])
        self.assertEqual((self.history / "part02").read_bytes().count(b"normal"), 2)
        self.assertEqual(
            Path(report["revised"]).read_bytes(),
            "# 題\n新しい手順。\n\n## 次\n失敗 古い説明。\n".encode(),
        )

    def test_path_search_skips_callers_directory(self):
        python = Path(sys.executable)
        # A CLI entry point cannot run the fake Python script. If the local
        # namesake wins the search, the expected answer will not be produced.
        shutil.copyfile(self.exe, self.cwd / python.name)
        (self.cwd / python.name).chmod(0o755)
        self.env["PATH"] = os.pathsep.join(("", ".", str(self.cwd), str(python.parent)))
        self.fake(executable=python.stem if os.name == "nt" else python.name)
        result = self.cli(*RUN)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["parts"][0]["attempts"], 1)
        self.assertTrue((self.history / "part01").is_file())

    def test_local_executable_alone_is_not_found(self):
        name = "fake-local.exe" if os.name == "nt" else "fake-local"
        shutil.copyfile(self.exe, self.cwd / name)
        (self.cwd / name).chmod(0o755)
        self.env["PATH"] = os.pathsep.join((".", str(self.cwd), str(self.history)))
        self.fake(executable=name)
        result = self.cli(*RUN, code=2)
        self.assertEqual(result["parts"][0]["attempts"], 2)
        for error in result["parts"][0]["attemptErrors"]:
            self.assertIn("PATH", error)
            self.assertIn(name, error)

    def test_explicit_relative_path_does_not_require_path_search(self):
        # Both directories are on the same temporary volume.
        self.fake(executable="../bin/runner.exe")
        result = self.cli(*RUN, "--dry-run")
        command = Path(result["parts"][0]["command"][0])
        self.assertTrue(command.is_absolute())
        self.assertEqual(command.resolve(), self.root / "bin" / "runner.exe")

    def test_timeout_stops_children_holding_both_pipes(self):
        self.fake()
        start = time.monotonic()
        result = self.cli(*RUN, "--model", "tree-timeout", "--timeout-seconds", "1", code=2)
        elapsed = time.monotonic() - start
        self.assertLess(elapsed, 4.5)  # two 1-second attempts, including CLI startup
        part = result["parts"][0]
        self.assertEqual(part["attempts"], 2)
        self.assertEqual(len(part["attemptErrors"]), 2)
        for error in part["attemptErrors"]:
            self.assertIn("時間切れ", error)
        time.sleep(1.7)
        for attempt in (1, 2):
            self.assertEqual((self.history / f"child-{attempt}").read_bytes(), b"started")
        logs = list(Path(result["workDir"]).rglob("failure-*.log"))
        self.assertEqual(len(logs), 2)
        for path in logs:
            self.assertIn(b"child ready", path.read_bytes())

    def test_failed_calls(self):
        self.fake()
        for model, problem in (
            ("malformed", "REVISED"),
            ("failure", "終了コード 5"),
            ("timeout", "時間切れ"),
        ):
            with self.subTest(model=model):
                report = self.cli(*RUN, "--model", model, "--timeout-seconds", "1", code=2)
                self.assertEqual(report["status"], "error")
                self.assertNotIn("revised", report)
                self.assertEqual(len(report["parts"][0]["errors"]), 2)
                self.assertIn(problem, report["parts"][0]["errors"][0])
        self.fake(executable="missing-polishing-executable")
        report = self.cli(*RUN, code=2)
        self.assertEqual(report["failedParts"], ["part01"])
        self.assertEqual(report["parts"][0]["attempts"], 2)

    def test_existing_output(self):
        answer = self.cwd / "answer"
        answer.write_bytes(b"=====REVISED=====\nabc\n=====QUESTIONS=====\nnone\n=====END=====\n")
        out = self.cwd / "out"
        out.mkdir()
        (out / "questions.md").write_bytes(b"keep")
        self.cli("check", "--source", self.draft, "--answer", answer, "--out-dir", out, code=2)
        self.assertEqual((out / "questions.md").read_bytes(), b"keep")
        self.assertFalse((out / "revised.md").exists())

    def test_windows_length(self):
        with self.assertRaisesRegex(ValueError, "--max-chars"):
            check_windows_length(["example", "🍎" * 17000])
