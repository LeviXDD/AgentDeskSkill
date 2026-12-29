"""Pure migration of validated V2 cards. No tickets, approvals or V3 history are synthesized."""
from __future__ import annotations

import json
import heapq
from copy import deepcopy
import re
from graphlib import TopologicalSorter, CycleError

from v3_store import nonempty, public, require, strings, validate_roles
from v3_tasks import spec_ok

HISTORY = {"integrated", "cancelled", "superseded"}
PENDING = {"draft", "ready", "blocked", "returned"}
RISKS = {"L0": "routine", "L1": "routine", "L2": "elevated", "L3": "owner", "L4": "owner"}
FIELDS = {"goal", "accept", "paths", "checks", "role", "risk"}


def _unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "卡片含重复字段")
        result[key] = value
    return result


def _scalar(raw):
    if raw.startswith(('[', '{', '"')):
        try:
            return json.loads(raw, object_pairs_hook=_unique)
        except json.JSONDecodeError:
            # V2 permits unquoted simple words in a flow sequence.
            require(re.fullmatch(r"\[[\w./*-]+(?:, *[\w./*-]+)*\]", raw),
                    "列表或对象须使用 JSON 或缩进的 V2 模板格式")
            return [v.strip() for v in raw[1:-1].split(",")]
    if raw.startswith("'"):
        require(len(raw) > 1 and raw.endswith("'"), "未闭合的字符串")
        return raw[1:-1].replace("''", "'")
    if re.fullmatch(r"[0-9]+", raw):
        return int(raw)
    require(not raw.startswith(("!", "&", "*", "|", ">")), "不支持此 YAML 表达式")
    return {"null": None, "~": None, "true": True, "false": False}.get(raw, raw)


def _frontmatter(lines):
    # The V2 validator ignores some YAML list items. Parse the documented block
    # sequences as well as inline JSON, rejecting unrecognized constructs.
    tokens = []
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        require("\t" not in line, "字段缩进只支持空格")
        indent, raw = len(line) - len(line.lstrip()), line.strip()
        if raw.startswith("- "):
            tokens.append((indent, "-"))
            indent, raw = indent + 2, raw[2:].strip()
        tokens.append((indent, raw))
    tokens.reverse()

    def read(depth=0):
        require(depth < 10 and tokens, "卡片结构异常")
        level, token = tokens[-1]
        seq = token == "-"
        result = [] if seq else {}
        while tokens and tokens[-1][0] == level:
            _, line = tokens.pop()
            if seq:
                require(line == "-" and tokens and tokens[-1][0] > level, "列表项不完整")
                if re.match(r"^\w+:", tokens[-1][1]):
                    result.append(read(depth + 1))
                else:
                    result.append(_scalar(tokens.pop()[1]))
            else:
                key, sep, value = line.partition(":")
                require(sep and re.fullmatch(r"[a-zA-Z_]\w*", key) and key not in result,
                        "任务卡字段重复或语法不支持")
                value = value.strip()
                if value:
                    result[key] = _scalar(value)
                else:
                    require(tokens and tokens[-1][0] > level, "空字段请显式使用 null、[] 或 {}")
                    result[key] = read(depth + 1)
        return result

    data = read()
    require(not tokens and isinstance(data, dict), "无法完整解析任务卡")
    return data


def parse_card(text):
    """Read V2 template sections without treating instructions in prose as commands."""
    parts = re.split(r"^---[ \t]*\r?$", text, maxsplit=2, flags=re.M)
    require(len(parts) == 3 and not parts[0].strip(), "缺少 V2 任务卡元数据")
    card = _frontmatter(parts[1].splitlines())
    sections = re.split(r"^##[ \t]+([^\r\n]+)", parts[2], flags=re.M)
    for name, body in zip(sections[1::2], sections[2::2]):
        label = name.strip()
        if label in ("范围", "Scope") and body.strip():
            require("scope" not in card, "重复的范围章节")
            card["scope"] = body.strip()
        if label in ("目标", "Goal", "验收标准", "Acceptance criteria"):
            field = "goal" if label in ("目标", "Goal") else "accept"
            require(field not in card, "重复的目标或验收章节")
            if body.strip():
                card[field] = body.strip() if field == "goal" else [
                    v.strip() for v in re.split(r"^[ \t]*[-*+] +(?:\[[ xX]\] +)?", body, flags=re.M)
                    if v.strip()]
    return card


def _source(row):
    key, state = row["task_id"], row["state"]
    require(isinstance(key, str) and re.fullmatch("TC-[0-9]{3,}", key), "任务编号异常")
    require(state in HISTORY | PENDING and row["current_dispatch"] is None,
            key + " 含在途、未集成或未知任务，先在 V2 收尾")
    if state == "blocked":
        require(row.get("blocked_attempt_valid") is False and
                row.get("resume_state") in ("draft", "ready", "returned") and
                row.get("delivery_state") in ("none", "invalid", "rejected") and
                row.get("integration_state") != "failed", key + " 阻塞中的旧轮次必须先核实并关闭")
    if state == "integrated":
        require(row["integration_state"] in ("integrated", "not_applicable") and
                row["delivery_state"] == "accepted" and
                all(re.fullmatch("[0-9a-f]{40}", row[k]) for k in ("accepted_commit", "integrated_commit")),
                key + " 缺少集成证据")
    if state in PENDING:
        expected = {"returned": "rejected", "draft": "none", "ready": "none"}
        require(row.get("accepted_commit") is None and row.get("integrated_commit") is None and
                row.get("integration_state") in ("pending", "not_applicable") and
                (state == "blocked" or row.get("delivery_state") == expected[state]),
                key + " 含未处置的旧交付")
    return {k: row[k] for k in ("state", "revision", "task_card_path", "task_card_commit",
                                "integrated_commit", "accepted_commit", "integration_state",
                                "blocked_kind", "resume_state", "review_after") if row.get(k) is not None}


def _dependencies(items, mapping):
    require(isinstance(items, list), "依赖字段格式错误")
    deps, complete = [], []
    for item in items:
        if isinstance(item, str):
            item = {"task_id": item}
        require(isinstance(item, dict) and set(item) <= {"task_id", "required_state", "required_commit"},
                "依赖字段格式错误")
        key = item["task_id"]
        target = mapping.get(key)
        require(target and target["state"] not in ("cancelled", "superseded"), "依赖缺失、已取消或已替代")
        state = item.get("required_state", "integrated")
        if state == "accepted":
            require(target["state"] == "integrated" and
                    item.get("required_commit") == target["accepted_commit"], "依赖验收提交不符")
        else:
            require(state == "integrated" and item.get("required_commit") is None, "依赖条件不明确")
        if target["state"] == "integrated":
            complete.append(key)
        else:
            deps.append(target["target"])
    require(len(set(deps + complete)) == len(items), "重复依赖")
    return deps, complete


def _paths(items, blocked=False):
    require(strings(items), "路径必须是数组")
    # The only glob with an exact V3 equivalent is a directory followed by **.
    result = [p[:-2] if p.endswith("/**") else p for p in items]
    if blocked:
        # V3 always protects these paths, even when omitted from blocked.
        result = [p for p in result if p not in ("docs/pm/", "AGENTS.md", ".agentdesk/", ".git/")]
    return result


def _checks(items):
    require(isinstance(items, list), "检查字段格式错误")
    result = []
    for item in items:
        if isinstance(item, str):
            result.append(item)
        else:
            require(isinstance(item, dict) and set(item) <= {"check_id", "required"}
                    and isinstance(item.get("required", True), bool), "未知的检查要求")
            if item.get("required", True):
                result.append(item["check_id"])
    return result


def _pending(key, card, row, mapping, changes):
    if isinstance(card, str):
        card = parse_card(card)
    require(card["task_id"] == key and card["revision"] == row["revision"]
            and card["schema_version"] == "agentdesk.task-card/v2", "任务卡身份不符")
    require(isinstance(changes, dict) and set(changes) <= FIELDS, "不支持此补全字段")
    fields = dict(goal=card.get("goal"), accept=card.get("accept"), role=card.get("role_id"),
                  risk=card.get("risk"), paths=_paths(card.get("allowed_paths", [])),
                  checks=_checks(card.get("required_checks", [])))
    for field, value in changes.items():
        require(field == "role" or fields[field] in (None, "", []), "不能替换已有的任务规格")
        fields[field] = value
    require(all(fields.values()), "请补全 " + ",".join(k for k, v in fields.items() if not v))
    require(strings(fields["accept"]) and nonempty(fields["goal"]), "请明确目标和验收标准")
    require(not any(re.fullmatch(r"`?<[^>]+>`?", v.strip()) for v in [fields["goal"]] + fields["accept"]),
            "目标或验收标准仍含模板占位符")
    if card.get("scope"):
        require(nonempty(card["scope"]), "范围格式错误")
        fields["accept"] = fields["accept"] + ["原范围约束 " + card["scope"]]
    require(fields["risk"] in RISKS, "风险必须为 L0 至 L4")
    state, info = row["state"], mapping[key]
    info.update(role=card.get("role_id"), risk=fields["risk"], priority=card.get("priority"))
    fields["risk"] = RISKS[fields["risk"]]
    fields["blocked"] = _paths(card.get("blocked_paths", []), blocked=True)
    fields["depends"], info["satisfied_by_v2"] = _dependencies(card.get("depends_on", []), mapping)
    conflicts = card.get("conflict_surfaces", {})
    require(isinstance(conflicts, dict) and set(conflicts) <= {"paths", "symbols", "contracts", "migrations"}
            and all(strings(x) for x in conflicts.values()), "冲突面不明确")
    fields["surfaces"] = sorted({v for values in conflicts.values() for v in values})
    fields["kind"] = "qa" if card.get("type") in ("qa", "review") else "code"
    fields["model_policy"] = dict(min_model_tier=card.get("min_model_tier", "inherit"),
                                  required_model_capabilities=card.get("required_model_capabilities", []),
                                  v2_role=card.get("role_id"), v2_risk=info["risk"])
    gate = card.get("owner_approval", {})
    require(isinstance(gate, dict) and (not gate or gate.get("gate") in (
        "none", "before_dispatch", "before_acceptance", "before_integration")),
        "原审批字段格式错误")
    if gate and (gate.get("gate") != "none" or gate.get("required_capabilities")):
        fields["risk"] = "owner"
        info["approval_gate"] = gate
    task = dict(id=info["target"], revision=1, runs=[], spec=fields)
    if state == "blocked":
        require(all(nonempty(row.get(k)) for k in ("blocked_reason", "blocked_owner", "unblock_condition")),
                "缺少阻塞信息")
        task["hold"] = dict(reason=row["blocked_reason"], owner=row["blocked_owner"],
                            until=row["unblock_condition"])
    elif (state != "ready" or changes or fields["risk"] != "routine" or not gate
          or not {"depends_on", "blocked_paths", "conflict_surfaces", "type"} <= set(card)):
        task["hold"] = dict(reason=f"V2 {key} ({state}) 待复核", owner="PM",
                            until="确认范围、返工或审批条件及岗位模型后恢复")
    return task


def convert(ledger, cards, roles, overrides=None):
    """Return tasks and a complete source index. Caller verifies Git and V2 evidence first."""
    require(isinstance(ledger, dict) and ledger.get("schema_version") == "agentdesk.tasks/v2"
            and isinstance(ledger.get("tasks"), list) and isinstance(cards, dict), "需要 V2 任务账本和任务卡")
    overrides = {} if overrides is None else overrides
    tasks, mapping, pending = {}, {}, {}
    try:
        validate_roles(roles)
        for row in ledger["tasks"]:
            key = row["task_id"]
            require(key not in mapping, "重复 V2 任务")
            info = mapping[key] = _source(row)
            info["target"] = None
            if row["state"] in PENDING:
                pending[key] = row
                info["target"] = f"T{len(pending):03d}"
        require(isinstance(overrides, dict) and set(overrides) <= set(pending), "补全对象必须是待接续任务")
        for key, row in pending.items():
            t = _pending(key, cards[key], row, mapping, overrides.get(key, {}))
            tasks[t["id"]] = t
        for t in tasks.values():
            spec_ok(t["spec"], roles, tasks)
        # V3 revisions may only depend on earlier IDs. Preserve ledger order
        # among eligible rows, including unordered or reverse-ordered V2 ledgers.
        graph = TopologicalSorter({k: t["spec"]["depends"] for k, t in tasks.items()})
        graph.prepare()
        available, ids, ordered = [], {}, {}
        while graph.is_active():
            for key in graph.get_ready():
                heapq.heappush(available, (int(key[1:]), key))
            _, key = heapq.heappop(available)
            task = tasks[key]
            ids[key] = task["id"] = f"T{len(ordered)+1:03d}"
            task["spec"]["depends"] = [ids[dep] for dep in task["spec"]["depends"]]
            ordered[task["id"]] = task
            graph.done(key)
        for info in mapping.values():
            if info["target"]:
                info["target"] = ids[info["target"]]
        tasks = ordered
        public(tasks)
        public(mapping)
        return deepcopy((tasks, mapping))
    except CycleError as exc:
        raise ValueError("存在循环依赖") from exc
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("V2 任务结构不完整或无效") from exc
