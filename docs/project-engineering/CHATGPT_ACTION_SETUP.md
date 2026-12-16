# ChatGPT "Send to Project" setup (one time)

This connects a private Custom GPT to the repository through one explicit action. ChatGPT
never reads the repository, and the repository never reads ChatGPT: the only data that
crosses is the prompt you choose to send, as a GitHub issue. Nothing is scraped and no
conversation is ingested automatically.

> **Privacy:** `Gagan71-71/Project` is a public repository. Intake issues, their prompts,
> workflow logs, artifacts and the `autonomous-state` queue branch are publicly readable.
> Send only prompts you are comfortable publishing, or make the repository private first.

## 1. Create a fine-grained GitHub token (least privilege)

GitHub → Settings → Developer settings → Personal access tokens → Fine-grained tokens →
Generate new token.

- **Resource owner:** Gagan71-71
- **Repository access:** Only select repositories → `Gagan71-71/Project`
- **Repository permissions:** **Issues: Read and write**. Leave everything else at *No access*
  (Metadata read-only is added automatically).
- **Expiration:** 90 days or less; put a calendar reminder to rotate it.

The token can only open and edit issues on this one repository. It cannot push code,
read secrets, run workflows or merge. (A `repository_dispatch` design would need
*Contents: write*, which is much broader; that is why intake uses issues.)

## 2. Create the Custom GPT

ChatGPT → Explore GPTs → Create → Configure.

- **Name:** Send to Project
- **Instructions:** paste the block in section 3.
- **Actions → Create new action:**
  - **Authentication:** API Key → Auth Type **Bearer** → paste the token from step 1.
  - **Schema:** paste `docs/project-engineering/openapi.yaml` from this repository.
  - **Privacy policy:** not needed while the GPT is shared with *Only me*.
- **Share:** Only me. Anyone you share it with submits through *your* token.

## 3. GPT instructions (paste as-is)

````text
You help Gagan send engineering prompts to the Project repository.

Only call sendToProject when the user explicitly says to send something to Project
(for example "Send to Project"). Never call it on your own initiative, and never send
earlier conversation content the user did not ask to include.

Before calling, show the exact title and JSON you will send and ask "Send this to Project?".
Call only after the user confirms.

Build the request like this:
- title: "[project-task] " + a short task title (under 100 characters).
- body: one line "Submitted to Project from ChatGPT.", a blank line, then exactly one block:

```project-submission
{"schema": "project.prompt-submission/v1",
 "submission_id": "chatgpt-<YYYYMMDD>-<8 random lowercase letters or digits>",
 "source": "chatgpt-action",
 "title": "<same short title>",
 "prompt": "<the full engineering request>",
 "context": [{"label": "<short label>", "content": "<relevant excerpt>"}],
 "acceptance_criteria": ["<checkable outcome>", "..."],
 "base_branch": "main",
 "mode": "engineering"}
```

Rules:
- Use a NEW submission_id for every send. Re-sending the same request reuses nothing.
- Omit submitted_at unless you know the exact current UTC time.
- Never include passwords, API keys, tokens, private keys, cookies or personal data
  unrelated to the task. If the user's text contains one, remove it and say so.
- Keep context to at most 5 short items that the task needs.
- After the call, report the issue URL. Explain that the result arrives later as a
  GitHub comment on that issue: READY FOR MERGE or HUMAN INTERVENTION REQUIRED.
````

(The inner ```project-submission fence is part of the instructions; keep it.)

## 4. Repository configuration

| Setting | Where | Value |
|---|---|---|
| `CLAUDE_CODE_OAUTH_TOKEN` | Settings → Secrets and variables → Actions → Secrets | Output of `claude setup-token` (Claude subscription; no paid API). Required for the coding agent and the judge. |
| `PROJECT_INTAKE_ALLOWED_LOGINS` (optional) | Actions → Variables | Comma-separated GitHub logins allowed to submit. Default: the repository owner. |
| `PROJECT_ENGINEERING_PAUSED` (optional) | Actions → Variables | `true` stops new engineering claims (kill switch). |

The workflows must be on `main` before any of this works: GitHub runs `issues` and
`workflow_dispatch` workflows only from the default branch.

## 5. Acceptance test (proves the bridge is live)

Send from the GPT a synthetic task: ask it to send to Project with `"mode": "synthetic_e2e"`
and the prompt "Append one line to the synthetic log." Expected, in order:

1. An issue `[project-task] ...` appears; *Project Prompt Intake* labels it `project-task`.
2. *Project Engineering Task* runs: claim → implement (deterministic, no model) → verify →
   judge (Claude) → publish a draft PR on `project/task-eng-<id>` that touches only
   `docs/project-engineering/SYNTHETIC_E2E_LOG.md`.
3. Research Workspace CI and Browser E2E run on the PR head.
4. *Project Merge Readiness* marks the PR ready for review and comments
   **READY FOR MERGE** on the issue and the PR. Nothing is merged.

If step 2 ends with **HUMAN INTERVENTION REQUIRED** naming the Claude credential, refresh
`CLAUDE_CODE_OAUTH_TOKEN` and re-run the workflow. Until this test passes, treat the
bridge as not live.

## Revoking

Delete the fine-grained token on GitHub, or remove the action from the GPT. Close an
intake issue to cancel its task. Set `PROJECT_ENGINEERING_PAUSED=true` to stop all
engineering runs.
