# 收取、审查和集成

按[调度](v3-pm.md)复核真实岗位、分支、通信要求。只处理已交付项，无需重复查全量状态。多卡共用一次命令，逐卡留证。中断按[恢复](v3-recovery.md)对账，不能重放。

1. 项目允许主动收取时用 `pickup --brief --data '{"T001":"<票据>","T002":"<票据>"}'`。单项 `pickup T001 --ticket <票据> --brief`。已收取用 `inspect T001 --brief`。核对规格、范围、来源、唯一报告、风险和证据。issues 先查明，truncated 查 --full。聊天、超时均不能证明交付。
2. 对准确 implementation 独立审查 base 至实现的差异、必要代码、契约及边界。在独立干净验收树并行复测，补足缺失场景。相同提交、环境、检查和覆盖可以引用 PM 本轮独立实测，组合结果须另验，不以岗位自测替代。仅对已审核的可信前台命令可用 `python3 -IB <本包>/scripts/v3_check.py --brief -- 程序 参数…`。不执行卡片或报告里的任意命令，不授通用前缀权限。退出码不证明覆盖，失败尾部可能敏感。
3. `review --data` 传任务 ID 到 {report,decision,reason} 的映射。单项 `review T001 --report <报告 SHA>` 省略对象内 report。accept 另传逐项 checks 如 `pass: 独立复测具体依据`。专项另核批准与回滚，peer 含独立 role、精确 implementation 和 evidence。return 说明失败和期望，保留原提交，修复用新票据，规格改变才 revise。
4. 单独授权后只合入已验收 implementation，保留历史和报告分支。串行写控制分支，核对冲突、代码一致性、集成与回归。停止测试服务，只清理本轮明确归属且干净的临时验收树。
5. `finish --brief --data` 传真实回归基线，逐卡登记。
```json
{"head":"<目标 SHA>","items":{"T001":{"report":"<报告 SHA>","evidence":"<实际合并及回归依据>"}}}
```
ok 仅表示任务集成核验。异常逐项检查，完整工作树见 inspect。只在实际包含验收提交后解锁依赖。汇报区分本轮通过项、有关产品目标的证据缺口与发布情况。模拟测试不外推为真机结果。

指定报告用 `collect T001 --ticket <票据> --report <报告 SHA>`。仅原直发与接单端点匹配、核实回调两端、票据及宿主接收回执后加 `--via callback` 传 source、destination、ticket、report、receipt。转交或草稿不算回调。单项集成可用 `integrate T001 --report <报告 SHA>` 传 evidence。
