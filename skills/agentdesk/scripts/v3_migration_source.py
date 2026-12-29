"""Read-only V2 handoff checks. Only the operator supplies the trusted old package."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys

from check_compatibility import CompatibilityError, compute_bundle_digest, _writable_bundle_paths
from validate_project import _frontmatter_scalars_from_text, _yaml_subset_mapping_from_text
from validate_runtime import _load_roles, _non_placeholder
from v3_git import ancestor, blob, commit, git
from v3_migration_history import returned
from v3_store import V2, detect, nonempty, parse, path_at, require, root_of


class _Quiet:
    """Do not print local routes, validator stdout or provider receipts."""

    @staticmethod
    def passed(message):
        pass

    @staticmethod
    def error(message):
        raise ValueError("V2 岗位表或证据格式错误，请用原包核验")


def _trusted(root, source, lock):
    # The project lock only constrains identity. It cannot select executable code.
    require(source.is_absolute() and not source.is_symlink(), "须显式指定可信 V2 原包的绝对目录")
    source = source.resolve(strict=True)
    trees = git(root, "worktree", "list", "--porcelain", "-z").split("\0")
    for item in trees:
        if item.startswith("worktree "):
            require(not source.is_relative_to(Path(item[9:]).resolve()), "拒绝执行项目工作树内的原包")
    manifest = path_at(source, "release-manifest.json")
    record = parse(manifest.read_text(encoding="utf-8"))
    require(record.get("release_status") == "stable" and lock.get("skill") == {
        "release": record.get("skill_release"), "source_commit": record.get("source_commit"),
        "bundle_sha256": record.get("bundle_sha256")}, "原包身份与 V2 项目锁不符")
    try:
        require(not _writable_bundle_paths(source)
                and compute_bundle_digest(source, manifest) == record["bundle_sha256"],
                "V2 原包可写或内容摘要不符")
    except CompatibilityError as exc:
        raise ValueError("V2 原包完整性检查失败") from exc
    return source


def _env():
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "PYTHON"))}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_OPTIONAL_LOCKS="0",
               GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1", GIT_NO_REPLACE_OBJECTS="1")
    return env


def _check_git(root):
    # Some original V2 scripts call plain "git status". Check local drivers
    # before allowing those queries, including conditional/worktree config.
    query = subprocess.run(
        ["git", "-C", str(root), "config", "--null", "--includes", "--get-regexp",
         r"^(core\.fsmonitor|filter\..*\.(clean|smudge|process))$"],
        env=_env(), stdin=subprocess.DEVNULL, capture_output=True, timeout=30,
    )
    require(query.returncode in (0, 1), "无法核对本机 Git 驱动")
    for row in filter(None, query.stdout.split(b"\0")):
        key, _, value = row.partition(b"\n")
        require(key == b"core.fsmonitor" and value.lower() in (b"false", b"0", b"off", b"no"),
                "V2 检查可能触发本机 Git 监视器或文件过滤器，请先核对配置")


def _run(root, source, name, *args):
    try:
        result = subprocess.run(
            [sys.executable, "-IB", source / "scripts" / (name + ".py"),
             "--project", root, *args], cwd=source, env=_env(), timeout=300,
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"无法运行原包 {name}.py") from exc
    require(result.returncode == 0, f"V2 {name}.py 校验失败，请用原包单独核验后再迁移")
    if name == "check_compatibility":
        require(parse(result.stdout).get("status") == "compatible", "V2 兼容检查存在警告或版本风险")
    if name == "adopt_legacy_project":
        require(parse(result.stdout).get("status") == "durable", "V2 首次认领未完成")


def _frozen(root, head, rel):
    raw = blob(root, head, rel)
    require(path_at(root, rel).read_bytes() == raw.encode("utf-8"), "V2 记录偏离提交，请先核对")
    return raw


def _mapping(text):
    if text.lstrip().startswith("{"):
        return parse(text)
    keys = re.findall(r"^([A-Za-z_]\w*):", text, re.M)
    require(len(keys) == len(set(keys)), "V2 记录存在重复键")
    return _yaml_subset_mapping_from_text(text, "V2", _Quiet())


def _idle(root, runtime):
    inbox = runtime / "inbox"
    require(not any(p.name != ".gitkeep" for p in inbox.iterdir()), "V2 本机收件箱存在未处理事项")
    lease = runtime / "pm-lease.yaml"
    if lease.exists():
        info = _mapping(lease.read_text(encoding="utf-8"))
        require(info.get("schema_version") == "agentdesk.pm-lease/v1"
                and nonempty(info.get("expires_at")), "V2 租约状态未知")
        expires = datetime.fromisoformat(info["expires_at"].replace("Z", "+00:00"))
        require(expires.tzinfo and expires <= datetime.now(timezone.utc), "请先停止 V2 调度，待原 PM 租约过期")
    for path in (root / "docs/pm/consultations").glob("*/consultation.yaml"):
        require(parse(path.read_text(encoding="utf-8")).get("state") in {"closed", "cancelled"},
                "V2 存在未关闭的咨询")


def _roles(root, source, head, runtime):
    _frozen(root, head, "docs/pm/ROLES.md")
    roles = {k: v.expected_title for k, v in _load_roles(root, _Quiet()).items()
             if v.status.lower() == "active"}
    require("PM" in roles, "V2 缺少 Active PM")
    path = runtime / "routes.yaml"
    routes = {}
    if path.exists():
        raw = parse(path.read_text(encoding="utf-8"))
        require(raw.get("schema_version") == "agentdesk.routes/v2"
                and isinstance(raw.get("routes"), dict), "V2 本机路由格式错误")
        for role, route in raw["routes"].items():
            require(isinstance(route, dict), "V2 岗位路由不是对象")
            if route.get("status") == "unbound" and not route.get("thread_id"):
                continue
            require(role in roles and route.get("transport") == "codex"
                    and route.get("status") == "verified", "V2 含未对账的本机岗位，请先复核")
            routes[role] = {k: route.get(field) for k, field in (
                ("id", "thread_id"), ("title", "actual_title"), ("hostId", "host_id"), ("cwd", "worktree"))}
        if routes:
            _run(root, source, "validate_runtime", *["--role-id=" + k for k in routes])
    return roles, routes


def _task(root, head, task):
    tid = task["task_id"]
    state = task["state"]
    require(state not in {"dispatched", "in_progress", "review_ready", "accepted"}
            and task.get("current_dispatch") is None and not task.get("blocked_attempt_valid")
            and task.get("resume_state") not in {"accepted", "review_ready", "in_progress", "dispatched"}
            and task.get("integration_state") != "failed", f"{tid} 仍在执行、验收或待集成，请先在 V2 关闭")
    if state == "integrated":
        require(ancestor(root, task["integrated_commit"], head), f"{tid} 集成提交不在当前基线")
        if task["integration_state"] == "not_applicable":
            require(ancestor(root, task["accepted_commit"], head), f"{tid} 已验收提交不在当前基线")
    rel = task["task_card_path"]
    current = _frozen(root, head, rel)
    frozen = task.get("task_card_commit")
    if frozen:
        require(ancestor(root, frozen, head) and blob(root, frozen, rel) == current,
                f"{tid} 任务卡与冻结版本不同")
    return current


def retained_report(root, base, path, sha):
    require(re.fullmatch(r"docs/pm/reports/TC-[0-9]{3,}-r[1-9][0-9]*-a[1-9][0-9]*\.md", path)
            and blob(root, sha, path) == blob(root, base, path), "报告与交接基线不一致")
    require(git(root, "for-each-ref", "--contains=" + sha, "--count=1", "--format=%(refname)",
                "refs/heads", "refs/remotes", "refs/tags"), "报告提交缺少可恢复的分支或标签")


def _transport(root, head, ledger, runtime, counts=None, reports=None):
    """Correlate each intent with a closed Git dispatch. Never infer receipt from delivery."""
    receipts = runtime / "transport-receipts.yaml"
    sent, callbacks = {}, {}
    if receipts.exists():
        data = parse(receipts.read_text(encoding="utf-8"))
        sent, callbacks = data.get("dispatch_receipts"), data.get("callback_receipts")
        require(data.get("schema_version") == "agentdesk.transport-receipts/v1"
                and isinstance(sent, dict) and isinstance(callbacks, dict), "V2 回执格式错误")
    closed = {}
    for task in ledger["tasks"]:
        if not task.get("report_commit"):
            continue
        report = _frontmatter_scalars_from_text(
            blob(root, task["report_commit"], task["report_path"]), "report", _Quiet())
        require(nonempty(report.get("dispatch_id")) and nonempty(report.get("callback_id"))
                and report["dispatch_id"] not in closed,
                "V2 交付派单标识缺失或重复")
        closed[report["dispatch_id"]] = (task, report)

    ids, dispatch_ids, callback_ids = set(), set(), set()
    missing = history = 0
    matched = set()
    for path in (root / "docs/pm/outbox").iterdir():
        if path.name == ".gitkeep":
            continue
        require(path.is_file() and path.suffix == ".yaml", "V2 outbox 含未知文件")
        rel = path.relative_to(root).as_posix()
        raw = _frozen(root, head, rel)
        msg = _mapping(raw)
        key, mid = msg.get("dispatch_id"), msg.get("message_id")
        require(msg.get("schema_version") == "agentdesk.outbox-message/v2"
                and msg.get("message_type") == "task.dispatch" and nonempty(mid) and mid not in ids
                and nonempty(key) and key not in dispatch_ids, "V2 outbox 存在重复、未关闭或无法追溯的派单")
        ids.add(mid)
        dispatch_ids.add(key)
        if key in closed:
            task, report = closed.pop(key)
        else:
            try:
                task, report = returned(root, head, ledger, rel, raw, _Quiet())
                history += 1
            except (KeyError, TypeError, AttributeError) as exc:
                raise ValueError("V2 outbox 对应的历史证据异常") from exc
        require(task["report_path"] not in matched, "V2 交付报告重复")
        retained_report(root, head, task["report_path"], task["report_commit"])
        if reports is not None:
            reports[task["report_path"]] = task["report_commit"]
        matched.update((task.get("report_path"), task.get("acceptance_path")))
        role = msg.get("destination_role_id")
        require(role == report.get("role_id") and all(
            msg.get(k) == task[k] == report.get(k) for k in ("task_id", "revision", "attempt")),
            "V2 outbox 与原始交付身份不符")
        cid = report.get("callback_id")
        require(cid not in callback_ids, "V2 历史回调标识重复")
        callback_ids.add(cid)
        if key not in sent and cid not in callbacks:
            require(task["state"] in {"integrated", "cancelled", "superseded"}
                    or ledger["adoption_level"] == "lite", "V2 非终态派单缺少运行回执")
            missing += 1
            continue
        d, c = sent.pop(key, None), callbacks.pop(cid, None)
        require(isinstance(d, dict) and isinstance(c, dict)
                and d.get("dispatch_id") == c.get("dispatch_id") == key and d.get("message_id") == mid
                and d.get("role_id") == role == c.get("source_role_id") and c.get("destination_role_id") == "PM"
                and _non_placeholder(d.get("provider_receipt")) and _non_placeholder(d.get("sent_at"))
                and d.get("status") == "acknowledged" and _non_placeholder(d.get("acknowledged_at"))
                and c.get("callback_id") == cid and c.get("status") == "received"
                and _non_placeholder(c.get("provider_receipt")) and _non_placeholder(c.get("received_at"))
                and _non_placeholder(d.get("source_thread_id")) and _non_placeholder(d.get("destination_thread_id"))
                and d["source_thread_id"] == c.get("destination_thread_id")
                and d["destination_thread_id"] == c.get("source_thread_id")
                and d["source_thread_id"] != d["destination_thread_id"],
                "V2 派单或回调回执尚未闭合，请先按旧协议对账")
    require(not (closed or sent or callbacks), "V2 存在无对应 outbox 的交付或回执")
    for folder in ("reports", "acceptances"):
        for doc in (root / "docs/pm" / folder).glob("TC-*-r*-a*.md"):
            require(doc.relative_to(root).as_posix() in matched, "V2 有未匹配派单的交付或验收记录")
    if counts is not None:
        counts.update(dispatches=len(dispatch_ids), returned_history=history, receipt_pairs=len(dispatch_ids) - missing)
    return [f"{missing} 条 V2 历史派单没有传输回执，未验证实际消息送达和回调"] if missing else []


def legacy_parent(root, head):
    """Recognize the first pin of an existing V2 ledger, never presume its original release."""
    pins = git(root, "log", "--first-parent", "--no-renames", "--diff-filter=A",
               "--format=%H", head, "--", V2).splitlines()
    require(len(pins) == 1, "V2 曾有版本锁或缺少完整历史，无法确认首次认领")
    pin = pins[0]
    parents = git(root, "rev-list", "--parents", "-1", pin, "--").split()[1:]
    for parent in parents:
        if (git(root, "ls-tree", parent, "--", "docs/pm/state/tasks.yaml")
                and not git(root, "ls-tree", parent, "--", V2)):
            require(len(parents) == 1, "V2 首次认领须为单独提交")
            require(not git(root, "log", "-1", "--format=%H", parent, "--", V2),
                    "V2 曾有版本锁，不能当作首次认领")
            require(blob(root, parent, "docs/pm/state/tasks.yaml") ==
                    blob(root, pin, "docs/pm/state/tasks.yaml"), "首次认领改变了原账本")
            if pin != head:
                require(git(root, "diff", "--name-only", "--no-renames", parent, pin, "--") == V2
                        and blob(root, pin, V2) == blob(root, head, V2),
                        "历史首次认领包含其他变更或锁已变化，需单独复核")
            return parent
    return None


def runtime_digest(runtime):
    h = hashlib.sha256()
    for path in sorted(runtime.rglob("*")):
        require(not path.is_symlink() and (path.is_dir() or path.is_file()), "V2 私有记录类型变化")
        h.update(path.relative_to(runtime).as_posix().encode() + b"\0")
        h.update(b"D" if path.is_dir() else b"F" + hashlib.sha256(path.read_bytes()).digest())
    return h.hexdigest()


def inspect_v2(root: Path, source: Path) -> dict:
    """Validate a frozen V2 snapshot. The result contains private routes; never persist it wholesale."""
    root = root_of(root)
    _check_git(root)
    require(detect(root)["protocol"] == "v2", "仅迁移已锁定的 V2 项目")
    head = commit(root)
    lock = parse(_frozen(root, head, V2))
    source = _trusted(root, Path(source), lock)
    runtime = path_at(root, ".agentdesk/runtime")
    for folder in (path_at(root, "docs/pm"), runtime):
        require(folder.is_dir() and all(not p.is_symlink() and (p.is_dir() or p.is_file())
                                      for p in folder.rglob("*")), "V2 记录目录缺失或含特殊文件")
    private = runtime_digest(runtime)
    raw = _frozen(root, head, "docs/pm/state/tasks.yaml")
    ledger = parse(raw)
    legacy = legacy_parent(root, head)
    _run(root, source, "check_compatibility", "--operation", "write", "--require-clean", "--json")
    _run(root, source, "check_compatibility", "--operation", "migrate", "--json")
    if legacy and git(root, "rev-list", "--parents", "-1", head, "--").split()[1:] == [legacy]:
        # The fenced verifier also checks the original writer, views and strict project validation.
        _run(root, source, "adopt_legacy_project", "--verify-prepared", "--expected-head", legacy,
             "--expected-state-sha256", hashlib.sha256(raw.encode()).hexdigest(), "--json")
    else:
        _run(root, source, "validate_project")
        _run(root, source, "render_views", "--check")
    if (root / "docs/pm/consultations").exists():
        _run(root, source, "validate_consultations")
    _idle(root, runtime)
    roles, routes = _roles(root, source, head, runtime)
    cards = {t["task_id"]: _task(root, head, t) for t in ledger["tasks"]}
    transport, reports = {}, {}
    warnings = _transport(root, head, ledger, runtime, transport, reports)
    require(commit(root) == head and runtime_digest(runtime) == private, "V2 基线或本机记录已变化，请重新评估")
    return dict(ledger=ledger, cards=cards, roles=roles, release=lock["skill"]["release"],
                routes=routes, warnings=warnings, transport=transport, legacy=legacy, private=private,
                reports=reports)
