"""Exercise the isolated check runner in disposable Git worktrees only."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "skills/agentdesk/scripts/v3_check.py"
PYTHON = [sys.executable, "-IB", "-c"]


@unittest.skipUnless(os.name == "posix", "requires POSIX process groups")
class CheckRunner(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.repo = self.root / "检查 仓库"
        self.repo.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_CEILING_DIRECTORIES=str(self.root),
                        GIT_AUTHOR_NAME="Fixture", GIT_COMMITTER_NAME="Fixture",
                        GIT_AUTHOR_EMAIL="test@example.invalid",
                        GIT_COMMITTER_EMAIL="test@example.invalid")
        self.git("init", "-q")
        (self.repo / "source").write_text("test")
        (self.repo / ".agentdesk").mkdir()
        (self.repo / ".agentdesk/project.json").write_text("untrusted and not JSON")
        self.git("add", "-A")
        self.git("commit", "-qm", "fixture")
        self.head = self.git("rev-parse", "HEAD")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo,
                                       env=self.env, text=True).strip()

    def invoke(self, *args, cwd=None):
        return subprocess.run([sys.executable, "-IB", SCRIPT, *args], cwd=cwd or self.repo,
                              capture_output=True, env=self.env, timeout=10)

    def check(self, *argv, code=0, timeout=5, cwd=None, brief=False, head=None, fmt=None):
        options = ["--brief"] if brief else []
        if head is not None:
            options.extend(["--expect-head", head])
        if fmt is not None:
            options.extend(["--format", fmt])
        proc = self.invoke(*options, "--timeout", str(timeout), "--", *argv, cwd=cwd)
        self.assertEqual(proc.returncode, code, (proc.stderr, proc.stdout))
        self.assertEqual(proc.stderr, b"")
        self.assertEqual(len(proc.stdout.splitlines()), 1)
        result = json.loads(proc.stdout)
        self.assertIs(result["ok"], code == 0)
        return result

    def test_success_is_short_literal_argv_in_cwd_and_no_state(self):
        argument = "; touch by-shell $(touch unintended) --"
        nested = self.repo / ".agentdesk"
        result = self.check(*PYTHON, """
import os, sys
assert os.path.isfile('project.json') and sys.argv[2:] == ['--', '--timeout']
os.write(1, sys.argv[1].encode() + b'x' * 4000000)
os.write(2, b'end')
""", argument, "--", "--timeout", cwd=nested)
        data = argument.encode() + b"x" * 4000000 + b"end"
        self.assertEqual(result["bytes"], len(data))
        self.assertEqual(result["sha256"], hashlib.sha256(data).hexdigest())
        self.assertEqual(result["exit"], 0)
        self.assertGreaterEqual(result["ms"], 0)
        self.assertEqual(result["before"], {"head": self.head, "dirty": False})
        self.assertEqual(result["before"], result["after"])
        self.assertNotIn("tail", result)
        self.assertLess(len(json.dumps(result)), 400)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_brief_runs_each_time_and_preserves_success_evidence(self):
        command = [*PYTHON, "open('../runs', 'a').write('x'); print('summary')"]
        full = self.check(*command)
        brief = self.check(*command, brief=True)
        self.assertEqual((self.root / "runs").read_text(), "xx")
        self.assertEqual(brief["head"], self.head)
        self.assertIs(brief["dirty"], False)
        self.assertGreaterEqual(brief.pop("ms"), 0)
        full.pop("ms")
        self.assertEqual(full.pop("after"), full["before"])
        full.update(full.pop("before"))
        self.assertEqual(brief, full)

    def test_brief_preserves_failure_and_timeout_diagnostics(self):
        for command, code, reason in [
            ("raise SystemExit(7)", 1, "nonzero_exit"),
            ("import time; time.sleep(15)", 124, "timeout"),
            ("open('source', 'w').close()", 1, "worktree_changed"),
        ]:
            with self.subTest(reason=reason):
                result = self.check(*PYTHON, "print('detail', flush=True); " + command,
                                    code=code, timeout=1, brief=True)
                self.assertEqual(result["error"], reason)
                self.assertEqual(result["tail"], "detail\n")
                self.assertEqual(result["before"], {"head": self.head, "dirty": False})
                self.assertEqual(result["after"], {"head": self.head, "dirty": reason == "worktree_changed"})

    def test_full_head_required_and_compared_before_launch(self):
        command = [*PYTHON, "open('../ran', 'a').write('x')"]
        for invalid in ("", self.head[:12], "HEAD", "x" * 40, "1" * 63):
            with self.subTest(invalid=invalid):
                self.assertEqual(self.invoke("--expect-head", invalid, "--", *command).returncode, 2)
        for wrong in ("0" * 40, "1" * 64):
            result = self.check(*command, head=wrong, brief=True, code=2)
            self.assertEqual(result["error"], "head_mismatch")
            self.assertEqual(result["before"]["head"], self.head)
            self.assertIsNone(result["after"])
            self.assertIsNone(result["exit"])
        self.assertFalse((self.root / "ran").exists())
        raw = self.check(*command, head=self.head.upper(), fmt="raw", brief=True)
        self.assertEqual(raw["head"], self.head)
        self.assertNotIn("tests", raw)
        self.assertNotIn("format", raw)
        self.assertEqual((self.root / "ran").read_text(), "x")

    @unittest.skipUnless(shutil.which("node"), "Node.js unavailable")
    def test_node_tap_and_spec_from_real_runner(self):
        (self.repo / "suite.js").write_text("""
const {describe, it} = require('node:test');
describe('suite', () => {
  it('one', () => {});
  it('two', () => {});
});
""")
        self.git("add", "suite.js")
        self.git("commit", "-qm", "tests")
        head = self.git("rev-parse", "HEAD")
        for reporter in ("tap", "spec"):
            with self.subTest(reporter=reporter):
                result = self.check("node", "--test", "--test-reporter=" + reporter, "suite.js",
                                    fmt="node", head=head, brief=True)
                self.assertEqual(result["tests"], dict(total=2, passed=2, failed=0, skipped=0,
                                                      cancelled=0, todo=0))
                self.assertEqual(result["format"], "node")
                self.assertEqual(result["head"], head)
                self.assertNotIn("tail", result)

    def test_real_unittest_counts_and_failures(self):
        program = """
import unittest
class Example(unittest.TestCase):
    def test_success(self): pass
"""
        result = self.check(*PYTHON, program + "unittest.main()", head=self.head,
                            fmt="unittest", brief=True)
        self.assertEqual(result["tests"], dict(total=1, passed=1, failed=0, skipped=0))
        result = self.check(*PYTHON, program + """
    def test_bad(self): self.fail('bad')
    def test_error(self): raise ValueError()
    def test_skip(self): self.skipTest('skip')
unittest.main()
""", fmt="unittest", code=1)
        self.assertEqual(result["error"], "nonzero_exit")
        self.assertEqual(result["review"], "failed_tests")
        self.assertEqual(result["tests"], dict(total=4, passed=1, failed=1, skipped=1, errors=1))
        self.assertEqual(result["before"], result["after"])

    def test_unreliable_or_incomplete_summaries_require_review_even_on_zero_exit(self):
        node = ("# tests 2\n# suites 0\n# pass 2\n# fail 0\n# cancelled 0\n"
                "# skipped 0\n# todo 0\n# duration_ms 4.8\n")
        unit = "Ran 2 tests in 0.001s\n\nOK\n"
        for fmt, output, reason in [
            ("node", "ok 1 - pass\n", "missing_summary"),
            ("node", node[:-1], "incomplete_summary"),
            ("node", node.replace("# pass 2", "# pass 1"), "invalid_summary"),
            ("node", node.replace("# pass", "ℹ pass"), "invalid_summary"),
            ("node", node.replace("pass 2", "pass 1").replace("todo 0", "todo 1"), "skipped_or_pending"),
            ("node", node.replace("pass 2", "pass 1").replace("fail 0", "fail 1"), "exit_conflict"),
            ("node", node.replace(" 2", " 0"), "no_tests"),
            ("unittest", unit.replace("2 tests", "0 tests"), "no_tests"),
            ("unittest", unit.replace("OK", "OK (skipped=1)"), "skipped_or_pending"),
            ("unittest", unit.replace("OK", "OK (expected failures=1)"), "skipped_or_pending"),
            ("unittest", unit.replace("OK", "OK (skipped=1, skipped=1)"), "invalid_summary"),
            ("unittest", unit.replace("OK", "OK (skipped=3)"), "invalid_summary"),
            ("unittest", unit.replace("OK", "OK (errors=1)"), "invalid_summary"),
            ("unittest", unit[:-1], "incomplete_summary"),
            ("unittest", unit + ("x" * 9000) + "\n" + unit, "multiple_summaries"),
            ("unittest", unit + "more\n", "trailing_output"),
        ]:
            with self.subTest(fmt=fmt, output=output[:120]):
                result = self.check(*PYTHON, "import sys; sys.stdout.write(sys.argv[1])", output,
                                    fmt=fmt, brief=True, code=1)
                self.assertEqual(result["error"], "tests_review")
                self.assertEqual(result["review"], reason)
                self.assertEqual(result["exit"], 0)
                self.assertEqual(result["before"], result["after"])
                self.assertLessEqual(len(result["tail"]), 2048)

    def test_colored_stream_over_long_lines_and_chunk_boundaries(self):
        footer = "".join("\x1b[34mℹ " + item + "\x1b[39m\r\n" for item in
                         ("tests 2", "suites 0", "pass 2", "fail 0", "cancelled 0",
                          "skipped 0", "todo 0", "duration_ms 8.5"))
        result = self.check(*PYTHON, """
import os, sys, time
os.write(1, b'x' * 4000000 + b'\\n')
data = sys.argv[1].encode()
os.write(1, data[:6])
time.sleep(0.02)
os.write(2, data[6:])
""", footer, fmt="node", brief=True)
        self.assertEqual(result["tests"]["passed"], 2)
        self.assertEqual(result["sha256"], hashlib.sha256(b"x" * 4000000 + b"\n" + footer.encode()).hexdigest())
        self.assertNotIn("tail", result)

    def test_valid_summary_cannot_override_exit_git_or_timeout(self):
        program = "print('Ran 1 test in 0.01s\\n\\nOK', flush=True); "
        for command, code, reason in [
            ("raise SystemExit(6)", 1, "nonzero_exit"),
            ("import time; time.sleep(15)", 124, "timeout"),
            ("open('source', 'w').close()", 1, "worktree_changed"),
        ]:
            with self.subTest(reason=reason):
                result = self.check(*PYTHON, program + command, code=code, timeout=1,
                                    head=self.head, fmt="unittest", brief=True)
                self.assertEqual(result["error"], reason)
                self.assertEqual(result["tests"]["total"], 1)
                self.assertIn("tail", result)

    def test_failed_test_only_returns_bounded_combined_tail(self):
        result = self.check(*PYTHON, """
import os
os.write(1, b'prefix' + b'x' * 1000000)
os.write(2, bytes([255]) + b' failed')
raise SystemExit(7)
""", code=1)
        self.assertEqual(result["exit"], 7)
        self.assertEqual(result["error"], "nonzero_exit")
        self.assertEqual(len(result["tail"]), 2048)
        self.assertTrue(result["tail"].endswith("\ufffd failed"))
        self.assertNotIn("prefix", result["tail"])

    def test_process_errors(self):
        missing = self.check("./no-such-program", code=2)
        self.assertEqual(missing["error"], "process")
        self.assertIsNone(missing["exit"])
        killed = self.check(*PYTHON, "import os, signal; os.kill(os.getpid(), signal.SIGTERM)", code=1)
        self.assertLess(killed["exit"], 0)

    def test_reject_missing_delimiter_command_bad_timeout_and_redirected_git(self):
        for argv in [[], ["--"], ["git", "status"], ["--timeout", "0", "--", "true"],
                     ["--timeout", "3601", "--", "true"]]:
            with self.subTest(argv=argv):
                self.assertEqual(self.invoke(*argv).returncode, 2)
        self.env["GIT_DIR"] = str(self.repo / ".git")
        self.assertEqual(self.invoke("--", "true").returncode, 2)

    def test_skip_before_launch_on_non_repository_or_dirty_tree(self):
        command = [*PYTHON, "open('../ran', 'w').close()"]
        outside = self.root / "outside"
        outside.mkdir()
        self.assertEqual(self.check(*command, cwd=outside, code=2)["error"], "git_before")
        (self.repo / "outside-scope").touch()
        dirty = self.check(*command, cwd=self.repo / ".agentdesk", code=2)
        self.assertEqual(dirty["error"], "dirty_before")
        self.assertTrue(dirty["before"]["dirty"])
        self.assertFalse((self.root / "ran").exists())
        self.assertFalse((self.repo / "ran").exists())

    def test_reject_dirty_after_zero_exit(self):
        result = self.check(*PYTHON, "open('source','w').close()", code=1)
        self.assertEqual(result["error"], "worktree_changed")
        self.assertEqual(result["exit"], 0)
        self.assertEqual(result["after"], {"head": self.head, "dirty": True})
        self.assertEqual((self.repo / "source").read_text(), "")

    def test_reject_clean_head_or_branch_change(self):
        result = self.check("git", "commit", "--allow-empty", "-qm", "new", code=1)
        self.assertEqual(result["error"], "worktree_changed")
        self.assertNotEqual(result["after"]["head"], self.head)
        self.assertFalse(result["after"]["dirty"])
        switched = self.check("git", "checkout", "--detach", "-q", code=1)
        self.assertEqual(switched["error"], "branch_changed")

    def test_missing_git_after_zero_exit(self):
        result = self.check(*PYTHON, "import os; os.rename('.git','hidden')", code=1)
        self.assertEqual(result["error"], "git_after")
        self.assertIsNone(result["after"])

    def test_timeout_after_pipe_closes(self):
        result = self.check(*PYTHON, "import os,time; os.close(1); os.close(2); time.sleep(15)",
                            timeout=1, code=124)
        self.assertEqual(result["error"], "timeout")
        self.assertLess(result["exit"], 0)

    def test_host_cancellation_stops_check(self):
        marker = self.root / "running"
        command = [sys.executable, "-IB", SCRIPT, "--", *PYTHON,
                   "import os,pathlib,time; pathlib.Path('../running').write_text(str(os.getpid())); time.sleep(10)"]
        with subprocess.Popen(command, cwd=self.repo, env=self.env) as proc:
            for _ in range(150):
                if marker.exists() and marker.read_text():
                    break
                time.sleep(0.02)
            proc.terminate()
            self.assertEqual(proc.wait(timeout=3), 128 + signal.SIGTERM)
            with self.assertRaises(ProcessLookupError):
                os.kill(int(marker.read_text()), 0)

    def test_timeout_reaps_group_even_if_leader_exited_successfully(self):
        import fcntl
        program = """
import fcntl, signal, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
lock = open('../held', 'w')
fcntl.flock(lock, fcntl.LOCK_EX)
print('locked', flush=True)
time.sleep(15)
"""
        result = self.check(*PYTHON, """
import subprocess, sys
subprocess.Popen([sys.executable, '-IB', '-c', sys.argv[1]])
""", program, timeout=1, code=124)
        self.assertEqual(result["error"], "timeout")
        self.assertEqual(result["exit"], 0)
        self.assertIn("locked", result["tail"])
        with (self.root / "held").open() as lock:
            for _ in range(20):
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    time.sleep(0.05)
            else:
                self.fail("child still holds the lock after timeout")
