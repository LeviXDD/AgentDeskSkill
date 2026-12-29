# AgentDesk 用户文档

## V3 · v0.3.0-beta.8 冻结版

| 我想做什么 | 从这里开始 |
| --- | --- |
| 安装、首次只读检查、授权岗位 | [安装和快速开始](../README.md#安装) |
| 核对版本、查看对照数据与限制 | [发布说明](releases/v0.3.0-beta.8.md) |
| 给 PM 或岗位交办任务 | [V3 使用指南](agentdesk-v3.md) · [岗位执行](../skills/agentdesk/references/v3-worker.md) |
| 区分 PM 直发与外层转交 | [派发与等待](../skills/agentdesk/references/v3-pm.md#派发与等待) |
| 独立复测、退回、合并和回归 | [审查与集成](../skills/agentdesk/references/v3-review.md) |
| 压缩或中断后复用原岗 | [恢复与对账](../skills/agentdesk/references/v3-recovery.md) |
| 检查安装包或回退本机入口 | [核验与回退](agentdesk-v3.md#核验安装与回退) |
| 盘点 V2 项目，评估迁移条件 | [迁移指南](../skills/agentdesk/references/migration-v2-v3.md) |

已有项目先读版本锁并保留对应的只读包。切换本机入口不会改变进行中的任务或迁移协议。

## V3 历史记录

[beta.2 冻结版](releases/v0.3.0-beta.2.md) 保留当时的安装与回退指南。以下候选记录用于了解演进过程，文中的默认版本和实验结论仅对应当时的环境。

- [beta.3 有锁迁移](releases/v0.3.0-beta.3.md) · [beta.4 旧项目认领与恢复](releases/v0.3.0-beta.4.md)
- [beta.5 批量调度](releases/v0.3.0-beta.5.md) · [beta.6 隔离验收与集成](releases/v0.3.0-beta.6.md) · [beta.7 执行岗上下文](releases/v0.3.0-beta.7.md)

## V2 历史文档

以下内容供 V2 项目维护者查阅。示例以 [v0.2.1-beta](https://github.com/LeviXDD/AgentDeskSkill/tree/v0.2.1-beta) 为主。请按项目锁使用对应只读包中的 `SKILL.md` 与 `references/`，并核对[已知一致性问题](10-sharing-and-portability.md#beta-已知一致性问题)。从 Git 标签检出的开发源码需要先构建和验证才能用于写入。

## V2 推荐阅读路径

### 第一次接触 AgentDesk

1. [产品概览](01-overview.md)
2. [系统架构](02-architecture.md)
3. [新项目快速开始](03-getting-started.md)

### 已有项目准备增加新功能

1. [既有项目接入](04-existing-project-adoption.md)
2. 可选：[咨询与圆桌研讨](11-consultation-and-roundtables.md)
3. [项目运行手册](05-operating-guide.md)
4. [任务、状态与证据](06-task-state-and-evidence.md)

### Leader、维护者与高级使用者

1. [岗位、模型与运行时](07-roles-models-and-runtime.md)
2. [校验与故障恢复](08-validation-and-recovery.md)
3. [看板与可观测性规划](09-dashboard-and-roadmap.md)
4. [公开分享与平台兼容](10-sharing-and-portability.md)
5. [咨询与圆桌研讨](11-consultation-and-roundtables.md)
6. [版本隔离与安全升级](12-version-isolation-and-upgrades.md)
7. [术语表](GLOSSARY.md)

## V2 文档地图

| 文档 | 回答的问题 |
| --- | --- |
| [产品概览](01-overview.md) | AgentDesk 是什么、解决什么问题、有什么边界？ |
| [系统架构](02-architecture.md) | 仓库控制面、真实岗位任务、Git 证据怎样协作？ |
| [新项目快速开始](03-getting-started.md) | 怎样安装并初始化一个新项目？ |
| [既有项目接入](04-existing-project-adoption.md) | 已开发完成或需求已确定的项目如何接入？ |
| [项目运行手册](05-operating-guide.md) | Leader、Worker、QA、Integration 每天怎样工作？ |
| [任务、状态与证据](06-task-state-and-evidence.md) | revision、attempt、dispatch、Accepted、Integrated 分别是什么？ |
| [岗位、模型与运行时](07-roles-models-and-runtime.md) | 如何命名岗位、选择模型、验证会话和回调？ |
| [校验与故障恢复](08-validation-and-recovery.md) | 怎样验证闭环，漏派发或漏回调时怎样处理？ |
| [看板与可观测性规划](09-dashboard-and-roadmap.md) | 当前看板能做什么，实时趣味看板准备怎样演进？ |
| [公开分享与平台兼容](10-sharing-and-portability.md) | 怎样通过 GitHub 分享，哪些能力依赖 Codex？ |
| [咨询与圆桌研讨](11-consultation-and-roundtables.md) | 执行前怎样组织 0–3 席的只读咨询，怎样汇总分歧并等待 Owner 确认？ |
| [版本隔离与安全升级](12-version-isolation-and-upgrades.md) | 怎样隔离稳定版与候选版，给项目锁版本，并在不中断活动任务的前提下升级？ |

## V2 协议与工具

- [V2 兼容手册](../skills/agentdesk/references/v2.md)
- [核心协议与状态机](../skills/agentdesk/references/protocol.md)
- [数据模型、Schema 与模板](../skills/agentdesk/references/schemas-and-templates.md)
- [事件、Outbox、消息与校验](../skills/agentdesk/references/events-outbox-and-validation.md)
- [Codex 运行时适配器](../skills/agentdesk/references/codex-runtime-adapter.md)
- [运行手册与故障恢复](../skills/agentdesk/references/runbooks-and-recovery.md)
