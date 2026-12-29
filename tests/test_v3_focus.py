"""Sealed package real linked trees. Host metadata is simulated here."""
import json
import unittest
import test_v3_flow as flow

git = flow.git


class WorkerFocus(unittest.TestCase):
    setUpClass = classmethod(flow.SkillFlow.setUpClass.__func__)
    setUp = flow.SkillFlow.setUp
    command = flow.SkillFlow.command
    bind = flow.SkillFlow.bind
    assign = flow.SkillFlow.assign
    deliver = flow.SkillFlow.deliver
    implement = flow.SkillFlow.implement

    def next_card(self):
        key = self.command("task", data=dict(goal="继续", role="FE", paths=["web/"],
                                            accept=["兼容"], checks=["unit"]))["id"]
        row = self.command("dispatch", key)
        if "FE" not in self.trees:
            self.trees["FE"] = self.home / "FE"
            git(self.pm, "worktree", "add", "-qb", key, self.trees["FE"], row["base"])
            self.bind("FE")
        else:
            git(self.trees["FE"], "switch", "-qc", key, row["base"])
        result = self.command("start", key, "--ticket", row["ticket"], role="FE")
        self.assertEqual(result["context"]["base"], row["base"])
        self.assertEqual(result["spec"]["checks"], ["unit"])
        self.assertFalse(result["duplicate"])
        return result["context"]

    def integrate(self):
        key, ticket = self.assign("FE")
        impl = self.implement("FE")
        report = self.deliver("FE", key, ticket)
        self.command("collect", key, "--ticket", ticket, "--report", report)
        self.command("review", key, "--report", report, data={
            "decision":"accept","reason":"复测","checks":{"unit":"pass: 复测"}})
        git(self.pm, "merge", "--no-ff", "-qm", "merge", impl)
        self.command("integrate", key, "--report", report, data={"evidence":"fixture"})
        return impl

    def test_first_and_notes(self):
        for role in ["FE", "BE", "decisions"]:
            self.command("note", role, data={"text":"项目约定","source":"说明"})
        ctx = self.next_card()
        self.assertEqual(ctx["mode"], "read")
        self.assertCountEqual(ctx["notes"], [".agentdesk/notes/FE.json", ".agentdesk/notes/decisions.json"])

    def test_delta_covers_dependencies_reverts_and_config(self):
        impl = self.integrate()
        git(self.pm, "revert", "--no-edit", impl)
        for name in ["AGENTS.md", "api.json", "package-lock.json"]:
            (self.pm / name).write_text("new")
        git(self.pm, "add", "-A")
        git(self.pm, "commit", "-qm", "shared")
        ctx = self.next_card()
        self.assertEqual((ctx["mode"], ctx["implementation"]), ("delta",impl))
        self.assertCountEqual(ctx["delta"]["sample"],
                              ["AGENTS.md","api.json","package-lock.json","web/component.txt"])

    def test_truncated_never_claims_complete(self):
        self.integrate()
        for i in range(12):
            (self.pm / str(i)).write_text("new")
        git(self.pm, "add", "-A")
        git(self.pm, "commit", "-qm", "many")
        ctx = self.next_card()
        self.assertEqual(ctx["mode"], "read")
        self.assertTrue(ctx["delta"]["truncated"])
        self.assertEqual(ctx["delta"]["count"],12)

    def test_missing_anchor_reads_again(self):
        self.integrate()
        path = self.pm / ".agentdesk/tasks/T001.json"
        obj = json.loads(path.read_text())
        obj["runs"][-1]["delivery"]["report"] = "0"*40
        path.write_text(json.dumps(obj))
        git(self.pm, "commit", "-qam", "missing")
        self.assertEqual(self.next_card()["mode"], "read")

    def test_reconcile_preserves_index_untracked_commits_and_candidate(self):
        key,ticket = self.assign("FE")
        tree = self.trees["FE"]
        impl = self.implement("FE")
        path = tree/"web/component.txt"
        path.write_text("staged")
        git(tree,"add","--","web/component.txt")
        path.write_text("later")
        (tree/"web/new").write_text("scratch")
        before = git(tree,"status","--porcelain")
        args = ("start",key,"--ticket",ticket)
        result = self.command(*args,role="FE")
        ctx = result["context"]
        self.assertTrue(result["duplicate"])
        self.assertEqual((ctx["head"],ctx["mode"],ctx["pending"]["count"]),(impl,"reconcile",2))
        self.assertEqual(ctx["committed"]["sample"],["web/component.txt"])
        self.assertEqual(before,git(tree,"status","--porcelain"))
        self.assertEqual(git(tree,"show",":web/component.txt"),"staged")
        self.assertEqual(path.read_text(),"later")
        git(tree,"add","web")
        git(tree,"commit","-qm","follow up")
        report = self.deliver("FE",key,ticket)
        self.command(*args,role="FE",reject=True)
        self.assertEqual(report,self.deliver("FE",key,ticket))
        (tree/"web/new").write_text("pending")
        self.deliver("FE",key,ticket,reject=True)
        self.assertEqual(git(tree,"rev-parse","HEAD"),report)

    def test_hidden_edits_or_pending_git_operation_prevent_writes(self):
        key, ticket = self.assign("FE")
        tree = self.trees["FE"]
        impl = self.implement("FE")
        path = tree/"web/component.txt"
        def refuses():
            self.command("start", key, "--ticket", ticket, role="FE", reject=True)
            self.deliver("FE", key, ticket, reject=True)
            self.assertFalse((tree/".agentdesk/deliveries").exists())
            self.assertEqual(git(tree,"rev-parse","HEAD"),impl)
        for flag in ["assume-unchanged", "skip-worktree"]:
            git(tree, "update-index", "--" + flag, "web/component.txt")
            path.write_text("hidden")
            refuses()
            self.assertEqual(path.read_text(),"hidden")
            path.write_text("fixture\n")
            git(tree, "update-index", "--no-" + flag, "web/component.txt")
        self.assertNotEqual(flow.run(tree, "git", "cherry-pick", "HEAD").returncode,0)
        self.assertTrue((tree / git(tree,"rev-parse","--git-path","CHERRY_PICK_HEAD")).is_file())
        refuses()
