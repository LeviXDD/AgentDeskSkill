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


def _agents(root):
    path = path_at(root, "AGENTS.md")
    if not path.exists():
        return "absent"
    require(path.is_file(), "请检查项目约定文件")
    text = path.read_text(encoding="utf-8")
    template = (BUNDLE / "assets/project-template/AGENTS.md").read_text(encoding="utf-8")
    suffix = template[template.index("## 必须遵守的规则"):]
    if text.endswith(suffix) and not re.search(r"docs/pm|\.agentdesk/runtime|AGENTDESK\.lock|AgentDesk V2|tasks\.yaml",
                                               text[:-len(suffix)], re.I):
        return "template"
    return "review"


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
        agents, pm, changes = _agents(root), _pm_location(root), _changes(root)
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
        steps.append("保留业务约定，人工核对 AGENTS.md 并提供 V3 全文。")
    if pm != "control":
        steps.append("核实原 PM 会话身份和控制树目录。")
    steps.append("仅盘点，完成上述核对并冻结派发后再执行 preview。")
    return dict(protocol=protocol, lock_committed=committed, inventory_only=True, changes=changes, counts=dict(counts),
                active_dispatches=active, report_files=reports, outbox_files=outbox,
                agents=agents, pm_location=pm, next=steps)
