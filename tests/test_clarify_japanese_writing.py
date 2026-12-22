import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tkn_japanese_clarify import check, cli, split


def run_check(root, *args):
    output = io.StringIO()
    with (
        patch.dict(os.environ, {"USERPROFILE": str(root), "HOME": str(root)}),
        contextlib.redirect_stdout(output),
        contextlib.redirect_stderr(io.StringIO()),
    ):
        code = cli.main(["check", *args])
    return code, json.loads(output.getvalue())


DRAFT = """---
title: "例"
---

## 使い方

`tool run` を実行すると、3件のファイルが [出力先](docs/out.md) に書かれる。

```powershell
tool run --all
```

| 項目 | 値 |
| --- | --- |
| 上限 | 24,000 |
"""


def answer(revised: str, *questions: str) -> str:
    return json.dumps({"revised": revised, "questions": questions}, ensure_ascii=False)


class CheckClarifyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.draft = self.root / "in" / "draft.md"
        self.draft.parent.mkdir()
        self.out = self.root / "out"

    def tearDown(self):
        self.tmp.cleanup()

    def check_files(self, draft: bytes, text: str, out: Path | None = None) -> tuple[int, dict]:
        self.draft.write_bytes(draft)
        path = self.root / "answer.txt"
        path.write_text(text, encoding="utf-8")
        return run_check(
            self.root,
            "--source",
            str(self.draft),
            "--answer",
            str(path),
            "--out-dir",
            str(out or self.out),
        )

    def test_rewording_alone_is_ok(self):
        revised = DRAFT.replace(
            "を実行すると、3件のファイルが", "を実行すると、ファイルが3件、"
        ).replace("## 使い方", "## 使う")
        code, report = self.check_files(DRAFT.encode("utf-8"), answer(revised))
        self.assertEqual(
            (code, report["status"], report["differences"], report["hasQuestions"]),
            (0, "ok", {}, False),
        )
        self.assertEqual((self.out / "revised.md").read_text(encoding="utf-8"), revised)
        self.assertEqual(
            self.draft.read_text(encoding="utf-8"), DRAFT
        )  # the draft is never written

    def test_changed_parts_are_reported(self):
        revised = (
            DRAFT.replace("`tool run`", "`tool start`")
            .replace("3件", "4件")
            .replace("docs/out.md", "docs/o.md")
            .replace("tool run --all", "tool run")
            .replace('title: "例"', 'title: "見本"')
            .replace("## 使い方", "### 使い方")
            .replace("| 上限 | 24,000 |\n", "")
        )
        code, report = self.check_files(
            DRAFT.encode("utf-8"), answer(revised, "「出力先」はどこか")
        )
        self.assertEqual((code, report["status"], report["hasQuestions"]), (0, "review", True))
        differences = report["differences"]
        self.assertEqual(
            set(differences),
            {
                "frontmatter",
                "code_blocks",
                "inline_code",
                "links",
                "numbers",
                "headings",
                "table_rows",
            },
        )
        self.assertEqual(
            differences["inline_code"], {"missing": ["tool run"], "added": ["tool start"]}
        )
        self.assertEqual(differences["links"], {"missing": ["docs/out.md"], "added": ["docs/o.md"]})
        self.assertEqual(differences["numbers"], {"missing": ["24,000", "3"], "added": ["4"]})
        self.assertEqual(differences["headings"], {"missing": ["##"], "added": ["###"]})
        self.assertEqual(
            (self.out / "questions.md").read_text(encoding="utf-8"), "- 「出力先」はどこか\n"
        )

    def test_full_width_digits_and_numbers_in_code_are_not_differences(self):
        draft = "全部で12件ある。`v2` を使う。\n"
        code, report = self.check_files(
            draft.encode("utf-8"), answer("全部で１２件ある。`v2` を使う。\n")
        )
        self.assertEqual((code, report["status"]), (0, "ok"))

    def test_changes_that_are_easy_to_miss_are_reported(self):
        cases = {
            "numbers": (
                "気温は -10℃、範囲は10-20。\n",
                "気温は 10℃、範囲は10-20。\n",
                (["-10"], ["10"]),
            ),
            "links": (
                "[参照](docs/func(x)/old.md)\n\n[a]: docs/a.md\n",
                "[参照](docs/func(x)/new.md)\n\n[a]: docs/b.md\n",
                (
                    ["[a]: docs/a.md", "docs/func(x)/old.md"],
                    ["[a]: docs/b.md", "docs/func(x)/new.md"],
                ),
            ),
            "code_blocks": (
                "- 手順\n\n    ```python\n    enable()\n    ```\n",
                "- 手順\n\n    ```python\n    disable()\n    ```\n",
                None,
            ),
            "inline_code": (
                "次の `tool run\n--all` を使う。\n",
                "次の `tool run\n--one` を使う。\n",
                (["tool run --all"], ["tool run --one"]),
            ),
            "table_rows": (
                "| A \\| B | C |\n",
                "| A | B | C |\n",
                (["2"], ["3"]),
            ),  # columns, not pipes
            "headings": ("題\n===\n\n本文。\n", "題\n---\n\n本文。\n", (["#"], ["##"])),
        }
        for name, (draft, revised, want) in cases.items():
            with self.subTest(case=name):
                code, report = self.check_files(
                    draft.encode("utf-8"), answer(revised), self.root / f"out-{name}"
                )
                self.assertEqual(
                    (code, report["status"], list(report["differences"])), (0, "review", [name])
                )
                if want:
                    self.assertEqual(
                        report["differences"][name], {"missing": want[0], "added": want[1]}
                    )

    def test_more_changes_that_are_easy_to_miss(self):
        cases = {
            "list marker fence": (
                "- ```python\n  enable()\n  ```\n",
                "- ```python\n  disable()\n  ```\n",
                "code_blocks",
            ),
            "reference use": (
                "[参照][a] と [別][b]\n\n[a]: x.md\n[b]: y.md\n",
                "[参照][b] と [別][b]\n\n[a]: x.md\n[b]: y.md\n",
                "links",
            ),
            "reference target": ("[a]: <my docs/old.md>\n", "[a]: <my docs/new.md>\n", "links"),
            "bare url": (
                "https://example.org/func(x)/old.md を見る。\n",
                "https://example.org/func(x)/new.md を見る。\n",
                "links",
            ),
            "exponent": ("誤差は 1e-6 以下。\n", "誤差は 1e+6 以下。\n", "numbers"),
            "offset": ("時刻は UTC+9 で書く。\n", "時刻は UTC-9 で書く。\n", "numbers"),
            "space in code": (
                '`echo "a \nb"` を使う。\n',
                '`echo "a\nb"` を使う。\n',
                "inline_code",
            ),
            "collapsed reference": (
                "[資料][] を読む。\n\n[資料]: x.md\n",
                "[参考資料][] を読む。\n\n[資料]: x.md\n",
                "links",
            ),
            "broken link": (
                "[ガイド](docs/guide.md) を読む。\n",
                "[ガイド](docs/guide.md を読む。\n",
                "links",
            ),
            "iso offset": ("開始は 09:00+09:00 です。\n", "開始は 09:00-09:00 です。\n", "numbers"),
            "plus minus": ("誤差は ±5% です。\n", "誤差は 5% です。\n", "numbers"),
            "columns": ("| A | B |\n", "| A | B | C\n", "table_rows"),
            "bare table": (
                "項目 | 値\n--- | ---\na | b\nc | d\n",
                "項目 | 値\n--- | ---\na | b\n",
                "table_rows",
            ),
        }
        for name, (draft, revised, part) in cases.items():
            with self.subTest(case=name):
                code, report = self.check_files(
                    draft.encode("utf-8"), answer(revised), self.root / "out-more" / name
                )
                self.assertEqual(
                    (code, report["status"], list(report["differences"])), (0, "review", [part])
                )

    def test_rewording_around_these_is_not_a_difference(self):
        cases = {
            "rule, range and name": "- 項目\n---\n\n1. 手順\n---\n\n| a |\n| --- |\n\n10-20件、v2-3、古い文。\n",
            "code in a quote": "> ```python\n> enable()\n> ```\n>\n> 古い文。\n\n古い文。\n",
            "rule after a code block": "古い文。\n```text\nx\n```\n---\n\n古い文。\n",
            "outer pipes": "A | B\n--- | ---\n古い文。 | x\n",
            "link with a title": '[ガイド](docs/guide.md "案内") は古い文。\n',
            "continued code span": "- 次の `tool run\n  --all` を使う。古い文。\n",
        }
        for name, draft in cases.items():
            with self.subTest(case=name):
                code, report = self.check_files(
                    draft.encode("utf-8"),
                    answer(draft.replace("古い文。", "新しい文になった。")),
                    self.root / "out-same" / name,
                )
                # Only the differences matter here: the short texts also change the length ratio.
                self.assertEqual((code, report["differences"]), (0, {}))

    def test_a_much_shorter_text_is_a_warning(self):
        draft = "この処理は、設定を読み、入力を確かめ、結果を書き出し、最後に控えを取る。\n" * 3
        code, report = self.check_files(
            draft.encode("utf-8"), answer("この処理は、結果を書き出す。\n")
        )
        self.assertEqual((code, report["status"], report["differences"]), (0, "review", {}))
        self.assertTrue(report["warnings"])

    def test_newline_and_bom_of_the_draft_are_kept(self):
        draft = b"\xef\xbb\xbf" + "一行目。\r\n二行目。\r\n".encode()
        code, report = self.check_files(draft, answer("1行目。\n2行目。\n"))
        self.assertEqual(code, 0)
        self.assertEqual(
            (self.out / "revised.md").read_bytes(),
            b"\xef\xbb\xbf" + "1行目。\r\n2行目。\r\n".encode(),
        )
        # Kanji numerals are not digits: turning them into digits is reported.
        self.assertEqual(report["differences"], {"numbers": {"missing": [], "added": ["1", "2"]}})

    def test_questions_become_a_list(self):
        for questions, expected in (
            ((), "なし\n"),
            (("なし",), "なし\n"),
            (("誰が？", " 何を？\n例：表 "), "- 誰が？\n- 何を？\n  例：表\n"),
        ):
            with self.subTest(questions=questions):
                out = self.root / f"out-{len(expected)}-{len(questions)}"
                code, report = self.check_files(DRAFT.encode(), answer(DRAFT, *questions), out)
                self.assertEqual((code, report["status"]), (0, "ok"))
                self.assertEqual(report["hasQuestions"], expected != "なし\n")
                self.assertEqual((out / "questions.md").read_bytes(), expected.encode())

    def test_bad_answers_stop(self):
        cases = {
            "not JSON": "整えました。\n",
            "not an object": "[]",
            "no revised": json.dumps({"questions": []}),
            "revised is not text": json.dumps({"revised": 1, "questions": []}),
            "no questions": json.dumps({"revised": DRAFT}),
            "questions are not text": json.dumps({"revised": DRAFT, "questions": [1]}),
            "empty": answer(" \n"),
            "unknown item": json.dumps({"revised": DRAFT, "questions": [], "note": ""}),
            "duplicate key": '{"revised": "a", "revised": "b", "questions": []}',
        }
        for name, text in cases.items():
            with self.subTest(case=name):
                code, report = self.check_files(DRAFT.encode("utf-8"), text)
                self.assertEqual((code, report["status"]), (2, "error"))
                self.assertTrue(report["errors"])
                self.assertFalse(self.out.exists())

    def test_a_failed_write_is_reported_as_json(self):
        blocked = self.root / "blocked"
        blocked.write_text("a file where the folder should be", encoding="utf-8")
        code, report = self.check_files(DRAFT.encode("utf-8"), answer(DRAFT), blocked)
        self.assertEqual((code, report["status"]), (2, "error"))
        self.assertTrue(report["errors"])

    def test_the_folder_of_the_draft_is_refused(self):
        code, report = self.check_files(DRAFT.encode("utf-8"), answer(DRAFT), self.draft.parent)
        self.assertEqual((code, report["status"]), (2, "error"))
        self.assertEqual(sorted(p.name for p in self.draft.parent.iterdir()), ["draft.md"])


class RevisedTest(unittest.TestCase):
    """check --revised: the finished text against the draft."""

    def check_files(self, draft: bytes, revised: bytes, *extra: str) -> tuple[int, dict, list[str]]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "draft.md").write_bytes(draft)
            (root / "final.md").write_bytes(revised)
            code, report = run_check(
                root,
                "--source",
                str(root / "draft.md"),
                "--revised",
                str(root / "final.md"),
                *extra,
            )
            files = sorted(path.name for path in root.iterdir())
        return code, report, files

    def test_a_finished_text_is_compared_and_nothing_is_written(self):
        code, report, files = self.check_files(
            DRAFT.encode(), DRAFT.replace("書かれる", "できる").encode()
        )
        self.assertEqual((code, report["status"], files), (0, "ok", ["draft.md", "final.md"]))
        code, report, _ = self.check_files(DRAFT.encode(), DRAFT.replace("3件の", "").encode())
        self.assertEqual((code, report["status"]), (0, "review"))
        self.assertEqual(report["differences"]["numbers"], {"missing": ["3"], "added": []})

    def test_a_changed_newline_or_bom_is_a_warning(self):
        for revised in (
            DRAFT.replace("\n", "\r\n").encode(),
            b"\xef\xbb\xbf" + DRAFT.encode(),
            DRAFT.replace("\n", "\r\n", 1).encode(),
        ):
            code, report, _ = self.check_files(DRAFT.encode(), revised)
            self.assertEqual((code, report["status"], len(report["warnings"])), (0, "review", 1))

    def test_mixed_newlines_and_a_lone_cr_are_warnings(self):
        for draft, revised in (
            (b"a\r\nb\nc\n", b"a\nb\r\nc\n"),
            (b"a\nb\n", b"a\nb\r"),
            (b"abcdefghijklmnop", b"abcde\r\nfghij\nklmnop"),
            (b"ab\ncd\n", b"ab\n\xef\xbb\xbfcd\n"),
            (b"# ab\n", b"# \xef\xbb\xbfab\n"),
        ):
            code, report, _ = self.check_files(draft, revised)
            self.assertEqual((code, report["status"], len(report["warnings"])), (0, "review", 1))
        self.assertEqual(
            self.check_files("一行だけ".encode(), "一行だけ\n".encode())[1]["status"], "ok"
        )

    def test_an_empty_text_and_out_dir_stop(self):
        code, report, _ = self.check_files(DRAFT.encode(), b"\n")
        self.assertEqual((code, report["status"]), (2, "error"))
        self.assertEqual(self.check_files(DRAFT.encode(), DRAFT.encode(), "--out-dir", "x")[0], 2)


class SplitDraftTest(unittest.TestCase):
    LONG = DRAFT + "\n```bash\n# コメント\n```\n\n### 小節\n\n本文。\n\n\n## 次の章\n\n- 1件\n"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.parts = self.root / "parts"
        (self.root / "request.md").write_text("依頼\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def split(self, draft: bytes, max_chars: int = 1) -> tuple[int, dict]:
        try:
            parts = split.pieces(draft, max_chars)
            request = (self.root / "request.md").read_text(encoding="utf-8")
            return 0, split.split(parts, [request] * len(parts), self.parts)
        except (OSError, ValueError) as exc:
            return 2, {"errors": [str(exc)]}

    def join(self, name: str = "final.md") -> tuple[int, dict]:
        try:
            return 0, split.join(self.parts, self.root / name)
        except (OSError, ValueError) as exc:
            return 2, {"errors": [str(exc)]}

    def clarify(self):
        """Give every part an answer, through check as the Skill does."""
        for part in self.parts.glob("part??"):
            text = (part / "draft.md").read_bytes().decode("utf-8-sig").replace("\r\n", "\n")
            (part / "answer.txt").write_text(answer(text.rstrip("\n") + "\n"), encoding="utf-8")
            check.check(part / "draft.md", answer=part / "answer.txt", out_dir=part / "out")

    def test_parts_start_at_headings_outside_code(self):
        code, report = self.split(self.LONG.encode())
        self.assertEqual((code, len(report["parts"])), (0, 4))
        drafts = [
            (self.parts / f"part{n:02d}" / "draft.md").read_bytes().decode() for n in range(1, 5)
        ]
        self.assertEqual("".join(drafts), self.LONG)
        self.assertEqual(
            [text.split("\n")[0] for text in drafts], ["---", "## 使い方", "### 小節", "## 次の章"]
        )
        self.assertEqual(
            (self.parts / "part04" / "request.md").read_text(encoding="utf-8"), "依頼\n"
        )

    def test_short_sections_are_packed(self):
        code, report = self.split(self.LONG.encode(), 3000)
        self.assertEqual((code, len(report["parts"])), (0, 1))

    def test_joining_gives_the_draft_back(self):
        for index, draft in enumerate(
            (
                self.LONG.encode(),
                self.LONG.rstrip("\n").encode(),
                b"\xef\xbb\xbf" + self.LONG.replace("\n", "\r\n").encode(),
            )
        ):
            with self.subTest(index):
                self.parts = self.root / f"parts{index}"
                self.assertEqual(self.split(draft)[0], 0)
                self.clarify()
                self.assertEqual(self.join(f"final{index}.md")[0], 0)
                self.assertEqual((self.root / f"final{index}.md").read_bytes(), draft)

    def test_join_stops_when_a_part_is_missing_or_the_file_exists(self):
        self.split(self.LONG.encode())
        self.clarify()
        (self.root / "kept.md").write_text("残す", encoding="utf-8")
        self.assertEqual(self.join("kept.md")[0], 2)
        self.assertEqual((self.root / "kept.md").read_text(encoding="utf-8"), "残す")
        (self.parts / "part02" / "out" / "revised.md").unlink()
        code, report = self.join()
        self.assertEqual((code, "part02" in report["errors"][0]), (2, True))
        self.assertFalse((self.root / "final.md").exists())

    def test_join_reports_parts_that_changed_places(self):
        for name, draft in (
            ("numbers", "## 一\n\n1件。\n\n## 二\n\n2件。\n"),
            ("wording", "## 利点\n\n準備が短く済む。\n\n## 欠点\n\n費用が高くつく。\n"),
        ):
            with self.subTest(name):
                self.parts = self.root / name
                self.split(draft.encode())
                self.clarify()
                files = [self.parts / part / "out" / "revised.md" for part in ("part01", "part02")]
                texts = [path.read_bytes() for path in files]
                self.assertEqual(
                    [part["status"] for part in self.join(f"{name}-right.md")[1]["parts"]],
                    ["ok", "ok"],
                )
                for path, text in zip(files, reversed(texts)):
                    path.write_bytes(text)
                self.assertEqual(
                    [part["status"] for part in self.join(f"{name}.md")[1]["parts"]],
                    ["review", "review"],
                )

    def test_blank_lines_between_parts_come_back_with_their_spaces(self):
        draft = "文。\n \n章\n---\n\n文。\n"
        self.split(draft.encode())
        self.clarify()
        (self.parts / "part01" / "out" / "revised.md").write_bytes("文。\n".encode())
        self.assertEqual(self.join()[0], 0)
        self.assertEqual((self.root / "final.md").read_bytes().decode(), draft)

    def test_join_stops_when_the_parts_are_not_the_ones_split_made(self):
        def drop_last(parts):
            shutil.rmtree(parts / "part04")

        def edit_draft(parts):
            (parts / "part02" / "draft.md").write_bytes(b"x\n")

        def add_bom(parts):
            path = parts / "part02" / "out" / "revised.md"
            path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())

        def drop_record(parts):
            (parts / "parts.json").unlink()

        for change in (drop_last, edit_draft, add_bom, drop_record):
            with self.subTest(change.__name__):
                self.parts = self.root / change.__name__
                self.split(self.LONG.encode())
                self.clarify()
                change(self.parts)
                self.assertEqual(self.join(f"{change.__name__}.md")[0], 2)
                self.assertFalse((self.root / f"{change.__name__}.md").exists())

    def test_where_a_draft_is_cut(self):
        cases = {
            "bom before a fence": (
                "\ufeff```bash\n# a\n```\n\n## b\n",
                ["\ufeff```bash\n# a\n```\n\n", "## b\n"],
            ),
            "underlined headings": (
                "題\n===\n\n文。\n\n章\n---\n\n文。\n",
                ["題\n===\n\n文。\n\n", "章\n---\n\n文。\n"],
            ),
            "rule after code": (
                "## a\n\n```\nx\n```\n---\n\n文。\n",
                ["## a\n\n```\nx\n```\n---\n\n文。\n"],
            ),
            "underline of two lines": ("## a\n\n一\n二\n---\n", ["## a\n\n一\n二\n---\n"]),
            "spaces before a heading": (" \t\n\n## a\n\n文。\n", [" \t\n\n## a\n\n文。\n"]),
        }
        for name, (draft, expected) in cases.items():
            with self.subTest(name):
                self.parts = self.root / name.replace(" ", "-")
                _, report = self.split(draft.encode())
                self.assertEqual(
                    [
                        (Path(part["folder"]) / "draft.md").read_bytes().decode()
                        for part in report["parts"]
                    ],
                    expected,
                )

    def test_split_refuses_a_used_folder(self):
        self.assertEqual(self.split(self.LONG.encode())[0], 0)
        self.assertEqual(self.split(self.LONG.encode())[0], 2)


if __name__ == "__main__":
    unittest.main()
