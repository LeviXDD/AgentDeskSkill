"""Detached PM checkouts with real Git and the sealed Skill. No Codex transport."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import test_v3_flow as flow

sys.path.insert(0, str(flow.ROOT / "skills/agentdesk/scripts"))
try:
    import v3_trees as trees
    import v3_store as store
finally:
    sys.path.pop(0)


class ReviewTrees(unittest.TestCase):
    setUpClass = classmethod(flow.SkillFlow.setUpClass.__func__)
    setUp = flow.SkillFlow.setUp
    command = flow.SkillFlow.command
    bind = flow.SkillFlow.bind
    assign = flow.SkillFlow.assign
    implement = flow.SkillFlow.implement
    deliver = flow.SkillFlow.deliver

    def collect(self, *roles, prepare=False):
        tickets, reports = {}, {}
        for role in roles:
            key, ticket = self.assign(role)
            self.implement(role)
            reports[key] = self.deliver(role, key, ticket)
            tickets[key] = ticket
        result = self.command("pickup", "--brief", *(["--prepare"] if prepare else []), data=tickets)
        self.paths = {k: Path(r["review_cwd"]) for k, r in result["items"].items() if "review_cwd" in r}
        self.runtime = next((self.pm / ".git/agentdesk-v3").glob("*/runtime.json"))
        return reports

    def test_parallel_checkout_reuse_cleanup_and_formal_trees(self):
        items = self.collect("FE", "BE", prepare=True)
        before = {r: flow.git(t, "rev-parse", "HEAD") for r, t in self.trees.items()}
        view = self.command("prepare-review", data=items)["items"]
        self.assertEqual(len(set(self.paths.values())), 2)
        for key, path in self.paths.items():
            impl = flow.git(self.pm, "rev-parse", items[key] + "^")
            self.assertEqual(view[key], dict(cwd=str(path), implementation=impl, reused=True))
            self.assertEqual(flow.git(path, "rev-parse", "--show-toplevel"), str(path))
            self.assertEqual(flow.git(path, "rev-parse", "HEAD"), impl)
            self.assertFalse(flow.git(path, "branch", "--show-current"))
            self.assertFalse(flow.git(path, "status", "--porcelain"))
            self.assertFalse((path / ".agentdesk/deliveries").exists())
            role = "FE" if key == "T001" else "BE"
            test = "from pathlib import Path; assert Path(%r).read_text().strip() == 'fixture'" % (
                flow.PATHS[role] + "component.txt")
            self.assertEqual(flow.run(path, sys.executable, "-IBc", test).returncode, 0)
        self.assertFalse(flow.git(self.pm, "status", "--porcelain"))
        self.assertEqual(self.command("cleanup-review", data=items)["removed"], list(items))
        self.assertEqual(self.command("cleanup-review", data=items)["absent"], list(items))
        self.assertNotIn("review_trees", json.loads(self.runtime.read_bytes()))
        self.assertTrue(all(not p.exists() for p in self.paths.values()))
        self.assertEqual(before, {r: flow.git(t, "rev-parse", "HEAD") for r, t in self.trees.items()})
        self.assertEqual(flow.git(self.pm, "worktree", "list", "--porcelain").count("worktree "), 3)

    def test_preflight_and_ignored_files(self):
        items = self.collect("FE", "BE")
        before = self.runtime.read_bytes()
        for bad in ("../../escape", "0" * 40, items["T001"], {"cwd": str(self.pm)}):
            self.command("prepare-review", data=dict(items, T002=bad), reject=True)
        self.assertEqual(before, self.runtime.read_bytes())
        # A clone can have the same branch and exact SHA but is not a linked role tree.
        clone = self.home / "outside"
        worker = self.trees["BE"]
        flow.git(self.pm, "clone", "-q", "--local", "-b", flow.git(worker, "branch", "--show-current"),
                 str(self.pm), str(clone))
        foreign = json.loads(before)
        foreign["routes"]["BE"]["cwd"] = str(clone)
        self.runtime.write_text(json.dumps(foreign))
        self.command("prepare-review", data=items, reject=True)
        self.runtime.write_bytes(before)
        view = self.command("prepare-review", data=items)["items"]
        self.assertFalse(view["T001"]["reused"])
        p1, p2 = [Path(view[k]["cwd"]) for k in items]
        with (self.pm / ".git/info/exclude").open("a") as f:
            f.write("\ncache/\n")
        hidden = p2 / "cache" / "user"
        hidden.parent.mkdir()
        hidden.write_text("preserve")
        self.assertFalse(flow.git(p2, "status", "--porcelain"))
        for op in ("prepare-review", "cleanup-review"):
            self.command(op, data=items, reject=True)
            self.assertTrue(p1.is_dir())
            self.assertEqual(hidden.read_text(), "preserve")
        hidden.rename(self.home / "saved")
        self.command("cleanup-review", data=items, reject=True)  # empty cache/ also survives
        self.assertTrue(hidden.parent.is_dir())
        hidden.parent.rename(self.home / "saved-dir")
        flow.git(worker, "commit", "--allow-empty", "-qm", "changed worker tip")
        self.command("prepare-review", data=items, reject=True)
        self.command("cleanup-review", data=items)

    def test_mismatched_identity_route_branch_and_dirty_tree(self):
        items = self.collect("FE", prepare=True)
        path = self.paths["T001"]
        raw = self.runtime.read_bytes()
        for case in ("missing", "replaced", "role"):
            data = json.loads(raw)
            if case == "missing":
                data.pop("review_trees")
            elif case == "replaced":
                data["review_trees"][items["T001"]]["identity"][0][1] += 1
            else:
                data["routes"]["FE"]["cwd"] = str(path)
            self.runtime.write_text(json.dumps(data))
            for op in ("prepare-review", "cleanup-review"):
                self.command(op, data=items, reject=True)
                self.assertTrue(path.is_dir())
        self.runtime.write_bytes(raw)
        lock = Path(flow.git(path, "rev-parse", "--absolute-git-dir")) / "index.lock"
        lock.write_text("in use")
        self.command("cleanup-review", data=items, reject=True)
        self.assertEqual(lock.read_text(), "in use")
        lock.rename(self.home / "saved-lock")
        impl = flow.git(path, "rev-parse", "HEAD")
        flow.git(path, "switch", "-qc", "unrelated")
        self.command("cleanup-review", data=items, reject=True)
        flow.git(path, "switch", "--detach", "-q", items["T001"])
        self.command("cleanup-review", data=items, reject=True)
        flow.git(path, "switch", "--detach", "-q", impl)
        file = path / "web/component.txt"
        file.write_text("mine")
        self.command("cleanup-review", data=items, reject=True)
        flow.git(path, "update-index", "--assume-unchanged", "web/component.txt")
        self.assertFalse(flow.git(path, "status", "--porcelain"))
        self.command("cleanup-review", data=items, reject=True)
        self.assertEqual(file.read_text(), "mine")

    def test_closed_attempt_cleanup_after_return_and_new_dispatch(self):
        items = self.collect("FE", prepare=True)
        self.command("review", data={"T001": dict(report=items["T001"], decision="return", reason="遗漏场景")})
        self.command("dispatch", "T001")
        self.command("prepare-review", data=items, reject=True)
        self.assertEqual(self.command("cleanup-review", data=items)["removed"], ["T001"])
        self.assertEqual(flow.git(self.trees["FE"], "rev-parse", "HEAD"), items["T001"])

    def test_reject_uncollected_or_ineligible_report(self):
        key, ticket = self.assign("FE")
        self.implement("FE")
        result = self.command("deliver", key, "--ticket", ticket, role="FE", data=dict(
            summary="需修正", checks={"unit": "fail: 断言错误"}, evidence=["失败复现"], risks=[], model="test"))
        items = {key: result["report"]}
        self.command("prepare-review", data=items, reject=True)
        row = self.command("pickup", key, "--ticket", ticket, "--prepare")
        self.assertTrue(row["issues"])
        self.assertNotIn("review_cwd", row)
        self.command("prepare-review", data=items, reject=True)
        self.assertFalse(list((self.pm / ".git/agentdesk-v3").glob("*/review-*")))

    def test_interruption_before_recording_identity_and_after_remove(self):
        items = self.collect("FE", "BE")
        config = json.loads((self.pm / store.PROJECT).read_bytes())
        head = flow.git(self.pm, "rev-parse", "HEAD")
        tasks = store.tasks_at(self.pm, head)
        original = trees._worktree
        for cleanup in (False, True):
            def interrupted(root, operation, tree, **kwargs):
                original(root, operation, tree, **kwargs)
                if (operation == "add" and tree.name.startswith("review-T002-") or operation == "remove"):
                    raise InterruptedError("simulated stop")
            with patch.object(trees, "_worktree", interrupted), self.assertRaises(InterruptedError):
                trees.manage(self.pm, head, config, tasks, json.loads(self.runtime.read_bytes()),
                             items, cleanup=cleanup)
            if not cleanup:
                result = self.command("prepare-review", data=items)["items"]
                self.assertTrue(all(r["reused"] for r in result.values()))
            else:
                self.assertEqual(self.command("cleanup-review", data=items),
                                 dict(removed=["T002"], absent=["T001"]))
        self.assertNotIn("review_trees", json.loads(self.runtime.read_bytes()))
