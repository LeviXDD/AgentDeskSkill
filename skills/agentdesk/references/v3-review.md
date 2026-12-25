# 收取、审查和集成

先核对任务、岗位、执行票据与真实来源。保全独立工作树和分支，按 Git 对象读取交付，不需要先合并报告。

- 主动收取时用有界等待或 `recover` 找到候选，核实原岗位工作分支、Git 提交和任务身份。执行 `collect T001 --ticket <原票据> --report <报告提交>`。脚本核对原接单分支。来源缺失时先[恢复](v3-recovery.md)。成功后记录为 pickup，不声明 Worker 已发送通知。
- 确有直接回调且已核对两端身份及宿主接收结果时，额外给 `--via callback` 和 --data 对象，包含 source、destination、ticket、report、receipt。只在本机保存传输字段。没有可信回执时走 pickup，重复消息不重复审查。

收取只表示待验收。读取 `show T001`、冻结的任务、报告、相对 base 的实现 diff 和必要源码，在隔离工作树复核可信检查与验收标准。确认真实执行能力、变更边界、契约、外部影响及风险。脚本只校验可验证结构和 Git 关系，不替你运行测试或判断质量。

```text
review T001 --report <原报告提交> --data '{"decision":"accept","reason":"逐项复核依据","checks":{"unit":"pass: 独立复测记录"}}'
review T001 --report <原报告提交> --data '{"decision":"return","reason":"列出失败项和期望行为"}'
```

二选一。较高风险任务验收时另附 peer 对象，包含独立复核的 role、精确 implementation 和可追溯的 evidence。先实际复验批准、证据及回滚条件。退回后保留原提交，修复用新票据，规格改变才 revise。

通过后仅为待集成。经独立授权后将已验收的 implementation 合入项目配置的目标分支，保留历史。不要将报告提交作为实现合入。核对集成结果、冲突处理与回归后运行 `integrate T001 --report <原报告提交> --data '{"evidence":"实际集成验证依据"}'`。仅在该分支包含已验收提交时解锁依赖。此版不自动认定 squash 或 cherry-pick 等价。
