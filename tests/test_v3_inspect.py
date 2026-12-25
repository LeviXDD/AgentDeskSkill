"""Read-only PM evidence with real Git histories and simulated host identities."""
from __future__ import annotations

import json
import unittest

import test_v3_flow as flow


class Inspect(unittest.TestCase):
    setUpClass = classmethod(flow.SkillFlow.setUpClass.__func__)
    setUp = flow.SkillFlow.setUp
    command = flow.SkillFlow.command
    bind = flow.SkillFlow.bind
    assign = flow.SkillFlow.assign
    deliver = flow.SkillFlow.deliver
    implement = flow.SkillFlow.implement

    def snapshot(self):
        runtime = next((self.pm / ".git/agentdesk-v3").glob("*/runtime.json"))
        return (flow.git(self.pm, "show-ref"), runtime.read_bytes(),
                [(tree, (tree / ".agentdesk/project.json").read_bytes(),
                  flow.git(tree, "status", "--porcelain")) for tree in self.trees.values()])

    def edit_card(self, key, mutate):
        path = self.pm / f".agentdesk/tasks/{key}.json"
        task = json.loads(path.read_bytes())
        mutate(task)
        path.write_text(json.dumps(task), encoding="utf-8")
        flow.git(self.pm, "commit", "-qm", "simulate altered record", "--", str(path))

    def finish(self, elevated=False):
        if elevated:
            key = self.command("task", data=dict(goal="接口", role="FE", paths=["web/"],
                               checks=["unit"], accept=["兼容"], risk="elevated"))["id"]
            info = self.command("dispatch", key, data={"approval": "A1", "rollback": "恢复原版"})
            ticket = info["ticket"]
            for role in ("FE", "BE"):
                self.trees[role] = self.home / role
                flow.git(self.pm, "worktree", "add", "-q", "-b", role, self.trees[role], info["base"])
                self.bind(role)
            self.command("start", key, "--ticket", ticket, role="FE")
        else:
            key, ticket = self.assign("FE")
        impl = self.implement("FE")
        report = self.deliver("FE", key, ticket)
        self.command("collect", key, "--ticket", ticket, "--report", report)
        review = {"decision": "accept", "reason": "按任务验收", "checks": {"unit": "pass: 独立复查"}}
        if elevated:
            review["peer"] = dict(role="BE", implementation=impl, evidence="兼容复查")
        self.command("review", key, "--report", report, data=review)
        flow.git(self.pm, "merge", "--no-ff", "-qm", "integrate", impl)
        self.command("integrate", key, "--report", report, data={"evidence": "集成复查"})
        return key, impl, report

    def test_candidate_and_collected_report_are_read_only(self):
        key, ticket = self.assign("FE")
        self.assertTrue(self.command("inspect", key)["issues"])
        impl = self.implement("FE")
        report = self.deliver("FE", key, ticket)
        before = self.snapshot()
        row = self.command("inspect", key)
        self.assertEqual((row["id"], row["ticket"], row["state"]), (key, ticket, "working"))
        self.assertEqual((row["implementation"], row["report"]), (impl, report))
        self.assertEqual(row["base"], flow.git(self.pm, "rev-parse", impl + "^"))
        self.assertEqual(row["branch"], flow.git(self.trees["FE"], "symbolic-ref", "HEAD"))
        self.assertEqual(row["spec"]["accept"], ["可运行"])
        self.assertEqual(row["spec"]["checks"], ["unit"])
        self.assertEqual(row["files"], ["web/component.txt"])
        self.assertEqual(row["result"]["evidence"], ["可运行证据"])
        self.assertFalse(row["collected"])
        self.assertTrue(row["source_ok"])
        self.assertEqual(row["issues"], [])
        self.assertNotIn("ok", row)
        self.assertNotIn(self.sessions["FE"], json.dumps(row))
        self.command("inspect", key, "--project", self.pm, role="FE", reject=True)
        self.assertEqual(self.snapshot(), before)
        self.command("collect", key, "--ticket", ticket, "--report", report)
        before = self.snapshot()
        row = self.command("inspect", key)
        self.assertEqual((row["collected"], row["via"], row["state"]), (True, "pickup", "review"))
        self.assertEqual(row["result"]["checks"], {"unit": "pass: 模拟验证"})
        self.assertEqual(self.snapshot(), before)

    def test_short_output_does_not_hide_failure_or_lost_provenance(self):
        key, ticket = self.assign("FE")
        result = dict(summary="成果" * 500, evidence=["证据"], model="test",
                      checks={"unit": "skip: 缺少环境"}, risks=["风险"] * 30)
        self.command("deliver", key, "--ticket", ticket, role="FE", data=result)
        row = self.command("inspect", key)
        self.assertTrue(row["truncated"])
        self.assertLess(len(row["result"]["summary"]), len(result["summary"]))
        self.assertTrue(row["issues"])
        self.assertEqual(self.command("inspect", key, "--full")["result"], result)
        flow.git(self.trees["FE"], "branch", "-m", "kept")
        row = self.command("inspect", key)
        self.assertFalse(row["source_ok"])
        self.assertEqual(len(row["issues"]), 2)
        self.edit_card(key, lambda t: t["spec"].update(accept=["改写"]))
        drift = self.command("inspect", key)
        self.assertTrue(drift["issues"])
        self.assertNotIn("result", drift)

    def test_multiple_or_invalid_candidates_never_become_delivery(self):
        key, _ = self.assign("FE")
        impl = self.implement("FE")
        tree = self.trees["FE"]
        path = tree / ".agentdesk/deliveries/T001-a1.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}", encoding="utf-8")
        flow.git(tree, "add", "--", str(path))
        flow.git(tree, "commit", "-qm", "invalid report")
        row = self.command("inspect", key)
        self.assertTrue(row["issues"])
        self.assertNotIn("result", row)
        flow.git(tree, "checkout", "-qb", "other", impl)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"extra":1}', encoding="utf-8")
        flow.git(tree, "add", "--", str(path))
        flow.git(tree, "commit", "-qm", "second report")
        row = self.command("inspect", key)
        self.assertEqual(len(row["candidates"]), 2)
        self.assertNotIn("report", row)
        self.assertFalse(row["collected"])
        self.assertTrue(row["issues"])

    def test_clean_closeout_distinguishes_open_work_dirty_missing_and_inbox(self):
        self.assertFalse(self.command("inspect")["ok"])
        self.finish()
        before = self.snapshot()
        clean = self.command("inspect")
        self.assertTrue(clean["ok"])
        self.assertEqual(clean["counts"], {"done": 1})
        self.assertEqual(clean["integrated"], 1)
        self.assertEqual(clean["worktrees"]["BE"]["state"], "unbound")
        self.assertEqual(self.snapshot(), before)
        self.assertNotIn(str(self.home), json.dumps(clean, ensure_ascii=False))
        for role in ("PM", "FE"):
            file = self.trees[role] / "scratch"
            file.write_text("preserve", encoding="utf-8")
            dirty = self.command("inspect")
            self.assertFalse(dirty["ok"])
            self.assertTrue(dirty["worktrees"][role]["dirty"])
            self.assertEqual(file.read_text(encoding="utf-8"), "preserve")
            file.rename(self.home / (role + "-scratch"))
        request = self.command("request", "FE", role="FE", data={"goal": "新需求"})["request"]
        pending = self.command("inspect")
        self.assertFalse(pending["ok"])
        self.assertEqual(pending["requests"], [request])
        new = self.command("task", data=dict(role="FE", paths=["web/"], goal="新需求",
                           checks=["unit"], accept=["测试"], request=request))["id"]
        open_work = self.command("inspect")
        self.assertEqual(open_work["requests"], [])
        self.assertIn(new, open_work["issues"])
        self.assertFalse(open_work["ok"])
        self.command("cancel", new, data={"reason": "需求取消"})
        self.assertTrue(self.command("inspect")["ok"])
        self.trees["FE"].rename(self.home / "moved")
        missing = self.command("inspect")
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["worktrees"]["FE"]["state"], "missing")

    def test_done_label_cannot_substitute_for_integrated_implementation(self):
        key, impl, report = self.finish()
        base = flow.git(self.pm, "rev-parse", impl + "^")
        for baseline, implementation in ((report, impl), (base, impl), (impl, report)):
            with self.subTest(baseline=baseline, implementation=implementation):
                def change(t):
                    run = t["runs"][-1]
                    run["integration"]["baseline"] = baseline
                    run["delivery"]["implementation"] = implementation
                self.edit_card(key, change)
                result = self.command("inspect")
                self.assertFalse(result["ok"])
                self.assertIn(key, result["issues"])
                self.assertEqual(result["integrated"], 0)

    def test_independent_review_and_separate_worktrees_are_required(self):
        key, _, report = self.finish(elevated=True)
        self.assertTrue(self.command("inspect")["ok"])
        runtime = next((self.pm / ".git/agentdesk-v3").glob("*/runtime.json"))
        original = runtime.read_bytes()
        data = json.loads(original)
        data["routes"]["BE"]["cwd"] = str(self.trees["FE"])
        runtime.write_text(json.dumps(data), encoding="utf-8")
        self.assertFalse(self.command("inspect")["ok"])
        runtime.write_bytes(original)
        self.edit_card(key, lambda t: t["runs"][-1]["review"]["peer"].update(role="FE"))
        self.assertFalse(self.command("inspect")["ok"])
        self.edit_card(key, lambda t: t["runs"][-1]["review"]["peer"].update(role="BE"))
        self.assertTrue(self.command("inspect")["ok"])
        flow.git(self.pm, "merge", "--no-ff", "-qm", "incorrect report merge", report)
        self.assertFalse(self.command("inspect")["ok"])
