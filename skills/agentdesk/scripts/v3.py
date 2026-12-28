#!/usr/bin/env python3
"""Bundled, on-demand AgentDesk V3 operations. No daemon, network or Codex RPC."""
from __future__ import annotations

import argparse
from copy import copy
from contextlib import nullcontext
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_compatibility import CompatibilityError
from v3_git import git, ancestor, commit, blob, verify_changes
import v3_runtime as rt
import v3_pm as batch
from v3_inspect import inspect
from v3_store import (PROJECT, PROTOCOL, clean, config_at, detect, identity, nonempty, now, preserve,
                      parse, public, report_path, require, root_of, save, task_path, tasks_at,
                      validate_roles)
from v3_tasks import (accepted, ack, active, candidate_reports, inspect_report, latest, make_report, phase,
                      prepare, review, source_ok, spec_frozen, spec_ok, summary)

READ = ("inspect", "detect", "status", "recover", "show", "offer", "inbox")
PM = ("plan", "stage", "pickup", "finish", "bind", "team", "note", "task", "revise", "dispatch", "sent", "collect", "review", "integrate",
      "block", "resume", "cancel", "supersede")
WORKER = ("start", "deliver", "request")


def init(root, apply, payload):
    require(detect(root)["protocol"] == "new", "项目已有记录，请先 detect")
    clean(root)
    head = commit(root)
    branch = git(root, "symbolic-ref", "HEAD")
    if not apply and not payload:
        return {"plan": [PROJECT], "branch": branch, "effect": "仅 --apply 写入项目配置并创建受限提交"}
    require(set(payload) <= {"goal", "roles"} and nonempty(payload["goal"]), "需要项目目标与岗位表")
    roles = payload.get("roles", {"PM": "00 . 项目经理"})
    validate_roles(roles)
    public(payload)
    if not apply:
        return {"plan": [PROJECT], "branch": branch, "roles": roles}
    c = dict(protocol=PROTOCOL, package=identity(), id=secrets.token_hex(16), branch=branch,
             roles=roles, goal=payload["goal"])
    with rt.lock(root, c["id"]):
        return {"commit": save(root, head, PROJECT, c, "init", new=True), "next": "bind PM"}


def authorize(root, data, role, session, roles):
    route = rt.route(data, role)
    require(route["thread"] == session and route["title"] == roles[role] and
            route["cwd"] == str(root), "当前会话、岗位或工作区与绑定不符，请先复验")
    return route


def bind(root, a, obj, config, tasks, data):
    role = a.key
    title = config["roles"][role]
    require(obj["title"] == title, "实际会话标题不匹配")
    if role == "PM":
        require(obj["id"] == a.session, "必须由实际 PM 会话绑定自身")
    else:
        authorize(root, data, "PM", a.session, config["roles"])
    old = data.get("routes", {}).get(role)
    if old and old["thread"] != obj["id"]:
        require(a.takeover, "不同会话接管须先取得授权并完成对账，再使用 --takeover")
    if old and role != "PM" and (old["thread"], old["cwd"]) != (obj["id"], obj["cwd"]):
        require(not any(active(t) and t["spec"]["role"] == role and
                        (ack(data, latest(t)) or latest(t)["ticket"] in data.get("sent", {}))
                        for t in tasks.values()), "不能改绑在途任务，先核对交付或关闭旧轮次")
    launch = obj["cwd"] if role == "PM" and obj["cwd"] != str(root) else None
    separate = role == "PM" and config.get("migration", {}).get("pm_separate") is True
    if launch is not None:
        require(separate, "PM 必须绑定控制树")
        rt.pm_anchor(root, launch, obj.get("project_roots"))
        require(not old or old.get("host_cwd") == launch or a.takeover, "重新核对启动目录并授权接管")
    else:
        require("project_roots" not in obj, "仅限从 V2 接续的独立 PM 启动目录")
        require(not separate or a.takeover or (old and old.get("relocated") is True),
                "原 PM 启动目录分离，迁回控制树须核实并确认接管")
    rt.bind(root, data, role, title, obj["id"], obj["hostId"], str(root) if launch is not None else obj["cwd"])
    if launch is not None:
        data["routes"][role]["host_cwd"] = launch
    elif separate:
        data["routes"][role]["relocated"] = True
    data["routes"][role]["observed"] = now()
    rt.write(root, config["id"], data)
    return {"bound": role, "title": title}


def worker(root, a, obj, config, t, data):
    spec, run = t["spec"], latest(t)
    role = spec["role"]
    authorize(root, data, role, a.session, config["roles"])
    require(active(t) and not run.get("delivery") and not t.get("hold"), "当前轮次已关闭、提交或暂停")
    require(a.ticket == run["ticket"], "派发身份过期")
    spec_frozen(root, t)
    branch = git(root, "symbolic-ref", "HEAD")
    require(branch != config["branch"], "Worker 不能使用控制分支")
    head = commit(root)
    seen = ack(data, run)
    if seen:
        require(seen["thread"] == a.session and seen["branch"] == branch, "接单后执行身份变化")
    if a.command == "start":
        if not seen:
            clean(root)
            require(not candidate_reports(root, t), "已有候选报告，交由 PM 核验，不得重新接单")
            if a.reconnect:
                require(nonempty(obj.get("evidence")), "重连需要原执行核对依据")
                verify_changes(root, run["base"], head, spec["paths"], spec.get("blocked", []))
            else:
                require(head == run["base"], "必须从派发基线开始，发现其他提交请先对账")
            data.setdefault("acks", {})[a.ticket] = dict(thread=a.session, branch=branch, at=now())
            rt.write(root, config["id"], data)
        return {"id": t["id"], "state": "working", "duplicate": bool(seen), "spec": spec}
    require(seen, "缺少接单记录，请先恢复")
    known = candidate_reports(root, t)
    if known:
        require(known == [head] and inspect_report(root, t, head)[2] == obj,
                "已有不同交付，请核实原报告，禁止覆盖")
        return {"report": head, "duplicate": True}
    changes = verify_changes(root, run["base"], head, spec["paths"], spec.get("blocked", []))
    require(spec.get("kind") != "qa" or not changes, "只读 QA 不能修改业务文件")
    value = make_report(t, head, obj)
    report = save(root, head, report_path(t), value, "delivery " + a.ticket, new=True)
    inspect_report(root, t, report)
    return {"report": report, "implementation": head, "changed": len(changes), "ticket": a.ticket,
            "next": "保留分支。按授权通知 PM 或等待 PM 收取"}


def route_pair(data, role):
    pm = rt.route(data, "PM")
    worker = rt.route(data, role)
    require(pm["thread"] != worker["thread"] and pm["cwd"] != worker["cwd"] and
            pm["host"] == worker["host"], "路由冲突")
    return pm, worker


def receive(root, a, obj, data, t, config):
    run = latest(t)
    impl, paths, result = inspect_report(root, t, a.report)
    require(candidate_reports(root, t) == [a.report], "存在多份或不可达的报告，先保留分支并核实")
    if a.recover_from:
        require(a.via == "pickup" and a.recover_from.startswith(("refs/heads/", "refs/remotes/", "refs/agentdesk-v3/"))
                and git(root, "show-ref", "--verify", "--hash", a.recover_from)
                and ancestor(root, a.report, commit(root, a.recover_from))
                and set(obj) == {"evidence"} and nonempty(obj["evidence"]), "需要核实保留分支及来源证据")
        public(obj)
    else:
        require(source_ok(root, run, data, a.report), "交付不在原接单分支上或缺少接单记录，先对账再恢复")
    if a.via == "callback":
        pm, other = route_pair(data, t["spec"]["role"])
        require(obj["source"] == other["thread"] and obj["destination"] == pm["thread"] and
                obj["ticket"] == a.ticket and obj["report"] == a.report and nonempty(obj["receipt"]),
                "回调来源、目标、轮次或回执不匹配")
        data.setdefault("callbacks", {})[a.ticket] = dict(source=obj["source"], destination=obj["destination"],
                                                         report=a.report, receipt=obj["receipt"], at=now())
    elif not a.recover_from:
        require(not obj, "主动收取不接收通知回执")
    preserve(root, config["id"], t, a.report)
    run["delivery"] = dict(method=a.via, report=a.report, implementation=impl,
                           collected=now(), files=len(paths))
    if a.recover_from:
        run["delivery"]["recovered"] = obj["evidence"]
    return {"implementation": impl, "changed": len(paths), "result": result, "via": a.via}


def change(root, head, config, tasks, data, a, obj, *, tested_head=None):
    key, op = a.key, a.command
    if op == "bind":
        return bind(root, a, obj, config, tasks, data)
    if op == "request":
        role = key
        require(role != "PM", "PM 直接建卡")
        authorize(root, data, role, a.session, config["roles"])
        require(set(obj) == {"goal"} and nonempty(obj["goal"]), "只需要需求摘要")
        public(obj)
        requests = data.setdefault("requests", {})
        for k, r in requests.items():
            if r["role"] == role and r["goal"] == obj["goal"] and not any(
                    t["spec"].get("request") == k for t in tasks.values()):
                return {"request": k, "duplicate": True}
        ident = "Q-" + secrets.token_hex(6)
        requests[ident] = dict(obj, role=role, created=now())
        rt.write(root, config["id"], data)
        return {"request": ident, "state": "local_pending"}
    if op in WORKER:
        return worker(root, a, obj, config, tasks[key], data)
    authorize(root, data, "PM", a.session, config["roles"])
    if op == "note":
        require(key in config["roles"] or key == "decisions", "请选择岗位 ID 或 decisions")
        require(set(obj) == {"text", "source"} and all(map(nonempty, obj.values())), "请给出可复用事实和依据")
        path = f".agentdesk/notes/{key}.json"
        new = not git(root, "ls-tree", head, "--", path)
        notes = {"items": []} if new else parse(blob(root, head, path))
        if any(old["text"] == obj["text"] and old["source"] == obj["source"] for old in notes["items"]):
            return {"duplicate": True}
        notes["items"].append(dict(obj, at=now()))
        return {"commit": save(root, head, path, notes, "note " + key, new=new)}
    if op == "team":
        require(obj and not set(obj).intersection(config["roles"]), "只能增补已获授权的新岗位")
        config["roles"].update(obj)
        validate_roles(config["roles"])
        return {"commit": save(root, head, PROJECT, config, "team")}
    if op in ("task", "revise"):
        if op == "task":
            require(not key, "由脚本分配任务编号")
            t = batch.new_task(tasks, config["roles"], data, obj)
            key = t["id"]
        else:
            spec_ok(obj, config["roles"], tasks)
            t = tasks[key]
            require(not active(t) and phase(t, {}) == "ready", "请先完成退回或关闭旧任务")
            require(t["spec"].get("request") == obj.get("request") and
                    ("request" not in obj or obj["role"] == t["spec"]["role"]), "不能修改来源请求或改派该请求")
            t.update(revision=t["revision"] + 1, spec=obj)
        require(all(int(k[1:]) < int(key[1:]) for k in obj.get("depends", [])),
                "仅允许依赖前序任务，防止环路")
        return {"id": key, "commit": save(root, head, task_path(key), t, op + " " + key, new=op == "task")}
    t = tasks[key]
    run, role = latest(t), t["spec"]["role"]
    phase_now = phase(t, data)
    result = {}
    if op in ("collect", "sent", "offer"):
        require(run and a.ticket == run["ticket"], "派发身份过期")
        if op == "collect" and run.get("delivery"):
            require(a.report == run["delivery"]["report"], "已收取其他交付")
            if a.via == "callback":
                receipt = data.get("callbacks", {}).get(a.ticket, {})
                require(run["delivery"]["method"] == "callback" and receipt
                        and obj == {**{k: receipt[k] for k in ("source", "destination", "receipt", "report")},
                                    "ticket": a.ticket}, "重复回调身份或回执不匹配")
            return {"duplicate": True, "state": phase_now, "via": run["delivery"]["method"]}
        require(active(t) and not run.get("delivery"), "当前派发已关闭")
    if op not in ("block", "resume", "cancel", "supersede"):
        require(not t.get("hold") and not t.get("closed"), "任务被暂停或关闭")
    if op == "dispatch":
        prepare(root, head, t, tasks, obj, config["roles"])
        run = latest(t)
        result.update(ticket=run["ticket"], base=head, next="核验绑定后 offer，不代表已发送")
    elif op == "offer":
        spec_frozen(root, t)
        _, other = route_pair(data, role)
        require(not ack(data, run) and not candidate_reports(root, t), "已有接单或报告，先核实恢复")
        tree = Path(other["cwd"])
        require(commit(tree) == run["base"] and git(tree, "symbolic-ref", "HEAD") != config["branch"],
                "岗位工作树基线或分支不符")
        clean(tree)
        return {"message": f"使用 $agentdesk 以 {role} 接收 {key}，从已核验工作区运行 start {key} --ticket {a.ticket}，"
                           f"基线 {run['base']}。遵守返回的冻结任务。交付后保留分支，按授权回调或由 PM 收取。"}
    elif op == "sent":
        pm, other = route_pair(data, role)
        require(obj["destination"] == other["thread"] and nonempty(obj["receipt"]), "目标或派发回执异常")
        entry = dict(destination=obj["destination"], source=pm["thread"], receipt=obj["receipt"], at=now())
        earlier = data.setdefault("sent", {}).setdefault(a.ticket, entry)
        require(earlier["destination"] == entry["destination"], "禁止变更已派发目标")
        rt.write(root, config["id"], data)
        return {"id": key, "sent": True, "ack": bool(ack(data, run))}
    elif op == "collect":
        spec_frozen(root, t)
        result.update(receive(root, a, obj, data, t, config))
        if a.via == "callback":
            rt.write(root, config["id"], data)
    elif op in ("review", "integrate"):
        spec_frozen(root, t)
        require(run.get("delivery") and run["delivery"]["report"] == a.report, "报告身份不符")
        if op == "review":
            require(phase_now == "review", "当前状态不可验收")
            review(root, t, obj, config["roles"])
            if obj["decision"] == "accept" and t["spec"].get("risk", "routine") != "routine":
                route_pair(data, obj["peer"]["role"])
        else:
            require(phase_now == "integrating" and nonempty(obj.get("evidence")), "必须独立验收并提供集成验证证据")
            accepted(root, tested_head or head, t, config["roles"])
            run["integration"] = dict(baseline=tested_head or head, evidence=obj["evidence"], at=now())
    elif op in ("block", "resume", "cancel", "supersede"):
        require(phase_now not in ("cancelled", "superseded", "done") and nonempty(obj["reason"]), "终态或缺少原因")
        if op == "block":
            require(not t.get("hold") and nonempty(obj["owner"]) and nonempty(obj["until"]), "需要责任人和恢复条件")
            t["hold"] = dict(reason=obj["reason"], owner=obj["owner"], until=obj["until"])
        elif op == "resume":
            require(t.pop("hold", None), "未暂停")
        else:
            require(not active(t) or obj.get("stopped") is True, "先核实 Worker 已停止，保留现场")
            if op == "supersede":
                require(obj["replacement"] in tasks and obj["replacement"] != key, "需要有效替代任务")
            t["closed"] = dict(decision="cancelled" if op == "cancel" else "superseded",
                               reason=obj["reason"], replacement=obj.get("replacement"), at=now())
        t.setdefault("history", []).append(dict(op=op, at=now(), reason=obj["reason"]))
    else:
        raise ValueError("未知操作")
    result.update(id=key, state=phase(t, data), commit=save(root, head, task_path(key), t, op + " " + key))
    return result


def pm_action(root, head, config, tasks, data, a, obj):
    authorize(root, data, "PM", a.session, config["roles"])
    op = a.command
    require(a.via == "pickup" and not a.report and (op == "pickup" or not a.ticket),
            "批处理不接收回调或额外执行参数")

    def transition(base, state, name, key, payload, *, ticket=None, report=None):
        args = copy(a)
        args.command, args.key, args.ticket, args.report = name, key, ticket, report
        return change(root, base, config, tasks, state, args, payload,
                      tested_head=head if name == 'integrate' else None)

    if op == "plan":
        return batch.plan(root, head, config, tasks, data, a, obj)
    if op == "stage":
        def offer(staged, key, ticket):
            return transition(head, staged, "offer", key, {}, ticket=ticket)["message"]
        return batch.stage(root, head, config, tasks, data, obj, offer)
    if op == "pickup":
        require(a.ticket and not obj, "按原票据收取，不接受其他参数")
        reports = candidate_reports(root, tasks[a.key])
        require(len(reports) == 1, "需要唯一交付，请先 recover")
        result = transition(head, data, "collect", a.key, {}, ticket=a.ticket, report=reports[0])
        head = result.get("commit", head)
    elif op == "finish":
        def integrate(base, key, item):
            return transition(base, data, "integrate", key, {"evidence": item["evidence"]},
                              report=item["report"])
        head = batch.finish(root, head, config, tasks, data, obj, integrate)
    return inspect(root, head, config, tasks, data, a.key, a.full)


def main(a):
    root = root_of(a.project)
    op = a.command
    if op == "detect":
        return detect(root)
    obj = parse(sys.stdin.read() if a.data == "-" else a.data)
    if op == "init":
        return init(root, a.apply, obj)
    if op in ("plan", "stage", "finish"):
        require(not a.key, "批量操作不传单项编号")
    if op == "plan" and "project" in obj:
        require(a.via == "pickup" and not a.ticket and not a.report, "计划参数异常")
        return batch.bootstrap(root, a, obj)
    config = config_at(root)
    pid = config["id"]
    with (nullcontext() if op in READ or (op == "plan" and not a.apply) else rt.lock(root, pid)):
        data = rt.read(root, pid)
        if (config.get("migration", {}).get("pm_separate") and op not in READ
                and not (op == "bind" and a.key == "PM")):
            pm = rt.route(data, "PM")
            require(nonempty(pm.get("host_cwd")) or pm.get("relocated") is True,
                    "PM 启动目录记录缺失，请重新核对绑定")
        head = commit(root, config["branch"])
        current = parse(blob(root, head, PROJECT))
        require(all(current[k] == config[k] for k in ("id", "branch", "package", "protocol"))
                and all(current["roles"].get(k) == v for k, v in config["roles"].items()),
                "控制分支项目、版本或岗位身份不匹配")
        if op not in WORKER:
            require(git(root, "symbolic-ref", "HEAD") == config["branch"] and commit(root) == head,
                    "请在指定的 PM 分支操作")
            if op not in READ:
                clean(root)
        tasks = tasks_at(root, head)
        if op in ("plan", "stage", "pickup", "inspect", "finish"):
            return pm_action(root, head, config, tasks, data, a, obj)
        if op in ("status", "recover"):
            view = summary(root, head, tasks, data, op == "recover", a.full)
            if "migration" in config:
                view["history"] = config["migration"]
                view["held"] = sum(bool(t.get("hold")) and not t.get("closed") for t in tasks.values())
                view["ready_without_wait"] = sum(
                    r["state"] == "ready" and not r.get("ticket") and not r.get("wait")
                    for r in view["tasks"])
                if op == "recover":
                    view["recheck"] = sorted(config["roles"])
            return view
        if op == "show":
            t = tasks[a.key]
            return {"task": t, "state": phase(t, data)}
        if op == "inbox":
            authorize(root, data, "PM", a.session, config["roles"])
            used = {t["spec"].get("request") for t in tasks.values()}
            return {"pending": {k: v for k, v in data.get("requests", {}).items() if k not in used}}
        return change(root, head, config, tasks, data, a, obj)


def cli():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=READ + PM + WORKER + ("init",))
    p.add_argument("key", nargs="?", default="")
    p.add_argument("--project", default=".", help="Current Git worktree root")
    p.add_argument("--data", default="{}", help="JSON object or '-' for stdin")
    p.add_argument("--ticket")
    p.add_argument("--session", default=os.environ.get("AGENTDESK_THREAD"), help="Actual current Codex thread ID")
    p.add_argument("--report", help="Immutable report commit")
    p.add_argument("--via", choices=("pickup", "callback"), default="pickup")
    p.add_argument("--apply", action="store_true", help="Apply init or plan")
    p.add_argument("--reconnect", action="store_true", help="Restore verified Worker after lost local records")
    p.add_argument("--full", action="store_true", help="Include completed history in long summaries")
    p.add_argument("--recover-from", help="Reconciled delivery ref after loss of original local branch or records")
    p.add_argument("--takeover", action="store_true", help="Explicitly approved reconciled binding change")
    a = p.parse_args()
    try:
        require(not a.recover_from or a.command == "collect", "仅 collect 可指定恢复分支")
        require(not a.reconnect or a.command == "start", "仅 start 可重连")
        require(not a.takeover or a.command == "bind", "仅 bind 可接管")
        require(not a.apply or a.command in ("init", "plan"), "仅 init、plan 使用 --apply")
        result = main(a)
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    except (ValueError, OSError, KeyError, TypeError, AttributeError, IndexError, subprocess.SubprocessError,
            CompatibilityError) as e:
        message = f"缺少字段或记录 {e}" if isinstance(e, KeyError) else str(e)
        error = {"error": message}
        if a.command in ("plan", "stage", "pickup", "finish") and (a.apply or a.command != "plan"):
            error["next"] = "检查 git status 与工作树。已有记录先 recover，逐项续办，禁止盲重试"
        print(json.dumps(error, ensure_ascii=False), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(cli())
