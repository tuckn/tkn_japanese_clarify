"""A test case that runs the CLI in a temporary home with the fake backend."""

import contextlib
import functools
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fake_provider import FakeBackend
from tkn_genai_bridge import Runtime

from tkn_japanese_clarify import cli, provider
from tkn_japanese_clarify.config import RELATIVE

SCHEMA = 'schema_version: "3.1.0"\n'


class CliCase(unittest.TestCase):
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
