"""PM-only temporary detached checkouts. Caller holds the project's runtime lock."""
from __future__ import annotations

import os
import re
import secrets
import subprocess
from pathlib import Path

import v3_runtime as rt
from v3_git import commit, git
from v3_inspect import inspect
from v3_store import ID, require
from v3_tasks import ack, candidate_reports


def _worktree(root, operation, tree, *, impl=None, nonce=None):
    # Fixed Git operations only. No project post-checkout hook or arbitrary command.
    args = {"add": ["--quiet", "--detach", "--lock", "--reason", nonce],
            "unlock": [], "remove": []}[operation]
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_NO_LAZY_FETCH="1",
               GIT_NO_REPLACE_OBJECTS="1", GIT_TERMINAL_PROMPT="0")
    result = subprocess.run(["git", "-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false",
                             "worktree", operation, *args, "--", str(tree), *([impl] if impl else [])],
                            cwd=root, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=90)
    require(not result.returncode, f"git worktree {operation} 失败，保留现场，请核对 {tree}")


def _clean(tree):
    require(not git(tree, "status", "--porcelain=v1", "-z", "--ignored",
                    "--ignore-submodules=none", "--untracked-files=all"), "验收树含改动或额外文件（含忽略项）")
    entries = git(tree, "ls-files", "-v", "-z").split("\0")[:-1]
    require(all(e.startswith("H ") for e in entries), "不能清理含隐藏索引状态的验收树")
    # Git status can miss empty directories and unreadable paths.
    files = {tree / e[2:] for e in entries} | {tree / ".git"}
    dirs = {p for f in files for p in f.relative_to(tree).parents}

    def check(directory):
        for path in directory.iterdir():
            if not path.is_symlink() and path.is_dir():
                require(path.relative_to(tree) in dirs, "验收树含额外目录")
                check(path)
            else:
                require(path in files, "验收树含额外文件")
    check(tree)


def _state(root, common, tree, owner, ticket, impl, data):
    """Never infer ownership from a name, a matching commit or a clean status."""
    admin = common / "worktrees" / tree.name
    require(tree.parent.resolve(strict=True) == tree.parent and admin.parent.resolve() == admin.parent,
            "验收树父目录异常")
    require(all(Path(r["cwd"]).resolve() != tree for r in data["routes"].values()), "不能操作正式岗位树")
    if owner is not None:
        require(owner["ticket"] == ticket and owner["implementation"] == impl
                and re.fullmatch("[0-9a-f]{32}", owner["nonce"]), "验收树凭证不匹配")
    records = git(root, "worktree", "list", "--porcelain", "-z").split("\0\0")
    rows = [s.split("\0")[1:] for s in records if s.startswith(f"worktree {tree}\0")]
    if not rows and not os.path.lexists(tree) and not os.path.lexists(admin):
        require(not owner or "identity" not in owner or owner.get("removing"), "验收树丢失，先核实原现场")
        return None
    require(owner and len(rows) == 1, "没有唯一的本机验收树凭证或注册记录")
    expected = ["HEAD " + impl, "detached"]
    locked = rows[0] == expected + ["locked " + owner["nonce"]]
    require(locked or rows[0] == expected, "验收树分支、提交或锁已变化")
    require(admin.resolve(strict=True) == admin and rt._repository(tree) == (tree, common)
            and git(tree, "rev-parse", "--absolute-git-dir") == str(admin)
            and not git(tree, "branch", "--show-current") and commit(tree) == impl, "验收树路径或提交已变化")
    pending = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-apply", "rebase-merge",
               "sequencer", "BISECT_START", "index.lock", "HEAD.lock")
    require(not any(os.path.lexists(admin / name) for name in pending), "验收树有未完成的 Git 操作")
    pointer = (tree / ".git").stat()
    identity = [[s.st_dev, s.st_ino] for s in (tree.stat(), admin.stat(), pointer)]
    identity[-1].append(pointer.st_ctime_ns)
    require(owner["identity"] == identity if "identity" in owner else locked, "验收树已被替换")
    _clean(tree)
    return identity, locked


def _delivery(root, head, config, tasks, data, key, report, cleanup):
    require(ID.fullmatch(key) and key in tasks and isinstance(report, str)
            and re.fullmatch("[0-9a-f]{40}", report), "请逐卡指定完整报告 SHA")
    task = tasks[key]
    matches = [(n, run) for n, run in enumerate(task["runs"], 1)
               if run.get("delivery", {}).get("report") == report]
    require(len(matches) == 1, "未收取此报告或归属有歧义")
    n, run = matches[0]
    impl = run["delivery"]["implementation"]
    ref = f"refs/agentdesk-v3/{config['id']}/{key}-a{n}"
    require(commit(root, ref) == report and commit(root, report + "^") == impl, "保留的报告或实现不符")
    if not cleanup:
        role = task["spec"]["role"]
        seen, worker = ack(data, run), rt.route(data, role)
        work = Path(worker["cwd"])
        require(seen and seen["thread"] == worker["thread"] and worker["title"] == config["roles"][role]
                and work != root and rt._repository(work) == (work, rt._repository(root)[1])
                and seen["branch"] != config["branch"] and git(work, "symbolic-ref", "HEAD") == seen["branch"]
                and commit(work) == report, "原接单岗位、仓库、分支或报告提交已变化")
        row = inspect(root, head, config, tasks, data, key, full=True)
        require(row["state"] == "review" and row["collected"] and not row["issues"] and not row.get("hold")
                and row["report"] == report and row["ticket"] == run["ticket"] and row["implementation"] == impl
                and candidate_reports(root, task) == [report], "仅为当前待审、无异常的唯一原始交付准备验收树")
    return run["ticket"], impl


def manage(root, head, config, tasks, data, items, *, cleanup=False):
    """Preflight the whole set, then checkpoint each tree. No public records are changed."""
    require(isinstance(items, dict) and items, "需要任务到报告的映射")
    _, common = rt._repository(root)
    pid = config["id"]
    require(re.fullmatch("[0-9a-f]{32}", pid), "项目标识异常")
    owners = data.setdefault("review_trees", {})
    jobs = {}
    for key, report in items.items():
        ticket, impl = _delivery(root, head, config, tasks, data, key, report, cleanup)
        tree = common / "agentdesk-v3" / pid / f"review-{key}-{report}"
        owner = owners.get(report)
        _state(root, common, tree, owner, ticket, impl, data)
        require(cleanup or not owner or not owner.get("removing"), "清理中断，请先核实验收树")
        jobs[key] = report, tree, ticket, impl

    removed, absent, rows = [], [], {}
    for key, (report, tree, ticket, impl) in jobs.items():
        require(commit(root) == head and git(root, "symbolic-ref", "HEAD") == config["branch"], "控制树已变更")
        owner = owners.get(report)
        state = _state(root, common, tree, owner, ticket, impl, data)
        reused = bool(state)
        if not state and not cleanup:
            # Pre-record a private nonce. After a crash, only Git's matching add-time
            # lock can prove ownership before we have saved the two directory IDs.
            if owner is None:
                owners[report] = owner = dict(ticket=ticket, implementation=impl, nonce=secrets.token_hex(16))
                rt.write(root, pid, data)
            _worktree(root, "add", tree, impl=impl, nonce=owner["nonce"])
            state = _state(root, common, tree, owner, ticket, impl, data)
            require(state, "未找到新验收树")
        if state:
            identity, locked = state
            if "identity" not in owner:
                owner["identity"] = identity
                rt.write(root, pid, data)
            if locked:
                _worktree(root, "unlock", tree)
        if cleanup:
            if state:
                owner["removing"] = True
                rt.write(root, pid, data)
                require(_state(root, common, tree, owner, ticket, impl, data) == (identity, False),
                        "清理前验收树已变化")
                _worktree(root, "remove", tree)
            (removed if state else absent).append(key)
            if owner:
                del owners[report]
                if not owners:
                    data.pop("review_trees")
                rt.write(root, pid, data)
        else:
            rows[key] = dict(cwd=str(tree), implementation=impl, reused=reused)
    return dict(removed=removed, absent=absent) if cleanup else dict(items=rows)
