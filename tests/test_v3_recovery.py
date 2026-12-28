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
        self.command(*args, reject=True)
        self.command(*args, "--recover-from", "refs/heads/main", data={"evidence":"wrong branch"}, reject=True)
        self.command(*args, "--recover-from", "refs/heads/kept-frontend", reject=True)
        result = self.command(*args, "--recover-from", "refs/heads/kept-frontend",
                              data={"evidence":"confirmed preserved FE branch"})
        self.assertEqual(result["via"], "pickup")
        self.assertEqual(result["state"], "review")
        refs = flow.git(self.pm, "for-each-ref", "--format=%(objectname)", "refs/agentdesk-v3/")
        self.assertEqual(refs, report)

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
