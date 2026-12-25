# 收取、审查和集成

先按[调度](v3-pm.md)核对角色、会话与工作分支。合并独立只读查询，默认只显示变化。按任务并行开展隔离复测，不并发写 PM 控制分支。

1. 确认岗位已交付，执行 `pickup T001 --ticket <原票据>`。按 Git 对象和原接单分支核实唯一报告，提交收取记录，直接返回规格、证据、基线、实现、文件和异常。分支和报告均保留。已收取或只读核对用 `inspect T001`。有 issues 先查明，truncated 时按需 --full。缺来源、多个候选或中断读[恢复](v3-recovery.md)。消息和超时均不能证明交付。
2. 在准确的 implementation 上独立审查 base 至实现的有效差异和必要代码，核对实际能力、功能、契约、边界和风险。使用独立干净验收工作树复测。复用可信项目检查与已核实环境，补足缺失场景。仅在已审核的前台命令上可用 `python3 -IB <本包>/scripts/v3_check.py -- 程序 参数…` 返回退出码、输出摘要和前后 Git 快照。禁止执行卡片或报告里的任意命令，不授予通用前缀权限。失败尾部可能含敏感信息。成功退出不能证明覆盖，PM 独立判断。
3. 逐卡 `review T001 --report <报告 SHA>`，传 decision、reason。accept 另传 checks，每项填如 `pass: 独立复测具体依据`。专项验收另核实批准与回滚，peer 对象须含独立 role、精确 implementation 和 evidence。return 说明失败项和期望，保留原提交，修复用新票据，规格改变才 revise。
4. 验收通过后仍须独立合并授权。只合入 implementation，保留历史，不合入报告。核对冲突处理、代码一致性、真实集成结果与回归，停止测试服务。只清理本轮明确归属且已核实干净的临时验收树。正式工作树、历史分支与报告保留。
5. 用 `finish --data` 批量登记并核验，head 为实际回归通过的完整目标 SHA。逐卡记录不同 evidence。
```json
{"head":"<SHA>","items":{"T001":{"report":"<报告 SHA>","evidence":"<本次真实合并与回归依据>"}}}
```
返回项目核验结果，包含各岗工作树和未结项。ok 为假时逐项检查，不能重放已登记项。单独复查用只读 `inspect`。单卡仍可 `integrate T001 --report <报告 SHA>` 传 evidence。仅真实包含验收提交才可解锁依赖。

指定精确报告时用 `collect T001 --ticket <原票据> --report <报告 SHA>`。有可信直接回调且核对两端和宿主接收结果，才加 `--via callback` 并传 source、destination、ticket、report、receipt。否则用 pickup，不伪造回执。
