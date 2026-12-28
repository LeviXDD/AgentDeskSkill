#!/usr/bin/env python3
"""Explicit V2 handover. Preview is read-only. Only the verified PM applies a reviewed plan."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_compatibility import CompatibilityError
from v3_git import ancestor, blob, commit, git
import v3_runtime as rt
from v3_pm import route
from v3_store import (PROJECT, PROTOCOL, clean, config_at, detect, encode, identity, nonempty,
                      parse, path_at, public, require, root_of, task_path, tasks_at, validate_roles)
from v3_migration_map import convert
from v3_migration_source import inspect_v2, legacy_parent, retained_report, runtime_digest
from v3_migration_readiness import communication_review, custom_rules, readiness

HISTORY = "docs/agentdesk-history"
ARCHIVE = HISTORY + "/v2"
GUIDE = HISTORY + "/MIGRATION.md"
RECORD = ".agentdesk/migration.json"
SCHEMA = "agentdesk.migration/v2-to-v3.1"


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     allow_nan=False).encode()).hexdigest()


def tree(root, rev, path):
    value = git(root, "rev-parse", "--verify", rev + ":" + path)
    require(re.fullmatch("[0-9a-f]{40}", value), "缺少历史树")
    return value


def entries(root, head):
    # Keep exact original blob IDs and executable bits. Never move an untracked file.
    result = {}
    rows = git(root, "ls-tree", "-rz", head, "--", "docs/pm").split("\0")
    for row in filter(None, rows):
        info, rel = row.split("\t", 1)
        mode, kind, oid = info.split()
        require(mode in ("100644", "100755") and kind == "blob" and rel.startswith("docs/pm/")
                and rel.isprintable() and "\\" not in rel, "V2 含非普通文件或特殊文件名")
        result[rel] = (mode, oid)
    require("docs/pm/AGENTDESK.lock.json" in result, "V2 锁必须已提交")
    return result


def preflight(root, head):
    clean(root)
    require(detect(root)["protocol"] == "v2", "需要有锁且未迁移的 V2 项目")
    require(not path_at(root, HISTORY).exists(), "历史目录已存在，禁止覆盖")
    paths = entries(root, head)
    for rel in paths:
        require(path_at(root, rel).is_file(), "工作树缺少 V2 记录")
    require(not git(root, "ls-files", "-z", "--others", "--", "docs/pm"),
            "docs/pm 中有未跟踪或被忽略的文件，请先保全")
    local = path_at(root, ".agentdesk")
    if local.exists():
        require(local.is_dir() and all(p.name == "runtime" and not p.is_symlink()
                                     and p.is_dir() for p in local.iterdir()),
                "发现其他 .agentdesk 记录，禁止覆盖")
    require(not git(root, "ls-tree", head, "--", ".agentdesk", HISTORY),
            "旧运行数据或历史目录已被跟踪")
    require(all(s.startswith("H ") for s in git(root, "ls-files", "-v", "--", "AGENTS.md", "docs/pm").splitlines()),
            "请先处理跳过检查的管理文件")
    return paths


def instructions(root, head, source, replacement):
    path = path_at(root, "AGENTS.md")
    if not path.exists():
        require(replacement is None, "项目没有 AGENTS.md")
        return None, None
    old = blob(root, head, "AGENTS.md")
    require(old == path.read_text(encoding="utf-8"), "AGENTS.md 已变化")
    template = (source / "assets/project-template/AGENTS.md").read_text(encoding="utf-8")
    custom = custom_rules(old, template)
    if replacement is not None:
        require(nonempty(replacement), "请提供人工核对过的完整项目约定")
        new = replacement
    elif custom != old:
        # Never erase a project-specific condition appended to the mode line.
        new = re.sub(r"(?m)^- 接入级别：`(?:lite|standard|automated)`$", "- 协作协议：AgentDesk V3", custom)
        new += ("## AgentDesk V3\n\n按项目锁使用 V3。任务见 `.agentdesk/tasks/`，"
                "历史与未完成事项的对应关系见 `docs/agentdesk-history/MIGRATION.md`。"
                "派发前核对原卡、风险、检查与岗位策略。独立验收后按授权集成。\n")
    else:
        new = old
    review = communication_review(custom, new)
    require(not re.search(r"docs/pm|\.agentdesk/runtime|AGENTDESK\.lock|AgentDesk V2|tasks\.yaml", new, re.I),
            "请保留自定义约定并用 agents 提供已复核的 V3 版 AGENTS.md。" + (review or ""))
    return (new if new != old else None), review


def live(root, roles, meta, old, session, project_roots=None):
    require(set(meta) == set(roles) and session == meta["PM"]["id"], "需原 PM 本人和全部岗位的实时元数据")
    separate = meta["PM"]["cwd"] != str(root)
    require(project_roots is None or separate, "PM 已在控制树，无需 project_roots")
    data, heads = {}, {}
    for key in ["PM"] + sorted(set(roles) - {"PM"}):
        m = meta[key]
        if key in old:
            require(m == old[key], f"{key} 与原 V2 会话不符，先在旧项目核对，不自动替换岗位")
        if key == "PM" and separate:
            require(key in old, "启动目录分离时需有已核实的原 PM 路由")
            rt.pm_anchor(root, m["cwd"], project_roots)
            m = dict(m, cwd=str(root))
        route(root, {"roles": roles}, data, key, m)
        if key == "PM" and separate:
            data["routes"][key]["host_cwd"] = meta[key]["cwd"]
        cwd = Path(m["cwd"])
        clean(cwd)
        heads[key] = commit(cwd)
    return data, heads


def guide(record):
    info = record["summary"]
    lines = ["# V2 至 V3 项目交接", "", f"原版本 `{info['release']}`，迁移基线 `{info['base']}`。",
             "原始管理记录见 [V2 档案](v2/)。V3 仅接续未完成项，历史统计不计入 V3 完成量。",
             "", "## 岗位", ""]
    lines[4:4] = info["warnings"]
    if record.get("communication_review"):
        lines[4:4] = [record["communication_review"]]
    if info.get("legacy_base"):
        lines[2] = f"原项目未锁定版本，首次认领使用 `{info['release']}`，迁移基线 `{info['base']}`。"
        lines.insert(4, f"认领前基线 `{info['legacy_base']}`。首次认领版本不代表历史执行版本。")
    if info.get("pm_separate"):
        lines.insert(4, "原 PM 启动目录与控制树分开。核对宿主项目后在控制树运行命令。")
    if "transport" in info:
        t = info["transport"]
        lines.insert(4, f"共 {t['dispatches']} 轮派单，含 {t['returned_history']} 轮历史退回，"
                     f"已核对 {t['receipt_pairs']} 对传输回执。旧回执仅供追溯。")
    lines.extend(f"- {key} · {title}" for key, title in sorted(record["roles"].items()))
    lines.extend(["", "## 仍适用的决策与风险", "", record["decisions"] or "参阅 V2 档案及原项目约定。",
                  "", "## 任务对应关系", "", "| 原任务 | 迁移前状态 | 接续 |", "|---|---|---|"])
    for k, row in sorted(record["mapping"].items()):
        lines.append(f"| {k} | {row['state']} | {row['target'] or '仅归档'} |")
    return "\n".join(lines) + "\n"


def prepare(root, source, obj, session):
    require(set(obj) <= {"goal", "routes", "overrides", "decisions", "agents", "project_roots"}, "未知迁移输入")
    head = commit(root)
    branch = git(root, "symbolic-ref", "HEAD")
    snapshot = inspect_v2(root, source)
    paths = preflight(root, head)
    roles = snapshot["roles"]
    validate_roles(roles)
    ledger = snapshot["ledger"]
    require(nonempty(obj.get("goal")) and isinstance(obj.get("decisions", ""), str), "需要真实项目目标")
    overrides = obj.get("overrides", {})
    tasks, mapping = convert(ledger, snapshot["cards"], roles, overrides)
    require(set(mapping) == {t["task_id"] for t in ledger["tasks"]}, "迁移任务未完全覆盖")
    counts = dict(Counter(x["state"] for x in mapping.values()))
    summary = dict(release=snapshot["release"], base=head, counts=counts, carried=len(tasks),
                   transport=snapshot["transport"],
                   archived=len(mapping) - len(tasks), guide=GUIDE, warnings=snapshot.get("warnings", []))
    if snapshot["legacy"]:
        summary["legacy_base"] = snapshot["legacy"]
    if snapshot["routes"].get("PM", {}).get("cwd", str(root)) != str(root):
        summary["pm_separate"] = True
    record = dict(schema=SCHEMA, summary=summary, roles=roles, mapping=mapping, reports=snapshot["reports"],
                  decisions=obj.get("decisions", ""), overrides=overrides)
    agents, review = instructions(root, head, source, obj.get("agents"))
    if review:
        record["communication_review"] = review
    package = identity()
    config = dict(protocol=PROTOCOL, package=package, branch=branch, goal=obj["goal"],
                  roles=roles, migration=summary)
    # A new ID for a new base/version. No workstation information in tracked files.
    config["id"] = digest([config, record, tasks])[:32]
    outputs = {PROJECT: encode(config), RECORD: encode(record), GUIDE: guide(record)}
    outputs.update({task_path(k): encode(t) for k, t in tasks.items()})
    if agents is not None:
        outputs["AGENTS.md"] = agents
    public(outputs)
    require(not rt.read(root, config["id"]), "已存在同一迁移的本机状态，先复核上次迁移及回退")
    meta = obj.get("routes", {})
    view = dict(summary, roles=roles, old_bindings=sorted(snapshot["routes"]),
                switch_agents=agents is not None, target=package["skill_release"],
                pending={k: v["target"] for k, v in mapping.items() if v["target"]},
                holds=[key for key, t in tasks.items() if t.get("hold")])
    if review:
        view["communication_review"] = review
    data = None
    if meta:
        data, heads = live(root, roles, meta, snapshot["routes"], session, obj.get("project_roots"))
        view["approval"] = digest([outputs, meta, heads, snapshot["private"], obj.get("project_roots")])
    else:
        view["next"] = "仅盘点。由原 PM 核实全部岗位并传 routes 后再预演"
    require(commit(root) == head and git(root, "symbolic-ref", "HEAD") == branch, "预演基线已变更")
    return view, config, data, paths, outputs, snapshot["private"]

def run(root, *args, index=None, stdin=None):
    env = dict(os.environ, GIT_NO_REPLACE_OBJECTS="1", GIT_TERMINAL_PROMPT="0")
    if index:
        env["GIT_INDEX_FILE"] = str(index)
    p = subprocess.run(["git", "--literal-pathspecs", *args], cwd=root, input=stdin,
                       env=env, capture_output=True, timeout=90)
    require(p.returncode == 0, "Git " + args[0] + " 失败，保留现场并检查 git status。" +
            p.stderr.decode("utf-8", "replace")[:240])
    return p.stdout


def names(root, base, rev):
    return set(filter(None, git(root, "diff", "--no-renames", "--name-only", "-z",
                               base, rev, "--").split("\0")))


def install(root, config, paths, outputs, private):
    """Construct an exact tree in a temporary index. Refuse mixed commits or overwrites."""
    base = config["migration"]["base"]
    branch = config["branch"]
    additions = {}
    for path, value in paths.items():
        additions[ARCHIVE + path[len("docs/pm"):]] = value
    for path, text in outputs.items():
        target = path_at(root, path)
        require(path == "AGENTS.md" or not target.exists(), "迁移目标已存在")
        mode = git(root, "ls-tree", base, "--", path).split()[0] if path == "AGENTS.md" else "100644"
        oid = run(root, "hash-object", "-w", "--stdin", stdin=text.encode()).decode().strip()
        additions[path] = mode, oid
    wanted = sorted(set(paths) | set(additions))
    filenames = lambda files: b"".join(k.encode() + b"\0" for k in files)
    ignored = subprocess.run(["git", "check-ignore", "--no-index", "-z", "--stdin"], cwd=root,
                             input=filenames(additions), capture_output=True)
    require(ignored.returncode == 1, "目标记录被 Git 忽略，先复核忽略规则")
    with tempfile.TemporaryDirectory(prefix="agentdesk-index-") as tmp:
        idx = Path(tmp) / "index"
        run(root, "read-tree", base, index=idx)
        lines = [f"0 {'0' * 40}\t{k}" for k in paths]
        lines.extend(f"{m} {oid}\t{k}" for k, (m, oid) in additions.items())
        run(root, "update-index", "-z", "--index-info", index=idx, stdin=filenames(lines))
        target_tree = run(root, "write-tree", index=idx).decode().strip()
        patch = run(root, "diff", "--cached", "--binary", "--no-ext-diff", "--no-textconv",
                    "--no-renames", "--src-prefix=a/", "--dst-prefix=b/", base, "--", index=idx)
    require(names(root, base, target_tree) == set(wanted), "迁移包含计划外改动")
    run(root, "apply", "--check", "--index", "--whitespace=nowarn", "-", stdin=patch)
    clean(root)
    require(commit(root) == base and git(root, "symbolic-ref", "HEAD") == branch, "分支已变化")
    ref = "refs/agentdesk-v3/" + config["id"] + "/before-migration"
    if not git(root, "for-each-ref", "--format=%(refname)", ref):
        run(root, "update-ref", "--no-deref", ref, base, "0" * 40)
    require(commit(root, ref) == base, "原恢复点不匹配")
    require(runtime_digest(path_at(root, ".agentdesk/runtime")) == private, "旧运行现场变化，请重新预演")
    run(root, "apply", "--index", "--whitespace=nowarn", "-", stdin=patch)
    require(run(root, "write-tree").decode().strip() == target_tree and commit(root) == base
            and git(root, "symbolic-ref", "HEAD") == branch and not git(root, "diff", "--name-only"),
            "索引或工作树有并发变化，停止提交并核对")
    run(root, "commit", "-m", "AgentDesk: archive V2 and hand off pending tasks to V3",
        "--only", "--pathspec-from-file=-", "--pathspec-file-nul", stdin=filenames(wanted))
    rev = commit(root)
    require(git(root, "rev-list", "--parents", "-1", rev).split() == [rev, base] and
            tree(root, rev, "") == target_tree, "提交树或父提交不符合计划，禁止派发")
    return rev


def verify(root):
    """Audit the original migration even after further deliveries and a fresh clone."""
    config = config_at(root)
    require(git(root, "symbolic-ref", "HEAD") == config["branch"], "请在 PM 控制分支核验")
    head = commit(root)
    info = config["migration"]
    base = info["base"]
    require(ancestor(root, base, head), "缺少原始基线")
    if "transport" in info:
        require(legacy_parent(root, base) == info.get("legacy_base"), "首次认领基线不一致")
    first = git(root, "rev-list", "--first-parent", "--reverse", f"{base}..{head}", "--").splitlines()
    require(first and git(root, "rev-list", "--parents", "-1", first[0]).split() == [first[0], base],
            "迁移提交不在预期主线上")
    rev = first[0]
    original = parse(blob(root, rev, PROJECT))
    require(all(original[k] == config[k] for k in ("id", "protocol", "branch", "migration", "package"))
            and all(config["roles"].get(k) == v for k, v in original["roles"].items()), "迁移身份或岗位变化")
    record = parse(blob(root, rev, RECORD))
    if "transport" in info:
        require(len(record["reports"]) == info["transport"]["dispatches"], "历史报告数量不符")
        for path, sha in record["reports"].items():
            retained_report(root, base, path, sha)
    require(record["schema"] == SCHEMA and record["summary"] == info and record["roles"] == original["roles"]
            and blob(root, head, RECORD) == encode(record), "交接记录漂移")
    require(tree(root, base, "docs/pm") == tree(root, rev, ARCHIVE) and
            tree(root, rev, HISTORY) == tree(root, head, HISTORY)
            and blob(root, rev, GUIDE) == guide(record), "历史档案与基线不符")
    old = parse(blob(root, base, "docs/pm/state/tasks.yaml"))
    mapped = record["mapping"]
    require(len(old["tasks"]) == len(mapped) and
            all(mapped[t["task_id"]]["state"] == t["state"] for t in old["tasks"]), "历史任务未对齐")
    imported = tasks_at(root, rev)
    current = tasks_at(root, head)
    targets = [r["target"] for r in mapped.values() if r["target"]]
    require(len(targets) == len(imported) == info["carried"] and set(targets) == set(imported)
            and set(imported) <= set(current) and len(mapped) - len(imported) == info["archived"]
            and dict(Counter(t["state"] for t in old["tasks"])) == info["counts"], "任务数量或映射有误")
    proof = dict(original)
    pid = proof.pop("id")
    require(digest([proof, record, imported])[:32] == pid, "迁移时的任务内容不符")
    files = entries(root, base)
    wanted = set(files) | {ARCHIVE + k[len("docs/pm"):] for k in files}
    wanted.update([RECORD, PROJECT, GUIDE] + [task_path(k) for k in imported])
    changed = names(root, base, rev)
    require(changed - {"AGENTS.md"} == wanted, "迁移提交混入业务或未知改动")
    data = rt.read(root, pid)
    routes = data.get("routes", {})
    require(isinstance(routes, dict) and set(routes) <= set(config["roles"]), "本机路由结构损坏")
    checked = {}
    for key in sorted(routes, key=lambda k: k != "PM"):
        item = rt.route(data, key)
        require(item["title"] == config["roles"][key], "岗位名称与控制分支不符")
        if key == "PM" and info.get("pm_separate"):
            require("host_cwd" in item or item.get("relocated") is True, "PM 启动目录记录缺失，请重新核对绑定")
        if "host_cwd" in item:
            require(key == "PM" and info.get("pm_separate"), "项目未声明独立 PM 启动目录")
            rt.pm_anchor(root, item["host_cwd"], [str(root), item["host_cwd"]])
        # A partial recovery may still lack the PM. Validate the individual
        # fields, and wait for the PM before claiming the topology is valid.
        if "PM" in routes:
            rt.bind(root, checked, key, item["title"], item["thread"], item["host"], item["cwd"])
    missing = sorted(set(record["roles"]) - set(routes))
    clean(root)
    require(head == commit(root), "核对时 HEAD 改变")
    view = dict(verified=True, migration=rev, **info, rebind=missing, local_bindings_checked=not missing,
                next="核验真实岗位及消息，按需 bind 后 recover" if missing else "核对原会话并确认交接，再派发")
    if record.get("communication_review"):
        view["communication_review"] = record["communication_review"]
    return view


def main(args):
    if args.command == "readiness":
        return readiness(Path(args.project))
    root = root_of(args.project)
    if args.command == "verify":
        return verify(root)
    require(args.source and Path(args.source).is_absolute(), "请明确指定可信 V2 只读包的绝对路径")
    source = Path(args.source)
    obj = parse(sys.stdin.read() if args.data == "-" else args.data)
    view, config, data, paths, outputs, private = prepare(root, source, obj, args.session)
    if args.command == "preview":
        if args.full:
            view.update(mapping=parse(outputs[RECORD])["mapping"],
                        agents=outputs.get("AGENTS.md"),
                        tasks=[parse(v) for k, v in outputs.items() if k.startswith(".agentdesk/tasks/")])
        return view
    require(data and args.approve and args.approve == view["approval"], "缺少实时岗位或预演结果已变，请重新核对")
    pid = config["id"]
    with rt.lock(root, pid):
        require(not rt.read(root, pid), "已存在迁移现场，禁止重放")
        rev = install(root, config, paths, outputs, private)
        require(verify(root)["migration"] == rev, "迁移后校验失败")
        rt.write(root, pid, data)
        return verify(root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("readiness", "preview", "apply", "verify"))
    parser.add_argument("--project", default=".")
    parser.add_argument("--source", help="Trusted, immutable old skills/agentdesk directory")
    parser.add_argument("--session", default=os.environ.get("AGENTDESK_THREAD"))
    parser.add_argument("--data", default="{}", help="JSON or - for stdin")
    parser.add_argument("--approve", help="Exact reviewed preview fingerprint")
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(main(args), ensure_ascii=False, separators=(",", ":")))
    except (ValueError, OSError, KeyError, TypeError, AttributeError, IndexError,
            subprocess.SubprocessError, CompatibilityError) as exc:
        print(json.dumps({"error": str(exc)[:500], "next": "先核对状态、分支和版本。已提交则 verify，勿重复迁移"},
                         ensure_ascii=False), file=sys.stderr)
        sys.exit(1)
