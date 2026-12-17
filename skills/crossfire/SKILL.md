---
name: crossfire
description: Use when the user says "crossfire", asks to review a change or run a review loop, or when the shipping skill reaches review.
---

# Crossfire

Independent reviewer agents check the change in rounds. You, the implementer,
verify each finding, fix the real ones with the most direct change that keeps
what the user asked for, and push back on the rest with evidence. When a PR exists, each round is mirrored to the PR with
the `crossfire` command, which posts as the user's GitHub App bot (or from the
user's account), so the PR shows the review history.

The reviewers run locally: as T3 Code subagents, as CLI commands, or as native
subagents of your harness (step 2). The PR is only a mirror of results; never
wait on GitHub for review content.

**The `crossfire` command.** Run `crossfire <subcommand>`. If it is not on
PATH, run `python3 <repo>/bin/crossfire` (`python` on Windows), where `<repo>`
is the folder two levels above this skill's real path (resolve symlinks). It
prints JSON; check it. If it fails, report the error and continue the loop; the
mirror never blocks review.

**Config.** At the start, run `crossfire config --repo-dir <repo under review>`.
It prints the reviewers and limits: built-in defaults, then the user's
`~/.config/crossfire/config.json`, then the repo's `.crossfire.json`. The
limits below name their config key in brackets.

## Severity

- **P0**: a security hole (an in-scope attacker gets past a defence the project
  documents or the code has), a secret leak, loss or corruption of data the user
  created, or a crash. Each only when it is **reachable**. Blocks merge until
  fixed. The fix needs proof: a test or reproduction that fails before and
  passes after. You cannot dismiss a P0 on your own judgement; a disputed P0
  goes to the user. Every P0 goes in the final report, even when fixed (some
  need action outside the code, such as rotating a leaked secret).
  A security P0 names the attacker, what they gain, and why they could not get
  it before the change. If nobody else gains anything (the same user sees their
  own old data, a promise to that same user is broken), it is not a security
  P0. If another defence that the code enforces still stops the attacker, it is
  P2 (defence in depth).
- **P1**: the change adds or touches a **reachable** path where the user gets a
  wrong result they rely on: wrong data, an action applied to the wrong thing, a
  feature that does not work for a realistic group of its users, or a false
  "success" after a write that failed.
  Also P1: loss of user-created data that needs an earlier failure; the worst
  result in developer-only code (tests, labs, CI, release scripts), unless it
  damages what users receive or leaks a secret (then P0). Blocks merge. You may
  reject it with evidence.
- **P2**: a real bug that is **not reachable** (it needs an earlier failure, a
  narrow timing window, a second person acting at the same time, an unsupported
  setup, or deliberate misuse); a wrong display that loses nothing and misleads
  no action, and that a reload or retry fixes (a stale list, a wrong count, a
  wrong heading, a wrong message after a failure the user can see); a **safe
  refusal** (the code declines, says so, and does nothing wrong), unless it
  blocks the PR's main use case; an error or status text; a docs sentence; or a
  missing test. Merge is not blocked, but approval waits for the P2
  confirmation round (step 5).
- **Not a finding**: style, theory, "what if", unsupported versions or setups,
  out-of-scope paths, process rules applied to old code, and bugs in code the
  change did not add or touch (those are follow-ups). Drop these.

**Reachable:** a user of any supported setup triggers it through documented,
intended use, with nothing else going wrong first. An uncommon supported setup
still counts (an older supported version, the other OS, a documented option):
ask "is it supported?", not "how many people use it?". If an attacker can cause
the conditions on purpose (time a race, force a failure), they do not make the
finding less reachable.

**Real input.** A P0 or P1 needs an input that is real: **observed** (logs, a
real service's output, a user report), **documented** (a spec, vendor docs,
the project's docs), or one an in-scope **attacker** would send for a gain. An
input the reviewer **invented** (a message wording, a file name, a format that
no source shows) makes the finding P2 at most, as a follow-up. "Supported"
needs a named setup and the steps a user takes to reach it, not only "it is
possible".

**Best-effort guesses.** Code that guesses (a parser of free text, a matcher, a
heuristic) can never be perfect, and refusing the input it is unsure of is
correct (never the whole feature). In round
1, if the change has such code, build a set of real inputs (observed or
documented, never invented) and add it as a must-pass test. A finding against
the guess is P1 only if it acts wrongly on a real input (fills, deletes or
sends the wrong thing) or breaks that test. A missed input that ends in a safe
refusal is P2. To fix a finding against a guess, do not make the guess cleverer
(more words, more languages, more rules): first remove or hide what the wrong
guess exposes, or refuse the unsure input.

**Who the software is for:** judge every finding as it affects the software's
real users and supported setups, as the project documents them (README,
SECURITY.md, docs/). Never judge it against the developer's own machine or
setup, and do not assume a single user unless the project's documentation says
so. An attacker is in scope when the project documents a defence against it or
the code already has one (an origin check, a token, a permission or account
check, an attempt limit, an ownership or UID check). Getting past such a defence
is a security finding.

## Score, gate and approval

The score is computed from the open findings, never chosen by a model:
5 = none · 4 = P2 only · 3 = one P1 · 2 = two or more P1 · 1 = any P0.

- **Fix rounds** continue while a P0 or P1 is open (score 1-3).
- When only P2s are left (score 4), run **one P2 confirmation round** (step 5).
  It checks only that the P2 fixes work, and takes the score to 5.
- **Approval needs 5/5.** The bot approves only a round with no open findings,
  and the approval is that round's score comment.
- **Approval also needs coverage.** Every round 1 reviewer must have reviewed
  the final code, except at most about 200 [`new_change_lines`] changed lines.
  A reviewer that has missed more gets one **coverage review** (step 5) before
  the approval. `crossfire round` checks this and refuses a 5/5 round with a
  gap, so a 5/5 always means the whole panel saw the code that merges.

## Keep what the user asked for

The PR exists to do what the user asked for. A fix that ends a finding by
taking part of that away is not a fix. An audit of 1,658 crossfire fixes found
this was the most common bad fix: limiting a feature, refusing a case that
worked, or adding a cap on what users can do, only to end a finding.

- **Requirements.** In step 1, write down the user's requirements: what the PR
  body and the user's messages ask for, decisions the user made in this
  conversation, and decisions from earlier PRs that this change touches. Every
  brief carries them. They change only when the user changes them.
- **A fix keeps every requirement.** Do not limit, remove, disable, gate or make
  optional a required behaviour to end a finding, and do not turn a case that
  worked into a refusal. Fix the fault itself:
  - clean up the side effect (delete the unused copy) instead of limiting when
    the action runs;
  - delay or undo a side effect instead of blocking the user's action;
  - limit the message, payload or storage, not the product (no new caps on what
    users can do);
  - refuse only the risky part (the delete, the unsafe input), never the whole
    feature or every user;
  - fix the code, not the prompt or the docs, when a small code fix exists.
- **A reviewer's suggested fix is only a suggestion.** Check that it keeps every
  requirement before you use it.
- **If every fix you can find narrows a requirement,** ask the user with the
  question tool: show the requirement, the finding, the narrowing and what users
  lose. Without a yes, keep the requirement: disagree with evidence, or move the
  finding to a follow-up (a P0 goes to the user in any case). With a yes, give
  the finding the outcome `narrowed` (step 4), so the PR card shows what users
  lose.
- **Narrow only your own code.** "Simplify", "revert", "delete" and "narrow" in
  the rules below apply to code that review rounds added (guards, locks,
  caches, flags, special cases), never to behaviour the user asked for.

## Rules that stop runaway loops

- **Stable findings.** A finding keeps its id and severity unless its code
  changed or the reviewer gives new evidence. Reviewers must not re-rate
  unchanged findings.
- **Convergence guard.** If a P0/P1 is in code that the previous round's fix
  added, do not add another guard: simplify or revert the previous fix (your
  own code, never a requirement). After 3
  [`convergence_guard`] rounds in a row of this (usually rounds 2-4), stop and
  question the design with the user before the next round. If the user says
  continue, count again from zero: the guard asks again after 3 more such rounds.
- **Checkpoint every 4 [`checkpoint_every`] fix rounds. No hard cap.** Before
  fix round 5, and again before fix rounds 9, 13, 17 and so on, stop and ask the
  user whether to continue, even if the convergence guard did not trip. When
  both apply at the same time, ask one question.
- **Same-weakness limit.** A weakness is one finding and its variants (the same
  code or rule, a new input that gets past it). After 2 [`same_weakness`] fix
  rounds on the same weakness, the next round must change approach: replace the
  stacked fixes with one simpler design, refuse only the unsure input, or move
  the rest of its variants to follow-ups. Narrowing a requirement still needs
  the user's yes ("Keep what the user asked for"). A variant of a fixed finding
  is P2 unless it has a real input (see "Real input").
- **Common-sense check, before every fix round from round 3.** Answer in the
  status card: Did any real input or real user fail in the last round? Does the
  PR already do what it is for (the goal from step 1)? Are the new findings new
  real bugs, or variants, fixes of earlier fixes, and invented inputs? If no
  real input failed and the goal is met, do not start a full fix round: stop
  and ask the user now. If every open P0/P1 has a small, direct fix, recommend
  one more normal fix round that fixes them and the small P2s ("Fix now"), and
  a merge if it ends at 5/5. Otherwise recommend merge with follow-ups. Do not
  wait for a checkpoint. Ask yourself plainly whether a sensible engineer would keep
  going; if not, say so.
- **How to ask (all cases).** Follow "Asking the user" below. Recommend
  continue, merge with follow-ups, stop, or rethink the design. If the user
  says continue, run until the next checkpoint, guard or common-sense stop. If
  there is no answer, stop and report. P2 confirmation rounds do not count
  toward either limit.
- **P2s never start a fix round.** They end in the confirmation round: fixed and
  confirmed, or declined with a reason.
- **Fix now; a follow-up is the exception.** When a round runs anyway (a fix
  round or the P2 confirmation round), fix in it
  every open finding in this change's code that has a small, direct fix, P2s
  included. Before you defer a finding, ask "why not fix it in this round?".
  A follow-up is correct only when:
  - the bug is in code that the change did not add or touch;
  - the fix needs a new design, or so much new code that it needs its own full
    review;
  - it is a variant at the same-weakness limit, with no real input;
  - the user chose it.
  In PR mode, file a GitHub issue for each follow-up before the merge: id,
  severity, what goes wrong for users, file:line, and a link to its review
  thread. Link the issues in the PR body and the report. A follow-up with no
  issue is lost after the merge.
- Prefer deleting code that review rounds added over a new lock, cache, helper,
  option or flag. Never delete or narrow a requirement to end a finding. Do not
  agree just to end the loop. If review grew the diff, cut first.

## Status card (every round)

The user loses track of a long loop. After every round, show them this card in
the conversation (in T3 with `send_to_user`; elsewhere as a message), never
only in the PR. Keep it short and plain; same order every time:

```
Crossfire <repo>#<N>, round <K>
Goal: <what the PR is for, one line>
Before crossfire: <what worked and was tested when review started>
Done means: <the realistic boundary from step 1, one line>
This round: <n> new real bugs · <n> variants of earlier findings · <n> in an earlier
  round's fix · <n> with invented inputs (P0/P1 open: <n>)
Trend: P0/P1 per round: r1 <n>, r2 <n>, ...
Requirements: all kept / narrowed with the user's yes: <ids and what users lose>
Converging on: <what the fixes are moving toward, one line>
Recommend: continue / merge with follow-ups / change approach, because <reason>
```

If "Converging on" is "handling more invented inputs" or the trend does not go
down, say so in the recommendation.

## Asking the user

Every question crossfire asks (a stop rule, a disputed finding, a fix that
narrows a requirement, a coverage gap) uses this format. The user often sees
only the question dialog, much later, without the conversation. The dialog
alone must let them decide. Use the question tool (`AskUserQuestion` in Claude
Code, `request_user_input` in Codex).

The question text, in this order:
1. The PR link (or repo and branch), the round number and the score now:
   "<repo>#<N>, round <K>, score 3/5".
2. Why you stop and ask: the rule that stopped you (common-sense check,
   checkpoint, convergence guard, disputed finding, a fix that narrows a
   requirement), in one line.
3. Each open finding: its id and severity, then what goes wrong for a user, as
   one full sentence (who does what, what happens). Not a compressed label.
4. The question, asked to the user: "Which way do you want to finish?". Never
   "How do I finish?".

Each option:
- The label says the action and where it ends: "Fix F52 and F53, merge at 5/5",
  "Merge now at 3/5 with F52-F54 as follow-ups", "Run fix round 7".
- The description says, in this order: what you will change; what review runs
  and what it checks; the score and approval the merge will have (5/5 with the
  bot's approval, or a lower score with findings open); which findings stay
  open and why (each one needs a reason from "Fix now", and gets an issue);
  and the release, if shipping.
- Put your recommendation first and mark it. Say why in the question, in one
  line.

Write it for a reader who did not see the rounds:
- No shorthand: no "small P1", "Fix 2", "quick check" or "the relay thing".
  Name findings by id and effect.
- Name the round type correctly. With a P0/P1 open, the next round is a **fix
  round**: the finders re-check, review the changed code and can report new
  findings, so it can end below 5/5. Only with P2s alone is it a **P2
  confirmation round**, which confirms the fixes and reports nothing new. Never
  call a round with a P0/P1 open a "last round", "short review" or
  "confirmation", and never promise a merge after a fix round: say "merge if it
  ends at 5/5".
- A P0 or P1 is never "small". If you think a finding is rated too high, say
  so and why.
- Do not hide a merge that has open P0/P1 findings, and do not let a merge at
  5/5 look like one with open findings. The score at merge must be explicit in
  every merge option.

Before you send it, read it as the user: with only this dialog open, do they
know the state, the risk of each option and what happens after they choose? If
not, rewrite it.

Example:
```
akdbx#177, round 6, score 3/5 (1 P1, 2 P2). I stop because of the common-sense
check: the real Windows test passes, and the last rounds find edge cases of
earlier fixes.
- F52 (P1): when a user reruns setup with the same path in other letter case,
  the broker restarts and the user must unlock the vault again.
- F53 (P2): docs/windows.md gives a relay command that fails in Windows
  PowerShell.
- F54 (P2): if the first setup stops halfway, a rerun can lose the custom relay
  URL.
I recommend the first option: all three have small, direct fixes in code
this PR added, so one fix round can end them.
Which way do you want to finish?

> Fix all three in fix round 7, merge if it ends at 5/5 (Recommended)
  Fix F52, F53 and F54. GPT-6.3 Astra, which found them, re-checks them and
  reviews the changed code; it can report new findings. If the round ends at
  5/5, the bot approves, I merge when CI is green and release v0.82.0. If it
  finds a new P0/P1, I ask you again.
> Merge now at 3/5, all three as issues
  No more changes. I file an issue for each. The PR merges without the bot's
  approval, with F52 (P1) open: users who rerun setup with other letter case
  must unlock again.
> Stop here
  The PR stays open and unmerged at 3/5.
```

## 1. Scope

Run `git status --short`. Do not stash, discard, or include unrelated changes.
Limit review to the change paths if they separate cleanly; otherwise ask.

`git fetch origin`, then find the base:
- PR: `gh pr view <n> --json baseRefName,headRefOid`; base is
  `git merge-base HEAD origin/<baseRefName>`.
- Local: `git merge-base HEAD origin/<default-branch>`. No remote: a base the
  user names, or `HEAD` for uncommitted changes only.

The change is base to working tree (untracked files included). Use one diff
command for every round. State intent and out-of-scope in 1-2 sentences. Write
down, for the status card: the goal (what the PR is for), the requirements (see
"Keep what the user asked for"; read the PR body, the user's messages and the
earlier PRs this change touches), the state before crossfire (what works and is
tested now), and what "done" means (the realistic boundary: which real inputs
and setups must work, and what may stay a safe refusal). Run the covering checks; note missing or failing ones in the brief. Read the
project's README (and SECURITY.md if present) for who the software is for and
its documented security model; put one line about it in the brief.

Copy the request itself into the brief: the task or job text, the issue, or the
user's messages that asked for the change. Copy it whole when it is short (up
to about 60 lines); otherwise copy every part that gives a reason, a use or a
decision. Reviewers see only the brief, and some cannot read files outside the
repo. A list of requirements drops the reasons behind them, and a severity
often depends on those reasons. For each output of the change (a message, a
file, a record, a reply), find who or what acts on it and what it does with
it, and add that to the brief's "Who it is for" line.

**Mode:** PR mode if a PR exists for the branch, else local mode.

## 2. Pick reviewers

A change is **sensitive** when it touches security, auth, secrets, stored user
data or concurrency, is more than about 400 [`sensitive_lines`] changed lines,
or the user asks for a full review.

**Configured reviewers** (the config's `reviewers` list is not empty). Round 1
runs, in parallel, every reviewer with `when: "always"`, plus those with
`when: "sensitive"` if the change is sensitive, plus `when: "on-request"` ones
the user named. The list order is the cost order, cheapest first. Use each
reviewer's own model and reasoning settings; never substitute another model. If
a reviewer has no runner that works here, or its model is not available, skip
it, run the others, and say so in the report.

A reviewer with a `method` (a review skill in this repo; `crossfire config`
prints its `method_path`) gets this line as the second line of every brief it
receives (round 1, fix, coverage and confirmation):
`Method: before you review, read <method_path> and follow it. This brief's rules and reply format come first.`

Run every Claude Opus reviewer at `xhigh` effort or higher; at lower effort it
misses bugs.

**No configured reviewers** (the default). Reviewers are roles, not fixed
models. Pick the strongest available model that is **not your own model**,
from a different company if one is available (in T3 Code, call
`orchestrator_capabilities`). For a sensitive change, use 2 reviewers from
different companies. If only your own model is available, use it in a fresh
context and say so in the report.

Give every reviewer the same brief, the same base and the same head. Merge their
findings and drop duplicates (same file, overlapping lines, same claim). Keep
the **finders** of every finding: each reviewer model that reported the same
claim, at any severity. Merging duplicates never drops a finder. Later rounds
and the P2 confirmation round: see step 5.

**How to start a reviewer.** Use the first runner of the reviewer that works in
your harness:
- `t3` (T3 Code): `delegate_task` with `target` set to the `t3` object,
  `role: "review"`, `mode: "async"`, and a new `clientRequestId` each round.
  Save each `taskId`. Wait for the completion notice; do not poll. Do not use
  `t3_thread_send`, `create_threads` or `t3_thread_launch` for review.
- `command` (any harness with a shell): run the command from the repo root with
  the brief on stdin, all reviewers of the round in parallel as background
  processes, each with its own output file. The reply is the last JSON object
  in its stdout. Allow up to 30 minutes.
- `native`: your harness's own subagent tool, with that model, in a fresh
  context, read-only.

Do not edit scoped files while a review runs. Timeout, error or no reply is not
approval: stop that reviewer, then start it again with the ledger.

**Run id.** Give every round (fix or confirmation) one run id, for example
`<repo>-pr<N>-r<K>-<4 random hex>` (`myapp-pr52-r2-7f3a`; letters, digits, `.`,
`_`, `-`). Its line `Crossfire run: <run id>` is the **first line of every
brief** in that round. Pass it to `crossfire round` (or `crossfire record`)
as `--run <run id>`: the review record then gets each reviewer's token counts
from its session log (step 6). Nothing about tokens goes on the PR.

Round 1 brief (children get no history):

```
Crossfire run: <run id>
Review only. Do not edit, commit, push, comment on PRs, or start subagents.
Repo: <abs path>  Base: <sha>  Intent: <intent>  Out of scope: <scope>  Checks: <results>
Requirements (every fix must keep them): <the user's requirements, one per line>
Request (the task as given): <the task, issue or messages that asked for the change; whole when short>
Who it is for: <one line from the README/SECURITY.md: users, supported setups, documented security model; and who or what acts on each output of the change, and what it does with it>
See: git diff <base> [-- <paths>]; git status --short (read untracked files).
Read the surrounding code and callers. Find bugs the change adds or touches.
Judge each finding for the software's real users and supported setups as the project documents them,
never the developer's own machine; do not assume a single user unless the docs say so.
Reachable = a user of any supported setup triggers it through documented, intended use, with nothing
else going wrong first. Uncommon but supported setups count. Conditions an attacker can cause on purpose
do not make it less reachable. An attacker is in scope when the project documents a defence against it
or the code already has one (origin check, token, permission/account/UID check, attempt limit).
Severity:
P0 = reachable security hole (in-scope attacker gets past a defence), secret leak, loss or corruption
     of user-created data, or crash. A security P0 names the attacker, what they gain, and why they
     could not get it before; no second party gaining anything, or another enforced defence still
     stopping them, is not P0.
P1 = reachable path this change adds or touches where the user gets a wrong result they rely on (wrong
     data, action on the wrong thing, feature does not work for a realistic group of users, false
     success after a failed write); or user-data loss that needs an earlier failure; or the worst
     result in developer-only code. Also P1: a fix in this change that limits, removes, gates or
     refuses a behaviour in Requirements, or turns a case that worked into a refusal, unless the
     ledger says the user approved it.
P2 = real bug that is not reachable (needs an earlier failure, a narrow timing window, a second person,
     an unsupported setup, or deliberate misuse); a wrong display that loses nothing and misleads no
     action and that a reload or retry fixes; a safe refusal (declines, says so, does nothing wrong);
     an error or status text; a docs sentence; a missing test.
Real input: a P0/P1 needs an input that is observed (logs, a real service's output), documented (spec,
vendor docs), or one an in-scope attacker would send for a gain. An input you invented is P2 at most.
For guessing code (free-text parsers, matchers, heuristics), refusing when unsure is correct; a finding
is P1 only if the guess acts wrongly on a real input.
Report every bug, doubt and open question you think of, also the ones that seem small, rare, unlikely,
old or already handled somewhere. Hold nothing back: each finding is checked before anyone acts on it,
and one you leave out cannot be. Rate each one by the definitions above. Style alone is not a finding.
The fix you suggest must keep every requirement: fix the fault, not the feature.
Reply with only this JSON:
{"verdict":"APPROVE|CHANGES","findings":[{"id":"S1","severity":"P0|P1|P2",
 "file":"path","line":123,"title":"short claim","body":"why it breaks, who can reach it, and the most direct fix that keeps the requirements",
 "evidence":"file:line or command that shows it",
 "input_source":"observed|documented|attacker|invented|n/a","input_evidence":"where the input comes from"}]}
APPROVE means no P0 and no P1.
```

## 3. Answer findings

Check every finding and its severity yourself against the code. Relabel by the
definitions above, whatever label it came with. Check "reachable" and "who the
software is for" explicitly: who triggers it, in which supported setup, and
what is gained or lost. Check `input_source` against its evidence: an invented
input, or one with no evidence, caps the finding at P2. A security P0 with no
named attacker and gain is not P0. Mark each finding as a new bug, a variant of
an earlier finding, or a bug in an earlier round's fix; the status card counts
them, and the same-weakness limit uses them.

- **Agree:** the most direct fix that keeps every requirement (see "Keep what
  the user asked for"); among those, the smallest. Add one focused test that
  fails without the fix when the intent needs it (always for a P0).
- **Size check.** Before you commit a fix, count the code lines it adds (tests
  not counted). If one finding's fix adds more than about 100, stop and look
  for a smaller fix that ends the same harm: remove or hide the risky output or
  action instead of making a guess smarter, or handle only the real inputs. Use
  the smaller fix if it keeps every requirement; otherwise say in the ledger
  why the big fix is the only one. In a blind check of 15 large crossfire
  fixes, most findings were worth fixing, but 3 fixes held 63% of the added
  code and a much smaller fix would have ended the same harm.
- **Disagree:** say why with evidence (file:line, test, output). Not for P0.
- **Not a finding / out of scope:** decline in one line; a real bug out of
  scope is a follow-up with an issue ("Fix now").

Keep a ledger: id, final severity, outcome (`fixed` / `disagree` / `declined` /
`narrowed` with the user's yes / `open`), evidence, and the finders with the
severity each one gave. A finding from CI or from you has no reviewer finder;
note its source. Never guess usage numbers.

After fixes, re-run the checks that cover the fixed code (typecheck and the related
tests) and `git diff --shortstat <base>`. Do not re-run full test suites, benchmarks
or simulations after each round unless the project's own rules ask for it: numbers
measured on an earlier commit stay valid unless a fix changes the measured work.

## 4. Mirror the round (PR mode only)

In PR mode every round reviews a **pushed** head, so inline comments point at
commits GitHub has. The rhythm is: push → review → mirror → fix → push → review.

1. After you have checked the round's findings (step 3), write the open
   findings (new and carried over, with your final severities) and the ids
   resolved since the last round to a JSON file. Give each finding
   `"found_by": [{"model": "<model name>", "severity": "<what it said>"}, ...]`
   with its finders' display names (for example `"GPT-6.2 Sol"`,
   `"Claude Fable 5.2"`) and the severity each one gave. The mirror shows
   "Found by A and B" under each finding. Give each resolved id its outcome:
   `"resolved": [{"id": "S1", "outcome": "fixed"}]` (`fixed`, `declined`,
   `disagree` or `narrowed`). A `narrowed` entry also needs `"narrowed": "<what
   users lose; where the user agreed>"`; the card shows it with a ⚠️ mark. Put findings you declined as not-a-finding under `"declined"`
   (`id`, `title`, `severity`, `reason`, `found_by`): they are recorded but not
   mirrored. Add `"kind": "confirm"` for a P2 confirmation round. Then run
   `crossfire round --repo OWNER/REPO --pr N --head <reviewed sha>
   --base <the brief's base sha> --round K --reviewers "<models with effort>" [--coverage "<models>"]
   [--confirmers "<models>"] --run <run id> --input <file>` from inside the repo.
   Name each reviewer with its reasoning level (the config's `name` and
   `effort`), for example `"GPT-6.2 Sol (high), Claude Fable 5.2 (high)"`, in
   the list for what it did this round:
   - `--reviewers`: reviewed this round's change (round 1, fix rounds);
   - `--coverage`: did a coverage review (everything since it last reviewed);
   - `--confirmers`: only checked named fixes (P2 confirmation).
   The result's `coverage_gaps` lists each round 1 reviewer that has missed
   more than [`new_change_lines`] changed lines, with the commit it last
   reviewed (`since_sha`). Give each one a coverage review in the next round.
   A 5/5 round with a gap is refused and posts nothing; see "Coverage review".
2. Fix, commit and **push** the fixes.
3. Answer each mirrored finding in its thread from the user's account:
   `crossfire reply --repo OWNER/REPO --pr N --finding ID --body-file <file> [--resolve]`.
   Write only the reply text. Crossfire adds the signed-in GitHub login and
   the implementing model from the current session, or “Implementing agent”
   if the model is unknown. Leave reviewer credit on the finding and score card.
   Use "Fixed in `<sha7>`" plus one line, or give evidence for a disagreement.
   Resolve only threads you fixed or declined with a reason. Keep replies
   short, factual and polite. Skip filler and apologies.
4. Every round posts one score card: open findings, resolved findings and the
   footer. With new inline findings, the card is the body of the review that
   holds their threads. With no open findings (5/5), the card is the body of an
   **Approved** review. Otherwise it is a plain comment. A later round with open
   findings dismisses the bot's earlier approval.

`crossfire status` lists the bot's threads, rounds and `coverage_gaps`.

## 5. Next round

**Fix round.** Start one only if the last round had a P0/P1 and you changed
code to fix it.

Who reviews it. Each P0/P1 you fixed is re-checked by at least one of its
finders:
1. Include every model that is the **only** finder of a fixed P0/P1.
2. For each fixed P0/P1 not yet covered, add the cheapest of its finders: the
   first in the config's `reviewers` order, or, with no configured reviewers,
   the one with the shortest round 1 review time in this PR.
3. A fixed P0/P1 with no reviewer finder (CI or you): the cheapest round 1
   reviewer checks it.
4. Coverage: before you start the round, count the changed lines each round 1
   reviewer has not reviewed: the rounds it was not in, plus this fix
   (`git diff --shortstat <last round head>..HEAD`), or read `coverage_gaps`
   from the last round's result. A reviewer over about 200
   [`new_change_lines`] lines gets a coverage review in this round. A fix that
   adds a new design (a new protocol, crypto, auth flow or storage format) gets
   coverage reviews from the whole round 1 panel, whatever its size.

Use the same model and options each reviewer had in round 1. A P2 fix never
adds a reviewer to a fix round.

Start each reviewer fresh (same runner as in round 1), with the round 1 brief, the
ledger (`fixed:` / `disagree:` / `declined:` with evidence), the same base diff
command, and the diff since the last round. Tell the reviewer: check the open
ids and the changed code only; mark each old id `resolved` or `still open:
<reason>`; new findings only in changed code. Also check that each fix keeps
every requirement: a fix that narrows one is a new P1 finding, unless the ledger
says the user approved it.

**Coverage review.** One review by a round 1 reviewer of all the code that
changed since it last reviewed, so that the final code is reviewed by the whole
panel. Run it in the same round as the next fix or confirmation round, in
parallel, so it adds no round of its own. Use the reviewer's round 1 model,
options and runner, and the round 1 brief, with these lines added after it:
```
Coverage review: you reviewed this change at <since sha7> (round <K>). It has changed since.
Review all code changed since then: git diff <since sha>..HEAD, in the context of the whole
change (git diff <base>). Findings so far, with their outcomes: <ledger>.
Report new findings in that code only; do not re-report ledger ids.
```
Its findings are normal findings (a P0/P1 starts a fix round). Mirror it with
`--coverage`. Only two cases allow a 5/5 without it: the user agrees to skip it
after you showed the gap, or the reviewer cannot run at all (no runner works,
or its model is not available). Then pass `--accept-stale "<reason>"`: the
card says who did not review how many lines, and why.

**P2 confirmation round.** When the last round has no P0/P1 but open P2s
(score 4):
1. Fix each open P2 (smallest fix). Decline one only with evidence that it is
   wrong, or as a follow-up that "Fix now" allows (with its issue); say why in
   its thread and resolve the thread. Push the fixes.
2. If you fixed any P2, pick the reviewers the same way as for a fix round
   ("Who reviews it" above), applied to the fixed P2s: every model that is the
   only finder of a fixed P2 is included, and each remaining P2 goes to the
   cheapest of its finders, preferring a reviewer already included. Each
   reviewer confirms only the P2s assigned to it. So if one model found all the
   P2s that are left, one reviewer checks them all; if two models found separate
   P2s, each checks its own. Use the same model and options as in round 1.
   Brief (one per reviewer, listing only its P2s):
   ```
   Crossfire run: <run id>
   Confirmation only. Do not edit, commit, push, comment on PRs, or start subagents.
   Repo: <abs path>  These P2 findings were fixed since round <K> (<sha7>):
   <id: title, file:line, the fix in one line> ...
   See: git diff <round K sha>..HEAD
   For each id, confirm only whether the diff resolves it. Do not review anything else
   and do not report new findings. If a fix is incomplete or breaks the code it touches,
   say so for that id.
   Reply with only this JSON:
   {"resolved":["S3"],"still_open":[{"id":"S4","reason":"..."}]}
   ```
3. Mirror the result as the next round, with its reviewers in `--confirmers`
   (and any coverage reviewers of this round in `--coverage`): `resolved` lists
   the confirmed and the declined ids; open findings are the `still_open` ones.
   No open findings means 5/5 and the approval, if coverage is complete.
4. If a P2 is still open, fix it once more and confirm once more, or decline it
   with a reason. At most 2 [`confirmation_rounds`] confirmation rounds; then decline what is left as a
   follow-up (with its issue), mirror, and report it.
5. If you declined every remaining P2 and fixed none, no reviewer is needed:
   mirror a round on the same head with those ids under `resolved` and a note
   that names them as follow-ups.

## 6. Stop and report

Done: the last round is 5/5 on the current head (in PR mode the bot approved
it), every round 1 reviewer reviewed the final code (coverage), and you have no
P0/P1 concern of your own. In local mode nothing checks coverage for you: count
it with `git diff --shortstat` per reviewer, as in step 5, before you stop. Stuck: a P1 stays disputed after
two replies, a P0 is disputed, or the user chose to stop at a convergence
guard, 4-round checkpoint or common-sense question; show both sides in 2-3
lines each and let the user decide. Merge with follow-ups: the user chose it at
one of those questions; file an issue for each open finding and link the
issues in the report and in the PR body.

In local mode, do not push unless the user or the shipping skill asked.

Report: rounds (fix, coverage and confirmation), reviewer models with their
reasoning levels, final score, any coverage gap approved with `--accept-stale`
and its reason, every P0, fixed and declined findings with reasons
(each follow-up with its issue link), every `narrowed` finding with what users lose,
diff size before and after, and whether the PR mirror posted.

**Review records (only when the config sets `record_dir`).** They let the
user compare reviewer models over time. Do not write them by hand: every
`crossfire round` adds its round to `<record_dir>/<repo>-pr<N>.json` (the
reviewers, the findings with their finders and outcomes, the score, and the
token counts of the `--run` sessions). The result shows the file as `record`;
a write failure is only a warning. In local mode there is no mirror, so after
step 3 of each round run `crossfire record` with the same arguments, but
`--branch <branch>` instead of `--pr N` (file `<repo>-<branch>.json`). Every
round must be recorded, including confirmation rounds and a round that only
declines the last P2s.

**Missed findings (only when the config sets `miss_watch`).** When a round
resolves a finding as `fixed` or `narrowed`, and the watched model reviewed the
round that found it but did not find it, `crossfire round` (or `record`) sends
one event to the webhook in the `url_file` (P0/P1 by default) and lists it in
`miss_events`. It is used to improve that model's review method. You do not need
to do anything; never print or copy the `url_file`.

In the report, add one line per model: the P0/P1 count it found, its unique
P0/P1 count, its P2 count, the P2s you declined, and its review time.
