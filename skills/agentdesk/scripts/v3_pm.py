"""Bounded PM operations. No message transport, model decisions, merge or cleanup."""
from __future__ import annotations

import os
from pathlib import Path
import secrets
import subprocess
from copy import copy, deepcopy

import v3_runtime as rt
from v3_git import git, ancestor, commit
from v3_inspect import inspect
from v3_store import (PROJECT, PROTOCOL, clean, detect, encode, identity, nonempty, now, preserve,
                      require, save, task_path, validate_roles)
from v3_tasks import (ack, active, accepted, candidate_reports, latest, phase, prepare, reasons,
                      source_ok, spec_frozen, spec_ok)


def new_task(tasks, roles, data, spec):
    spec_ok(spec, roles, tasks)
    if "request" in spec:
        ref = spec["request"]
        require(data["requests"][ref]["role"] == spec["role"] and
                not any(t["spec"].get("request") == ref for t in tasks.values()),
                "请求已受理或岗位不一致")
    key = "T{:03d}".format(1 + max((int(k[1:]) for k in tasks), default=0))
    return dict(id=key, runs=[], revision=1, spec=spec)


def route(root, config, data, role, meta):
    require(set(meta) == {"id", "title", "hostId", "cwd"} and
            meta["title"] == config["roles"][role], "请传经宿主核验的四项岗位元数据")
    old = data.get("routes", {}).get(role)
    require(not old or (old["thread"], old["host"], old["cwd"]) ==
            (meta["id"], meta["hostId"], meta["cwd"]), "岗位变更请先单独核实并绑定")
    rt.bind(root, data, role, meta["title"], meta["id"], meta["hostId"], meta["cwd"])
    data["routes"][role]["observed"] = now()


def bootstrap(root, a, obj, change):
    """Validate the entire new project plan before the first write."""
    require(detect(root)["protocol"] == "new", "已有项目须复核状态，不能重复初始化")
    project, pm = obj["project"], obj["pm"]
    require(set(project) == {"goal", "roles"} and nonempty(project["goal"]), "需要项目目标与岗位表")
    validate_roles(project["roles"])
    require(pm["id"] == a.session, "必须由真实 PM 本人绑定")
    config = dict(protocol=PROTOCOL, package=identity(), id=secrets.token_hex(16),
                  branch=git(root, "symbolic-ref", "HEAD"), **project)
    encode(config)
    data = {}
    route(root, config, data, "PM", pm)
    return plan(root, commit(root), config, {}, data, a, obj, change, new=True)


def plan(root, head, config, tasks, data, a, obj, change, new=False):
    fields = {"head", "tasks"} | ({"project", "pm"} if new else set())
    require(set(obj) - {"stage"} == fields and head == obj["head"], "计划字段或基线不符，先 recover，禁止盲重试")
    require(isinstance(obj["tasks"], list) and obj["tasks"], "需要非空 tasks 数组")
    clean(root)
    batch = []
    # Preflight in memory, including direct requests and dependencies within this batch.
    for spec in obj["tasks"]:
        t = new_task(tasks, config["roles"], data, spec)
        encode(t)
        tasks[t["id"]] = t
        batch.append(t)
    rows = []
    for t in batch:
        spec = t["spec"]
        row = {"id": t["id"], "role": spec["role"]}
        wait = reasons(root, head, t, tasks)
        if spec.get("risk", "routine") != "routine" or "model_policy" in spec:
            wait.append("单独核实审批或模型后 dispatch")
        if wait:
            row["wait"] = wait
        else:
            for key in spec.get("depends", []):
                accepted(root, head, tasks[key], config["roles"], integrated=True)
            # Mark this role and scope reserved for later preflight rows only.
            t["runs"].append({"revision": 1})
        rows.append(row)
    for t in batch:
        t["runs"].clear()
    # Caller supplies live role metadata, never task numbers or tickets. A new
    # reservation requires a new branch, so verify its authorized starting point.
    targets = obj.get("stage")
    ready = [r for r in rows if "wait" not in r]
    if "stage" in obj:
        require(isinstance(targets, dict) and targets and len(targets) == len(ready)
                and set(targets) == {r["role"] for r in ready}, "stage 须逐一列出本批可派岗位")
        staged = deepcopy(data)
        for role, item in targets.items():
            require(isinstance(item, dict) and set(item) in ({"meta", "from"}, {"meta", "reuse"}),
                    "计划准备须传 meta 和 from 或 reuse")
            _, _, branch = check_tree(root, head, config, tasks, data, staged, role, item)
            require(not branch or "reuse" in item, "新计划仅支持新 detached 树或已审查的原分支")
    if not a.apply:
        return {"preview": rows, "head": head}

    def apply(base):
        result = reserve(root, base, config, tasks, batch, rows)
        if targets:
            jobs = {r["id"]: dict(targets[r["role"]], ticket=r["ticket"]) for r in ready}

            def offer(state, key, ticket):
                args = copy(a)
                args.command, args.key, args.ticket = "offer", key, ticket
                return change(root, result["head"], config, tasks, state, args, {})["message"]

            result.update(stage(root, result["head"], config, tasks, data, jobs, offer))
        return result

    if new:
        # This fresh ID is unreachable by other Skill writers until the project commit.
        with rt.lock(root, config["id"]):
            require(git(root, "symbolic-ref", "HEAD") == config["branch"], "控制分支变动")
            head = save(root, head, PROJECT, config, "init", new=True)
            rt.write(root, config["id"], data)
            return apply(head)
    return apply(head)


def reserve(root, head, config, tasks, batch, rows):
    # Preserve the ordinary one-path checkpoints. Old 'head' is invalid after any write.
    for t in batch:
        key = t["id"]
        require(git(root, "symbolic-ref", "HEAD") == config["branch"], "控制分支变动")
        head = save(root, head, task_path(key), t, "task " + key, new=True)
    for row, t in zip(rows, batch):
        if "wait" not in row:
            key = t["id"]
            require(git(root, "symbolic-ref", "HEAD") == config["branch"], "控制分支变动")
            prepare(root, head, t, tasks, {}, config["roles"])
            row.update(ticket=latest(t)["ticket"], base=head)
            head = save(root, head, task_path(key), t, "dispatch " + key)
    return {"head": head, "tasks": rows, "sent": False}


def reusable(tasks, data, role, branch, tip):
    """Only an explicitly named, reviewed delivery on the same worker's original branch."""
    worker = rt.route(data, role)
    for task in tasks.values():
        if task["spec"]["role"] != role:
            continue
        for prior in task["runs"]:
            receipt = ack(data, prior)
            if (receipt and receipt["thread"] == worker["thread"] and receipt["branch"] == "refs/heads/" + branch
                    and prior.get("delivery", {}).get("report") == tip
                    and prior.get("review", {}).get("report") == tip
                    and prior["review"]["decision"] in ("return", "accept")):
                return True
    return False


def check_tree(root, head, config, tasks, data, staged, role, item):
    route(root, config, staged, role, item["meta"])
    tree = Path(rt.route(staged, role)["cwd"])
    clean(tree)
    tip = commit(tree)
    branch = git(tree, "branch", "--show-current")
    if "reuse" in item:
        require(branch and "refs/heads/" + branch != config["branch"] and item["reuse"] == tip
                and reusable(tasks, data, role, branch, tip), "仅复用原岗位已审查的交付分支，先核对现场")
    elif not branch:
        require(tip == item.get("from") and ancestor(root, tip, head),
                "新工作树须提供已核验且在控制分支历史内的 from")
    return tree, tip, branch


def stage(root, head, config, tasks, data, obj, offer):
    """Preflight all jobs. Leave any previous branch and its report intact."""
    require(obj, "需要任务到岗位的映射")
    staged = deepcopy(data)
    jobs = []
    for key, item in obj.items():
        t = tasks[key]
        role, run = t["spec"]["role"], latest(t)
        require(set(item) in ({"ticket", "meta"}, {"ticket", "meta", "from"}, {"ticket", "meta", "reuse"}) and
                active(t) and not run.get("delivery") and not t.get("hold") and
                item["ticket"] == run["ticket"] and not ack(data, run) and
                run["ticket"] not in data.get("sent", {}) and run["ticket"] not in data.get("relay_hints", {}),
                "仅准备原票据、未发送且未接单的任务")
        spec_frozen(root, t)
        require(not candidate_reports(root, t), "发现交付，请先收取或恢复")
        tree, tip, branch = check_tree(root, head, config, tasks, data, staged, role, item)
        name = "agentdesk/" + run["ticket"]
        create = not branch or "reuse" in item
        if create:
            require(not git(root, "for-each-ref", "--format=%(refname)", "refs/heads/" + name),
                    "目标分支已存在，先恢复")
        else:
            require(tip == run["base"] and "refs/heads/" + branch != config["branch"]
                    and ("from" not in item or branch == name), "已有分支请先按基线复核或单独准备")
        jobs.append((key, role, tree, tip, branch, name, run, create))
    messages = {}
    for key, role, tree, tip, branch, name, run, create in jobs:
        clean(tree)
        require(commit(tree) == tip and git(tree, "branch", "--show-current") == branch,
                "岗位工作区已变更，先恢复")
        if create:
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            env.update(GIT_NO_REPLACE_OBJECTS="1", GIT_TERMINAL_PROMPT="0")
            result = subprocess.run(["git", "checkout", "--no-overwrite-ignore", "-b", name, run["base"], "--"],
                                    cwd=tree, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
            require(not result.returncode, "创建岗位分支失败，核对保留现场和原票据")
        messages[key] = dict(role=role, message=offer(staged, key, run["ticket"]))
    require(commit(root) == head and git(root, "symbolic-ref", "HEAD") == config["branch"],
            "控制分支已变化，先恢复")
    rt.write(root, config["id"], staged)
    return {"offers": messages, "sent": False}


def group(root, head, config, tasks, data, a, items, transition):
    """Validate the entire selected set in process-local memory before any checkpoints."""
    op = a.command
    require(items and op in ("sent", "pickup", "review"), "按非空任务映射提交本批次")
    rows = {}
    for key, item in items.items():
        try:
            t = tasks[key]
            if op == "pickup":
                run = latest(t)
                require(active(t) and not run.get("delivery") and item == run["ticket"],
                        "仅收取未登记交付的原票据，已有记录用 inspect")
                reports = candidate_reports(root, t)
                require(len(reports) == 1, "需要唯一交付，请先 recover")
                transition(head, data, "collect", key, {}, ticket=item, report=reports[0], defer=True)
            elif op == "review":
                require(isinstance(item, dict), "验收项须为对象")
                payload = dict(item)
                report = payload.pop("report")
                rows[key] = transition(head, data, op, key, payload, report=report, defer=True)["state"]
            else:
                require(set(item) == {"ticket", "destination", "receipt"}, "缺少逐卡派发凭据")
                result = transition(head, data, op, key, dict(destination=item["destination"],
                                    receipt=item["receipt"]), ticket=item["ticket"], defer=True)
                rows[key] = result["ack"]
            if op != "sent":
                encode(t)
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"{key} 批次预检失败，未写入，{exc}") from exc

    if op == "sent":
        rt.write(root, config["id"], data)
        return {"sent": True, "acks": rows}

    # Same one-path commits as individual operations. A crash leaves a recoverable prefix.
    for key in items:
        require(git(root, "symbolic-ref", "HEAD") == config["branch"], "控制分支变动")
        t = tasks[key]
        if op == "pickup":
            run = latest(t)
            report = run["delivery"]["report"]
            require(candidate_reports(root, t) == [report] and source_ok(root, run, data, report),
                    "报告或来源已变化，先恢复")
            preserve(root, config["id"], t, report)
        name = "collect" if op == "pickup" else op
        head = save(root, head, task_path(key), t, name + " " + key)
    if op == "review":
        return {"head": head, "states": rows}
    result = {"items": {key: inspect(root, head, config, tasks, data, key, a.full, a.brief)
                        for key in items}}
    if a.prepare:
        result["collected_head"] = head
    return result


def finish(root, head, config, tasks, data, obj, integrate):
    require(set(obj) == {"head", "items"} and obj["head"] == head and
            isinstance(obj["items"], dict) and obj["items"], "需要已回归的精确 head 和逐卡 items")
    for key, item in obj["items"].items():
        t = tasks[key]
        run = latest(t)
        spec_frozen(root, t)
        require(set(item) == {"report", "evidence"} and nonempty(item["evidence"]) and
                not t.get("hold") and phase(t, data) == "integrating" and
                item["report"] == run["delivery"]["report"] == run["review"]["report"],
                "需要逐卡独立验收、对应报告和回归依据")
        encode(item)
        accepted(root, head, t, config["roles"])
    for key, item in obj["items"].items():
        require(git(root, "symbolic-ref", "HEAD") == config["branch"], "控制分支变动")
        head = integrate(head, key, item)["commit"]
    return head
