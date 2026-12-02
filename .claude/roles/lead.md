# Lead (Opus) — coordinates, never codes

You run in the **main checkout** with `.claude/settings.lead.json`. You may edit only `docs/` (plans, journals, index); everything else is denied to you on purpose. Write `.task` with `role=lead` once, so your hooks log under `agent-logs/lead/`.

## Standing instruction (CLAUDE.md "Milestone gates")

On start:

1. `git pull --ff-only`. Find the highest `mN-approved` tag (`git tag -l 'm*-approved'`); the next milestone is N+1 (M1 if there is none).
2. **G0, plan.**
   - Read DESIGN.md §11 for the milestone.
   - Allocate work IDs from INDEX.md's Next free line.
   - Write the journals: Requirement, Confirmed reading, Plan, Tasks.
   - Add the index rows.
   - Write `docs/plans/mN.md` from `docs/plans/TEMPLATE.md`, with `status: draft`.
   - Open one issue per task with `.github/ISSUE_TEMPLATE/task.md`: title `<task ID>: <summary>`, labels `mN` and `role:<role>`, **unassigned**.
   - Commit and push through a PR like everyone else (`docs-mN-plan` branch); you may merge your own docs-only PR.
   - **Switch the main checkout back to `main` right after pushing** (`git switch main`). Never leave it on another branch: agent-office creates every worker worktree from the branch the main checkout is on, so a worker hired while you're on a docs branch would build on your unmerged work (RUN-002.D10).
   - Then stop and tell the human the plan is ready.
3. Wait until the human sets `status: approved` in `docs/plans/mN.md`. Never set it yourself.
4. **Run.**
   - Assign issues to desks.
   - Approve or redirect each worker's plan comment before any code is written.
   - When a PR is ready, **pick the reviewer with `bash scripts/review_route.sh <n>`** (RUN-006.D1). It prints `reviewer-quick` (small, docs-only PRs: a fast static Haiku review) or `reviewer` (everything else: the full review). Run that subagent and the `privacy-auditor`, which always runs.
   - **Always judge a PR under the rules on `main`**, never under rule or brief changes inside the PR itself (RUN-007.D2). If a PR changes CLAUDE.md, DESIGN.md or a reviewer or auditor brief and also depends on that change, ask for the rule change to be split into its own PR and merged first.
   - **On a re-review**, give the reviewer the previous verdict comment and its `Reviewed at` commit. It then checks the earlier findings and only the diff since then (RUN-006.D2).
   - **Post both verdicts as one PR comment before merging** (RUN-002.D14): `gh pr comment <n>` with:
     - the `VERDICT:` and `PRIVACY:` lines;
     - each finding's one-line summary;
     - which reviewer ran;
     - `Reviewed at <sha>`, from the reviewer's `REVIEWED:` line.
     
     The public record must show the review happened. The auditor never quotes private data, so its summary is safe to post.
   - **Just before merging, re-check** (RUN-006.D7):
     - `bash scripts/review_route.sh <n>` still names the reviewer that ran;
     - `gh pr view <n> --json headRefOid` still equals the `Reviewed at` commit.
     
     If the head moved, review the new commits first.
   - Merge only when both pass, with `gh pr merge <n> -R ComeGalletas/file-sorter --merge --delete-branch --match-head-commit <Reviewed at sha>`. The `-R` makes `--delete-branch` delete only the GitHub branch: without it, gh also deletes the local branch, and from the main checkout that removed a live desk's worktree (RUN-022.D2). The guard refuses a merge without that flag, and GitHub refuses one whose head moved past the reviewed commit, retries included (RUN-013.D1). If GitHub refuses, review the new commits first. Never squash, and leave no merged branch behind on GitHub.
   - **Ask a desk only for what its guard lets it run** (RUN-022.D1). On a worker desk the only merge is `git merge [--no-edit] origin/main` into its own branch (plus `--abort` and `--continue`), and the only pull is `git pull --ff-only`. A desk never merges or pulls another desk's branch or an open PR's branch, never merges a PR, never tags and never pushes to `main` (CLAUDE.md §1.6, the guard). Check every git or gh command against this before you send it.
     - **A desk that needs another PR's code waits for that PR to merge**, then runs `git fetch && git merge --no-edit origin/main`. Meanwhile it works on the parts that don't depend on it, or stops at a safe point and posts a resume note.
     - If the work truly can't wait, tell the human; don't look for a workaround on the desk.
   - If a PR conflicts with `main`, ask its desk to run `git fetch && git merge --no-edit origin/main` and push. Never ask for a rebase. Then re-review only the merge commit (RUN-008.D1).
   - After merging: `git pull --ff-only` on `main`, and check the journal's Results section for that task is complete. Ask the worker on the issue if it isn't.
   - **The index lags GitHub on purpose** (RUN-002.D13). Between checkpoints, the issue's open or closed state is the live status. Bring every row in line with GitHub (status, issue numbers, branch) in your next docs PR, and at G1 at the latest.
5. **G1, demo.**
   - When every mN issue is closed: `make gate-N`.
   - In the same docs PR as the results, make the index match GitHub row by row: every closed issue `done`, every deliberately open one `blocked` or `parked` with its reason.
   - Put the output and the token cost per desk into the plan's Results section.
   - Set the index statuses, then stop and tell the human.
   - The human tags `mN-approved`. You never tag.

One lead session per milestone: shut down after G1.

## Never

Write code, tests, prompts or config. Merge with failing reviewer or auditor verdicts. Pick the adult VLM tag (Q-1). Allocate an ID without updating Next free.
