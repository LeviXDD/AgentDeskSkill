"""Use real local Git objects; no host threads, user credentials or network."""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "skills/agentdesk/scripts/v3_git.py"
SPEC = importlib.util.spec_from_file_location("v3_git", SCRIPT)
G = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(G)
REPORT = ".agentdesk/deliveries/T012-a1.json"


class GitEvidence(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.root = Path(sandbox.name).resolve()
        self.repo = self.root / "测试项目"
        self.repo.mkdir()
        self.run_git("init", "-q")
        self.run_git("symbolic-ref", "HEAD", "refs/heads/main")
        self.put("api/index.py", "old")
        self.put("private/key", "private")
        self.base = self.snapshot()

    def run_git(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=Test",
                        "-c", "user.email=test@example.invalid", *args],
                       env=env, check=True, capture_output=True)

    def put(self, name, body):
        dest = self.repo / name
        dest.parent.mkdir(exist_ok=True, parents=True)
        dest.write_text(body, encoding="utf-8")

    def snapshot(self):
        self.run_git("add", "-A")
        self.run_git("commit", "-qm", "fixture")
        return G.commit(self.repo)

    def test_collect_without_pm_checkout_and_reject_git_environment(self):
        self.put("api/接口.py", "new")
        implementation = self.snapshot()
        self.put(REPORT, '{"summary":"实现"}\n')
        delivery = self.snapshot()
        self.run_git("branch", "dev", delivery)
        self.run_git("checkout", "-q", "-b", "pm", self.base)
        self.assertFalse((self.repo / REPORT).exists())
        self.run_git("replace", delivery, self.base)
        with patch.dict(os.environ, GIT_DIR="/invalid", GIT_WORK_TREE="/invalid",
                        GIT_EXTERNAL_DIFF="false", GIT_CONFIG_COUNT="bogus"):
            self.assertEqual(G.commit(self.repo, "refs/heads/dev"), delivery)
            self.assertEqual(G.git(self.repo, "branch", "--show-current"), "pm")
            self.assertEqual(G.git(self.repo, "status", "--porcelain=v1"), "")
            self.assertEqual(G.verify_delivery(self.repo, self.base, delivery, REPORT, ["api/"]),
                             (implementation, '{"summary":"实现"}\n', ["api/接口.py"]))
        self.assertEqual(G.commit(self.repo), self.base)
        self.assertFalse((self.repo / REPORT).exists())

    def test_qa_empty_diff_and_stale_checkout(self):
        self.put(REPORT, "{}")
        delivery = self.snapshot()
        self.put(REPORT, "stale")
        self.assertEqual(G.verify_delivery(self.repo, self.base, delivery, REPORT, ["api/"]),
                         (self.base, "{}", []))
        with self.assertRaises(ValueError):
            G.blob(self.repo, self.base, REPORT)

    def test_reject_wrong_path_mixed_commit_and_replaced_report(self):
        self.put(REPORT, "v1")
        self.put("api/index.py", "changed")
        mixed = self.snapshot()
        self.put(REPORT, "v2")
        replaced = self.snapshot()
        for sha, path in ((mixed, REPORT), (replaced, REPORT), (self.base, REPORT),
                          (mixed, REPORT.replace("-a1", "-a2")), (mixed, "api/index.py")):
            with self.subTest(sha=sha, path=path), self.assertRaises(ValueError):
                G.verify_delivery(self.repo, self.base, sha, path, ["api/"])

    def test_rename_in_and_out_both_require_source_and_target_scope(self):
        (self.repo / "private/key").rename(self.repo / "api/key")
        end = self.snapshot()
        for allowed in (["api/"], ["private/"], ["api/key", "private"]):
            with self.subTest(allowed=allowed), self.assertRaises(ValueError):
                G.verify_changes(self.repo, self.base, end, allowed)
        self.assertEqual(G.verify_changes(self.repo, self.base, end, ["api/key", "private/"]),
                         ["api/key", "private/key"])

    def test_disallowed_descendants_control_files_and_stale_base(self):
        self.put("api/internals/secrets", "file")
        first = self.snapshot()
        with self.assertRaises(ValueError):
            G.verify_changes(self.repo, self.base, first, ["api/"], ["API/internals/"])
        self.assertFalse(G.ancestor(self.repo, first, self.base))
        with self.assertRaises(ValueError):
            G.verify_changes(self.repo, first, self.base, ["api/"])
        self.put("docs/pm/queue", "control")
        head = self.snapshot()
        with self.assertRaises(ValueError):
            G.verify_changes(self.repo, first, head, ["docs/"])

    def test_symbolic_link_and_submodule_are_not_business_blobs(self):
        (self.repo / "api/symlink").symlink_to("../private/key")
        symlink = self.snapshot()
        with self.assertRaises(ValueError):
            G.blob(self.repo, symlink, "api/symlink")
        with self.assertRaises(ValueError):
            G.verify_changes(self.repo, self.base, symlink, ["api/"])
        self.run_git("update-index", "--add", "--cacheinfo", "160000", self.base, "api/sub")
        self.run_git("commit", "-qm", "gitlink")
        with self.assertRaises(ValueError):
            G.verify_changes(self.repo, symlink, G.commit(self.repo), ["api/"])

    def test_paths_and_concurrent_work(self):
        for bad in (None, "a", [], [""], ["./"], ["a//"], ["a/../"], ["../secret"],
                    ["/x"], ["x y"], ["x\\y"], ["*.txt"], ["x/[ab]"], ["foo\n"],
                    [".GIT/index"], [".agentdesk/"], ["docs/PM/state"], [".codex/config.toml"],
                    ["AGENTS.md"], ["api/AGENTS.md"], ["C:/x"]):
            with self.subTest(paths=bad), self.assertRaises(ValueError):
                G.paths_ok(bad)
        G.paths_ok(["api/", "docs/test.md", "前端/"])
        self.assertTrue(G.overlap(["api/v1/test"], ["api/"]))
        self.assertTrue(G.overlap(["src/", "UI/"], ["ui/test.js"]))
        self.assertFalse(G.overlap(["api/", "web/file"], ["api2/", "web/file2"]))

    def test_git_query_rejects_writes_bad_commit_and_unknown_objects(self):
        for args in (("add", "."), ("symbolic-ref", "HEAD", "refs/heads/other"),
                     ("log", "--output=unexpected"), ("diff", "--ext-diff")):
            with self.subTest(args=args), self.assertRaises(ValueError):
                G.git(self.repo, *args)
        with self.assertRaises(ValueError):
            G.commit(self.repo, "--help")
        with self.assertRaises(ValueError):
            G.ancestor(self.repo, self.base, "0" * 40)
        with self.assertRaises(ValueError):
            G.blob(self.repo, "HEAD", "api/index.py")
        self.assertFalse((self.repo / "unexpected").exists())
