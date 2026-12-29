# AgentDesk V3 使用与验证

[安装 v0.3.0-beta.8](../README.md#安装) · [发布说明与测量范围](releases/v0.3.0-beta.8.md) · [历史版本](README.md#v2-历史文档)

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

以下命令均来自锁定包的 `scripts/v3.py`。写入和私有查询使用本人真实 `--session`。任务参数和授权条件见上表。

1. **规划和准备。** PM 核对岗位、工作树、可写范围、依赖和授权。用 `plan` 预览，确认后用同一输入加 `--apply`。岗位现场明确时可把 `stage` 放在同一份输入中。中断后逐卡检查票据和分支，避免整批重放。
2. **派发和接单。** 准备生成的 `offer` 仍待发送。PM 直接获准、实际发送并拿到宿主回执后才记 `sent`。由外层转交时不补记，必要时用 `relay` 私下记录待查的目标轮次。原岗位用 `start` 接单。用户直接交办的新工作先进入岗位待办，由 PM 核对排期。
3. **收取和独立验收。** 获准准备验收树后用 `pickup --brief --prepare` 收取就绪报告。PM 审查全部实现差异，在独立干净树复测，逐卡 `review`。可信测试可经 `v3_check.py --batch -` 批量运行，逐项核实提交、断言、跳过项和结果。检查器没有隔离不可信程序的能力。
4. **合并和回归。** 单独获得合并许可后，`merge-reviewed` 可在本地合入通过验收的常规实现。核对新增合并的双亲和差异，已包含的实现另查。在真实合并基线上另跑回归，用 `finish --brief` 记录结果。仅获准清理且确认无需保留时加 `--cleanup`，保留正式岗位、交付分支和报告。

## 压缩或中断后继续

原 PM 在控制树用 `focus`，原岗位在自己的工作树用 `focus T001 --ticket <原票据>`。两个视图均为只读。核对真实会话、授权、原票据、已提交与未提交差异、候选报告及待办。历史摘要只用于定位。若身份缺失或事实冲突，保全现场，在控制树用 `recover --brief` [逐项对账](../skills/agentdesk/references/v3-recovery.md)，先暂停受影响的工作。

已有 V2 项目先按原锁工作。需要迁移时按[专用指南](../skills/agentdesk/references/migration-v2-v3.md)做只读 `readiness` 盘点，保全分支、工作树和私有记录，在隔离副本预演。切换前核对所有原岗位、历史交付与在途任务。缺锁项目先查清原锁是否遗失。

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

Git 公共目录的 `agentdesk-v3/<项目 ID>/runtime.json` 保存本机身份、接单、直派待办和消息回执，使用排他锁与原子替换。它不随项目提交。仅登记、尚未被 PM 纳入任务的临时需求需要本机记录或原会话对账。模型执行、授权、命令可信度、验收结论仍须由实际会话和审查人核实。跨会话发送依赖宿主，脚本不会自动发布或部署。普通克隆缺少本机记录，恢复时需另行核实原岗位身份和消息。

## 核验安装与回退

首次安装请运行[固定 Tag 安装命令](../README.md#安装)。下方只读检查在含有 `tools/` 的 AgentDeskSkill 仓库根目录执行。使用安装时相同的 `CODEX_HOME`。

```bash
(
  set -eu
  version=v0.3.0-beta.8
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

将 `release_id`、`source_commit` 和 `bundle_sha256` 与[发布身份](releases/v0.3.0-beta.8.md#发布身份)对照。预检显示 `activated: false` 表示未切换链接。若当前指向其他版本，先确认正在执行的项目和原包位置。

**回退本机入口**时，将下面的版本换成实际保留的只读包。预检后核对当前链接和目标版本。确认后再去掉最后的 `--dry-run` 执行一次，在新会话中核验。保留所有已锁定的包。

```bash
(
  set -eu
  previous=v0.3.0-beta.2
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
