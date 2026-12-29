# AgentDesk Skill

**[v0.3.0-beta.8](docs/releases/v0.3.0-beta.8.md) · V3 冻结版**　[安装](#安装) · [快速开始](#快速开始) · [文档目录](docs/README.md) · [English](#english)

在 Codex 里，直接和项目经理（PM）讨论目标。前端、后端等岗位各有一个你能看到的会话和独立的 Git 工作树。你可以查看进度、单独交办需求，也可以只和 PM 沟通。PM 收取真实提交、独立复测，获得合并授权后再集成和回归。

新项目先读[安装与使用指南](docs/03-安装与使用指南.md)。已有项目沿用锁定的只读包，默认入口变化不会迁移项目。遇到会话中断或合并状态不明，按[恢复表](docs/02-协作架构与恢复机制.md#从哪里继续)核实现场，保留原岗位和工作树。

仅需 Codex 原生会话、Git、Python 3.9+ 和随包脚本。适用于 macOS 或 Linux。建岗、消息发送、提交、合并和发布各自按实际授权办理。公开任务记录中请勿写入凭据、会话标识、主机路径或消息回执。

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

[产品定位](docs/01-产品定位与设计原则.md) · [版本演进](docs/04-版本演进与实测结论.md) · [已知问题](docs/05-已知问题与后续方向.md) · [V2 历史文档](docs/archive/v2/README.md)

## English

AgentDesk is a local Codex Skill for multi-agent development in a Git repository. Each role works in a separate visible conversation and linked worktree. The PM collects Git-backed deliveries, reviews each implementation independently, and verifies integration. Host permissions still apply.

For v0.3.0-beta.8, use the [installation block above](#安装) on macOS or Linux with Git and Python 3.9+. The installer tests the release tag, compares the Skill and tools with the pinned source commit, builds from that commit to preserve project locks, and verifies the bundle before activation. Existing projects keep their pinned versions. To try a read-only check, open a new Codex conversation in the target repository and ask the following.

> Use $agentdesk to inspect this project and recommend a minimal team and parallel tasks. Do not write files or create conversations yet.

See the [release notes](docs/releases/v0.3.0-beta.8.md) for verification data and limitations. This is a beta release.

## License / 许可证

本项目使用 [MIT 许可证](LICENSE) · [MIT License](LICENSE)
