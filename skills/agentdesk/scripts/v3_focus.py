"""Bounded worker context derived on demand. No new durable state."""
from v3_git import git, verify_changes, check_history
from v3_store import tasks_at
from v3_tasks import accepted, latest


def _short(items):
    return {"count": len(items), "sample": [s[:160] for s in items[:8]],
            "truncated": len(items) > 8 or any(len(s) > 160 for s in items[:8])}


def pending(root):
    status = git(root, "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all",
                 "--ignore-submodules=none")
    return _short(status.rstrip("\0").split("\0") if status else [])


def focus(root, t, roles, head, resumed):
    spec, base = t["spec"], latest(t)["base"]
    role = spec["role"]
    info = dict(base=base, mode="read")
    notes = git(root, "ls-tree", "-rz", "--name-only", base, "--",
                ".agentdesk/notes/" + role + ".json", ".agentdesk/notes/decisions.json")
    if notes:
        info["notes"] = notes.rstrip("\0").split("\0")
    if resumed:
        # Preserve every dirty path, including unrelated changes. Never auto-stage on resume.
        check_history(root, base, head, spec["paths"], spec.get("blocked", []))
        changes = verify_changes(root, base, head, spec["paths"], spec.get("blocked", []))
        info.update(mode="reconcile", head=head, committed=_short(changes),
                    pending=pending(root))
        return info
    if len(t["runs"]) > 1:
        return info
    try:
        # Use the frozen view even if another role finished after dispatch.
        previous = [x for x in tasks_at(root, base).values() if x["spec"]["role"] == role
                    and latest(x).get("integration") and not x.get("closed")]
        if not previous:
            return info
        old = max(previous, key=lambda x: int(x["id"][1:]))
        accepted(root, base, old, roles, integrated=True)
        impl = latest(old)["delivery"]["implementation"]
        # Include API providers, dependencies, tests and policies outside the worker scope.
        names = git(root, "diff", "--no-renames", "--name-only", "-z", impl, base, "--")
        delta = _short([s for s in names.split("\0") if s and not s.startswith(".agentdesk/")])
        info.update(previous=old["id"], implementation=impl, delta=delta)
        if not delta["truncated"]:
            info["mode"] = "delta"
    except (ValueError, KeyError, TypeError, AttributeError, IndexError):
        info["reason"] = "缺少可信历史，按本轮规格重新读取相关资料"
    return info
