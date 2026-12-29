"""Real linked Git trees and sealed package, simulated thread identities."""
import json
import unittest

import test_v3_flow as flow

git = flow.git


class ReadOnlyFocus(unittest.TestCase):
    setUpClass = classmethod(flow.SkillFlow.setUpClass.__func__)
    setUp = flow.SkillFlow.setUp
    command = flow.SkillFlow.command
    bind = flow.SkillFlow.bind
    assign = flow.SkillFlow.assign
    deliver = flow.SkillFlow.deliver
    implement = flow.SkillFlow.implement

    def snapshot(self):
        state = next((self.pm / ".git/agentdesk-v3").glob("*/runtime.json"))
        return (state.stat().st_ino, state.read_bytes(), git(self.pm, "show-ref"),
                {k: git(t, "status", "--porcelain") for k, t in self.trees.items()})

    def check(self, *args, role="FE", reject=False):
        old = self.snapshot()
        view = self.command("focus", *args, role=role, reject=reject)
        self.assertEqual(old, self.snapshot())
        if view:
            for session in self.sessions.values():
                self.assertNotIn(session, json.dumps(view))
        return view

    def test_unsent_and_sent_do_not_create_ack(self):
        key = self.command("task", data=dict(goal="前端", role="FE", paths=["web/"],
                                            accept=["可运行"], checks=["unit"]))["id"]
        run = self.command("dispatch", key)
        tree = self.trees["FE"] = self.home / "frontend"
        git(self.pm, "worktree", "add", "-qb", "frontend", tree, run["base"])
        self.bind("FE")
        self.assertEqual(self.check(key)["action"], "verify_offer")
        self.assertEqual(self.check(role="PM")["tasks"][0]["transport"], "unconfirmed")
        self.command("sent", key, "--ticket", run["ticket"], data=dict(
            destination=self.sessions["FE"], receipt="simulated-send"))
        self.assertFalse(self.check(key)["started"])
        self.assertEqual(self.check(role="PM")["tasks"][0]["transport"], "sent")
        (tree / "untracked").write_text("preserve")
        self.assertEqual(self.check(key)["action"], "investigate")
        self.assertEqual(self.check(role="PM")["actions"], {"reserved": 1})

    def test_dirty_index_commit_and_report(self):
        key, ticket = self.assign("FE")
        view = self.check(key, "--ticket", ticket)
        self.assertEqual((view["action"], view["ticket"]), ("resume", ticket))
        impl = self.implement("FE")
        self.assertEqual(self.check(key)["action"], "verify_impl")
        tree = self.trees["FE"]
        file = tree / "web/component.txt"
        file.write_text("stage")
        git(tree, "add", "web/component.txt")
        file.write_text("later")
        for i in range(10):
            (tree / "web" / str(i)).write_text("temp")
        view = self.check(key)
        self.assertEqual(view["action"], "reconcile")
        self.assertEqual(view["context"]["head"], impl)
        self.assertEqual(view["context"]["committed"]["count"], 1)
        self.assertEqual(view["context"]["pending"]["count"], 11)
        self.assertTrue(view["context"]["pending"]["truncated"])
        self.assertEqual(git(tree, "show", ":web/component.txt"), "stage")
        self.assertEqual(file.read_text(), "later")
        git(tree, "add", "web")
        git(tree, "commit", "-qm", "follow-up")
        report = self.deliver("FE", key, ticket)
        view = self.check(key)
        self.assertEqual((view["action"], view["report"]), ("reported", report))
        self.assertEqual(self.check(role="PM")["actions"], {"pickup": 1})

    def test_held_stale_ticket_wrong_role_branch_and_in_progress_git(self):
        key, ticket = self.assign("FE")
        self.assign("BE")
        self.check(key, "--ticket", ticket + "x", reject=True)
        self.check(key, role="BE", reject=True)
        self.check(key, role="PM", reject=True)
        self.check(reject=True)
        self.check("--ticket", ticket, role="PM", reject=True)
        self.command("block", key, data=dict(reason="暂停", owner="PM", until="确认"))
        self.assertEqual(self.check(key)["action"], "held")
        self.command("resume", key, data=dict(reason="确认"))
        tree = self.trees["FE"]
        git(tree, "branch", "-m", "unexpected")
        self.check(key, reject=True)

    def test_return_then_new_attempt(self):
        key, ticket = self.assign("FE")
        impl = self.implement("FE")
        report = self.deliver("FE", key, ticket)
        self.command("collect", key, "--ticket", ticket, "--report", report)
        self.command("review", key, "--report", report, data=dict(decision="return", reason="复测失败"))
        self.assertEqual(self.check(key)["action"], "returned")
        new = self.command("dispatch", key)
        self.check(key, "--ticket", ticket, reject=True)
        git(self.trees["FE"], "switch", "-qc", "rework", new["base"])
        self.command("start", key, "--ticket", new["ticket"], role="FE")
        view = self.check(key)
        self.assertEqual((view["action"], view["ticket"]), ("resume", new["ticket"]))
        self.assertEqual(view["rework"]["implementation"], impl)
        self.assertEqual(view["rework"]["reason"], "复测失败")

    def test_pending_requests_decisions_and_finished_tasks(self):
        self.command("note", "decisions", data=dict(text="约定", source="说明"))
        key, ticket = self.assign("FE")
        q = self.command("request", "FE", role="FE", data=dict(goal="追加需求"))["request"]
        impl = self.implement("FE")
        report = self.deliver("FE", key, ticket)
        self.command("collect", key, "--ticket", ticket, "--report", report)
        self.command("review", key, "--report", report, data=dict(
            decision="accept", reason="复测", checks={"unit": "pass: 已验证"}))
        git(self.pm, "merge", "--no-ff", "-qm", "merge", impl)
        view = self.check(role="PM")
        self.assertTrue(view["tasks"][0]["contains_implementation"])
        self.assertEqual(view["actions"], {"integrate": 1})
        self.command("integrate", key, "--report", report, data=dict(evidence="fixture"))
        view = self.check(role="PM")
        self.assertEqual(view["requests"], [q])
        self.assertEqual(view["decisions"], ".agentdesk/notes/decisions.json")
        self.assertEqual((view["tasks"], view["closed"]), ([], {"done": 1}))
        self.assertNotIn("追加需求", json.dumps(view, ensure_ascii=False))
        self.assertNotIn(q, json.dumps(self.check(key)))
