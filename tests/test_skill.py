import re
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "clarify-japanese-writing" / "SKILL.md"


class SkillTest(unittest.TestCase):
    def test_the_declared_cli_versions_hold_this_cli(self):
        # The Skill names the CLI versions it was written for in its Frontmatter, as a flat string.
        # A version bump has to update the Skill in the same change.
        front, body = SKILL.read_text(encoding="utf-8").split("\n---\n", 1)
        number = r"(\d+)\.(\d+)\.(\d+)"
        declared = re.search(
            rf'^metadata:\n  requires-cli-tkn-japanese-clarify: ">={number},<{number}"$',
            front,
            re.MULTILINE,
        )
        self.assertIsNotNone(declared, "SKILL.md declares no CLI version range in metadata")
        numbers = tuple(map(int, declared.groups()))
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        version = tuple(map(int, project["project"]["version"].split(".")))
        self.assertLessEqual(numbers[:3], version)
        self.assertLess(version, numbers[3:])
        # The numbers live only in the Frontmatter: the body points to it.
        self.assertNotRegex(body, r"\d+\.\d+\.\d+")

    def test_the_skill_folder_carries_the_license(self):
        # The Skill folder is copied on its own, so it needs the same license text as the root.
        license_text = (ROOT / "LICENSE").read_bytes()
        self.assertEqual(license_text, (SKILL.parent / "LICENSE").read_bytes())
