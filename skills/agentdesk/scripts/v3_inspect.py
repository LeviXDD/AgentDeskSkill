"""PM-only, read-only evidence from the current V3 task or project snapshot."""
from __future__ import annotations

from collections import Counter
from pathlib import Path

import v3_runtime as rt
from v3_git import commit, git
from v3_store import require
from v3_tasks import (accepted, ack, candidate_reports, checks_ok, inspect_report, latest, phase,
                      source_ok, spec_frozen, spec_ok)


def _delivery(root, t, report):
    impl, files, result = inspect_report(root, t, report)
    d = latest(t).get("delivery")
    if d:
        require(d["implementation"] == impl and d["files"] == len(files), "收取记录与报告不符")
    return impl, files, result


def _task(root, head, config, tasks, data, key):
    t = tasks[key]
    run = latest(t)
    delivery = run.get("delivery", {})
    issues = []
    row = dict(id=key, state=phase(t, data), revision=t["revision"], spec=t["spec"],
               collected=bool(delivery), issues=issues)
    row.update({k: t[k] for k in ("hold", "closed") if k in t})
    row.update({k: run[k] for k in ("ticket", "base", "prepared", "approval", "rollback",
                                    "review", "integration") if k in run})
    try:
        spec_ok(t["spec"], config["roles"], tasks)
        require(run, "当前版本尚未派发")
        spec_frozen(root, t)
        row["branch"] = (ack(data, run) or {}).get("branch")
        if delivery:
            report = delivery["report"]
            row["via"] = delivery["method"]
            if "recovered" in delivery:
                row["recovered"] = delivery["recovered"]
        else:
            found = candidate_reports(root, t)
            if len(found) != 1:
                row["candidates"] = found
                raise ValueError("报告冲突，需对账" if found else "未找到本轮报告")
            report = found[0]
        row["report"] = report
        row["source_ok"] = source_ok(root, run, data, report)
        if not row["source_ok"]:
            issues.append("无法从原接单分支确认来源，核对恢复依据")
        impl, files, result = _delivery(root, t, report)
        row.update(implementation=impl, files=files, result=result)
        checks_ok(t["spec"], result["checks"], True)
        if row["state"] == "done":
            accepted(root, head, t, config["roles"], impl=impl, integrated=True)
    except (KeyError, ValueError, TypeError, AttributeError) as exc:
        issues.append(str(exc))
    return row


def _worktrees(root, config, data):
    _, common = rt._repository(root)
    entries = git(root, "worktree", "list", "--porcelain", "-z").split("\0")
    registered = {e[9:] for e in entries if e.startswith("worktree ")}
    pm = rt.route(data, "PM")
    rows, threads, trees = {}, set(), set()
    for role, title in config["roles"].items():
        if role not in data.get("routes", {}):
            rows[role] = {"state": "unbound"}
            continue
        try:
            route = rt.route(data, role)
            path = Path(route["cwd"])
            if str(path) not in registered or not path.is_dir():
                rows[role] = {"state": "missing"}
                continue
            tree, shared = rt._repository(path)
            require(tree == path and shared == common and route["title"] == title
                    and (role == "PM") == (tree == root) and route["host"] == pm["host"]
                    and route["thread"] not in threads and tree not in trees, "岗位绑定不符")
            trees.add(tree)
            threads.add(route["thread"])
            branch = git(tree, "symbolic-ref", "HEAD")
            require((role == "PM") == (branch == config["branch"]), "控制分支不符")
            dirty = bool(git(tree, "status", "--porcelain=v1", "--untracked-files=all",
                             "--ignore-submodules=none"))
            rows[role] = dict(branch=branch, dirty=dirty, head=commit(tree))
        except (OSError, ValueError):
            rows[role] = {"state": "invalid"}
    return rows


def _project(root, head, config, tasks, data):
    counts, issues, used, handled = Counter(), {}, {"PM"}, set()
    before = _worktrees(root, config, data)
    integrated = 0
    for key, t in tasks.items():
        try:
            state = phase(t, data)
            counts[state] += 1
            handled.add(t["spec"].get("request"))
            if t["runs"]:
                used.add(t["spec"]["role"])
            if state in ("cancelled", "superseded"):
                continue
            require(not t.get("hold") and state == "done", "暂停" if t.get("hold") else state)
            spec_frozen(root, t)
            run = latest(t)
            impl, _, result = _delivery(root, t, run["delivery"]["report"])
            checks_ok(t["spec"], result["checks"], True)
            accepted(root, head, t, config["roles"], impl=impl, integrated=True)
            if t["spec"].get("risk", "routine") != "routine":
                used.add(run["review"]["peer"]["role"])
            integrated += 1
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            issues[key] = str(exc)
    trees = _worktrees(root, config, data)
    for role, row in trees.items():
        if row != before[role]:
            row["state"] = "changed"
        elif row.get("state") == "unbound" and role in used:
            row["state"] = "missing"
    pending = sorted(set(data.get("requests", {})) - handled)
    clean = all(r.get("state") == "unbound" or ("state" not in r and not r["dirty"])
                for r in trees.values())
    require(commit(root) == head, "检查期间 HEAD 已变化，请重试")
    return dict(ok=integrated > 0 and not issues and not pending and clean, head=head,
                worktrees=trees, counts=dict(counts), integrated=integrated, issues=issues,
                requests=pending)


def inspect(root, head, config, tasks, data, key, full=False, short=False):
    """Only bound the display after validating all checks, files and tasks."""
    result = (_task(root, head, config, tasks, data, key) if key
              else _project(root, head, config, tasks, data))
    if not key:
        result["scope"] = "task_integration"
    if full:
        return result
    if short and not key and result["ok"]:
        return {k: result[k] for k in ("ok", "scope", "head", "counts", "integrated")}
    if (short and key and result["state"] == "review" and result["collected"]
            and not result["issues"] and not result.get("hold")):
        # Keep frozen scope, checks, risks, files, and all immutable review references.
        result = {k: v for k, v in result.items()
                  if k not in ("prepared", "branch", "collected", "ticket")}

    def brief(value):
        if isinstance(value, str) and len(value) > 240:
            return value[:240] + "…"
        if isinstance(value, list):
            return [brief(v) for v in value[:12]]
        if isinstance(value, dict):
            return {k: brief(value[k]) for k in list(value)[:12]}
        return value

    compact = {k: brief(v) for k, v in result.items()}
    if compact != result:
        compact["truncated"] = True
    return compact
