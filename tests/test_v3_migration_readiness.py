"""Exercise the non-authorizing V2 inventory on real Git snapshots."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

import test_v3_flow as flow

sys.path.insert(0, str(flow.ROOT / "skills/agentdesk/scripts"))
try:
    from v3_migration_readiness import BUNDLE, readiness
finally:
    sys.path.pop(0)


class Inventory(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.root = Path(box.name).resolve()
        self.pm = self.root / "docs/pm"
        self.state = self.pm / "state/tasks.yaml"
        self.state.parent.mkdir(parents=True)
        self.state.write_text(json.dumps(dict(schema_version="agentdesk.tasks/v2",
                                              tasks=[dict(task_id="PRIVATE", state="integrated")])))
        for leaf in ("reports/old.md", "reports/new.md", "outbox/old.yaml", "outbox/new.yaml"):
            (self.pm / leaf).parent.mkdir(exist_ok=True)
            (self.pm / leaf).write_text("PRIVATE")
        (self.root / "AGENTS.md").write_text("PRIVATE docs/pm")
        (self.root / ".gitignore").write_text(".agentdesk/runtime/\ndocs/pm/*.tmp\n")
        self.routes = self.root / ".agentdesk/runtime/routes.yaml"
        self.routes.parent.mkdir(parents=True)
        self.route("/PRIVATE")
        flow.repository(self.root)

    def route(self, folder):
        self.routes.write_text(json.dumps(dict(routes={"PM": dict(
            thread_id="PRIVATE", worktree=folder, status="verified")})))

    def test_no_writes_or_identity_output(self):
        def snapshot():
            return {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        before = snapshot()
        info = readiness(self.root)
        self.assertEqual(before, snapshot())
        self.assertEqual(info["protocol"], "legacy-unpinned")
        self.assertFalse(info["lock_committed"])
        self.assertTrue(info["inventory_only"])
        self.assertNotIn("approval", info)
        self.assertFalse(any(info["changes"].values()))
        self.assertEqual(info["counts"], {"integrated": 1})
        self.assertEqual((info["report_files"], info["outbox_files"]), (2, 2))
        self.assertEqual((info["agents"], info["pm_location"]), ("review", "different"))
        self.assertNotIn("PRIVATE", json.dumps(info))
        self.assertNotIn(str(self.root), json.dumps(info))

    def test_changes_are_separate_and_never_cleaned(self):
        (self.root / "AGENTS.md").write_text("stage")
        flow.git(self.root, "add", "AGENTS.md")
        (self.root / "AGENTS.md").write_text("edited")
        (self.root / ".DS_Store").write_text("keep")
        (self.pm / "ignored.tmp").write_text("keep")
        (self.pm / ".DS_Store").symlink_to(self.state)
        (self.pm / "untracked\nfile").touch()
        self.assertEqual(readiness(self.root)["changes"],
                         dict(staged=1, tracked=1, untracked=2, ds_store=1, ignored_pm=1))
        self.assertEqual((self.root / ".DS_Store").read_text(), "keep")
        self.assertTrue((self.pm / ".DS_Store").is_symlink())
        self.assertEqual((self.pm / "ignored.tmp").read_text(), "keep")

    def test_only_custom_communication_terms_use_line_numbers(self):
        template = (BUNDLE / "assets/project-template/AGENTS.md").read_text()
        rules = ("# PRIVATE\n执行岗必须主动回调 PM。\n禁止 pickup 收取。\n"
                 "咨询席的回调必须送达 Leader。\n可在授权后回调或使用 pickup。\n")
        agents = self.root / "AGENTS.md"
        agents.write_text(template)
        self.assertNotIn("回调", "".join(readiness(self.root)["next"]))
        agents.write_text(rules + template)
        info = readiness(self.root)
        self.assertIn("原L2,L3 ", "".join(info["next"]))
        self.assertNotIn("PRIVATE", json.dumps(info))
        self.assertNotIn("approval", info)
        self.assertEqual(agents.read_text(), rules + template)

    def test_locked_and_tracked_finder_file(self):
        (self.pm / "AGENTDESK.lock.json").write_text(json.dumps(dict(
            protocol={"version": "agentdesk.protocol/v2"}, skill={"release": "PRIVATE"})))
        initial = readiness(self.root)
        self.assertFalse(initial["lock_committed"])
        self.assertIn("勿重复认领", "".join(initial["next"]))
        self.route(str(self.root))
        (self.root / "AGENTS.md").write_bytes((BUNDLE / "assets/project-template/AGENTS.md").read_bytes())
        finder = self.root / ".DS_Store"
        finder.touch()
        flow.git(self.root, "add", "-A")
        flow.git(self.root, "commit", "-qm", "lock")
        finder.write_text("new")
        info = readiness(self.root)
        self.assertEqual(info["protocol"], "v2")
        self.assertTrue(info["lock_committed"])
        self.assertEqual((info["agents"], info["pm_location"]), ("template", "control"))
        self.assertEqual((info["changes"]["tracked"], info["changes"]["ds_store"]), (1, 0))
        self.assertNotIn("PRIVATE", json.dumps(info))
        (self.pm / "AGENTDESK.lock.json").unlink()
        self.assertIn("勿重复认领", "".join(readiness(self.root)["next"]))

    def test_unsafe_sources_are_not_followed(self):
        self.routes.unlink()
        self.routes.symlink_to(self.state)
        with self.assertRaises(ValueError):
            readiness(self.root)
        self.routes.unlink()
        flow.git(self.root, "config", "filter.bad.clean", "bad")
        with self.assertRaises(ValueError):
            readiness(self.root)
        flow.git(self.root, "config", "--unset", "filter.bad.clean")
        self.state.write_text(self.state.read_text().replace("integrated", "PRIVATE"))
        with self.assertRaises(ValueError) as outcome:
            readiness(self.root)
        self.assertNotIn("PRIVATE", str(outcome.exception))
