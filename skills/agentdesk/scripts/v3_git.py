"""Read-only Git evidence for AgentDesk V3. No checkout or index is modified."""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import unicodedata

_SHA = re.compile(r"[0-9a-f]{40}")
_DELIVERY = re.compile(r"\.agentdesk/deliveries/T[0-9]{3,}-a[1-9][0-9]*\.json")
_REGULAR = {"100644", "100755"}
_READ_ONLY = {
    "rev-parse", "status", "for-each-ref", "log", "show", "ls-files", "ls-tree",
    "diff", "diff-tree", "cat-file", "merge-base", "rev-list", "show-ref",
}
_CONTROL = {".git", ".agentdesk", ".codex", ".agents", "agents.md", ".gitmodules"}


def _run(root, command, *args, allow_negative=False):
    # Call sites supply fixed query options. Never execute an arbitrary tool from a card.
    if command not in _READ_ONLY and (command, *args) not in {
        ("symbolic-ref", "--short", "HEAD"), ("symbolic-ref", "HEAD"),
        ("worktree", "list"), ("worktree", "list", "--porcelain"),
        ("worktree", "list", "--porcelain", "-z"), ("branch", "--show-current"),
    }:
        raise ValueError(f"unsupported Git query: {command}")
    if any(a.startswith(("--output", "--ext-diff", "--textconv", "--filters",
                         "--exec", "--open-files-in-pager", "--write")) for a in args):
        raise ValueError("unsafe Git query option")
    if command in {"diff", "diff-tree", "show", "log"}:
        args = ("--no-ext-diff", "--no-textconv", *args)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_GRAFT_FILE=os.devnull, GIT_NO_REPLACE_OBJECTS="1",
               GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1")
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "--no-pager", "--literal-pathspecs",
             "--no-replace-objects", "-c", "core.fsmonitor=false", "-c", "color.ui=false",
             command, *args],
            env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"cannot run git {command}: {exc}") from exc
    if result.returncode and not (allow_negative and result.returncode == 1):
        detail = result.stderr.decode("utf-8", "replace").strip().splitlines()
        raise ValueError(f"git {command} failed: {detail[-1][:240] if detail else result.returncode}")
    return result


def git(root, *args) -> str:
    """Run a fixed read-only query and strip the final line separator."""
    return _run(root, *args).stdout.decode("utf-8").removesuffix("\n")


def _sha(value):
    if not isinstance(value, str) or not _SHA.fullmatch(value):
        raise ValueError("expected a full lowercase Git SHA")
    return value


def commit(root, ref="HEAD") -> str:
    if not isinstance(ref, str) or not ref or ref.startswith("-") or "\0" in ref:
        raise ValueError("invalid Git ref")
    return _sha(git(root, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}"))


def ancestor(root, older, newer) -> bool:
    result = _run(root, "merge-base", "--is-ancestor", _sha(older), _sha(newer),
                  allow_negative=True)
    return result.returncode == 0


def blob(root, sha, path) -> str:
    """Read exactly the specified regular file from Git, never a worktree fallback."""
    _sha(sha)
    if not isinstance(path, str) or not path or "\0" in path:
        raise ValueError("expected a Git file path")
    entry = git(root, "ls-tree", "--full-tree", "-z", sha, "--", path)
    meta, _, name = entry.partition("\t")
    parts = meta.split()
    if (name != path + "\0" or len(parts) != 3 or parts[0] not in _REGULAR
            or parts[1] != "blob"):
        raise ValueError(f"missing or non-regular Git blob: {path}")
    return _run(root, "cat-file", "blob", _sha(parts[2])).stdout.decode("utf-8")


def _key(path):
    return unicodedata.normalize("NFC", path).casefold()


def _check_path(path, *, control=True):
    if (not isinstance(path, str) or not path
            or re.search(r"[\s\x00-\x1f\x7f\\:*?\[\]]", path)
            or any(part in {"", ".", ".."} for part in path.removesuffix("/").split("/"))):
        raise ValueError(f"invalid repository path {path!r}; use exact files or directory/")
    parts = _key(path).split("/")
    if control and (_CONTROL.intersection(parts) or parts[:2] in (["docs", "pm"], ["docs", "agentdesk-history"])):
        raise ValueError(f"protected control path: {path}")


def paths_ok(paths) -> None:
    if not isinstance(paths, (tuple, list)) or not paths:
        raise ValueError("expected a non-empty array of repository paths")
    for path in paths:
        _check_path(path)


def _covers(rule, path):
    return rule == path or (rule.endswith("/") and path.startswith(rule))


def overlap(left, right) -> bool:
    """Conservatively detect collisions across Unicode/case variants on macOS."""
    for a in map(_key, left):
        for b in map(_key, right):
            if a.rstrip("/") == b.rstrip("/") or _covers(a, b) or _covers(b, a):
                return True
    return False


def _changes(root, base, head):
    # No rename detection means a rename yields two records, both of which must pass.
    raw = git(root, "diff-tree", "-r", "-z", "--raw", "--no-commit-id", "--no-abbrev",
              "--no-renames", "--ignore-submodules=none", _sha(base), _sha(head), "--")
    if not raw:
        return
    items = raw.split("\0")
    if items.pop() or len(items) % 2:
        raise ValueError("invalid Git diff records")
    for index in range(0, len(items), 2):
        old, new, _, _, status = items[index].split()
        path = items[index + 1]
        if status not in {"A", "D", "M"} or {old[1:], new} - _REGULAR - {"000000"}:
            raise ValueError(f"unsupported file mode or type change: {path}")
        yield status, path


def verify_changes(root, base, head, allowed, blocked=()) -> list[str]:
    """Check the exact reviewed diff. A read-only QA delivery can have an empty diff."""
    paths_ok(allowed)
    if not isinstance(blocked, (list, tuple)):
        raise ValueError("blocked paths must be an array")
    for rule in blocked:
        _check_path(rule, control=False)
    if not ancestor(root, base, head):
        raise ValueError("implementation does not descend from the frozen base")
    changed = []
    for _, path in _changes(root, base, head):
        _check_path(path)
        if not any(_covers(rule, path) for rule in allowed) or overlap(blocked, [path]):
            raise ValueError(f"change outside permitted scope: {path}")
        changed.append(path)
    return changed


def verify_delivery(root, base, report_sha, report_path, allowed, blocked=()) -> tuple[str, str, list[str]]:
    """Resolve an immutable, report-only commit to its reviewed implementation."""
    if not isinstance(report_path, str) or not _DELIVERY.fullmatch(report_path):
        raise ValueError("invalid AgentDesk V3 delivery path")
    parents = git(root, "rev-list", "--parents", "-1", _sha(report_sha), "--").split()
    if len(parents) != 2 or parents[0] != report_sha:
        raise ValueError("delivery must be a single-parent commit")
    implementation = parents[1]
    if list(_changes(root, implementation, report_sha)) != [("A", report_path)]:
        raise ValueError("delivery commit must add only its new report")
    changes = verify_changes(root, base, implementation, allowed, blocked)
    return implementation, blob(root, report_sha, report_path), changes


def verify_tip(root, branch, head):
    directory = Path(git(root, "rev-parse", "--absolute-git-dir"))
    pending = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-apply",
               "rebase-merge", "sequencer", "BISECT_START", "index.lock")
    if not (branch.startswith("refs/heads/") and git(root, "symbolic-ref", "HEAD") == branch
            and commit(root) == head and not any(os.path.lexists(directory / name) for name in pending)
            and all(r.startswith("H ") for r in git(root, "ls-files", "-v", "-z").split("\0") if r)):
        raise ValueError("分支、HEAD、索引或 Git 操作状态异常，保留现场核实")


def check_history(root, base, head, allowed, blocked):
    # A reverted foreign change or a merge can disappear from the net diff.
    prev = _sha(base)
    _sha(head)
    for row in git(root, "rev-list", "--reverse", "--parents", base + ".." + head, "--").splitlines():
        sha, *parents = row.split()
        if parents != [prev]:
            raise ValueError("实现历史必须从冻结基线线性延续")
        verify_changes(root, prev, sha, allowed, blocked)
        prev = sha
    if prev != head:
        raise ValueError("实现历史不完整")
