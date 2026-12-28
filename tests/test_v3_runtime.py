from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "agentdesk" / "scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    import v3_runtime as rt
finally:
    sys.path.pop(0)


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.temp = Path(sandbox.name).resolve()
        self.pm, self.worker = self.temp / "pm", self.temp / "研发 工作区"
        self.pm.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        self.project = uuid.uuid4().hex
        self.runtime = self.pm / ".git" / "agentdesk-v3" / self.project
        self.file = self.runtime / "runtime.json"
        self.git("init", "-q")
        self.git("commit", "--allow-empty", "-qm", "seed")
        self.git("worktree", "add", "-q", "--detach", str(self.worker))

    def git(self, *args):
        subprocess.run(
            ["git", "-C", str(self.pm), "-c", "user.name=Fixture",
             "-c", "user.email=fixture@example.com", "-c", "commit.gpgSign=false",
             "-c", "core.hooksPath=" + os.devnull, *args],
            check=True, stdin=subprocess.DEVNULL,
            env=self.env,
        )

    def test_no_read_side_effects_and_linked_share_one_lock_and_state(self):
        self.assertEqual({}, rt.read(self.worker, self.project))
        self.assertFalse(self.runtime.parent.exists())
        with rt.lock(self.pm, self.project):
            with self.assertRaisesRegex(ValueError, "busy"):
                with rt.lock(self.worker, self.project):
                    self.fail("lock must also exclude linked writers")
            rt.write(self.pm, self.project, {"进度": 1})
        with rt.lock(self.worker, self.project):
            self.assertEqual({"进度": 1}, rt.read(self.worker, self.project))
            rt.write(self.worker, self.project, {"进度": 2})
        self.assertEqual({"进度": 2}, rt.read(self.pm, self.project))
        self.assertEqual({}, rt.read(self.pm, uuid.uuid4().hex))
        self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)
        for tree in self.pm, self.worker:
            self.assertEqual("", rt.git(tree, "status", "--porcelain"))

    def test_invalid_data_does_not_replace_existing_record(self):
        rt.write(self.pm, self.project, {"version": 1})
        for invalid in ([], {"bad": float("nan")}, {"bad": set()}):
            with self.assertRaises(ValueError):
                rt.write(self.worker, self.project, invalid)
            self.assertEqual({"version": 1}, json.loads(self.file.read_bytes()))
        self.assertEqual([self.file], list(self.runtime.iterdir()))
        for broken in ("[]", "{", '{"a":0,"a":1}'):
            self.file.write_text(broken)
            with self.assertRaises(ValueError):
                rt.read(self.pm, self.project)

    def test_invalid_storage(self):
        for project in ("", self.project + "/..", "z" * 32, None):
            with self.assertRaises(ValueError):
                rt.write(self.pm, project, {})
        self.runtime.parent.symlink_to(self.temp, target_is_directory=True)
        with self.assertRaises(ValueError):
            rt.write(self.worker, self.project, {})
        self.assertFalse((self.temp / self.project).exists())
        self.runtime.parent.unlink()
        self.runtime.mkdir(parents=True)
        target = self.temp / "unrelated"
        target.write_text("{}")
        (self.runtime / "session.lock").symlink_to(target)
        with self.assertRaises(ValueError):
            with rt.lock(self.pm, self.project):
                self.fail("refuse symlinked lock")
        for kind in ("symlink", "hardlink", "fifo"):
            if kind == "symlink":
                self.file.symlink_to(target)
            elif kind == "hardlink":
                os.link(target, self.file)
            else:
                os.mkfifo(self.file)
            with self.assertRaises(ValueError):
                rt.read(self.worker, self.project)
            with self.assertRaises(ValueError):
                rt.write(self.worker, self.project, {"x": 1})
            self.file.unlink()
            self.assertEqual("{}", target.read_text())

    def test_route_uniqueness_and_real_worktree_topology(self):
        data = {}
        pm_id, dev_id = str(uuid.uuid4()), str(uuid.uuid4())
        with self.assertRaises(ValueError):
            rt.route(data, "PM")
        with self.assertRaises(ValueError):
            rt.bind(self.pm, data, "BE", "01 . 开发", dev_id, "local", self.worker)
        rt.bind(self.pm, data, "PM", "00 . 项目经理", pm_id, "local", self.pm)
        rt.bind(self.pm, data, "BE", "01 . 开发", dev_id, "local", self.worker)
        self.assertEqual(rt.route(data, "BE"), {
            "thread": dev_id, "cwd": str(self.worker), "host": "local", "title": "01 . 开发",
        })
        saved = json.dumps(data)
        other = self.temp / "other"
        self.git("init", "-q", str(other))
        link = self.temp / "alias"
        link.symlink_to(self.worker, target_is_directory=True)
        for role, thread, host, path in (
            ("PM", pm_id, "local", self.worker),
            ("BE", pm_id, "local", self.worker),
            ("QA", str(uuid.uuid4()), "local", self.worker),
            ("BE", dev_id, "other", self.worker),
            ("BE", dev_id, "local", self.pm),
            ("BE", dev_id, "local", other),
            ("BE", dev_id, "local", link),
            ("BE", dev_id, "local", "."),
            ("BE", "temporary-client-id", "local", self.worker),
        ):
            with self.subTest(role=role, host=host, path=path), self.assertRaises(ValueError):
                rt.bind(self.pm, data, role, "02 . QA", thread, host, path)
            self.assertEqual(saved, json.dumps(data))
