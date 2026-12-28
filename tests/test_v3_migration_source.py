"""Local control-plane evidence and package boundaries for V2 migration."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
import uuid

import test_v3_flow as flow

sys.path.insert(0, str(flow.ROOT / "skills/agentdesk/scripts"))
try:
    import v3_migration_source as source
finally:
    sys.path.pop(0)


class MigrationSourceTests(unittest.TestCase):
    # This sealed test package includes the original V2 compatibility tools.
    setUpClass = classmethod(flow.SkillFlow.setUpClass.__func__)

    def setUp(self):
        box = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(box.cleanup)
        self.home = Path(box.name)
        self.old = self.script.parents[1]
        self.pm = self.home / "保留 原岗位"
        self.runtime = self.pm / ".agentdesk/runtime"
        flow.repository(self.pm)

    def setup_v2(self, mode):
        proc = flow.run(self.pm, sys.executable, "-IB", self.old / "scripts/init_project.py",
                        "--project", self.pm, "--project-id", "fixture", "--mode", mode)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return self.save("initial V2 lock")

    def save(self, message):
        flow.git(self.pm, "add", "-A")
        flow.git(self.pm, "commit", "-qm", message)
        return flow.git(self.pm, "rev-parse", "HEAD")

    def check(self):
        return source.inspect_v2(self.pm, self.old)

    def test_lite_read_only_does_not_invent_routes(self):
        self.setup_v2("lite")
        def snapshot():
            return {p.relative_to(self.pm): p.read_bytes()
                    for p in self.pm.rglob("*") if p.is_file()}
        before = snapshot()
        result = self.check()
        self.assertEqual("lite", result["ledger"]["adoption_level"])
        self.assertEqual({"PM": "PM . 项目经理"}, result["roles"])
        self.assertEqual({}, result["routes"])
        self.assertEqual({}, result["cards"])
        self.assertEqual(before, snapshot())
        (self.pm / "docs/pm/STATUS.md").write_text("stale")
        self.save("tamper with a generated view")
        with self.assertRaises(ValueError):
            self.check()

    def test_recorded_route_is_metadata_not_a_new_receipt(self):
        self.setup_v2("standard")
        route = self.runtime / "routes.yaml"
        d = json.loads(route.read_text())
        key = str(uuid.uuid4())
        d["routes"]["PM"].update(host_id="test-host", thread_id=key, worktree=str(self.pm),
                                 status="verified", actual_title="PM . 项目经理",
                                 verified_at="2026-01-01T00:00:00Z")
        route.write_text(json.dumps(d))
        self.assertEqual({"PM": dict(id=key, title="PM . 项目经理", hostId="test-host",
                                     cwd=str(self.pm))}, self.check()["routes"])
        d["routes"]["PM"]["actual_title"] = "wrong"
        route.write_text(json.dumps(d))
        with self.assertRaises(ValueError):
            self.check()

    def test_never_executes_project_or_tampered_source_code(self):
        self.setup_v2("lite")
        embedded = self.pm / "other"
        flow.git(self.pm, "worktree", "add", "--detach", str(self.home / "worker"))
        for path in (Path("relative"), embedded, self.home / "worker" / "source"):
            if path.is_absolute():
                path.mkdir()
            with self.subTest(path=path), self.assertRaises(ValueError):
                source.inspect_v2(self.pm, path)
        clone = self.home / "untrusted"
        shutil.copytree(self.old, clone)
        self.addCleanup(flow.writable, clone)
        marker = self.home / "ran"
        script = clone / "scripts/check_compatibility.py"
        script.chmod(0o600)
        script.write_text(f"open({str(marker)!r}, 'w').close()")
        script.chmod(0o444)
        with self.assertRaisesRegex(ValueError, "摘要"):
            source.inspect_v2(self.pm, clone)
        self.assertFalse(marker.exists())

    def test_old_validators_cannot_launch_a_repository_git_driver(self):
        self.setup_v2("lite")
        flow.git(self.pm, "config", "core.fsmonitor", "false")
        source._check_git(self.pm)
        flow.git(self.pm, "config", "filter.fixture.clean", "fixture-external-command")
        with self.assertRaisesRegex(ValueError, "过滤器"):
            self.check()

    def test_private_state_or_live_writer_must_be_resolved(self):
        (self.runtime / "inbox").mkdir(parents=True)
        pending = self.runtime / "inbox" / "pending.json"
        pending.write_text("{}")
        with self.assertRaisesRegex(ValueError, "收件箱"):
            source._idle(self.pm, self.runtime)
        pending.unlink()
        lease = self.runtime / "pm-lease.yaml"
        lease.write_text("schema_version: agentdesk.pm-lease/v1\nexpires_at: 2999-01-01T12:00:00Z")
        with self.assertRaisesRegex(ValueError, "租约"):
            source._idle(self.pm, self.runtime)
        lease.unlink()
        consult = self.pm / "docs/pm/consultations/C001/consultation.yaml"
        consult.parent.mkdir(parents=True)
        consult.write_text('{"state":"awaiting_confirmation"}')
        with self.assertRaisesRegex(ValueError, "咨询"):
            source._idle(self.pm, self.runtime)

    def test_quiescent_does_not_mean_integrated(self):
        original = flow.git(self.pm, "rev-parse", "HEAD")
        (self.pm / "card").write_text("card")
        newer = self.save("newer baseline")
        row = dict(task_id="TC-001", task_card_path="card")
        for state in ["accepted", "dispatched", "review_ready", "in_progress"]:
            with self.subTest(state=state), self.assertRaisesRegex(ValueError, "关闭"):
                source._task(self.pm, newer, dict(row, state=state))
        row.update(state="integrated", integrated_commit=newer)
        with self.assertRaisesRegex(ValueError, "集成提交"):
            source._task(self.pm, original, row)
        row.update(integrated_commit=original, integration_state="not_applicable", accepted_commit=newer)
        with self.assertRaisesRegex(ValueError, "已验收"):
            source._task(self.pm, original, row)

    def test_closed_historical_dispatch_cannot_fill_missing_receipts(self):
        path = self.pm / "docs/pm/outbox/MSG-001.yaml"
        path.parent.mkdir(parents=True)
        ids = dict(task_id="TC-001", revision=1, attempt=1)
        path.write_text(json.dumps(dict(ids, schema_version="agentdesk.outbox-message/v2",
                                        message_type="task.dispatch", message_id="MSG-001",
                                        destination_role_id="BE", dispatch_id="D")))
        report_path = "docs/pm/reports/TC-001-r1-a1.md"
        report = self.pm / report_path
        report.parent.mkdir()
        report.write_text("---\ntask_id: TC-001\nrevision: 1\nattempt: 1\nrole_id: BE\n"
                          "dispatch_id: D\ncallback_id: CB-1\n---\n")
        head = self.save("fixture with closed Git evidence")
        task = dict(ids, state="integrated", report_commit=head, report_path=report_path)
        ledger = {"tasks": [task], "adoption_level": "standard"}
        def check():
            return source._transport(self.pm, head, ledger, self.runtime)
        self.assertIn("未验证", check()[0])
        self.assertFalse(self.runtime.exists())
        task["state"] = "returned"
        with self.assertRaises(ValueError):
            check()
        task["state"] = "integrated"
        self.runtime.mkdir(parents=True)
        (self.runtime / "transport-receipts.yaml").write_text(json.dumps(dict(
            schema_version="agentdesk.transport-receipts/v1", callback_receipts={},
            dispatch_receipts={"D": {"status": "sent"}})))
        with self.assertRaisesRegex(ValueError, "回执尚未闭合"):
            check()
        ledger["tasks"] = []
        with self.assertRaisesRegex(ValueError, "outbox"):
            check()
