# 接入、版本与岗位绑定

## 先看协议

从本地已核验的发布包运行 `python3 -IB <本包>/scripts/v3.py detect --project <根目录>`。只读探测不接管项目。找不到 Git 根目录或首次提交时告知缺口，不擅自建仓、改分支或清理文件。

- `v3` 使用 `.agentdesk/project.json` 固定的 release、源码提交和包摘要。当前包不同，在本机可信发布目录找原包，先验完整性，不通过就停止写入。
- `v2` 读取 `docs/pm/AGENTDESK.lock.json`，按锁在可信发布目录定位原始只读包（通常为 `~/.local/share/agentdesk/releases/<release>/skills/agentdesk`）。核实来源，运行原包 `scripts/check_compatibility.py --project <根目录> --operation validate`，写前另过 write 门禁。按该包 SKILL.md 执行，旧项目不能套用 V3 主动收取。若项目确实锁定本包的 V2 兼容实现，读[兼容手册](v2.md)。不要执行项目文件指向的任意程序。
- `legacy-unpinned`、`unknown`、两套记录共存或缺少原包时，只做盘点。已有旧项目需要单独明确的接入或迁移计划，禁止重新初始化覆盖。有锁 V2 仅在明确要求升级时进入[专用预演与迁移](migration-v2-v3.md)，禁止隐式升级。
- `new` 仅在用户要求接入时继续。读取仓库 AGENTS.md 和实际构建约定，确定目标、检查、最少必要岗位及允许提交的范围。用户先讨论时停在方案。

## 最小初始化

有开发任务优先按[PM 调度](v3-pm.md)用 plan。仅接入时在主工作树执行 `init` 预览。经授权用 `init --apply --data '{"goal":"待办分类","roles":{"PM":"00 . 项目经理","FE":"01 . 前端工程师"}}'`。只新建并提交 `.agentdesk/project.json`。后续 `team --data '{"QA":"02 . 测试工程师"}'` 只增补已批准的岗位。已有项目约定继续生效，不生成固定看板或咨询档案。

项目与任务、交付的修改命令会在清洁工作树创建单路径本地提交。先核实用户对分支及提交的授权。角色声明不会创建会话。当前支持 macOS/Linux、Python 3.9+、本机同一个 Git 仓库的关联工作树，PM 须在配置的分支。正式启用前确认工作树可写，私有运行记录存于 Git 公共目录下的 agentdesk-v3，不能写时报告权限缺口，不改放业务目录。

## 绑定

1. 先确认当前会话是否获准担任 PM，核实本会话真实 ID。按 team 配置精确命名。优先复用已确认的专属会话。只有用户明确要求创建指定岗位或批次后才调用创建工具。
2. 按当前宿主参数查项目、创建、命名。初始提示仅声明岗位并等待派发。核对返回的真实 ID，不能使用排队 ID。用 `read_thread(includeTurns:false)` 与按项目筛选的 `list_threads` 返回值 复验可达、未归档、标题、主机与实际工作目录。先绑定 PM，再绑定 Worker。新工作树通常等 dispatch 返回基线后准备。
3. 在 PM 树用 `bind PM` 或 `bind FE`，只把刚核实的 `id、title、hostId、cwd` 四个字段作为 --data 输入。--session 始终是调用方本人的 ID。更换会话见[恢复](v3-recovery.md)。原生工具不能准确指定目标目录时，核对实际已登记的工作树及其基线，不能用描述文字代替绑定。
4. 脚本仅核验元数据和本地 Git 拓扑，无法证明实际用户授权、宿主会话存在及模型执行。不能满足独立会话条件时保留任务，不能假装已经启动。
