# 从中断处继续

原岗位压缩、中断或事实不明时，不依赖是否收到压缩通知。停止同范围写入，核对版本、最新用户指令、授权、项目、真实会话和工作树。原 PM 用 focus 只读核对当前控制 HEAD、在途目标和 revision、原票据、候选、待办及残留验收树。终态只计数。缺绑定或现场变动用下方流程。只查询进度用 status。

执行岗在原树用 `focus T001 --ticket <原票据>`。票据遗失可省略参数再与原消息核对。只读结果不接单。verify_offer 或 investigate 须与 PM 核实后决定是否 start。reported 保留报告，returned 等新票，held 或 closed 停止。已有接单时按 resume、reconcile 或 verify_impl 核对 base、head、committed 和 pending，截断或有差异查完整 git status、暂存和未暂存差异及实际文件。保留所有改动，不能凭路径认领。未提交续做后重测，已提交核对实现后续交付，已有报告交 PM 核验。缺失接单或身份有变先交 PM 对账。历史摘要只提供定位，不能证明验收或授权。仅在无在途工作、交付已验收且工作树干净时考虑宿主提供的上下文整理，保留原岗及用户待办。

PM 恢复期间暂停新派发。用 detect 核实版本，保全改动、分支和工作树。在控制分支只读 recover，dirty 仅指 PM 工作树。询问进度只用 status，不接管或收取。禁止重置、强推或盲目重派。

优先加 --brief 看 actions 及各卡 action，终态仅计数。看目标时去掉 --brief，看完整历史用 --full。dispatch 待派，approval 核实专项审批，verify_model 或 check_model 用 show 对照任务要求与宿主能力，均须核实授权和依赖。waiting 看 wait，held 先核实解除条件。旧 ready 可能已有票据，ready_without_wait 含待批或待核对模型的任务。没有待办也不能推定验收成功。

1. 核对真实 PM、各在途岗位的会话标题、主机、工作树、分支和用户授权。授权接管后按[绑定](v3-setup.md)执行 bind PM --takeover。旧 PM 随即失去脚本写入资格，不能冒用新身份。已发送给旧 PM 的回调不能改写收件人，必要时改用 pickup。
2. status 不扫描报告。reserved 已预留，working 已接单，中断时用 recover 核对原票据和候选。无候选也须核实原消息、会话及工作区，确认未开工才可重发同一 offer。已开工只续原轮。
3. 本机数据遗失时，在原仓库或具备完整提交、工作分支的新仓库重验并绑定原岗位。已有报告按原票据收取。仅在已核实没有重复执行者、原分支和本轮变更，且工作树已保全并干净时，Worker 才可 start 原任务并加 --reconnect，传 evidence 说明核对依据。这个新接单记录不能补写历史传输回执。缺少对象时找回保留分支或经授权取回精确引用，不能根据聊天猜测。
4. verify_callback 表示本机已记回执，Git 收取未完成。先保全并核对现场，干净且原端点及回执一致才续原 collect。接管后不能改投，若项目允许，按下述来源核对流程收取，保留原回执。verify_source 有唯一候选但缺原分支证明。交叉核对任务、工作树、原消息和保留引用，独立确认来源后才可用 `collect T001 --ticket <票据> --report <SHA> --recover-from refs/heads/<已核实分支>`，用 --data 传非空 evidence。investigate 按 error 排查，禁止自动选取。
5. pickup 核实后[收取](v3-review.md)，review 独立复核，integrate 核验实际集成。保留 Worker 分支，跨设备同时备份控制分支及所有交付分支。运行记录及未受理的直派请求仅在本机。
6. 接管后核对 inbox 与已建卡的 request 引用。用户提到的追加工作缺失时，标为待核，按授权只读查看原岗位相应消息，与已受理卡片去重。不能把空队列当成没有新增需求。
7. block T001 传 reason、owner、until 记录阻塞。核对解除凭据后 resume T001 传 reason。确需关闭失效任务，先确认旧岗位已停工并保留成果。cancel 传 reason，在途另传 stopped 为 true；supersede 另传 replacement 指向新任务。被 E2E 或上游依赖阻塞时，只暂停相关工作。

pickup --prepare 在收取后建树。若中断，先 inspect 已收取项，再按原报告 prepare-review 复用干净树。验收树凭证仅存本机，缺失或有改动时保全，不能按路径猜测归属。清理被打断，核对后按原报告 cleanup-review。仅为临时资源操作，不影响真实接单或交付。

integrate 的 contains_implementation 只表示祖先关系。核对当前控制 HEAD、合并父提交和实际内容，未合入项需重新检查授权。已合入不再合并。没有相同基线、环境和覆盖的可信回归证据时重新验证；只给待登记项 finish。部分完成后核对已提交部分，使用最新真实回归基线，不能把原结果直接改标到新提交。

批量操作可能部分完成。核对每张卡的实际阶段及分支，已建卡和票据原地续办，已收取用 inspect，已集成只复核。提交中断先查 git status、暂存差异和 HEAD。只处理已核实的记录，保留无关文件与原始提交。无法证明来源时停止写入，主机无法继续调度时说明恢复点。

按需查 decisions 指向的决策和 history 单列的 V2 历史。迁移中断或缺档时先按[迁移与回退](migration-v2-v3.md)核验源基线、岗位和交接清单。旧票据、授权与传输回执不能用于新轮次。
