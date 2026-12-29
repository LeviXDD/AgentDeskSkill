"""Machine-local V3 state shared by linked worktrees. Callers hold lock for updates.

A binding records metadata the caller has just verified with the Codex host.
It cannot by itself attest live threads, message delivery or authorization.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import secrets
import stat
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from v3_git import git


_STATE = "runtime.json"
_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_FILE = os.O_NOFOLLOW | os.O_NONBLOCK


def _repository(root):
    tree = Path(root).absolute()
    if tree.is_symlink() or (tree / ".git").is_symlink():
        raise ValueError("symlinked worktree or .git")
    tree = tree.resolve(strict=True)
    top, common = git(tree, "rev-parse", "--show-toplevel", "--git-common-dir").splitlines()
    common = tree / common
    if Path(top) != tree or common.resolve(strict=True) != common:
        raise ValueError("expected Git worktree root and canonical common directory")
    # A tracked directory must never become the runtime store, even via a gitfile.
    if common.name != ".git" or not common.is_dir():
        raise ValueError("runtime requires a shared .git directory")
    return tree, common


@contextmanager
def _storage(root, project_id, create):
    """Traverse with private directory descriptors, never following a runtime link."""
    if not isinstance(project_id, str) or not re.fullmatch("[a-f0-9]{32}", project_id):
        raise ValueError("invalid V3 project ID")
    fd = None
    try:
        _, common = _repository(root)
        fd = os.open(common, _DIRECTORY)
        for part in ("agentdesk-v3", project_id):
            if create:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            try:
                child = os.open(part, _DIRECTORY, dir_fd=fd)
            except FileNotFoundError:
                if create:
                    raise
                yield None
                return
            os.close(fd)
            fd = child
        yield fd
    except OSError as exc:
        raise ValueError(f"runtime storage unavailable: {exc}") from exc
    finally:
        if fd is not None:
            os.close(fd)


def _regular(info):
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("runtime entry must be a private regular file")


@contextmanager
def lock(root, project_id, *, timeout=0):
    """Keep a stable lock inode separate from the replaceable state file."""
    with _storage(root, project_id, True) as directory:
        fd = os.open("session.lock", os.O_RDWR | os.O_CREAT | _FILE, 0o600, dir_fd=directory)
        try:
            _regular(os.fstat(fd))
            # Only wait for admission. The caller's operation is never replayed.
            deadline = time.monotonic() + timeout
            delay = 0.025
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError as exc:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise ValueError("project busy; retry after the current operation") from exc
                    time.sleep(min(delay, remaining))
                    delay = min(delay * 2, 0.25)
            yield
        finally:
            os.close(fd)


def _unique(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("duplicate runtime key")
    return result


def read(root, project_id):
    with _storage(root, project_id, False) as directory:
        if directory is None:
            return {}
        try:
            fd = os.open(_STATE, os.O_RDONLY | _FILE, dir_fd=directory)
        except FileNotFoundError:
            return {}
        try:
            _regular(os.fstat(fd))
            with open(fd, encoding="utf-8", closefd=False) as stream:
                data = json.load(stream, object_pairs_hook=_unique)
        finally:
            os.close(fd)
        if not isinstance(data, dict):
            raise ValueError("expected a runtime object")
        return data


def write(root, project_id, data):
    if not isinstance(data, dict):
        raise ValueError("expected a runtime object")
    with _storage(root, project_id, True) as directory:
        try:
            _regular(os.stat(_STATE, dir_fd=directory, follow_symlinks=False))
        except FileNotFoundError:
            pass
        tmp = "." + secrets.token_hex(12)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _FILE, 0o600, dir_fd=directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                try:
                    json.dump(data, stream, ensure_ascii=False, allow_nan=False)
                except TypeError as exc:
                    raise ValueError("invalid runtime data") from exc
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, _STATE, src_dir_fd=directory, dst_dir_fd=directory)
            os.fsync(directory)
        finally:
            try:
                os.unlink(tmp, dir_fd=directory)
            except FileNotFoundError:
                pass


def _text(field):
    return isinstance(field, str) and field.strip() == field and field.isprintable() and bool(field)


def _empty_launch_refs(launch):
    # Codex may checkpoint a completely empty launch tree between turns.
    # Accept only direct references to the canonical empty tree, never commits.
    checkpoint = re.compile(r"refs/codex/turn-diffs/checkpoints/[0-9a-f]{64}/[0-9a-f]{64}/"
                            r"[0-9]{13}/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
    rows = git(launch, "for-each-ref", "--format=%(refname)%09%(objecttype)%09%(objectname)%09%(symref)")
    for row in rows.splitlines():
        name, kind, oid, symbolic = row.split("\t")
        if (not checkpoint.fullmatch(name) or symbolic or kind != "tree"
                or oid != "4b825dc642cb6eb9a060e54bf8d69288fbee4904"):
            return False
    return True


def pm_anchor(root, host_cwd, project_roots):
    """V2 only: an empty host launch repo is distinct from the PM's actual control tree.

    The operator attests both paths belong to one host project. Never infer this
    from names or redirect any Git write to the launch directory.
    """
    if not (_text(host_cwd) and isinstance(project_roots, list)
            and len(project_roots) == 2 and all(map(_text, project_roots))
            and set(project_roots) == {str(root), host_cwd} and host_cwd != str(root)):
        raise ValueError("须显式核对同一宿主项目的 PM 启动目录和控制树 project_roots")
    launch = Path(host_cwd)
    if (not launch.is_absolute() or str(launch.resolve(strict=True)) != host_cwd
            or launch in root.parents or root in launch.parents
            or not (root / ".git").is_dir() or not (launch / ".git").is_dir()
            or {p.name for p in launch.iterdir()} != {".git"}
            or _repository(launch) != (launch, launch / ".git")
            or not _empty_launch_refs(launch) or git(launch, "rev-list", "--all", "-1")
            or git(launch, "ls-files", "-z")
            or git(launch, "worktree", "list", "--porcelain", "-z").count("worktree ") != 1):
        raise ValueError("PM 启动目录不是独立空仓库，禁止跨仓绑定")


def route(data, role):
    routes = data.get("routes") if isinstance(data, dict) else None
    record = routes.get(role) if isinstance(routes, dict) and _text(role) else None
    if not isinstance(record, dict) or not all(
        _text(record.get(k)) for k in ("thread", "host", "cwd", "title")
    ):
        raise ValueError(f"missing or invalid binding for {role}")
    thread = uuid.UUID(record["thread"])
    if not thread.int or str(thread) != record["thread"] or not Path(record["cwd"]).is_absolute():
        raise ValueError(f"invalid binding for {role}")
    return record


def bind(root, data, role, title, thread, host, cwd):
    """Check topology and uniqueness; host identity and title require a live host check."""
    if not isinstance(data, dict) or not isinstance(cwd, (str, Path)):
        raise ValueError("invalid binding")
    if not all(map(_text, (role, title, thread, host, str(cwd)))) or not Path(cwd).is_absolute():
        raise ValueError("missing role metadata or absolute worktree")
    try:
        pm, common = _repository(root)
        tree, tree_common = _repository(cwd)
    except OSError as exc:
        raise ValueError(f"invalid worktree: {exc}") from exc
    if common != tree_common or (role == "PM") != (tree == pm):
        raise ValueError("PM must use the control tree and each worker a distinct linked tree")
    entries = git(pm, "worktree", "list", "--porcelain", "-z").split("\0")
    if f"worktree {tree}" not in entries or f"worktree {pm}" not in entries:
        raise ValueError("worktree is not registered with this repository")
    routes = data.get("routes", {})
    if not isinstance(routes, dict):
        raise ValueError("invalid routes")
    if role != "PM" and route(data, "PM")["cwd"] != str(pm):
        raise ValueError("verify the PM binding first")
    item = dict(thread=thread.lower(), host=host, cwd=str(tree), title=title)
    route({"routes": {role: item}}, role)
    for key in routes:
        if key != role:
            other = route(data, key)
            if other["host"] != host or any(other[k] == item[k] for k in ("thread", "cwd")):
                raise ValueError("roles must share a host but not a thread or worktree")
    data.setdefault("routes", {})[role] = item
