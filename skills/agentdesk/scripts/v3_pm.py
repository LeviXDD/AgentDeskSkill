"""Bounded PM operations. No message transport, model decisions, merge or cleanup."""
from __future__ import annotations

import os
from pathlib import Path
import secrets
import subprocess
from copy import deepcopy

import v3_runtime as rt
from v3_git import git, ancestor, commit
from v3_store import (PROJECT, PROTOCOL, clean, detect, encode, identity, nonempty, now,
                      require, save, task_path, validate_roles)
from v3_tasks import (ack, active, accepted, candidate_reports, latest, phase, prepare, reasons,
                      spec_frozen, spec_ok)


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


def bootstrap(root, a, obj):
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
    return plan(root, commit(root), config, {}, data, a, obj, new=True)


def plan(root, head, config, tasks, data, a, obj, new=False):
    fields = {"head", "tasks"} | ({"project", "pm"} if new else set())
    require(set(obj) == fields and head == obj["head"], "计划字段或基线不符，先 recover，禁止盲重试")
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
    if not a.apply:
        return {"preview": rows, "head": head}
    if new:
        # This fresh ID is unreachable by other Skill writers until the project commit.
        with rt.lock(root, config["id"]):
            require(git(root, "symbolic-ref", "HEAD") == config["branch"], "控制分支变动")
            head = save(root, head, PROJECT, config, "init", new=True)
            rt.write(root, config["id"], data)
            return reserve(root, head, config, tasks, batch, rows)
    return reserve(root, head, config, tasks, batch, rows)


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


def stage(root, head, config, tasks, data, obj, offer):
    """Verify a full group before any checkout. Only branch clean, known detached trees."""
    require(obj, "需要任务到岗位的映射")
    staged = deepcopy(data)
    jobs = []
    for key, item in obj.items():
        t = tasks[key]
        role, run = t["spec"]["role"], latest(t)
        require(set(item) in ({"ticket", "meta"}, {"ticket", "meta", "from"}) and
                active(t) and not run.get("delivery") and not t.get("hold") and
                item["ticket"] == run["ticket"] and not ack(data, run) and
                run["ticket"] not in data.get("sent", {}), "仅准备原票据、未发送且未接单的任务")
        spec_frozen(root, t)
        require(not candidate_reports(root, t), "发现交付，请先收取或恢复")
        route(root, config, staged, role, item["meta"])
        tree = Path(rt.route(staged, role)["cwd"])
        clean(tree)
        tip = commit(tree)
        branch = git(tree, "branch", "--show-current")
        name = "agentdesk/" + run["ticket"]
        if not branch:
            require(tip == item.get("from") and ancestor(root, tip, head),
                    "新工作树须提供已核验且在控制分支历史内的 from")
            require(not git(root, "for-each-ref", "--format=%(refname)", "refs/heads/" + name),
                    "目标分支已存在，先恢复")
        else:
            require(tip == run["base"] and "refs/heads/" + branch != config["branch"]
                    and ("from" not in item or branch == name), "已有分支请先按基线复核或单独准备")
        jobs.append((key, role, tree, tip, branch, name, run))
    messages = {}
    for key, role, tree, tip, branch, name, run in jobs:
        clean(tree)
        require(commit(tree) == tip and git(tree, "branch", "--show-current") == branch,
                "岗位工作区已变更，先恢复")
        if not branch:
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
