"""V3 task rules. Phase is derived; each task owns its immutable attempts."""
from __future__ import annotations

import re
import secrets
from collections import Counter
from v3_git import ancestor, blob, commit, git, overlap, paths_ok, verify_delivery
from v3_store import (ID, now, nonempty, parse, public, report_path,
                      require, strings, task_path)

SPEC = {"goal", "role", "paths", "accept", "checks", "depends", "blocked", "risk",
        "surfaces", "kind", "model_policy", "request"}


def spec_ok(spec, roles, tasks):
    require(set(spec) <= SPEC, "未知任务字段 " + str(sorted(set(spec) - SPEC)))
    require(spec["role"] in roles and spec["role"] != "PM", "需要已配置的独立 Worker")
    require(nonempty(spec["goal"]) and strings(spec["accept"]) and spec["accept"], "缺少目标或验收标准")
    paths_ok(spec["paths"])
    if spec.get("blocked"):
        paths_ok(spec["blocked"])
    for key in ("checks", "depends", "surfaces", "blocked"):
        items = spec.get(key, [])
        require(strings(items) and len(set(items)) == len(items), key + " 应为不重复的字符串数组")
    require(spec["checks"] and all(re.fullmatch(r"[A-Za-z0-9_.-]+", c)
                                   for c in spec["checks"]), "请提供受控检查 ID")
    require(spec.get("risk", "routine") in ("routine", "elevated", "owner"), "未知风险级别")
    require(spec.get("kind", "code") in ("code", "qa"), "未知任务类型")
    for key in spec.get("depends", []):
        require(ID.fullmatch(key) and key in tasks, "前置任务不存在 " + key)
    public(spec)


def latest(t):
    runs = t["runs"]
    return runs[-1] if runs and runs[-1]["revision"] == t["revision"] else {}


def ack(data, run):
    return data.get("acks", {}).get(run.get("ticket"))


def phase(t, data):
    if t.get("closed"):
        return t["closed"]["decision"]
    run = latest(t)
    if run.get("integration"):
        return "done"
    if run.get("review"):
        return "integrating" if run["review"]["decision"] == "accept" else "ready"
    if run.get("delivery"):
        return "review"
    if ack(data, run):
        return "working"
    return "ready"


def active(t):
    run = latest(t)
    return bool(run and not t.get("closed") and not run.get("review"))


def reasons(root, head, t, tasks):
    spec = t["spec"]
    result = []
    if t.get("hold"):
        result.append(t["hold"]["reason"])
    for key in spec.get("depends", []):
        other = tasks[key]
        if phase(other, {}) != "done" or not ancestor(root, latest(other)["integration"]["baseline"], head):
            result.append("等待集成 " + key)
    for key, other in tasks.items():
        if key == t["id"] or not (active(other) or phase(other, {}) == "integrating"):
            continue
        ref = other["spec"]
        if active(other) and spec["role"] == ref["role"]:
            result.append("岗位忙 " + key)
        elif overlap(spec["paths"], ref["paths"]) or set(spec.get("surfaces", [])) & set(ref.get("surfaces", [])):
            result.append("范围冲突 " + key)
    return result


def spec_frozen(root, t):
    run = latest(t)
    old = parse(blob(root, run["base"], task_path(t["id"])))
    require(old["spec"] == t["spec"] and old["revision"] == t["revision"]
            and old["runs"] == t["runs"][:-1], "任务版本或历史漂移，请恢复")


def prepare(root, head, t, tasks, fields, roles):
    require(not active(t) and phase(t, {}) == "ready", "已派发或当前不允许派发")
    blockers = reasons(root, head, t, tasks)
    require(not blockers, "，".join(blockers))
    for key in t["spec"].get("depends", []):
        accepted(root, head, tasks[key], roles, integrated=True)
    require(set(fields) <= {"approval", "rollback"}, "只接受本轮专项审批与回滚依据")
    if t["spec"].get("risk", "routine") != "routine":
        require(all(nonempty(fields.get(k)) for k in ("approval", "rollback")), "需要本轮审批与回滚依据")
        for old in tasks.values():
            require(not any(r.get("approval") == fields["approval"] for r in old["runs"]), "不得复用审批")
    ticket = "{}-r{}-a{}-{}".format(t["id"], t["revision"], len(t["runs"]) + 1, secrets.token_hex(8))
    t["runs"].append(dict(fields, ticket=ticket, revision=t["revision"], base=head, prepared=now()))


def checks_ok(spec, checks, passed=False):
    require(isinstance(checks, dict) and set(spec["checks"]) == set(checks), "请逐项提供任务规定的检查结果")
    for key, v in checks.items():
        require(isinstance(v, str) and re.fullmatch(r"(pass|fail|skip|flaky):\s*\S.*", v),
                f"{key} 结果须含 pass/fail/skip/flaky 和证据")
        require(not passed or v.startswith("pass:"), f"未通过 {key}，不能验收")


def report_ok(t, obj):
    require(set(obj) == {"summary", "checks", "evidence", "model", "risks"}, "交付字段不完整或含额外字段")
    require(nonempty(obj["summary"]) and nonempty(obj["model"]) and strings(obj["risks"]), "请提供结果、执行模型和风险")
    require(strings(obj["evidence"]) and len(obj["evidence"]) == len(t["spec"]["accept"]), "请按顺序逐项附验收证据")
    checks_ok(t["spec"], obj["checks"])
    public(obj)


def make_report(t, sha, obj):
    report_ok(t, obj)
    run = latest(t)
    return {"task": t["id"], "revision": t["revision"], "role": t["spec"]["role"],
            "ticket": run["ticket"], "base": run["base"], "implementation": sha, "result": obj}


def inspect_report(root, t, sha):
    spec = t["spec"]
    impl, raw, paths = verify_delivery(root, latest(t)["base"], sha, report_path(t),
                                      spec["paths"], spec.get("blocked", []))
    obj = parse(raw)
    require(obj == make_report(t, impl, obj["result"]), "交付不属于当前任务、岗位、基线或执行轮次")
    require(spec.get("kind") != "qa" or not paths, "只读 QA 不得包含代码改动")
    return impl, paths, obj["result"]


def review(root, t, obj, roles):
    run = latest(t)
    d = run["delivery"]
    require(nonempty(obj["reason"]) and obj["decision"] in ("accept", "return"), "需要验收决定与理由")
    require(set(obj) <= {"reason", "decision", "checks", "peer"}, "验收字段无效")
    impl, _, results = inspect_report(root, t, d["report"])
    require(impl == d["implementation"], "审查对象已变化")
    if obj["decision"] == "accept":
        checks_ok(t["spec"], results["checks"], True)
        checks_ok(t["spec"], obj["checks"], True)
        if t["spec"].get("risk", "routine") != "routine":
            peer = obj.get("peer", {})
            require(peer.get("role") in roles and peer["role"] not in ("PM", t["spec"]["role"])
                    and peer.get("implementation") == impl and nonempty(peer.get("evidence")),
                    "需独立复核岗位对本次实现的证据")
    elif "checks" in obj:
        checks_ok(t["spec"], obj["checks"])
    run["review"] = dict(obj, reviewer="PM", at=now(), report=d["report"])


def accepted(root, head, t, roles, *, impl=None, integrated=False):
    run = latest(t)
    if impl is None:
        spec_frozen(root, t)
        impl, files, result = inspect_report(root, t, run["delivery"]["report"])
        require(len(files) == run["delivery"]["files"], "文件数不符")
        checks_ok(t["spec"], result["checks"], True)
    require(run["delivery"]["implementation"] == impl and ancestor(root, impl, head),
            "目标基线尚未包含已验收的实现，禁止解锁后续任务")
    review = run["review"]
    require(review["reviewer"] == "PM" and review["decision"] == "accept"
            and review["report"] == run["delivery"]["report"] and nonempty(review["reason"]),
            "缺少针对本次报告的 PM 验收")
    checks_ok(t["spec"], review["checks"], True)
    if t["spec"].get("risk", "routine") != "routine":
        peer = review["peer"]
        require(nonempty(run["approval"]) and nonempty(run["rollback"])
                and peer["role"] in roles and peer["role"] not in ("PM", t["spec"]["role"])
                and peer["implementation"] == impl and nonempty(peer["evidence"]),
                "缺少专项审批、回滚或独立复核依据")
    if integrated:
        integration = run["integration"]
        baseline = integration["baseline"]
        require(nonempty(integration["evidence"]) and ancestor(root, impl, baseline)
                and ancestor(root, baseline, head), "集成证据缺失或实现、集成基线、HEAD 不在同一祖先链")
    require(not ancestor(root, run["delivery"]["report"], head), "控制分支混入报告提交")


def candidate_reports(root, t):
    """Discovery only. Never turn a branch tip, timeout or chat message into acceptance."""
    path = report_path(t)
    found = git(root, "log", "--all", "--format=%H", "--diff-filter=A", "--", path)
    return sorted(set(found.splitlines()))


def source_ok(root, run, data, sha):
    seen = ack(data, run)
    if not seen:
        return False
    try:
        return ancestor(root, sha, commit(root, seen["branch"]))
    except ValueError:
        return False


def _recover_delivery(root, head, t, data, row):
    """Refine only the read-only action. A candidate never changes task phase."""
    run = latest(t)
    try:
        if run.get("delivery"):
            spec_frozen(root, t)
            impl, paths, _ = inspect_report(root, t, row["report"])
            require(impl == row["implementation"] and len(paths) == run["delivery"]["files"],
                    "已收取实现或文件数不符")
            require(not ancestor(root, row["report"], head), "控制历史混入报告，保全现场")
            if row["action"] == "review":
                row["next"] = "独立复核"
            else:
                # Reachability alone is never evidence of a successful regression.
                row["contains_implementation"] = ancestor(root, impl, head)
                row["next"] = ("核实代码与组合回归，勿重复合并" if row["contains_implementation"]
                               else "核对授权与未合入实现")
            return
        candidates = candidate_reports(root, t)
        row.update(base=run["base"], candidates=candidates)
        if not candidates:
            row["next"] = "核对原派发及进展，勿重派"
            return
        require(len(candidates) == 1, "报告冲突，不能自动选取")
        spec_frozen(root, t)
        inspect_report(root, t, candidates[0])
        pending = data.get("callbacks", {}).get(run["ticket"])
        if pending is not None:
            require(pending["report"] == candidates[0], "本机回调与候选报告冲突")
            row.update(action="verify_callback", next="核实原回调及提交现场，禁止覆盖回执")
        elif source_ok(root, run, data, candidates[0]):
            row.update(action="pickup", next="核实后收取")
        else:
            row.update(action="verify_source", next="核实原分支来源，勿重派")
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        row.update(action="investigate", error=str(e), next="保留现场排查，勿重派")


def summary(root, head, tasks, data, recover=False, full=False, brief=False):
    rows = []
    counts = Counter()
    terminal = ("done", "cancelled", "superseded")
    for key, t in tasks.items():
        state = phase(t, data)
        counts[state] += 1
        if state in terminal and (brief or not full and len(tasks) > 20):
            continue
        run = latest(t)
        spec = t["spec"]
        row = {"id": key, "role": spec["role"]}
        if not brief:
            row.update(state=state, goal=spec["goal"])
        if state not in terminal:
            if spec.get("risk", "routine") != "routine":
                row["risk"] = spec["risk"]
            if "model_policy" in spec:
                row["check_model"] = True
        if active(t) and not run.get("delivery"):
            row["ticket"] = run["ticket"]
            started = ack(data, run)
            row["action"] = "working" if started else "reserved"
            if not started:
                row["next"] = "核实原票据，勿重派"
            row["transport"] = "started" if started else (
                "sent" if data.get("sent", {}).get(run["ticket"]) else "unconfirmed")
            if recover:
                _recover_delivery(root, head, t, data, row)
        elif state == "ready":
            row["wait"] = reasons(root, head, t, tasks)
            if row["wait"]:
                row["action"] = "waiting"
            elif "risk" in row:
                row["action"] = "approval"
            else:
                row["action"] = "verify_model" if "check_model" in row else "dispatch"
        elif state in ("review", "integrating"):
            row.update(report=run["delivery"]["report"], implementation=run["delivery"]["implementation"])
            row["action"] = "review" if state == "review" else "integrate"
            if recover:
                _recover_delivery(root, head, t, data, row)
        if t.get("hold"):
            row["hold"] = t["hold"]
            if not t.get("closed"):
                row.update(action="held", next="核实解除条件后再恢复")
        rows.append(row)
    actions = Counter(r["action"] for r in rows if "action" in r)
    used = {t["spec"].get("request") for t in tasks.values()}
    result = {"actions": dict(actions), "tasks": rows,
              "requests": [k for k in data.get("requests", {}) if k not in used]}
    if brief:
        result["closed"] = {s: counts[s] for s in terminal if counts[s]}
    else:
        # Preserve the legacy count, which includes tasks needing approval or model checks.
        ready = sum(actions[k] for k in ("dispatch", "approval", "verify_model"))
        result.update(counts=dict(counts), ready_without_wait=ready, held=actions["held"])
    if recover:
        result.update(local_records=bool(data.get("routes")), recheck=sorted({"PM"} | {r["role"] for r in rows if "action" in r}),
                      dirty=bool(git(root, "status", "--porcelain=v1")), reason="仅诊断，恢复派发前先核对真实会话与授权")
    return result
