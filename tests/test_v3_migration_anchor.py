"""A verified empty PM launcher never becomes the Git control tree."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
import uuid

import test_v3_flow as flow

sys.path.insert(0, str(flow.ROOT / "skills/agentdesk/scripts"))
try:
    from migrate_v2_v3 import live
    from v3_migration_source import legacy_parent
finally:
    sys.path.pop(0)


class Anchor(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.root = Path(box.name).resolve() / "control"
        self.launch = self.root.parent / "empty"
        flow.repository(self.root)
        self.launch.mkdir()
        flow.git(self.launch, "init", "-q", "-b", "main")
        self.role = {"PM": "PM . 项目经理"}
        self.session = str(uuid.uuid4())
        self.meta = {"PM": dict(id=self.session, title=self.role["PM"], hostId="local", cwd=str(self.launch))}
        self.roots = list(map(str, (self.launch, self.root)))

    def check(self):
        return live(self.root, self.role, self.meta, self.meta, self.session, self.roots)

    def test_empty_host_launch_is_never_a_writer(self):
        def snapshot():
            return {p: p.read_bytes() for p in self.launch.rglob("*") if p.is_file()}
        before = snapshot()
        data, heads = self.check()
        self.assertEqual(heads, {"PM": flow.git(self.root, "rev-parse", "HEAD")})
        self.assertEqual(data["routes"]["PM"]["cwd"], str(self.root))
        self.assertEqual(data["routes"]["PM"]["host_cwd"], str(self.launch))
        self.assertEqual(before, snapshot())
        (self.launch / "untracked").write_text("do not touch")
        with self.assertRaises(ValueError):
            self.check()
        flow.repository(self.launch)
        (self.launch / "untracked").unlink()
        with self.assertRaises(ValueError):
            self.check()

    def test_no_implicit_cross_repo_or_identity_changes(self):
        for roots in [None, [], self.roots[:1], self.roots * 2, [str(self.root), "/wrong"]]:
            with self.subTest(n=len(roots or [])), self.assertRaises(ValueError):
                live(self.root, self.role, self.meta, self.meta, self.session, roots)
        for old in [{}, {"PM": dict(self.meta["PM"], id=str(uuid.uuid4()))},
                    {"PM": dict(self.meta["PM"], hostId="other")}]:
            with self.assertRaises(ValueError):
                live(self.root, self.role, self.meta, old, self.session, self.roots)
        with self.assertRaises(ValueError):
            live(self.root, self.role, self.meta, self.meta, str(uuid.uuid4()), self.roots)

    def test_only_empty_codex_turn_checkpoints(self):
        ref = "refs/codex/turn-diffs/checkpoints/" + "a"*64 + "/" + "b"*64 + "/1234567890123/" + self.session
        empty = flow.git(self.launch, "write-tree")
        flow.git(self.launch, "update-ref", ref, empty)
        self.check()
        self.assertEqual(flow.git(self.launch, "rev-parse", ref), empty)
        other = ref + "-extra"
        flow.git(self.launch, "update-ref", other, empty)
        with self.assertRaises(ValueError):
            self.check()
        flow.git(self.launch, "update-ref", "-d", other, empty)
        path = self.launch / "file"
        path.write_text("fixture")
        flow.git(self.launch, "add", "file")
        content = flow.git(self.launch, "write-tree")
        flow.git(self.launch, "rm", "--cached", "-q", "file")
        path.unlink()
        flow.git(self.launch, "update-ref", ref, content, empty)
        with self.assertRaises(ValueError):
            self.check()

    def test_worker_cannot_use_a_separate_repository(self):
        worker = self.launch.parent / "worker"
        flow.repository(worker)
        self.role["FE"] = "01 . 工程师"
        self.meta["FE"] = dict(id=str(uuid.uuid4()), title=self.role["FE"], hostId="local", cwd=str(worker))
        with self.assertRaises(ValueError):
            self.check()

    def test_detect_first_pin_and_reject_ledger_rewrite(self):
        def save():
            flow.git(self.root, "add", "-A")
            flow.git(self.root, "commit", "-qm", "snapshot")
            return flow.git(self.root, "rev-parse", "HEAD")
        state = self.root / "docs/pm/state/tasks.yaml"
        lock = self.root / "docs/pm/AGENTDESK.lock.json"
        state.parent.mkdir(parents=True)
        state.write_text(json.dumps({"tasks": []}))
        first = save()
        lock.write_text("{}")
        self.assertEqual(legacy_parent(self.root, save()), first)
        (self.root / "unrelated").write_text("normal work")
        self.assertEqual(legacy_parent(self.root, save()), first)
        lock.unlink()
        save()
        lock.write_text("{}")
        with self.assertRaisesRegex(ValueError, "曾有版本锁"):
            legacy_parent(self.root, save())

    def test_mixed_pin_hidden_by_later_commit(self):
        state = self.root / "docs/pm/state/tasks.yaml"
        state.parent.mkdir(parents=True)
        state.write_text("{}")
        for file in ("initial", "mixed", "after"):
            (self.root / file).write_text(file)
            if file == "mixed":
                (self.root / "docs/pm/AGENTDESK.lock.json").write_text("{}")
            flow.git(self.root, "add", "-A")
            flow.git(self.root, "commit", "-qm", file)
        with self.assertRaisesRegex(ValueError, "其他变更"):
            legacy_parent(self.root, flow.git(self.root, "rev-parse", "HEAD"))
