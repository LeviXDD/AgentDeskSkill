# 看板事件与动效规范

本规范定义 AgentDesk 本地实时看板的第一版产品边界、事件模型、状态投影、动效规则和验收标准。它服务于后续 `collect_status.py`、`serve_board.py` 和前端实现。

看板的目标不是替代 `tasks.yaml`、Codex 任务列表或 PM 验收流程，而是把 AgentDesk 的真实协作过程变成可观察、可回放、有反馈的本地可视化体验。

## 设计原则

### 只读观察层

看板只能读取仓库控制面、runtime 事实、Git 证据和生成报告。它不得直接修改 `docs/pm/state/tasks.yaml`、任务卡、验收记录、runtime receipts、Git 分支或外部平台状态。

第一版不提供派发、验收、合并、重试、归档、删除或修复按钮。任何操作建议只能显示为“下一步”，由 PM 或 Owner 在既有 AgentDesk 流程中执行。

### 事件驱动动效

动效只能由可证明的真实事件触发。前端不得用定时动画伪装任务正在推进，也不得把 heartbeat、轮询成功或页面刷新解释成 Worker 活动。

如果一个事件缺少足够证据，看板应显示“未证明”或“待确认”，而不是播放完成、接单、回调或验收动效。

### 三层事实分离

看板必须把信息分成三层展示：

| 层级 | 来源 | 用途 |
| --- | --- | --- |
| 正式状态 | `docs/pm/state/tasks.yaml` | 显示权威任务状态、依赖、attempt、PM 控制状态 |
| 现场观测 | `.agentdesk/runtime/`、Git、报告、验收文件 | 显示 route、receipt、commit、worktree、report 是否可见 |
| 诊断建议 | 聚合器只读推导 | 说明状态与现场证据是否矛盾，以及下一步应由谁处理 |

诊断建议不是状态迁移，不得写回控制面。

### 隐私边界

看板输出和页面不得展示：

- Codex thread ID、session ID、host ID、cursor；
- 本机绝对路径和用户主目录；
- provider receipt 原文；
- token、cookie、密钥、生产配置；
- 模型内部推理；
- 未脱敏的 runtime payload；
- 没有证据支撑的完成百分比。

可以展示脱敏后的逻辑身份，例如 `PM`、`role_id`、`role_name`、`task_id` 和状态标签。`dispatch_id`、`callback_id` 等是否展示应由聚合器统一做脱敏，前端不自行截断敏感字段。

## 第一版范围

第一版只实现本地只读看板：

- `collect_status.py --project <repo> --json` 输出脱敏 JSON；
- `serve_board.py --project <repo> --host 127.0.0.1 --port <port>` 启动本地服务；
- 前端 1-2 秒轮询或 SSE 刷新；
- 展示任务流、岗位舱、事件流、阻塞诊断和任务旅程；
- 支持暂停动效、降低动效和最近事件回放；
- runtime 损坏时保留 last-good snapshot，并显示诊断告警。

第一版不接外部平台 API，不证明真实 provider 在线状态，不创建 Codex 任务，不发送跨任务消息，不启动 heartbeat daemon。

## 状态聚合输入

### 必需输入

| 输入 | 路径或来源 | 用途 |
| --- | --- | --- |
| 任务账本 | `docs/pm/state/tasks.yaml` | 任务列表、状态、attempt、依赖、dispatch 逻辑事实 |
| 任务卡 | `docs/pm/tasks/**` | 标题、角色、范围、检查项、风险 |
| Outbox | `docs/pm/outbox/**` | 派发消息、模型选择、payload digest |
| 事件账本 | `docs/pm/events/**` | 状态迁移和 dispatch 证据 |
| 交付报告 | 任务指定的 report path | Worker 结果、实现 commit、检查结果 |
| 验收记录 | `docs/pm/acceptance/**` | PM 验收结论 |
| runtime route | `.agentdesk/runtime/routes.yaml` | PM/role route 是否本地可见、是否已验证 |
| transport receipts | `.agentdesk/runtime/transport-receipts.yaml` | dispatch/callback 是否有本地传输证据 |
| Git | 当前仓库 | commit 是否可解析、baseline/报告提交是否可读 |

### 可选输入

| 输入 | 用途 |
| --- | --- |
| `docs/pm/consultations/**` | 展示圆桌咨询状态和 Owner 确认 |
| `.agentdesk/runtime/consultations.yaml` | 展示咨询席位 prompt/response/callback 现场观测 |
| PM lease | 展示 PM 控制权和租约新鲜度 |
| heartbeat 输出 | 只作为诊断输入，不触发 Worker 活动动效 |

## JSON 投影结构

`collect_status.py --json` 应输出一个单一 JSON 文档。字段名稳定，新增字段必须向后兼容。

```json
{
  "schema_version": "agentdesk.dashboard-status/v1",
  "generated_at": "2026-08-03T00:00:00Z",
  "project": {
    "project_id": "example",
    "name": "Example",
    "adoption_mode": "standard",
    "control_plane_valid": true,
    "runtime_available": true
  },
  "summary": {
    "total_tasks": 0,
    "active_tasks": 0,
    "blocked_tasks": 0,
    "awaiting_callback": 0,
    "review_ready": 0,
    "accepted_not_integrated": 0,
    "recent_events": 0
  },
  "roles": [],
  "tasks": [],
  "events": [],
  "diagnostics": [],
  "privacy": {
    "redaction_applied": true,
    "withheld_fields": []
  }
}
```

### 任务对象

每个 `tasks[]` 元素应包含：

```json
{
  "task_id": "TC-001",
  "title": "Implement feature",
  "state": "in_progress",
  "role_id": "frontend",
  "role_name": "Frontend Engineer",
  "revision": 1,
  "attempt": 1,
  "risk": "L1",
  "journey": [
    {"step": "requirements_frozen", "status": "done"},
    {"step": "dispatched", "status": "done"},
    {"step": "acknowledged", "status": "missing"},
    {"step": "reported", "status": "pending"},
    {"step": "callback", "status": "pending"},
    {"step": "accepted", "status": "pending"},
    {"step": "integrated", "status": "pending"}
  ],
  "observations": [],
  "diagnostics": [],
  "updated_at": "2026-08-03T00:00:00Z"
}
```

`journey.status` 只允许：

- `done`：证据充分；
- `pending`：尚未发生；
- `missing`：按当前状态应有证据但未找到；
- `blocked`：存在明确 blocker；
- `unknown`：输入损坏或版本不支持，无法判断。

### 角色对象

每个 `roles[]` 元素应包含：

```json
{
  "role_id": "frontend",
  "role_no": "02",
  "role_name": "Frontend Engineer",
  "status": "idle",
  "route_status": "verified",
  "active_task_id": null,
  "last_event_at": "2026-08-03T00:00:00Z",
  "attention": []
}
```

`status` 只允许 `idle | active | waiting | blocked | stale | unknown`。
`route_status` 只允许 `verified | missing | stale | invalid | not_required | unknown`。

### 事件对象

每个 `events[]` 元素代表一个可展示事件，而不是原始 ledger 行的完整复制。

```json
{
  "event_key": "TC-001:dispatch:1",
  "event_type": "task_dispatched",
  "task_id": "TC-001",
  "role_id": "frontend",
  "occurred_at": "2026-08-03T00:00:00Z",
  "severity": "normal",
  "motion": "dispatch_to_role",
  "evidence": {
    "kind": "outbox_and_receipt",
    "status": "verified"
  },
  "label": "TC-001 dispatched to Frontend Engineer"
}
```

`event_key` 必须稳定，前端用它去重和决定是否播放动效。

## 事件类型与动效

| event_type | 触发条件 | motion | 展示反馈 |
| --- | --- | --- | --- |
| `task_created` | 新任务卡或任务账本中出现新任务 | `card_materialize` | 卡片淡入任务流 |
| `requirements_frozen` | 任务卡 revision 与 base commit 可解析 | `stamp_freeze` | 任务旅程需求节点点亮 |
| `task_dispatched` | dispatch event、outbox 和 dispatch receipt 匹配 | `dispatch_to_role` | 卡片从 Leader 区移向岗位舱 |
| `worker_acknowledged` | dispatch ack receipt 可证明 | `role_pulse` | 岗位舱短促亮起 |
| `worker_started` | InProgress 状态且 route/worktree 证据有效 | `work_lane_wake` | 任务进入执行轨道 |
| `artifact_created` | implementation commit 或报告引用 commit 可读 | `artifact_pin` | 任务卡增加代码工件节点 |
| `report_submitted` | delivery report 可读且 report commit 可解析 | `report_badge` | 报告徽章出现 |
| `callback_received` | callback receipt received 且来源/目标匹配 | `signal_return` | 信号线返回 Leader |
| `review_ready` | 正式状态进入 review-ready 或等价待审状态 | `review_queue` | 卡片进入待审列 |
| `acceptance_passed` | acceptance 结论为 accepted | `acceptance_stamp` | 验收印章出现 |
| `acceptance_returned` | acceptance 结论为 returned | `return_to_role` | 卡片回到岗位轨道 |
| `task_integrated` | accepted commit 进入共享基线或有等价记录 | `merge_to_baseline` | 卡片汇入基线轨道 |
| `task_blocked` | 正式状态 blocked 或诊断发现 blocker | `blocked_node` | 卡片冻结并显示责任人 |
| `runtime_stale` | route/receipt/lease 过期或不可读 | `attention_ping` | 岗位舱显示温和告警 |
| `consultation_started` | 咨询记录授权并创建席位 | `roundtable_open` | 圆桌区域展开 |
| `consultation_response_received` | 咨询席 response receipt 可证明 | `seat_signal_return` | 席位反馈点亮 |
| `owner_confirmed` | Owner confirmation 可证明 | `decision_stamp` | 决策节点盖章 |

## 动效规则

### 强度

| 级别 | 用途 | 时长 |
| --- | --- | --- |
| subtle | heartbeat、route stale、普通刷新 | 150-300ms |
| normal | 派发、接单、报告、回调 | 300-700ms |
| strong | 验收、集成、阻塞 | 600-1200ms |

强动效不能循环播放。页面首次加载时，默认只回放最近 N 个未看事件，不重放全部历史。

### 去重

前端必须按 `event_key` 去重。同一个 `event_key` 只在首次出现时播放一次动效；后续刷新只更新静态状态。

如果聚合器重启导致 last-good snapshot 丢失，前端应以 `occurred_at` 和本地已见事件缓存共同去重，避免全量重播。

### 降低动效

看板必须支持：

- 暂停动效；
- 降低动效；
- 关闭自动回放；
- 系统 `prefers-reduced-motion`。

降低动效时，所有位移动画改为淡入、颜色变化或静态状态变更。

### 事件积压

如果刷新间隔内出现多个事件：

- 同一任务的连续普通事件可以合并为一段任务旅程更新；
- `task_blocked`、`acceptance_passed`、`task_integrated` 不被合并隐藏；
- 事件流保留逐条记录；
- 动效播放队列最长 5 个，超过后显示“还有 N 个事件”摘要。

## 诊断规则

第一版至少提供以下诊断：

| 诊断 | 条件 | 下一步 |
| --- | --- | --- |
| `missing_dispatch_receipt` | 正式状态显示已派发，但找不到 dispatch receipt | PM 复核 runtime route 和 outbox 发送证据 |
| `missing_callback_receipt` | 报告存在或状态待审，但找不到 callback receipt | Worker 复用原 callback ID 重试，PM 保全 artifact |
| `report_unreachable` | report path 或 report commit 不可读 | 要求 Worker 发布可解析 ref/artifact |
| `route_stale` | route 曾验证但已过期或 host 不可达 | PM 重新验证 route |
| `worktree_unreadable` | 活动 attempt 的 worktree 不可读 | PM 进入恢复盘点 |
| `accepted_not_integrated` | accepted 后未进入共享基线 | Integration 处理或 PM 明确等待 |
| `runtime_privacy_risk` | runtime 文件可能被 Git 跟踪或公开输出含敏感字段 | 立即停止展示敏感字段并提示修复 `.gitignore` |
| `control_plane_invalid` | `validate_project.py` 失败 | 看板降级为只显示错误摘要 |

诊断规则的输出必须包含：

- `diagnostic_id`；
- `severity`：`info | warning | error`；
- `task_id` 或 `role_id`；
- 可显示摘要；
- 建议 owner；
- 不含敏感路径和 runtime ID 的证据摘要。

## 界面结构

第一版页面采用单屏指挥中心布局：

- 顶部：项目脉搏、活跃任务、阻塞、待回调、待验收；
- 左侧：任务流或 Kanban；
- 中央：任务旅程和事件轨道；
- 右侧：岗位舱、Leader 待办、圆桌咨询摘要；
- 底部：实时事件流；
- 抽屉：任务证据详情、诊断、报告摘要、验收摘要。

卡片、岗位舱和事件节点必须使用稳定尺寸，状态变化不得导致布局跳动。

## 视觉方向

推荐方向是“项目指挥中心”，而不是游戏化积分面板：

- 低饱和背景；
- 高对比状态色；
- 清晰的任务轨道；
- 真实事件触发短反馈；
- 阻塞、回调、验收有明确视觉等级；
- 不使用无意义的进度条和排行榜。

状态色建议：

| 状态 | 颜色意图 |
| --- | --- |
| ready | 中性蓝 |
| in_progress | 青绿 |
| review_ready | 琥珀 |
| accepted | 绿色 |
| integrated | 深绿或蓝绿 |
| blocked | 红色 |
| stale/unknown | 灰色 |

具体色值由前端实现阶段结合设计系统确定，但页面不能被单一色系支配。

## 验收标准

第一版看板满足以下条件才算完成：

- `collect_status.py --json` 在没有 runtime 文件时仍能输出有效只读快照；
- runtime 文件损坏时不会崩溃，不泄露原始敏感内容；
- 前端刷新不会修改仓库文件；
- 新事件出现后 1-2 秒内在页面可见；
- 动效只由新增 `event_key` 触发；
- 同一事件刷新后不重复播放；
- 支持暂停动效和降低动效；
- 不显示 thread ID、本机绝对路径、provider receipt 原文或凭据；
- 控制面无效时页面明确降级，不假装数据可信；
- 桌面和移动视口下文本不重叠、不溢出关键控件；
- 测试覆盖聚合器脱敏、诊断、事件去重输入和缺失 runtime 场景。

## 推荐实现顺序

1. 实现 `collect_status.py --json` 的最小正式状态投影；
2. 加入 runtime/Git/report 现场观测；
3. 输出稳定 `events[]` 和 `diagnostics[]`；
4. 实现 `serve_board.py` 静态服务和 JSON API；
5. 实现前端单屏布局；
6. 加入事件去重和动效系统；
7. 加入 last-good snapshot；
8. 增加圆桌咨询摘要；
9. 完成视觉 QA 和移动端检查。

## 非目标

- 不做第二套任务状态编辑器；
- 不自动验收、合并、部署或发布；
- 不替代 Codex / Hermes / Kimi 等运行时；
- 不展示模型内部思考；
- 不把 polling、heartbeat 或页面打开解释成真实工作；
- 不在第一版实现外部平台 adapter；
- 不在第一版实现多项目云端看板。
