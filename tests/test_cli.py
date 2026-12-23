import contextlib
import functools
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fake_provider import FakeBackend
from tkn_genai_bridge import Runtime

from tkn_japanese_clarify import cli, context, provider
from tkn_japanese_clarify.config import RELATIVE

SCHEMA = 'schema_version: "3.1.0"\n'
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
RUN = [*REQUEST, "--genai-profile", "codex-default"]
BUILTIN = ["codex-default", "claude-default", "copilot-default", "antigravity-default"]


class CliTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, Path.cwd())  # runs before the folder is removed
        self.root = Path(tmp.name)
        self.cwd = self.root / "work"
        self.home = self.root / "home"
        for folder in (self.cwd, self.home):
            folder.mkdir()
        self.user = self.home / RELATIVE
        self.local = self.cwd / RELATIVE
        self.draft = self.cwd / "draft.md"
        self.draft.write_bytes("古い説明です。123\n".encode())
        self.backend = FakeBackend()
        self.env = {"USERPROFILE": str(self.home), "HOME": str(self.home)}
        for patcher in (
            patch.dict(os.environ, self.env),
            patch.object(tempfile, "tempdir", tmp.name),
            # Every generation in these tests goes to the fake backend.
            patch.object(provider, "Runtime", functools.partial(Runtime, backend=self.backend)),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def invoke(self, *args, code=0, cwd=None):
        before = self.draft.read_bytes()
        os.chdir(cwd or self.cwd)
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            result = cli.main([str(arg) for arg in args])
        self.assertEqual(before, self.draft.read_bytes())
        self.assertEqual(code, result, (stdout.getvalue(), stderr.getvalue()))
        self.assertNotIn("\033", stderr.getvalue())
        return stdout.getvalue(), stderr.getvalue()

    def cli(self, *args, **kwargs):
        return json.loads(self.invoke(*args, **kwargs)[0])

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((SCHEMA + text + "\n").encode())

    def test_installed_command(self):
        exe = Path(sys.executable).with_name(
            "tkn-japanese-clarify.exe" if os.name == "nt" else "tkn-japanese-clarify"
        )
        for args, expected in (
            (["--help"], "--json"),
            (["--version"], "tkn-japanese-clarify "),
            (["config", "init", "--dry-run"], "接続先"),
        ):
            done = subprocess.run(
                [exe, *args],
                cwd=self.cwd,
                capture_output=True,
                encoding="utf-8",
                env={**os.environ, "PYTHONIOENCODING": "cp932"},
                check=True,
                timeout=60,
            )
            self.assertIn(expected, done.stdout)

    def test_init_and_console(self):
        self.assertIn(f"user_config={self.user}", self.invoke("config", "list")[0])
        self.assertEqual("", self.invoke("-q", "config", "list")[1])
        self.assertIn("[DEBUG]", self.invoke("config", "list", "-v")[1])
        self.assertEqual(self.cli("config", "init", "--dry-run", "--json")["result"], "planned")
        self.assertFalse(self.user.exists())
        self.assertIn("[SUCCESS]", self.invoke("config", "init")[1])
        self.assertTrue(self.user.read_bytes().startswith(SCHEMA.encode()))
        self.assertEqual(self.cli("config", "init", "--json")["result"], "unchanged")
        self.user.write_bytes(SCHEMA.encode())
        self.assertFalse(self.cli("config", "init", "--json", code=2)["written"])
        self.assertEqual(self.user.read_bytes(), SCHEMA.encode())

    def test_no_profile_is_chosen_for_the_user(self):
        listed = self.cli("config", "list", "--json")
        self.assertIsNone(listed["genai_profile"])
        self.assertIsNone(listed["connection"])
        self.assertEqual(list(listed["genai_profiles"]), BUILTIN)
        # codex exec always sends the user's AGENTS.md; the isolated thread does not.
        self.assertEqual(listed["genai_profiles"]["codex-default"]["cli"], {"codex_isolated": True})
        for args in (REQUEST, [*REQUEST, "--dry-run"], [*REQUEST, "--model", "x"]):
            error = self.cli(*args, code=2)["errors"][0]
            for text in ("--genai-profile", str(self.user), *BUILTIN):
                self.assertIn(text, error)
        self.assertEqual([], self.backend.calls)

    def test_five_layers(self):
        self.write(self.user, "max_chars: 42\njobs: 2\ngenai_profile: copilot-default")
        self.write(self.local, "max_chars: 48\ngenai_profiles: {copilot-default: {model: local}}")
        extra = self.cwd / "extra.yaml"
        extra.write_bytes(b'schema_version: "3.0.9"\nmax_chars: 54\n')
        base = ["config", "list", "--json"]
        self.assertEqual(len(self.cli(*base, cwd=self.home)["loaded"]), 1)
        self.assertEqual(self.cli(*base)["max_chars"], 48)
        self.assertEqual(self.cli(*base, "--config", extra)["max_chars"], 54)
        options = ["--model", "cli", "--max-chars", "60", "--reasoning-effort", "high"]
        result = self.cli(*base, "--config", extra, *options, "--timeout-seconds", "9")
        self.assertEqual([s["source"] for s in result["loaded"]], ["user", "workspace", "--config"])
        self.assertEqual(result["schema_version"], "3.1.0")
        self.assertEqual(result["supported_schema_versions"], ">=3.0.0,<3.2.0")
        self.assertEqual((result["max_chars"], result["jobs"]), (60, 2))
        self.assertEqual(result["genai_profile"], "copilot-default")
        connection = result["connection"]
        self.assertEqual(connection["provider"], "github-copilot")
        self.assertEqual(connection["model"], "cli")
        self.assertEqual(connection["reasoning_effort"], "high")
        self.assertEqual(connection["timeout_seconds"], 9)
        sources = result["sources"]
        self.assertEqual(sources["jobs"], "user")
        self.assertEqual(sources["connection"]["model"], "--model")
        self.assertEqual(sources["connection"]["provider"], "default")
        self.assertEqual(sources["genai_profiles"]["copilot-default"]["model"], "workspace")

    def test_workspace_can_only_select_and_tune_a_profile(self):
        self.write(self.user, "genai_profiles: {mine: {provider: codex}}")
        for key, setting in (
            ("genai_profiles.mine.cli", "genai_profiles: {mine: {cli: {executable: ./x.exe}}}"),
            ("genai_profiles.mine.provider", "genai_profiles: {mine: {provider: claude-code}}"),
            ("genai_profiles.mine.local_only", "genai_profiles: {mine: {local_only: false}}"),
            (
                "genai_profiles.mine.azure",
                "genai_profiles: {mine: {azure: {endpoint: https://example.com/openai/v1}}}",
            ),
            ("genai_profiles.other.provider", "genai_profiles: {other: {provider: codex}}"),
        ):
            with self.subTest(setting=setting):
                self.write(self.local, setting)
                # Even a higher priority file must not hide a forbidden workspace setting.
                report = self.cli(*RUN, "--config", self.user, code=2)
                for text in (key, str(self.local), "~/.tkn/japanese_clarify/config.yaml"):
                    self.assertIn(text, report["errors"][0])
        self.assertEqual([], self.backend.calls)
        self.write(self.local, "genai_profile: mine\ngenai_profiles: {mine: {model: local}}")
        result = self.cli("config", "list", "--json")
        self.assertEqual(result["sources"]["genai_profile"], "workspace")
        self.assertEqual(result["connection"]["model"], "local")

    def test_items_inside_a_profile_are_kept(self):
        self.write(
            self.user, "genai_profiles: {codex-default: {cli: {executable: C:/bin/codex.exe}}}"
        )
        cli = self.cli("config", "list", "--json", "--genai-profile", "codex-default")["connection"]
        self.assertEqual(cli["cli"], {"executable": "C:/bin/codex.exe", "codex_isolated": True})
        self.write(self.user, "genai_profiles: {codex-default: {cli: {codex_isolated: false}}}")
        cli = self.cli("config", "list", "--json", "--genai-profile", "codex-default")["connection"]
        self.assertEqual(cli["cli"], {"executable": None, "codex_isolated": False})

    def test_invalid_layer_is_not_hidden(self):
        self.local.parent.mkdir(parents=True)
        for bad in (
            "",
            "schema_version: 3.0.0",
            'schema_version: "3.2.0"',
            'schema_version: "2.0.0"',
            "schema_version: []",
            SCHEMA + "jobs: true",
            SCHEMA + "jobs: 0",
            SCHEMA + "context_max_chars: -1",
            SCHEMA + "unknown: x",
            SCHEMA + "jobs: 1\njobs: 2",
            SCHEMA + "genai_profile: 1",
            SCHEMA + "genai_profiles: []",
            SCHEMA + "genai_profiles: {codex-default: {unknown: x}}",
            SCHEMA + "genai_profiles: {codex-default: {model: 6}}",
            SCHEMA + "genai_profiles: {codex-default: {reasoning_effort: x}}",
            SCHEMA + "genai_profiles: {new: {model: x}}",
            SCHEMA + "rules_profile: 1",
            SCHEMA + "rules_profile: unknown",
            SCHEMA + "rules_profiles: []",
            SCHEMA + "rules_profiles: {mine: [a.md]}",
            SCHEMA + "rules_profiles: {mine: {}}",
            SCHEMA + "rules_profiles: {mine: {files: []}}",
            SCHEMA + "rules_profiles: {mine: {files: [1]}}",
            SCHEMA + "rules_profiles: {mine: {files: [a.md], x: 1}}",
        ):
            with self.subTest(bad=bad):
                self.local.write_bytes(bad.encode())
                report = self.cli("config", "list", "--json", "--jobs", "4", code=2)
                self.assertIn(str(self.local), report["errors"][0])
        self.local.unlink()
        for flags in (
            ("--config", "missing"),
            ("--genai-profile", "unknown"),
            ("--max-chars", "-1"),
            ("--genai-profile", "codex-default", "--timeout-seconds", "0"),
        ):
            self.assertTrue(self.cli("config", "list", "--json", *flags, code=2)["errors"])

    def test_config_errors_name_the_file_and_the_reason(self):
        self.user.parent.mkdir(parents=True)
        profile = "genai_profiles: {codex-default: "
        for text, version, reason in (
            ("", None, {"code": "schema_version_missing"}),
            ("jobs: 1", None, {"code": "schema_version_missing"}),
            ("schema_version: 2.0", "2.0", {"code": "schema_version_invalid"}),
            ('schema_version: "2.0"', "2.0", {"code": "schema_version_invalid"}),
            ('schema_version: ""', "", {"code": "schema_version_invalid"}),
            ('schema_version: "1.x"', "1.x", {"code": "schema_version_invalid"}),
            ("schema_version: []", None, {"code": "schema_version_invalid"}),
            ('schema_version: "1.0.0"', "1.0.0", {"code": "schema_version_unsupported"}),
            ('schema_version: "3.2.0"\nx: 1', "3.2.0", {"code": "schema_version_unsupported"}),
            (SCHEMA + "x: 1", "3.1.0", {"code": "unknown_key", "key": "x"}),
            (
                SCHEMA + profile + "{x: 1}}",
                "3.1.0",
                {"code": "unknown_key", "key": "genai_profiles.codex-default.x"},
            ),
            (
                SCHEMA + profile + "{cli: {x: 1}}}",
                "3.1.0",
                {"code": "unknown_key", "key": "genai_profiles.codex-default.cli.x"},
            ),
            (
                SCHEMA + profile + "{schema_version: 3.0.0}}",
                "3.1.0",
                {"code": "unknown_key", "key": "genai_profiles.codex-default.schema_version"},
            ),
            (SCHEMA + "jobs: 0", None, None),
        ):
            with self.subTest(text=text):
                self.user.write_bytes(text.encode())
                where = {
                    "path": str(self.user),
                    "schema_version": version,
                    "supported_schema_versions": ">=3.0.0,<3.2.0",
                }
                for command in (("config", "list", "--json"), RUN):
                    report = self.cli(*command, code=2)
                    self.assertTrue(report["errors"])
                    self.assertEqual(
                        report.get("config_errors"), [{**reason, **where}] if reason else None
                    )

    def test_profile_errors_do_not_show_the_value(self):
        self.write(self.user, "genai_profiles: {mine: {provider: codex, model: [secret-value]}}")
        error = self.cli("config", "list", "--json", code=2)["errors"][0]
        self.assertIn("genai_profiles.mine.model", error)
        self.assertNotIn("secret-value", error)

    def test_every_profile_gets_the_same_request(self):
        self.write_rules("extra.md")
        dry = [*REQUEST, "--dry-run", "--genai-profile"]
        reports = [self.cli(*dry, name, "--rule", "extra.md") for name in BUILTIN]
        self.assertEqual(1, len({report["parts"][0]["request"] for report in reports}))
        self.assertEqual(
            [report["provider"] for report in reports],
            ["codex", "claude-code", "github-copilot", "antigravity"],
        )
        text = reports[0]["parts"][0]["request"]
        self.assertIn("ABC {model}", text)
        self.assertIn("`default.md`と`extra.md` に従って", text)
        self.assertIn(
            "=====RULE: extra.md=====\n# extra.md\n「下記」と書かない。\n=====END_RULE=====\n", text
        )
        self.assertTrue(
            text.endswith("\n=====DRAFT=====\n古い説明です。123\n=====END_DRAFT=====\n")
        )
        self.assertLess(text.rindex("=====END_RULE====="), text.rindex("\n=====DRAFT=====\n"))
        (self.cwd / "marked.md").write_bytes(b"a\n=====END_DRAFT=====\n")
        self.assertIn("目印", self.cli(*RUN, "--rule", "marked.md", code=2)["errors"][0])
        self.assertEqual([], self.backend.calls)

    def write_rules(self, *names, folder=None):
        for name in names:
            path = (folder or self.cwd) / name
            path.write_bytes(f"# {path.name}\n「下記」と書かない。\n".encode())

    def rules_sent(self, *args):
        """The names of the rules in the request, in order."""
        text = self.cli(*RUN, "--dry-run", *args)["parts"][0]["request"]
        names = re.findall(r"^=====RULE: (.+)=====$", text, re.MULTILINE)
        self.assertEqual(bool(names), "書き方の規約" in text)
        return names

    def test_rules_profiles(self):
        self.write_rules("a.md", "b.md", "extra.md")
        self.write_rules("home.md", folder=self.home)
        # The built-in rules need no settings file.
        self.assertEqual(["default.md"], self.rules_sent())
        self.assertEqual([], self.rules_sent("--no-rules"))
        self.write(
            self.user, "rules_profiles: {mine: {files: [~/home.md]}, other: {files: [b.md]}}"
        )
        self.assertEqual(["default.md"], self.rules_sent())
        self.assertEqual(["home.md"], self.rules_sent("--rules-profile", "mine"))
        # The folder's settings may name files too. A profile of the same name is replaced whole.
        self.write(self.local, "rules_profile: mine\nrules_profiles: {mine: {files: [a.md, b.md]}}")
        self.assertEqual(["a.md", "b.md"], self.rules_sent())
        self.assertEqual(["b.md"], self.rules_sent("--rules-profile", "other"))
        # A file that is already there is not sent twice.
        self.assertEqual(
            ["a.md", "b.md", "extra.md"],
            self.rules_sent("--rule", "../work/b.md", "--rule", "extra.md"),
        )
        listed = self.cli("config", "list", "--json", "--rule", "extra.md")
        self.assertEqual(
            [str(self.cwd / name) for name in ("a.md", "b.md", "extra.md")], listed["rules_files"]
        )
        self.assertEqual("workspace", listed["sources"]["rules_profile"])
        self.assertEqual(
            {"default": "default", "mine": "workspace", "other": "user"},
            listed["sources"]["rules_profiles"],
        )
        self.write(self.local, "rules_profile:\nrules_profiles: {default: {files: [gone.md]}}")
        self.assertEqual([], self.rules_sent())
        self.assertEqual(["extra.md"], self.rules_sent("--rule", "extra.md"))
        error = self.cli(*RUN, "--rules-profile", "default", code=2)["errors"][0]
        self.assertIn(f"規約が見つかりません: {self.cwd / 'gone.md'}", error)
        error = self.cli(*RUN, "--rules-profile", "typo", code=2)["errors"][0]
        for text in ("typo", "--rules-profile", "default, mine, other", str(self.user)):
            self.assertIn(text, error)
        for flags in (("--rule", "a.md"), ("--rules-profile", "mine")):
            self.assertIn("--no-rules", self.cli(*RUN, "--no-rules", *flags, code=2)["errors"][0])
        self.assertEqual([], self.backend.calls)

    def test_dry_run_and_existing_folder(self):
        report = self.cli(*RUN, "--dry-run", "--work-dir", "new")
        self.assertTrue(report["dryRun"])
        self.assertFalse((self.cwd / "new").exists())
        self.cli(*RUN, "--work-dir", ".", code=2)
        self.assertEqual([], self.backend.calls)

    def test_single_then_check(self):
        report = self.cli(*RUN, "--model", "normal", "--reasoning-effort", "low")
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["genaiProfile"], "codex-default")
        self.assertEqual((report["provider"], report["model"]), ("codex", "normal"))
        self.assertEqual(report["parts"][0]["responseModel"], "fake-model-1")
        self.assertTrue(report["hasQuestions"])
        self.assertEqual(Path(report["questions"]).read_bytes(), "- 読み手は誰？\n".encode())
        self.assertEqual(Path(report["revised"]).read_bytes(), "新しい説明です。123\n".encode())
        profile, request = self.backend.calls[0]
        self.assertEqual((profile.model, profile.reasoning_effort), ("normal", "low"))
        part = Path(report["parts"][0]["folder"])
        self.assertEqual((part / "request.md").read_bytes(), request.prompt.encode())
        record = json.loads((part / "generation-1.json").read_text(encoding="utf-8"))
        self.assertEqual((record["status"], record["profile_name"]), ("succeeded", "codex-default"))
        self.assertEqual(
            self.cli("check", "--source", self.draft, "--revised", report["revised"])["status"],
            "ok",
        )
        self.assertEqual(self.cli(*RUN, "--model", "changed")["status"], "review")

    def test_split_keeps_newlines_and_bom(self):
        draft = "\ufeff# 題\r\n古い説明。\r\n\r\n  ## 次\r\n古い手順。"
        self.draft.write_bytes(draft.encode())
        report = self.cli(*RUN, "--max-chars", "1", "--work-dir", "new")
        self.assertEqual(report["status"], "ok")
        self.assertEqual(
            Path(report["revised"]).read_bytes(), draft.replace("古い", "新しい").encode()
        )
        self.assertEqual(
            Path(report["questions"]).read_text(encoding="utf-8").count("読み手は誰？"), 2
        )
        self.assertEqual(Path(report["draft"]).read_bytes(), self.draft.read_bytes())
        # The text that is sent has neither a BOM nor CR: a pipe would double them on Windows.
        for _, request in self.backend.calls:
            self.assertNotRegex(request.prompt, "[\r\ufeff]")

    def contexts_sent(self, *args):
        """The context of each part, or None, from what would be sent."""
        found = []
        for part in self.cli(*RUN, "--dry-run", *args)["parts"]:
            text = part["request"]
            match = re.search(
                r"^=====CONTEXT=====\n(.*)^=====END_CONTEXT=====$", text, re.MULTILINE | re.DOTALL
            )
            self.assertEqual(bool(match), "参照用の文章" in text)
            self.assertEqual(bool(match), "表）と、参照用の文章から" in text)
            self.assertNotIn("{context}", text)
            found.append(match and match[1])
            self.assertEqual(len(match[1]) if match else 0, part["contextChars"])
        return found

    def test_each_part_gets_the_rest_of_the_source(self):
        draft = "\ufeff# 題\r\n冒頭。\r\n\r\n## 二\r\n中。\r\n\r\n## 三\r\n末尾。"
        self.draft.write_bytes(draft.encode())
        mark = "=====DRAFT_POSITION=====\n"
        self.assertEqual(
            [
                f"{mark}## 二\n中。\n\n## 三\n末尾。\n",
                f"# 題\n冒頭。\n\n{mark}## 三\n末尾。\n",
                f"# 題\n冒頭。\n\n## 二\n中。\n\n{mark}",
            ],
            self.contexts_sent("--max-chars", "1"),
        )
        self.assertEqual([None], self.contexts_sent())
        none = [None] * 3
        self.assertEqual(none, self.contexts_sent("--max-chars", "1", "--context-max-chars", "0"))
        self.write(self.user, "max_chars: 1\ncontext_max_chars: 0")
        self.assertEqual(none, self.contexts_sent())

    def test_context_file(self):
        self.draft.write_bytes("## 二\n古い。\n".encode())
        document = self.cwd / "document.md"
        options = ("--context", document)
        document.write_bytes(
            "# 題\r\n冒頭。\r\n\r\n## 二\r\n古い。\r\n\r\n## 三\r\n末尾。\r\n".encode()
        )
        self.assertEqual(
            ["# 題\n冒頭。\n\n=====DRAFT_POSITION=====\n\n## 三\n末尾。\n"],
            self.contexts_sent(*options),
        )
        self.assertEqual([None], self.contexts_sent(*options, "--context-max-chars", "0"))
        # Part of a longer line is not the source.
        document.write_bytes("# 題\n冒頭。\n## 二\n古い。続き\n".encode())
        stdout, stderr = self.invoke(*RUN, "--dry-run", *options)
        self.assertIn(
            "続き\n\n=====DRAFT_POSITION=====\n", json.loads(stdout)["parts"][0]["request"]
        )
        self.assertIn("元の文章が見つかりません", stderr)
        document.write_bytes("## 二\n古い。\n\n## 二\n古い。\n".encode())
        self.assertIn("2か所", self.invoke(*RUN, "--dry-run", *options)[1])
        source = self.draft.read_bytes()
        self.draft.write_bytes("同じ。\n同じ。\n".encode())
        document.write_bytes("同じ。\n同じ。\n同じ。\n".encode())
        self.assertIn("2か所", self.invoke(*RUN, "--dry-run", *options)[1])
        self.draft.write_bytes(source)
        # The source alone has nothing around it.
        self.assertEqual([None], self.contexts_sent("--context", self.draft))
        for data, problem in (
            (b"=====CONTEXT=====\n", "目印"),
            (b"\xef\xbb\xbf=====CONTEXT=====\n", "目印"),
            ("題".encode("cp932"), "UTF-8"),
            (None, "見つかりません"),
        ):
            with self.subTest(problem=problem):
                document.unlink()
                if data is not None:
                    document.write_bytes(data)
                self.assertIn(problem, self.cli(*RUN, *options, code=2)["errors"][0])
                document.touch()
        self.assertEqual([], self.backend.calls)

    def test_a_long_context_keeps_what_is_near(self):
        body = "あ" * 98 + "\n"
        self.draft.write_bytes("".join(f"# {i}\n{body}" for i in range(9)).encode())
        # 103 characters a section. Three are kept, then all headings, and one more section fits.
        text = self.contexts_sent("--max-chars", "1", "--context-max-chars", "460")[5]
        full = [i for i in range(9) if f"# {i}\n{body}" in text]
        self.assertEqual([0, 3, 4, 6], full)
        for i in (1, 2, 7, 8):
            self.assertIn(f"# {i}\n\n（省略）\n", text)
        self.assertNotIn("# 5", text)
        # The headings count too.
        self.draft.write_bytes("".join(f"## 見出し{i}\nあ\n" for i in range(100)).encode())
        for text in self.contexts_sent("--max-chars", "1", "--context-max-chars", "100"):
            self.assertLessEqual(len(text), 100 + len("=====DRAFT_POSITION=====\n（省略）\n\n" * 2))
            self.assertIn("（省略）\n\n", text)
            self.assertNotIn("（省略）\n\n（省略）", text)
        # A single long neighbour may use all of the limit.
        self.draft.write_bytes(f"# 前\n{'あ' * 900}\n# 中\n中。\n".encode())
        text = self.contexts_sent("--max-chars", "10", "--context-max-chars", "400")[1]
        self.assertGreater(text.count("あ"), 370)
        # Neighbours that are too long keep the side next to the part, and their heading.
        lines = "\n".join(f"{i:03}行" for i in range(100)) + "\n"
        self.draft.write_bytes(f"# 前\n{lines}# 中\n中。\n# 後\n{lines}".encode())
        text = self.contexts_sent("--max-chars", "10", "--context-max-chars", "160")[1]
        before, after = text.split("=====DRAFT_POSITION=====\n")
        self.assertTrue(before.startswith("# 前\n\n（省略）\n…") and before.endswith("099行\n"))
        self.assertTrue(after.startswith("# 後\n000行\n") and after.endswith("…\n（省略）\n"))
        near = "あ" * 200 + "直前。\n"
        self.assertTrue(
            context.clip(f"見出し\n---\n{near}", 60, keep_end=True).startswith("見出し\n---\n")
        )
        text = context.clip(f"# {'長' * 80}\n{near}", 60, keep_end=True)
        self.assertTrue(text.endswith("直前。\n") and "長" not in text)
        # Cutting a line must not leave a mark alone on it.
        mark = "=====DRAFT====="
        for size in range(60, 100):
            self.assertFalse(provider.has_mark(context.clip("あ" * 99 + mark, size, keep_end=True)))
            self.assertFalse(
                provider.has_mark(context.clip(mark + "あ" * 99, size - 40, keep_end=False))
            )

    def test_a_copied_sentence_of_the_context_is_reported(self):
        near = "この節では、利用者が最初に設定ファイルを作る手順を説明する。"
        self.draft.write_bytes(f"# 題\n{near}\n\n## 次\n古い。\n{near[:9]}\n".encode())
        self.assertEqual("ok", self.cli(*RUN, "--max-chars", "1")["status"])
        report = self.cli(*RUN, "--max-chars", "1", "--model", "copies")
        self.assertEqual("review", report["status"])
        self.assertEqual(
            [[], [f"the text has a sentence of the context: {near}"]],
            [[text for text in part["warnings"] if "context" in text] for part in report["parts"]],
        )

    def test_only_title_and_description_of_the_frontmatter_are_sent(self):
        front = (
            '---\r\ntitle: "題: 1"\r\ndescription: |\r\n  説明の\r\n  =====DRAFT=====\r\n'
            "source: file:///C:/path/to/secret\r\ncreated: 2026-99-99\r\n--- \r\n\r\n"
        )
        for bom in ("", "\ufeff"):
            draft = f"{bom}{front}# 題\r\n古い説明。\r\n\r\n## 次\r\n古い手順。"
            self.draft.write_bytes(draft.encode())
            report = self.cli(*RUN, "--max-chars", "1")
            self.assertEqual("ok", report["status"], report)
            self.assertEqual(2, len(report["parts"]))
            self.assertEqual(
                draft.replace("古い", "新しい").encode(), Path(report["revised"]).read_bytes()
            )
        for _, request in self.backend.calls:
            self.assertIn("- 文書の題名：題: 1\n", request.prompt)
            self.assertIn("- 文書の説明：説明の =====DRAFT=====\n", request.prompt)
            self.assertIn("参照用の文章と、文書の題名・説明から", request.prompt)
            for private in ("secret", "source:", "2026-99-99"):
                self.assertNotIn(private, request.prompt)

    def request_sent(self, text, *args):
        self.draft.write_bytes(text.encode())
        stdout, stderr = self.invoke(*RUN, "--dry-run", *args)
        return json.loads(stdout)["parts"][0]["request"], stderr

    def test_frontmatter_without_a_title_or_not_readable(self):
        for front, title, warned in (
            ("---\nid: secret\n---\n", None, False),
            ("---\n---\n", None, False),
            ("---\ntitle:\ndescription: null\n---\n", None, False),
            ("---\ntitle: [secret]\n---\n", None, False),
            ("---\ntitle: 2026-01-01\nid: secret\n---\n", "2026-01-01", False),
            ("---\ntitle: {{secret}}: x\n---\n", None, True),
            ("---\nid:secret\n---\n", None, True),
            ("---\n  private: [secret\n---\n", None, True),
            ("---\n{title: 題名, private: [secret}\n---\n", None, True),
            ("---\n- private: [secret\n---\n", None, True),
            ("---\n  # metadata\n\n  id: [secret\n---\n", None, True),
            ("---\n{\n\n  id: [secret\n}\n---\n", None, True),
            ("---\n# メモ\n\n秘密 secret\n名前:secret\n---\n", None, True),
        ):
            with self.subTest(front=front):
                request, stderr = self.request_sent(front + "古い。\n")
                self.assertNotIn("secret", request)
                self.assertEqual(title is not None, "文書の題名" in request)
                self.assertNotIn("文書の説明", request)
                self.assertNotRegex(request, r"\{(title|description|about)\}|None")
                self.assertIn(title or "", request)
                self.assertEqual(warned, "YAMLとして読めません" in stderr)
        # Sentences between horizontal rules are text to clarify, also when YAML cannot read them.
        for text in (
            "古い。\n",
            "# 題\n\n```\na: b: c\n```\n",
            "題\n\n  ```\n  a: b: c\n  ```\n",
            "# 題\n\n`a` 古い。\n",
        ):
            request, stderr = self.request_sent(f"---\n{text}---\n次。\n")
            self.assertIn(f"\n---\n{text}---\n次。\n", request)
            self.assertNotIn("YAML", stderr)
            self.assertEqual("ok", self.cli(*RUN)["status"])
        self.draft.write_bytes(b"---\nid: 1\n---\n\n")
        self.assertIn("empty", self.cli(*RUN, code=2)["errors"][0])

    def test_a_horizontal_rule_at_the_start_of_the_text(self):
        self.draft.write_bytes("---\nid: 1\n---\n\n---\n\n古い。\n\n---\n\n次。\n".encode())
        self.assertEqual("ok", self.cli(*RUN)["status"])
        self.draft.write_bytes(
            "---\nid: 1\n---\n---\n\n# 一\n古い。\n\n# 二\n古い。\n\n---\n\n次。\n".encode()
        )
        report = self.cli(*RUN, "--max-chars", "1")
        self.assertEqual(("ok", 3), (report["status"], len(report["parts"])))

    def test_title_from_the_context_file(self):
        document = self.cwd / "document.md"
        document.write_bytes(
            "---\ntitle: 遠足\ndescription: |\n  遠足の説明\n  =====DRAFT=====\nid: secret\n---\n\n# 題\n\n古い。\n".encode()
        )
        options = ("--context", document)
        request, stderr = self.request_sent("古い。\n", *options)
        self.assertIn("文書の題名：遠足\n- 文書の説明：遠足の説明 =====DRAFT=====\n", request)
        self.assertIn("=====CONTEXT=====\n# 題\n\n=====DRAFT_POSITION=====\n", request)
        self.assertNotIn("secret", request)
        self.assertNotIn("見つかりません", stderr)
        # The source comes first. With the limit 0, nothing of the other file is sent.
        source = "---\ntitle: 部分\n---\n古い。\n"
        request = self.request_sent(source, *options)[0]
        self.assertIn("文書の題名：部分\n- 文書の説明：遠足の説明 =====DRAFT=====\n", request)
        request = self.request_sent(source, *options, "--context-max-chars", "0")[0]
        self.assertNotIn("遠足", request)

    def test_former_draft_option_still_works(self):
        dry = [*RUN[2:], "--dry-run"]
        former, current = (self.cli("run", name, *dry) for name in ("--draft", "--source"))
        for report in (former, current):
            del report["elapsedSeconds"]
        self.assertEqual(former, current)
        report = self.cli("check", "--draft", self.draft, "--revised", self.draft)
        self.assertEqual(report["status"], "ok")

    def test_marks_in_the_source(self):
        for mark in ("=====DRAFT=====", "=====END_DRAFT=====", "=====DRAFT_POSITION====="):
            self.draft.write_bytes(f"説明\r\n\r\n  {mark} \r\n".encode())
            for extra in (["--dry-run"], ["--work-dir", "out"]):
                with self.subTest(mark=mark, extra=extra):
                    self.assertIn("目印", self.cli(*RUN, *extra, code=2)["errors"][0])
        self.assertFalse((self.cwd / "out").exists())
        self.assertEqual([], self.backend.calls)
        # Marks inside a line, and the former answer marks, are ordinary text.
        self.draft.write_bytes("古い説明。\n\n- `=====DRAFT=====`\n\n=====REVISED=====\n".encode())
        report = self.cli(*RUN)
        self.assertEqual("ok", report["status"])
        self.assertIn("=====REVISED=====", Path(report["revised"]).read_text(encoding="utf-8"))

    def test_parts_not_started_are_not_sent_after_a_fatal_error(self):
        self.draft.write_bytes("# 一\n古い。\n\n## 二\n古い。\n\n## 三\n古い。\n".encode())
        options = ["--model", "fatal", "--max-chars", "1", "--jobs", "1"]
        result = self.cli(*RUN, *options, code=2)
        self.assertIn("続けられないエラー", result["errors"][0])
        self.assertEqual(1, len(self.backend.calls))

    def test_failure_diagnostics_stay_local(self):
        stdout, stderr = self.invoke(*RUN, "--model", "failure", code=2)
        result = json.loads(stdout)
        for secret in ("login required", "利用制限"):
            self.assertNotIn(secret, stdout + stderr)
        errors = result["parts"][0]["attemptErrors"]
        logs = sorted(Path(result["workDir"]).rglob("*.log"))
        self.assertEqual(len(logs), 2)
        for path, error in zip(logs, errors, strict=True):
            self.assertIn(str(path), error)
            self.assertIn("process_exit", error)
            text = path.read_text(encoding="utf-8")
            for expected in ("exit_code: 5", "login required", "利用制限"):
                self.assertIn(expected, text)
        records = sorted(Path(result["workDir"]).rglob("generation-*.json"))
        self.assertEqual(len(records), 2)
        self.assertIn('"status": "failed"', records[0].read_text(encoding="utf-8"))

    def test_an_unsaved_record_does_not_send_again(self):
        write_new = provider.write_new

        def full_disk(path, data):
            if path.name.startswith("generation-"):
                raise OSError("no space left")
            write_new(path, data)

        with patch.object(provider, "write_new", full_disk):
            stdout, stderr = self.invoke(*RUN)
        self.assertEqual(json.loads(stdout)["status"], "ok")
        self.assertEqual(1, len(self.backend.calls))
        self.assertIn("記録を保存できませんでした", stderr)
        _, stderr = self.invoke(*RUN, "--model", "bad-name")
        self.assertEqual(2, len(self.backend.calls))
        self.assertIn("記録を保存できませんでした", stderr)

    def test_browser_sign_in_is_shared_by_all_parts(self):
        azure = "provider: azure-openai, model: x, azure: {endpoint: https://example.com/openai/v1"
        self.write(self.user, f"genai_profiles: {{mine: {{{azure}, auth: interactive_browser}}}}}}")
        self.draft.write_bytes("# 一\n古い。\n\n## 二\n失敗。\n\n## 三\n古い。\n".encode())
        made = []

        def runtime(*args, **kwargs):
            made.append(Runtime(*args, backend=self.backend, **kwargs))
            return made[-1]

        with patch.object(provider, "Runtime", runtime):
            report = self.cli(*REQUEST, "--genai-profile", "mine", "--max-chars", "1")
        self.assertEqual(report["failedParts"], ["part02"])
        self.assertEqual(4, len(self.backend.calls))
        self.assertEqual(1, len(made))
        self.write(self.user, f"genai_profiles: {{mine: {{{azure}, auth: token_provider}}}}}}")
        self.assertIn("token_provider", self.cli(*RUN, code=2)["errors"][0])

    def test_argument_error_uses_subcommand_format(self):
        for args in (("run", "--source", "config"), ("-q", "check", "--source", "config")):
            with self.subTest(args=args):
                self.assertEqual(self.cli(*args, code=2)["status"], "error")
        self.assertIn("status=error", self.invoke("config", "list", "--jobs", "x", code=2)[0])
        self.assertEqual(
            self.cli("config", "list", "--json", "--jobs", "x", code=2)["status"], "error"
        )

    def test_retry_success(self):
        report = self.cli(*RUN, "--model", "retry")
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["parts"][0]["attempts"], 2)
        self.assertEqual(len(report["parts"][0]["attemptErrors"]), 1)

    def test_parallel_differences_are_not_hidden_by_join(self):
        self.draft.write_bytes("# 題\n1件\n\n## 次\n2件\n".encode())
        result = self.cli(*RUN, "--model", "parallel", "--max-chars", "1", "--jobs", "2")
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["differences"], {})
        for part in result["parts"]:
            self.assertEqual(part["attempts"], 1)
            self.assertIn("numbers", part["differences"])

    def test_partial_retry_and_fallback(self):
        self.draft.write_bytes("# 題\n古い手順。\n\n## 次\n失敗 古い説明。\n".encode())
        report = self.cli(*RUN, "--max-chars", "1")
        self.assertEqual(report["status"], "review")
        self.assertEqual(report["failedParts"], ["part02"])
        self.assertEqual([p["status"] for p in report["parts"]], ["ok", "error"])
        self.assertEqual([p["attempts"] for p in report["parts"]], [1, 2])
        self.assertEqual(3, len(self.backend.calls))
        self.assertEqual(
            Path(report["revised"]).read_bytes(),
            "# 題\n新しい手順。\n\n## 次\n失敗 古い説明。\n".encode(),
        )

    def test_failed_calls(self):
        for model, problem in (
            ("malformed", "schema_mismatch"),
            ("empty", "empty"),
            ("failure", "process_exit"),
            ("timeout", "時間切れ (7秒)"),
        ):
            with self.subTest(model=model):
                report = self.cli(*RUN, "--model", model, "--timeout-seconds", "7", code=2)
                self.assertEqual(report["status"], "error")
                self.assertNotIn("revised", report)
                self.assertEqual(len(report["parts"][0]["errors"]), 2)
                self.assertIn(problem, report["parts"][0]["errors"][0])

    def test_existing_output(self):
        answer = self.cwd / "answer"
        answer.write_bytes(b'{"revised": "abc", "questions": []}')
        out = self.cwd / "out"
        out.mkdir()
        (out / "questions.md").write_bytes(b"keep")
        self.cli("check", "--source", self.draft, "--answer", answer, "--out-dir", out, code=2)
        self.assertEqual((out / "questions.md").read_bytes(), b"keep")
        self.assertFalse((out / "revised.md").exists())
