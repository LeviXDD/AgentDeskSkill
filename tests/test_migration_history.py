"""Additional dispatches must be explained by a frozen earlier returned attempt."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

import test_v3_flow as flow

sys.path.insert(0, str(flow.ROOT / "skills/agentdesk/scripts"))
try:
    import v3_migration_source as source
finally:
    sys.path.pop(0)

STATE = "docs/pm/state/tasks.yaml"
CARD = "docs/pm/tasks/TC-001-r1-feature.md"
REPORT = "docs/pm/reports/TC-001-r1-a1.md"
REVIEW = "docs/pm/acceptances/TC-001-r1-a1-review1.md"
OUT = "docs/pm/outbox/MSG-1.yaml"
RETURN = "docs/pm/events/EVT-3.yaml"
STAMP = "2026-01-01T00:00:00Z"
MODEL = dict(required_model_tier="advanced", required_model_capabilities=["testing"],
             model_binding_id="fixture", selected_model_provider="fixture", selected_model_id="advanced",
             selected_model_tier="advanced", selected_deliberation_tier="deep",
             selected_model_capabilities=["testing"], model_degradation_approval_id=None)


def save(root, msg):
    flow.git(root, "add", "-A")
    flow.git(root, "commit", "-qm", msg)
    return flow.git(root, "rev-parse", "HEAD")


def write(root, name, **data):
    path = root / name
    path.parent.mkdir(exist_ok=True, parents=True)
    if name.endswith(".md"):
        content = "---\n" + "".join(f"{k}: {json.dumps(v)}\n" for k, v in data.items()) + "---\n"
    else:
        content = json.dumps(data) + "\n"
    path.write_text(content)
    return content


def fixture(main, same_spec=False):
    flow.repository(main)
    base = flow.git(main, "rev-parse", "HEAD")
    worker = main.parent / "worker"
    flow.git(main, "worktree", "add", "-qb", "worker", str(worker), base)
    shared = dict(task_id="TC-001", revision=1, role_id="FE", base_commit=base)
    write(main, CARD, **shared, schema_version="agentdesk.task-card/v2")
    card_sha = save(main, "freeze task")
    ledger = dict(schema_version="agentdesk.tasks/v2", project_id="fixture", adoption_level="standard")
    old = dict(task_id="TC-001", revision=1, attempt=1)
    row = dict(old, task_card_path=CARD, task_card_commit=card_sha, state="dispatched",
               current_dispatch=dict(dispatch_id="D1", role_id="FE", base_commit=base, branch="worker",
                                     model_selection=MODEL), report_path=REPORT)
    write(main, STATE, **ledger, tasks=[dict(row, attempt=0, state="ready", current_dispatch=None)])
    save(main, "ready")
    envelope = dict(old, dispatch_id="D1")
    raw = write(main, OUT, **envelope, schema_version="agentdesk.outbox-message/v2", message_id="MSG-1",
                event_id="EVT-1", message_type="task.dispatch", destination_role_id="FE", created_at=STAMP,
                dedupe_key="TC-001/r1/a1/D1/task.dispatch", model_selection=MODEL,
                payload=dict(task_path=CARD, task_card_commit=card_sha, base_commit=base,
                             branch="worker", report_path=REPORT))
    event = dict(envelope, schema_version="agentdesk.state-event/v2", lease_epoch=1, occurred_at=STAMP)
    write(main, "docs/pm/events/EVT-1.yaml", **event, event_id="EVT-1", actor_role_id="PM",
          from_state="ready", to_state="dispatched", event_type="TASK_DISPATCHED",
          payload_digest="sha256:" + hashlib.sha256(raw.encode()).hexdigest())
    write(main, STATE, **ledger, tasks=[row])
    save(main, "dispatch")

    (worker / "feature").write_text("fixture")
    implementation = save(worker, "implementation on retained worker branch")
    delivery = dict(shared, attempt=1, implementation_commit=implementation)
    text = write(worker, REPORT, **delivery, schema_version="agentdesk.delivery-report/v2",
                 dispatch_id="D1", callback_id="C1", report_path=REPORT, report_commit=None,
                 delivery_status="completed", branch="worker", executor_model=MODEL)
    report_sha = save(worker, "report")
    (main / REPORT).parent.mkdir()
    (main / REPORT).write_text(text)
    event.update(source_message_id="C1")
    write(main, "docs/pm/events/EVT-2.yaml", **event, event_id="EVT-2", actor_role_id="FE",
          event_type="DELIVERY_SUBMITTED", from_state="in_progress", to_state="review_ready")
    row.update(implementation_commit=implementation, report_commit=report_sha,
               state="review_ready", delivery_state="submitted")
    write(main, STATE, **ledger, tasks=[row])
    save(main, "record immutable copy of original report")
    write(main, RETURN, **event, event_id="EVT-3", actor_role_id="PM", event_type="DELIVERY_RETURNED",
          from_state="review_ready", to_state="returned")
    write(main, REVIEW, **delivery, schema_version="agentdesk.acceptance/v2", reviewer_role_id="PM",
          reviewed_dispatch_id="D1", report_commit=report_sha, accepted_commit=None, decision="returned")
    row.update(acceptance_path=REVIEW, state="returned", delivery_state="rejected",
               current_dispatch=None, accepted_commit=None, integrated_commit=None)
    write(main, STATE, **ledger, tasks=[row])
    save(main, "review returned")

    new = dict(old, attempt=2) if same_spec else dict(old, revision=2)
    rel = "docs/pm/reports/TC-001-r{revision}-a{attempt}.md".format(**new)
    write(main, rel, **new, role_id="FE", dispatch_id="D2", callback_id="C2")
    write(main, "docs/pm/outbox/MSG-2.yaml", **new, schema_version="agentdesk.outbox-message/v2",
          message_id="MSG-2", message_type="task.dispatch", dispatch_id="D2", destination_role_id="FE")
    new.update(state="integrated", report_commit=save(main, "new revision"), report_path=rel)
    write(main, STATE, **ledger, tasks=[new])
    save(main, "current ledger points to latest round only")


class HistoricalTransport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.base = Path(temp.name).resolve() / "main"
        fixture(cls.base)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.runtime = Path(temp.name).resolve()
        self.main = self.runtime / "copy"
        flow.git(self.runtime, "clone", "-q", "--no-local", str(self.base), str(self.main))
        # A clone does not inherit the source repository's local author identity.
        flow.git(self.main, "config", "--local", "user.name", "Local Test")
        flow.git(self.main, "config", "--local", "user.email", "test@example.invalid")
        self.ledger = json.loads((self.main / STATE).read_text())
        self.receipt = self.runtime / "transport-receipts.yaml"
        sent, callback = {}, {}
        for n in ("1", "2"):
            d, c = "D" + n, "C" + n
            sent[d] = dict(dispatch_id=d, message_id="MSG-" + n, role_id="FE", source_thread_id="pm",
                           destination_thread_id="fe", status="acknowledged", acknowledged_at=STAMP,
                           provider_receipt="receipt-" + d, sent_at=STAMP)
            callback[c] = dict(callback_id=c, dispatch_id=d, source_role_id="FE", destination_role_id="PM",
                               source_thread_id="fe", destination_thread_id="pm", status="received",
                               provider_receipt="receipt-" + c, received_at=STAMP)
        self.receipt.write_text(json.dumps(dict(schema_version="agentdesk.transport-receipts/v1",
                                                dispatch_receipts=sent, callback_receipts=callback)))

    def check(self):
        counts = {}
        warnings = source._transport(self.main, source.commit(self.main), self.ledger, self.runtime, counts)
        return counts, warnings

    def test_branch_report_and_current_round_are_distinct(self):
        before = self.receipt.read_bytes()
        self.assertEqual((dict(dispatches=2, returned_history=1, receipt_pairs=2), []), self.check())
        self.assertEqual(before, self.receipt.read_bytes())
        self.assertEqual("", flow.git(self.main, "status", "--porcelain"))
        self.assertEqual(self.ledger, json.loads((self.main / STATE).read_text()))

    def test_new_attempt_of_same_revision(self):
        self.main = self.runtime / "retry"
        fixture(self.main, same_spec=True)
        self.ledger = json.loads((self.main / STATE).read_text())
        self.assertEqual((dict(dispatches=2, returned_history=1, receipt_pairs=2), []), self.check())

    def test_copy_without_retained_branch_is_insufficient(self):
        self.main = self.runtime / "partial"
        flow.git(self.runtime, "clone", "-q", "--no-local", "--single-branch", str(self.base), str(self.main))
        with self.assertRaises(ValueError):
            self.check()

    def test_unreachable_report_object_is_not_a_recovery_point(self):
        ref = "refs/remotes/origin/worker"
        old = flow.git(self.main, "rev-parse", ref)
        flow.git(self.main, "update-ref", "-d", ref, old)
        self.assertTrue(flow.git(self.main, "show", old + ":" + REPORT))
        with self.assertRaisesRegex(ValueError, "可恢复"):
            self.check()

    def test_orphan_and_same_or_future_round_fail(self):
        current = self.ledger["tasks"][0]
        for change in (dict(revision=1), dict(task_id="TC-002")):
            self.ledger["tasks"] = [dict(current, **change)]
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check()

    def test_missing_pair_is_not_reconstructed_from_git(self):
        self.receipt.unlink()
        with self.assertRaisesRegex(ValueError, "回执"):
            self.check()
        self.ledger["adoption_level"] = "lite"
        counts, warnings = self.check()
        self.assertEqual(counts["receipt_pairs"], 0)
        self.assertIn("未验证", warnings[0])

    def test_damaged_receipts_cannot_be_promoted(self):
        original = self.receipt.read_text()
        for group, key, field in [("dispatch_receipts", "D1", "provider_receipt"),
                                   ("callback_receipts", "C1", "source_thread_id")]:
            record = json.loads(original)
            record[group][key][field] = ""
            self.receipt.write_text(json.dumps(record))
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "回执"):
                self.check()

    def test_rewrite_even_when_reverted_is_ambiguous(self):
        path = self.main / REVIEW
        path.write_text(path.read_text().replace("returned", "accepted"))
        save(self.main, "rewrite old decision")
        with self.assertRaises(ValueError):
            self.check()
        flow.git(self.main, "revert", "--no-edit", "HEAD")
        with self.assertRaises(ValueError):
            self.check()

    def test_report_copy_must_equal_branch_blob(self):
        with (self.main / REPORT).open("a") as stream:
            stream.write("changed")
        save(self.main, "tamper with cherry-picked report")
        with self.assertRaises(ValueError):
            self.check()

    def test_duplicate_or_conflicting_decision_fails(self):
        data = json.loads((self.main / RETURN).read_text())
        write(self.main, "docs/pm/events/EVT-4.yaml", **dict(data, event_id="EVT-4"))
        save(self.main, "duplicate historical event")
        with self.assertRaisesRegex(ValueError, "重复"):
            self.check()
        write(self.main, "docs/pm/events/EVT-4.yaml",
              **dict(data, event_id="EVT-4", event_type="DELIVERY_ACCEPTED"))
        save(self.main, "conflicting historical event")
        with self.assertRaisesRegex(ValueError, "冲突"):
            self.check()

    def test_removed_outbox_and_receipts_cannot_hide_an_older_attempt(self):
        (self.main / OUT).unlink()
        save(self.main, "remove the old outbox")
        self.receipt.unlink()
        with self.assertRaisesRegex(ValueError, "未匹配"):
            self.check()
