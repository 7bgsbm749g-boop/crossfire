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
prints JSON; check it. It can fail in two ways:
- **A failure** (GitHub, the network, sign-in): report the error and continue
  the loop. The mirror never blocks review.
- **A refusal** (the error is `crossfire: not posted: …`, `crossfire: not
  approved: …` or `crossfire: not recorded: …`): the command enforces a rule
  of this skill. Do what the message says. Never work around it: do not change the round number, the reviewer lists, the ids or
  the severities to get a round accepted, and do not skip the mirror.

**Config.** At the start, run `crossfire config --repo-dir <repo under review>`.
It prints the reviewers, the strategists and the limits: built-in defaults, then
the user's `~/.config/crossfire/config.json`, then the repo's
`.crossfire.json`. The limits below name their config key in brackets.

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
  blocks the PR's main use case; an error or status text; a docs sentence; a
  missing test; or a real bug in code that the change did not add or touch,
  when the changed code uses that code (a P0 there stays a P0, and a bug that
  the change makes reachable is rated as the change's own). Merge is not
  blocked, but approval waits for the P2 confirmation round (step 5).
- **Not a finding**: a preference between designs that both work and meet the
  requirements, style, theory, "what if", unsupported versions or setups,
  out-of-scope paths, and process rules applied to old code. Drop these. A
  real bug in code that the change does not use is not part of this review:
  it gets an issue, and "Fix it" says who fixes it.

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
no source shows) makes the finding P2 at most. "Supported"
needs a named setup and the steps a user takes to reach it, not only "it is
possible".

The **kind** of input must be real, not its exact values. If the real data
shows that a kind of input occurs (two payments of the same amount in one
month, the same path in another letter case), an example of that kind with
other values is real. Before you call an input invented, check it against the
real data and the sources that the brief names. A finding that breaks what the
PR is for on a real kind of input is P1, also when it looks like an edge case.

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
- When only P2s are left (score 4), fix them and run a **P2 confirmation
  round**. It checks only that the P2 fixes work. When it confirms every fix
  and finds nothing else, the score is 5. Step 5 ("P2 confirmation round")
  says what follows a fix that it does not confirm and a new finding.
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
  brief carries them. They change only when the user changes them. A finding,
  a fix, a plan or a rethink adds no requirement: mark where each line of the
  list comes from.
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
- **If every fix you can find narrows a requirement,** first check if the
  requirement is past a bound ("The bounds of the problem"): the data cannot
  give it, or it cannot hold together with another requirement. If it is, that
  section says what you do. If it is not, ask the user with the question tool: show the requirement, the finding, the narrowing and what users
  lose. Without a yes, keep the requirement: disagree with evidence, or move the
  finding to a follow-up that waits for the user's decision (a P0 goes to the
  user in any case). With a yes, give
  the finding the outcome `narrowed` (step 4), so the PR card shows what users
  lose.
- **Narrow only your own code.** "Simplify", "revert", "delete" and "narrow" in
  the rules below apply to code that review rounds added (guards, locks,
  caches, flags, special cases), never to behaviour the user asked for.

## The bounds of the problem

Some problems have no complete answer. A review loop on such a problem does
not end: each fix is right for the case that was reported and wrong for a new
one, and in each round the reviewers find that new one. More rounds, a
cleverer rule, or one more rethink of the same design do not help. The way out
is to see where the problem ends, to say so, and to work inside that line.

This is the most important check in a loop, and it is yours. Do it before
every fix from round 2 on. Do not wait for a rethink.

**A problem is at its bound when one of these is true:**
- **The data cannot decide it.** Two different situations give the code the
  same input, so no rule is right for both. Example: after a rebase, the two
  diffs of a change list the same lines in the same order when the author
  moved a block and when nobody moved one.
- **The requirements cannot all hold.** Two of them ask for opposite results
  in one case ("never count too low" and "never ask for a review that is not
  needed").
- **A requirement is not the user's.** It came from a finding, a fix or a
  plan, and the user's request is met without it. A finding can show that the
  change fails at what the user asked for. It cannot add to what they asked
  for.

**Signs.** Two of these are enough:
- one part of the change gets new findings round after round, and each fix
  adds a rule or a special case to it;
- the fix for one finding breaks the fix for an earlier one, or two findings
  ask for opposite results;
- the findings use inputs that someone constructed, and no real case failed;
- you cannot say what that part does in two sentences;
- the fixes have added more code to that part than the user's request needed.

**What to do.** Do not write the next fix. Do this, in order:
1. **Say the bound** in one or two plain sentences: what the code can decide
   or do, what it cannot, and why (the two situations that give the same
   data, the two requirements that cannot both hold, or where the requirement
   that is not the user's came from).
2. **Choose the side.** Everything past the bound gets one simple rule, on the
   side where an error costs least: refuse, ask, count high, do one more
   check, or do what the software did before the change. Draw the line far
   from the edge. A line that needs a rule for each case is not a bound.
3. **Cut back to it.** Remove the code and the tests that tried to go past the
   bound.
4. **Write it down** where users and reviewers read it: the project's docs,
   a "Bounds" section in the PR body, and the `Known bounds` line of every
   later brief.
5. **Push back.** Answer each open finding of that part in its thread, with
   the outcome that says what happened. A finding whose harm the cut ended is
   `fixed`. A finding about a case that stays past the bound is `declined`:
   "Past the bound: <the bound>. <what the software does there, and what that
   costs>." It gets no fix, no issue and no follow-up, and nothing of it
   stays open.

A commit that sets or changes a bound is a design change: the whole round 1
panel reviews it (step 5, "Who reviews it", item 4).

A bound is a fact about the problem. It is not a way to end a review:
- It has a reason that a reader can check: the two situations, the two
  requirements, or the finding, fix or plan that a requirement came from.
- Inside the bound the user's request is met, and every real finding is fixed
  ("Fix it").
- The side that you chose is the safe one, and you say what an error there
  costs.
- A reviewer may dispute a bound, one time, with evidence: a real input
  ("Real input") that the software gets wrong on the side that costs most, or
  data that decides the case with one simple rule. If the evidence is right,
  move the bound. If you do not agree, a rethink decides it. More constructed
  cases past the bound are not evidence.

**When the user's request itself is past the bound** (the data cannot give
what they asked for, or two things that they asked for cannot both hold): do
not loop, and do not hide it. Build the part that can be done, on the safe
side. Tell the user at once, in plain words (in T3 with `send_to_user`): what
they asked for, what cannot be done and why, what the change does in its
place, and what would make the rest possible (other data, or a requirement
that they change). Then go on; do not wait for an answer. Ask ("Asking the
user") only when no side is clearly the safe one, so that the choice between
two of the user's own requirements is theirs.

## Rules that stop runaway loops

A review loop goes wrong in a few known ways: each fix brings the next finding,
confirmation rounds keep finding new things, or the fixes grow larger than the
change. The most common cause is a problem at its bound: check that first,
yourself ("The bounds of the problem"). The implementer inside the loop is the last to see it, and the user
cannot judge it from a question. So the command watches the loop, and a
**rethink** by two strong models, each with a fresh context, decides how you
go on. The user is told, not asked. A rethink does not decide when the review
ends ("How a review ends" below).

- **Stable findings.** A finding keeps its id and severity unless its code
  changed or the reviewer gives new evidence. Reviewers must not re-rate
  unchanged findings. A severity that the user gives is final: use it in the
  ledger and on the card.
- **The review method does not change during a loop.** The severity rules, the
  briefs, the reviewers and the kinds of round stay as this skill gives them,
  from round 1 to the end. Never narrow a brief, tell a reviewer to report
  less, drop a reviewer, lower a severity or rename a round to make a loop end.
  A rethink checks the findings as well as the design and the fixes. A
  reviewer can mistake a preference for a defect. Record why the current
  choice works in the ledger. Reopen a declined preference only with new
  evidence of a defect or an unmet requirement. Reviewers can still dispute
  a bound with evidence ("The bounds of the problem").
- **What the user says.** An answer from the user applies to the question that
  was asked, on that PR. "Continue" means: do the next step. It never turns off
  a limit, a refusal of the command or a rethink, on this PR or on another.
  When the user corrects one thing (a severity, a fix, a brief), apply that
  correction and keep every other rule.
- **A finding in the previous fix.** If a P0/P1 is in code that the previous
  round's fix added, do not add another guard: simplify or revert the previous
  fix (your own code, never a requirement).
- **A variant** of a fixed finding (the same code or rule, a new input that
  gets past it) is P2 unless it has a real input (see "Real input").
- **A rethink, not a question.** Do not ask the user whether to continue. When
  one of these holds, start no fix and no review, and run a rethink ("Rethink"
  below):
  - **Not converging:** 3 [`convergence_guard`] rounds in a row each left a
    P0/P1 open, and the third has as many as the first, or more.
  - **P2 loop:** 2 [`confirmation_rounds`] rounds that each followed a 4/5
    score left a finding open, either a new one or an unconfirmed fix.
  - **Long loop:** after 4 [`checkpoint_every`] rounds of review and fixes, a
    P0/P1 is still open.
  - **Same weakness:** 2 [`same_weakness`] fix rounds on one weakness (one
    finding and its variants) did not end it.
  - **A bound that you cannot settle** (check the signs before every fix from
    round 2, "The bounds of the problem"): you see the signs but cannot say
    the bound; a reviewer disputes a bound and you do not agree; or findings
    come back to a part of the change where a bound is already set.
  - **The user** asks why the loop is long, or says that the approach is wrong.

  The command computes the first three from the posted rounds. The results of
  `crossfire round` and `crossfire status` have `loop.trend` and
  `loop.rethink` (`due`, `after_round`, `reasons`), and `crossfire round`
  refuses the next round until the rethink is recorded. The last three are
  yours to see. All counts start again after a rethink. A 5/5 score also
  resets the three automatic counts. The next review has no P2 fixes to
  confirm. A rethink that is due after earlier rethinks runs in the same way.
- **How a review ends.** A review is done when its last round is 5/5 and the
  gate passes ("Score, gate and approval"). Until then it goes on: a fix round
  while a P0 or P1 is open, a P2 confirmation round while only P2s are open.
  There is no hard cap: no number of rounds or of rethinks ends a review. Only
  the user ends a review below 5/5: they choose to merge with follow-ups, or
  to stop. A rethink changes how you go on. It never ends the review, and it
  sets no rule that ends it later. If a verdict, a plan or a debate reply has
  such a rule (a last round, a number of rounds, "stop if the next round finds
  a P1"), that part has no force: build the rest of the plan and go on.
- **P2s never start a fix round.** They end in the confirmation round: fixed and
  confirmed, or declined with a reason.
- **Fix it; do not leave it for the user.** A finding that is left as a
  follow-up costs the user a new request later. The fix costs you little now.
  So fix in this review every real finding, P2s included, that is in this
  change's code or in code that the changed code uses:
  - also when the fix is large or needs a new design (for a P2, see "A P2 gets
    no new mechanism" below). The coverage rule
    (step 5, rule 4) then says who reviews it: each round 1 reviewer that is
    over the line limit, and the whole round 1 panel for a new design. The
    size check (step 3) still applies: look for the smaller fix first;
  - also when no source shows its input. For guessing code, "Best-effort
    guesses" still applies: remove what the wrong guess exposes, or refuse
    the unsure input. Do not add a rule.

  **A P2 gets no new mechanism**, unless the user's request needs it. A
  mechanism is a part that runs by itself, makes work wait or keeps state, and
  that the change did not have in round 1: a queue, a quota, a background job,
  a reservation, a cache, a setting, a stored field. It has bugs of its own,
  also P1s, and the next rounds find them. Correct, simplify or remove code
  instead. A test, a text and a check of a value or a size are corrections. If
  only a new mechanism ends the P2, decline it: say in its thread and in the
  report what the software does without the mechanism and what that costs. That
  is an answer to one finding and sets no bound. Check the severity first: a
  finding that is a P0 or P1 by the definitions, or that would be one if this
  change had caused it, is fixed also when that needs a new mechanism.

  A real finding leaves this change as a follow-up only when:
  - the user chose it (in the request, or as the answer to a question);
  - every fix narrows a requirement and the user has not agreed ("Keep what
    the user asked for");
  - the fix does not belong in this change: the bug is in code that the
    change does not use, in vendored, generated or third-party code, or
    outside this repository.

  "The change did not touch that code", "the fix needs its own review" and
  "no real case was seen" are not reasons.
  A finding past a known bound is another matter ("The bounds of the
  problem"): it is declined with the bound as its reason. It is not a
  follow-up, and nothing of it is left for the user.
  In PR mode, file a GitHub issue for each follow-up before the merge: id,
  severity, what goes wrong for users, file:line, and a link to its review
  thread. A finding that has no thread (the card marks it "outside the diff"
  or "inline comment refused", or it marks it "inline comment not found" and
  the result has no `url` for it) gets a link to the score card that lists it.
  If the result warns that the threads could not be read, run
  `crossfire status` first: a finding that it lists has a thread, and that
  `url` is its link.
  A finding that is on no card (you did not mirror it: a bug in code that the
  change does not use) gets a link to the PR and the reviewed commit. In both
  cases its details go in the issue. Link the issues in the PR body and the
  report. A follow-up with no issue is lost after the merge.
  **A follow-up is still your work.** What you do next depends on the flow:
  - The shipping skill, ship: after the merge and the release, fix each
    follow-up in its own change, without a new request (its step
    "Follow-ups").
  - The shipping skill, slip: nothing merges. Prepare each fix now, as its
    own PR on top of this change's branch, and take it to ready to merge.
  - Crossfire ran alone: you may not start new work unless the user allowed
    it. Put the follow-ups first in the report. The user starts them.

  That is also so when the user chose to merge with follow-ups: that choice
  moves the fixes out of this change, and they stay yours. Three kinds wait
  for the user in each flow: a finding that the user said to leave unfixed or
  to fix later, one whose fix needs the user's decision on a requirement, and
  one whose fix needs access that you do not have (another repository,
  production, third-party code). Say which findings wait, and for what, in the
  question and in the report.
- Prefer deleting code that review rounds added over a new lock, cache, helper,
  option or flag. Never delete or narrow a requirement to end a finding. Do not
  agree just to end the loop. If review grew the diff, cut first.

## Rethink

A rethink is one study of the whole loop by two **strategists**: strong models
from different companies, each with a fresh context, that made none of the
fixes and none of the reviews. Its job is a view from outside the loop: where
the problem ends ("The bounds of the problem"), and the smallest change that
meets the user's request inside that bound. It is not a search for a better
rule for the code that loops. If the strategists agree on how to go on, you act
on their verdict without asking the user. If they do not agree, they debate. They do not decide when the review ends ("How a review ends"): if
they think that it should end below 5/5, that is advice, and the user decides.

**When.** As soon as a reason in "A rethink, not a question" holds: before the
next fix, not after one more try. Reviews that already run may finish.

**Who.** Always two strategists, so that no single model decides. Run
`crossfire probe --only strategists` first (step 2, "Probe first"). Take the
first two entries of the config's `strategists` that are ready, each with its own
model and settings; further entries are reserves, in list order. Start the two
at the same time, with the same brief. Neither sees the other's reply. Start
them with the runners of step 2. For `t3`: `delegate_task` with the `t3` object
as `target`, `role: "research"`, `mode: "async"`; keep each task's thread id
for the debate, and set the 5-minute deadline (step 2). A strategist that does
not start has failed: start it once more, then give its seat to the next one.

A seat that no configured strategist can fill (none is configured, no usage is
left, the model is not available) goes to:
1. the strongest model available that is not in the other seat, at its highest
   reasoning effort. Prefer a company other than the other seat's, and a model
   that is not your own and not the one whose findings make the loop;
2. if no other model can run: a second, separate run of the other seat's model,
   in a fresh context.

Say on the card and to the user which strategist was replaced, by which, and
why. On the card that is in `--by`. When the user decided, `--by` is only
`the user` ("Record it"): then it is in the `by` of that strategist's entry
in `positions`, for example `"Model C (max), in place of Model B (xhigh): no
usage left"`. If no strategist at all can run, do not decide alone: start no
fix, and ask the user ("Asking the user"): the options are to go on with your
plan, to merge with follow-ups, and to stop. Record the answer as the rethink
("Record it", `--by "the user"`): say in `diagnosis` that no strategist could
run, and leave out `agreement` and `positions`.

**Material.** The strategists read the loop's evidence folder (step 3): every
round's raw reviewer replies, briefs and ledgers, and every test or probe you
ran on a finding. In PR mode, add the output of `crossfire status`. Do not
summarise the rounds for them, and do not give them your plan or your view of
the cause: a strategist that gets your plan tends to confirm it, and your view
is what they check.

**Brief.**
```
Rethink of a review loop. You judge the loop as a whole, not one finding.
Read-only: do not create, edit or delete files, do not commit or push, do not comment on PRs, do not
start subagents. You may run commands that change nothing (git, grep, the tests, a one-line script).
Repo: <abs path>  Base: <sha>  Head: <sha>  PR: <link, or the branch>
The request, in the user's own words: <the task or issue, and each message about this change and about this loop, copied whole>
Requirements that the implementer works to: <one per line, each marked: from the user / from a finding / from a plan or a fix>
The loop: <loop.trend> · why the rethink is due: <loop.rethink.reasons, or your reason> · <the kind and score of each round>
Known bounds: <each bound that is already set, in one line, or "none">
Rethinks so far: <"none", or for each one: after which round, by whom, the verdict, what was built after it, and the lines that it added and removed>
Evidence: <folder> holds each round's raw reviewer replies, briefs and ledgers, and the probes.
Real data to test against: <path, or "none">

The implementer is inside the loop and no longer sees it. You are not asked for a better rule for the
code that loops. You are asked where the problem ends, and for the way out.
Answer in this order:
1. The request. Say in one or two sentences what the user asked for. Which of the listed requirements
   are the user's, and which came from findings, fixes or plans?
2. The loop. Which part of the change do the findings come back to? Give the counts per round: new
   real bugs, variants of an earlier finding, bugs in an earlier fix, findings with a constructed
   input. How much code did the fixes add to that part, against what the request needed?
3. Check each objection. If the reviewer just prefers another design, show why the current choice
   works and meets the requirements. List the ids to decline in the plan. Reopen a declined
   preference only with new evidence of a defect or an unmet requirement. If only preferences
   remain, give "continue" with no edits and name the round due. In that case skip items 4 to 6.
   For the remaining findings, say what the code can decide from the data that it has, and what it
   cannot decide at all (name two situations that give the same data). Say which requirements cannot
   all hold. A fix that costs much is not a bound. If the loop is at no bound (the findings are
   separate real bugs, each with a real input), say so: the verdict is "continue", you say in "plan"
   which round is due, and items 4 to 6 do not apply.
4. The way out, at a bound. Start from the smallest thing: that part removed, or as it was before the change.
   Add back only what a real input needs. Give one design that meets the user's request inside the
   bound, with one simple rule for everything past it, on the side where an error costs least, and
   say what such an error costs. Say what is deleted. A P2 gets no new mechanism (a queue, a quota, a
   job, a setting), unless the request needs the mechanism or the P2 would be a P0/P1 if this change
   had caused it. A plan that adds rules for cases past the bound is not an answer. If a real input
   shows that a bound is too narrow, the plan may add what that input needs, and no more. If an earlier rethink added to that part, say what it got wrong.
5. For each remaining finding, mark it inside the bound (fix it), past the bound (push back; give the
   one-line reason), or evidence that a bound is wrong.
6. If the request itself is past the bound: say which part of it can be done, and what would make
   the rest possible (other data, or a requirement that the user changes). Say if one side is clearly
   the safe one. If none is, the user must choose: that goes in "narrows".

Rules: ground every claim in a file, a line or a command you ran, and cite it. Where two designs
differ, measure them on the real data; do not argue. If you cannot run a measurement, give the exact
command: the implementer runs it and sends you the output. Do not propose to weaken the review
(fewer reviewers, a narrower brief, lower severities). A bound is
not a weaker review: it is a fact about the problem, with a reason that a reviewer can check. If a
P0 is open, say so first.
You do not decide when the review ends, and you set no rule for that (no last round, no number of
rounds, no "stop if the next round finds a P1"). The review goes on until its last round is 5/5,
unless the user ends it. If you think that the change should merge with findings open, or should
stop, give that verdict: it is advice to the user, who decides. Then "plan" still says what to do if
the review goes on.

Your reply is the report: nobody reads files you leave behind. Reply in plain English, at most
about 1,200 words, with each measurement and its command, and end with only this JSON:
{"verdict":"continue|change-approach|merge-with-follow-ups|stop",
 "diagnosis":"what keeps the loop going and why, including any bound",
 "plan":"which objections to decline and why, what to delete or build if needed, the rule past any bound, and the next round",
 "narrows":"a requirement that the plan takes away from and that needs the user's yes, and what users lose; empty if none (a part of the request that is past a bound, where the plan takes the safe side, is in diagnosis and plan, not here)"}
```

Save each whole reply in the evidence folder. If a strategist gives a command
that it could not run, run it and send the output, unchanged, to both.

**Compare.** The strategists **agree** when they give the same verdict and
their plans lead to the same code and decline the same objections. A difference
of wording or of detail is not a disagreement. If you are not sure, they do
not agree. Do not pick a side, and do not mix the two plans yourself.

**Debate** (only when they do not agree). Give each strategist the other's
whole reply, unchanged and with nothing of your own, and these lines:
```
Another strategist studied the same loop and recommends something else.
Its reply: <the whole reply>
Check its claims against the files and the real data. Measure where you can.
Reply with: what it has right that you missed; what you still hold, and the evidence; your position
now. You may keep your plan, take its plan, or propose a joint plan that uses parts of both.
Change your position only for evidence, never to end the debate.
End with only the same JSON as before, with these keys added:
 "agree": true|false   (is your position now the same as the other strategist's latest position?)
 "open": "the evidence that would settle what is left; empty if nothing is left"
 "final": true|false   (true if you see no way to agree)
```
Keep each strategist's context. In T3, send the lines to that strategist's own
thread with `t3_thread_send` and wait for the reply. With a `command` or
`native` runner, start it again with the brief, its own last reply and these
lines. One exchange is one such message to each strategist, at the same time.
After each exchange, compare again with the newest replies.

Only the strategists end a debate. You never do, and no number of exchanges
does. It ends when:
- the newest replies give the same verdict and plan, their first one or a new
  joint one: they **agreed after a debate**;
- both set `"final": true`: they **did not agree**.

Until then, send the next exchange, also when the two changed sides and their
newest plans still differ. One line is added in these cases; the first one
that holds applies:
1. One strategist set `"final": true` and the other did not. Send the next
   message only to the other one, with:
   `The other strategist's position is final. Take its plan as it is ("agree": true), or give your own final position ("final": true).`
2. 3 [`debate_rounds`] exchanges, or a multiple of that, brought no end. Send
   both:
   `<N> exchanges have not ended this debate. Name the new evidence that the last exchange brought. If it brought none, the debate is at its end: set "final": true.`

**Act on the verdict.** An agreed `continue` or `change-approach` binds you.
If you have evidence that a claim in it is wrong, send it to both strategists
once; they decide.
For either verdict, apply the P0 and P1 dispute rules first. Record agreed
preferences as declined with the evidence in the ledger (step 3).
- `continue`: fix any real bugs. If only preferences remain, keep the code as
  it is. Run the round due from the last score (step 5).
- `change-approach`: build the plan, in the order of "The bounds of the
  problem": delete what is past the bound, write the bound down (the docs, the
  PR body, the `Known bounds` line of the briefs), and push back on the
  findings past it. Write the plan's acceptance test first, if it names one.
  Before the next round, check that what the plan deletes is gone
  (`git diff --stat <base>`). The
  next round has coverage reviews of the new code from the whole round 1 panel
  (step 5), together with what was due: the finders' re-check of a fix round
  if a P0/P1 was open, the confirmers of the P2 fixes if only P2s were open.
  A coverage review is a full review of the changed code, so this is never a
  fix round that P2s started.
- `merge-with-follow-ups` or `stop`: the strategists advise to end the review
  below 5/5. That is the user's decision, never theirs and never yours. Ask
  ("Asking the user") with their advice and their reasons in two or three
  lines. The options are to go on with the strategists' plan, to merge with
  follow-ups (each open finding gets an issue; "Fix it" says what you do with
  them next in this flow, and which ones wait for the user), and to stop. Do
  not start a fix while you wait. Record the user's decision as the rethink
  ("Record it"). With no answer, the change stays as it is, unmerged, and you
  report (step 6).

**No agreement.** The user decides. Ask ("Asking the user") with each
strategist's final position in 2-3 lines and its strongest evidence, what both
agree on, and the evidence that would settle the rest. The options are each
strategist's plan, and to stop. Do not start a fix while you wait.

**Record it.** Write the verdict JSON to a file, with `"agreement"`: `agreed`,
`agreed-after-debate` or `not-agreed` (no `agreement` when no strategist could
run). When the user decided (the strategists did not agree, they advised to
end the review below 5/5, or none could run), the verdict is the user's
decision, and `"positions": [{"by": "<model (effort)>", "position": "<its
final verdict and plan, one line>"}, ...]` gives the side of each strategist
that ran. The command records `merge-with-follow-ups` or `stop` only with
`--by "the user"`: from the strategists it is advice, and the command refuses
it. Then run
`crossfire rethink --repo OWNER/REPO --pr N --after-round K --head <sha> --by
"<the strategists with their effort>" --input <file>` (`--by "the user"` only
when the user decided; local mode: `--branch <branch>` in place of `--pr N`). It
posts a rethink card on the PR, adds the rethink to the review record, and
lets the next round through. The first verdict recorded for a round stays: a
second run for the same round changes nothing and says so. Record every
rethink, also one whose reason was yours to see.

**Tell the user.** Send 5-10 plain lines (in T3 with `send_to_user`): why the
rethink ran, any preferences declined and why, any bound it found and why,
what the change does past it and what that costs, any deletions, whether the
strategists agreed (at once, or after a debate, and what changed in it), and
what you do now. No shorthand and no ids without their meaning: the user did
not see the rounds. Do not wait for an answer.

**Ask the user only when:**
- the strategists did not agree after their debate;
- the strategists advise to end the review below 5/5 (`merge-with-follow-ups`
  or `stop`), or no strategist could run;
- the plan narrows a requirement (`narrows` is not empty). Show what users
  lose. Without a yes, keep the requirement. A part of the request that is
  past a bound, where the plan takes the safe side, is not in `narrows` and
  needs no yes: tell the user what they get in place of it, and go on ("The
  bounds of the problem");
- a P0 is disputed, or a P1 stays disputed after two replies. A dispute about
  a bound goes to a rethink first ("The bounds of the problem").

A loop that comes back after rethinks is not a reason to ask, and not a reason
to stop: run the next rethink when it is due, and go on. When the findings
come back to a part that a rethink already rebuilt, add this to the next brief:
`Check for preferences first. If the same problem at a bound remains, move the bound back by removing that part or restoring its earlier behaviour, unless a real input needs more.`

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
Trend: <loop.trend from the round's result: P0/P1 per round: r1 <n>, r2 <n>, ...>
Requirements: all kept / narrowed with the user's yes: <ids and what users lose> / past a bound: <what is not done; the Bounds line says why>
Bounds: none / <each known bound in one line: what cannot be done, and what the change does there>
Converging on: <what the fixes are moving toward, one line>
Rethink: not due / due, because <reason> / done after round <K> by <models>: <verdict>,
  agreed / agreed after a debate / not agreed, the user decided
Next: <what you do now, one line>
```

The card informs; it does not ask. If "Converging on" is "handling more
invented inputs", the problem is at a bound: do that check now ("The bounds of
the problem"). Where the command computes
the loop (`loop` in its results), it decides from the trend: do not read a
rethink into the trend yourself. In local mode with no `record_dir`, apply the
three counted rules of "A rethink, not a question" yourself.

## Asking the user

Crossfire asks rarely: a loop that does not end goes to a rethink, never to a
question. The questions that remain (a disputed finding, strategists that did
not agree, strategists that advise to end the review below 5/5, a fix or a
plan that narrows a requirement, a coverage gap) use this format. The user often sees only the question dialog, much
later, without the conversation. The dialog alone must let them decide. Use
the question tool (`AskUserQuestion` in Claude Code, `request_user_input` in
Codex).

The question text, in this order:
1. The PR link (or repo and branch), the round number and the score now:
   "<repo>#<N>, round <K>, score 3/5".
2. Why you ask, in one line: the case from the list above. If a rethink ran,
   add who did it, what they found, whether they agreed and the verdict, in
   two or three lines.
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
  open and why (each one needs a reason from "Fix it", and gets an issue);
  what you do with them next; and the release, if shipping.
- What you do next with the findings that stay open depends on the flow
  ("Fix it"). Promise only what this flow does:
  - ship: you fix each one after the merge and the release, in its own
    change, with no new request;
  - slip: nothing merges, and you prepare each fix now as a PR on top of this
    branch;
  - crossfire alone: each issue waits for the user's request, unless the user
    allowed you to start new work.

  Name each finding that waits for the user in every flow, and say for what.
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

Example (the ship flow):
```
akdbx#177, round 6, score 3/5 (1 P1, 2 P2). I ask because only you end a
review below 5/5. The rethink after round 6 (Claude Opus 5.6 and GPT-6.3
Astra, both xhigh) found that the real Windows test passes and that rounds 4-6
only found edge cases of earlier fixes. They agreed at once, and they advise:
merge with follow-ups.
- F52 (P1): when a user reruns setup with the same path in other letter case,
  the broker restarts and the user must unlock the vault again.
- F53 (P2): docs/windows.md gives a relay command that fails in Windows
  PowerShell.
- F54 (P2): if the first setup stops halfway, a rerun can lose the custom relay
  URL.
I recommend the first option, as the rethink does: no real input failed in the
last three rounds, and each fix so far brought a new finding.
Which way do you want to finish?

> Merge now at 3/5, all three as issues (Recommended)
  No more changes. I file an issue for each. The PR merges without the bot's
  approval, with F52 (P1) open: users who rerun setup with other letter case
  must unlock again. After the merge I fix each issue in its own PR, without
  a new request from you.
> Fix all three in fix round 7, merge if it ends at 5/5
  Fix F52, F53 and F54. GPT-6.3 Astra, which found them, re-checks them and
  reviews the changed code; it can report new findings. If the round ends at
  5/5, the bot approves, I merge when CI is green and release v0.82.0. If it
  finds a new P0/P1, the review goes on with the next fix round.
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

**Stacked PRs** (the base of a PR is the branch of another PR). Review the
stack from the bottom up, one PR at a time. Start round 1 of a PR only when
the PR below it is at 5/5, and rebase onto that final head first. A fix in a
lower PR changes every PR above it: reviews that run at the same time then
read code that is already old, and each rebase brings code that no reviewer
saw. Review them at the same time only if the user asks for that.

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

**Probe first.** Directly before you start any reviewer or strategist, run
`crossfire probe --repo-dir <repo> --only reviewers` (or `--only strategists`).
It asks each model for a one-word reply and takes at most 90 seconds. Start
only a model that is `ready`. One that is `failed` (no usage left, not signed
in, no reply) cannot run now: do not start it to see if it works; give its place to the next one
at once, and quote the `reason`. For `unknown` (no `command` runner), the
5-minute check below is the only test. An earlier message in the conversation
that says a model has no usage left counts too: probe, never wait and see.

**A reviewer that did not start is not a review.** This holds for strategists
too. A `t3` task that is still
`starting` after about 5 minutes, a command that ends with no JSON, or a
reviewer with no reply after 30 [`review_minutes`] minutes has failed. A
reviewer that never starts sends no notice, so nothing wakes you. Every time
you start reviewers (a round, a second try, a replacement), set one deadline:
a single wake-up about 5 minutes later. When it comes, check each pending
reviewer once. A failed one is started again or replaced (below), and that
start sets its own deadline. Never end a turn with a reviewer or a strategist
pending and no deadline set: a PR watch, a CI notice or the completion notice
of another task does not replace it. For those that run, set one more deadline for
the end of the review time. In T3 Code a deadline is `schedule_task` with
`schedule: {"type": "once", "runAt": "<time>"}`, bound to the current thread
(with `sendMode: "auto"` if you wait inside one long turn); in a harness with
background shell commands it is one background `sleep`. A deadline is one
wake-up, never a loop of checks; remove one that is no longer needed. Also check each pending reviewer when you become active for another
reason (a notice, a message from the user). Never say that a review runs
unless its status says so now. Stop a failed reviewer and start it once more. If it fails again (no
usage left, the model is not available, no runner works), it cannot run:
- use the next configured reviewer that can run, in list order, whatever its
  `when`; prefer one whose model is not your own;
- if none can run, use the "No configured reviewers" rule;
- say in the round's note and in the report which reviewer was replaced, by
  which, and why. Do not ask the user which model to use.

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
Known bounds: <"none", or each bound in one line: what the change cannot decide or do, why, and what it does there>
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
     ledger says the user approved it or a known bound covers it.
P2 = real bug that is not reachable (needs an earlier failure, a narrow timing window, a second person,
     an unsupported setup, or deliberate misuse); a wrong display that loses nothing and misleads no
     action and that a reload or retry fixes; a safe refusal (declines, says so, does nothing wrong);
     an error or status text; a docs sentence; a missing test; a real bug in code that the changed
     code uses but that the change did not add or touch (a P0 there stays P0, and a bug there that
     this change makes reachable is rated as the change's own bug; say in the body if it would be a
     P1 had this change caused it).
Real input: a P0/P1 needs an input that is observed (logs, a real service's output), documented (spec,
vendor docs), or one an in-scope attacker would send for a gain. An input you invented is P2 at most.
For guessing code (free-text parsers, matchers, heuristics), refusing when unsure is correct; a finding
is P1 only if the guess acts wrongly on a real input.
A case past a known bound is not a finding: the change does there what the bound says. If you think that
a bound is wrong, report that as one finding, one time: give a real input that the change gets wrong on
the side that costs most, or the data that decides the case with one simple rule.
Report every bug, doubt and open question you think of, also the ones that seem small, rare, unlikely,
old or already handled somewhere. Hold nothing back: each finding is checked before anyone acts on it,
and one you leave out cannot be. Rate each one by the definitions above. Style and design preferences
are not findings. Reopen a declined preference only with new evidence of a defect or an unmet requirement.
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
them, and the same-weakness count uses them.

**Keep the raw material.** Save each round's brief, each reviewer's raw reply
and your ledger in one folder outside the repo (the loop's evidence folder),
with every test or probe you ran on a finding. A rethink reads them.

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
- **A P2 that only a new mechanism ends:** "A P2 gets no new mechanism" ("Fix
  it") says if you decline it.
- **Disagree:** say why with evidence (file:line, test, output). Not for P0.
- **Past a bound:** decline with the bound as the reason ("The bounds of the
  problem"). From round 2, check the signs of a bound before you fix: a part
  of the change that gets a finding in each round is not fixed by one more
  rule.
- **Not a finding:** decline in one line, with the reason. A real bug that
  does not belong in this change is a follow-up with an issue ("Fix it").

Keep a ledger: id, final severity, outcome (`fixed` / `disagree` / `declined` /
`narrowed` with the user's yes / `open`), evidence, and the finders with the
severity each one gave. A finding from CI or from you has no reviewer finder;
note its source. Never guess usage numbers.

**A fix by a subagent.** You may hand a round's fixes to a subagent. The rules
of this skill go with the work. You check the findings first (above), and you
read the diff of the fix before the next round (size check included). The fix
brief carries the requirements, the ledger (each finding marked as a new bug,
a variant or a bug in the fix of round K), and these lines:
```
Fix only the listed findings, each with the most direct change that keeps every requirement.
If a P0/P1 is in code that the previous round's fix added, simplify or revert that fix. Do not add a guard.
If only a new mechanism ends a P2 (a queue, a quota, a background job, a reservation, a cache, a
setting, a stored field), leave it unfixed, go on with the other findings, and report it.
Do not make guessing code cleverer (more rules, more words, more special cases): remove what the
wrong guess exposes, or refuse the unsure input and say so.
Stop and report, without a commit, if the fix of one finding adds more than about 100 code lines,
a new stored field, a new setting or a new design.
One focused test per P0/P1 that fails without the fix. Commit locally. Do not push.
Report per finding: what you changed, the lines added and removed, and what you were unsure of.
```

After fixes, re-run the checks that cover the fixed code (typecheck and the related
tests) and `git diff --shortstat <base>`. Do not re-run full test suites, benchmarks
or simulations after each round unless the project's own rules ask for it: numbers
measured on an earlier commit stay valid unless a fix changes the measured work.

## 4. Mirror the round (PR mode only)

In PR mode every round reviews a **pushed** head, so inline comments point at
commits GitHub has. The rhythm is: push → review → mirror → fix → push → review.
Mirror a round before you push its fixes: its card and inline comments belong
to the reviewed commit.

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
   `--base` is the base of the change at that head; after a rebase it is the new
   base. With it, a rebase between two rounds does not count as changed lines.
   The result's `loop` has the trend and says if a rethink is due ("Rules that
   stop runaway loops"). While one is due, the next round is refused.
2. Fix, commit and **push** the fixes.
3. Answer each mirrored finding in its thread from the user's account:
   `crossfire reply --repo OWNER/REPO --pr N --finding ID --body-file <file> [--resolve]`.
   Write only the reply text. Crossfire adds the signed-in GitHub login and
   the implementing model from the current session, or “Implementing agent”
   if the model is unknown. Leave reviewer credit on the finding and score card.
   Use "Fixed in `<sha7>`" plus one line, or give evidence for a disagreement.
   Resolve only threads you fixed or declined with a reason. Keep replies
   short, factual and polite. Skip filler and apologies. A finding that the
   card marks "outside the diff" or "inline comment refused" has no thread and
   gets no reply. The next card shows only its id as resolved, so write its
   outcome in that round's `"note"`: "S5: fixed in `<sha7>`, <one line>".
   The mark "inline comment not found" says that GitHub did not list the
   comment when the card was written: if the result of the round has a `url`
   for that finding, it has a thread, and you reply there. If the result
   warns that the threads could not be read after the review was published,
   run `crossfire status` before you decide: a finding in its `findings` has
   a thread, and you reply there. A finding that is not there has no thread:
   write its outcome in the next round's `"note"`.
4. Every round posts one score card: open findings, resolved findings and the
   footer. With new inline findings, the card is the body of the review that
   holds their threads. With no open findings (5/5), the card is the body of an
   **Approved** review. Otherwise it is a plain comment. A later round with open
   findings dismisses the bot's earlier approval.

`crossfire status` lists the bot's threads, rounds, `coverage_gaps` and `loop`.

## 5. Next round

**Fix round.** Start one only if the last round had a P0/P1, you answered it (a
fix, a bound, a declined preference or a disagreement with evidence), and no
rethink is due. After a round that left a P0/P1 open, `crossfire round`
refuses a round that lists only
confirmers: the reviewers of a fix round go in `--reviewers`.

Who reviews it. Apply the same finder rules to a P1 declined as a preference
as to a fixed P1, even on an unchanged head. Each P0/P1 you fixed
is re-checked by at least one of its finders:
1. Include every model that is the **only** finder of a fixed P0/P1.
2. For each fixed P0/P1 not yet covered, add the cheapest of its finders: the
   first in the config's `reviewers` order, or, with no configured reviewers,
   the one with the shortest round 1 review time in this PR.
3. A fixed P0/P1 with no reviewer finder (CI or you): the cheapest round 1
   reviewer checks it.
4. Coverage: before you start the round, count for each round 1 reviewer the
   changed lines it has not reviewed: the fix commits of every round whose
   change it did not review, from round 1 or from its last coverage review,
   plus this fix if it will not review it. A reviewer reviews a round's change
   only as one of its `--reviewers` or with a coverage review: a confirmer
   reviews no code, and a later fix review does not clear an earlier miss.
   Count with `git show --numstat <sha>` for each commit, without lockfiles
   (the command does not count them). After a rebase or an amended commit the
   command compares the two diffs of the change (the README has the bound
   of that count). Keep this sum per reviewer in the
   ledger: `coverage_gaps` in a round's result lists only the reviewers that
   are already over the limit.
   Never count `<last round head>..HEAD` across a rebase: that also counts
   what came in with the new base, which is not part of the change. A reviewer
   over about 200 [`new_change_lines`] lines gets a coverage review in this
   round. A fix that
   adds a new design (a new protocol, crypto, auth flow or storage format) gets
   coverage reviews from the whole round 1 panel, whatever its size. So does a
   commit that sets or changes a bound, in code or in docs, together with the
   round that is due: a new limit of the software is a design change. An
   answer that cites a bound that is already written changes nothing.

Use the same model and options each reviewer had in round 1. A P2 never
starts a fix round, and a P2 fix adds no finder to this list (rules 1-3).
Rule 4 applies to every fix, also to a P2 fix: a large one, or one with a new
design, gets its coverage reviews.

Start each reviewer fresh (same runner as in round 1), with the round 1 brief, the
ledger (`fixed:` / `disagree:` / `declined:` with evidence), the same base diff
command, and the diff since the last round. Tell the reviewer: check only the
open ids, the reasons for P1 preferences declined this round and the changed
code. Mark each old id `resolved` or `still open:
<reason>`; new findings only in changed code. For each new finding it adds
`"origin"`: `new` (a separate bug), `variant` (an earlier finding's weakness
with a new input) or `fix` (a bug in an earlier round's fix), and `"of"`: that
earlier id. Also check that each fix keeps
every requirement: a fix that narrows one is a new P1 finding, unless the ledger
says the user approved it or a known bound covers it.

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
If the branch was rebased since that review, `git diff <since sha>..HEAD` also
shows what came in with the new base. Then you list the commits for the
reviewer. `git range-diff <since base>..<since sha> <base>..HEAD` marks each
commit of the change: `=` unchanged, `!` changed, `>` new, `<` dropped.
`<since base>` is the gap's `since_base`; if that is empty, it is the base in
the brief of that round. In place of the `git diff <since sha>..HEAD` part,
give: `these commits, each with git show <sha>: <sha7 and subject of every
new and changed commit>. Dropped since then, each also with git show: <old
sha7 and subject of every dropped commit, or "none">. The branch was rebased:
code that only came in with the new base is not in scope.`
Its findings are normal findings (a P0/P1 starts a fix round). Mirror it with
`--coverage`. Only two cases allow a 5/5 without it: the user agrees to skip it
after you showed the gap, or the reviewer cannot run at all (no runner works,
or its model is not available). Then pass `--accept-stale "<reason>"`: the
card says who did not review how many lines, and why. The command lists a gap
only above the line limit. For a smaller change that needs coverage reviews
(a new design, a bound), write in the round's `note` who did not review it,
and why: the card shows the note.

**P2 confirmation round.** When the last round has no P0/P1 but open P2s
(score 4):
1. Fix each open P2 (smallest fix). Decline one only with evidence that it is
   wrong, because it is past a known bound, because only a new mechanism ends
   it ("Fix it"), or as a follow-up that "Fix it" allows (with its issue); say
   why in its thread and resolve the thread. Push the fixes.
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
   If a P2 fix broke something, that is `still_open` for the id of that fix,
   with the severity it has now. If a confirmer reports something else, check
   it. A real finding goes on this round's card as a new finding, with that
   confirmer as its finder: after a P0/P1 the next round is a fix round, and a
   P2 is fixed and confirmed in the next confirmation round. What is not a
   finding goes under `"declined"` with the reason. Do not change this brief,
   and do not add a wider review to a confirmation round.
4. If a P2 is still open, fix it once more and confirm once more, or decline it
   for a reason in item 1. Do not decline a real finding for any other reason
   to end the loop. After 2 [`confirmation_rounds`] confirmation rounds that
   each left a finding open, a rethink is due ("Rules that stop runaway
   loops"): the command says so and refuses the next round.
5. If you declined every remaining P2 and the head is still the one that
   the last round reviewed, no reviewer is needed: mirror a round on that
   head with those ids under `resolved` and a note that gives the reason for
   each.

## 6. Stop and report

Done: the last round is 5/5 on the current head (in PR mode the bot approved
it), every round 1 reviewer reviewed the final code (coverage), and you have no
P0/P1 concern of your own. In local mode nothing checks coverage for you: count
it per reviewer before you stop, by the rule of step 5 ("Who reviews it",
item 4).

Stuck: a P1 stays disputed after two replies, a P0 is disputed, or the
strategists did not agree. Show both sides in 2-3 lines each and let the user
decide. Stopped: the user chose to stop, or a question about the end of the
review got no answer. The change stays unmerged; report the state, each
rethink and the options. Merge with follow-ups: the user chose it. File an
issue for each open finding and link the issues in the report and in the PR
body. They stay your work: "Fix it" says what you do next in each flow, and
which ones wait for the user. Nothing else ends a review below 5/5
("How a review ends").

In local mode, do not push unless the user or the shipping skill asked.

Report: rounds (fix, coverage and confirmation), reviewer models with their
reasoning levels, each reviewer that could not run and what replaced it, each
rethink (after which round, the strategists, whether they agreed, the verdict
and what changed), each bound (what cannot be decided or done, the side that
the change takes there, and what that costs),
final score, any coverage gap approved with `--accept-stale`
and its reason, every P0, fixed and declined findings with reasons
(each follow-up with its issue link, why it left the change, and who fixes it), every `narrowed` finding with what users lose,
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
declines the last P2s. In local mode the record is also where the command
reads the loop from: `crossfire record` gives the same `loop` result and the
same refusals as `crossfire round`. With no `record_dir`, nothing watches a
local loop for you, and `crossfire rethink --branch` has nowhere to write:
count the rounds yourself, run the rethink when a reason holds, keep its
verdict JSON in the evidence folder, and start the counts again from its
round.

**Missed findings (only when the config sets `miss_watch`).** When a round
resolves a finding as `fixed` or `narrowed`, and the watched model reviewed the
round that found it but did not find it, `crossfire round` (or `record`) sends
one event to the webhook in the `url_file` (P0/P1 by default) and lists it in
`miss_events`. It is used to improve that model's review method. You do not need
to do anything; never print or copy the `url_file`.

In the report, add one line per model: the P0/P1 count it found, its unique
P0/P1 count, its P2 count, the P2s you declined, and its review time.
