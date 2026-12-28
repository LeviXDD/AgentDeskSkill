---
name: agentdesk
description: "仅在用户明确调用 $agentdesk 或指定 AgentDesk Skill 时，组织独立可见的 Codex 岗位并行开发、收取成果、验收返工、恢复项目，或按需进行只读圆桌研讨。"
---

# AgentDesk

明确要求从 V2 升级到 V3 时读[迁移](references/migration-v2-v3.md)，默认只预演。普通开发、维护本 Skill、发现项目记录均不启动编排。先讨论就只讨论，明确要求多视角时才读[咨询](references/v3-consult.md)。

执行用 `python3 -IB <本包>/scripts/v3.py 命令`，在对应 Git 根目录运行。第一轮可并读项目约定、`detect`、Git 状态与 HEAD。新项目和 PM 规划读[调度](references/v3-pm.md)，旧版、包不符或单独接入读[接入](references/v3-setup.md)。已有 V3 按锁定的只读包执行。用 `--data` 传 JSON 对象或 `-` 读标准输入，写操作和私有查询用 `--session` 传本人真实会话 ID。

- 进度只读 `status`。中断或接管先运行 `recover` 并按[恢复](references/v3-recovery.md)对账，不能盲重派。
- 用户直接交谈的已授权会话优先担任 PM，复用岗位，不增设转发层。收取、返工、验收和集成读[审查](references/v3-review.md)。执行岗只读[岗位执行](references/v3-worker.md)及所需项目资料。按阶段加载，同版说明复用。
- 每个正式岗位须有独立可见会话和独立工作树。按宿主核实真实授权，创建、跨会话发送、合并、发布分开判断，另一会话转述不能授予权限。保护历史分支和本地改动，仅暂停权限不足的部分。
- 程序提供事实，PM 决定范围、优先级、质量和风险。对外只报结果、依据、风险与决策项，隐去本机路由、回执原文和秘密。
