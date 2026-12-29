"""Integration with the sealed, bundled V2 compatibility writer and V3 migrator."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
import uuid

import test_v3_flow as flow


class Migration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        flow.SkillFlow.setUpClass.__func__(cls)
        cls.package = cls.script.parents[1]
        cls.old = cls.root / "old"
        cls.addClassCleanup(flow.writable, cls.old)
        r = flow.run(cls.root / "source", sys.executable, "-IB", flow.ROOT / "tools/build_skill_release.py",
                     "--source", cls.root / "source/skills/agentdesk", "--destination", cls.old,
                     "--release-id", "v2-fixture")
        if r.returncode:
            raise AssertionError(r.stderr)
        cls.old = cls.old / "skills/agentdesk"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name).resolve() / "pilot tree"
        flow.repository(self.repo)
        self.session = str(uuid.uuid4())
        self.meta = dict(id=self.session, title="PM . 项目经理", hostId="test", cwd=str(self.repo))
        self.payload = dict(goal="保留旧项目", routes={"PM": self.meta})
        self.old_run("init_project", "--mode", "lite", "--project-id", "migration-pilot",
                     "--pm-holder-id", "pilot-pm")
        (self.repo / "business").write_bytes(b"\0hello\xff")
        self.git("add", "-A")
        self.git("commit", "-qm", "V2 baseline")
        self.base = self.git("rev-parse", "HEAD")

    def git(self, *args):
        return flow.git(self.repo, *args)

    def old_run(self, name, *args):
        r = flow.run(self.repo, sys.executable, "-IB", self.old / "scripts" / (name+".py"),
                     "--project", self.repo, *args)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def command(self, name, *args, fail=False):
        if name in ("recover", "status", "detect"):
            cli = [self.script, name]
        else:
            cli = [self.script.with_name("migrate_v2_v3.py"), name, "--source", self.old,
                   "--session", self.session, "--data", json.dumps(self.payload)]
        r = flow.run(self.repo, sys.executable, "-IB", *cli, *args)
        self.assertEqual(r.returncode, int(fail), r.stdout + r.stderr)
        return json.loads(r.stderr if fail else r.stdout)

    def test_roundtrip_and_lost_runtime(self):
        self.old_run("validate_project")
        before = self.git("rev-parse", "HEAD:docs/pm")
        planned = self.command("preview", "--full")
        self.assertNotIn("communication_review", planned)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.base)
        self.assertFalse(self.git("status", "--porcelain"))
        self.assertFalse((self.repo / ".git/agentdesk-v3").exists())
        applied = self.command("apply", "--approve", planned["approval"])
        self.assertEqual(applied["rebind"], [])
        self.assertEqual(self.git("rev-parse", "HEAD:docs/agentdesk-history/v2"), before)
        self.assertEqual((self.repo / "business").read_bytes(), b"\0hello\xff")
        self.assertNotIn(self.session, self.git("show", "HEAD:.agentdesk/migration.json"))
        self.assertEqual(self.command("detect")["protocol"], "v3")
        self.assertEqual(self.command("recover")["history"]["base"], self.base)
        self.command("apply", "--approve", planned["approval"], fail=True)
        local = next((self.repo / ".git/agentdesk-v3").glob("*/runtime.json"))
        backup = local.read_bytes()
        local.write_text('{"routes":{"PM":{}}}')
        self.command("verify", fail=True)
        local.write_bytes(backup)
        local.rename(local.with_suffix(".saved"))
        self.assertEqual(self.command("verify")["rebind"], ["PM"])
        self.assertFalse(self.command("recover")["local_records"])
        self.git("revert", "--no-edit", applied["migration"])
        self.assertEqual(self.git("rev-parse", "HEAD^{tree}"), self.git("rev-parse", self.base+"^{tree}"))
        self.old_run("validate_project")
        self.old_run("render_views", "--check")

    def test_template_substitution_preserves_custom_condition(self):
        agents = self.repo / "AGENTS.md"
        original = agents.read_text()
        clause = "- 接入级别：`lite`，执行岗必须主动回调 PM。"
        agents.write_text(original.replace("- 接入级别：`lite`", clause))
        self.git("commit", "-qam", "custom mode condition")
        plan = self.command("preview", "--full")
        self.assertIn(clause, plan["agents"])
        self.assertIn("communication_review", plan)
        self.assertNotIn("docs/pm/", plan["agents"])

    def test_custom_callback_policy_survives_preview_handoff_and_recovery(self):
        # A project may carry stricter dispatch and delivery terms after replacing V2 paths.
        rules = ("If the platform cannot receive callbacks, stop before dispatch.\n"
                 "Workers must actively notify the PM under the authorized callback protocol.\n"
                 "Consultation seats must send callbacks to the Leader.\n")
        agents = self.repo / "AGENTS.md"
        agents.write_text("# PRIVATE PROJECT\n" + rules + "Read docs/pm first.\n")
        self.git("commit", "-qam", "V2 custom instructions")
        base = self.git("rev-parse", "HEAD")
        before = self.git("rev-parse", "HEAD:docs/pm")
        self.assertIn("原L2,L3 ", self.command("preview", fail=True)["error"])
        self.payload["agents"] = "# V3\n" + rules
        plan = self.command("preview")
        notice = plan["communication_review"]
        self.assertIn("原L2,L3 / 新L2,L3 ", notice)
        self.assertNotIn("PRIVATE", json.dumps(plan))
        self.assertNotIn("Workers", notice)
        self.assertEqual(base, self.git("rev-parse", "HEAD"))
        self.assertFalse(self.git("status", "--porcelain"))
        self.payload["agents"] = "# V3\n"
        self.assertIn("原L2,L3 ", self.command("preview")["communication_review"])
        self.command("apply", "--approve", plan["approval"], fail=True)
        self.payload["agents"] = "# V3\n" + rules
        applied = self.command("apply", "--approve", plan["approval"])
        self.assertEqual(applied["communication_review"], notice)
        self.assertEqual(agents.read_text(), self.payload["agents"])
        self.assertIn(notice, self.git("show", "HEAD:docs/agentdesk-history/MIGRATION.md"))
        self.assertEqual(self.git("rev-parse", "HEAD:docs/agentdesk-history/v2"), before)
        self.assertNotIn("communication_review", self.command("status")["history"])
        local = next((self.repo / ".git/agentdesk-v3").glob("*/runtime.json"))
        local.rename(local.with_suffix(".saved"))
        verified = self.command("verify")
        self.assertEqual(verified["communication_review"], notice)
        self.assertEqual(verified["rebind"], ["PM"])
        self.git("revert", "--no-edit", applied["migration"])
        self.assertEqual(self.git("rev-parse", "HEAD^{tree}"), self.git("rev-parse", base+"^{tree}"))

    def test_guards(self):
        a = self.command("preview")["approval"]
        self.payload["goal"] = "changed"
        self.command("apply", "--approve", a, fail=True)
        self.meta["id"] = str(uuid.uuid4())
        self.command("preview", fail=True)
        self.meta["id"] = self.session
        self.command("apply", fail=True)
        self.payload.pop("routes")
        self.assertNotIn("approval", self.command("preview"))
        self.command("apply", "--approve", a, fail=True)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.base)
        self.assertFalse(self.git("status", "--porcelain"))
        (self.repo / "docs/pm/new-note").write_text("keep")
        self.command("preview", fail=True)
        self.assertEqual((self.repo / "docs/pm/new-note").read_text(), "keep")

    def test_history_tamper(self):
        plan = self.command("preview")
        self.command("apply", "--approve", plan["approval"])
        (self.repo / "docs/agentdesk-history/v2/STATUS.md").write_text("edited")
        self.git("commit", "-qam", "drift")
        self.command("verify", fail=True)

    def test_first_lock_separate_pm_and_recovery(self):
        # Rebuild the same fixture as an older V2 repo with no lock history.
        original = self.repo
        self.repo = original.parent / "unpinned"
        import shutil
        shutil.copytree(original, self.repo, ignore=shutil.ignore_patterns(".git", "AGENTDESK.lock.json"))
        flow.repository(self.repo)
        base = self.git("rev-parse", "HEAD")
        self.assertEqual(self.command("readiness")["protocol"], "legacy-unpinned")
        self.command("preview", fail=True)
        self.old_run("adopt_legacy_project", "--apply", "--acknowledge-legacy-unpinned", "--json")
        self.git("add", "docs/pm/AGENTDESK.lock.json")
        self.git("commit", "-qm", "first lock")
        launch = original.parent / "PM launcher"
        launch.mkdir()
        flow.git(launch, "init", "-q", "-b", "main")
        self.meta["cwd"] = str(launch)
        local = self.repo / ".agentdesk/runtime/routes.yaml"
        doc = json.loads(local.read_text())
        doc["routes"]["PM"].update(host_id="test", thread_id=self.session, worktree=str(launch),
                                  status="verified", actual_title=self.meta["title"],
                                  verified_at="2026-01-01T00:00:00Z")
        local.write_text(json.dumps(doc))
        self.command("preview", fail=True)
        roots = self.payload["project_roots"] = [str(self.repo), str(launch)]
        plan = self.command("preview")
        self.assertEqual(plan["legacy_base"], base)
        self.assertTrue(plan["pm_separate"])
        self.assertEqual(plan["transport"]["dispatches"], 0)
        before = local.read_bytes()
        local.write_bytes(before + b"\n")
        self.command("apply", "--approve", plan["approval"], fail=True)
        local.write_bytes(before)
        self.command("apply", "--approve", plan["approval"])
        self.assertEqual(local.read_bytes(), before)
        self.assertNotIn(str(launch), self.git("show", "HEAD:.agentdesk/migration.json"))
        private = next((self.repo / ".git/agentdesk-v3").glob("*/runtime.json"))
        private.rename(private.with_suffix(".saved"))
        self.assertEqual(self.command("verify")["rebind"], ["PM"])
        for values, code in [(self.meta, 1), (dict(self.meta, project_roots=roots), 0)]:
            r = flow.run(self.repo, sys.executable, "-IB", self.script, "bind", "PM",
                         "--session", self.session, "--data", json.dumps(values))
            self.assertEqual(r.returncode, code, r.stderr)
        self.assertTrue(self.command("verify")["local_bindings_checked"])
        restored = json.loads(private.read_text())
        self.assertEqual(restored["routes"]["PM"].pop("host_cwd"), str(launch))
        private.write_text(json.dumps(restored))
        self.command("verify", fail=True)
