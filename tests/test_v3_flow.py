"""Exercise the sealed V3 Skill on real Git worktrees, with simulated host metadata."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid


ROOT = Path(__file__).resolve().parents[1]
ROLES = {"PM": "00 . 项目经理", "FE": "01 . 前端", "BE": "02 . 后端"}
PATHS = {"FE": "web/", "BE": "server/"}


def run(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
    return subprocess.run(args, cwd=root, env=env, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=60)


def git(root, *args):
    result = run(root, "git", *args)
    if result.returncode:
        raise AssertionError(f"git {args}: {result.stderr}")
    return result.stdout.strip()


def repository(root):
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.name", "Local Test")
    git(root, "config", "user.email", "test@example.invalid")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "initial", "--allow-empty")


def writable(release):
    if release.exists():
        release.chmod(0o700)
        for entry in release.rglob("*"):
            if entry.is_dir() and not entry.is_symlink():
                entry.chmod(0o700)


class SkillFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        box = tempfile.TemporaryDirectory(prefix="agentdesk-v3-test-")
        cls.addClassCleanup(box.cleanup)
        cls.root = Path(box.name).resolve()
        source = cls.root / "source"
        skill = source / "skills" / "agentdesk"
        shutil.copytree(ROOT / "skills" / "agentdesk", skill,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
        repository(source)
        release = cls.root / "sealed"
        cls.addClassCleanup(writable, release)
        result = run(source, sys.executable, "-IB", ROOT / "tools/build_skill_release.py",
                     "--source", skill, "--destination", release, "--release-id", "v3-local-test")
        if result.returncode:
            raise AssertionError(result.stderr + result.stdout)
        cls.script = release / "skills/agentdesk/scripts/v3.py"
        if not cls.script.is_file() or cls.script.stat().st_mode & 0o222:
            raise AssertionError("missing or writable V3 entrypoint")

    def setUp(self):
        box = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(box.cleanup)
        self.home = Path(box.name)
        self.pm = self.home / "项目 主工作树"
        self.trees = {"PM": self.pm}
        self.sessions = {role: str(uuid.uuid4()) for role in ROLES}
        repository(self.pm)
        self.command("init", "--apply", data={"goal": "分类功能", "roles": ROLES})
        self.bind("PM")

    def command(self, *args, role="PM", data=None, reject=False):
        cli = [sys.executable, "-IB", self.script, *args]
        if args[0] != "init":
            cli += ["--session", self.sessions[role]]
        if data is not None:
            cli += ["--data", json.dumps(data, ensure_ascii=False)]
        result = run(self.trees[role], *cli)
        self.assertEqual(result.returncode, 1 if reject else 0,
                         f"{role} {args}\n{result.stdout}\n{result.stderr}")
        if reject:
            self.assertNotIn("Traceback", result.stderr)
            return
        self.assertEqual(len(result.stdout.strip().splitlines()), 1, result.stdout)
        obj = json.loads(result.stdout)
        self.assertIsInstance(obj, dict)
        return obj

    def bind(self, role):
        self.command("bind", role, data={
            "id": self.sessions[role], "title": ROLES[role], "hostId": "local",
            "cwd": str(self.trees[role]),
        })

    def assign(self, role, key=None):
        if key is None:
            row = self.command("task", data={
                "goal": f"{role} 实现分类", "role": role, "paths": [PATHS[role]],
                "accept": ["可运行"], "checks": ["unit"],
            })
            key = row["id"]
        info = self.command("dispatch", key)
        ticket = info["ticket"]
        branch = f"{role.lower()}-{key.lower()}-{info['base'][:10]}"
        self.trees[role] = self.home / branch
        git(self.pm, "worktree", "add", "-q", "-b", branch, self.trees[role], info["base"])
        self.bind(role)
        offer = self.command("offer", key, "--ticket", ticket)
        self.assertIn(ticket, offer["message"])
        result = self.command("sent", key, "--ticket", ticket, data={
            "destination": self.sessions[role], "receipt": "simulated-send",
        })
        self.assertFalse(result["ack"])
        start = self.command("start", key, "--ticket", ticket, role=role)
        self.assertFalse(start["duplicate"])
        return key, ticket

    def implement(self, role, path=None):
        tree = self.trees[role]
        dest = tree / (path or (PATHS[role] + "component.txt"))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("fixture\n", encoding="utf-8")
        git(tree, "add", "--", str(dest.relative_to(tree)))
        git(tree, "commit", "-qm", "implementation")
        return git(tree, "rev-parse", "HEAD")

    def deliver(self, role, key, ticket, *, reject=False):
        response = self.command("deliver", key, "--ticket", ticket, role=role, reject=reject,
                                data={"summary": "模拟交付", "evidence": ["可运行证据"],
                                      "checks": {"unit": "pass: 模拟验证"}, "risks": [], "model": "test"})
        if not reject:
            report = response["report"]
            self.assertEqual(report, git(self.trees[role], "rev-parse", "HEAD"))
            return report

    def states(self):
        return {t["id"]: t["state"] for t in self.command("status")["tasks"]}

    def test_parallel_pickup_requires_review_and_real_integration(self):
        key, ticket = self.assign("FE")
        self.assertEqual(key, "T001")
        backend, _ = self.assign("BE")
        self.assertEqual(backend, "T002")
        before = git(self.trees["FE"], "rev-parse", "HEAD")
        duplicate = self.command("start", key, "--ticket", ticket, role="FE")
        self.assertTrue(duplicate["duplicate"])
        self.assertEqual(git(self.trees["FE"], "rev-parse", "HEAD"), before)
        initial = self.states()
        self.assertEqual(set(initial), {key, backend})
        self.assertEqual(set(initial.values()), {"working"})
        implementation = self.implement("FE")
        report = self.deliver("FE", key, ticket)
        self.assertEqual(git(self.pm, "rev-parse", report + "^"), implementation)
        self.assertFalse((self.pm / ".agentdesk/deliveries/T001-a1.json").exists())
        old_pm = git(self.pm, "rev-parse", "HEAD")
        diagnostic = self.command("recover")
        row = next(t for t in diagnostic["tasks"] if t["id"] == key)
        self.assertEqual(row["candidates"], [report])
        self.assertEqual(git(self.pm, "rev-parse", "HEAD"), old_pm)
        self.assertEqual(self.states(), initial)
        collect = ("collect", key, "--ticket", ticket, "--report", report)
        self.assertEqual(self.command(*collect)["via"], "pickup")
        collected = git(self.pm, "rev-parse", "HEAD")
        self.assertTrue(self.command(*collect)["duplicate"])
        self.assertEqual(git(self.pm, "rev-parse", "HEAD"), collected)
        self.assertEqual(self.states(), {key: "review", backend: "working"})
        self.command("review", key, "--report", report, data={
            "decision": "accept", "reason": "按任务复核", "checks": {"unit": "pass: 复核"},
        })
        integrate = ("integrate", key, "--report", report)
        evidence = {"evidence": "模拟回归结果"}
        self.command(*integrate, data=evidence, reject=True)
        self.assertNotEqual(self.states()[key], "done")
        git(self.pm, "merge", "--no-ff", "-qm", "integrate only implementation", implementation)
        self.command(*integrate, data=evidence)
        self.assertEqual(self.states(), {key: "done", backend: initial[backend]})
        self.assertTrue((self.pm / "web/component.txt").exists())
        self.assertFalse((self.pm / ".agentdesk/deliveries/T001-a1.json").exists())
        public = git(self.pm, "log", "--all", "-p", "--", ".agentdesk")
        for session in self.sessions.values():
            self.assertNotIn(session, public)
        self.assertNotIn(str(self.home), public)
        self.assertNotIn("simulated-send", public)

    def test_conflicts_and_unintegrated_dependency_prevent_dispatch(self):
        key, _ = self.assign("FE")
        for requested in [
            {"role": "BE", "paths": ["web/nested/"]},
            {"role": "FE", "paths": ["other/"]},
            {"role": "BE", "paths": ["server/"], "depends": [key]},
        ]:
            with self.subTest(requested=requested):
                row = self.command("task", data={
                    "goal": "后继任务", "accept": ["可运行"], "checks": ["unit"], **requested,
                })
                head = git(self.pm, "rev-parse", "HEAD")
                self.command("dispatch", row["id"], reject=True)
                self.assertEqual(git(self.pm, "rev-parse", "HEAD"), head)
                self.assertEqual(self.states()[row["id"]], "ready")

    def test_worker_request_only_enters_the_pm_queue_once(self):
        first, _ = self.assign("FE")
        old = git(self.pm, "rev-parse", "HEAD")
        goal = {"goal": "用户临时安排导出功能"}
        request = self.command("request", "FE", role="FE", data=goal)["request"]
        repeated = self.command("request", "FE", role="FE", data=goal)
        self.assertTrue(repeated["duplicate"])
        self.assertEqual(repeated["request"], request)
        self.assertIn(request, self.command("inbox")["pending"])
        self.assertEqual(git(self.pm, "rev-parse", "HEAD"), old)
        self.assertEqual(self.states(), {first: "working"})
        spec = dict(goal, request=request, role="FE", paths=["web/"], accept=["可运行"], checks=["unit"])
        card = self.command("task", data=spec)
        self.assertNotIn(request, self.command("inbox")["pending"])
        self.command("task", data=spec, reject=True)
        self.assertEqual(self.states(), {first: "working", card["id"]: "ready"})

    def test_outside_scope_preserves_worker_branch(self):
        key, ticket = self.assign("FE")
        impl = self.implement("FE", "server/forbidden.txt")
        self.deliver("FE", key, ticket, reject=True)
        self.assertEqual(git(self.trees["FE"], "rev-parse", "HEAD"), impl)
        self.assertFalse((self.trees["FE"] / ".agentdesk/deliveries/T001-a1.json").exists())

    def test_return_and_reassign_rejects_stale_ticket(self):
        key, old = self.assign("FE")
        self.implement("FE")
        report = self.deliver("FE", key, old)
        collect = ("collect", key, "--ticket", old, "--report", report, "--via", "callback")
        callback = {"source": self.sessions["FE"], "destination": self.sessions["PM"],
                    "ticket": old, "report": report, "receipt": "simulated-callback"}
        self.command(*collect, data=dict(callback, source=self.sessions["BE"]), reject=True)
        self.assertEqual(self.command(*collect, data=callback)["via"], "callback")
        self.assertNotIn("simulated-callback", git(self.pm, "log", "--all", "-p", "--", ".agentdesk"))
        self.command("review", key, "--report", report,
                     data={"decision": "return", "reason": "缺少空结果处理"})
        _, new = self.assign("FE", key)
        self.assertNotEqual(old, new)
        head = git(self.pm, "rev-parse", "HEAD")
        self.command("start", key, "--ticket", old, role="FE", reject=True)
        self.command("collect", key, "--ticket", old, "--report", report, reject=True)
        self.assertEqual(git(self.pm, "rev-parse", "HEAD"), head)
        self.assertEqual(git(self.pm, "cat-file", "-t", report), "commit")
        self.implement("FE")
        second = self.deliver("FE", key, new)
        self.command("collect", key, "--ticket", new, "--report", second)
        self.assertNotEqual(report, second)
        self.assertEqual(git(self.pm, "diff", "--name-only", second + "^", second),
                         ".agentdesk/deliveries/T001-a2.json")
