#!/usr/bin/env python3
"""Summarize explicitly authorized, trusted foreground checks.

Use python3 -IB /trusted/package/scripts/v3_check.py [OPTIONS] -- PROGRAM [ARG ...].
Or use --batch - with a reviewed JSON array of {id,cwd,head,argv[,format,timeout]}.
Review PROGRAM, arguments and project code first. Keep host approval scoped to that exact
invocation. Keep trusted checks in the original process group. Never feed card or report
text into argv. Use the host sandbox and review coverage independently. A failure tail
can contain private data. This helper writes no records. --working is for development
at the repository root only. It compares Git-visible regular files and the index at
both endpoints, not ignored files, external dependencies or transient changes.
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
import stat
import subprocess
import sys
import time


def node_counts(lines):
    """Require one complete Node TAP or spec footer, including its final duration."""
    prefix = lines[0][0]
    fields = ("tests", "suites", "pass", "fail", "cancelled", "skipped", "todo", "duration_ms")
    counts = {}
    for key, line in zip(fields, lines):
        match = re.fullmatch(r"([#ℹ]) (\w+) ([0-9]{1,12}(?:\.[0-9]+)?)", line)
        if not match or match.groups()[:2] != (prefix, key):
            return None
        if key != "duration_ms":
            value = match[3]
            if not value.isdigit():
                return None
            counts[key] = int(value)
    return dict(total=counts["tests"], passed=counts["pass"], failed=counts["fail"],
                skipped=counts["skipped"], cancelled=counts["cancelled"], todo=counts["todo"])


def unittest_counts(lines):
    ran = re.fullmatch(r"Ran ([0-9]{1,12}) tests? in [0-9]+(?:\.[0-9]+)?s", lines[0])
    verdict = re.fullmatch(r"(OK|FAILED)(?: \((.+)\))?", lines[2])
    if not ran or lines[1] or not verdict:
        return None
    labels = {"failures": "failed", "errors": "errors", "skipped": "skipped",
              "expected failures": "expected_failures", "unexpected successes": "unexpected_successes"}
    counts = {}
    if verdict[2]:
        for item in verdict[2].split(", "):
            label, _, value = item.partition("=")
            key = labels.get(label)
            if not key or key in counts or not re.fullmatch(r"[0-9]{1,12}", value):
                return None
            counts[key] = int(value)
    failed = any(counts.get(key) for key in ("failed", "errors", "unexpected_successes"))
    if failed != (verdict[1] == "FAILED"):
        return None
    counts.setdefault("failed", 0)
    counts.setdefault("skipped", 0)
    total = int(ran[1])
    return dict(total=total, passed=total - sum(counts.values()), **counts)


class TestSummary:
    """Observe the original stream once. Keep at most eight short footer lines."""

    def __init__(self, kind):
        self.kind = kind
        self.length = 8 if kind == "node" else 3
        self.lines = []
        self.pending = b""
        self.multiple = self.trailing = False

    def feed(self, chunk):
        complete = (self.pending + chunk).split(b"\n")
        self.pending = complete.pop()[:257]
        for raw in complete:
            # Never accept a truncated prefix as a real line. Ignore SGR colours only.
            line = raw[:256].decode("utf-8", "replace").removesuffix("\r")
            line = re.sub(r"\x1b\[[0-9;]*m", "", line)
            if len(raw) > 256:
                line += "\ufffd"
            if re.match(r"(?:[#ℹ] tests|Ran) [0-9]", line):
                if self.lines:
                    self.multiple = True
            elif not self.lines:
                continue
            if len(self.lines) < self.length:
                self.lines.append(line)
            elif line:
                self.trailing = True

    def finish(self, exit_code):
        if self.multiple:
            return None, "multiple_summaries"
        if not self.lines:
            return None, "missing_summary"
        if len(self.lines) != self.length:
            return None, "incomplete_summary"
        counts = (node_counts if self.kind == "node" else unittest_counts)(self.lines)
        if (not counts or counts["passed"] < 0
                or sum(value for key, value in counts.items() if key != "total") != counts["total"]):
            return None, "invalid_summary"
        failed = any(counts.get(key) for key in ("failed", "errors", "unexpected_successes", "cancelled"))
        if failed != bool(exit_code):
            return counts, "exit_conflict"
        if failed:
            return counts, "failed_tests"
        if self.trailing or self.pending:
            return counts, "trailing_output"
        if not counts["total"]:
            return counts, "no_tests"
        if counts["passed"] != counts["total"]:
            return counts, "skipped_or_pending"
        return counts, None


def capture(argv, timeout, *, git=False, summary=None, limit=4096):
    """Stream combined output. Retain only a small Git header or diagnostic tail."""
    digest = hashlib.sha256()
    size, sample = 0, bytearray()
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
                if summary:
                    summary.feed(chunk)
                if git:
                    if len(sample) < limit:
                        sample.extend(chunk[:limit - len(sample)])
                else:
                    sample = (sample + chunk)[-2048:]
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
                bytes=size, sha256=digest.hexdigest()), bytes(sample), timed_out


GIT = ["git", "--no-pager", "--no-optional-locks", "--no-replace-objects",
       "-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false"]


def file_digest(path):
    """Do not follow links in any component or block on a replaced file."""
    parts = path.split(b"/")
    if any(part in (b"", b".", b"..") for part in parts):
        raise ValueError("invalid working path")
    directory = os.open(".", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = child
        entry = os.stat(parts[-1], dir_fd=directory, follow_symlinks=False)
        if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
            raise ValueError("not a private regular file")
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        fd = os.open(parts[-1], flags, dir_fd=directory)
    finally:
        os.close(directory)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not os.path.samestat(info, entry) or info.st_nlink != 1:
            raise ValueError("replaced working file")
        digest = hashlib.sha256(str(info.st_mode).encode() + b"\0")
        for chunk in iter(lambda: stream.read(131072), b""):
            digest.update(chunk)
        end = os.fstat(fd)
        if (info.st_size, info.st_ctime_ns) != (end.st_size, end.st_ctime_ns):
            raise ValueError("unstable working file")
        return digest.digest()


def worktree_digest(status_hash):
    """Include index object IDs and raw bytes, even if porcelain status stays 'M'."""
    def read(*args):
        result, data, expired = capture([*GIT, *args], 30, git=True, limit=8 << 20)
        if expired or result["exit"] or result["bytes"] != len(data):
            raise ValueError("incomplete working inventory")
        return data
    if read("rev-parse", "--show-prefix") != b"\n":
        raise ValueError("run --working from the repository root")
    listing = read("ls-files", "-v", "--stage", "--others", "--exclude-standard", "-z")
    digest = hashlib.sha256(status_hash.encode())
    for item in listing.split(b"\0"):
        if not item:
            continue
        tracked = re.fullmatch(rb"H 100(?:644|755) [0-9a-f]+ 0\t(.+)", item, re.S)
        if not tracked and not item.startswith(b"? "):
            raise ValueError("unsupported index entry")
        digest.update(item + b"\0")
        try:
            digest.update(b"F" + file_digest(tracked[1] if tracked else item[2:]))
        except FileNotFoundError:
            if not tracked:
                raise
            digest.update(b"D")  # unstaged deletion
    return digest.hexdigest()


def snapshot(working=False):
    """Capture HEAD and status. Worker self-checks also bind raw file and index contents."""
    status, header, expired = capture([
        *GIT, "status", "--porcelain=v2", "--branch",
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
    state = {"head": oid.decode("ascii"), "dirty": dirty}
    if working:
        state["worktree_sha256"] = worktree_digest(status["sha256"])
    return state, fields[1]


def check(argv, timeout, *, expect_head=None, output_format="raw", working=False):
    result = dict(ok=False, exit=None, before=None, after=None)
    if working:
        result["working"] = True
    try:
        result["before"], branch = snapshot(working)
    except (OSError, ValueError):
        return 2, dict(result, error="git_before")
    if result["before"]["dirty"] and not working:
        return 2, dict(result, error="dirty_before")
    if expect_head and result["before"]["head"] != expect_head:
        return 2, dict(result, error="head_mismatch")
    summary = TestSummary(output_format) if output_format != "raw" else None
    try:
        stats, tail, expired = capture(argv, timeout, summary=summary)
    except OSError as exc:
        return 2, dict(result, error="process", errno=exc.errno)
    result.update(stats)
    try:
        result["after"], current = snapshot(working)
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
    if summary:
        counts, review = summary.finish(stats["exit"])
        result.update(format=output_format, tests=counts)
        if review or expired:
            result["review"] = "timeout" if expired else review
            result.setdefault("error", "tests_review")
    if "error" in result:
        result["tail"] = tail.decode("utf-8", "replace")
        return 124 if expired else 1, result
    result["ok"] = True
    return 0, result


def brief(result):
    if result["ok"]:
        result.update(result.pop("before"))
        del result["after"]
    return result


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate batch field")
    return fields


def batch_input(stream):
    """Validate the complete, explicitly supplied list before launching anything."""
    items = json.load(stream, object_pairs_hook=unique_fields)
    if not isinstance(items, list) or not items:
        raise ValueError("expected a nonempty JSON array")
    ids = set()
    for n, item in enumerate(items, 1):
        required = {"id", "cwd", "head", "argv"}
        if not isinstance(item, dict) or not required <= item.keys() <= required | {"format", "timeout"}:
            raise ValueError(f"invalid fields in check {n}")
        key, cwd, head, argv = (item[k] for k in ("id", "cwd", "head", "argv"))
        timeout = item.get("timeout", 300)
        if (not isinstance(key, str) or not re.fullmatch(r"[\w.-]{1,80}", key) or key in ids
                or not isinstance(cwd, str) or not os.path.isabs(cwd) or "\0" in cwd or not os.path.isdir(cwd)
                or not isinstance(head, str) or not re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", head)
                or item.get("format", "raw") not in ("raw", "node", "unittest")
                or type(timeout) is not int or not 1 <= timeout <= 3600
                or not isinstance(argv, list) or not argv
                or not all(isinstance(arg, str) and "\0" not in arg for arg in argv) or not argv[0].strip()
                or os.path.basename(argv[0]) in {"sh", "bash", "zsh", "dash", "ksh", "fish", "csh", "tcsh", "env"}):
            raise ValueError(f"invalid check {n}, supply distinct IDs and trusted direct argv")
        ids.add(key)
    return items


def batch(items):
    """Run in order, binding each command and both snapshots to its own directory."""
    results = {}
    original = os.open(".", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for item in items:
            try:
                os.chdir(item["cwd"])
            except OSError:
                code, result = 2, dict(ok=False, error="cwd")
            else:
                code, result = check(item["argv"], item.get("timeout", 300),
                                     expect_head=item["head"].lower(), output_format=item.get("format", "raw"))
            results[item["id"]] = brief(result)
            if code:
                break
    finally:
        try:
            os.fchdir(original)
        finally:
            os.close(original)
    return code, dict(ok=not code, items=results, pending=[v["id"] for v in items[len(results):]])


def interrupt(signum, frame):
    # Let capture's finally block clean up the separate process group on cancellation.
    raise SystemExit(128 + signum)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--batch", choices=("-",), help="Read a reviewed JSON array from stdin. Stop on failure.")
    parser.add_argument("--brief", action="store_true",
                        help="On success, show the identical snapshots once.")
    parser.add_argument("--working", action="store_true",
                        help="Worker self-check only. Allow stable uncommitted edits, never PM acceptance.")
    parser.add_argument("--expect-head", type=str.lower, metavar="SHA",
                        help="Refuse to launch unless HEAD matches this full commit ID.")
    parser.add_argument("--format", choices=("raw", "node", "unittest"), default="raw",
                        help="Require a consistent, complete test summary with all tests passing "
                             "for node or unittest. Counts do not verify coverage.")
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.expect_head is not None and not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", args.expect_head):
        parser.error("--expect-head requires a full 40- or 64-digit hexadecimal commit ID")
    if args.batch and sys.argv[1:] != ["--batch", "-"]:
        parser.error("use --batch - alone")
    if not args.batch and (len(args.command) < 2 or args.command[0] != "--" or not args.command[1]):
        parser.error("supply exactly one trusted check after --")
    if os.name != "posix" or not 1 <= args.timeout <= 3600:
        parser.error("requires POSIX and timeout of 1..3600 seconds")
    if any(k in os.environ for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
           "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR", "GIT_ALTERNATE_OBJECT_DIRECTORIES")):
        parser.error("remove Git repository and index overrides")
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGHUP, interrupt)
    if args.batch:
        try:
            items = batch_input(sys.stdin)
        except (ValueError, OSError, RecursionError) as exc:
            parser.error(str(exc))
        code, result = batch(items)
    else:
        code, result = check(args.command[1:], args.timeout, expect_head=args.expect_head,
                             output_format=args.format, working=args.working)
        if args.brief:
            brief(result)
    print(json.dumps(result, separators=(",", ":")))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
