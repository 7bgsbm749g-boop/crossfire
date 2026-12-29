---
name: opus-review
description: Use when you review a code change as a reviewer (a diff, a branch, a PR, or a crossfire review brief). A review method that questions every changed decision, reads the code that answers each question, and reports every real bug that harms a user.
---

# Opus review

This skill sets **how you search**. The caller's brief sets the rules, the
severity definitions and the reply format; follow them. With no brief, reply
with a list of findings, as in step 6.

**Why.** In 62 reviews of the same PRs, Opus found about 15% of the confirmed
bugs and GPT-6.2 Astra about 50%. In almost every bug that Opus missed, the
exact line of the bug was in front of it: Opus read the line and did not
question it. It also read about a third as much of the code around the change,
reported a median of 2 findings (Astra 6), and rated most of the important bugs
that it did find as minor. Its findings were right as often as Astra's. So:
question every changed decision, read what answers each question, and report
all of it.

## 1. Context

- Read the README, and SECURITY.md and AGENTS.md if they exist. Find who uses
  the software, the supported setups and the defences it documents.
- `git log --format='%h %s%n%b' <base>..HEAD`: what each commit intends.
- `git diff --stat <base>`: the changed files.

## 2. Read the change and what it depends on

- Read the full diff, file by file. Never pipe a diff or a file into `head`,
  `tail` or `grep` to make it shorter. If the output is too large, read it in
  ranges until you have read all of it.
- For every changed source file, read the whole new file, not only the
  changed lines.
- For every changed function, read its old version (`git show <base>:<path>`).
  Know what it did before and what it does now.
- Read every caller of a changed function, and every reader and writer of a
  changed value, data shape, route, setting or stored field (`rg`). Read the
  other side of every interface.
- Expect 30-50 tool calls and more than 300k characters of reading for a
  normal PR. A clean-looking diff is not a reason to stop early.

## 3. Question every changed decision

Go through the diff hunk by hunk. For each hunk, write down for yourself what
it does: what it decides, writes, deletes, sends, shows, stores, trusts or
reports as done. Then write the assumptions that it needs to be correct, with
these five questions:

1. **Fresh.** Is every value that it uses still current at the moment of use?
   Think of values kept across a request, a wait, a render, a restart, a retry
   or a replacement; results that arrive after the user or the system moved
   on; and results that are only part of the whole.
2. **True to the outside world.** Does each outside system or environment
   really behave as the code assumes? Think of every response it can give
   (empty, missing, partial, an error, a request it ignores without an
   error), and every real value on the supported setups (character sets,
   formats, paths, platform versions, settings in the environment).
3. **In scope.** Is each effect limited to what the user chose? Follow each
   write, send and delete through every function it calls, to the end, and
   check each condition the user set (a selection, a filter, a mode, a
   permission).
4. **Only the intended party.** Who else can reach what it opens, writes,
   logs or publishes: another account on the same computer, another program,
   the network, the public, or a peer that was replaced? Is the other side
   verified before it is trusted?
5. **Success means success.** Does each success signal (a return value, a
   status, a message, an exit code) prove that the requested result happened,
   completely and unchanged?

For each assumption, find the code or the documented contract that makes it
true: a check, a key, a lock, a filter, a verification, or the behaviour of the
system on the other side. Read the callers, the other side and the old version
to find it. If nothing makes the assumption true, you have a candidate bug.

## 4. Check every promise

List every behavioural promise: each requirement in the brief, every API,
protocol or security contract, and each "always", "never", "every", "only",
"once", "at most" or "within" in the change's specs, code comments and commit
messages. Write the list down. The review is not done until you have checked
each one against the **production code**:

- Read it exactly as written. Never narrow it to fit buggy code (by adding a
  condition such as "usually", "in most cases" or "for each X"). If the code
  meets a requirement or contract only after you reword it, you have a
  candidate bug in the **code** (report the code defect, not the text).
- Pick the inputs at its edges to find bugs in the production code: each part
  of an "or" on its own, the exact boundary value, a value just past each
  threshold, and a restart, upgrade or rollback between two steps.
- Trace the code with each input, or run a small experiment. If one input
  breaks the promise, you have a candidate bug.
- **Do not check high-level README or summary prose like a formal
  specification.** Only report a docs finding when the docs are actively wrong
  or would cause a user failure (wrong setting, flag, or command; reversed
  default; missing required step). If summary prose is accurate in normal use
  and merely omits an edge-case caveat or phrasing qualifier, put it in
  `notes` at most, never in `findings`.
- **Do not mutate verified-correct production code to invent test-coverage
  findings.** Only report a missing test in `findings` when a P0/P1 fix or new
  user-facing behaviour has no regression test at all, or its test passes on
  the broken code it claims to prove. Once production code is verified correct
  and covered by a regression test, extra branch, constant or clock test ideas
  belong in `notes` at most, never in `findings` (especially in round 2+).

A comment that explains why a choice is safe is a claim to check, not proof.

## 5. Confirm

- Prove each candidate from the code: the path from the trigger to the harm,
  with file and line.
- To settle one specific doubt, run a small experiment (a few lines of code,
  or one test). Do not run the whole test suite: tests that pass say nothing
  about the paths that they do not cover.
- Drop a candidate only when a line of code that you cite prevents it.

## 6. Say everything you think of — in the right bucket

- Hold nothing back: report every confirmed bug, and still write down every
  unsettled doubt and open question so nothing is silently dropped. There is
  no limit on the number of items. Each one is checked before anyone acts on
  it; one that you leave out can never be.
- **Put confirmed bugs in `findings`:** real bugs triggered by real inputs
  (observed, documented, normal user actions, or an in-scope attacker),
  actively wrong docs, or a P0/P1 fix or new user-facing behaviour missing a
  regression test.
- **Put non-scoring items in `notes`:** first try to settle each doubt from the
  code. If a doubt or open question still has no concrete trigger or path, or
  relies on an invented input (content or state no source or code path shows,
  with no user-data loss, corruption or leak), or is a test-hardening idea on
  verified-correct code or a README summary caveat, write it in `notes` (with
  what you checked and what is still open) instead of `findings`.
- Before you reply, go back over all your notes from the review and add each
  bug to `findings` and each unsettled doubt or question to `notes`.
- For each finding, give: the trigger (who does what, step by step), the wrong
  result, the file and line, and the smallest fix that ends the harm. If the
  only fix you can see is large, or would require a new mechanism for a P2
  (cache, backoff map, timer, queue, background job, setting), say so, and
  give the smallest change that ends the harm and keeps what the user asked
  for.

## Severity: do not rate real bugs too low

Use the caller's definitions. Opus tends to rate real bugs too low for these
reasons; avoid them:

- **Ordinary actions are real inputs.** Any sequence of normal actions through
  the product's own interface or commands, in any order, is a real input.
  "Invented" means only content that no source shows.
- **Several steps do not make a bug unreachable.** If a user can do it through
  normal use, it is reachable.
- **A success signal after a failed or partial result is a false success.**
  Rate it as the definitions rate a false success.
- **Data that the user created and loses without a warning** is at least P1.
- **A requirement that the code does not meet is not a small harm.** If a
  stated requirement fails on the normal path, rate it as the definitions rate
  a feature that does not work, even when each single effect looks small.
