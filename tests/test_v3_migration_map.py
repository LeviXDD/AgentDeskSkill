"""Behavioral tests for deterministic V2 to V3 projection, including negative gates."""
from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "agentdesk" / "scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    from v3_migration_map import convert, parse_card
    from v3_tasks import prepare
finally:
    sys.path.pop(0)


ROLES = {"PM": "00 . PM", "FE": "01 . 前端", "BE": "02 . 后端"}
SHA = "a" * 40


def row(n, state="ready"):
    key = f"TC-{n:03d}"
    out = dict(task_id=key, revision=2, state=state, task_card_commit=SHA,
               task_card_path=f"docs/pm/tasks/{key}-r2-edit.md", current_dispatch=None,
               integration_state="pending", delivery_state="none")
    if state == "integrated":
        out.update(accepted_commit="b"*40, integrated_commit=SHA, integration_state="integrated",
                   delivery_state="accepted")
    if state == "blocked":
        out.update(blocked_attempt_valid=False, blocked_reason="需确认", blocked_owner="FE",
                   unblock_condition="需求确认", resume_state="draft")
    if state == "returned":
        out.update(delivery_state="rejected")
    return out


def card(n, **extra):
    data = dict(task_id=f"TC-{n:03d}", schema_version="agentdesk.task-card/v2", role_id="FE",
                revision=2, risk="L1", type="implementation", priority="P0",
                allowed_paths=["web/**"], blocked_paths=["web/config/**", "docs/pm/**"],
                goal="更新", accept=["筛选正确"], required_checks=["ui"], depends_on=[],
                conflict_surfaces={}, owner_approval={"gate": "none"})
    data.update(extra)
    return data


def project(*rows):
    return dict(schema_version="agentdesk.tasks/v2", tasks=list(rows))


class MigrationMapTests(unittest.TestCase):
    def single(self, state="ready", changes=None, **extra):
        return convert(project(row(1, state)), {"TC-001": card(1, **extra)}, ROLES,
                       {"TC-001": changes} if changes is not None else None)[0]["T001"]

    def test_preserves_history_holds_dependencies_and_no_approval_transfer(self):
        ledger = project(row(1, "integrated"), row(2, "draft"), row(3), row(4, "blocked"),
                         row(5, "returned"), row(6, "cancelled"), row(7, "superseded"))
        cards = {f"TC-{n:03d}": card(n) for n in (2, 3, 4, 5)}
        cards["TC-002"]["depends_on"] = [{"task_id": "TC-003", "required_state": "integrated"}]
        cards["TC-003"]["depends_on"] = ["TC-001"]
        ledger["tasks"][2]["granted_approval_ids"] = ["old"]
        initial = copy.deepcopy((ledger, cards))
        tasks, index = convert(ledger, cards, ROLES)
        self.assertEqual((ledger, cards), initial)
        self.assertEqual((tasks, index), convert(ledger, cards, ROLES))
        self.assertEqual(list(tasks), ["T001", "T002", "T003", "T004"])
        self.assertEqual(len(index), 7)
        self.assertTrue(all(index[k]["target"] is None for k in ("TC-001", "TC-006", "TC-007")))
        self.assertEqual(index["TC-003"]["satisfied_by_v2"], ["TC-001"])
        self.assertEqual(index["TC-003"]["target"], "T001")
        self.assertEqual(tasks["T002"]["spec"]["depends"], ["T001"])
        self.assertEqual(tasks["T003"]["hold"], dict(owner="FE", reason="需确认", until="需求确认"))
        for key in tasks:
            self.assertEqual(tasks[key]["runs"], [])
            self.assertNotIn("granted_approval_ids", tasks[key])
            if key != "T001":
                self.assertIn("hold", tasks[key])
        self.assertNotIn("hold", tasks["T001"])
        for key in ("T003", "T004"):
            with self.assertRaises(ValueError):
                prepare(None, SHA, tasks[key], tasks, {}, ROLES)

    def test_paths_risk_checks_model_and_read_only(self):
        spec = self.single(risk="L2", type="qa", min_model_tier="expert",
                           required_model_capabilities=["vision"],
                           required_checks=[{"check_id": "unit", "required": True},
                                            {"check_id": "optional", "required": False}],
                           conflict_surfaces={"contracts": ["list"]})["spec"]
        self.assertEqual(spec["paths"], ["web/"])
        self.assertEqual(spec["blocked"], ["web/config/"])
        self.assertEqual(spec["surfaces"], ["list"])
        self.assertEqual(spec["kind"], "qa")
        self.assertEqual(spec["risk"], "elevated")
        self.assertEqual(spec["model_policy"]["required_model_capabilities"], ["vision"])
        self.assertEqual(spec["checks"], ["unit"])
        for c in ({"risk": "L4"}, {"risk": "L3"}, {"owner_approval": {"gate": "before_acceptance"}}):
            task = self.single(**c)
            self.assertIn("hold", task)
            self.assertEqual(task["spec"]["risk"], "owner")

    def test_mixed_template_lists_and_markdown(self):
        text = """---
schema_version: agentdesk.task-card/v2
task_id: TC-001
revision: 2
role_id: FE
type: implementation
risk: L1
depends_on: []
allowed_paths:
  - web/**
blocked_paths: ["docs/pm/**"]
conflict_surfaces:
  paths: []
  symbols: [List, Filter]
  contracts:
    - service-v1
required_checks:
  - check_id: web.test
    required: true
  - check_id: ui
    required: true
owner_approval:
  gate: none
  required_capabilities: []
---
# TC-001
## 目标
测试
## 验收标准
- [ ] A
- [ ] B
## 交付
旧协议
"""
        cards = {"TC-001": text}
        spec = convert(project(row(1)), cards, ROLES)[0]["T001"]["spec"]
        self.assertEqual(spec["accept"], ["A", "B"])
        self.assertEqual(spec["checks"], ["web.test", "ui"])
        self.assertEqual(spec["surfaces"], ["Filter", "List", "service-v1"])
        self.assertEqual(spec["goal"], "测试")
        for broken in ("risk: L2", "depends_on: []", 'owner_approval: {"a":1,"a":2}', "invalid line"):
            with self.assertRaises(ValueError):
                parse_card(text.replace("risk: L1", "risk: L1\n" + broken))

    def test_rejects_active_blocked_unfinished_and_unknown(self):
        for state in ("accepted", "dispatched", "in_progress", "review_ready", "invalid"):
            with self.subTest(state=state), self.assertRaises(ValueError):
                self.single(state)
        for changes in ({"blocked_attempt_valid": True}, {"blocked_attempt_valid": None},
                        {"current_dispatch": {}}, {"resume_state": "review_ready"},
                        {"integration_state": "failed"}, {"blocked_owner": ""}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                convert(project(dict(row(1, "blocked"), **changes)), {"TC-001": card(1)}, ROLES)

    def test_rejects_lost_or_cyclic_dependencies(self):
        for dep in ("TC-002", "TC-008", "TC-001", {"task_id": "TC-003", "required_state": "accepted",
                                                 "required_commit": SHA}):
            with self.subTest(dep=dep), self.assertRaises(ValueError):
                convert(project(row(1), row(2, "cancelled"), row(3, "integrated")),
                        {"TC-001": card(1, depends_on=[dep])}, ROLES)
        with self.assertRaises(ValueError):
            convert(project(row(1), row(2)), {"TC-001": card(1, depends_on=["TC-002"]),
                                            "TC-002": card(2, depends_on=["TC-001"])}, ROLES)

    def test_missing_authority_and_scope_are_not_silently_discarded(self):
        self.assertIn("hold", self.single(owner_approval={}))
        self.assertIn("原范围约束 不改接口", self.single(scope="不改接口")["spec"]["accept"])
        with self.assertRaises(ValueError):
            self.single(goal="<一个具体结果。>")
        with self.assertRaises(ValueError):
            self.single(owner_approval={"gate": "invalid"})

    def test_rejects_silent_replacement_or_unsafe_fields(self):
        for key, value in (("role_id", "PM"), ("allowed_paths", ["web/*"]), ("revision", 1),
                           ("blocked_paths", ["../"]), ("accept", ["session_id=secret"]),
                           ("required_checks", ["python3 run.py"]), ("risk", "unknown")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.single(**{key: value})
        for changes in ({"paths": ["other/"]}, {"risk": "L0"}, {"checks": ["skip"]}, {"role": "PM"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.single(changes=changes)
        task = self.single(state="draft", role_id="OLD", goal=None, changes={"role": "BE", "goal": "new"})
        self.assertIn("hold", task)
        self.assertEqual(task["spec"]["role"], "BE")
        self.assertEqual(task["spec"]["goal"], "new")


if __name__ == "__main__":
    unittest.main()
