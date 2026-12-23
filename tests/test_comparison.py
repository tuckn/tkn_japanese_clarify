import unittest

from tkn_japanese_clarify import check, split


class ComparisonTest(unittest.TestCase):
    def test_indented_code(self):
        text = "手順\n\n    enable()\n\n    call()\n\n本文\n"
        self.assertIn("code_blocks", check.compare(text, text.replace("enable", "disable")))
        self.assertFalse(check.parts("本文\n    続き\n")["code_blocks"])

    def test_indented_code_right_after_a_heading(self):
        text = "# Commands\n    enable()\n"
        self.assertIn("code_blocks", check.compare(text, text.replace("enable", "disable")))

    def test_indented_list_paragraphs_are_prose(self):
        for item in ("- 項目", "1. 項目", "10) 項目", "  * 項目", "- 親\n  + 子"):
            with self.subTest(item=item):
                text = item + "\n\n    古い説明が3件。\n\n    古い手順。\n"
                self.assertFalse(check.compare(text, text.replace("古い", "新しい")))
                self.assertIn("numbers", check.compare(text, text.replace("3", "4")))

    def test_lazy_list_continuations(self):
        for item in ("- 項目", "1. 項目", "- 親\n  + 子"):
            with self.subTest(item=item):
                text = item + "\n続き\nさらに続き\n\n    古い説明。\n"
                self.assertFalse(check.compare(text, text.replace("古い", "新しい")))
                self.assertFalse(check.parts(text)["code_blocks"])
        text = "- 項目\n続き\n\n      enable()\n"
        self.assertIn("code_blocks", check.compare(text, text.replace("enable", "disable")))

    def test_list_ends_at_new_block(self):
        for block in ("# 次", "---", "> 引用", "\n次の段落"):
            with self.subTest(block=block):
                text = f"- 項目\n続き\n{block}\n\n    enable()\n"
                self.assertIn("code_blocks", check.compare(text, text.replace("enable", "disable")))

    def test_code_indented_relative_to_list_and_after_list(self):
        for text in (
            "- 項目\n\n      enable()\n\n    続き\n",
            "1. 項目\n\n       enable()\n",
            "- 親\n  - 子\n\n        enable()\n",
            "- 項目\n\n次の段落。\n\n    enable()\n",
            "* * *\n\n    enable()\n",
        ):
            with self.subTest(text=text):
                self.assertIn("code_blocks", check.compare(text, text.replace("enable", "disable")))
                self.assertFalse(check.compare(text, text.replace("続き", "続きの説明")))

    def test_decimal_and_exponent(self):
        for before, after in ((".5", "5"), ("1e2", "2e1"), ("-.5E-2", "-.5E+2")):
            with self.subTest(before=before):
                self.assertEqual(
                    check.compare(before, after)["numbers"], {"missing": [before], "added": [after]}
                )

    def test_shortcut_reference(self):
        text = "[資料]へ\n\n[資料]: guide.md\n"
        self.assertEqual(
            check.compare(text, text.replace("[資料]へ", "[案内]へ"))["links"]["missing"],
            ["[資料]"],
        )
        self.assertFalse(check.compare("[資料]", "[案内]"))
        self.assertFalse(check.compare("[資料](x)\n\n[資料]: y", "[案内](x)\n\n[資料]: y"))

    def test_indented_heading(self):
        for spaces in range(4):
            heading = " " * spaces + "## 題\n"
            self.assertIn("headings", check.compare(heading, heading.replace("##", "#")))
            self.assertEqual(split.sections("文\n\n" + heading), ["文\n\n", heading])
        self.assertEqual(split.sections("文\n\n    ## 題\n"), ["文\n\n    ## 題\n"])

    def test_mixed_endings_roundtrip(self):
        text = "\ufeff# 一\r\n本文\r\r  # 二\r\n次\n\n# 三"
        parts = split.sections(text)
        self.assertEqual(len(parts), 3)
        self.assertEqual("".join(parts), text)

    def test_standalone_rule(self):
        self.assertEqual(split.sections("---"), ["---"])

    def test_table_continuation(self):
        for header in ("a | b\n--- | ---\n", "|a|\n|---|\n", "a | b\n- | -\n"):
            self.assertIn("table_rows", check.compare(header + "文\n", header))
            self.assertFalse(check.compare(header + "\n文\n", header))
            self.assertFalse(check.compare(header + "# 題\n文\n", header + "# 題\n"))

    def test_titles(self):
        for title in ("'案内'", "(案内)", '"案内"'):
            link = f"[資料](guide.md {title})"
            self.assertEqual(
                check.compare(link, link.replace("guide", "old"))["links"]["missing"], ["guide.md"]
            )

    def test_definition_next_line(self):
        text = "[資料]:\n  guide.md\n"
        self.assertIn("links", check.compare(text, text.replace("guide", "old")))

    def test_blank_lines(self):
        body = "\n\n本文\n\n\n"
        self.assertEqual(check.read_answer({"revised": body, "questions": []})[0], body)
        self.assertEqual(check.encode_revision(body.encode(), body), body.encode())

    def test_the_end_and_the_newlines_follow_the_source(self):
        self.assertEqual(check.encode_revision(b"abc", "abc\n"), b"abc")
        self.assertEqual(check.encode_revision(b"abc\r\n", "abc"), b"abc\r\n")
        self.assertEqual(check.encode_revision(b"a\nb\n", "a\r\nb\r\n"), b"a\nb\n")

    def test_empty_and_unterminated_by_newline_frontmatter(self):
        for text in ("---\n---\n", "---\n---", "---\na: x\n---"):
            self.assertEqual(check.parts(text)["frontmatter"], {text.rstrip(): 1})
            self.assertIn("frontmatter", check.compare(text, ""))
