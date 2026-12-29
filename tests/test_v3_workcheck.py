"""Worker self-checks run on disposable repositories, never the user's tree."""
import json
import os
import unittest

import test_v3_check as checks


@unittest.skipUnless(os.name == "posix", "requires POSIX process groups")
class WorkingCheck(unittest.TestCase):
    setUp = checks.CheckRunner.setUp
    git = checks.CheckRunner.git
    invoke = checks.CheckRunner.invoke

    def run_check(self, script="pass", *opts, code=0, cwd=None):
        proc = self.invoke("--working", "--brief", *opts, "--", *checks.PYTHON, script, cwd=cwd)
        self.assertEqual(proc.returncode, code, (proc.stdout, proc.stderr))
        result = json.loads(proc.stdout)
        self.assertIs(result["working"], True)
        self.assertIs(result["ok"], code == 0)
        return result

    def test_development_evidence_includes_index_and_files_keeps_default_strict(self):
        path = self.repo / "source"
        path.write_text("pending")
        self.git("add", "source")
        path.write_text("working")
        extra = self.repo / "中文\n?.txt"
        extra.write_text("test")
        result = self.run_check("print('Ran 1 test in 0.1s\\n\\nOK')", "--expect-head", self.head,
                                "--format", "unittest")
        self.assertTrue(result["dirty"])
        self.assertEqual(result["head"], self.head)
        self.assertEqual(result["tests"]["passed"], 1)
        digest = result["worktree_sha256"]
        self.assertRegex(digest, "^[0-9a-f]{64}$")
        self.assertEqual(self.run_check()["worktree_sha256"], digest)
        extra.write_text("else")
        self.assertNotEqual(self.run_check()["worktree_sha256"], digest)
        self.assertEqual(self.git("show", ":source"), "pending")
        strict = self.invoke("--", *checks.PYTHON, "raise AssertionError")
        self.assertEqual(json.loads(strict.stdout)["error"], "dirty_before")
        extra.unlink()
        path.unlink()
        self.assertTrue(self.run_check()["dirty"])

    def test_same_status_changes_cannot_preserve_success(self):
        (self.repo / "source").write_text("work")
        (self.repo / "new").write_text("file")
        for program in [
            "open('source','w').write('else')",
            "open('new','w').write('edit')",
            "import subprocess; subprocess.check_call(['git','add','source'])",
            "import subprocess; subprocess.check_call(['git','commit','-qm','commit'])",
        ]:
            with self.subTest(program=program):
                result = self.run_check(program, code=1)
                self.assertEqual(result["error"], "worktree_changed")
                self.assertNotEqual(result["before"]["worktree_sha256"], result["after"]["worktree_sha256"])
        moved = self.run_check("import subprocess; subprocess.check_call(['git','checkout','-qb','new-branch'])",
                               code=1)
        self.assertEqual(moved["error"], "branch_changed")

    def test_staged_content_changed_same_working_bytes(self):
        (self.repo / "source").write_text("one")
        self.git("add", "source")
        (self.repo / "source").write_text("work")
        result = self.run_check("""
import subprocess
open('source', 'w').write('two')
subprocess.check_call(['git','add','source'])
open('source', 'w').write('work')
""", code=1)
        self.assertEqual(result["error"], "worktree_changed")
        self.assertEqual(self.git("show", ":source"), "two")

    def test_unsupported_trees_and_wrong_head_do_not_launch(self):
        cmd = "open('../ran','w').close()"
        self.assertEqual(self.run_check(cmd, "--expect-head", "0" * 40, code=2)["error"], "head_mismatch")
        self.assertEqual(self.run_check(cmd, cwd=self.repo / ".agentdesk", code=2)["error"], "git_before")
        new = self.repo / "new"
        new.symlink_to(self.root)
        self.assertEqual(self.run_check(cmd, code=2)["error"], "git_before")
        new.unlink()
        os.link(self.repo / "source", new)
        self.assertEqual(self.run_check(cmd, code=2)["error"], "git_before")
        new.unlink()
        self.git("update-index", "--assume-unchanged", "source")
        self.assertEqual(self.run_check(cmd, code=2)["error"], "git_before")
        self.git("update-index", "--no-assume-unchanged", "source")
        (self.repo / "source").unlink()
        os.mkfifo(self.repo / "source")
        self.assertEqual(self.run_check(cmd, code=2)["error"], "git_before")
        self.assertFalse((self.root / "ran").exists())
        self.assertFalse((self.repo / "ran").exists())

    def test_failure_details_and_unsafe_after(self):
        (self.repo / "source").write_text("edited")
        result = self.run_check("print('why'); raise SystemExit(9)", code=1)
        self.assertEqual((result["exit"], result["tail"]), (9, "why\n"))
        self.assertEqual(result["before"], result["after"])
        result = self.run_check("import os; os.symlink('source', 'new')", code=1)
        self.assertEqual(result["error"], "git_after")
        self.assertIsNone(result["after"])
