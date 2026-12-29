"""Exercise PM plan + stage in real Git worktrees. Sessions are fixture IDs."""
from pathlib import Path
import unittest

import test_v3_flow as flow
import test_v3_pm as pm


class Launch(unittest.TestCase):
    setUpClass = classmethod(flow.SkillFlow.setUpClass.__func__)
    setUp = flow.SkillFlow.setUp
    command = flow.SkillFlow.command
    bind = flow.SkillFlow.bind
    assign = flow.SkillFlow.assign
    deliver = flow.SkillFlow.deliver
    implement = flow.SkillFlow.implement
    meta = pm.Batch.meta
    head = pm.Batch.head

    def proposal(self, *roles):
        head = self.head()
        targets = {}
        for role in roles:
            self.trees[role] = self.home / role
            flow.git(self.pm, "worktree", "add", "--detach", self.trees[role], head)
            targets[role] = {"meta": self.meta(role), "from": head}
        return dict(head=head, tasks=[pm.spec(role) for role in roles], stage=targets)

    def test_bootstrap_preview_and_unsent_original_offers(self):
        self.trees["PM"] = self.pm = self.home / "fresh"
        flow.repository(self.pm)
        p = dict(self.proposal("FE", "BE"), project=dict(goal="测试", roles=flow.ROLES),
                 pm=self.meta("PM"))
        view = self.command("plan", data=p)
        self.assertEqual([r["role"] for r in view["preview"]], ["FE", "BE"])
        self.assertNotIn("offers", view)
        self.assertFalse((self.pm / ".git/agentdesk-v3").exists())
        self.assertEqual(self.head(), p["head"])
        self.assertEqual(flow.git(self.trees["FE"], "branch", "--show-current"), "")
        result = self.command("plan", "--apply", data=p)
        self.assertFalse(result["sent"])
        self.assertEqual(set(result["offers"]), {"T001", "T002"})
        self.assertEqual(self.head(), result["head"])
        self.command("plan", "--apply", data=p, reject=True)
        for row in result["tasks"]:
            role, key, ticket = row["role"], row["id"], row["ticket"]
            tree = self.trees[role]
            self.assertEqual(flow.git(tree, "branch", "--show-current"), "agentdesk/" + ticket)
            self.assertEqual(flow.git(tree, "rev-parse", "HEAD"), row["base"])
            offer = self.command("offer", key, "--ticket", ticket)
            self.assertEqual(result["offers"][key], dict(offer, role=role))
            self.assertNotIn(self.sessions[role], flow.git(self.pm, "show", "HEAD:.agentdesk/tasks/" + key + ".json"))
            self.assertFalse(self.command("start", key, "--ticket", ticket, role=role)["duplicate"])

    def test_all_targets_checked_before_any_write(self):
        p = self.proposal("FE", "BE")
        fe, be = p["stage"]["FE"], p["stage"]["BE"]
        path = next((self.pm / ".git/agentdesk-v3").glob("*/runtime.json"))
        before = path.read_bytes()
        for targets in [None, {}, {"FE": fe}, {"FE": fe, "BE": fe},
                        {"FE": fe, "BE": dict(be, ticket="fake")},
                        {"FE": fe, "BE": dict(be, **{"from": "a" * 40})},
                        {"FE": fe, "BE": dict(be, meta=dict(be["meta"], id=fe["meta"]["id"]))},
                        {"FE": fe, "BE": dict(be, reuse=p["head"])}]:
            self.command("plan", "--apply", data=dict(p, stage=targets), reject=True)
        (self.trees["BE"] / "unowned").write_text("mine")
        self.command("plan", "--apply", data=p, reject=True)
        self.assertEqual((self.trees["BE"] / "unowned").read_text(), "mine")
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.head(), p["head"])
        self.assertEqual(flow.git(self.trees["FE"], "branch", "--show-current"), "")

    def test_pending_tasks_never_receive_offers(self):
        p = self.proposal("FE", "BE")
        p["tasks"][1]["risk"] = "owner"
        p["tasks"].extend([pm.spec("FE"), pm.spec("BE", depends=["T001"])])
        self.command("plan", "--apply", data=p, reject=True)
        del p["stage"]["BE"]
        self.command("plan", data=p)
        result = self.command("plan", "--apply", data=p)
        self.assertEqual(set(result["offers"]), {"T001"})
        self.assertTrue(all("wait" in t and "ticket" not in t for t in result["tasks"][1:]))
        self.assertEqual(flow.git(self.trees["BE"], "branch", "--show-current"), "")

    def test_reuse_old_reviewed_branch_and_reject_stale_plan(self):
        key, ticket = self.assign("FE")
        self.implement("FE")
        report = self.deliver("FE", key, ticket)
        old = flow.git(self.trees["FE"], "symbolic-ref", "HEAD")
        self.command("pickup", key, "--ticket", ticket)
        self.command("review", key, "--report", report, data=dict(
            decision="accept", reason="独立验收", checks={"unit": "pass: 检查"}))
        flow.git(self.pm, "merge", "--no-ff", "-m", "merge", report + "^")
        self.command("finish", data=dict(head=self.head(), items={key: dict(report=report, evidence="回归")}))
        p = dict(head=self.head(), tasks=[pm.spec("FE")], stage={"FE": dict(meta=self.meta("FE"), reuse=ticket)})
        self.command("plan", "--apply", data=p, reject=True)
        p["stage"]["FE"]["reuse"] = report
        result = self.command("plan", "--apply", data=p)
        self.assertEqual(set(result["offers"]), {"T002"})
        self.command("plan", "--apply", data=p, reject=True)
        self.assertEqual(self.head(), result["head"])
        self.assertEqual(flow.git(self.pm, "rev-parse", old), report)

    def test_resume_after_second_checkout_fails_without_replaying_plan(self):
        p = self.proposal("FE", "BE")
        tree = self.trees["BE"]
        lock = Path(flow.git(tree, "rev-parse", "--absolute-git-dir")) / "index.lock"
        lock.write_text("busy")
        self.command("plan", "--apply", data=p, reject=True)
        self.assertEqual(lock.read_text(), "busy")
        lock.rename(self.home / "saved.lock")
        before = self.head()
        self.command("plan", "--apply", data=p, reject=True)
        tasks = self.command("recover")["tasks"]
        self.assertEqual(len(tasks), 2)
        self.assertTrue(all(row["transport"] == "unconfirmed" for row in tasks))
        jobs = {row["id"]: dict(p["stage"][row["role"]], ticket=row["ticket"]) for row in tasks}
        self.assertEqual(flow.git(self.trees["FE"], "branch", "--show-current"), "agentdesk/" + jobs["T001"]["ticket"])
        self.assertEqual(flow.git(tree, "branch", "--show-current"), "")
        self.assertEqual(set(self.command("stage", data=jobs)["offers"]), set(jobs))
        self.assertEqual(self.head(), before)
