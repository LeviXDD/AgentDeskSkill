"""Sealed command on real local Git worktrees, simulated host bindings only."""
import json
import unittest

import test_v3_flow as flow
import test_v3_pm as pm


class ReviewedMerge(unittest.TestCase):
    setUpClass = classmethod(flow.SkillFlow.setUpClass.__func__)
    setUp = flow.SkillFlow.setUp
    command = flow.SkillFlow.command
    bind = flow.SkillFlow.bind
    implement = flow.SkillFlow.implement
    deliver = flow.SkillFlow.deliver
    states = flow.SkillFlow.states
    meta = pm.Batch.meta
    head = pm.Batch.head
    plan = pm.Batch.plan
    trees_for = pm.Batch.trees_for

    def pair(self, *, review=True, hidden=False, paths=None):
        paths = paths or {role: prefix + "component.txt" for role, prefix in flow.PATHS.items()}
        rows = self.plan(*(dict(pm.spec(role), paths=[path]) for role, path in paths.items()))
        self.command("stage", data=self.trees_for(rows))
        reports, tickets = {}, {}
        for row in rows:
            key, role, ticket = row["id"], row["role"], row["ticket"]
            tickets[key] = ticket
            self.command("start", key, "--ticket", ticket, role=role)
            if hidden and role == "BE":
                self.implement(role, "outside")
                flow.git(self.trees[role], "revert", "--no-edit", "HEAD")
            impl = self.implement(role, paths[role])
            if hidden and role == "BE":
                # New workers refuse this before delivery. Also exercise the independent
                # PM guard with a manually constructed, otherwise valid legacy report.
                self.command("start", key, "--ticket", ticket, role=role, reject=True)
                self.deliver(role, key, ticket, reject=True)
                tree = self.trees[role]
                file = tree / ".agentdesk/deliveries" / (key + "-a1.json")
                self.assertFalse(file.exists())
                file.parent.mkdir(exist_ok=True)
                card = json.loads((tree / ".agentdesk/tasks" / (key + ".json")).read_text())
                file.write_text(json.dumps(dict(task=key, revision=card["revision"], role=role,
                    ticket=ticket, base=flow.git(tree, "rev-parse", "HEAD~3"), implementation=impl,
                    result=dict(summary="legacy", evidence=["case"], checks={"unit":"pass: fixture"},
                                risks=[], model="test"))))
                flow.git(tree, "add", "--", str(file.relative_to(tree)))
                flow.git(tree, "commit", "-qm", "legacy fixture")
                reports[key] = flow.git(tree, "rev-parse", "HEAD")
            else:
                reports[key] = self.deliver(role, key, ticket)
        self.command("pickup", data=tickets)
        if review:
            self.command("review", data={key: dict(report=report, decision="accept",
                                                  reason="独立验收", checks={"unit": "pass: 复测"})
                                         for key, report in reports.items()})
        return dict(head=self.head(), reports=reports, approval="仿真本轮两卡本地合并授权")

    def reject(self, payload, *args, **kwargs):
        before = self.head()
        self.command("merge-reviewed", *args, data=payload, reject=True, **kwargs)
        self.assertEqual(self.head(), before)

    def test_authorization_exact_parents_and_separate_finish(self):
        payload = self.pair()
        reports, initial = payload["reports"], payload["head"]
        for changes in ({"head": "0" * 40}, {"approval": " "}, {"reports": {}},
                        {"args": ["--squash"]}, {"reports": {**reports, "T002": reports["T001"]}},
                        {"reports": {**reports, "T002": "--abort"}}):
            self.reject({**payload, **changes})
        self.reject(dict(head=initial, reports=reports))
        self.reject(payload, "--project", str(self.pm), role="FE")
        self.reject(payload, "T001")
        self.reject(payload, "--report", reports["T001"])
        result = self.command("merge-reviewed", data=payload)
        self.assertEqual((result["merged"], result["skipped"]), (list(reports), []))
        self.assertEqual(result["head"], self.head())
        self.assertEqual(self.states(), {"T001": "integrating", "T002": "integrating"})
        merges = flow.git(self.pm, "rev-list", "--first-parent", "--reverse", initial + "..HEAD").splitlines()
        self.assertEqual(len(merges), 2)
        for parent, sha, report in zip([initial, merges[0]], merges, reports.values()):
            impl = flow.git(self.pm, "rev-parse", report + "^")
            self.assertEqual(flow.git(self.pm, "rev-list", "-1", "--parents", sha).split(),
                             [sha, parent, impl])
        self.assertFalse((self.pm / ".agentdesk/deliveries").exists())
        self.assertNotIn(payload["approval"], flow.git(self.pm, "log", "--format=%B"))
        items = {k: dict(report=r, evidence="主线回归") for k, r in reports.items()}
        self.assertTrue(self.command("finish", data=dict(head=self.head(), items=items))["ok"])
        self.reject(dict(payload, head=self.head()))

    def test_unreviewed_returned_blocked_and_tampered_review(self):
        payload = self.pair(review=False)
        self.reject(payload)
        self.command("review", data={k: dict(report=r, decision="accept", reason="验收",
                                             checks={"unit": "pass: 复核"})
                                     for k, r in payload["reports"].items()})
        self.command("block", "T002", data=dict(reason="暂停", owner="PM", until="核实"))
        self.reject(dict(payload, head=self.head()))
        self.command("resume", "T002", data=dict(reason="核实"))
        path = self.pm / ".agentdesk/tasks/T002.json"
        t = json.loads(path.read_text())
        original = t["runs"][-1]["review"]
        for changes in (dict(decision="return"), dict(checks={}), dict(reviewer="BE"),
                        dict(report=payload["reports"]["T001"])):
            t["runs"][-1]["review"] = dict(original, **changes)
            path.write_text(json.dumps(t))
            flow.git(self.pm, "commit", "-qam", "damaged review")
            self.reject(dict(payload, head=self.head()))
        self.assertFalse((self.pm / "web").exists())

    def test_ignored_file_in_second_task_control_and_worker_drift(self):
        payload = self.pair()
        target = self.pm / "server/component.txt"
        target.parent.mkdir()
        target.write_text("mine")
        with (self.pm / ".git/info/exclude").open("a") as file:
            file.write("\nserver/component.txt\n")
        self.assertEqual(flow.git(self.pm, "status", "--porcelain"), "")
        self.reject(payload)
        self.assertEqual(target.read_text(), "mine")
        target.rename(self.home / "mine")
        pending = self.pm / ".git/MERGE_HEAD"
        pending.write_text(payload["head"] + "\n")
        self.reject(payload)
        pending.rename(self.home / "saved-head")
        worker = self.trees["BE"]
        (worker / "unfinished").write_text("mine")
        self.reject(payload)
        (worker / "unfinished").rename(self.home / "unfinished")
        flow.git(worker, "commit", "--allow-empty", "-qm", "moved tip")
        self.reject(payload)
        self.assertFalse((self.pm / "web").exists())

    def test_control_file_already_changed(self):
        payload = self.pair()
        target = self.pm / "server/component.txt"
        target.parent.mkdir()
        target.write_text("control")
        flow.git(self.pm, "add", "--", "server/component.txt")
        flow.git(self.pm, "commit", "-qm", "local change")
        self.reject(dict(payload, head=self.head()))
        self.assertFalse((self.pm / "web").exists())
        self.assertEqual(target.read_text(), "control")
        self.assertFalse((self.pm / ".git/MERGE_HEAD").exists())

    def test_cross_card_file_directory_conflict(self):
        payload = self.pair(paths={"FE": "asset", "BE": "asset/entry"})
        self.reject(payload)
        self.assertFalse((self.pm / "asset").exists())

    def test_hidden_history_never_enters_control(self):
        payload = self.pair(hidden=True)
        self.reject(payload)
        self.assertFalse((self.pm / "web").exists())
        self.assertEqual(flow.git(self.pm, "log", "--format=%H", "--", "outside"), "")

    def test_recover_a_real_interrupted_prefix_and_refuse_reverted_content(self):
        payload = self.pair()
        hook = self.pm / ".git/hooks/post-merge"
        hook.write_text('#!/bin/sh\nprintf preserve > interrupted\n')
        hook.chmod(0o700)
        self.command("merge-reviewed", data=payload, reject=True)
        prefix = self.head()
        self.assertNotEqual(prefix, payload["head"])
        self.assertTrue((self.pm / "web/component.txt").is_file())
        self.assertFalse((self.pm / "server").exists())
        self.assertEqual((self.pm / "interrupted").read_text(), "preserve")
        self.assertTrue(self.command("recover", "--brief")["dirty"])
        hook.chmod(0o600)
        (self.pm / "interrupted").rename(self.home / "interrupted")
        self.reject(payload)
        resumed = dict(payload, head=prefix)
        result = self.command("merge-reviewed", data=resumed)
        self.assertEqual(result["skipped"], ["T001"])
        self.assertEqual(result["merged"], ["T002"])
        self.assertEqual(flow.git(self.pm, "rev-parse", "HEAD^1"), prefix)
        done = self.head()
        result = self.command("merge-reviewed", data=dict(payload, head=done))
        self.assertEqual((result["merged"], result["skipped"], self.head()), ([], ["T001", "T002"], done))
        (self.pm / "server/component.txt").write_text("changed after merge")
        flow.git(self.pm, "commit", "-am", "subsequent edit")
        self.reject(dict(payload, head=self.head()))
