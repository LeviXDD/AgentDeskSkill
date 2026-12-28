"""V3 workflow boundaries on isolated real Git trees. Host events are fixtures."""
from __future__ import annotations

import json
import unittest
import uuid

import test_v3_flow as flow


class V3Guards(unittest.TestCase):
    # Reuse the sealed bundle and command harness without inheriting test methods.
    setUpClass = classmethod(flow.SkillFlow.setUpClass.__func__)
    setUp = flow.SkillFlow.setUp
    command = flow.SkillFlow.command
    bind = flow.SkillFlow.bind
    assign = flow.SkillFlow.assign
    deliver = flow.SkillFlow.deliver
    implement = flow.SkillFlow.implement
    states = flow.SkillFlow.states

    def head(self):
        return flow.git(self.pm, "rev-parse", "HEAD")

    def test_callback_matches_bound_endpoints_ticket_report_and_receipt_once(self):
        key, ticket = self.assign("FE")
        implementation = self.implement("FE")
        report = self.deliver("FE", key, ticket)
        callback = dict(source=self.sessions["FE"], destination=self.sessions["PM"],
                        ticket=ticket, report=report, receipt="simulated-event")
        args = ("collect", key, "--ticket", ticket, "--report", report, "--via", "callback")
        before = self.head()
        for field, wrong in [
            ("source", self.sessions["BE"]), ("destination", self.sessions["FE"]),
            ("ticket", ticket + "-stale"), ("report", implementation),
            ("receipt", "  "), ("receipt", None),
        ]:
            invalid = dict(callback)
            if wrong is None:
                invalid.pop(field)
            else:
                invalid[field] = wrong
            with self.subTest(field=field, value=wrong):
                self.command(*args, data=invalid, reject=True)
                self.assertEqual(self.head(), before)
        self.assertEqual(self.states()[key], "working")
        accepted = self.command(*args, data=callback)
        self.assertEqual(accepted["implementation"], implementation)
        self.assertEqual(accepted["via"], "callback")
        after = self.head()
        self.assertNotEqual(before, after)
        replay = self.command(*args, data=callback)
        self.assertTrue(replay["duplicate"])
        self.assertEqual(replay["via"], "callback")
        self.command(*args, data=dict(callback, receipt="wrong-receipt"), reject=True)
        self.command(*args, data=dict(callback, source=self.sessions["BE"]), reject=True)
        config = json.loads((self.pm / ".agentdesk/project.json").read_bytes())
        runtime = self.pm / ".git" / "agentdesk-v3" / config["id"] / "runtime.json"
        local = json.loads(runtime.read_bytes())
        self.assertEqual(local["callbacks"][ticket]["receipt"], callback["receipt"])
        local["callbacks"].clear()  # simulate a lost local receipt, not a new transport event
        runtime.write_text(json.dumps(local), encoding="utf-8")
        self.command(*args, data=callback, reject=True)
        self.assertTrue(self.command(*args[:-2])["duplicate"])
        self.assertFalse(json.loads(runtime.read_bytes())["callbacks"])
        self.assertEqual(self.head(), after)
        self.assertEqual(self.states()[key], "review")
        public = flow.git(self.pm, "log", "--all", "-p", "--", ".agentdesk")
        for private in (callback["source"], callback["destination"], callback["receipt"]):
            self.assertNotIn(private, public)

    def test_direct_request_is_local_until_pm_assigns_once_to_requesting_role(self):
        current, _ = self.assign("FE")
        before = self.head()
        request = {"goal": "增加列表导出功能"}
        self.command("request", "BE", role="FE", data=request, reject=True)
        ref = self.command("request", "FE", role="FE", data=request)["request"]
        repeated = self.command("request", "FE", role="FE", data=request)
        self.assertTrue(repeated["duplicate"])
        self.assertEqual(repeated["request"], ref)
        self.assertEqual(self.head(), before)
        pending = self.command("inbox")["pending"]
        self.assertEqual(set(pending), {ref})
        self.assertEqual(pending[ref]["role"], "FE")
        self.assertEqual(pending[ref]["goal"], request["goal"])
        spec = dict(request, request=ref, role="FE", paths=["web/"],
                    checks=["unit"], accept=["成功导出"])
        self.command("task", data=dict(spec, role="BE"), reject=True)
        self.assertEqual(self.head(), before)
        task = self.command("task", data=spec)["id"]
        self.assertEqual(self.command("inbox")["pending"], {})
        self.assertEqual(self.command("show", task)["task"]["spec"]["request"], ref)
        self.command("task", data=spec, reject=True)
        self.command("revise", task, data=dict(spec, role="BE"), reject=True)
        self.command("dispatch", task, reject=True)
        self.assertEqual(self.states(), {current: "working", task: "ready"})

    def test_takeover_fences_old_session_and_preserves_active_task(self):
        key, ticket = self.assign("FE")
        before = self.head()
        previous = self.sessions["PM"]
        replacement = str(uuid.uuid4())
        binding = dict(id=replacement, title=flow.ROLES["PM"], hostId="local", cwd=str(self.pm))
        self.sessions["PM"] = replacement
        self.command("bind", "PM", data=binding, reject=True)
        self.command("bind", "PM", "--takeover", data=binding)
        self.sessions["PM"] = previous
        hold = dict(reason="待确认目标", owner="PM", until="目标明确")
        self.command("block", key, data=hold, reject=True)
        self.command("inbox", reject=True)
        self.assertEqual(self.head(), before)
        self.sessions["PM"] = replacement
        self.assertEqual(self.command("show", key)["task"]["runs"][-1]["ticket"], ticket)
        self.command("block", key, data=hold)
        self.assertNotEqual(self.head(), before)

    def test_block_resume_preserves_phase_and_uses_same_attempt(self):
        key, ticket = self.assign("FE")
        self.implement("FE")
        hold = dict(reason="接口待确认", owner="BE", until="接口确认")
        self.command("block", key, data={"reason": hold["reason"]}, reject=True)
        self.command("block", key, data=hold)
        before = self.head()
        self.command("block", key, data=hold, reject=True)
        self.deliver("FE", key, ticket, reject=True)
        row = self.command("recover")["tasks"][0]
        self.assertEqual(row["hold"], hold)
        self.assertEqual(row["state"], "working")
        self.assertEqual(self.head(), before)
        self.command("resume", key, data={"reason": "接口已确认"})
        self.command("resume", key, data={"reason": "重复恢复"}, reject=True)
        report = self.deliver("FE", key, ticket)
        self.command("collect", key, "--ticket", ticket, "--report", report)
        task = self.command("show", key)["task"]
        self.assertNotIn("hold", task)
        self.assertEqual([r["ticket"] for r in task["runs"]], [ticket])
        self.assertEqual([r["op"] for r in task["history"]], ["block", "resume"])

    def test_skipped_worker_check_cannot_be_hidden_by_passing_pm_check(self):
        key, ticket = self.assign("FE")
        self.implement("FE")
        report = self.command("deliver", key, "--ticket", ticket, role="FE", data={
            "summary": "模拟交付", "evidence": ["界面证据"], "checks": {"unit": "skip: 缺少环境"},
            "risks": ["未完成单测"], "model": "test",
        })["report"]
        self.command("collect", key, "--ticket", ticket, "--report", report)
        before = self.head()
        review = ("review", key, "--report", report)
        self.command(*review, data={"decision": "accept", "reason": "PM 已复核",
                                    "checks": {"unit": "pass: 模拟复查"}}, reject=True)
        self.assertEqual(self.head(), before)
        self.command(*review, data={"decision": "return", "reason": "需补齐单测"})
        self.assertEqual(self.states()[key], "ready")

    def test_elevated_approval_rollback_and_independent_review(self):
        key = self.command("task", data={
            "goal": "接口修改", "role": "FE", "risk": "elevated",
            "accept": ["消费者兼容"], "checks": ["unit"], "paths": ["web/"],
        })["id"]
        self.command("dispatch", key, reject=True)
        self.command("dispatch", key, data={"approval": "APR-1"}, reject=True)
        info = self.command("dispatch", key, data={"approval": "APR-1", "rollback": "恢复上版"})
        ticket = info["ticket"]
        self.trees["FE"] = self.home / "frontend"
        flow.git(self.pm, "worktree", "add", "-q", "-b", "fe", self.trees["FE"], info["base"])
        self.bind("FE")
        self.command("start", key, "--ticket", ticket, role="FE")
        implementation = self.implement("FE")
        report = self.deliver("FE", key, ticket)
        self.command("collect", key, "--ticket", ticket, "--report", report)
        args = ("review", key, "--report", report)
        before = self.head()
        peer = {"role": "BE", "implementation": implementation, "evidence": "模拟消费者回归"}
        data = {"decision": "accept", "reason": "逐项复核",
                "checks": {"unit": "pass: 模拟复查"}, "peer": peer}
        self.command(*args, data=data, reject=True)
        self.trees["BE"] = self.home / "backend"
        flow.git(self.pm, "worktree", "add", "-q", "-b", "be", self.trees["BE"], implementation)
        self.bind("BE")
        for patch in [
            {"checks": {"unit": "skip: 缺环境"}}, {"checks": {}}, {"peer": {}},
            {"peer": dict(peer, role="FE")}, {"peer": dict(peer, role="PM")},
            {"peer": dict(peer, implementation=report)}, {"peer": dict(peer, evidence="")},
        ]:
            with self.subTest(patch=patch):
                self.command(*args, data={**data, **patch}, reject=True)
                self.assertEqual(self.head(), before)
        self.assertEqual(self.states()[key], "review")
        self.command(*args, data=data)
        self.assertEqual(self.states()[key], "integrating")
