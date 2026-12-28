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
