"""PM-local recovery pointers and optional cleanup after verified integration."""
from __future__ import annotations

import subprocess

from v3_git import git, commit, verify_tip
from v3_inspect import inspect
from v3_store import clean, require, task_path
from v3_tasks import latest, active, ack
import v3_trees


def pending(tasks, data):
    hints = data.get("relay_hints", {})
    trees = set(data.get("review_trees", {}))
    relay, retained = {}, {}
    for key, task in tasks.items():
        run = latest(task)
        ticket = run.get("ticket")
        if (ticket in hints and active(task) and not run.get("delivery")
                and not ack(data, run) and ticket not in data.get("sent", {})):
            item = hints[ticket]
            routes = data.get("routes", {})
            same = (item["destination"] == routes.get(task["spec"]["role"], {}).get("thread")
                    and item["source"] == routes.get("PM", {}).get("thread"))
            relay[key] = dict(turn=item["turn"], same_endpoints=same, transport="unconfirmed")
        if trees:
            for attempt in task["runs"]:
                report = attempt.get("delivery", {}).get("report")
                if report in trees:
                    retained.setdefault(key, []).append(report)
                    trees.remove(report)
    return {k: v for k, v in (("pending_relay", relay), ("review_trees", retained),
                               ("unmatched_trees", len(trees))) if v}


def close(root, head, config, tasks, data, obj, a):
    # finish has already made one restricted commit per item. Never roll those back.
    reports = {k: item["report"] for k, item in obj["items"].items()}
    baseline = obj["head"]
    verify_tip(root, config["branch"], head)
    clean(root)
    require(set(git(root, "diff", "--no-renames", "--name-only", baseline, head, "--").splitlines())
            == {task_path(k) for k in reports}, "回归后有额外变化，请核对已登记项")
    try:
        cleanup = v3_trees.manage(root, head, config, tasks, data, reports, cleanup=True)
    except (ValueError, OSError, KeyError, TypeError, AttributeError, IndexError, subprocess.SubprocessError) as e:
        # A batch can be partially cleaned. These are reconciliation targets, not a retry list.
        cleanup = dict(reconcile=list(reports), error=str(e)[:180], next="核实现存验收树，勿重复 finish")
    view = inspect(root, head, config, tasks, data, "", a.full, a.brief)
    verify_tip(root, config["branch"], head)
    view.update(baseline=baseline, recorded=list(reports), cleanup=cleanup,
                clean=not bool(git(root, "status", "--porcelain=v1", "--untracked-files=all")),
                remaining_review_trees=len(data.get("review_trees", {})))
    require(commit(root) == head, "收尾时控制 HEAD 已变化，请核实")
    return view
