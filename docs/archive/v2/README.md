# V2 文档归档

[文档目录](../../README.md) · [V3 安装与使用](../../03-安装与使用指南.md) · [V2 迁移前检查](../../../skills/agentdesk/references/migration-v2-v3.md)

本目录保留 V2 的编号手册、术语表与看板设计原稿。文中的“当前”指各篇写作时的版本。旧版安装命令会改变本机入口，使用前先核对项目锁。

## V2 历史手册

以下内容供 V2 项目维护者查阅。示例以 [v0.2.1-beta](https://github.com/LeviXDD/AgentDeskSkill/tree/v0.2.1-beta) 为主。请按项目锁使用对应只读包中的 `SKILL.md` 与 `references/`，并核对[已知一致性问题](10-sharing-and-portability.md#beta-已知一致性问题)。从 Git 标签检出的开发源码需要先构建和验证才能用于写入。

| 主题 | 文档 | 主要内容 |
| --- | --- | --- |
| 了解原理 | [01 产品概览](01-overview.md) · [02 系统架构](02-architecture.md) · [术语表](GLOSSARY.md) | 协作边界、岗位会话、仓库与 Git 证据 |
| 接入项目 | [03 新项目快速开始](03-getting-started.md) · [04 既有项目接入](04-existing-project-adoption.md) | 旧版安装、初次接入和存量项目检查 |
| 日常协作 | [05 项目运行手册](05-operating-guide.md) · [06 任务、状态与证据](06-task-state-and-evidence.md) | 岗位分工、派发、交付、验收和集成 |
| 运行与恢复 | [07 岗位、模型与运行时](07-roles-models-and-runtime.md) · [08 校验与故障恢复](08-validation-and-recovery.md) | 身份与回执核验、漏派发和漏回调处理 |
| 安装与维护 | [10 公开分享与平台兼容](10-sharing-and-portability.md) · [12 版本隔离与安全升级](12-version-isolation-and-upgrades.md) | 平台能力、版本锁、隔离安装与回退 |
| 执行前讨论 | [11 咨询与圆桌研讨](11-consultation-and-roundtables.md) | 只读咨询、分歧汇总和决策确认 |

### V2 协议参考

- [Skill 主入口](../../../skills/agentdesk/SKILL.md)
- [核心协议与状态机](../../../skills/agentdesk/references/protocol.md)
- [数据模型、Schema 与模板](../../../skills/agentdesk/references/schemas-and-templates.md)
- [事件、Outbox、消息与校验](../../../skills/agentdesk/references/events-outbox-and-validation.md)
- [Codex 运行时适配器](../../../skills/agentdesk/references/codex-runtime-adapter.md)
- [运行手册与故障恢复](../../../skills/agentdesk/references/runbooks-and-recovery.md)

## 看板设计

这三篇文档沿用原编号。09 说明 V2 已有的 Markdown 快照，13 和 14 是实时看板设计提案。原始设计稿按原文归档，整理后的[两篇看板设计](../../README.md#设计储备)供后续评估。

| 文档 | 回答的问题 |
| --- | --- |
| [看板与可观测性规划](dashboard/09-dashboard-and-roadmap.md) | 当前看板能做什么，实时趣味看板准备怎样演进？ |
| [看板事件与动效规范](dashboard/13-dashboard-event-and-motion-spec.md) | 实时看板的事件模型、动效触发、JSON 投影、诊断与验收标准是什么？ |
| [看板体验设计](dashboard/14-dashboard-experience-design.md) | 实时看板怎样设计才有掌控感、现场感、秩序感和成就感？ |
