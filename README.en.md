# AgentDesk Skill

[简体中文](README.md) · **English**　|　[Install](#install) · [Quick start](#quick-start) · [Workflow](#workflow) · [FAQ](#faq) · [v0.3.0-beta.8](docs/releases/v0.3.0-beta.8.md)

**Describe a feature to one project manager in Codex. Let the frontend and backend work in parallel.** Each role has a conversation you can open. The project manager (PM) assigns tasks, tests each change independently, and sends failed work back for fixes. You decide when to merge.

Try the [checklist tutorial](docs/quickstart.en.md). Start with an everyday request like “Once I check something off, show me only what’s left.”

## Install

You need macOS or Linux, Git, Python 3.9 or later, and a Codex environment that supports local Skills, separate visible conversations, messaging between conversations, and Git worktrees. AgentDesk runs inside Codex without a separate app or background service.

**New to the terminal?** Open an empty folder in Codex, start a conversation, and paste the whole message below. Use this folder for installation files. You'll open your project separately.

```text
Help me install AgentDesk Skill v0.3.0-beta.8.
First check my OS, Git, Python 3.9+ and any existing installation.
If a dependency is missing, a folder conflicts or AgentDesk is already
installed, explain and stop.
Do not overwrite files, switch versions or change system settings.
For a first install, read the installation section (安装) at
https://github.com/LeviXDD/AgentDeskSkill/blob/v0.3.0-beta.8/README.md
In this empty folder, follow that complete block to clone, test, build,
verify and activate the Skill. Stop on any failure. Never skip a check.
Verify the version, package digest and active Codex link. Report the result.
Do not enroll, edit or migrate any existing project.
```

Installation downloads code, runs tests and enables the Skill in your user directory. Check the source, target folder and operation before approving a permission request. You may see only a row of dots for several minutes while the tests run. Wait for them to finish.

**How do I know it worked?** Codex should confirm that its active link points to a verified `v0.3.0-beta.8` package. If you only see a download or passing tests, [verify the installation](docs/quickstart.en.md#verify-an-existing-installation) before trying again.

Prefer a terminal? Expand **Manual installation** in the [main README](README.md#安装) for the complete command. It can switch an existing valid symlink. Check your installation first and keep older packages used by existing projects.

## Quick start

**Starting from scratch?** [Build a checklist in a new folder](docs/quickstart.en.md#set-up-a-practice-project). Follow the prompts one at a time to create a test project, review the work and try the result.

**Already have a project?** Open it in Codex. Return to its PM conversation if it has one. Otherwise, start a new conversation and ask for a read-only assessment.

```text
Use $agentdesk to inspect this project without making changes.
Is it ready? Are there tasks in progress or a pinned version to keep?
What can run in parallel, and which roles would you recommend?
Do not write files, create conversations or migrate anything.
```

You can stop at the proposal. To continue, ask your PM to identify the actual branch, files, roles and permissions for your feature. Review that scope before approving. The setup, assignment and merge prompts in the tutorial apply only to the new practice project.

## Workflow

![Agree on scope with the PM. Frontend and backend work in parallel. The PM reviews both, returns failed work, and checks the combined result after you approve a local merge. After a pause, return to the PM to verify progress.](docs/images/workflow.en.svg)

| What you need | Ask the PM |
| --- | --- |
| See progress | `Use $agentdesk in read-only mode. Who is working, who has delivered, and what needs my decision?` |
| Add a request | `Use $agentdesk to check whether my new frontend request conflicts with current work. Avoid duplicate assignments.` |
| Review a failure | `Use $agentdesk to explain what failed, how to reproduce it, and which accepted work we can keep.` |
| Resume later | `Use $agentdesk to check the original roles, uncommitted work and merge history. Tell me the next step without writing or reassigning anything.` |

Each role has its own working folder (a Git worktree). The PM retests the exact changes each role submitted. **Passing review, merging the changes and verifying the full feature are separate steps.** In the tutorial, the final check uses the actual web page and backend together.

## FAQ

**Does every change need a team?** One conversation can handle a text edit. AgentDesk helps when people would normally split the work, such as building a page and an API that must work together.

**Why am I asked for permission again?** Creating roles, sending messages, committing, merging and publishing have separate scopes. Codex may require your approval in the conversation that sends a message. The tutorial stays local.

**Where are the other conversations?** Installation alone creates no roles. Invoke `$agentdesk` in the project, check the proposed setup and authorize the roles. See [troubleshooting](docs/quickstart.en.md#troubleshooting) if the checks fail.

**Will this save tokens?** In one comparison, two checklist projects each completed 30 tasks over 15 rounds. The three roles in beta.8 used 19.04% fewer tokens in total than in beta.7. Backend usage increased by 13.58%. Totals include cached inputs and exclude the shared coordinator. Your costs will vary. [Results and limitations, in Chinese](docs/releases/v0.3.0-beta.8.md#15-轮协作对照)

## Documentation and feedback

[English tutorial](docs/quickstart.en.md) · [Documentation index, Chinese](docs/README.md) · [Recovery reference, Chinese](docs/02-协作架构与恢复机制.md#从哪里继续) · [Read-only discussions, Chinese](skills/agentdesk/references/v3-consult.md) · [Known limits, Chinese](docs/05-已知问题与后续方向.md)

[Open an issue](https://github.com/LeviXDD/AgentDeskSkill/issues) with your OS, Skill version, reproduction steps and expected outcome. Task records and reports can travel with Git. Remove credentials, local paths, conversation IDs and message receipts before sharing. For contributions, test changes on a separate branch and describe the results in your pull request.

[MIT License](LICENSE) · [简体中文](README.md)
