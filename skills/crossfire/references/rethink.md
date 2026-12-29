# Run a rethink

Read this when a rethink is due. "Rethink" in [SKILL.md](../SKILL.md) says when
that is and when you ask the user. Step numbers and quoted section names that
are not in this file are in SKILL.md.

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
Rules for P2s: <the skill's texts "P2s never start a round, and a fix round fixes the P0/P1s", "Real input" and "A late P2 needs a real input", copied whole>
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
   Give the code lines (tests and docs not counted) that the plan removes and adds in the part that
   the findings come back to. The plan removes at least as many as it adds there, unless it names
   the user's requirement that needs more. After 18 recorded rethinks, none of the 8 fixes that grew
   the code cleared the P0/P1s in the next round; 6 of the 10 that did not grow it did.
5. For each remaining finding, mark it inside the bound, past the bound (push back; give the one-line
   reason), or evidence that a bound is wrong. Inside the bound, fix each P0/P1. For a P2, the rules
   for P2s (above) decide: fix it, defer it to the follow-up issue, or decline it. A small fix is no
   reason to fix a P2 that they defer.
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
rounds, no "stop if the next round finds a P1"). The review goes on until no P0/P1 is open (4/5 or 5/5),
unless the user ends it. If you think that the change should merge with a P0/P1 open, or should
stop, give that verdict: it is advice to the user, who decides. Then "plan" still says what to do if
the review goes on.

Your reply is the report: nobody reads files you leave behind. Reply in plain English, at most
about 1,200 words, with each measurement and its command, and end with only this JSON:
{"verdict":"continue|change-approach|merge-with-follow-ups|stop",
 "diagnosis":"what keeps the loop going and why, including any bound",
 "plan":"which objections to decline and why, what to delete or build if needed, the code lines it removes and adds in that part, the rule past any bound, and the next round",
 "narrows":"a requirement that the plan takes away from and that needs the user's yes, and what users lose; empty if none (a part of the request that is past a bound, where the plan takes the safe side, is in diagnosis and plan, not here)"}
```

Save each whole reply in the evidence folder. If a strategist gives a command
that it could not run, run it and send the output, unchanged, to both.

**Compare.** The strategists **agree** when they give the same verdict, end the
open P0/P1s with the same code, have the same rule past each bound and decline
the same objections. These are not disagreements: a difference of wording or of
detail, and a difference that is only about a P2 or about an older fault that
no finding names. The rules for P2s decide those: leave that fix out, or, if
the rules let you make it now, take the one with fewer code lines that gives
the same result. If a strategist says that such a point is or causes a P0/P1, it is a disagreement.
If you are not sure, they do not agree. Do not pick a side on the rest, and do
not mix the two plans yourself.

**Debate** (only when they do not agree). Give each strategist the other's
whole reply, unchanged and with nothing of your own, and these lines:
```
Another strategist studied the same loop and recommends something else.
Its reply: <the whole reply>
Check its claims against the files and the real data. Measure where you can.
Reply with: what it has right that you missed; what you still hold, and the evidence; your position
now. You may keep your plan, take its plan, or propose a joint plan that uses parts of both.
Change your position only for evidence, never to end the debate.
Debate only how the open P0/P1s end and the rule past each bound. The rules for P2s in the brief decide
the rest: a fix that they defer, and a fix for an older fault that no finding names, is not in the plan
and is no reason for "agree": false. Name it for the follow-up issue. If you have evidence that such a
point is or causes a P0 or P1, say so: then it is part of the debate.
End with only the same JSON as before, with these keys added:
 "agree": true|false   (on what is debated, is your position now the same as the other strategist's latest position?)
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
A plan is no exception to "P2s never start a round, and a fix round fixes the
P0/P1s": if it tells you to fix a P2 that this rule defers, defer that P2.
- `continue`: fix the real bugs that this rule lets you fix. If only preferences remain, keep the code as
  it is. Run the round due from the last score (step 5).
- `change-approach`: build the plan, in the order of "The bounds of the
  problem": delete what is past the bound, write the bound down (the docs, the
  PR body, the `Known bounds` line of the briefs), and push back on the
  findings past it. Write the plan's acceptance test first, if it names one.
  Before the next round, check that what the plan deletes is gone
  (`git diff --stat <base>`) and that the part did not grow more than the
  plan says. The next round's `loop.growth` gives the code lines, and warns
  if the code grew while a P0/P1 is still open. The
  next round has coverage reviews of the new code from the whole round 1 panel
  (step 5), together with the finders' re-check of the fix round that was due.
- `merge-with-follow-ups` or `stop`: the strategists advise to end the review
  below 4/5. That is the user's decision, never theirs and never yours. Ask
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
end the review below 4/5, or none could run), the verdict is the user's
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

A loop that comes back after rethinks is not a reason to ask, and not a reason
to stop: run the next rethink when it is due, and go on. When the findings
come back to a part that a rethink already rebuilt, add this to the next brief:
`Check for preferences first. If the same problem at a bound remains, move the bound back by removing that part or restoring its earlier behaviour, unless a real input needs more.`
