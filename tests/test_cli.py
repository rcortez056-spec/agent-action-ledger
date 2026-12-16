import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from actionledger.__main__ import main


def run(*argv, env=None):
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, env or {}, clear=False), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class Cli(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.f = str(Path(self._tmp.name) / "l.jsonl")
        os.environ.pop("AGENT_LEDGER_KEY", None)

    def tearDown(self):
        self._tmp.cleanup()

    def add(self, agent, action, data="{}", **kw):
        return run("append", self.f, "--agent", agent, "--action", action, "--data", data, **kw)

    def test_append_then_verify(self):
        code, out, _ = self.add("a", "x", '{"k": 1}')
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("#1 "))
        self.add("b", "y")
        code, out, _ = run("verify", self.f)
        self.assertEqual(code, 0)
        self.assertIn("OK: 2 entries", out)

    def test_verify_reports_the_broken_line_and_exits_one(self):
        self.add("a", "x"); self.add("a", "y"); self.add("a", "z")
        lines = Path(self.f).read_text().split("\n")
        lines[1] = lines[1].replace('"y"', '"Y"')
        Path(self.f).write_text("\n".join(lines))
        code, out, _ = run("verify", self.f)
        self.assertEqual(code, 1)
        self.assertIn("BROKEN at line 2", out)
        self.assertIn("1 entries before it", out)

    def test_verify_json(self):
        self.add("a", "x")
        code, out, _ = run("verify", self.f, "--json")
        data = json.loads(out)
        self.assertTrue(data["ok"])
        self.assertEqual(data["entries"], 1)

    def test_head_and_expect_flags_catch_truncation(self):
        for i in range(4):
            self.add("a", "x", json.dumps({"i": i}))
        _, out, _ = run("head", self.f)
        count = int(out.split()[1])
        head = out.split()[3]
        self.assertEqual(count, 4)
        self.assertEqual(run("verify", self.f, "--expect-head", head, "--expect-count", "4")[0], 0)
        lines = Path(self.f).read_text().split("\n")[:-1]
        Path(self.f).write_text("\n".join(lines[:2]) + "\n")
        code, out, _ = run("verify", self.f, "--expect-count", "4")
        self.assertEqual(code, 1)
        self.assertIn("count_mismatch", out)

    def test_secret_key_from_the_environment(self):
        env = {"AGENT_LEDGER_KEY": "k1"}
        self.add("a", "x", env=env)
        self.assertEqual(run("verify", self.f, env=env)[0], 0)
        self.assertEqual(run("verify", self.f)[0], 1)

    def test_bad_data_argument(self):
        code, _, err = self.add("a", "x", "{nope")
        self.assertEqual(code, 2)
        self.assertIn("not valid JSON", err)
        code, _, err = self.add("a", "x", "[1]")
        self.assertEqual(code, 2)

    def test_missing_file(self):
        code, _, err = run("verify", self.f + ".nope")
        self.assertEqual(code, 2)
        self.assertIn("cannot read", err)

    def test_replay_shows_timeline_filters_and_summary(self):
        self.add("a", "search", '{"q": "x"}')
        self.add("b", "write", '{"file": "f"}')
        self.add("a", "write", '{"file": "g"}')
        code, out, _ = run("replay", self.f)
        self.assertEqual(code, 0)
        self.assertIn("-- 3 entries, 2 agent(s)", out)
        self.assertIn("write: 2", out)
        _, out, _ = run("replay", self.f, "--agent", "a")
        self.assertIn("-- 2 entries, 1 agent(s)", out)
        _, out, _ = run("replay", self.f, "--action", "write", "--since", "3")
        self.assertIn("-- 1 entries", out)
        self.assertIn("#3", out)
        _, out, _ = run("replay", self.f, "--until", "1")
        self.assertIn("-- 1 entries", out)

    def test_replay_refuses_a_broken_ledger_unless_told(self):
        self.add("a", "x"); self.add("a", "y")
        Path(self.f).write_text(Path(self.f).read_text().replace('"x"', '"q"'))
        code, out, err = run("replay", self.f)
        self.assertEqual(code, 1)
        self.assertIn("refusing to replay", err)
        self.assertEqual(out, "")
        code, out, _ = run("replay", self.f, "--no-verify")
        self.assertEqual(code, 0)
        self.assertIn("-- 2 entries", out)

    def test_replay_json(self):
        self.add("a", "x")
        _, out, _ = run("replay", self.f, "--json")
        data = json.loads(out)
        self.assertEqual(data["summary"]["entries"], 1)
        self.assertEqual(data["entries"][0]["action"], "x")

    def test_long_data_is_cut_in_the_timeline(self):
        self.add("a", "x", json.dumps({"t": "z" * 500}))
        _, out, _ = run("replay", self.f)
        self.assertTrue(all(len(l) < 160 for l in out.splitlines()))
        self.assertIn("...", out)


if __name__ == "__main__":
    unittest.main()
