# PM 调度

优先用下列短流程。核对用户允许的项目、角色、消息对象、本地操作与边界。只在确有缺口时合并询问。正常结果不再重复查全量状态，失败先查现场。V2、未锁定、包不符、只初始化和手动绑定见[接入](v3-setup.md)。

## 规划

按可独立验收的结果拆卡，合并同职责的实现、测试与文档。先读项目约定，确认可信检查和固定契约。工作树须干净，PM 在控制分支。可将宿主查询和 Git 只读检查合在一次工具执行中，只提取目标数据。

本地 Codex 用 list_projects 核对项目，list_threads 的本机 history 按 hostId 查询，在返回中按 projectId 和真实 ID 过滤，必要时翻页。对目标用 read_thread(includeTurns:false) 复核未归档、标题、主机、实际工作树及模型。下文 meta 仅含刚核实的 id、title、hostId、cwd。禁止用排队 ID、脚本模拟或转述代替核实。

`plan --data <对象>` 预览，已获授权执行用 `plan --apply`。head 为刚读取的完整 HEAD。以下示例仅示字段，替换值。
```json
{"head":"<SHA>","project":{"goal":"待办分类","roles":{"PM":"00 . 项目经理","FE":"01 . 前端"}},"pm":{"id":"<本人>","title":"00 . 项目经理","hostId":"local","cwd":"<主工作树>"},"tasks":[{"role":"FE","goal":"按状态筛选","paths":["web/"],"accept":["空结果有提示"],"checks":["ui"]}]}
```
新仓须已有首次提交，首次计划同时初始化并绑定本人。已接入仓只传 head、tasks。逐卡提交，再按顺序给无冲突的常规卡预留 ticket 和 base。wait 项只建卡。批次中断先核对 git status、recover 和已建卡，按原记录单项续办，不重放旧计划。

- paths 用相对文件或以 / 结尾的目录。可传 blocked 禁止路径、depends 前序卡、surfaces 共享契约或符号、kind 为 code 或 qa。checks 仅使用可信项目检查 ID。
- `inbox` 核对用户直派，卡片用 request 引用 Q 编号并保留原岗位。必要时 `note FE` 或 `note decisions` 传 text 和 source 保存可复用事实。
- 单卡 `task` 仅建卡，`revise T001` 传完整规格。已开工先协调停工。缺少前置集成、岗位忙、范围冲突不得派。model_policy 须核实宿主可满足。公共接口、认证、迁移用 elevated，生产或敏感权限用 owner，单项核对批准范围、时效与回滚，不能自批。
- 待执行且无票据或退回后用 `dispatch T001`，专项另传 approval、rollback 引用。已有票据不重复派。

## 绑定与发送

复用空闲岗位。经明确授权创建的岗位先只确认身份，等宿主返回真实 ID。核实独立工作树、干净状态与会话，按上文生成 meta。用 `stage --data` 一次准备多个岗位，例如
```json
{"T001":{"ticket":"<原票据>","meta":{"id":"<FE>","title":"01 . 前端","hostId":"local","cwd":"<FE 工作树>"},"from":"<FE 当前 HEAD>"}}
```
from 仅用于经授权的新 detached 工作树，在控制分支历史中核对后创建票据专属分支。复用工作树时先保留旧分支，在原票据 base 新建干净分支，再省略 from。出错先复验所有工作区，已建分支保留。变更绑定、已发送或存在交付走[恢复](v3-recovery.md)。

stage 仅返回 offers。通过已获授权的原生工具将 message 给对应真实岗位。仅 PM 直发且有真实回执才用 `sent T001 --ticket <票据>` 传 destination、receipt，无法确认就保留未确认。仅 Worker 的 start 表示接单。

有工作先处理，否则用 wait_threads 带游标一次等待多个在途岗位，按宿主允许的较长时限有界等待。只提取变化的岗位与状态，超时不读全量聊天或盲发。宿主中止不承诺后台调度。交付见[审查](v3-review.md)。
