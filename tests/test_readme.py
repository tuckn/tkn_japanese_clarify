"""README.md is all that a user reads, so its settings and commands must match the CLI."""

import argparse
import json
import re
import shlex
import textwrap
import tomllib
import typing
from pathlib import Path

import yaml
from cli_case import CliCase
from tkn_genai_bridge import Profile

from tkn_japanese_clarify import cli
from tkn_japanese_clarify.config import OVERRIDES, ROOT, VERSION

REPOSITORY = Path(__file__).resolve().parents[1]
README = (REPOSITORY / "README.md").read_text(encoding="utf-8")
COMMAND = "tkn-japanese-clarify"
# Options of `config list` that are not a setting for one run.
NOT_SETTINGS = {"--help", "--json", "--quiet", "--verbose", "--config"}


def section(title):
    """The text under a heading, up to the next heading of any level."""
    found = re.search(
        rf"^#+ {re.escape(title)}\n(.*?)(?=^#+ |\Z)", README, re.MULTILINE | re.DOTALL
    )
    if found is None:
        raise AssertionError(f"README.md has no heading: {title}")
    return found[1]


def table(title, header):
    """The rows of the table that starts with this header cell, as lists of cells."""
    lines = iter(section(title).splitlines())
    for line in lines:
        if re.match(rf"\| {re.escape(header)} +\|", line):
            next(lines)  # the | --- | line
            rows = []
            for row in lines:
                if not row.startswith("|"):
                    break
                rows.append([cell.strip() for cell in row.strip("|").split("|")])
            return rows
    raise AssertionError(f"README.md has no table {header!r} under {title!r}")


def code(text):
    return re.findall(r"`([^`\n]+)`", text)


def blocks(text, language):
    found = re.findall(rf"^ *```{language}\n(.*?)^ *```$", text, re.MULTILINE | re.DOTALL)
    return [textwrap.dedent(block) for block in found]


def subcommands(parser):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action.choices
    return {}


def options(parser):
    """The option names of a parser and of its commands."""
    names = {name for action in parser._actions for name in action.option_strings}
    return names.union(*map(options, subcommands(parser).values()))


def find_command(words, strict=False):
    """The parser of the command that these words start with. strict refuses an unknown command."""
    parser = cli.parser()
    for word in words:
        if word not in subcommands(parser):
            if strict and subcommands(parser) and not word.startswith("-"):
                raise AssertionError(f"README.md names an unknown command: {word}")
            break
        parser = subcommands(parser)[word]
    return parser


def forms(parser, *names):
    """Every way to call the CLI: each command, once for each option of a required choice."""
    if subcommands(parser):
        return {
            form
            for name, command in subcommands(parser).items()
            for form in forms(command, *names, name)
        }
    choices = [
        action.option_strings[0]
        for group in parser._mutually_exclusive_groups
        if group.required
        for action in group._group_actions
    ]
    return {(*names, choice) for choice in choices} or {names}


def examples(text):
    """The words of each command of this CLI in the shell blocks, without the program name."""
    lines = [shlex.split(line) for block in blocks(text, "shell") for line in block.splitlines()]
    for words in lines:
        # A misspelled program name must not drop the line from the tests.
        if words[0] not in (COMMAND, "uv", "git"):
            raise AssertionError(f"README.md runs an unknown program: {words[0]}")
    return [words[1:] for words in lines if words[0] == COMMAND]


class ReadmeTest(CliCase):
    def test_the_settings_table_names_every_setting_and_its_default(self):
        listed = self.cli("config", "list", "--json")
        found = table("3.4. 設定項目の一覧", "項目")
        rows = {code(row[0])[0]: row for row in found}
        self.assertEqual(len(found), len(rows), "a setting has two rows")
        self.assertEqual(set(listed["sources"]), set(rows))
        for key, (_, _, default, _) in rows.items():
            with self.subTest(key):
                if key == "genai_profiles":
                    self.assertIn(f"組み込みの{len(listed[key])}つ", default)
                elif key == "rules_profiles":
                    self.assertEqual(list(listed[key]), code(default))
                else:
                    value = None if default == "なし" else default.strip("`")
                    expected = listed[key]
                    self.assertEqual(None if expected is None else str(expected), value)

    def test_the_settings_table_names_every_option_for_one_run(self):
        rows = table("3.4. 設定項目の一覧", "項目")
        written = {code(row[0])[0]: set(code(row[1])) for row in rows}
        # The other settings have one option, with their own name.
        expected = {key: {"--" + key.replace("_", "-")} for key in written}
        expected["genai_profiles"] = {"--" + key.replace("_", "-") for key in OVERRIDES}
        expected["rules_profile"].add("--no-rules")
        expected["rules_profiles"] = {"--rule"}
        self.assertEqual(expected, written)
        named = set().union(*written.values())
        listing = {name for name in options(find_command(["config", "list"])) if name[:2] == "--"}
        self.assertEqual(listing - NOT_SETTINGS, named)
        self.assertLessEqual(named, options(find_command(["run"])))

    def test_the_settings_that_the_user_can_change_exist(self):
        # The table in 2.3 leads to the settings, before the full list in 3.4.
        known = {*self.cli("config", "list", "--json")["sources"], *OVERRIDES}
        for row in table("2.3. 設定で変えられること", "変えたいこと"):
            self.assertTrue(code(row[1]), row)
            self.assertLessEqual(set(code(row[1])), known, row)

    def test_the_connection_table_matches_the_bridge(self):
        rows = {code(row[0])[0]: row[1] for row in table("接続先とモデルを決める", "項目")}
        self.assertEqual({"provider", *OVERRIDES}, set(rows))
        providers = typing.get_args(Profile.model_fields["provider"].annotation)
        self.assertEqual(list(providers), code(rows["provider"]))
        seconds = re.search(
            r"組み込みの接続先は(\d+)、自分で足した接続先は(\d+)が既定", rows["timeout_seconds"]
        )
        self.assertIsNotNone(seconds, "README.md does not give the default timeout_seconds")
        builtin = self.cli("config", "list", "--json")["genai_profiles"]
        self.assertEqual({int(seconds[1])}, {p["timeout_seconds"] for p in builtin.values()})
        self.assertEqual(int(seconds[2]), Profile.model_fields["timeout_seconds"].default)

    def test_the_connection_names_are_the_builtin_ones(self):
        # "GitHub Copilot CLI" is the provider github-copilot.
        rows = {
            code(name)[0]: program.lower().removesuffix(" cli").replace(" ", "-")
            for name, program in table("4.1. 動作環境", "接続先の名前")
        }
        builtin = self.cli("config", "list", "--json")["genai_profiles"]
        self.assertEqual({name: items["provider"] for name, items in builtin.items()}, rows)

    def test_the_versions(self):
        written = set(re.findall(r'schema_version: "([^"]+)"', README))
        self.assertEqual({VERSION}, written)
        text = (REPOSITORY / "pyproject.toml").read_text(encoding="utf-8")
        python = tomllib.loads(text)["project"]["requires-python"].removeprefix(">=")
        self.assertIn(f"Python {python}以上", section("4.1. 動作環境"))

    def test_the_yaml_examples_are_valid_settings(self):
        found = blocks(README, "yaml")
        self.assertTrue(found)
        sample = ROOT.joinpath("config.example.yaml").read_text(encoding="utf-8")
        self.user.parent.mkdir(parents=True)
        for example in found:
            with self.subTest(example):
                chooses = "genai_profile" in yaml.safe_load(example)
                if "schema_version" not in example:
                    # A line to fill in in the sample that config init makes.
                    key = example.split(":")[0]
                    self.assertIn(f"\n{key}:\n", sample)
                    example = sample.replace(f"\n{key}:\n", f"\n{example}")
                self.user.write_bytes(example.encode())
                listed = self.cli("config", "list", "--json")
                self.assertEqual(["user"], [entry["source"] for entry in listed["loaded"]])
                self.assertEqual(chooses, listed["connection"] is not None)

    def write_articles(self):
        article = "# 手順\n\n古い説明です。123\n"
        for name in ("article.md", "new-section.md"):
            (self.cwd / name).write_bytes(article.encode())

    def files(self):
        return {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}

    def test_the_command_examples_run(self):
        # In the order of the README, from one folder: a later example uses what an earlier made.
        self.write_articles()
        found = examples(README)
        self.assertTrue(found)
        for args in found:
            with self.subTest(args):
                if args == ["--version"]:
                    with self.assertRaises(SystemExit) as stopped:
                        self.invoke(*args)
                    self.assertEqual(0, stopped.exception.code)
                    continue
                out = self.invoke(*args)[0]
                if args[0] != "config":
                    self.assertEqual("ok", json.loads(out)["status"])

    def test_the_example_to_try_first_sends_nothing(self):
        self.write_articles()
        before = self.files()
        (args,) = examples(section("接続先と依頼文を確かめる"))
        self.invoke(*args)
        self.assertEqual([], self.backend.calls)
        self.assertEqual(before, self.files())
        # The next example is the one that the README warns about.
        (args,) = examples(section("文章を整える"))
        self.invoke(*args)
        self.assertTrue(self.backend.calls)

    def test_the_command_list(self):
        self.write_articles()
        (self.cwd / "answer.json").write_text(
            json.dumps({"revised": "# 手順\n", "questions": []}), encoding="utf-8"
        )
        values = {
            "--source": "article.md",
            "--revised": "new-section.md",
            "--answer": "answer.json",
            "--out-dir": "out",
        }
        written = []
        for _, command, sends, makes in table("3.3. コマンド一覧", "目的"):
            words = shlex.split(code(command)[0])
            with self.subTest(words):
                (form,) = (f for f in forms(cli.parser()) if set(f) <= set(words))
                written.append(form)
                args = [
                    values.get(words[place - 1], "なし") if word == "…" else word
                    for place, word in enumerate(words)
                ]
                if form == ("run",):
                    # No setting chooses one here. One in the README comes later and wins.
                    args[1:1] = ["--genai-profile", "codex-default"]
                before = self.files()
                self.backend.calls.clear()
                self.invoke(*args)
                self.assertEqual(sends != "なし", bool(self.backend.calls))
                self.assertEqual(makes != "なし", before != self.files())
        self.assertEqual(sorted(forms(cli.parser())), sorted(written))

    def test_every_option_in_the_text_exists(self):
        for span in code(README):
            words = span.split()
            if words[0] in ("uv", "python"):
                continue  # they have options of their own
            with self.subTest(span):
                whole = words[0] == COMMAND
                command = find_command(words[whole:], strict=whole)
                # With a command, the option has to be one of that command.
                names = {word for word in words if re.match(r"--?\w", word)}
                self.assertLessEqual(names, options(command))
        # The options in the table of 3.2 are for run.
        rows = table("文章を整える", "引数")
        self.assertLessEqual({code(row[0])[0] for row in rows}, options(find_command(["run"])))
