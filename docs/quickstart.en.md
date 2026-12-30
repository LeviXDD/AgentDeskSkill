# Build your first checklist with AgentDesk

[English home](../README.en.md) · [中文教程](03-安装与使用指南.md) · [Verify an existing installation](#verify-an-existing-installation)

**What you'll make** — A web page that lets you add “Buy milk” and “Mail a parcel”. Check off “Buy milk” and select **Unfinished**. Only “Mail a parcel” should remain. Select **All** to see both items again.

This exercise uses `v0.3.0-beta.8`. Everything runs locally. You don't need to publish your project on GitHub. Send each message to Codex separately and wait for the reply.

| Where you are | Where to start |
| --- | --- |
| I haven't installed AgentDesk | [Copy the installation message](../README.en.md#install). Return here when the Skill is active |
| I want to experiment | [Start with a new folder](#set-up-a-practice-project) |
| I already have a project | [Ask for a read-only plan](#ask-for-a-plan) for your own feature. Skip the practice setup, assignment and merge prompts |
| I stopped partway through | [Return to the original PM](#resume-after-a-pause) to check progress |

## Set up a practice project

Create an empty folder called **My Checklist** outside the installation folder and any other repositories. Open it as a new project in Codex. Keep your practice files separate from the downloaded `AgentDeskSkill-v0.3.0-beta.8` source code.

Git records versions of your work. AgentDesk needs a saved starting point called a *commit*. Start a conversation with Codex and send this before invoking the Skill.

```text
First check that this is an empty folder outside any Git repository.
Stop and explain if it has files or belongs to a repository.
Otherwise, create a local Git repository here on a branch called main.
Check the Git identity. If a name or email is missing, ask me for it first.
Use the details I provide only for this repository.
Write a short README for a web checklist with add, check off and filter features.
Commit only that README. Tell me the folder, branch and first commit.
Do not build the feature yet, change global settings or upload anything.
```

**Before continuing**, check that Codex reports the correct folder, a first commit on `main` and no uncommitted changes. If Git needs your name or email, see [troubleshooting](#troubleshooting). You don't have to run Git commands yourself.

## Ask for a plan

Stay in the practice conversation. In an existing project, return to the original project manager (PM) conversation. If the project has never had a PM, open a new conversation there.

```text
Use $agentdesk to inspect this project in read-only mode.
Check the folder, branch, first commit, pending changes, pinned version and roles.
I want a checklist where I can add items, check them off and filter unfinished ones.
Can this setup create visible role conversations, send messages between them
and give each role its own working folder?
Explain who would do what, how to check the result and what needs my permission.
Do not create conversations, write files or migrate anything yet.
```

**Check the proposal.** Is the folder correct? Does the work match what you asked for? The PM should flag missing capabilities. New roles won't appear until you authorize them.

**Working on an existing project? Stop here.** If it has active tasks, uncommitted files or an unclear version, ask the PM how to preserve your work. Before proceeding, have it propose the specific branch, roles, allowed files and permissions for your project.

## Assign the work

The permissions below apply **only to the practice project**. Send this to the same conversation. It will act as your PM.

```text
Use $agentdesk. Be the PM for this checklist exercise in this folder only.
Set up AgentDesk and commit project and task records to local main.
Reuse existing roles. If missing, create two visible conversations for frontend
and backend, each with its own branch and working folder.
For this exercise I authorize task, delivery and rework messages among these
three conversations, local commits and tests.
Frontend builds the add, check off and filter controls. Backend stores item states
and returns filtered results. Agree on data formats first, then work in parallel.
Run locally without external services. Collect deliveries from Git, retest each
in a separate folder and return failures to the original role.
Report results, missing checks and risks. Wait for approval to merge.
Do not push or publish.
```

**Look for three conversations in Codex.** Each developer has a separate working folder, called a Git worktree. A task card describes the goal, which files may change and what must pass.

| Conversation | What you can check |
| --- | --- |
| PM | Did both roles accept their tasks? Which checks did the PM repeat on the submitted versions? |
| Frontend | Does the page have an input, checkboxes and the **All** and **Unfinished** controls? |
| Backend | After you check off an item, does the unfinished list still include it? |

If you only see role names in a plan, ask the PM to verify that the conversations exist and the tasks were accepted. Codex may ask for separate permission in the conversation sending a message. Check the project, recipients and scope first.

## Merge and try it yourself

Wait for the PM to report that both changes passed independent checks and there are no blockers. A merge brings the two reviewed changes together in one version. If you're happy with the results, send this message.

```text
Merge only the two reviewed changes for this exercise into local main.
Start the web page and backend on this computer only.
Test the real page with the real backend. Add “Buy milk” and “Mail a parcel”,
check off “Buy milk” and switch between All and Unfinished.
Keep the services running for me. Tell me what you observed, what you couldn't
test, the local address and how to stop the services. Keep the roles and reports.
Do not push or publish.
```

Open the local address the PM gives you. If the list is empty, add the two items. Reuse any test items already there. Leave checked items alone if they're already in the right state.

| Try this | What you should see |
| --- | --- |
| View **All** | Both “Buy milk” and “Mail a parcel” |
| Make sure only “Buy milk” is checked and choose **Unfinished** | Only “Mail a parcel” |
| Return to **All** | “Buy milk” is still there and checked |
| Check off “Mail a parcel” and choose **Unfinished** | An empty list and a way to return to **All** |

If something differs, tell the PM what you did and what appeared. Ask it to reproduce the issue and send a fix to the affected role. When you're finished, say “Stop only the local services started for this exercise. Keep the project and conversations.”

## Resume after a pause

Go back to the original PM. Keep the working folders in place even if Codex has condensed the conversation.

```text
Use $agentdesk to check where we stopped. Read only.
Check the original roles, task cards, uncommitted files, delivery reports
and changes already merged. List completed work, pending reviews and
untested behavior. Suggest the next step.
Do not resend tasks, repeat a merge, replace roles or clean up files.
```

For example, if the code is merged but the page hasn't been tried, verify the page and backend together next. Copying only the main branch may leave behind uncommitted work, delivery branches and local role records. Preserve those before moving machines.

## Troubleshooting

| What happened | What to do |
| --- | --- |
| GitHub is unreachable, or Git or Python is missing | Ask Codex to identify the problem and explain options for your OS. Resume when ready, keeping verification enabled |
| The installer says `Already exists` | Keep the folder and [check the installation](#verify-an-existing-installation). The folder may only contain downloaded source |
| A new conversation can't find `$agentdesk` | Check the active Skill location and the Codex configuration directory. Start another conversation once the link is verified |
| Git asks for an author name or email | Choose details you're willing to include in commits. Ask Codex to set them only in this practice repository and continue with the first commit. No password or token is needed |
| A role or message is missing | Check that the project is open in Codex and confirm the available tools and permissions. Keep the plan and existing tasks if your setup lacks the required capabilities |
| The PM can't use a browser | Ask for a local address and a list of untested steps. Follow the table above and report your observations |
| There are pending edits, an unexpected branch or a missing older package | Preserve the files and installed packages. Request a read-only assessment. Avoid reinitializing the project |

## Verify an existing installation

Use the same Codex environment you installed into. You usually don't need to reinstall the same version.

```text
Check my active AgentDesk link, target version, source commit and package digest.
Compare them with the official v0.3.0-beta.8 release record.
Confirm that the active link points to the verified package.
If another version is installed, explain which package my project requires.
Read only. Do not switch versions, overwrite files or migrate projects.
```

<details>
<summary>Technical details and rollback</summary>

[Original installation block](https://github.com/LeviXDD/AgentDeskSkill/blob/v0.3.0-beta.8/README.md#安装) · [Release identity](releases/v0.3.0-beta.8.md#发布身份) · [Verification and rollback commands](agentdesk-v3.md#核验安装与回退)

| Check | Expected for beta.8 |
| --- | --- |
| Default link | `${CODEX_HOME:-$HOME/.codex}/skills/agentdesk` |
| Release | `v0.3.0-beta.8` |
| Source commit | `f6b202d781c1858fd4532575baa4e600d30c4d20` |
| Bundle SHA-256 | `1099ee9cb9b8025b5dc524a57a58a8214055291ae78d9d8cb73cec7367302e93` |

Run the complete verification block from the downloaded repository using the same `CODEX_HOME` as installation. A dry run reports `activated: false` because it makes no changes. Verify the actual link target too. The bundle digest differs from a source ZIP checksum.

V3 pins releases in `.agentdesk/project.json`. V2 uses `docs/pm/AGENTDESK.lock.json`. Switching the default link leaves those pins unchanged. Keep the older verified packages. For rollback, select the previous package you actually retained, preview the switch, and verify the link in a new conversation afterwards. If records are missing or conflict, inspect them before writing.

</details>
