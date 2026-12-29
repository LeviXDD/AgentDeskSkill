"""Read-only, role-scoped recovery. A snapshot never acknowledges a task or authorizes a write."""
import v3_runtime as rt
from v3_focus import focus, pending
from v3_git import check_history, commit, git, verify_tip
from v3_store import require
from v3_tasks import ack, candidate_reports, inspect_report, latest, phase, spec_frozen, summary


def _worker(root, t, roles, data, branch, a):
    run, spec = latest(t), t["spec"]
    require(run and (a.ticket is None or a.ticket == run["ticket"]), "无当前轮次或票据已过期，交 PM 对账")
    spec_frozen(root, t)
    seen = ack(data, run)
    if seen:
        require(seen["thread"] == a.session and seen["branch"] == branch, "接单后身份或分支变化，先对账")
        require(seen.get("pm") in (None, rt.route(data, "PM")["thread"]), "PM 已变化，先核实交接")
    tip = commit(root)
    reports = [] if t.get("closed") or t.get("hold") else candidate_reports(root, t)
    view = dict(id=t["id"], revision=t["revision"], state=phase(t, data), branch=branch,
                ticket=run["ticket"], started=bool(seen), spec=spec,
                context=dict(head=tip, base=run["base"]))
    if t.get("closed") or t.get("hold") or run.get("delivery") or reports or not seen:
        view["context"]["pending"] = pending(root)
    if t.get("closed") or t.get("hold"):
        view.update(action="closed" if t.get("closed") else "held", next="保全现场，禁止续做",
                    **{k: t[k] for k in ("closed", "hold") if k in t})
    elif run.get("delivery") or reports:
        require(reports == [tip] and run.get("delivery", {}).get("report", tip) == tip,
                "报告冲突或分支变化，保留现场交 PM 核验")
        impl, _, _ = inspect_report(root, t, tip)
        check_history(root, run["base"], impl, spec["paths"], spec.get("blocked", []))
        review = run.get("review", {})
        view.update(action="reported", implementation=impl, report=tip, next="保留分支、报告和改动，交 PM 核实，勿重交")
        if review.get("decision") == "return":
            view.update(action="returned", reason=review["reason"], next="保留旧报告，等 PM 新票据")
    elif not seen:
        view.update(action="verify_offer" if tip == run["base"] and not view["context"]["pending"]["count"]
                    else "investigate", next="无接单记录，先与 PM 核对原消息及现场，勿自动接单")
    else:
        context = focus(root, t, roles, tip, True)
        action = "reconcile" if context["pending"]["count"] else (
            "verify_impl" if tip != run["base"] else "resume")
        view.update(action=action, context=context, next="核对来源、权限和实际差异后续原轮，未证明验收通过")
    if len(t["runs"]) > 1:
        old = t["runs"][-2]
        if old.get("review", {}).get("decision") == "return":
            view["rework"] = dict(reason=old["review"]["reason"], revision=old["revision"],
                                  implementation=old["delivery"]["implementation"], report=old["delivery"]["report"])
    verify_tip(root, branch, tip)
    return view


def resume(root, head, config, tasks, data, a, authorize):
    """Same Git objects and private routing as start/recover, without side effects."""
    role = tasks[a.key]["spec"]["role"] if a.key else "PM"
    route = authorize(root, data, role, a.session, config["roles"])
    branch = git(root, "symbolic-ref", "HEAD")
    if a.key:
        pm = rt.route(data, "PM")
        require(role != "PM" and branch != config["branch"] and route["host"] == pm["host"]
                and route["thread"] != pm["thread"] and route["cwd"] != pm["cwd"], "岗位路由或分支异常")
        view = _worker(root, tasks[a.key], config["roles"], data, branch, a)
    else:
        require(a.ticket is None and branch == config["branch"], "PM 在控制分支查询，不传票据")
        view = summary(root, head, tasks, data, recover=True, brief=True)
        view.update(head=head, inbox="仅本机未建卡请求，缺失时核对原岗位消息与已受理卡，空列表不证明无待办")
        if "migration" in config:
            view.update(history=config["migration"], recheck=sorted(config["roles"]))
        if git(root, "ls-tree", head, "--", ".agentdesk/notes/decisions.json"):
            view["decisions"] = ".agentdesk/notes/decisions.json"
        for row in view["tasks"]:
            t = tasks[row["id"]]
            row["revision"] = t["revision"]
            row["goal"] = t["spec"]["goal"]
    require(commit(root, config["branch"]) == head and rt.read(root, config["id"]) == data,
            "读取期间控制基线或本机记录已变化，重新核对")
    return view
