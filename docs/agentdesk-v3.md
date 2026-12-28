# AgentDesk V3 使用与验证

[安装 v0.3.0-beta.2](../README.md#安装) · [发布说明与测量范围](releases/v0.3.0-beta.2.md) · [历史版本](README.md#v2-历史文档)

这版适合在同一台 Mac 或 Linux 主机上，通过 Codex 的独立可见会话并行开发。只需要 Skill 随包脚本、Python 3.9+ 和 Git。没有单独的 AgentDesk 应用或后台进程。

## 直接和 PM 说

> 使用 $agentdesk 先只读检查这个项目。给出最少需要的岗位和能并行做的工作，暂不创建会话或写文件。

项目接入后也可以这样说。

> 使用 $agentdesk，看看前后端各在做什么。核对我直接安排给前端的需求。找出有交付却没通知到 PM 的任务，先只报告。

输入普通问题不会触发项目接管。需要执行时说明目标、允许操作的项目和分支、是否可创建列出的岗位、是否授权相应的消息和本地提交。合并与发布分别授权。授权能否复用取决于各会话的实际宿主权限。

## 从哪里读

| 需要做的事 | 对应说明 |
| --- | --- |
| 新项目接入、识别旧版、复用岗位 | [接入与绑定](../skills/agentdesk/references/v3-setup.md) |
| 拆卡、依赖、并发、岗位直派 | [PM 调度](../skills/agentdesk/references/v3-pm.md) |
| 接单、交付、临时需求 | [岗位执行](../skills/agentdesk/references/v3-worker.md) |
| 回调、PM 收取、验收、返工、集成 | [审查流程](../skills/agentdesk/references/v3-review.md) |
| PM 换会话、丢失消息或运行记录 | [恢复](../skills/agentdesk/references/v3-recovery.md) |
| 独立只读研讨 | [研讨](../skills/agentdesk/references/v3-consult.md) |

## PM 的短流程

当前已授权的会话直接担任 PM。用 `plan` 预览，`plan --apply` 接入或分批建卡、预留无冲突的常规任务。用 `stage` 按真实岗位准备工作区与派单消息。传输仍由获准的 Codex 会话进行。每次交付用 `pickup` 取得审查信息，独立复核、逐卡 `review`。获准合并并回归后用 `finish` 登记同一实际回归基线，`inspect` 可单独只读复验。脚本保留逐项提交，失败时按 recover 指示逐项继续。具体输入见上表的调度与审查说明。可选的 `v3_check.py` 仅用于经明确审核的本机前台测试，返回输出摘要、退出码与工作区前后快照。

## 什么会留下

首次接入只在主工作树提交 `.agentdesk/project.json`，固定团队、目标、控制分支和发布包。每个任务使用一份 `.agentdesk/tasks/T001.json`，包含当前规格、已派轮次与对应的审查和集成结论。历史规格可从每轮 base 读取。只在需要时追加岗位或决策笔记。状态视图由脚本即时生成，超过 20 条默认省略终态明细，可加 `--full`。

| 阶段 | 判断依据 |
| --- | --- |
| 待执行 ready | 未开始。带 ticket 表示已经预留，先核对发送与接单，不能再派 |
| 执行中 working | 对应岗位从指定基线接单 |
| 待验收 review | PM 已核实报告提交并收取，记录是 callback 或 pickup |
| 待集成 integrating | PM 对确切提交给出通过结论 |
| 已完成 done | 控制分支包含已验收提交且记录了集成验证 |

暂停保留原阶段，退回保留旧报告，取消和替代关闭原任务。持续工作依赖 Codex 实际可运行的生命周期。使用 `wait_threads` 不能证明主动通知送达。未回调时，PM 仍可按 Git 证据主动收取。

Worker 在自己的 Git 分支创建专属报告提交，路径例如 `.agentdesk/deliveries/T001-a1.json`。PM 不必复制报告或提前合并代码。收取时在本仓库保留 `refs/agentdesk-v3/<项目 ID>/T001-a1`，避免岗位分支移动后失去报告。该引用不会随普通克隆自动传输。跨机前请把控制分支和每轮交付分支一起备份，或在授权范围内另行转移完整引用。

Git 公共目录的 `agentdesk-v3/<项目 ID>/runtime.json` 保存本机身份、接单、直派待办和消息回执，使用排他锁与原子替换。它不随项目提交。仅登记、尚未被 PM 纳入任务的临时需求需要本机记录或原会话对账。模型执行、授权、命令可信度、验收结论仍须由实际会话和审查人核实。脚本不发消息、不运行任务文本里的任意命令、不合并或部署。

## 核验安装与回退

首次安装请运行[固定 Tag 安装命令](../README.md#安装)。下方只读检查在含有 `tools/` 的 AgentDeskSkill 仓库根目录执行。使用安装时相同的 `CODEX_HOME`。

```bash
(
  set -eu
  version=v0.3.0-beta.2
  release_dir="$HOME/.local/share/agentdesk/releases/$version"
  install_link="${CODEX_HOME:-$HOME/.codex}/skills/agentdesk"
  python3 -IB tools/activate_skill_release.py \
    --release-directory "$release_dir" --install-link "$install_link" \
    --expected-release "$version" --dry-run
  python3 -IB - "$install_link" "$release_dir" <<'PY'
import pathlib, sys
link, release = map(pathlib.Path, sys.argv[1:])
if not link.is_symlink() or not link.samefile(release / "skills/agentdesk"):
    raise SystemExit("The active Skill link points elsewhere")
print(link.resolve())
PY
)
```

将 `release_id`、`source_commit` 和 `bundle_sha256` 与[发布身份](releases/v0.3.0-beta.2.md#发布身份)对照。预检显示 `activated: false` 表示未切换链接。若当前指向其他版本，先确认正在执行的项目和原包位置。

**回退本机入口**时，将下面的版本换成实际保留的只读包。预检后核对当前链接和目标版本。确认后再去掉最后的 `--dry-run` 执行一次，在新会话中核验。保留所有已锁定的包。

```bash
(
  set -eu
  previous=v0.3.0-beta.1
  python3 -IB tools/activate_skill_release.py \
    --release-directory "$HOME/.local/share/agentdesk/releases/$previous" \
    --install-link "${CODEX_HOME:-$HOME/.codex}/skills/agentdesk" \
    --expected-release "$previous" --dry-run
)
```

**项目版本保持不变。** V3 的 `.agentdesk/project.json` 锁定版本、提交和摘要。V2 沿用 `docs/pm/AGENTDESK.lock.json`。发现原包缺失先恢复可信原包，不重新初始化。构建清单的 `default_protocol` 指向 V3，`protocol_version` 和 `schema_set` 供 V2 兼容工具使用。

## 回归

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_*.py'
```

测试在临时仓库打包，使用真实分支和 Git 工作树，并用模拟的 Codex 元数据及回执覆盖派发、收取、并发、返工和恢复。不能用这些结果替代真实宿主的会话、授权或成本测量。
