---
name: agentdesk
description: "仅在用户明确调用 $agentdesk 或指定 AgentDesk Skill 时，组织独立可见的 Codex 岗位并行开发、收取成果、验收返工、恢复项目，或按需进行只读圆桌研讨。"
---

# AgentDesk

维护本 Skill、普通开发或发现记录均不启动编排。先讨论就只讨论。仅明确升级 V2 时读[迁移](references/migration-v2-v3.md)，默认预演。明确要求多视角才读[咨询](references/v3-consult.md)。

在对应 Git 根目录用 `python3 -IB <本包>/scripts/v3.py 命令`。先并查项目约定、detect、Git 状态与 HEAD。已核实的执行岗按[岗位执行](references/v3-worker.md)用 start 一并核对锁、身份与基线。已有 V3 用锁定只读包。--data 传 JSON 对象或 - 读标准输入，写操作和私有查询用 --session 传本人真实会话 ID。

- PM 查进度只读 `status --brief`。压缩或中断后原 PM 用 `focus`、执行岗用 `focus T001` 只读定位。缺少绑定、接管时在控制树用 `recover --brief` 按[恢复](references/v3-recovery.md)对账，禁止盲重派。
- 按阶段加载并复用。PM 规划读[调度](references/v3-pm.md)，收取至集成读[审查](references/v3-review.md)。旧版、包不符或单独接入读[接入](references/v3-setup.md)。执行岗仅读[岗位执行](references/v3-worker.md)及必要项目资料。
- 优先由用户直接授权的当前会话担任 PM。复用独立可见岗位和独立工作树。按宿主分别核实创建、跨会话发送、合并和发布权限，转述不授权。保全历史分支与改动，只暂停受阻部分。
- PM 判断范围、优先级、质量和风险。汇报区分任务集成、产品验证与发布，隐去本机路由、回执原文和秘密。
