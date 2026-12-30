# AgentDesk 文档目录

[项目首页](../README.md) · [English](../README.en.md) · [冻结版 v0.3.0-beta.8](https://github.com/LeviXDD/AgentDeskSkill/tree/v0.3.0-beta.8) · [V2 归档](archive/v2/README.md)

**第一次使用**　[让 Codex 帮你安装](../README.md#安装)，再跟着 [03 做一个待办清单](03-安装与使用指南.md) · [English tutorial](quickstart.en.md)。

已有项目中途停下，先看 [02 的恢复表](02-协作架构与恢复机制.md#从哪里继续)。评估选型或计划维护时，依次读 04 和 05。

## 五篇核心文档

| 文档 | 用它回答什么问题 |
| --- | --- |
| [01 产品定位与设计原则](01-产品定位与设计原则.md) | 哪些工作值得并行，为什么要保留独立岗位，谁做决定？ |
| [02 协作架构与恢复机制](02-协作架构与恢复机制.md) | 怎样判断任务走到了哪一步，如何凭票据、提交和回执接续工作？ |
| [03 安装与使用指南](03-安装与使用指南.md) | 怎样安装、核验、接入旧项目、向 PM 派单并验收？ |
| [04 版本演进与实测结论](04-版本演进与实测结论.md) | 每轮解决了什么，数据可以证明什么，为什么选择 beta.8？ |
| [05 已知问题与后续方向](05-已知问题与后续方向.md) | 还有哪些缺口，什么时候值得重启迭代？ |

## 设计储备

| 设计 | 范围 |
| --- | --- |
| [咨询与圆桌研讨](proposals/咨询与圆桌研讨.md) | 区分 V3 已有的按需研讨和可选的设计建议，给出一次决策示例 |
| [看板产品与体验设计](proposals/dashboard/看板产品与体验设计.md) | 用户需要看见哪些事实，如何呈现进度、阻塞和验收结果 |
| [看板技术架构与事件规范](proposals/dashboard/看板技术架构与事件规范.md) | 如何将证据转成只读视图，处理重复事件、缺失数据和隐私 |

两篇实时看板文档属于设计提案。设计储备不改变冻结版能力、项目状态或任何授权。

## V3 操作参考

[使用与验证](agentdesk-v3.md) · [接入与绑定](../skills/agentdesk/references/v3-setup.md) · [PM 派发](../skills/agentdesk/references/v3-pm.md) · [岗位执行](../skills/agentdesk/references/v3-worker.md) · [独立验收](../skills/agentdesk/references/v3-review.md) · [中断恢复](../skills/agentdesk/references/v3-recovery.md)

## V3 历史记录

日常使用参阅 [beta.8 发布说明](releases/v0.3.0-beta.8.md)。

[beta.2 冻结版](releases/v0.3.0-beta.2.md) 保留当时的安装与回退指南。以下候选记录用于了解演进过程，文中的默认版本和实验结论仅对应当时的环境。

- [beta.3 有锁迁移](releases/v0.3.0-beta.3.md) · [beta.4 旧项目认领与恢复](releases/v0.3.0-beta.4.md)
- [beta.5 批量调度](releases/v0.3.0-beta.5.md) · [beta.6 隔离验收与集成](releases/v0.3.0-beta.6.md) · [beta.7 执行岗上下文](releases/v0.3.0-beta.7.md)

## V2 历史文档

[归档索引](archive/v2/README.md)保留编号手册、术语表与三篇看板原稿。旧版安装命令仅供维护相应版本时查阅。计划迁移的项目请先做[迁移前检查](../skills/agentdesk/references/migration-v2-v3.md)。
