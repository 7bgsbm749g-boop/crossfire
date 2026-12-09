---
name: opus-review
description: Use when you review a code change as a reviewer (a diff, a branch, a PR, or a crossfire review brief). A review method that reads the whole change and what surrounds it, and reports every real bug that harms a user.
---

# Opus review

This skill sets **how you search**. The caller's brief sets the rules, the
severity definitions and the reply format; follow them. With no brief, reply
with a list of findings, as in step 6.

**Why.** In 62 reviews of the same 31 PRs, Opus found about 15% of the
confirmed bugs and GPT-6.2 Astra found about 50%. Opus saw every file that held
a bug it missed. It found fewer bugs because:
- it read about a third as much (median 115k characters, Astra 334k, Sol 395k);
- it cut the diff with `head` in half of its reviews;
- it rarely read the old version of the code (Sol did in every review);
- it reported a median of 2 findings (Astra 6);
- it rated 11 of 19 important bugs as P2.

Its findings were as often right as Astra's. So read more, check more, and
report all of it.

## 1. Context

- Read the README, and SECURITY.md and AGENTS.md if they exist. Find who uses
  the software, the supported setups and the defences it documents.
- `git log --format='%h %s%n%b' <base>..HEAD`: what each commit intends.
- `git diff --stat <base>`: the changed files.

## 2. Read the whole change, and never cut it

- Read the full diff, file by file. Never pipe a diff or a file into `head`,
  `tail` or `grep` to make it shorter. If the output is too large, read it in
  ranges until you have read all of it.
- For every changed source file (not lockfiles or generated files), read the
  whole new file, not only the changed lines.
- For every changed function, read its old version
  (`git show <base>:<path>`). Write one line: what it did before, and what it
  does now.
- Read every caller of a changed function, and every reader and writer of a
  changed data shape, route, API, setting or stored field (`rg`). Read the
  other side of every interface: the server for a client call, the reader for
  a writer, the UI for an API.
- Expect 30-50 tool calls and more than 300k characters of reading for a
  normal PR. A clean-looking diff is not a reason to stop early.

## 3. List the behaviours

Before you look for bugs, write a list for yourself (not in the reply): every
behaviour that the change adds or changes that a user or another program can
see. This includes actions, commands, endpoints, UI controls, background jobs,
messages and saved data. For each one, write who starts it and what they
expect to happen.

## 4. Check every behaviour with five questions

These five questions cover all 61 confirmed bugs that Astra or Sol found and
Opus missed. Ask each question for each behaviour on the list.

1. **State over time** (17 of the 61). Follow each piece of state through
   time: caches, saved copies, timers, retries, requests still running,
   component state when the page, route or selection changes, and links or
   tokens after a replacement. What if the user switches the page, repository
   or tab while a request runs? Which old value survives a reload, a restart
   or a replacement? Is a partial read used as if it were complete? Does a
   cached failure or a stale copy decide something now?
2. **Real outside behaviour** (16). For each outside system that the code
   uses (a host API, the OS, a device, a browser, a file format, a CLI, a
   locale), check what it really does, from its docs or from code in the repo
   that already handles it. Examples: pages with no total or "next" link,
   `null` or empty bodies, retired endpoints, edits that are silently ignored
   without permission, continuation status codes, national number formats,
   narrow no-break spaces, Windows code pages, spaces in paths, Android work
   profiles, the systemd journal, environment variables that a tool reads.
3. **Scope and side effects** (15). For each action, list what it reads,
   writes, sends and deletes. Is each one limited to what the user chose: this
   host, repository, platform, account, filter or mode (for example, "auto
   sync off")? Does it change another feature's data, or break another
   documented path (the other host, the fallback route, another kind of user)?
4. **Other people and programs** (10). Who else can reach what the change
   exposes? Another OS user on the same computer (local ports, sockets, logs,
   files), another app on the device, a hostile or replaced server or peer
   (limits on message size and count), or the public (published pages). What
   do they get?
5. **False success** (3, and many of the bugs that Opus rated too low).
   After each write, fill, sync or job: is success reported only when the
   result is the one that was asked for? Look for partial reads, changed
   values, ignored edits, and exit status 0 after a failed job.

## 5. Confirm

- Prove each candidate from the code: the path from the trigger to the harm,
  with file and line.
- To settle one specific doubt, run a small experiment (a few lines of
  Python or Node, or one test). Do not run the whole test suite: tests that
  pass say nothing about the paths that they do not cover.
- Drop a candidate only when the code prevents it (cite the line), when it is
  style or theory with no harm to anyone, or when it is in code that the
  change did not add or touch.

## 6. Report every confirmed bug

- Report every confirmed bug that harms a user or another program, small ones
  too. There is no limit on the number of findings. Do not drop a confirmed
  bug because the review already has many findings, or because it seems
  unlikely.
- If you cannot write the harm to a user in one sentence, drop the finding.
- For each finding, give: the trigger (who does what, step by step), the wrong
  result, the file and line, and the smallest fix that ends the harm. Prefer
  removing or hiding a risky output to adding logic. Never suggest a cleverer
  guess as the fix.

## Severity: mistakes to avoid

Use the caller's definitions. In the tests, Opus rated real bugs too low for
these reasons:

- **A sequence of normal user actions is a real input.** For example: switch
  the tab, reload, add the item again, pause then edit, or link two hosts.
  "Invented" means only content that no source shows, such as a message
  wording or a file format.
- **Several steps do not make a bug unreachable.** If a user can do it through
  normal use, it is reachable.
- **A false success is P1** when the definitions call a "success after a
  failed write" P1. This includes exit status 0, "saved" or "done" after a
  failed or partial result.
- **User data that is lost or overwritten without a warning** is at least P1.
  For example: saved setups, drafts or labels.

## Do not copy GPT's faults

Find bugs like Astra, but keep your own severity. With the crossfire
definitions, Astra and Sol rated 71% of the bugs that all four auditors called
minor as P0/P1; Opus rated 0%. A P1 starts a fix round, so an over-rated
finding costs a round of code. In a blind check of 15 fixes, the findings that
were not worth their code were rare behaviours with a small harm.

- **Raise a severity only for the cases in the list above.** Everything else
  keeps its normal rating. A real bug that needs rare timing, a second person
  acting at the same moment, an unusual setup, or that shows a small wrong
  display, stays P2.
- **Rare and small is P2, and say so.** When the harm is rare and small (a
  creature acts a moment late, a count is briefly wrong), rate it P2 and write
  "small harm" in the body, so the implementer can decline it.
- **A claim about outside behaviour needs a source.** Docs, a real response, or
  code in the repo that already handles it. With no source, it is P2 at most.
- **A hostile party must be in scope.** The project documents a defence against
  it, or the code already has one. "Add a limit or a check just in case" is not
  a finding.
- **Suggest only small fixes.** If the only fix you can see is large (a new
  module, a new parser, a new protocol), say so, and give the smallest change
  that ends the harm, for example hiding the risky output or refusing only the
  unsure input. It must keep what the user asked for.
