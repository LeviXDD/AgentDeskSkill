"""Optional authorized local implementation commit. The caller holds the project lock."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess

from v3_check import snapshot
from v3_git import (_covers, _key, commit, git, overlap, paths_ok, verify_changes,
                    check_history, verify_tip)
from v3_store import nonempty, path_at, public, require


def _write(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_NO_REPLACE_OBJECTS="1", GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1")
    result = subprocess.run(["git", "--literal-pathspecs", "-c", "core.fsmonitor=false", *args],
                            cwd=root, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    require(result.returncode == 0, f"git {args[0]} 未成功，保留现场核对 HEAD、暂存区与工作树")
    return result.stdout.strip()


def _status(root):
    raw = git(root, "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all",
              "--ignore-submodules=none")
    rows = [r for r in raw.split("\0") if r]
    changes = {r[3:]: r[:2] for r in rows}
    require(len(changes) == len(rows), "同路径有多项状态，保留现场核实")
    return changes


def submit(root, t, run, head, branch, obj):
    spec = t["spec"]
    require(spec.get("kind", "code") == "code" and set(obj) <= {"paths", "message", "worktree_sha256"}
            and nonempty(obj.get("message")) and isinstance(obj.get("paths"), list), "仅实现卡，需明确提交文件 paths 和 message")
    public(obj)
    paths = obj["paths"]
    paths_ok(paths)
    allowed, blocked, base = spec["paths"], spec.get("blocked", []), run["base"]
    require(len(set(map(_key, paths))) == len(paths)
            and all(not p.endswith("/") and any(_covers(rule, p) for rule in allowed) for p in paths)
            and not overlap(blocked, paths), "需逐项列出范围内不重复的普通文件")
    verify_tip(root, branch, head)
    check_history(root, base, head, allowed, blocked)
    changes = _status(root)
    require(set(paths) == set(changes) and set(changes.values()) <= {"??", " M", " D", "M ", "A ", "D "},
            "路径与改动不一致，或含部分暂存、冲突或特殊文件")
    for path, status in changes.items():
        dest = path_at(root, path)
        require(not dest.exists() if "D" in status else dest.is_file(), "仅支持普通文件的新增、修改或删除")
    for row in git(root, "ls-tree", "-z", head, "--", *paths).split("\0"):
        require(not row or row.startswith(("100644 blob ", "100755 blob ")), "拒绝删除或替换特殊条目")
    git(root, "diff", "--check", head, "--")
    unstaged = [path for path, status in changes.items() if status in ("??", " M", " D")]
    if "worktree_sha256" in obj:
        require(Path.cwd().resolve() == root and nonempty(obj["worktree_sha256"])
                and snapshot(working=True)[0]["worktree_sha256"] == obj["worktree_sha256"],
                "需在当前工作树根目录提交相同受测快照，变更后重新自测")
    if unstaged:
        _write(root, "add", "--", *unstaged)
    staged = _status(root)
    require(set(staged) == set(paths) and set(staged.values()) <= {"A ", "M ", "D "},
            "暂存不完整，保留现场核实")
    git(root, "diff", "--cached", "--check", head, "--")
    tree = _write(root, "write-tree").decode("ascii")
    verify_tip(root, branch, head)
    _write(root, "commit", "--only", "-m", obj["message"], "--", *paths)
    result = commit(root)
    require(git(root, "rev-list", "-1", "--parents", result, "--").split() == [result, head]
            and git(root, "rev-parse", result + "^{tree}") == tree
            and set(verify_changes(root, head, result, allowed, blocked)) == set(paths)
            and not _status(root), "实际提交或工作树与预期不符，保留现场核实，禁止交付")
    verify_tip(root, branch, result)
    return dict(implementation=result, changed=len(paths), clean=True)
