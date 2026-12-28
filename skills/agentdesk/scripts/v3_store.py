"""Durable V3 records. Git owns public evidence, local routes never enter it."""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from check_compatibility import compute_bundle_digest, _writable_bundle_paths
from v3_git import git, commit, blob

BUNDLE = Path(__file__).resolve().parents[1]
PROJECT = ".agentdesk/project.json"
TASKS = ".agentdesk/tasks"
V2 = "docs/pm/AGENTDESK.lock.json"
PROTOCOL = "agentdesk.protocol/v3"
ID = re.compile(r"T[0-9]{3,}")
ROLE = re.compile(r"[A-Z][A-Z0-9_-]{0,31}")
PRIVATE = re.compile(
    r"(?i)(?:\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b|"
    r"/(?:Users|home|private|var/folders|tmp)/|[A-Z]:\\|"
    r"(?:thread_id|host_id|provider_receipt|session_id|api_key|password|access_token)\s*[=:]|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:ghp_|sk-)[A-Za-z0-9_-]{20,})"
)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse(text):
    def distinct(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), "JSON 存在重复键")
        return obj
    value = json.loads(text, object_pairs_hook=distinct)
    require(isinstance(value, dict), "需要 JSON 对象")
    return value


def public(value):
    if isinstance(value, dict):
        for k, v in value.items():
            require(k not in {"thread_id", "host_id", "provider_receipt", "session_id",
                              "worktree", "cwd", "token", "password", "api_key"}, "公开记录含本机字段")
            public(k)
            public(v)
    elif isinstance(value, list):
        for v in value:
            public(v)
    elif isinstance(value, str):
        require(not PRIVATE.search(value) and "\0" not in value, "先移除本机路径、会话 ID 或敏感信息")


def nonempty(s):
    return isinstance(s, str) and bool(s.strip())


def strings(values):
    return isinstance(values, list) and all(map(nonempty, values))


def encode(obj):
    public(obj)
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"


def identity():
    manifest = BUNDLE / "release-manifest.json"
    record = parse(manifest.read_text(encoding="utf-8"))
    require(record.get("default_protocol") == PROTOCOL, "本包未声明 V3")
    require(record["release_status"] == "stable" and record["source_commit"]
            and record["bundle_sha256"] and not _writable_bundle_paths(BUNDLE)
            and compute_bundle_digest(BUNDLE, manifest) == record["bundle_sha256"],
            "需要原锁定只读发布包，开发目录只可探测和预览接入")
    return {k: record[k] for k in ("skill_release", "bundle_sha256", "source_commit")}


def root_of(folder):
    require(not any(k in os.environ for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
                "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR", "GIT_ALTERNATE_OBJECT_DIRECTORIES")),
            "请移除 Git 仓库或索引路径覆盖")
    root = Path(folder).resolve(strict=True)
    require(root == Path(git(root, "rev-parse", "--show-toplevel")).resolve(), "请指定 Git 工作树根目录")
    return root


def path_at(root, rel):
    parts = Path(rel).parts
    require(parts and not Path(rel).is_absolute() and ".." not in parts, "非法记录路径")
    p = root
    for part in parts:
        p = p / part
        require(not p.is_symlink(), "记录路径不能经过符号链接")
    return p


def detect(root):
    v3 = path_at(root, PROJECT).is_file()
    legacy = any(path_at(root, f).exists() for f in (V2, "docs/pm/state/tasks.yaml",
                 "docs/pm/BOARD.md", "docs/pm/ROLES.md", "docs/pm/STATUS.md"))
    require(not (v3 and legacy), "检测到两套管理记录，停止写入并核对版本")
    if v3:
        config = parse((root / PROJECT).read_text(encoding="utf-8"))
        require(config["protocol"] == PROTOCOL, "未知项目协议")
        return {"protocol": "v3", "release": config["package"]["skill_release"]}
    if legacy:
        if not (root / V2).is_file():
            return {"protocol": "legacy-unpinned", "action": "只读盘点，禁止自动接入"}
        lock = parse((root / V2).read_text(encoding="utf-8"))
        require(lock["protocol"]["version"] == "agentdesk.protocol/v2", "未知旧项目协议")
        name = lock["skill"]["release"]
        require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", name), "非法版本名")
        return {"protocol": "v2", "release": name, "action": "按已锁定的不可变包继续"}
    if (root / ".agentdesk").exists() or (root / "docs/pm").exists() or (git(root, "rev-list", "--all", "-1") and git(root, "ls-tree", "HEAD", "--", ".agentdesk", "docs/pm")):
        return {"protocol": "unknown", "action": "已有管理目录，先检查，禁止覆盖"}
    return {"protocol": "new"}


def config_at(root):
    require(detect(root)["protocol"] == "v3", "仅适用于 V3，先运行 detect")
    raw = blob(root, commit(root), PROJECT)
    require(raw == (root / PROJECT).read_text(encoding="utf-8"), "项目配置与 HEAD 不一致")
    c = parse(raw)
    require(re.fullmatch("[a-f0-9]{32}", c["id"]) and c["protocol"] == PROTOCOL, "项目标识或协议异常")
    require(c["package"] == identity(), "项目锁定包不匹配，切回原版本")
    validate_roles(c["roles"])
    return c


def validate_roles(roles):
    require(isinstance(roles, dict) and "PM" in roles, "缺少 PM")
    names = set()
    for key, title in roles.items():
        require(ROLE.fullmatch(key) and nonempty(title)
                and re.fullmatch(r"[A-Za-z0-9_-]+ \. \S[^\r\n]*", title)
                and title == title.strip(), "岗位使用 FE 等逻辑 ID 及 01 . 前端工程师 形式的标题")
        number = title.split(" . ", 1)[0]
        require(number not in names, "岗位编号冲突")
        names.add(number)


def clean(root):
    require(not git(root, "status", "--porcelain=v1", "--untracked-files=all"), "当前工作树未清洁，保全改动后再继续")


def save(root, head, rel, record, message, *, new=False):
    """Commit just one controlled path. Never stash, force-add, reset, or touch unrelated files."""
    clean(root)
    require(commit(root) == head, "HEAD 已变化，重新读取")
    path = path_at(root, rel)
    text = encode(record)
    if new:
        require(not path.exists(), "已有同名记录，拒绝覆盖")
    else:
        require(path.is_file() and path.read_text(encoding="utf-8") == blob(root, head, rel),
                "原记录已变更，重新核对")
    env = dict(os.environ, GIT_NO_REPLACE_OBJECTS="1", GIT_TERMINAL_PROMPT="0")
    def run(*args):
        result = subprocess.run(["git", *args], cwd=root, env=env, text=True, capture_output=True)
        require(result.returncode == 0, "提交记录失败，已保留现场。检查 git status 和 Git 配置 " + result.stderr[:300])
    if new:
        ignored = subprocess.run(["git", "check-ignore", "--quiet", "--no-index", "--", rel], cwd=root, env=env)
        require(ignored.returncode == 1, "目标记录被忽略或 Git 检查失败，请先核对项目配置")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        tmp.write(text)
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        if new:
            os.link(tmp.name, path)
        else:
            os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    run("add", "--", rel)
    require(commit(root) == head, "提交前 HEAD 已变化，保留现场")
    run("commit", "--only", "-m", "AgentDesk V3 " + message, "--", rel)
    result = commit(root)
    require(git(root, "rev-list", "--parents", "-n", "1", result).split() == [result, head]
            and git(root, "diff", "--name-only", head, result, "--") == rel
            and blob(root, result, rel) == text, "实际提交与预期不一致，停止推进")
    return result


def task_path(key):
    require(ID.fullmatch(key), "任务编号应为 T001 等")
    return f"{TASKS}/{key}.json"


def report_path(t):
    return ".agentdesk/deliveries/{}-a{}.json".format(t["id"], len(t["runs"]))


def tasks_at(root, head):
    """One Git tree read and one batch of immutable blobs, even on long projects."""
    records = {}
    rows = git(root, "ls-tree", "-r", head, "--", TASKS).splitlines()
    if not rows:
        return records
    ids = []
    for row in rows:
        info, rel = row.split("\t", 1)
        mode, kind, oid = info.split()
        key = Path(rel).stem
        require(mode == "100644" and kind == "blob" and rel == task_path(key), "任务目录含未知文件")
        ids.append((key, oid))
    data = subprocess.run(["git", "--no-replace-objects", "cat-file", "--batch"], cwd=root,
                          input="".join(o + "\n" for _, o in ids).encode(), capture_output=True, check=True).stdout
    pos = 0
    for key, oid in ids:
        end = data.index(b"\n", pos)
        actual, kind, length = data[pos:end].decode().split()
        require(actual == oid and kind == "blob", "Git 对象读取异常")
        pos = end + 1
        t = parse(data[pos:pos + int(length)].decode())
        pos += int(length) + 1
        require(t["id"] == key, "任务编号不一致")
        records[key] = t
    return records

def preserve(root, pid, task, sha):
    """Anchor the verified report locally, even if a role branch later moves."""
    ref = f"refs/agentdesk-v3/{pid}/{task['id']}-a{len(task['runs'])}"
    env = dict(os.environ, GIT_NO_REPLACE_OBJECTS="1", GIT_TERMINAL_PROMPT="0")
    result = subprocess.run(["git", "update-ref", "--no-deref", ref, sha, "0" * 40],
                            cwd=root, env=env, capture_output=True)
    if result.returncode:
        require(commit(root, ref) == sha, "已保存其他报告，禁止覆盖")
    return ref
