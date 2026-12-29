"""Real Git worktrees and sealed CLI, local test credentials only."""
import json
import sys
import unittest

import test_v3_flow as flow


class Submit(unittest.TestCase):
    setUpClass = classmethod(flow.SkillFlow.setUpClass.__func__)
    command = flow.SkillFlow.command
    bind = flow.SkillFlow.bind
    assign = flow.SkillFlow.assign
    implement = flow.SkillFlow.implement
    deliver = flow.SkillFlow.deliver

    def setUp(self):
        flow.SkillFlow.setUp(self)
        self.key, self.ticket = self.assign("FE")
        self.tree = self.trees["FE"]
        self.web = self.tree / "web"
        self.web.mkdir()

    def git(self, *args):
        return flow.git(self.tree, *args)

    def submit(self, *paths, reject=False, **data):
        return self.command("submit", self.key, "--ticket", self.ticket, role="FE", reject=reject,
                            data={**dict(paths=list(paths), message="实现"), **data})

    def test_explicit_files_and_independent_delivery(self):
        base = self.git("rev-parse", "HEAD")
        (self.web / "按钮").write_text("ok\n")
        (self.web / "old").write_text("remove\n")
        self.git("add", "web/old")
        result = self.submit("web/按钮", "web/old")
        first = self.git("rev-parse", "HEAD")
        self.assertEqual(result, dict(implementation=first, changed=2, clean=True))
        self.assertEqual(self.git("rev-parse", "HEAD^"), base)
        self.submit("web/按钮", "web/old", reject=True)
        (self.web / "old").unlink()
        (self.web / "按钮").write_text("new\n")
        second = self.submit("web/按钮", "web/old")["implementation"]
        self.assertEqual(self.git("rev-parse", "HEAD^"), first)
        self.assertFalse((self.tree / ".agentdesk/deliveries").exists())
        report = self.deliver("FE", self.key, self.ticket)
        self.assertEqual(self.git("rev-parse", report + "^"), second)
        (self.web / "按钮").write_text("more\n")
        self.submit("web/按钮", reject=True)
        self.assertEqual(self.git("rev-parse", "HEAD"), report)

    def test_reject_paths_state_and_foreign_changes(self):
        head = self.git("rev-parse", "HEAD")
        (self.web / "a").write_text("test\n")
        for paths in ([], ["web/"], ["web"], ["web/*"], ["web/../a"], ["web/a", "web/A"],
                      ["web/.agentdesk/key"], ["web/AGENTS.md"], ["server/a"], ["web/a", "web/a"]):
            self.submit(*paths, reject=True)
        self.submit("web/a", reject=True, message=" ")
        self.submit("web/a", reject=True, force=True)
        (self.tree / "other").write_text("foreign\n")
        self.submit("web/a", reject=True)
        self.assertFalse(self.git("diff", "--cached", "--name-only"))
        self.git("add", "other")
        self.submit("web/a", reject=True)
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "other")
        self.assertEqual(self.git("rev-parse", "HEAD"), head)

    def test_partial_stage_symlink_and_operation_in_progress(self):
        file = self.web / "a"
        file.symlink_to("../outside")
        self.submit("web/a", reject=True)
        file.unlink()
        file.write_text("one\n")
        self.git("add", "web/a")
        file.write_text("two\n")
        self.submit("web/a", reject=True)
        self.assertEqual(self.git("show", ":web/a"), "one")
        self.assertEqual(file.read_text(), "two\n")
        file.write_text("one\n")
        (self.tree / self.git("rev-parse", "--git-path", "CHERRY_PICK_HEAD")).write_text(
            self.git("rev-parse", "HEAD") + "\n")
        self.submit("web/a", reject=True)

    def test_submit_binds_to_pre_stage_working_snapshot(self):
        path = self.web / "a"
        path.write_text("one\n")
        check = self.script.with_name("v3_check.py")
        result = flow.run(self.tree, sys.executable, "-IB", check, "--brief", "--working",
                          "--", sys.executable, "-IB", "-c", "pass")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        digest = json.loads(result.stdout)["worktree_sha256"]
        path.write_text("two\n")
        self.submit("web/a", worktree_sha256=digest, reject=True)
        self.assertFalse(self.git("diff", "--cached", "--name-only"))
        path.write_text("one\n")
        self.assertTrue(self.submit("web/a", worktree_sha256=digest)["clean"])

    def test_reverted_foreign_history(self):
        self.implement("FE", "other")
        self.git("revert", "--no-edit", "HEAD")
        (self.web / "a").write_text("test\n")
        self.submit("web/a", reject=True)
        self.assertFalse(self.git("diff", "--cached", "--name-only"))

    def test_stop_on_failed_hook_and_changed_tree(self):
        head = self.git("rev-parse", "HEAD")
        (self.web / "a").write_text("test\n")
        hook = self.tree / self.git("rev-parse", "--git-path", "hooks/pre-commit")
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        self.submit("web/a", reject=True)
        self.assertEqual(self.git("rev-parse", "HEAD"), head)
        self.assertEqual(self.git("show", ":web/a"), "test")
        hook.write_text("#!/bin/sh\necho 'edited' >web/a\ngit add -- web/a\n")
        self.submit("web/a", reject=True)
        self.assertEqual(self.git("show", "HEAD:web/a"), "edited")
        self.assertFalse((self.tree / ".agentdesk/deliveries").exists())
