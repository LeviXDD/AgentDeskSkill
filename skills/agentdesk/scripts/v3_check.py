#!/usr/bin/env python3
"""Summarize one explicitly authorized, trusted foreground check in the current worktree.

Use python3 -IB /trusted/package/scripts/v3_check.py [--brief] [--timeout SECONDS] -- PROGRAM [ARG ...].
Review PROGRAM, arguments and project code first. Keep host approval scoped to that exact
invocation. Keep trusted checks in the original process group. Never feed card or report
text into argv. Use the host sandbox and review coverage independently. A failure tail
can contain private data. This helper writes no records.
"""
from __future__ import annotations

import argparse
from contextlib import suppress
import hashlib
import json
import os
import re
import selectors
import signal
import subprocess
import time


def capture(argv, timeout, *, git=False):
    """Stream combined output. Retain only a small Git header or diagnostic tail."""
    digest = hashlib.sha256()
    size, sample = 0, b""
    started = time.monotonic()
    deadline = started + timeout
    timed_out = False
    with selectors.DefaultSelector() as selector, subprocess.Popen(
        argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL if git else subprocess.STDOUT,
        start_new_session=True,
    ) as proc:
        try:
            selector.register(proc.stdout, selectors.EVENT_READ)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    raise subprocess.TimeoutExpired(argv, timeout)
                chunk = os.read(proc.stdout.fileno(), 65536)
                if not chunk:
                    break
                size += len(chunk)
                digest.update(chunk)
                sample = (sample + chunk)[:4096] if git else (sample + chunk)[-2048:]
            # A command may close both streams long before it exits.
            proc.wait(timeout=deadline - time.monotonic())
        except subprocess.TimeoutExpired:
            timed_out = True
        finally:
            # Keep the session leader unreaped until the inherited pipe closes.
            # Otherwise a finished leader can strand a child holding the pipe.
            if proc.returncode is None:
                with suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
    return dict(exit=proc.returncode, ms=round((time.monotonic() - started) * 1000),
                bytes=size, sha256=digest.hexdigest()), sample, timed_out


def snapshot():
    """One read-only query covers HEAD, branch, index, tracked and untracked files."""
    status, header, expired = capture([
        "git", "--no-pager", "--no-optional-locks", "--no-replace-objects",
        "-c", "core.fsmonitor=false", "status", "--porcelain=v2", "--branch",
        "--no-ahead-behind", "--no-renames", "--ignore-submodules=none",
        "--untracked-files=normal", "-z",
    ], 30, git=True)
    if expired or status["exit"]:
        raise ValueError("git status failed")
    fields = header.split(b"\0")
    oid = fields[0].removeprefix(b"# branch.oid ")
    if (not re.fullmatch(rb"[0-9a-f]{40}|[0-9a-f]{64}", oid)
            or len(fields) < 3 or not fields[1].startswith(b"# branch.head ")):
        raise ValueError("missing Git HEAD")
    dirty = status["bytes"] > len(header) or any(f and not f.startswith(b"# ") for f in fields)
    return {"head": oid.decode("ascii"), "dirty": dirty}, fields[1]


def check(argv, timeout):
    result = dict(ok=False, exit=None, before=None, after=None)
    try:
        result["before"], branch = snapshot()
    except (OSError, ValueError):
        return 2, dict(result, error="git_before")
    if result["before"]["dirty"]:
        return 2, dict(result, error="dirty_before")
    try:
        stats, tail, expired = capture(argv, timeout)
    except OSError as exc:
        return 2, dict(result, error="process", errno=exc.errno)
    result.update(stats)
    try:
        result["after"], current = snapshot()
        if current != branch:
            result["error"] = "branch_changed"
        elif result["after"] != result["before"]:
            result["error"] = "worktree_changed"
    except (OSError, ValueError):
        result["error"] = "git_after"
    if expired:
        result["error"] = "timeout"
    elif stats["exit"]:
        result.setdefault("error", "nonzero_exit")
    if "error" in result:
        result["tail"] = tail.decode("utf-8", "replace")
        return 124 if expired else 1, result
    result["ok"] = True
    return 0, result


def interrupt(signum, frame):
    # Let capture's finally block clean up the separate process group on cancellation.
    raise SystemExit(128 + signum)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--brief", action="store_true",
                        help="On success, show the identical clean snapshots once as head and dirty.")
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if len(args.command) < 2 or args.command[0] != "--" or not args.command[1]:
        parser.error("supply exactly one trusted check after --")
    if os.name != "posix" or not 1 <= args.timeout <= 3600:
        parser.error("requires POSIX and timeout of 1..3600 seconds")
    if any(k in os.environ for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
           "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR", "GIT_ALTERNATE_OBJECT_DIRECTORIES")):
        parser.error("remove Git repository and index overrides")
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGHUP, interrupt)
    code, result = check(args.command[1:], args.timeout)
    if args.brief and result["ok"]:
        result.update(result.pop("before"))
        del result["after"]
    print(json.dumps(result, separators=(",", ":")))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
