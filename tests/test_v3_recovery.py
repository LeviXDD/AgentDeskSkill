"""Exercise partial loss of the local runtime and branch discovery without a host."""
from __future__ import annotations

import json
from pathlib import Path
import unittest

import test_v3_flow as flow


class Recovery(unittest.TestCase):
    setUpClass = classmethod(flow.SkillFlow.setUpClass.__func__)
    setUp = flow.SkillFlow.setUp
    command = flow.SkillFlow.command
    bind = flow.SkillFlow.bind
    assign = flow.SkillFlow.assign
    deliver = flow.SkillFlow.deliver
    implement = flow.SkillFlow.implement

    def lose_local_runtime(self):
        records = list((self.pm / ".git/agentdesk-v3").glob("*/runtime.json"))
        self.assertEqual(len(records), 1)
        original = records[0]
        original.rename(original.with_suffix(".kept"))
        recovery = self.command("recover")
        self.assertFalse(recovery["local_records"])
        self.assertFalse(original.exists())
        self.bind("PM")
        return recovery

    def test_detect_v2_and_reject_parallel_initialization(self):
        old = self.home / "v2"
        lock = old / "docs/pm/AGENTDESK.lock.json"
        lock.parent.mkdir(parents=True)
        lock.write_text(json.dumps({"protocol":{"version":"agentdesk.protocol/v2"},
                                    "skill":{"release":"v0.2.1-beta"}}), encoding="utf-8")
        flow.repository(old)
        before = flow.git(old, "rev-parse", "HEAD")
        result = self.command("detect", "--project", old)
        self.assertEqual(result["protocol"], "v2")
        self.assertEqual(result["release"], "v0.2.1-beta")
        self.command("init", "--apply", "--project", old, data={"goal":"existing"}, reject=True)
        self.assertEqual(before, flow.git(old, "rev-parse", "HEAD"))
        self.assertFalse((old / ".agentdesk").exists())

    def test_lost_record_and_changed_branch_need_explicit_provenance(self):
        k, ticket = self.assign("FE")
        self.implement("FE")
        report = self.deliver("FE", k, ticket)
        tree = self.trees["FE"]
        flow.git(tree, "branch", "-m", "kept-frontend")
        args = ("collect", k, "--ticket", ticket, "--report", report)
        self.command(*args, reject=True)
        recovery = self.lose_local_runtime()
        self.assertEqual(recovery["tasks"][0]["candidates"], [report])
        self.assertEqual(recovery["actions"], {"verify_source": 1})
        self.assertEqual(recovery["ready_without_wait"], 0)
        self.command(*args, reject=True)
        self.command(*args, "--recover-from", "refs/heads/main", data={"evidence":"wrong branch"}, reject=True)
        self.command(*args, "--recover-from", "refs/heads/kept-frontend", reject=True)
        result = self.command(*args, "--recover-from", "refs/heads/kept-frontend",
                              data={"evidence":"confirmed preserved FE branch"})
        self.assertEqual(result["via"], "pickup")
        self.assertEqual(result["state"], "review")
        self.assertEqual(self.command("recover")["actions"], {"review": 1})
        refs = flow.git(self.pm, "for-each-ref", "--format=%(objectname)", "refs/agentdesk-v3/")
        self.assertEqual(refs, report)

    def test_two_uncollected_reports_after_loss_are_never_dispatchable(self):
        originals = {}
        for role in ("FE", "BE"):
            key, ticket = self.assign(role)
            self.implement(role)
            originals[key] = (ticket, [self.deliver(role, key, ticket)])
        self.assertEqual(self.command("recover")["actions"], {"pickup": 2})
        before = flow.git(self.pm, "show-ref")
        recovery = self.lose_local_runtime()
        self.assertEqual(recovery["counts"], {"ready": 2})  # old phase remains readable
        self.assertEqual(recovery["actions"], {"verify_source": 2})
        self.assertEqual(recovery["ready_without_wait"], 0)
        short = self.command("recover", "--brief")
        self.assertEqual(short["actions"], {"verify_source": 2})
        self.assertEqual(short["recheck"], ["BE", "FE", "PM"])
        self.assertNotIn("counts", short)
        self.assertLess(len(json.dumps(short)), len(json.dumps(recovery)))
        for row in short["tasks"]:
            self.assertNotIn("state", row)
            self.assertEqual((row["ticket"], row["candidates"]), originals[row["id"]])
            self.assertTrue(row["base"])
        for row in recovery["tasks"]:
            self.assertEqual(row["action"], "verify_source")
            self.assertEqual((row["ticket"], row["candidates"]), originals[row["id"]])
            self.command("dispatch", row["id"], reject=True)
        status = self.command("status")
        self.assertEqual(status["actions"], {"reserved": 2})
        self.assertEqual(status["ready_without_wait"], 0)
        self.assertTrue(all("candidates" not in row for row in status["tasks"]))
        self.assertEqual(flow.git(self.pm, "show-ref"), before)

    def test_actions_account_for_approval_conflict_and_hold_before_dispatch(self):
        def create(role="FE", risk="routine"):
            return self.command("task", data=dict(goal="分类", role=role, risk=risk,
                                paths=[flow.PATHS[role]], accept=["可运行"], checks=["unit"]))["id"]

        first = create()
        create("BE", "owner")
        self.assertEqual(self.command("status")["actions"], {"dispatch": 1, "approval": 1})
        self.command("dispatch", first)
        blocked = create()
        hold = dict(reason="待确认", owner="PM", until="范围确认")
        self.command("block", first, data=hold)
        status = self.command("recover")
        self.assertEqual(status["actions"], {"held": 1, "waiting": 1, "approval": 1})
        self.assertEqual((status["held"], status["ready_without_wait"]), (1, 1))
        self.assertTrue(next(r for r in status["tasks"] if r["id"] == blocked)["wait"])
        self.command("cancel", first, data={"stopped": True, "reason": "取消任务"})
        status = self.command("status")
        self.assertEqual(status["held"], 0)
        self.assertEqual(status["actions"], {"dispatch": 1, "approval": 1})

    def test_brief_summary_keeps_model_and_approval_gates_and_pending_decisions(self):
        task = dict(goal="技术复核", role="FE", paths=["web/"], checks=["test"],
                    accept=["界面正确"], model_policy={"required_model_capabilities": ["vision"]})
        for risk in ("routine", "owner", "elevated"):
            key = self.command("task", data=dict(task, risk=risk))["id"]
        self.command("cancel", key, data={"reason": "合并范围"})
        self.command("note", "decisions", data={"text": "不更改接口", "source": "项目约定"})
        for op in ("status", "recover"):
            short = self.command(op, "--brief")
            self.assertEqual(short["closed"], {"cancelled": 1})
            self.assertEqual(short["actions"], {"verify_model": 1, "approval": 1})
            self.assertTrue(all(row["check_model"] for row in short["tasks"]))
            self.assertEqual(short["tasks"][1]["risk"], "owner")
            self.assertNotIn(key, {row["id"] for row in short["tasks"]})
            self.command(op, "--brief", "--full", reject=True)
        self.assertEqual(short["decisions"], ".agentdesk/notes/decisions.json")
        self.assertEqual(self.command("status")["ready_without_wait"], 2)

    def test_hold_precedes_pickup_review_and_integration(self):
        k, ticket = self.assign("FE")
        self.implement("FE")
        report = self.deliver("FE", k, ticket)
        for action in ("pickup", "review", "integrate"):
            with self.subTest(action=action):
                self.command("block", k, data=dict(reason="等待复核", owner="PM", until="核实"))
                held = self.command("recover")
                self.assertEqual(held["actions"], {"held": 1})
                self.assertEqual(held["ready_without_wait"], 0)
                short = self.command("recover", "--brief")["tasks"][0]
                self.assertEqual(short["action"], "held")
                self.assertEqual(short["hold"], held["tasks"][0]["hold"])
                self.command("resume", k, data={"reason": "已核实"})
                resumed = self.command("recover", "--brief")
                self.assertEqual(resumed["actions"], {action: 1})
                if action == "pickup":
                    self.command("collect", k, "--ticket", ticket, "--report", report)
                else:
                    self.assertEqual(resumed["tasks"][0]["report"], report)
                    self.assertEqual(resumed["tasks"][0]["implementation"], flow.git(self.pm, "rev-parse", report + "^"))
                if action == "review":
                    self.command("review", k, "--report", report, data=dict(
                        decision="accept", reason="独立复核", checks={"unit": "pass: 复测"}))

    def test_invalid_or_multiple_reports_require_investigation(self):
        k, ticket = self.assign("FE")
        impl = self.implement("FE")
        tree = self.trees["FE"]
        for index in (1, 2):
            flow.git(tree, "checkout", "-qb", f"candidate-{index}", impl)
            path = tree / f".agentdesk/deliveries/{k}-a1.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{}", encoding="utf-8")
            flow.git(tree, "add", "--", str(path))
            flow.git(tree, "commit", "-qm", f"candidate {index}")
            recovery = self.command("recover", "--brief")
            self.assertEqual(recovery["actions"], {"investigate": 1})
            row = recovery["tasks"][0]
            self.assertEqual(len(row["candidates"]), index)
            self.assertTrue(row["error"])
            self.command("pickup", k, "--ticket", ticket, reject=True)

    def test_reconnect_existing_code_without_starting_another_attempt(self):
        k, ticket = self.assign("FE")
        impl = self.implement("FE")
        self.lose_local_runtime()
        self.bind("FE")
        args = ("start", k, "--ticket", ticket)
        self.command(*args, role="FE", reject=True)
        self.command(*args, "--reconnect", role="FE", reject=True)
        self.command(*args, "--reconnect", role="FE", data={"evidence":"rechecked original linked worktree"})
        report = self.deliver("FE", k, ticket)
        self.assertEqual(flow.git(self.pm, "rev-parse", report + "^"), impl)
        self.assertEqual(len(self.command("show", k)["task"]["runs"]), 1)

    def test_optional_notes_are_scoped_and_deduplicated(self):
        data = {"text":"时间戳用 UTC", "source":"项目约定"}
        self.command("note", "unknown", data=data, reject=True)
        self.command("note", "FE", data=dict(data, text=self.sessions["FE"]), reject=True)
        self.command("note", "FE", data=data)
        self.assertTrue(self.command("note", "FE", data=data)["duplicate"])
        self.assertEqual(flow.git(self.pm, "diff", "--name-only", "HEAD^", "HEAD"), ".agentdesk/notes/FE.json")
        self.assertEqual(flow.git(self.pm, "status", "--porcelain"), "")
