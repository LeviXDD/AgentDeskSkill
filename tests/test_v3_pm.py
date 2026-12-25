"""Real isolated Git repos, immutable package, synthetic Codex metadata only."""
import json
import unittest

import test_v3_flow as flow


def spec(role, **kwargs):
    return dict(role=role, goal="测试", paths=[flow.PATHS[role]], checks=["unit"],
                accept=["验证"], **kwargs)


class Batch(unittest.TestCase):
    setUpClass = classmethod(flow.SkillFlow.setUpClass.__func__)
    setUp = flow.SkillFlow.setUp
    command = flow.SkillFlow.command
    bind = flow.SkillFlow.bind
    assign = flow.SkillFlow.assign
    deliver = flow.SkillFlow.deliver
    implement = flow.SkillFlow.implement
    states = flow.SkillFlow.states

    def meta(self, role):
        return dict(id=self.sessions[role], title=flow.ROLES[role], hostId="local",
                    cwd=str(self.trees[role]))

    def head(self):
        return flow.git(self.pm, "rev-parse", "HEAD")

    def plan(self, *tasks):
        return self.command("plan", "--apply", data={"head": self.head(), "tasks": tasks})["tasks"]

    def test_preview_start_and_stale_plan(self):
        self.trees["PM"] = self.pm = self.home / "新项目"
        flow.repository(self.pm)
        before = self.head()
        proposal = dict(head=before, project=dict(goal="测试", roles=flow.ROLES),
                        pm=self.meta("PM"), tasks=[spec("FE"), spec("BE")])
        self.assertEqual(len(self.command("plan", data=proposal)["preview"]), 2)
        self.assertFalse((self.pm / ".git/agentdesk-v3").exists())
        for change in ({"pm": dict(self.meta("PM"), id=self.sessions["BE"])}, {"head": "0"*40},
                       {"tasks": [spec("FE"), {"goal": "遗漏"}]}):
            self.command("plan", "--apply", data={**proposal, **change}, reject=True)
            self.assertEqual(self.head(), before)
        result = self.command("plan", "--apply", data=proposal)
        self.assertFalse(result["sent"])
        self.assertEqual(flow.git(self.pm, "rev-list", "--count", before+"..HEAD"), "5")
        self.command("plan", "--apply", data=proposal, reject=True)
        self.assertEqual(self.head(), result["head"])
        self.assertNotIn(self.sessions["PM"], flow.git(self.pm, "show", "HEAD:.agentdesk/project.json"))

    def test_parallel_conflict_risk_and_foreign_pm(self):
        head = self.head()
        plan = dict(head=head, tasks=[spec("FE")])
        self.trees["BE"] = self.pm
        self.command("plan", "--apply", role="BE", data=plan, reject=True)
        rows = self.plan(spec("FE", surfaces=["api"]), spec("FE"), spec("BE", surfaces=["api"]),
                         spec("BE", depends=["T001"]), spec("BE", risk="owner"),
                         spec("BE", model_policy={"model": "verify"}))
        self.assertIn("ticket", rows[0])
        self.assertTrue(all("wait" in t and "ticket" not in t for t in rows[1:]))
        self.command("plan", "--apply", data=plan, reject=True)
        self.assertEqual(len(self.command("recover")["tasks"]), 6)

    def test_failed_second_checkpoint_can_continue_without_duplicate(self):
        plan = dict(head=self.head(), tasks=[spec("FE"), spec("BE")])
        # Existing ignored record is never overwritten. The first card remains recoverable.
        hidden = self.pm / ".agentdesk/tasks/T002.json"
        hidden.parent.mkdir()
        hidden.write_text("mine")
        with (self.pm / ".git/info/exclude").open("a") as f:
            f.write("\n.agentdesk/tasks/T002.json\n")
        self.command("plan", "--apply", data=plan, reject=True)
        self.assertEqual(hidden.read_text(), "mine")
        self.assertEqual(self.states(), {"T001": "ready"})
        self.command("plan", "--apply", data=plan, reject=True)
        self.assertIn("ticket", self.command("dispatch", "T001"))

    def trees_for(self, rows):
        d = {}
        for r in rows:
            role = r["role"]
            self.trees[role] = self.home / role
            flow.git(self.pm, "worktree", "add", "--detach", self.trees[role], self.head())
            d[r["id"]] = {"ticket": r["ticket"], "meta": self.meta(role), "from": self.head()}
        return d

    def test_stage_guard(self):
        rows = self.plan(spec("FE"), spec("BE"))
        data = self.trees_for(rows)
        for change in ({"ticket": "stale"}, {"meta": self.meta("FE")}, {"from": "0"*40}):
            bad = {**data, "T002": {**data["T002"], **change}}
            self.command("stage", data=bad, reject=True)
        (self.trees["BE"] / "dirty").write_text("mine")
        self.command("stage", data=data, reject=True)
        self.assertEqual(flow.git(self.trees["FE"], "branch", "--show-current"), "")
        self.assertEqual((self.trees["BE"] / "dirty").read_text(), "mine")

    def test_parallel_pickup_review_merge_finish(self):
        rows = self.plan(spec("FE"), spec("BE"))
        d = self.trees_for(rows)
        reply = self.command("stage", data=d)
        self.assertEqual(self.command("stage", data=d), reply)
        self.assertFalse(reply["sent"])
        items, impls = {}, []
        for row in rows:
            key, role, ticket = row["id"], row["role"], row["ticket"]
            self.assertIn(ticket, reply["offers"][key]["message"])
            self.command("start", key, "--ticket", ticket, role=role)
            self.command("stage", data=d, reject=True)
            impls.append(self.implement(role))
            report = self.deliver(role, key, ticket)
            self.command("pickup", key, "--ticket", "stale", reject=True)
            result = self.command("pickup", key, "--ticket", ticket)
            self.assertEqual(result["state"], "review")
            self.assertEqual(result["implementation"], impls[-1])
            self.assertEqual(result["report"], report)
            self.assertTrue(result["source_ok"])
            before = self.head()
            self.command("pickup", key, "--ticket", ticket)
            self.assertEqual(self.head(), before)
            items[key] = dict(report=report, evidence="集成验证")
            self.command("finish", data=dict(head=self.head(), items=items), reject=True)
            self.command("review", key, "--report", report, data=dict(
                decision="accept", reason="独立复测", checks={"unit": "pass: 复测"}))
        self.command("finish", data=dict(head=self.head(), items=items), reject=True)
        for sha in impls:
            flow.git(self.pm, "merge", "--no-ff", "-m", "merge accepted", sha)
        before = self.head()
        bad = {**items, "T002": items["T001"]}
        self.command("finish", data=dict(head=before, items=bad), reject=True)
        self.assertEqual(before, self.head())
        self.command("finish", data=dict(head=impls[0], items=items), reject=True)
        # A broken second review must not leave the first card marked done.
        path = self.pm / ".agentdesk/tasks/T002.json"
        original = path.read_text()
        record = json.loads(original)
        del record["runs"][-1]["review"]["checks"]
        path.write_text(json.dumps(record))
        flow.git(self.pm, "commit", "-am", "damaged review")
        damaged = self.head()
        self.command("finish", data=dict(head=damaged, items=items), reject=True)
        self.command("integrate", "T002", "--report", items["T002"]["report"],
                     data={"evidence": "test"}, reject=True)
        self.assertEqual(self.head(), damaged)
        path.write_text(original)
        flow.git(self.pm, "commit", "-am", "restore review")
        before = self.head()
        result = self.command("finish", data=dict(head=before, items=items))
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["counts"], {"done": 2})
        for key in items:
            t = json.loads((self.pm / ".agentdesk/tasks" / (key + ".json")).read_text())
            self.assertEqual(t["runs"][-1]["integration"]["baseline"], before)
        self.assertEqual(self.command("recover")["counts"], {"done": 2})
        self.assertEqual(flow.git(self.pm, "rev-list", "--count", before+"..HEAD"), "2")
        self.assertFalse((self.pm / ".agentdesk/deliveries").exists())
        # Preflight dependent work against restored, potentially incomplete evidence.
        record = json.loads(path.read_text())
        del record["runs"][-1]["review"]["checks"]
        path.write_text(json.dumps(record))
        flow.git(self.pm, "commit", "-am", "lost evidence after restore")
        damaged = self.head()
        dependent = dict(head=damaged, tasks=[spec("FE", depends=["T002"])])
        self.command("plan", data=dependent, reject=True)
        self.command("plan", "--apply", data=dependent, reject=True)
        self.assertEqual(self.head(), damaged)


    def test_delivery_survives_lost_ack_and_cannot_be_reissued(self):
        key, ticket = self.assign("FE")
        self.implement("FE")
        report = self.deliver("FE", key, ticket)
        path = next((self.pm / ".git/agentdesk-v3").glob("*/runtime.json"))
        path.unlink()
        self.bind("PM")
        self.trees["FE"] = self.home / "other"
        base = self.command("recover")["tasks"][0]["base"]
        flow.git(self.pm, "worktree", "add", "-b", "other", self.trees["FE"], base)
        self.command("stage", data={key: dict(ticket=ticket, meta=self.meta("FE"))}, reject=True)
        self.bind("FE")
        self.command("offer", key, "--ticket", ticket, reject=True)
        self.command("start", key, "--ticket", ticket, role="FE", reject=True)
        self.command("pickup", key, "--ticket", ticket, reject=True)
        self.assertEqual(self.command("recover")["tasks"][0]["candidates"], [report])
