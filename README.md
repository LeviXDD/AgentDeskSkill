# AgentDesk Skill

**简体中文** · [English](README.en.md)　|　[安装](#安装) · [快速开始](#快速开始) · [协作流程](#协作流程) · [常见问题](#常见问题) · [v0.3.0-beta.8](docs/releases/v0.3.0-beta.8.md)

**在 Codex 里和一个项目经理对话，让前端、后端分头工作。** 你随时能打开每个岗位的会话查看进度，也可以只跟项目经理（PM）说需求。PM 负责派单、独立验收和安排返工，等你同意后再合并代码。

第一次试用，可以跟着[清单练习](docs/03-安装与使用指南.md)做一个小网页。你只需要会描述想要的效果，比如“勾掉一件事以后，只给我看还没做的事”。

## 安装

需要一台 **Mac 或 Linux 电脑**，以及能使用本地 Skill、创建独立可见会话、跨会话发消息和管理 Git 工作树的 Codex。还需要 Git 和 Python 3.9 或更高版本。无需单独安装 AgentDesk 桌面软件或后台服务。

**不熟悉命令行？** 在 Codex 中打开一个独立的空文件夹，新建会话，把下面整段发给它。这里放安装文件，稍后会另外打开你的项目。

```text
请帮我安装 AgentDesk Skill v0.3.0-beta.8。
先检查系统、Git、Python 3.9+、已有安装和同名目录。
遇到缺少依赖、已有安装或目录冲突，请说明情况并停止。
不要覆盖、切换旧版本或更改系统设置。
首次安装请按下方官方固定版本 README 的“安装”一节操作。
https://github.com/LeviXDD/AgentDeskSkill/blob/v0.3.0-beta.8/README.md
请在当前空文件夹按该节完整步骤克隆、测试、构建、核验并启用。
任何一步失败就停下，告诉我原因，不跳过校验。
完成后请核对版本、包摘要和 Codex 实际指向，并告诉我是否成功。
不要接入、修改或迁移任何现有项目。
```

安装会下载代码、运行测试，并在你的用户目录中启用 Skill。遇到权限提示，核对来源、目标目录和操作范围再确认。测试期间可能持续几分钟只看到一串点，请等它结束。

**怎样确认装好了？** Codex 应确认当前入口指向已核验的 `v0.3.0-beta.8`。如果只看到下载完成或测试通过，先[核验已有安装](docs/03-安装与使用指南.md#核验已有安装)，不用重复安装。

<details>
<summary>手动安装命令 · Manual installation for macOS and Linux</summary>

在独立的可写目录中运行整段命令。已有有效的安装链接时，命令可能切换默认版本。已安装过的用户请先[核验当前入口](docs/agentdesk-v3.md#核验安装与回退)。保留旧项目锁定的包。

Run the whole block in a separate writable folder. It can switch an existing valid symlink. If you have used AgentDesk before, [verify your installation first](docs/quickstart.en.md#verify-an-existing-installation). Keep packages pinned by existing projects.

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

发布标签包含测试修正。命令在标签上测试，核对代码后从实测提交构建，确保摘要与已锁定项目一致。直接复制 `skills/agentdesk` 或下载源码 ZIP 会跳过这些步骤。

The tag includes test fixes. The block tests the tag, checks that the Skill and tools match the tested commit, then builds from that commit to reproduce the pinned package. Copying the source folder or downloading a ZIP skips those steps.

</details>

## 快速开始

**还没有项目？** 跟着[从空文件夹做一个待办清单](docs/03-安装与使用指南.md#准备练习项目)走一遍。教程会告诉你在哪条会话发消息、什么时候等结果、怎么看懂验收报告。

**已经有项目？** 在 Codex 中打开自己的项目。已有 PM 就回到原会话，首次使用请新建会话。把下面一段发进去，先看建议。

```text
使用 $agentdesk，只读查看这个项目。请用通俗的话回答我。
项目是否准备好了？有没有正在进行的工作或需要保留的旧版本？
哪些工作可以同时做，建议开几个岗位？
先不写文件、不创建会话、不迁移。
```

看完方案，可以停在讨论阶段。想继续时，请 PM 根据你的需求列出实际分支、可改文件、岗位和所需权限，等你确认。练习里的建仓、派单和合并指令仅适用于新建的练习项目。

## 协作流程

![你和 PM 确定目标，前端和后端并行提交，PM 独立复测，失败项退回原岗，通过后经你授权在本地合并并验证。暂停后回原 PM 核对进度。](docs/images/workflow.zh.svg)

| 你想做什么 | 可以直接发给 PM |
| --- | --- |
| 看进度 | `使用 $agentdesk，只读告诉我谁在做、谁已交付、哪一步需要我决定。` |
| 追加需求 | `使用 $agentdesk，前端收到我新提的需求了。先看看和当前任务有没有冲突，不要重复派单。` |
| 检查返工 | `使用 $agentdesk，告诉我哪里没通过、怎样复现，哪些已通过的工作可以保留。` |
| 中断后继续 | `使用 $agentdesk，先只读核对原岗位、未提交改动和合并进度。告诉我下一步，先别重新派单。` |

各岗位在各自的代码目录（Git 工作树）中工作。PM 会对照实际提交复测。**单项通过、合并完成、整个功能能用**是三件事。清单练习最后要在浏览器里操作一次，验证页面与接口能一起工作。

## 常见问题

**所有项目都要开多个岗位吗？** 改一行文字，用一条会话就够了。页面和接口可以分开做、最后需要一起验证时，更适合用 AgentDesk。

**为什么还要我确认？** 创建岗位、跨会话发消息、本地提交、合并和发布各有权限范围。Codex 可能要求你在实际发送消息的会话里确认。练习只在本地进行。

**装好了却没看到岗位？** 安装不会创建会话。先在项目中调用 `$agentdesk`，等环境检查通过、明确同意建岗后再查看。遇到权限或版本问题，请看[排查表](docs/03-安装与使用指南.md#遇到问题)。

**能省多少 Token？** 两个独立清单项目各完成 15 轮、30 张任务卡。beta.8 的三岗合计比 beta.7 低 19.04%，其中后端高 13.58%。统计含缓存，外层协调会话另计。单次对照不能预测你的费用。[查看完整数据与限制](docs/releases/v0.3.0-beta.8.md#15-轮协作对照)

## 文档与反馈

[完整文档](docs/README.md) · [安装与回退](docs/agentdesk-v3.md#核验安装与回退) · [恢复步骤](docs/02-协作架构与恢复机制.md#从哪里继续) · [只读研讨](skills/agentdesk/references/v3-consult.md) · [已知限制](docs/05-已知问题与后续方向.md)

欢迎[提交问题或建议](https://github.com/LeviXDD/AgentDeskSkill/issues)。请附上系统、Skill 版本、复现步骤和预期结果。任务卡和报告可能随 Git 推送，公开前请移除凭据、私人路径、会话标识和消息回执。提交改进前请在独立分支验证改动，并在 PR 中说明测试结果。

[MIT 许可证](LICENSE) · [English](README.en.md)
