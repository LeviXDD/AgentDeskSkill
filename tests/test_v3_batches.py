"""Real Git checkpoints, simulated local host IDs/receipts. No actual transport."""
import json
import unittest
import uuid

import test_v3_flow as flow
import test_v3_pm as pm


class Groups(unittest.TestCase):
    setUpClass = classmethod(flow.SkillFlow.setUpClass.__func__)
    setUp = flow.SkillFlow.setUp
    command = flow.SkillFlow.command
    bind = flow.SkillFlow.bind
    assign = flow.SkillFlow.assign
    implement = flow.SkillFlow.implement
    meta = pm.Batch.meta
    head = pm.Batch.head
    plan = pm.Batch.plan
    trees_for = pm.Batch.trees_for

    def pair(self):
        rows = self.plan(pm.spec("FE"), pm.spec("BE"))
        self.command("stage", data=self.trees_for(rows))
        return {r["id"]: dict(ticket=r["ticket"], destination=self.sessions[r["role"]],
                              receipt="receipt-" + r["id"]) for r in rows}

    def evidence(self):
        return dict(summary="测试", evidence=["独立场景"], checks={"unit": "pass: 断言"},
                    risks=["真机尚未验证"], model="fixture")

    def deliver(self, role, key, ticket):
        return self.command("deliver", key, "--ticket", ticket, "--reply",
                            role=role, data=self.evidence())

    def test_group_preflight_private_reply_and_real_integration(self):
        sent = self.pair()
        path = next((self.pm / ".git/agentdesk-v3").glob("*/runtime.json"))
        before = path.read_bytes()
        self.command("sent", data={**sent, "T002": {**sent["T002"], "receipt": ""}}, reject=True)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.command("sent", data=sent)["acks"], dict(T001=False, T002=False))
        self.command("sent", data=sent)
        self.command("sent", data={**sent, "T002": {**sent["T002"], "receipt": "different"}}, reject=True)
        tickets = {k: r["ticket"] for k, r in sent.items()}
        reviews, implementations, finish = {}, [], {}
        for key, role in (("T001", "FE"), ("T002", "BE")):
            self.command("start", key, "--ticket", tickets[key], role=role)
            implementations.append(self.implement(role))
            delivered = self.deliver(role, key, tickets[key])
            self.assertFalse(delivered["reply"]["sent"])
            self.assertEqual(delivered["reply"]["destination"], self.sessions["PM"])
            self.assertIn(delivered["report"], delivered["reply"]["message"])
            self.assertNotIn("reply", self.deliver(role, key, tickets[key]))
            self.assertNotIn("callbacks", json.loads(path.read_bytes()))
            reviews[key] = dict(report=delivered["report"], decision="accept",
                                reason="独立验收" + role, checks={"unit": "pass: 复测" + role})
            finish[key] = dict(report=delivered["report"], evidence="主线回归" + role)

        before = self.head()
        self.command("pickup", data={**tickets, "T002": "wrong"}, reject=True)
        self.assertEqual(self.head(), before)
        self.assertEqual(flow.git(self.pm, "for-each-ref", "refs/agentdesk-v3/"), "")
        result = self.command("pickup", "--brief", data=tickets)["items"]
        self.assertEqual(flow.git(self.pm, "rev-list", "--count", before + "..HEAD"), "2")
        for key, row in result.items():
            self.assertEqual(row["result"], self.evidence())
            self.assertEqual(row["via"], "pickup")
            self.assertTrue(row["source_ok"])
            self.assertEqual(row["report"], reviews[key]["report"])
            self.assertLess(len(json.dumps(row)), len(json.dumps(self.command("inspect", key))))
        before = self.head()
        self.command("pickup", data=tickets, reject=True)
        for change in ({"checks": {}}, {"report": reviews["T001"]["report"]},
                       {"reason": self.sessions["PM"]}, {"decision": "auto"}):
            self.command("review", data={**reviews, "T002": {**reviews["T002"], **change}}, reject=True)
            self.assertEqual(self.head(), before)
        result = self.command("review", data=reviews)
        self.assertEqual(result["states"], dict(T001="integrating", T002="integrating"))
        self.assertEqual(flow.git(self.pm, "rev-list", "--count", before + "..HEAD"), "2")
        self.assertIn("issues", self.command("inspect", "--brief"))
        for impl in implementations:
            flow.git(self.pm, "merge", "--no-ff", "-m", "merge accepted", impl)
        result = self.command("finish", "--brief", data=dict(head=self.head(), items=finish))
        self.assertTrue(result["ok"])
        self.assertEqual(result["scope"], "task_integration")
        self.assertEqual(result["integrated"], 2)
        self.assertNotIn("worktrees", result)
        self.assertIn("worktrees", self.command("inspect", "--full"))
        log = flow.git(self.pm, "log", "--all", "-p", "--", ".agentdesk")
        for value in [*self.sessions.values(), "receipt-T001", "receipt-T002"]:
            self.assertNotIn(value, log)

    def test_pm_takeover_cannot_redirect_real_dispatch(self):
        key, ticket = self.assign("FE")
        self.implement("FE")
        self.sessions["PM"] = str(uuid.uuid4())
        self.command("bind", "PM", "--takeover", data=self.meta("PM"))
        delivered = self.deliver("FE", key, ticket)
        self.assertNotIn("reply", delivered)
        self.command("collect", key, "--ticket", ticket, "--report", delivered["report"], "--via", "callback",
                     data=dict(source=self.sessions["FE"], destination=self.sessions["PM"], ticket=ticket,
                               report=delivered["report"], receipt="redirect"), reject=True)
        result = self.command("pickup", data={key: ticket})["items"][key]
        self.assertEqual(result["via"], "pickup")

    def test_relay_and_interrupted_batch_recovery(self):
        sent = self.pair()
        tickets = {k: r["ticket"] for k, r in sent.items()}
        for key, role in (("T001", "FE"), ("T002", "BE")):
            self.command("start", key, "--ticket", tickets[key], role=role)
            self.implement(role)
            self.assertNotIn("reply", self.deliver(role, key, tickets[key]))
        # Simulate failure of the second per-card commit without deleting or resetting the first.
        hook = self.pm / ".git/hooks/pre-commit"
        hook.write_text('#!/bin/sh\n! git diff --cached --name-only | grep -q T002.json\n')
        hook.chmod(0o700)
        self.command("pickup", data=tickets, reject=True)
        view = self.command("recover", "--brief")
        self.assertTrue(view["dirty"])
        self.assertEqual(view["actions"], dict(review=1, pickup=1))
        self.assertEqual(self.command("inspect", "T001")["state"], "review")
        self.command("pickup", data=tickets, reject=True)
        self.assertEqual(flow.git(self.pm, "diff", "--cached", "--name-only"), ".agentdesk/tasks/T002.json")
        hook.chmod(0o600)
        flow.git(self.pm, "commit", "-qm", "verified interrupted record")
        self.assertEqual(self.command("recover", "--brief")["actions"], dict(review=2))

    def test_brief_is_not_authority_and_notes_are_references(self):
        self.command("note", "decisions", data={"text": "仅限仿真", "source": "D-002"})
        view = self.command("recover", "--brief")
        self.assertEqual(view["decisions"], ".agentdesk/notes/decisions.json")
        self.assertNotIn("仅限仿真", json.dumps(view, ensure_ascii=False))
        self.command("inspect", "--brief", "--full", reject=True)
        self.command("inspect", "--reply", reject=True)
        self.command("pickup", "--via", "callback", data={"T001": "fake"}, reject=True)
        for op in ("pickup", "sent", "review"):
            self.command(op, data={}, reject=True)
            self.command(op, "--project", str(self.pm), role="PM", data={"bad": {}}, reject=True)

    def test_reuse_after_return_requires_original_clean_reviewed_tip(self):
        key, ticket = self.assign("FE")
        self.implement("FE")
        report = self.deliver("FE", key, ticket)["report"]
        old = flow.git(self.trees["FE"], "symbolic-ref", "HEAD")
        self.command("pickup", key, "--ticket", ticket)
        result = self.command("review", data={key: dict(report=report, decision="return", reason="边界未覆盖")})
        self.assertEqual(result["states"], {key: "ready"})
        fresh = self.command("dispatch", key)
        item = dict(ticket=fresh["ticket"], meta=self.meta("FE"), reuse=report)
        self.command("stage", data={key: dict(item, reuse=fresh["base"])}, reject=True)
        tree = self.trees["FE"]
        flow.git(tree, "switch", "-qc", "another-branch")
        self.command("stage", data={key: item}, reject=True)
        flow.git(tree, "switch", "-q", old.removeprefix("refs/heads/"))
        (tree / "unowned").write_text("preserve")
        self.command("stage", data={key: item}, reject=True)
        self.assertEqual((tree / "unowned").read_text(), "preserve")
        (tree / "unowned").rename(self.home / "preserved")
        offered = self.command("stage", data={key: item})
        self.assertFalse(offered["sent"])
        self.assertEqual(flow.git(tree, "rev-parse", old), report)
        self.assertEqual(flow.git(tree, "rev-parse", "HEAD"), fresh["base"])
        started = self.command("start", key, "--ticket", fresh["ticket"], role="FE")
        self.assertEqual(started["rework"], dict(reason="边界未覆盖", revision=1, report=report,
                                                 implementation=flow.git(tree, "rev-parse", report + "^")))
        self.command("start", key, "--ticket", ticket, role="FE", reject=True)

    def test_takeover_during_relay_cannot_backfill_receipts(self):
        sent = self.pair()
        ticket = sent["T001"]["ticket"]
        self.command("start", "T001", "--ticket", ticket, role="FE")
        self.sessions["PM"] = str(uuid.uuid4())
        self.command("bind", "PM", "--takeover", data=self.meta("PM"))
        self.command("sent", data=sent, reject=True)
        self.command("sent", "T001", "--ticket", ticket, data={
            "destination": self.sessions["FE"], "receipt": "stale"}, reject=True)
        self.implement("FE")
        delivered = self.deliver("FE", "T001", ticket)
        self.assertNotIn("reply", delivered)
        self.command("collect", "T001", "--ticket", ticket, "--report", delivered["report"], "--via", "callback",
                     data=dict(source=self.sessions["FE"], destination=self.sessions["PM"], ticket=ticket,
                               report=delivered["report"], receipt="late"), reject=True)
        self.assertEqual(self.command("pickup", "T001", "--ticket", ticket)["via"], "pickup")

    def test_simultaneous_start_and_delivery_keep_both_records(self):
        from concurrent.futures import ThreadPoolExecutor
        sent = self.pair()

        def run(key, role):
            ticket = sent[key]["ticket"]
            result = self.command("start", key, "--ticket", ticket, role=role)
            self.assertFalse(result["duplicate"])
            self.implement(role)
            return self.deliver(role, key, ticket)

        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(run, key, role) for key, role in (("T001", "FE"), ("T002", "BE"))]
            reports = [job.result()["report"] for job in jobs]
        view = self.command("recover", "--brief")
        self.assertEqual(view["actions"], dict(pickup=2))
        self.assertEqual({t["candidates"][0] for t in view["tasks"]}, set(reports))

    def test_interrupted_callback_keeps_the_first_receipt(self):
        key, ticket = self.assign("FE")
        self.implement("FE")
        report = self.deliver("FE", key, ticket)["report"]
        args = ("collect", key, "--ticket", ticket, "--report", report, "--via", "callback")
        payload = dict(source=self.sessions["FE"], destination=self.sessions["PM"],
                       ticket=ticket, report=report, receipt="first")
        # Reproduce a crash between local callback persistence and the public commit.
        path = next((self.pm / ".git/agentdesk-v3").glob("*/runtime.json"))
        data = json.loads(path.read_bytes())
        data["callbacks"] = {ticket: dict(source=payload["source"], destination=payload["destination"],
                                           receipt=payload["receipt"], report=report, at="original")}
        path.write_text(json.dumps(data))
        initial = self.head()
        view = self.command("recover", "--brief")
        self.assertEqual(view["actions"], {"verify_callback": 1})
        self.assertNotIn("first", json.dumps(view))
        self.command(*args, data=dict(payload, receipt="second"), reject=True)
        self.command("pickup", data={key: ticket}, reject=True)
        self.assertEqual(initial, self.head())
        self.assertEqual(json.loads(path.read_bytes()), data)
        self.assertEqual(self.command(*args, data=payload)["via"], "callback")
        self.assertEqual(json.loads(path.read_bytes())["callbacks"][ticket]["at"], "original")
        self.assertEqual(self.command("recover", "--brief")["actions"], {"review": 1})
