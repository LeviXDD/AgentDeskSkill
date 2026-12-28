"""Fresh PM processes after a forced stop at a real Git checkpoint. Host IDs are fixtures."""
import json
from pathlib import Path
import signal
import sys
import unittest

import test_v3_batches as groups
import test_v3_flow as flow


class Resume(unittest.TestCase):
    setUpClass = classmethod(flow.SkillFlow.setUpClass.__func__)
    setUp = flow.SkillFlow.setUp
    command = flow.SkillFlow.command
    bind = flow.SkillFlow.bind
    assign = flow.SkillFlow.assign
    implement = flow.SkillFlow.implement
    deliver = flow.SkillFlow.deliver
    meta = groups.Groups.meta
    head = groups.Groups.head
    plan = groups.Groups.plan
    trees_for = groups.Groups.trees_for
    pair = groups.Groups.pair

    def test_single_bound_tree_and_invalid_flags(self):
        key, ticket = self.assign("FE")
        impl = self.implement("FE")
        report = self.deliver("FE", key, ticket)
        self.command("status", "--prepare", reject=True)
        self.command("pickup", key, "--ticket", "wrong", "--prepare", reject=True)
        self.assertEqual(self.command("recover", "--brief")["actions"], {"pickup": 1})
        result = self.command("pickup", key, "--ticket", ticket, "--prepare", "--brief")
        self.assertEqual(flow.git(Path(result["review_cwd"]), "rev-parse", "HEAD"), impl)
        self.command("cleanup-review", data={key: report})
        self.assertFalse(Path(result["review_cwd"]).exists())
        self.assertEqual(self.command("recover", "--brief")["actions"], {"review": 1})

    def test_resume_after_first_finish_commit(self):
        sent = self.pair()
        tickets = {k: v["ticket"] for k, v in sent.items()}
        reports, impls = {}, {}
        for key, role in (("T001", "FE"), ("T002", "BE")):
            self.command("start", key, "--ticket", tickets[key], role=role)
            impls[key] = self.implement(role)
            reports[key] = self.deliver(role, key, tickets[key])
        rows = self.command("pickup", "--brief", "--prepare", data=tickets)["items"]
        for k, row in rows.items():
            self.assertEqual(flow.git(Path(row["review_cwd"]), "rev-parse", "HEAD"), impls[k])
        self.command("review", data={k: dict(report=v, decision="accept", reason="fixture",
                     checks={"unit": "pass: fixture"}) for k, v in reports.items()})
        self.assertEqual([x["contains_implementation"] for x in
                          self.command("recover", "--brief")["tasks"]], [False, False])
        merge = self.command("merge-reviewed", data=dict(head=self.head(), reports=reports,
                                                       approval="local fixture only"))
        head = self.head()
        self.assertEqual(merge["head"], head)
        self.assertEqual([x["contains_implementation"] for x in
                          self.command("recover", "--brief")["tasks"]], [True, True])
        self.command("cleanup-review", data=reports)
        items = {k: dict(report=v, evidence="fixture regression") for k, v in reports.items()}
        # No hooks or edits in the sealed release. Terminate only this one disposable interpreter.
        runner = """import os, signal, sys
sys.path.insert(0, sys.argv.pop(1))
import v3
original = v3.save
def stop_after_commit(*args, **kwargs):
    original(*args, **kwargs)
    os.kill(os.getpid(), signal.SIGKILL)
v3.save = stop_after_commit
sys.exit(v3.cli())
"""
        proc = flow.run(self.pm, sys.executable, "-IB", "-c", runner, str(self.script.parent),
                        "finish", "--session", self.sessions["PM"], "--brief", "--data",
                        json.dumps(dict(head=head, items=items)))
        self.assertEqual(proc.returncode, -signal.SIGKILL, proc.stderr)
        checkpoint = self.head()
        self.assertEqual(flow.git(self.pm, "rev-list", "--count", head + "..HEAD"), "1")
        state = self.command("recover", "--brief")
        self.assertEqual(state["closed"], {"done": 1})
        self.assertEqual(state["actions"], {"integrate": 1})
        self.assertEqual(state["tasks"][0]["report"], reports["T002"])
        self.assertTrue(state["tasks"][0]["contains_implementation"])
        self.command("finish", "--brief", data=dict(head=head, items=items), reject=True)
        self.assertEqual(self.head(), checkpoint)
        self.assertEqual(flow.git(self.pm, "diff", "--name-only", head, checkpoint),
                         ".agentdesk/tasks/T001.json")
        result = self.command("finish", "--brief", data=dict(head=checkpoint, items={"T002": items["T002"]}))
        self.assertTrue(result["ok"])
        self.assertEqual(self.command("recover", "--brief")["closed"], {"done": 2})
        self.assertEqual(flow.git(self.pm, "rev-list", "--count", head + "..HEAD"), "2")
        for role, key in (("FE", "T001"), ("BE", "T002")):
            self.assertEqual(flow.git(self.trees[role], "rev-parse", "HEAD"), reports[key])
