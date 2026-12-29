"""Check batches use fresh repositories and trusted explicit commands only."""
import json
import os
import subprocess
import sys
import unittest

import test_v3_check as checks


@unittest.skipUnless(os.name == "posix", "requires POSIX process groups")
class BatchCheck(unittest.TestCase):
    setUp = checks.CheckRunner.setUp
    git = checks.CheckRunner.git

    def item(self, key="ui", program="pass", **kwargs):
        item = dict(id=key, head=self.head, cwd=str(self.repo), argv=[*checks.PYTHON, program])
        item.update(kwargs)
        return item

    def run_batch(self, rows, *flags, code=0):
        proc = subprocess.run([sys.executable, "-IB", checks.SCRIPT, "--batch", "-", *flags],
                              input=rows if isinstance(rows, str) else json.dumps(rows),
                              env=self.env, text=True, cwd=self.root, capture_output=True, timeout=8)
        self.assertEqual(proc.returncode, code, (proc.stdout, proc.stderr))
        if not proc.stdout:
            self.assertEqual(code, 2)
            self.assertIn("error:", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)
            return None
        self.assertEqual(proc.stderr, "")
        out = json.loads(proc.stdout)
        self.assertIs(out["ok"], code == 0)
        return out

    def test_two_trees_have_independent_head_and_output_and_literal_argv(self):
        other = self.root / "other"
        self.git("worktree", "add", "--detach", "-q", str(other), self.head)
        self.git("commit", "--allow-empty", "-qm", "move control")
        new = self.git("rev-parse", "HEAD")
        out = self.run_batch([
            self.item("suite", """import unittest
class Test(unittest.TestCase):
    def test_real(self):
        self.assertTrue(True)
unittest.main()""", head=new, format="unittest"),
            self.item("raw", cwd=str(other), argv=[*checks.PYTHON,
                      "import sys; assert sys.argv[1]=='$(touch marker)'; print('x'*1000000)",
                      "$(touch marker)"])])
        self.assertEqual(out["pending"], [])
        suite, raw = out["items"]["suite"], out["items"]["raw"]
        self.assertEqual((suite["head"], raw["head"]), (new, self.head))
        self.assertEqual(suite["tests"]["passed"], 1)
        self.assertNotIn("tests", raw)
        self.assertEqual(raw["bytes"], 1000001)
        self.assertNotIn("tail", raw)
        self.assertFalse((other / "marker").exists())

    def test_wrong_head_dirty_and_changes_stop_at_first_failure(self):
        marker = self.root / "ran"
        next_item = self.item("later", "open('../ran','w').close()")
        out = self.run_batch([self.item(), dict(next_item, id="wrong", head="0" * 40), next_item], code=2)
        self.assertTrue(out["items"]["ui"]["ok"])
        self.assertEqual(out["items"]["wrong"]["error"], "head_mismatch")
        self.assertEqual(out["pending"], ["later"])
        out = self.run_batch([self.item(program="open('source','w').close()"), next_item], code=1)
        self.assertEqual(out["items"]["ui"]["error"], "worktree_changed")
        dirty = self.run_batch([next_item], code=2)
        self.assertEqual(dirty["items"]["later"]["error"], "dirty_before")
        self.assertFalse(marker.exists())

    def test_block_skips_failure_timeout_and_malformed_summaries(self):
        for program, fmt, code, reason, review in [
            ("print('Ran 1 test in 0.1s\\n\\nOK (skipped=1)')", "unittest", 1, "tests_review", "skipped_or_pending"),
            ("pass", "node", 1, "tests_review", "missing_summary"),
            ("raise SystemExit(42)", "raw", 1, "nonzero_exit", None),
            ("import time; time.sleep(15)", "raw", 124, "timeout", None),
        ]:
            with self.subTest(reason=reason):
                out = self.run_batch([self.item(program=program, timeout=1, format=fmt), self.item("later")], code=code)
                result = out["items"]["ui"]
                self.assertEqual((result["error"], result.get("review")), (reason, review))
                self.assertEqual(out["pending"], ["later"])

    def test_preflight_checks_entire_schema_before_any_command(self):
        first = self.item("first", "open('../ran','w').close()")
        for invalid in [None, [], {}, self.item(), "broken", '[{"id":"a","id":"b"}]']:
            with self.subTest(invalid=invalid):
                self.assertIsNone(self.run_batch(invalid, code=2))
        for change in [
            {"head": "HEAD"}, {"id": "first"}, {"cwd": "."}, {"cwd": str(self.root / "missing")},
            {"argv": []}, {"argv": "echo hello"}, {"argv": ["/bin/sh", "-c", "echo hello"]},
            {"argv": ["env", "bash", "-c", "pass"]}, {"argv": [None]}, {"argv": ["x", "\0"]},
            {"report": "check"}, {"working": True}, {"timeout": True}, {"format": "invalid"},
        ]:
            with self.subTest(change=change):
                self.assertIsNone(self.run_batch([first, dict(self.item(), **change)], code=2))
        for flag in ["--working", "--brief", "--"]:
            self.assertIsNone(self.run_batch([first], flag, code=2))
        self.env["GIT_DIR"] = str(self.repo / ".git")
        self.assertIsNone(self.run_batch([first], code=2))
        self.assertFalse((self.root / "ran").exists())
