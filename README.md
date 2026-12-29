# AgentDesk Skill

**[v0.3.0-beta.8](docs/releases/v0.3.0-beta.8.md) · V3 阶段冻结版**　|　[使用与恢复](docs/agentdesk-v3.md)　|　[文档目录](docs/README.md)　|　[English](#english)

在 Codex 中与 PM 对话，让前端、后端等岗位在各自的可见会话和 Git 工作树里并行开发。你可以直接查看岗位进度，也可以单独交办需求。PM 根据真实提交收取成果、独立验收并核对合并结果。

仅需本地 Skill、随包脚本和 Codex 原生能力。适用于 macOS 或 Linux、Python 3.9+、Git，以及能管理独立会话和关联工作树的 Codex 环境。脚本仅用 Python 标准库。

## 先了解边界

- 新项目使用 V3。目标仓库须有首次提交，写入前先核对分支和工作区。显式调用 `$agentdesk` 才启动编排。
- 创建岗位、跨会话发消息、提交、合并和发布按用户授权及宿主实际能力执行。宿主停止调度时可从项目证据恢复。
- 已有项目继续使用其锁定的只读包。切换本机入口不会迁移项目。V2 项目可按[迁移指南](skills/agentdesk/references/migration-v2-v3.md)先做只读盘点，迁移须另行授权。
- 任务卡、交付报告和验收记录可能随 Git 推送。请勿在其中填写凭据、真实会话 ID 或主机路径。会话路由和消息回执保存在本机。
- 本版支持批量准备派单、隔离验收和原岗位中断恢复。与 beta.7 的 15 轮对照中，三岗位合计 Token 下降 19.04%，后端上升 13.58%。[查看测量范围及已知限制](docs/releases/v0.3.0-beta.8.md)。

## 安装

在可写目录运行下方命令可安装 beta.8。命令会在新克隆的发布 Tag 上运行测试，确认 Skill 和构建工具与实测提交完全相同，再从该提交构建并核对包摘要，最后切换本机入口。若目标目录已存在会停止，已安装同版可直接[核验或回退](docs/agentdesk-v3.md#核验安装与回退)。

```bash
(
  set -eu

  release_tag="v0.3.0-beta.8"
  source_commit="f6b202d781c1858fd4532575baa4e600d30c4d20"
  bundle_sha256="1099ee9cb9b8025b5dc524a57a58a8214055291ae78d9d8cb73cec7367302e93"
  repo_dir="AgentDeskSkill-$release_tag"
  release_dir="$HOME/.local/share/agentdesk/releases/$release_tag"
  codex_home="${CODEX_HOME:-$HOME/.codex}"
  install_link="$codex_home/skills/agentdesk"

  for path_to_create in "$repo_dir" "$release_dir"; do
    if [ -e "$path_to_create" ] || [ -L "$path_to_create" ]; then
      echo "Already exists, please verify before reuse: $path_to_create" >&2
      exit 1
    fi
  done
  if { [ -e "$install_link" ] && [ ! -L "$install_link" ]; } ||
     { [ -L "$install_link" ] && [ ! -e "$install_link" ]; }; then
    echo "Check the existing installation first: $install_link" >&2
    exit 1
  fi

  git clone --single-branch --branch "$release_tag" \
    https://github.com/LeviXDD/AgentDeskSkill.git "$repo_dir"
  cd "$repo_dir"
  release_commit="$(git rev-parse "refs/tags/$release_tag^{commit}")"
  test "$(git rev-parse HEAD)" = "$release_commit"
  git merge-base --is-ancestor "$source_commit" "$release_commit"
  git diff --exit-code "$source_commit" "$release_commit" -- skills/agentdesk tools
  PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_*.py'
  test -z "$(git status --porcelain=v1 --untracked-files=all)"

  git checkout --quiet --detach "$source_commit"
  test "$(git rev-parse HEAD)" = "$source_commit"
  python3 -IB tools/build_skill_release.py \
    --source skills/agentdesk --destination "$release_dir" --release-id "$release_tag"
  git checkout --quiet --detach "$release_commit"
  python3 -IB tools/activate_skill_release.py \
    --release-directory "$release_dir" --install-link "$install_link" \
    --expected-release "$release_tag" --dry-run
  python3 -IB - "$release_dir" "$source_commit" "$bundle_sha256" <<'PY'
import json, pathlib, sys
directory, commit, digest = sys.argv[1:]
record = json.loads((pathlib.Path(directory) / "bundle-manifest.json").read_text())
if record["source_commit"] != commit or record["bundle"]["sha256"] != digest:
    raise SystemExit("Unexpected release identity")
PY
  python3 -IB tools/activate_skill_release.py \
    --release-directory "$release_dir" --install-link "$install_link" \
    --expected-release "$release_tag"
)
```

仓库中的 `release-manifest.json` 保留开发身份。发布 Tag 包含封版文档和测试修正。上面的命令会在新克隆内切换到实测提交构建，再回到发布 Tag。跳过这一步会改变包摘要。安装后在目标项目的新会话中显式调用 Skill。保留旧项目依赖的只读包。

## 快速开始

**只读了解项目**

> 使用 $agentdesk 检查当前仓库是否适合接入，列出建议岗位和可并行的工作。先不写文件、不创建会话。

**启动小范围协作**

> 使用 $agentdesk，让当前会话担任 PM，创建前端和后端两个独立可见岗位。实现按状态筛选待办。允许在本项目内创建工作树、传递任务、运行测试并本地提交。独立验收后再向我确认是否合并，不推送、不发布。

**按需研讨**

> 使用 $agentdesk 评估方案的可行性和风险。请先列出建议的[只读咨询席位](skills/agentdesk/references/v3-consult.md)，等我确认后再开设会话。

**中断后继续**

> 使用 $agentdesk 只读恢复现场。检查未交付、未收取、未验收和未集成的工作，列出可以安全继续的下一步。

[岗位如何执行](skills/agentdesk/references/v3-worker.md) · [PM 如何审查](skills/agentdesk/references/v3-review.md) · [如何恢复](skills/agentdesk/references/v3-recovery.md)

## English

AgentDesk is a local Codex Skill for multi-agent development in a Git repository. Each role works in a separate visible conversation and linked worktree. The PM collects Git-backed deliveries, reviews each implementation independently, and verifies integration. Host permissions still apply.

For v0.3.0-beta.8, use the [installation block above](#安装) on macOS or Linux with Git and Python 3.9+. The installer tests the release tag, compares the Skill and tools with the pinned source commit, builds from that commit to preserve project locks, and verifies the bundle before activation. Existing projects keep their pinned versions. To try a read-only check, open a new Codex conversation in the target repository and ask the following.

> Use $agentdesk to inspect this project and recommend a minimal team and parallel tasks. Do not write files or create conversations yet.

See the [release notes](docs/releases/v0.3.0-beta.8.md) for verification data and limitations. This is a beta release.

## License / 许可证

本项目使用 [MIT 许可证](LICENSE) · [MIT License](LICENSE)
