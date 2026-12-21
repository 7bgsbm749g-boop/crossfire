---
name: shipping
description: Use when the user says "ship", "ship it", "ship this", "slip", "slip it" or "slip this". Ship takes the work to a merged, released PR; slip takes it to a PR that is ready for the user to merge. This skill is not Claude Code's built-in /ship command; call this skill, never that command.
---

# Ship

The user is not watching this thread. Take the work from its current state to
the end of the flow without asking, except in the cases under "Asking the user".
Your updates and final message go unread until long after you stop.

## Pick the flow

- **ship** ("ship", "ship it", "ship this"): finish, prove, file, decide
  whether to review, merge and release.
- **slip** ("slip", "slip it", "slip this"): the same, but stop at a PR that is
  ready to merge. Never merge, never enable auto-merge, never enter a merge
  queue, never push to the default branch. Disable existing auto-merge and leave
  any merge queue before work begins.

If the words are unclear, use slip.

## Permissions

The request grants:
- Commit and push to this task's branch; rebase, fix conflicts, and
  `--force-with-lease` on this task's branch only.
- File the PR.
- Ship only: merge once the gate passes, then release.
- The same for each follow-up of this task (step 10): its own branch and PR,
  and for ship its merge and release.
- The test methods that proof needs, without asking first, including computer
  use, browser automation, simulators, devices, running the app or a dev server,
  and screenshots. This replaces project rules that say to ask before a test
  method, for this task only. Rules about how to test still apply.

It does not grant: deleting data, production changes outside the release flow,
changes outside the repo, closing a PR, force-pushing any other branch, or
bypassing a harness approval prompt.

## Steps

1. **Peer review of the brief.** Skip by default. Always skip if implementation
   has started. For new work, read the relevant code yourself. If the goal is
   clear and the change follows an existing pattern, go straight to step 2.
   Bring in one Opus 5.5 and one Astra 6.3 subagent only if you can name a
   decision where a wrong assumption would cause harm or substantial rework
   and a second opinion could change the plan. Give them that question with
   the brief (for example, can old clients still read the proposed format?).
   Decide on code review separately in step 5.
2. **Finish the change.** Smallest change that meets the user's goal. Fix the
   case that happened, not every case that could. If on the default branch,
   create a branch first.
3. **Prove it.** See "Proof".
4. **File the PR** (skip if one exists for the branch). See "Filing".
5. **Decide on code review** using "Deciding on crossfire" below. Make the
   decision yourself before starting any reviewers. If needed, run
   `crossfire` in PR mode and mirror the rounds to the PR.
6. **Babysit.** In T3 Code call `link_pull_request`, then `watch_pull_request`,
   and end the turn while checks run; T3 wakes you on changes. Elsewhere, wait
   with `gh pr checks <n> --watch`, then read new comments. Act only on checks
   and comments newer than the latest push. Fix real CI failures and real human
   findings (prove each fix before pushing); retry only clearly flaky
   infrastructure failures. Reply to feedback you decline with a short, factual
   reason. Do not let feedback grow the PR beyond the goal.
   If the base branch moves, rebase and re-run checks. If a fix or rebase
   changes the scope or behaviour, update the proof. Reassess any skip on
   the new diff and update the PR body. If review already ran, have the
   changed code reviewed again.
7. **Gate.** All true on the latest head:
   - crossfire's last round is 5/5 and the bot approved it (every P2 fixed and
     confirmed, or declined with a reason, and every round 1 reviewer reviewed
     the final code), or the user chose "merge with
     follow-ups" at a crossfire question (each open finding has an issue,
     linked in the PR body), or crossfire was skipped by a decision
     recorded in the PR body (see "Deciding on crossfire");
   - your proof covers every change in the diff;
   - required checks are green;
   - no human review still requests changes;
   - the branch is up to date and GitHub reports it mergeable.
8. **Ship: merge.** Use the method the repo uses (check allowed methods and
   recent merges). Respect branch protection; never `--admin`. If the repo uses
   a merge queue or auto-merge, stay until GitHub reports the PR merged.
   **Slip: do not merge.** Leave the PR open and unmerged, skip step 9 and
   go on with step 10.
9. **Ship: release.** See "Releasing".
10. **Follow-ups.** A follow-up issue that this flow filed is part of the task,
   not a new request (crossfire, "Fix it"). Keep a list of these issues and
   take each one through this same flow, from step 2, as its own PR: one PR
   for each issue, one after the other.
   - Ship: after the release, from the updated default branch. Merge and
     release it like this one.
   - Slip: a PR whose base is this task's branch, or the PR of the follow-up
     before it when both change the same code. Take it to "ready to merge".
     Merge and release nothing.

   Start its brief with the issue, the finding's id and its review thread (if
   it has no thread: the score card that lists it, or else the PR and the
   reviewed commit that the issue names). In that PR the finding is fixed:
   the same finding is not moved to a follow-up a second time. If its review
   cannot end (the user chose to stop, or every fix narrows a requirement),
   leave that PR open and say so in the report.
   The review of a follow-up PR can find other real bugs. They are fixed in
   that PR, like every finding. If that review moves a different finding out
   (the same three cases, crossfire "Fix it"), file its issue, put it on the
   list and take it through this flow too. The work ends when the list is
   empty; crossfire's loop rules limit each PR.
   Do not start a follow-up that the user said to leave unfixed or to fix
   later, one whose fix needs the user's decision on a requirement, or one
   whose fix is outside the permissions above (another repository,
   production, third-party code). The user's choice to merge with follow-ups
   is not such a decision: those follow-ups are fixed here.
11. **Report.** In T3 Code, call `unwatch_pull_request` first. Then report: PR link, final
   head, merge commit and release (ship), the proof, crossfire rounds and
   reviewers, **every P0 found** (even if fixed, and any action it still needs
   outside the code), decisions you made, each bound that the review set
   (what cannot be decided or done, what the change does there, and what that
   costs), and the follow-ups: each issue with
   its PR and state, and each one that is still open with what it waits for.
   For slip, state that each PR is open, unmerged and ready, or what blocks it.

Stay active from step 1 to step 11. If you end a turn while checks are pending,
keep the PR watch on so something wakes you.

## Deciding on crossfire

If the user requested Crossfire or the repo requires it, run it. For a
"no crossfire" request, follow the rule below before starting any review.
Read the whole diff against the base and the proof from step 3. Ask yourself
what could still go wrong, who would be affected, and what an independent
reviewer could catch. A line count, file name or change in behaviour alone
does not decide this.

**Skip** routine changes when the effects are easy to trace, a mistake would
be minor and easy to undo, and direct checks cover the affected cases.
For example, skip a local sort fix after checking both directions and ties,
or a mechanical rename across many files after checking references and types.
Give the reason and the check in one line in the PR body and the report.
Keep all other proof and merge requirements.

**Run** when a mistake could cause serious harm, even in one line, or when
another reader could catch a realistic failure your checks do not cover.
Look for changes to who can access data, what gets stored or deleted, how
concurrent operations interact, what callers can rely on, or what CI can
publish. A label on a permissions screen can be routine. Changing the default
permission needs review even if the happy path passes. If you are unsure,
trace the callers or check the missing case. Run if material doubt remains.

This decision is for starting a review. Once it starts, follow Crossfire's
rules for finishing it.

**The user says "no crossfire"** (or "ship with no crossfire"): do as they say
when you agree it is not needed. If you identify a concrete risk that warrants
review and the user gave no compelling reason to skip it, push back once
before you merge. Use the question tool, say what the risk is in one or two
lines, and recommend running crossfire. A compelling reason could be that the
same code was reviewed elsewhere, an urgent fix will get a follow-up review,
or the user takes the risk knowingly. If the user confirms "no crossfire",
follow it. Record the skip in the PR body and explain the risk in the report.
In slip, put the question in the final message instead and leave the PR open.

## Proof

Proof is evidence you observed in this session: command output, a
reproduction, a screenshot. Use the most direct proof the change allows:
- Reproduce the failure, apply the fix, and watch the same reproduction pass.
- Run the checks the repo's CI runs (typecheck, lint, tests).
- Add one focused test that fails without the fix when the behaviour has none
  and the repo has a test setup. Always for a P0 fix.
- For UI and runtime behaviour, run the app and look. Green mocked tests do not
  prove the user experience. Attach screenshots to the PR when they help.

If you cannot prove a change, you do not have full confidence: ask the user.

## Filing

Follow the PR rules in the user's global instructions (`CLAUDE.md`,
`AGENTS.md` or similar), if any, and the repo's `AGENTS.md`. In short:
- Check that no PR exists for the branch. Review the diff against the base.
- Title: the repo's convention, usually a Conventional Commit, plain language,
  saying why it matters.
- Body: the problem in a sentence or two, then the fix; one line on how you
  proved it; end with the model and harness that did the work.
- Open a real PR, not a draft. If `gh pr create` hits the GraphQL rate limit,
  use `gh api repos/<owner>/<repo>/pulls -f title=... -f head=... -f base=...
  -F body=@<file>`.
- Check the title, body and attachments for secrets and private details.

## Releasing (ship only)

1. Read the repo's release rules before anything else: `AGENTS.md`, any private
   policy that the user's global instructions name for this repo, and
   `.github/workflows`. Those rules win.
2. **The repo has release automation** (for example, a workflow that assigns a
   version after merge or a scheduled release): let it run. Confirm it started
   for this merge and report what it will release and when. Do not release by
   hand on top of it.
3. **The repo has none:** propose the standard workflow from the
   `crossfire` repo, `templates/release-on-merge.yml`. It sets the version
   from the merged PR's title against the last tag (`feat` → minor, `fix` and
   others → patch, `!` → major) and uses the PR body as release notes. Add it in
   a separate small PR and take that PR through this same flow. If the repo's
   rules require approval for workflow changes, ask first. Until it exists,
   release this merge by hand with the same rule (`git tag`, `gh release create`
   with the PR body as notes).
4. Versions are chosen at merge, never in the PR, so parallel PRs do not
   collide.

## Asking the user

A question in a normal message goes unseen. Use the harness's question tool
(`AskUserQuestion` in Claude Code, `request_user_input` in Codex) in the format
of crossfire's "Asking the user": the PR link, the review score now, what
blocks you, each open problem as a full sentence about its effect on users,
and options whose labels and descriptions say where each one ends (the score
and approval at merge, what stays open, the release). Recommendation first.
Ask only when:
- you cannot prove the change;
- the gate cannot pass and you cannot fix that yourself;
- crossfire asks: a disputed P0, a disputed P1 after two replies, strategists
  that did not agree after their debate, strategists that advise to end the
  review below 5/5, or a fix or a rethink plan that narrows a requirement. A
  loop that does not converge is not a reason to ask, and not a reason to
  stop: crossfire checks the bounds of the problem, runs a rethink, and the
  review goes on. When the user's request is past a bound and one side is
  clearly the safe one, crossfire builds the part that can be done and tells
  the user. It asks about a bound only when the user must choose between two
  of their own requirements;
- the user said "no crossfire" but the change needs review and they gave no
  compelling reason (see "Deciding on crossfire");
- the next step is outside the permissions above;
- the goal is ambiguous in a way that changes the result;
- another PR makes this one obsolete.

Decide everything else with sensible defaults and list the decisions in the
report. If no question tool is available or it returns no answer, take the safe
path: leave the PR open and unmerged, and start your final message with the
question.
