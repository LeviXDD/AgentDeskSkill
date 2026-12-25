"""Exercise the bundled V2 runtime checker with temporary linked Git worktrees."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import uuid


SCRIPT = Path(__file__).resolve().parents[1] / "skills/agentdesk/scripts/validate_runtime.py"
NOW = "2026-01-01T00:00:00Z"
REPORT = "docs/pm/reports/TC-001-r1-a1.md"


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name).resolve()
        self.pm, self.fe, self.be = root / "PM", root / "FE", root / "BE"
        self.env = {key: val for key, val in os.environ.items() if not key.startswith("GIT_")}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        self.pm.mkdir()
        self.git(self.pm, "init", "-q")
        self.git(self.pm, "commit", "--allow-empty", "-qm", "baseline")
        self.git(self.pm, "worktree", "add", "-q", "--detach", str(self.fe))
        self.git(self.pm, "worktree", "add", "-q", "--detach", str(self.be))
        self.ids = {name: str(uuid.uuid4()) for name in ("PM", "FE", "BE")}
        table = ["| role_no | role_id | role_name | expected_thread_title | Status |"]
        self.routes = {}
        for i, role in enumerate(("PM", "FE", "BE")):
            title = f"R{i} . {role}"
            table.append(f"| R{i} | {role} | {role} | {title} | Active |")
            self.routes[role] = dict(
                role_no=f"R{i}", role_name=role, expected_title=title, actual_title=title,
                transport="codex", thread_id=self.ids[role], host_id="test",
                worktree=str(root / role), status="verified", verified_at=NOW,
            )
        (self.pm / "docs/pm/state").mkdir(parents=True)
        (self.pm / "docs/pm/ROLES.md").write_text("\n".join(table), encoding="utf-8")
        (self.pm / ".agentdesk/runtime").mkdir(parents=True)
        self.tasks = [
            dict(task_id=f"TC-{i:03d}", revision=1, attempt=1, state="in_progress",
                 current_dispatch=dict(dispatch_id=f"DSP-{role}", role_id=role))
            for i, role in enumerate(("FE", "BE"), 1)
        ]
        self.dispatches = {
            f"DSP-{role}": dict(
                dispatch_id=f"DSP-{role}", message_id=f"MSG-{role}", role_id=role,
                status="acknowledged", provider_receipt=f"test-send-{role}",
                source_thread_id=self.ids["PM"], destination_thread_id=self.ids[role],
                sent_at=NOW, acknowledged_at=NOW,
            ) for role in ("FE", "BE")
        }
        self.callbacks = {}

    def git(self, root, *args):
        return subprocess.check_output(
            ["git", "-C", str(root), "-c", "user.name=Test", "-c",
             "user.email=test@example.invalid", *args], text=True, env=self.env
        ).strip()

    def check(self, *selected, error=None):
        for relative_path, data in (
            ("docs/pm/state/tasks.yaml", dict(schema_version="agentdesk.tasks/v2", tasks=self.tasks)),
            (".agentdesk/runtime/routes.yaml", dict(schema_version="agentdesk.routes/v2", routes=self.routes)),
            (".agentdesk/runtime/transport-receipts.yaml", dict(
                schema_version="agentdesk.transport-receipts/v1",
                dispatch_receipts=self.dispatches, callback_receipts=self.callbacks,
            )),
        ):
            (self.pm / relative_path).write_text(json.dumps(data), encoding="utf-8")
        args = [item for role in selected for item in ("--role-id", role)]
        result = subprocess.run(
            [sys.executable, "-IB", str(SCRIPT), "--project", str(self.pm),
             "--check-active", *args],
            text=True, capture_output=True, env=self.env,
        )
        self.assertEqual(result.returncode, int(error is not None), result.stdout + result.stderr)
        if error is not None:
            self.assertIn(error, result.stdout)
        return result.stdout

    def commit_delivery(self, dispatch="DSP-FE"):
        path = self.fe / REPORT
        path.parent.mkdir(parents=True)
        path.write_text(
            f"---\ndispatch_id: {dispatch}\ncallback_id: 'CB-FE'\n---\n",
            encoding="utf-8",
        )
        self.git(self.fe, "add", "--", REPORT)
        self.git(self.fe, "commit", "-qm", "Worker delivery")
        self.tasks[0].update(
            state="review_ready", report_path=REPORT,
            report_commit=self.git(self.fe, "rev-parse", "HEAD"),
        )
        self.callbacks["CB-FE"] = dict(
            callback_id="CB-FE", dispatch_id="DSP-FE", status="received",
            source_role_id="FE", destination_role_id="PM",
            source_thread_id=self.ids["FE"], destination_thread_id=self.ids["PM"],
            received_at=NOW, provider_receipt="test-callback",
        )

    def test_role_filter_scopes_routes_and_active_tasks_together(self):
        for role in ("FE", "BE"):
            output = self.check(role)
            self.assertIn("CHECKED 1 active", output)
        self.assertIn("CHECKED 2 active", self.check("FE", "BE"))
        self.assertIn("CHECKED 2 active", self.check())

    def test_scoped_check_never_hides_selected_route_failure(self):
        self.routes["BE"]["status"] = "stale"
        self.check("FE")
        self.check("BE", error="route[BE].status")
        self.check(error="route[BE].status")
        self.routes["PM"]["status"] = "stale"
        self.check("FE", error="route[PM].status")

    def test_missing_peer_receipt_still_blocks_global_check(self):
        del self.dispatches["DSP-BE"]
        self.check("FE")
        self.check("BE", error="no transport receipt for dispatch DSP-BE")
        self.check(error="no transport receipt for dispatch DSP-BE")

    def test_ack_is_required_and_dispatch_receipt_is_keyed_by_dispatch(self):
        self.dispatches["MSG-FE"] = self.dispatches.pop("DSP-FE")
        self.check("FE", error="no transport receipt for dispatch DSP-FE")
        receipt = self.dispatches["DSP-FE"] = self.dispatches.pop("MSG-FE")
        receipt.update(status="sent", acknowledged_at=None)
        self.check("FE", error="requires an acknowledged dispatch receipt")
        self.tasks[0]["state"] = "dispatched"
        self.check("FE")
        receipt.update(acknowledged_at=NOW)
        self.check("FE", error="sent receipt cannot claim")

    def test_missing_or_stale_pm_copy_does_not_change_report_identity(self):
        self.commit_delivery()
        self.assertFalse((self.pm / REPORT).exists())
        self.check("FE")
        (self.pm / REPORT).parent.mkdir()
        (self.pm / REPORT).write_text("---\ncallback_id: stale\n---\n", encoding="utf-8")
        self.check()
        del self.callbacks["CB-FE"]
        self.check(error="requires received callback receipt CB-FE")

    def test_report_commit_is_required_even_with_a_local_copy(self):
        self.commit_delivery()
        (self.pm / REPORT).parent.mkdir()
        (self.pm / REPORT).write_bytes((self.fe / REPORT).read_bytes())
        for commit in ("HEAD", None, "0" * 40, self.git(self.pm, "rev-parse", "HEAD")):
            with self.subTest(commit=commit):
                self.tasks[0]["report_commit"] = commit
                self.check(error="report_commit")

    def test_failed_callback_does_not_emit_success(self):
        self.commit_delivery()
        self.callbacks["CB-FE"]["provider_receipt"] = None
        output = self.check("FE", error="callback receipt must include provider_receipt")
        self.assertNotIn("PASS  tasks[0]", output)

    def test_callback_cannot_substitute_a_previous_dispatch(self):
        self.commit_delivery(dispatch="DSP-OLD")
        self.check("FE", error="another dispatch")


if __name__ == "__main__":
    unittest.main()
