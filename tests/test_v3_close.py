"""Real Git boundaries with offline endpoint identifiers and no transport."""
import json
import unittest
from pathlib import Path
import test_v3_flow as flow
import test_v3_pm as pm


class Close(unittest.TestCase):
    setUpClass = classmethod(flow.SkillFlow.setUpClass.__func__)
    setUp = flow.SkillFlow.setUp
    command = flow.SkillFlow.command
    bind = flow.SkillFlow.bind
    assign = flow.SkillFlow.assign
    plan = pm.Batch.plan
    meta = pm.Batch.meta
    head = pm.Batch.head
    trees_for = pm.Batch.trees_for
    implement = flow.SkillFlow.implement
    deliver = flow.SkillFlow.deliver

    def test_local_hint_cannot_prove_transport(self):
        rows = self.plan(pm.spec("FE"))
        self.command("stage", data=self.trees_for(rows))
        key, ticket = rows[0]["id"],rows[0]["ticket"]
        args = ("relay", key, "--ticket", ticket)
        item = dict(turn="host-event-1", destination=self.sessions["FE"])
        before = flow.git(self.pm, "rev-parse", "HEAD")
        for change in [dict(receipt="fake"), dict(destination=self.sessions["BE"]), dict(turn="")]:
            self.command(*args, data={**item, **change}, reject=True)
        self.command("relay", key, "--ticket", "stale", data=item, reject=True)
        self.command(*args, data=item)
        self.command(*args, data=item)
        self.command(*args, data={**item, "turn":"other"}, reject=True)
        self.assertEqual(before, flow.git(self.pm, "rev-parse", "HEAD"))
        self.command("stage", data={key:dict(meta=self.meta("FE"),ticket=ticket)}, reject=True)
        self.command("sent", key, "--ticket", ticket, data=dict(destination=item["destination"],receipt="x"),reject=True)
        self.command("bind", "FE", "--takeover", data=dict(self.meta("FE"),id=self.sessions["BE"]),reject=True)
        view = self.command("focus")
        self.assertTrue(view["pending_relay"][key]["same_endpoints"])
        self.assertEqual(view["tasks"][0]["transport"], "unconfirmed")
        self.assertNotIn("host-event-1", json.dumps(self.command("recover")))
        self.command("start", key, "--ticket", ticket, role="FE")
        self.assertNotIn("pending_relay", self.command("focus"))
        self.command(*args, data=item, reject=True)
        state = json.loads(next((self.pm / ".git/agentdesk-v3").glob("*/runtime.json")).read_text())
        self.assertFalse(state.get("sent"))
        self.assertFalse(state.get("callbacks"))

    def prepare(self):
        key, ticket = self.assign("FE")
        self.command("start", key, "--ticket", ticket, role="FE")
        impl = self.implement("FE")
        report = self.deliver("FE", key, ticket)
        row = self.command("pickup", "--prepare", "--brief", data={key:ticket})["items"][key]
        self.command("review", data={key:dict(report=report,decision="accept",reason="fixture",
                                              checks={"unit":"pass: fixture"})})
        head = flow.git(self.pm, "rev-parse", "HEAD")
        spec = dict(pm.spec("FE"),paths=["other/"])
        plan = self.command("plan",data=dict(head=head,tasks=[spec]))
        self.assertIn("岗位忙 T001",plan["preview"][0]["wait"])
        self.command("plan","--apply",data=dict(head=head,tasks=[spec],
                     stage={"FE":dict(meta=self.meta("FE"),reuse=report)}),reject=True)
        proof = self.command("merge-reviewed", data=dict(head=head, reports={key:report}, approval="fixture"))
        self.assertEqual(proof["verified"][key],dict(commit=proof["head"],parents=[head,impl],exact_delta=True))
        skipped = self.command("merge-reviewed", data=dict(head=proof["head"],reports={key:report},approval="fixture"))
        self.assertEqual(skipped["verified"], {})
        self.assertEqual(skipped["skipped"], [key])
        return Path(row["review_cwd"]),dict(head=proof["head"], items={key:dict(report=report,evidence="fixture")})

    def test_verified_close(self):
        tree, payload = self.prepare()
        self.command("finish","--cleanup",data={**payload,"head":"0"*40},reject=True)
        self.assertTrue(tree.is_dir())
        self.command("inspect","--cleanup",reject=True)
        out = self.command("finish","--brief","--cleanup",data=payload)
        self.assertEqual(out["baseline"],payload["head"])
        self.assertTrue(out["ok"] and out["clean"])
        self.assertEqual(out["remaining_review_trees"],0)
        self.assertFalse(tree.exists())
        self.assertTrue(self.trees["FE"].exists())
        self.assertEqual(out["cleanup"]["removed"],["T001"])
        self.command("finish","--brief","--cleanup",data=payload,reject=True)

    def test_dirty_review_preserved_without_replaying_finish(self):
        tree, payload = self.prepare()
        (tree / "keep").write_text("evidence")
        out = self.command("finish","--cleanup","--brief",data=payload)
        self.assertEqual(out["cleanup"]["reconcile"],["T001"])
        self.assertEqual((tree / "keep").read_text(),"evidence")
        self.assertEqual(out["recorded"],["T001"])
        self.assertEqual(out["remaining_review_trees"],1)
        view = self.command("focus")
        self.assertEqual(view["closed"]["done"],1)
        self.assertIn("T001",view["review_trees"])
