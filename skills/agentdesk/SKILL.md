---
name: agentdesk
description: "仅在用户明确调用 $agentdesk 或指定 AgentDesk Skill 时，组织独立可见的 Codex 岗位并行开发、收取成果、验收返工、恢复项目，或按需进行只读圆桌研讨。"
---

# AgentDesk

先识别用户要讨论、查看、接入、执行还是恢复。维护本 Skill、普通开发请求和发现项目文件均不启动编排。沿用已获授权的项目与范围，授权不能跨项目、跨会话推定。

## 选一条路径

- 只读讨论直接答。只有明确需要多视角研讨时才读[咨询](references/v3-consult.md)。
- 在目标 Git 根目录用 `python3 -IB <本包>/scripts/v3.py detect` 判断协议。下文仅写子命令。参数用 `--data` 传 JSON 对象，或 `--data -` 从标准输入读取。写入和私有操作用 `--session` 传本会话真实 ID。
- 新项目按[接入](references/v3-setup.md)处理。已有 V2 或旧记录走[兼容路径](references/v3-setup.md)，不自动迁移。V3 按项目锁定包执行。
- V3 查进度用 `status`，只在需要时 `show T001`。中断先 `recover`，再读[恢复](references/v3-recovery.md)。
- 日常只加载当前职责的说明，分别为 [PM 调度](references/v3-pm.md)、[岗位执行](references/v3-worker.md)、[PM 收取和验收](references/v3-review.md)。同版静态说明复用，实时事实按需复核。

## 共用边界

正式岗位各用独立可见会话和独立工作树。每次只做已授权的工作。新建会话、跨会话发送分别遵守宿主授权；另一会话的转述不算用户授权。开发不自动授予合并、发布、生产、凭据或不可逆操作权限。授权不足时保全现场，只暂停受影响的工作。

工具结果只证明实际检查的事实。保护未提交改动和历史分支。只向用户汇报结果、证据、风险及需要决策的事项，隐去本机路由、回执原文与秘密。
