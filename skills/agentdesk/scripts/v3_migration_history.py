"""Read a superseded V2 attempt without reviving it or inheriting its authority."""
from __future__ import annotations

import re

from validate_project import _validate_task_dispatch_outbox, _validate_task_dispatched_event
from v3_git import ancestor, blob, git
from v3_migration_map import _frontmatter, parse_card
from v3_store import nonempty, parse, path_at, require

STATE = "docs/pm/state/tasks.yaml"


def _added(root, head, rel):
    # Ignore side branches. An old file edited, deleted or reintroduced on the
    # control branch is ambiguous, even if its latest content looks plausible.
    history = git(root, "log", "--first-parent", "--no-renames", "--format=%H", "-2",
                  head, "--", rel).splitlines()
    require(len(history) == 1, "V2 历史派单证据缺失或曾改写")
    return history[0]


def _at(root, rev, rel):
    text = blob(root, rev, rel)
    require(path_at(root, rel).read_bytes() == text.encode(), "V2 历史证据与原提交不符")
    return text


def _row(ledger, key):
    rows = ledger.get("tasks")
    require(isinstance(rows, list) and all(isinstance(t, dict) for t in rows), "V2 历史台账格式异常")
    matches = [t for t in rows if t.get("task_id") == key]
    require(len(matches) == 1, "V2 outbox 对应的历史任务缺失或重复")
    return matches[0]


def _matches(obj, **fields):
    require(isinstance(obj, dict) and all(k in obj and type(obj[k]) is type(v) and obj[k] == v
                                          for k, v in fields.items()), "V2 历史返工证据不一致")


def _document(text):
    return parse(text) if text.lstrip().startswith("{") else _frontmatter(text.splitlines())


def _events(root, head, key):
    result = {}
    for path in (root / "docs/pm/events").glob("*.yaml"):
        text = path.read_text(encoding="utf-8")
        if key not in text and "\\" not in text:
            continue
        event = _document(text)
        kind = event.get("event_type")
        if event.get("dispatch_id") != key:
            continue
        require(kind not in {"DELIVERY_ACCEPTED", "CHANGE_INTEGRATED"}, "退回轮次含冲突的验收或集成记录")
        if kind in {"TASK_DISPATCHED", "DELIVERY_SUBMITTED", "DELIVERY_RETURNED"}:
            require(kind not in result, "V2 历史返工事件重复")
            rel = path.relative_to(root).as_posix()
            rev = _added(root, head, rel)
            require(_at(root, rev, rel) == text, "V2 历史事件已变化")
            result[kind] = dict(path=rel, values=event, rev=rev)
    require(len(result) == 3, "V2 历史返工事件不完整")
    return (result[k] for k in ("TASK_DISPATCHED", "DELIVERY_SUBMITTED", "DELIVERY_RETURNED"))


def returned(root, head, ledger, rel, raw, quiet):
    """Match an extra outbox only to a durable, previously rejected delivery."""
    msg = _document(raw)
    tid, rev, attempt = (msg.get(k) for k in ("task_id", "revision", "attempt"))
    require(nonempty(tid) and re.fullmatch(r"TC-[0-9]{3,}", tid)
            and type(rev) is int and type(attempt) is int and min(rev, attempt) > 0,
            "V2 历史派单身份异常")
    current = _row(ledger, tid)
    require((rev, attempt) < (current["revision"], current["attempt"]),
            "V2 outbox 未对应更早的已退回轮次")
    key = msg["dispatch_id"]
    sent, submitted, rejected = _events(root, head, key)
    first, review, end = sent["rev"], submitted["rev"], rejected["rev"]
    require(len({first, review, end}) == 3 and ancestor(root, first, review)
            and ancestor(root, review, end) and first == _added(root, head, rel)
            and _at(root, first, rel) == raw, "V2 历史派单、交付或退回提交顺序异常")

    def row(sha):
        old = parse(blob(root, sha, STATE))
        _matches(old, schema_version="agentdesk.tasks/v2", project_id=ledger["project_id"])
        return _row(old, tid)

    def parent(sha):
        parents = git(root, "rev-list", "--parents", "-1", sha, "--").split()
        require(len(parents) == 2, "V2 历史提交的父状态不唯一")
        return parents[1]

    _matches(row(parent(first)), state="ready", revision=rev, attempt=attempt - 1,
             current_dispatch=None)
    task = row(end)
    identity = dict(task_id=tid, revision=rev, attempt=attempt)
    report_path = f"docs/pm/reports/{tid}-r{rev}-a{attempt}.md"
    card_path, card_sha = task["task_card_path"], task["task_card_commit"]
    common = dict(identity, report_path=report_path, task_card_path=card_path, task_card_commit=card_sha)
    delivery = dict(common, report_commit=task["report_commit"], implementation_commit=task["implementation_commit"])
    _matches(task, **delivery, state="returned", delivery_state="rejected", current_dispatch=None,
             accepted_commit=None, integrated_commit=None)
    start = row(first)
    _matches(start, **common, state="dispatched")
    dispatch = start["current_dispatch"]
    _matches(dispatch, dispatch_id=key, role_id=msg.get("destination_role_id"))
    for sha in {review, parent(end)}:
        _matches(row(sha), **delivery, state="review_ready", delivery_state="submitted",
                 current_dispatch=dispatch)
    _validate_task_dispatch_outbox(dict(path=rel, values=msg), sent, task, dispatch,
                                   dispatch["model_selection"], tid, quiet)
    _validate_task_dispatched_event(sent, task, dispatch, raw.encode(), tid, quiet)

    role, base = dispatch["role_id"], dispatch["base_commit"]
    require(nonempty(role) and role != "PM" and nonempty(card_path)
            and card_path.startswith(f"docs/pm/tasks/{tid}-r{rev}-")
            and ancestor(root, card_sha, first) and ancestor(root, base, task["implementation_commit"])
            and ancestor(root, task["implementation_commit"], task["report_commit"])
            and parent(task["report_commit"]) == task["implementation_commit"],
            "V2 历史任务卡或交付提交不可追溯")
    card = parse_card(_at(root, card_sha, card_path))
    _matches(card, schema_version="agentdesk.task-card/v2", task_id=tid, revision=rev,
             role_id=role, base_commit=base)
    # The original report commit can live on a retained worker branch. A cherry-
    # picked copy on main is evidence only when the bytes are identical.
    report = parse_card(_at(root, task["report_commit"], report_path))
    _matches(report, **identity, schema_version="agentdesk.delivery-report/v2",
             dispatch_id=key, report_path=report_path, role_id=role, base_commit=base,
             implementation_commit=task["implementation_commit"], delivery_status="completed",
             report_commit=None, branch=dispatch["branch"], executor_model=dispatch["model_selection"])
    callback = report.get("callback_id")
    require(nonempty(callback) and report.get("callback_destination_role_id", "PM") == "PM",
            "V2 历史返工回调身份异常")
    for event, kind, before, after in ((submitted, "DELIVERY_SUBMITTED", "in_progress", "review_ready"),
                                       (rejected, "DELIVERY_RETURNED", "review_ready", "returned")):
        _matches(event["values"], **identity, schema_version="agentdesk.state-event/v2",
                 event_type=kind, from_state=before, to_state=after, source_message_id=callback)
    _matches(rejected["values"], actor_role_id="PM")
    acceptance = task["acceptance_path"]
    require(nonempty(acceptance) and re.fullmatch(
        rf"docs/pm/acceptances/{tid}-r{rev}-a{attempt}-review[1-9][0-9]*\.md", acceptance)
        and _added(root, head, acceptance) == end, "V2 退回验收记录缺失或已改写")
    decision = parse_card(_at(root, end, acceptance))
    _matches(decision, **identity, schema_version="agentdesk.acceptance/v2", decision="returned",
             reviewed_dispatch_id=key, role_id=role, reviewer_role_id="PM", base_commit=base,
             implementation_commit=task["implementation_commit"], report_commit=task["report_commit"],
             accepted_commit=None)
    return task, report
