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
from v3_git import git, ancestor, commit, blob, verify_changes, verify_tip, check_history
from v3_focus import focus
import v3_runtime as rt
import v3_pm as batch
from v3_inspect import inspect
from v3_store import (PROJECT, PROTOCOL, clean, config_at, detect, identity, nonempty, now, preserve,
                      parse, public, report_path, require, root_of, save, task_path, tasks_at,
                      validate_roles)
from v3_tasks import (accepted, ack, active, candidate_reports, inspect_report, latest, make_report, phase,
                      prepare, review, source_ok, spec_frozen, spec_ok, summary)

READ = ("inspect", "detect", "status", "recover", "show", "offer", "inbox", "focus")
REVIEW_OPS = ("prepare-review", "cleanup-review", "merge-reviewed")
PM = REVIEW_OPS + ("relay", "plan", "stage", "pickup", "finish", "bind", "team", "note", "task", "revise", "dispatch", "sent", "collect", "review", "integrate",
      "block", "resume", "cancel", "supersede")
WORKER = ("start", "submit", "deliver", "request")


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
    if old and role != "PM" and (old["thread"], old["cwd"], old["host"]) != (obj["id"], obj["cwd"], obj["hostId"]):
        require(not any(t["spec"]["role"] == role and (phase(t, data) == "integrating" or
                        (active(t) and (ack(data, latest(t)) or latest(t)["ticket"] in data.get("sent", {})
                         or latest(t)["ticket"] in data.get("relay_hints", {}))))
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


def callback_pair(data, t):
    """Match the original local send and acceptance to both current bindings."""
    run = latest(t)
    pm, other = route_pair(data, t["spec"]["role"])
    sent = data.get("sent", {}).get(run["ticket"])
    seen = ack(data, run)
    require(sent and seen and sent["source"] == seen.get("pm") == pm["thread"]
            and sent["destination"] == seen["thread"] == other["thread"] and nonempty(sent["receipt"]),
            "没有本轮原始直发与接单端点依据，不能补记回调")
    return pm, other


def delivery_reply(a, data, t, report, implementation, **fields):
    """An optional private draft for a verified direct dispatch. Never send or mint receipts."""
    response = dict(report=report, implementation=implementation, ticket=a.ticket, **fields)
    if not a.reply or fields.get("duplicate"):
        return response
    role = t["spec"]["role"]
    try:
        pm, _ = callback_pair(data, t)
    except (ValueError, KeyError, TypeError):
        response["next"] = "无原 PM 直发依据，核对约定后由 PM 收取，不转发"
        return response
    response["reply"] = dict(destination=pm["thread"], hostId=pm["host"], sent=False,
                             message=f"{role} {t['id']} {a.ticket} implementation={implementation} report={report}")
    return response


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
        require(not candidate_reports(root, t), "已有候选报告，交由 PM 核验，不得重新接单")
        if not seen:
            if a.reconnect:
                require(nonempty(obj.get("evidence")), "重连需要原执行核对依据")
            else:
                require(head == run["base"], "必须从派发基线开始，发现其他提交请先对账")
        context = focus(root, t, config["roles"], head, bool(seen or a.reconnect))
        verify_tip(root, branch, head)
        if not seen:
            clean(root)
            # Reconnecting cannot reconstruct a lost direct transport identity.
            origin = None if a.reconnect else rt.route(data, "PM")["thread"]
            data.setdefault("acks", {})[a.ticket] = dict(thread=a.session, branch=branch, pm=origin, at=now())
            rt.write(root, config["id"], data)
        result = {"id": t["id"], "state": "working", "duplicate": bool(seen), "spec": spec, "context": context}
        if len(t["runs"]) > 1:
            prior = t["runs"][-2]
            if prior.get("review", {}).get("decision") == "return":
                result["rework"] = dict(reason=prior["review"]["reason"], revision=prior["revision"],
                                        implementation=prior["delivery"]["implementation"],
                                        report=prior["delivery"]["report"])
        return result
    require(seen, "缺少接单记录，请先恢复")
    known = candidate_reports(root, t)
    if a.command == "submit":
        require(not known, "已有候选报告，交由 PM 核验")
        from v3_submit import submit
        return submit(root, t, run, head, branch, obj)
    if known:
        require(known == [head], "已有不同交付，请核实原报告，禁止覆盖")
        impl, _, result = inspect_report(root, t, head)
        require(result == obj, "已有不同交付，请核实原报告，禁止覆盖")
        check_history(root, run["base"], impl, spec["paths"], spec.get("blocked", []))
        verify_tip(root, branch, head)
        clean(root)
        return delivery_reply(a, data, t, head, impl, duplicate=True, clean=True)
    check_history(root, run["base"], head, spec["paths"], spec.get("blocked", []))
    verify_tip(root, branch, head)
    changes = verify_changes(root, run["base"], head, spec["paths"], spec.get("blocked", []))
    require(spec.get("kind") != "qa" or not changes, "只读 QA 不能修改业务文件")
    value = make_report(t, head, obj)
    report = save(root, head, report_path(t), value, "delivery " + a.ticket, new=True)
    inspect_report(root, t, report)
    verify_tip(root, branch, report)
    clean(root)
    require(candidate_reports(root, t) == [report], "报告不唯一，保留分支并交 PM 对账")
    return delivery_reply(a, data, t, report, head, changed=len(changes), clean=True,
                          next="保留分支。按授权通知 PM 或等待 PM 收取")


def route_pair(data, role):
    pm = rt.route(data, "PM")
    worker = rt.route(data, role)
    require(pm["thread"] != worker["thread"] and pm["cwd"] != worker["cwd"] and
            pm["host"] == worker["host"], "路由冲突")
    return pm, worker


def receive(root, a, obj, data, t, config, *, defer=False):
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
        pm, other = callback_pair(data, t)
        require(obj["source"] == other["thread"] and obj["destination"] == pm["thread"] and
                obj["ticket"] == a.ticket and obj["report"] == a.report and nonempty(obj["receipt"]),
                "回调来源、目标、轮次或回执不匹配")
        entry = dict(source=obj["source"], destination=obj["destination"],
                     report=a.report, receipt=obj["receipt"], at=now())
        earlier = data.setdefault("callbacks", {}).setdefault(a.ticket, entry)
        require(all(earlier[k] == entry[k] for k in ("source", "destination", "report", "receipt")),
                "回调登记中断，先核实原回执，禁止覆盖")
    elif not a.recover_from:
        require(a.ticket not in data.get("callbacks", {}), "有未结的回调登记，先 recover 核实")
        require(not obj, "主动收取不接收通知回执")
    if not defer:
        preserve(root, config["id"], t, a.report)
    run["delivery"] = dict(method=a.via, report=a.report, implementation=impl,
                           collected=now(), files=len(paths))
    if a.recover_from:
        run["delivery"]["recovered"] = obj["evidence"]
    return {"implementation": impl, "changed": len(paths), "result": result, "via": a.via}


def change(root, head, config, tasks, data, a, obj, *, tested_head=None, defer=False):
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
    if op in ("collect", "sent", "relay", "offer"):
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
        return {"message": f"使用 $agentdesk，{role} 在核实的工作树运行 start {key} --ticket {a.ticket}，"
                           f"基线 {run['base']}。按冻结规格交付，保留分支。"}
    elif op == "relay":
        # A private lookup hint cannot create a transport receipt, callback or ACK.
        spec_frozen(root, t)
        pm, other = route_pair(data, role)
        require(a.via == "pickup" and not a.report and not ack(data, run)
                and a.ticket not in data.get("sent", {}) and not candidate_reports(root, t)
                and set(obj) == {"destination", "turn"} and obj["destination"] == other["thread"]
                and rt._text(obj["turn"]) and len(obj["turn"]) <= 160, "仅可记录在途转交的原目标与宿主轮次")
        item = dict(obj, source=pm["thread"])
        hints = data.setdefault("relay_hints", {})
        require(hints.setdefault(a.ticket, item) == item, "已有其他转交线索，请核实真实消息")
        rt.write(root, config["id"], data)
        return {"id": key, "transport": "unconfirmed"}
    elif op == "sent":
        require(a.ticket not in data.get("relay_hints", {}), "转交线索不能转成直发记录")
        pm, other = route_pair(data, role)
        seen = ack(data, run)
        require(not seen or (seen.get("pm") == pm["thread"] and seen["thread"] == other["thread"]),
                "接单时的端点已变化或丢失，不得补记发送")
        require(set(obj) == {"destination", "receipt"} and obj["destination"] == other["thread"]
                and nonempty(obj["receipt"]), "目标或派发回执异常")
        entry = dict(destination=obj["destination"], source=pm["thread"], receipt=obj["receipt"], at=now())
        earlier = data.setdefault("sent", {}).setdefault(a.ticket, entry)
        require(all(earlier[k] == entry[k] for k in ("source", "destination", "receipt")),
                "已登记不同派发端点或回执，先对账")
        if not defer:
            rt.write(root, config["id"], data)
        return {"id": key, "sent": True, "ack": bool(ack(data, run))}
    elif op == "collect":
        spec_frozen(root, t)
        result.update(receive(root, a, obj, data, t, config, defer=defer))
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
    if defer:
        return {"state": phase(t, data)}
    result.update(id=key, state=phase(t, data), commit=save(root, head, task_path(key), t, op + " " + key))
    return result


def prepare_collected(root, head, config, tasks, data, rows):
    """Only prepare eligible deliveries. Collection stays committed if setup is interrupted."""
    import v3_trees
    reports = {}
    for key, row in rows.items():
        if (not row.get("issues") and not row.get("truncated") and row.get("source_ok")
                and not row.get("hold") and row.get("state") == "review"):
            reports[key] = row["report"]
    if reports:
        require(commit(root) == head, "收取后基线变化，先恢复")
        result = v3_trees.manage(root, head, config, tasks, data, reports, cleanup=False)
        for key in reports:
            rows[key]["review_cwd"] = result["items"][key]["cwd"]


def pm_action(root, head, config, tasks, data, a, obj):
    authorize(root, data, "PM", a.session, config["roles"])
    op = a.command
    require(a.via == "pickup" and not a.report and (op == "pickup" or not a.ticket),
            "批处理不接收回调或额外执行参数")
    if op in REVIEW_OPS:
        require(not a.key and not a.full and obj, "仅接受非空批量操作对象")
        if op == "merge-reviewed":
            import v3_merge
            return v3_merge.merge(root, head, config, tasks, data, obj)
        import v3_trees
        return v3_trees.manage(root, head, config, tasks, data, obj, cleanup=op == "cleanup-review")

    def transition(base, state, name, key, payload, *, ticket=None, report=None, defer=False):
        args = copy(a)
        args.command, args.key, args.ticket, args.report = name, key, ticket, report
        return change(root, base, config, tasks, state, args, payload,
                      tested_head=head if name == 'integrate' else None, defer=defer)

    if op in ("sent", "pickup", "review") and not a.key:
        require(not a.ticket, "批量操作逐卡提供票据或报告")
        result = batch.group(root, head, config, tasks, data, a, obj, transition)
        if a.prepare:
            prepare_collected(root, result.pop("collected_head"), config, tasks, data, result["items"])
        return result
    if op == "plan":
        return batch.plan(root, head, config, tasks, data, a, obj, change)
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
        if a.cleanup:
            from v3_close import close
            return close(root, head, config, tasks, data, obj, a)
    result = inspect(root, head, config, tasks, data, a.key, a.full, a.brief)
    if a.prepare:
        prepare_collected(root, head, config, tasks, data, {a.key: result})
    return result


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
        return batch.bootstrap(root, a, obj, change)
    config = config_at(root)
    pid = config["id"]
    with (nullcontext() if op in READ or (op == "plan" and not a.apply) else rt.lock(root, pid, timeout=5)):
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
        if op not in WORKER and not (op == "focus" and a.key):
            require(git(root, "symbolic-ref", "HEAD") == config["branch"] and commit(root) == head,
                    "请在指定的 PM 分支操作")
            if op not in READ:
                clean(root)
        tasks = tasks_at(root, head)
        if op == "focus":
            from v3_resume import resume
            require(not obj and not a.report and a.via == "pickup" and not a.full, "只读聚焦不接收写入或历史参数")
            view = resume(root, head, config, tasks, data, a, authorize)
            if not a.key:
                from v3_close import pending
                view.update(pending(tasks, data))
            return view
        if op in REVIEW_OPS + ("plan", "stage", "pickup", "inspect", "finish") or (op in ("sent", "review") and not a.key):
            return pm_action(root, head, config, tasks, data, a, obj)
        if op in ("status", "recover"):
            view = summary(root, head, tasks, data, op == "recover", a.full, brief=a.brief)
            if "migration" in config:
                view["history"] = config["migration"]
                if op == "recover":
                    view["recheck"] = sorted(config["roles"])
            if op == "recover" and git(root, "ls-tree", head, "--", ".agentdesk/notes/decisions.json"):
                view["decisions"] = ".agentdesk/notes/decisions.json"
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
    p.add_argument("--brief", action="store_true", help="Compact status, recovery or review evidence")
    p.add_argument("--cleanup", action="store_true", help="After finish, clean only the listed approved review trees")
    p.add_argument("--prepare", action="store_true", help="Also prepare clean detached review trees after pickup")
    p.add_argument("--reply", action="store_true", help="Private unsent reply draft for directly dispatched deliver")
    p.add_argument("--full", action="store_true", help="Include completed history in long summaries")
    p.add_argument("--recover-from", help="Reconciled delivery ref after loss of original local branch or records")
    p.add_argument("--takeover", action="store_true", help="Explicitly approved reconciled binding change")
    a = p.parse_args()
    try:
        require(not a.cleanup or a.command == "finish", "仅 finish 可同时清理验收树")
        require(not a.prepare or a.command == "pickup", "仅 pickup 可同时准备验收树")
        require(not a.reply or a.command == "deliver", "仅 deliver 可准备回调草稿")
        require(not a.brief or (not a.full and a.command in ("status", "recover", "inspect", "pickup", "finish")),
                "--brief 用于 status、recover、inspect、pickup 或 finish，不能与 --full 同用")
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
        if (a.apply or a.command in ("submit", "deliver") or a.command in REVIEW_OPS + ("stage", "pickup", "finish") or
                (a.command in ("sent", "review") and not a.key)):
            error["next"] = ("核对原分支、索引和提交，已有报告交 PM 核验，禁止盲重试"
                             if a.command in WORKER else "检查 git status 与工作树。已有记录先 recover，逐项续办，禁止盲重试")
        print(json.dumps(error, ensure_ascii=False), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(cli())
