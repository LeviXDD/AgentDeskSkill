"""Read-only V2 inventory. No authorization, adoption, validation or route writes."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import re
import stat

from validate_project import SCHEMA_VERSION, STATES
from v3_git import blob, commit, git
from v3_migration_source import _check_git
from v3_store import BUNDLE, V2, detect, parse, path_at, require, root_of


def _changes(root):
    counts = dict(staged=0, tracked=0, untracked=0, ds_store=0, ignored_pm=0)
    status = git(root, "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all")
    for row in filter(None, status.split("\0")):
        if row.startswith("?? "):
            p = root / row[3:]
            finder = p.name == ".DS_Store" and stat.S_ISREG(p.lstat().st_mode)
            counts["ds_store" if finder else "untracked"] += 1
        else:
            counts["staged"] += int(row[0] != " ")
            counts["tracked"] += int(row[1] != " ")
    counts["ignored_pm"] = git(root, "ls-files", "-z", "--others", "--ignored",
                               "--exclude-standard", "--", "docs/pm").count("\0")
    return counts


def custom_rules(text, template):
    """Exclude only the exact V2 suffix which migration is allowed to replace."""
    marker = "## 必须遵守的规则"
    suffix = template[template.index(marker):] if marker in template else ""
    return text[:-len(suffix)] if suffix and text.endswith(suffix) else text


def communication_review(before, after=None):
    """Advisory only. Return bounded line references, never project text or permissions."""
    locations = []
    for label, text in (("原", before), ("新", after)):
        numbers = []
        for n, line in enumerate((text or "").splitlines(), 1):
            if re.search(r"咨询席|研讨席|\bconsultation\b", line, re.I):
                continue
            if not re.search(r"回调|主动通知|主动收取|\b(?:callbacks?|pickup|notify\s+(?:the\s+)?PM)\b", line, re.I):
                continue
            if re.search(r"必须|务必|强制|禁止|不可|不得|不允许|无法|停派|停止|才可|"
                         r"\b(?:must|shall|requires?|required|mandatory|cannot|stop|forbid|forbidden|never)\b",
                         line, re.I):
                numbers.append(f"L{n}")
        if numbers:
            locations.append(label + ",".join(numbers[:6]) + ("…" if len(numbers) > 6 else ""))
    if locations:
        return ("AGENTS.md " + " / ".join(locations) +
                " 可能限制回调或收取。派发前核对项目约定与授权，禁止用 pickup 冒充或绕过必需回调。")


def _agents(root):
    path = path_at(root, "AGENTS.md")
    if not path.exists():
        return "absent", None
    require(path.is_file(), "请检查项目约定文件")
    text = path.read_text(encoding="utf-8")
    template = (BUNDLE / "assets/project-template/AGENTS.md").read_text(encoding="utf-8")
    custom = custom_rules(text, template)
    standard = custom != text and not re.search(
        r"docs/pm|\.agentdesk/runtime|AGENTDESK\.lock|AgentDesk V2|tasks\.yaml", custom, re.I)
    return ("template" if standard else "review"), communication_review(custom)


def _pm_location(root):
    path = path_at(root, ".agentdesk/runtime/routes.yaml")
    if not path.exists():
        return "unknown"
    require(path.is_file(), "请检查旧岗位路由文件")
    record = parse(path.read_text(encoding="utf-8"))
    pm = record.get("routes", {}).get("PM", {})
    saved = pm.get("worktree")
    if pm.get("status") != "verified" or not isinstance(saved, str) or not Path(saved).is_absolute():
        return "unknown"
    # Never inspect a directory named in untrusted routing data.
    return "control" if saved == str(root) else "different"


def readiness(root: Path) -> dict:
    """Count current ledger rows and committed report/outbox files. Suppress private diagnostics."""
    try:
        require(not (root.is_symlink() or (root / ".git").is_symlink()), "请使用真实工作树")
        root = root_of(root)
        _check_git(root)
        protocol = detect(root)["protocol"]
        require(protocol in ("v2", "legacy-unpinned"), "仅盘点 V2 项目")
        head = commit(root)
        had_lock = bool(git(root, "ls-tree", head, "--", V2))
        committed = (had_lock and protocol == "v2"
                     and blob(root, head, V2).encode() == path_at(root, V2).read_bytes())
        path = path_at(root, "docs/pm/state/tasks.yaml")
        require(path.is_file(), "请核对 V2 账本")
        ledger = parse(path.read_text(encoding="utf-8"))
        rows = ledger["tasks"]
        require(ledger["schema_version"] == SCHEMA_VERSION and isinstance(rows, list)
                and all(row.get("state") in STATES for row in rows), "请核对 V2 账本")
        counts = Counter(row["state"] for row in rows)
        active = sum(row.get("current_dispatch") is not None for row in rows)
        files = git(root, "ls-tree", "-rz", "--name-only", head, "--",
                    "docs/pm/reports", "docs/pm/outbox").split("\0")
        reports = sum(f.startswith("docs/pm/reports/") and f.endswith(".md") for f in files)
        outbox = sum(f.startswith("docs/pm/outbox/") and f.endswith(".yaml") for f in files)
        agents, review = _agents(root)
        pm, changes = _pm_location(root), _changes(root)
    except (KeyError, ValueError, TypeError, AttributeError, OSError):
        raise ValueError("无法盘点，请核对 Git 配置、V2 版本、记录格式及文件类型") from None

    steps = []
    if any(changes.values()):
        steps.append("先保全并核对全部改动和未跟踪记录，建议用干净副本演练。不可自动清理或略过。")
    if active or any(counts[k] for k in ("dispatched", "in_progress", "review_ready", "accepted")):
        steps.append("在 V2 处理在途派单、验收和集成。")
    if not committed and (had_lock or protocol == "v2"):
        steps.append("版本锁与 HEAD 不一致。保全现场，核对首次认领进度和恢复记录，勿重复认领。")
    elif protocol == "legacy-unpinned":
        steps.append("先用可信 V2 包单独预演首次认领，核验提交后再迁移。")
    if reports > len(rows) or outbox > len(rows):
        steps.append("逐轮核对历史返工、交付和回执。")
    if agents == "review":
        steps.append("保留业务约定，核对 AGENTS.md，仍含旧流程时提供 V3 全文。")
    if review:
        steps.append(review)
    if pm != "control":
        steps.append("核实原 PM 会话身份和控制树目录。")
    steps.append("仅盘点，完成上述核对并冻结派发后再执行 preview。")
    return dict(protocol=protocol, lock_committed=committed, inventory_only=True, changes=changes, counts=dict(counts),
                active_dispatches=active, report_files=reports, outbox_files=outbox,
                agents=agents, pm_location=pm, next=steps)
