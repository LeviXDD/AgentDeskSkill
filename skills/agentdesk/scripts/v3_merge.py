"""PM-only local merges. The caller verifies authorization and holds the project lock."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess

import v3_runtime as rt
from v3_git import _changes, ancestor, commit, git, overlap, verify_changes
from v3_store import nonempty, path_at, require
from v3_tasks import accepted, ack, candidate_reports, latest, phase, reasons, spec_ok


def _ready(tree, branch, tip):
    directory = Path(git(tree, "rev-parse", "--absolute-git-dir"))
    pending = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-apply",
               "rebase-merge", "sequencer", "BISECT_START", "index.lock")
    require(not any((directory / name).exists() for name in pending)
            and not git(tree, "status", "--porcelain=v1", "--untracked-files=all",
                        "--ignore-submodules=none")
            and all(row.startswith("H ") for row in git(tree, "ls-files", "-v", "-z").split("\0") if row)
            and git(tree, "symbolic-ref", "HEAD") == branch and commit(tree) == tip,
            "工作树、索引、分支或提交已变动，停止合并并核实现场")


def _source(root, config, data, t, report):
    run, role = latest(t), t["spec"]["role"]
    seen, worker = ack(data, run), rt.route(data, role)
    tree = Path(worker["cwd"])
    ref = f"refs/agentdesk-v3/{config['id']}/{t['id']}-a{len(t['runs'])}"
    require(seen and seen["thread"] == worker["thread"] and worker["title"] == config["roles"][role]
            and tree != root and rt._repository(tree)[1] == rt._repository(root)[1]
            and seen["branch"] != config["branch"] and commit(root, ref) == report
            and candidate_reports(root, t) == [report], "接单依据、岗位或交付报告已变化")
    _ready(tree, seen["branch"], report)


def _preflight(root, head, config, tasks, data, t, report):
    spec, run = t["spec"], latest(t)
    roles = config["roles"]
    spec_ok(spec, roles, tasks)
    require(phase(t, data) == "integrating" and report == run["delivery"]["report"]
            and not reasons(root, head, t, tasks), "需要未受阻、独立验收通过的当前报告")
    for key in spec.get("depends", []):
        accepted(root, head, tasks[key], roles, integrated=True)
    base, impl = run["base"], run["delivery"]["implementation"]
    # Validate frozen scope, exact report parent, both sets of checks and any peer review
    # against the proposed implementation. Check actual ancestry again after integration.
    accepted(root, impl, t, roles)
    require(ancestor(root, base, head) and not ancestor(root, report, head), "控制基线或报告历史异常")
    _source(root, config, data, t, report)

    # A clean net diff can still hide a reverted out-of-scope commit or a side branch.
    previous = base
    for row in git(root, "rev-list", "--reverse", "--parents", base + ".." + impl, "--").splitlines():
        sha, *parents = row.split()
        require(parents == [previous], "仅支持从冻结基线开始的线性实现")
        if previous != base or sha != impl:
            verify_changes(root, previous, sha, spec["paths"], spec.get("blocked", []))
        previous = sha
    require(previous == impl, "实现历史不完整")
    included = ancestor(root, impl, head)
    changes = {path: status for status, path in _changes(root, base, impl)}
    if not included:
        require(changes and git(root, "merge-base", head, impl) == base, "空实现或非预期分叉，先核实")
        for path, status in changes.items():
            if status == "A":
                target = path_at(root, path)
                require(not target.exists() and not any((root / p).is_file() for p in Path(path).parents),
                        "目标已存在，禁止覆盖忽略文件或目录")
    if changes:
        require(not git(root, "diff", "--name-only", "--no-renames", impl if included else base,
                        head, "--", *changes), "目标文件与派发基线或已合入实现不一致")
    return impl, included


def _delta(root, before, after):
    return git(root, "diff-tree", "--no-commit-id", "-r", "-z", "--raw", "--no-abbrev",
               "--no-renames", "--ignore-submodules=none", before, after, "--")


def _apply(root, branch, head, t, impl):
    # Only a verified object ID enters the merge. Never pass approval, report text or options.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_GRAFT_FILE=os.devnull, GIT_NO_REPLACE_OBJECTS="1", GIT_TERMINAL_PROMPT="0",
               GIT_NO_LAZY_FETCH="1")
    result = subprocess.run([
        "git", "-c", "rerere.enabled=false", "-c", "merge.renames=false",
        "-c", "merge.directoryRenames=false", "-c", "branch." + branch.removeprefix("refs/heads/") + ".mergeOptions=",
        "merge", "--strategy=ort", "--no-ff", "--no-edit", "--no-autostash", "--no-overwrite-ignore",
        "-m", "AgentDesk V3 merge " + t["id"], "--", impl,
    ], cwd=root, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    require(result.returncode == 0, "合并未成功，保留现场核对 git status 与 HEAD")
    new = commit(root)
    require(git(root, "rev-list", "-1", "--parents", new, "--").split() == [new, head, impl]
            and _delta(root, head, new) == _delta(root, latest(t)["base"], impl),
            "合并父提交或实际文件与验收不符，保留现场核实")
    _ready(root, branch, new)
    return new


def merge(root, head, config, tasks, data, obj):
    require(set(obj) == {"head", "reports", "approval"} and obj["head"] == head
            and isinstance(obj["reports"], dict) and obj["reports"] and nonempty(obj["approval"]),
            "需要精确控制 HEAD、逐卡报告与本轮明确合并授权依据")
    branch = config["branch"]
    _ready(root, branch, head)
    require(not git(root, "ls-tree", head, "--", ".agentdesk/deliveries"), "控制分支混入交付记录")
    jobs, scopes = {}, []
    for key, report in obj["reports"].items():
        # A file at x also conflicts with another card creating x/y.
        paths = [p.rstrip("/") + "/" for p in tasks[key]["spec"]["paths"]]
        require(not overlap(paths, scopes), "本批次文件与目录范围冲突")
        scopes.extend(paths)
        jobs[key] = _preflight(root, head, config, tasks, data, tasks[key], report)
    merged, skipped = [], []
    for key, (impl, included) in jobs.items():
        t = tasks[key]
        _source(root, config, data, t, obj["reports"][key])
        _ready(root, branch, head)
        if included:
            skipped.append(key)
        else:
            head = _apply(root, branch, head, t, impl)
            merged.append(key)
        accepted(root, head, t, config["roles"], impl=impl)
    return dict(head=head, merged=merged, skipped=skipped, next="在此 HEAD 实际回归后再 finish")
