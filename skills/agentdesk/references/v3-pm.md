# PM 调度

核对项目约定、可信检查、共享契约及用户授权。仅合并询问确实缺少的岗位、消息对象与操作权限。迁移项目先核对交接指南，强制回调或禁止主动收取等限制优先，条件不满足只暂停相关派发。旧版、包不符、手动绑定见[接入](v3-setup.md)。

## 规划

按可独立验收的结果拆卡，合并同职责的实现、测试与文档。根据改动和风险选足够的可信检查 ID。逐卡必检，集成另验。工作树干净，PM 在控制分支。

并查宿主与 Git，仅取目标。用 list_projects 核对项目，list_threads 本机 history 按 hostId 查询，按 projectId 与真实 ID 过滤，必要时翻页。用 read_thread(includeTurns:false) 核验目标未归档、标题、主机、实际工作树及模型。新岗先只确认身份。排队 ID、模拟或转述不能代替实查。连续调度复用本轮未变事实，身份、授权、工作树、票据或来源变化时重核相关项。发送、写入与合并前检查实时前置条件。

`plan --data <对象>` 预览，授权执行加 --apply。新仓须有首次提交，同时初始化并绑定本人。已接入传 head、tasks。
```json
{"head":"<HEAD>","project":{"goal":"待办分类","roles":{"PM":"00 . 项目经理","FE":"01 . 前端"}},"pm":{"id":"<本人>","title":"00 . 项目经理","hostId":"local","cwd":"<主工作树>"},"tasks":[{"role":"FE","goal":"筛选","paths":["web/"],"accept":["空结果有提示"],"checks":["ui"]}]}
```
- paths 用相对文件或以 / 结尾的目录。可传 blocked 禁止路径、depends 前序卡、surfaces 共享契约、kind 为 code 或 qa。
- `inbox` 查用户直派，用 request 引用 Q 编号并保留原岗位。必要时 `note FE` 或 `note decisions` 传 text 和 source 保存可复用事实。
- 逐卡提交，常规卡预留 ticket 和 base，wait 只建卡。单卡 task 仅建卡，revise 传完整规格，开工后先协调停工。岗位忙、范围冲突或依赖未集成不得派。
- 可派且无在途票据用 `dispatch T001`。model_policy 核实宿主能力。公共接口、认证、迁移用 elevated，生产或敏感权限用 owner，逐项核对批准范围、时效与回滚，传 approval、rollback，不能自批。

## 派发与等待

优先让获直接授权的可见 PM 一次完成本轮准备。plan 预览及 --apply 使用同一对象，可加 `"stage":{"FE":{"meta":{"id":"<FE>","title":"01 . 前端","hostId":"local","cwd":"<树>"},"reuse":"<原报告SHA>"}}`，逐一列出预览可派岗位，新 detached 树以 from 替代 reuse。先预检，后按新票据准备，返回 offers。已完成部分不重放。缺少现场依据或另有停点时分开 plan 和 stage。

复用空闲岗位，用 `stage --data` 一次核验多个原票据，meta 仅传刚核实的四项。
```json
{"T001":{"ticket":"<票据>","meta":{"id":"<FE>","title":"01 . 前端","hostId":"local","cwd":"<FE 工作树>"},"from":"<FE 当前 HEAD>"}}
```
授权建分支时，新 detached 树传控制历史内的 from。原岗位干净工作树仍在已审查的原交付分支时改传 reuse 为报告 SHA，保留旧分支并从新票据 base 建分支。已在正确基线的独立分支省略两者。中断、改绑或已有交付先[恢复](v3-recovery.md)，保留各工作区，逐项续办，不重放批次。

plan 和 stage 只生成 offers。经本会话直接授权，用宿主工具将 message 发给核实的目标。仅 PM 直发且有真实回执时 `sent --data` 传任务 ID 到 {ticket,destination,receipt} 的映射。单项 `sent T001 --ticket <票据>` 传 destination、receipt。转交或不确定不补记。仅 start 表示接单。

接单看原票据 start，交付查原分支和唯一报告。确认进度用 status --brief。另需核实转交原文时按目标与发送返回的轮次，定向读取含输出的一页，匹配 send_message_to_thread 产生的 functionCallOutput 中的来源、票据和原文。仅返回匹配结论，缺失或截断再分页，宿主格式变化先核实，绝不凭聊天补记回执。正常交付直达 pickup，异常或中断才 recover。

转交仅传原 offer、停点、异常或已交付的任务定位。协调会话按授权核对目标与真实回执，无需重审代码或复制聊天。转交中断且有真实目标 turn 时，PM 可用 `relay T001 --ticket <票据>` 传 destination、turn 保存私有定位。focus 的 pending_relay 仅供定向查证，不证明已发送。端点变化、已接单、结果不明均勿重发。

有工作先处理，否则 wait_threads 一次等待多个岗位，续用游标，外层工具等待覆盖宿主长等待。只取变化、阻塞及必要回执。超时不读全量聊天、不重发。宿主中止不承诺后台调度。交付见[审查](v3-review.md)。
