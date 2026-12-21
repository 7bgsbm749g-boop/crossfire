<p align="center"><img src="assets/logo.png" width="160" alt="Crossfire logo, a flaming X"></p>

# crossfire

**A multi-model review loop for your coding agents, mirrored onto your GitHub PR
like a review bot.**

crossfire is three things that work together:

| Part | What it does |
| --- | --- |
| **`crossfire` skill** | A local review loop. Reviewer agents on models from different providers check your change in rounds. Your coding agent (the implementer) checks every finding against the code, fixes the real ones, and pushes back on the rest with evidence, until no blocking finding is left. |
| **`crossfire` command** | A small CLI (Python, standard library only) that mirrors each round onto the pull request: a score card, badged inline findings in review threads, replies from the implementer, and an approval when the round is clean. It posts as your own GitHub App bot. |
| **`shipping` skill** | The end-to-end flow around it. "ship it" takes work to a merged and released PR; "slip it" stops at a PR that is ready for you to merge. It proves the change, files the PR, runs crossfire, babysits CI and merges. |

<p>
<img src="assets/badges/p0.svg" height="20" alt="P0">
<img src="assets/badges/p1.svg" height="20" alt="P1">
<img src="assets/badges/p2.svg" height="20" alt="P2">
</p>

## Yes, it is performative (for now)

The review happens on your machine, before and while your agent fixes the code.
The PR comments are a record of a review that already took place: the bot does
not read the PR and decide anything by itself. So, today, the bot part is for
show.

It still scratches the itch that hosted review bots like Greptile and CodeRabbit
scratch: every PR gets a visible review, a score, findings in threads and an
approval you can trust. And the review behind it is stronger:

- **Several models from different providers.** By default each round uses a
  reviewer from a different company than your coding agent; configure a panel
  (for example two OpenAI models plus a Claude model for sensitive changes) and
  they review in parallel. Every finding records which models found it.
- **Findings are checked, not just posted.** The implementer verifies each
  finding against the code, relabels its severity by written rules, and fixes or
  disputes it with evidence. The score is computed from the open findings, never
  chosen by a model.
- **Loops that end.** Rules stop runaway review loops: fixes of fixes, chasing
  invented inputs, and variants of one weakness. When a loop stops
  converging, two strong models study it and decide how it goes on. A review
  ends at 5/5, and only you end one below that. You get a plain status card
  after every round, not a question.
- **Configurable.** Choose the reviewers, their models, reasoning levels and
  when each one runs, per user or per repo (see [Configure](#configure)).
- **Open source** (MIT) and **no per-review fee.** It runs on the model
  subscriptions you already pay for (ChatGPT/Codex, Claude) through their own
  CLIs or T3 Code. Hosted bots charge per seat or per review; Greptile, for
  example, [charges $1 per review credit](https://www.greptile.com/pricing)
  beyond the ones a plan includes.

It does not review other people's PRs yet. The mirror can already post to any
PR where your App is installed, so a review-only mode for incoming PRs is the
next step (see [Roadmap](#roadmap)).

## How a review runs

1. **Scope.** The agent finds the base of your branch, states the goal of the
   change, your requirements, what already works, and what "done" means.
2. **Round 1.** The reviewers get the same brief and diff, in parallel, and
   reply with JSON findings (id, severity, file, line, claim, evidence, and where
   the triggering input comes from).
3. **Answer.** The implementer checks each finding, merges duplicates, fixes the
   real ones with the most direct change that keeps your requirements, and
   disputes the rest with evidence. A fix may not limit, remove or refuse
   something you asked for unless you agree; reviewers report such a fix as a
   P1, and an agreed narrowing shows on the PR card with a ⚠️ mark. A real
   finding is fixed in this review, also when it is in older code that the
   change uses, when the fix is large, or when it is only a P2. It becomes a
   follow-up issue only when you decide so, or when the
   fix does not belong in the change. With the shipping skill the agent then
   fixes each follow-up in its own PR, without a new request from you.
4. **Mirror.** In PR mode the round is pushed and posted: one score card per
   round, inline threads for new findings, replies in each thread, fixed
   threads resolved.
5. **Next round.** Each fixed P0/P1 is re-checked by a model that found it,
   on the code that changed. When only P2s are left, a confirmation round
   checks the P2 fixes. A finding that is open after it is fixed too: the
   [`round` command](#round) says which round follows.
6. **Coverage.** A round 1 reviewer that has not seen more than 200 changed
   lines (it sat out rounds while the fixes grew) gets one coverage review of
   everything since it last looked, run alongside the next round. The bot
   refuses to approve until then, so a 5/5 means the whole panel reviewed the
   code that merges.
7. **Rethink.** The command watches the loop. It can stop converging: three
   rounds in a row do not bring the open P0/P1 count down, confirmation rounds
   keep leaving findings open, or a P0/P1 is still open after four rounds. Then
   the next round is refused until two **strategists** have studied every
   round and decided how to go on: continue, or change the approach. The
   strategists are your strongest models, from different companies,
   each with a fresh context. There are always two: if one cannot run,
   another model takes its seat. If no model at all can run as a strategist,
   the agent asks you how to go on. If they do not agree, each one gets the
   other's reply and they debate, until they agree, find a joint plan, or both
   say that they cannot agree. Only the strategists end a debate; no limit
   on exchanges does. The agent
   acts on an agreed verdict and tells you. It asks you only when the
   strategists cannot agree, when the plan takes away something you asked for,
   or when the strategists advise to end the review below 5/5. The strategists
   do not decide when a review ends, and they set no rule for that. No number
   of rounds or of rethinks ends a review: it goes on until 5/5.
8. **Done** at 5/5 (the bot approves). Only you end a review below 5/5: you
   choose to merge with follow-ups, or to stop.

After every round the agent shows you a status card: the goal, the state before
review, what "done" means, what this round found (new bugs, variants, fixes of
fixes, invented inputs), the P0/P1 trend, any rethink, and what happens next.

### Severity and score

| Level | Meaning | Blocks merge |
| --- | --- | --- |
| <img src="assets/badges/p0.svg" height="18" alt="P0"> | A reachable security hole (a named attacker gains something past a defence the project has), a secret leak, loss or corruption of user data, or a crash. | yes |
| <img src="assets/badges/p1.svg" height="18" alt="P1"> | A reachable path the change adds or touches where users get a wrong result they rely on. | yes |
| <img src="assets/badges/p2.svg" height="18" alt="P2"> | A real but unreachable bug, a safe refusal, a wrong message or display a retry fixes, a docs sentence, a missing test, a real bug in older code that the change uses (a bug there that the change makes reachable is rated as the change's own). | no, but approval waits for its fix or a reason |

A P0 or P1 needs a real input: one seen in real use, documented, or one an
attacker would send. A reviewer's invented input caps a finding at P2. The full
rules are in [`skills/crossfire/SKILL.md`](skills/crossfire/SKILL.md).

| Open findings | Score | Review |
| --- | --- | --- |
| none | 5/5 | Approved |
| P2 only | 4/5 | Comment (a P2 confirmation round follows) |
| one P1 | 3/5 | Comment |
| two or more P1 | 2/5 | Comment |
| any P0 | 1/5 | Comment |

## Requirements

- **A coding agent that loads skills:** [T3 Code](https://github.com/pingdotgg/t3code)
  (recommended), Claude Code or Codex CLI.
- **At least one reviewer model other than your agent's**, ideally from a
  different provider, through one of these runners:
  - **T3 Code:** runs Codex and Claude reviewers as parallel subagents in one
    app, shows the status card, and watches the PR for you. crossfire was built
    here and works best here.
  - **CLI commands:** `codex exec` and `claude -p`, signed in with your
    subscriptions. Works from any agent that can run shell commands.
  - **Native subagents** of your agent's harness (same provider only).
- **For the PR mirror:** Python 3.10+, the GitHub CLI `gh` (signed in), and
  `openssl` for the GitHub App (on Windows, the one from Git for Windows is
  found automatically).

T3 Code is not required. Without it, use `command` runners (or native
subagents), and the shipping skill waits for CI with `gh pr checks --watch`.

## Install

```sh
git clone https://github.com/7bgsbm749g-boop/crossfire
cd crossfire
./install.sh            # Linux, macOS
# .\install.ps1         # Windows PowerShell
```

The installer links `skills/crossfire` and `skills/shipping` into
`~/.claude/skills` and `~/.codex/skills`, and puts the `crossfire` command in
`~/.local/bin` (set `CROSSFIRE_BIN_DIR` to change it). `git pull` updates
everything in place.

Then ask your agent to "crossfire" the current branch, or say "ship it" or
"slip it".

## Configure

With no config, crossfire picks one reviewer per round: the strongest available
model that is not your agent's own, from another provider when possible (two
for sensitive changes). To choose the reviewers yourself, write a config file:

| File | Scope |
| --- | --- |
| `skills/crossfire/config.default.json` | built-in defaults (do not edit) |
| `~/.config/crossfire/config.json` (or `$CROSSFIRE_CONFIG/config.json`) | your default for every repo |
| `<repo>/.crossfire.json` | one repo; overrides the files above |

Later files win. `reviewers` is replaced as a whole; `limits` merges key by key.
`crossfire config` prints the result and the files it used.

Start from [`examples/config.json`](examples/config.json):

```json
{
  "reviewers": [
    {
      "name": "GPT-6.2 Sol",
      "effort": "high",
      "when": "always",
      "t3": {"providerInstanceId": "codex", "model": "gpt-6.2-sol", "options": {"reasoningEffort": "high"}},
      "command": ["codex", "exec", "-m", "gpt-6.2-sol", "-c", "model_reasoning_effort=high", "-s", "read-only", "-"]
    },
    {
      "name": "Claude Fable 5.2",
      "effort": "high",
      "when": "sensitive",
      "command": ["claude", "-p", "--model", "claude-fable-5-2", "--effort", "high", "--permission-mode", "dontAsk",
                  "--allowedTools", "Read", "Grep", "Glob", "Bash(git diff:*)", "Bash(git log:*)",
                  "Bash(git show:*)", "Bash(git status:*)"]
    }
  ]
}
```

**Reviewer fields**

| Field | Meaning |
| --- | --- |
| `name` | Display name, shown on the PR as "Found by …". |
| `effort` | Reasoning level, shown in the round footer. |
| `when` | `always` (every round 1), `sensitive` (only for security, auth, secrets, stored data or concurrency changes, or more than `sensitive_lines` changed lines), or `on-request` (only when you name it). |
| `t3` | A T3 Code `delegate_task` target. |
| `command` | Any read-only command that takes the review brief on stdin and prints the reply on stdout. It runs from the repo root. |
| `native` | A subagent of your agent's own harness, for example `{"model": "claude-fable-5-2"}`. |
| `method` | Optional. A review skill in this repo's `skills/` folder, for example `"opus-review"`. Every brief for this reviewer tells it to read and follow that skill first. |

List reviewers **cheapest first**: fix rounds re-check each fixed finding with
the cheapest model that found it. Each reviewer needs at least one runner; the
agent uses the first one that works in its harness.

**Add a reviewer:** add an entry. Any CLI agent works as a `command` runner if it
can read the repo, run `git diff`, and is kept **read-only** (a sandbox or a
tool allowlist): reviewers must never edit your code.

**Strategists** (`strategists`, default `[]`): the models that do a rethink
when a loop stops converging. Each entry takes `name`, `effort` and the same
runners as a reviewer. Use two strong models from different companies at their
highest effort, as in [`examples/config.json`](examples/config.json): they
work alone first, and their verdict counts when they agree. If they do not,
they debate. A rethink always has two strategists: the first two entries that
can run, with further entries as reserves. If fewer than two can run (also
with one entry or none), the agent fills the empty seat with the strongest
other model it can reach, or with a second, separate run of the same model.
If no strategist at all can run, the agent asks you how to go on. A
strategist is read-only, like a reviewer: its reply is its report, and the
agent runs any measurement that it cannot run itself.

**Limits** (`limits`)

| Key | Default | Meaning |
| --- | --- | --- |
| `sensitive_lines` | 400 | Changed lines above which a change counts as sensitive. |
| `new_change_lines` | 200 | Changed lines a round 1 reviewer may miss before it needs a coverage review; no approval until then. |
| `checkpoint_every` | 4 | Rounds of review and fixes after which a rethink is due if a P0/P1 is still open. There is no hard cap. |
| `convergence_guard` | 3 | Rounds in a row with a P0/P1 open after which a rethink is due, if the last has as many as the first. |
| `same_weakness` | 2 | Fix rounds on one weakness before a rethink. |
| `confirmation_rounds` | 2 | Rounds after a round with no P0/P1 (P2 confirmation rounds) that may each leave a finding open, a new one or a fix that was not confirmed, before a rethink is due. |
| `debate_rounds` | 3 | Exchanges in a debate after which the strategists are asked what new evidence the last one brought. No number of exchanges ends a debate: only the strategists do. |
| `review_minutes` | 30 | Minutes with no reply after which a reviewer has failed and is started again or replaced. |

`record_dir` (default `null`): a folder for one JSON record per reviewed PR
(rounds, scores, reviewers, findings with their finders and outcomes, tokens)
to compare reviewer models over time. `crossfire round` writes it on every
round. Local reviews use `crossfire record`. To index these records in SQLite
and explore findings and PR growth, see the [dashboard setup](docs/dashboard.md).

`miss_watch` (default unset; needs `record_dir`): reports the bugs one reviewer
missed, so that its review method can be improved over time. Example:
`{"model": "Claude Opus 5.5", "min_severity": "P1", "url_file": "~/.config/crossfire/miss-webhook-url"}`.
When a round resolves a finding as `fixed` or `narrowed`, and that model
reviewed the round that found it but was not a finder, crossfire POSTs one JSON
event (`"kind": "crossfire.miss"`, with the finding, the found-at and base
commits and the record path) to the URL in `url_file`. Misses below
`min_severity` are only marked in the record. Each miss is sent once; a failed
send is a warning and is tried again in the next round. Keep the URL file
private (mode 600): the URL is the webhook's secret. `tools/replay-review`
reruns one reviewer on the found-at commit to test a method change.

## GitHub App (optional, recommended)

Without an App, the bot's comments are posted from your own `gh` account with a
short note that says so, and approvals become comments (GitHub does not let you
approve your own PR). With an App they come from `<your-app>[bot]`:

1. Create a GitHub App (Settings → Developer settings → GitHub Apps → New).
   Turn the webhook off. Permissions: **Pull requests: read and write**,
   **Contents: read-only**. Use [`assets/logo.png`](assets/logo.png) as its
   avatar if you like.
2. Generate a private key and install the App on your repositories.
3. Save the App id and key in `~/.config/crossfire` (or `$CROSSFIRE_CONFIG`):

   ```sh
   mkdir -p ~/.config/crossfire && chmod 700 ~/.config/crossfire
   echo "APP_ID=123456" > ~/.config/crossfire/app.env
   mv ~/Downloads/<your-app>.*.private-key.pem ~/.config/crossfire/app.pem
   chmod 600 ~/.config/crossfire/app.pem ~/.config/crossfire/app.env
   ```

The command signs a short-lived JWT with `openssl`, gets an installation token
for the repo, and never prints or logs either. Replies to findings and thread
resolution always use your own `gh` login.

## The shipping skill

Say **"ship it"** to take the current work to a merged, released PR, or **"slip
it"** to stop at a PR that is ready for you to merge. The agent then works
without asking, except when it truly needs you:

1. finish the change on a branch, and prove it (reproduction, tests, running the
   app);
2. file the PR;
3. run crossfire in PR mode (or skip it, with a reason, for docs-only changes
   and similar);
4. babysit CI and human reviews;
5. merge when the gate passes: 5/5 from crossfire (or your "merge with
   follow-ups"), green checks, up to date (ship only);
6. release through the repo's own automation, or propose
   [`templates/release-on-merge.yml`](templates/release-on-merge.yml), which
   sets the version from the PR title and uses the PR body as release notes;
7. take each follow-up issue that the review left through the same steps as
   its own PR, without a new request. The ones that wait for your decision
   are named in the report.

## Command reference

Every command prints JSON on stdout. On failure it prints a message on stderr
and exits with status 1.

### `round`

```sh
crossfire round --repo OWNER/REPO --pr 12 --head "$(git rev-parse HEAD)" \
  --round 2 --reviewers "GPT-6.2 Sol (high), Claude Fable 5.2 (high)" \
  --run myapp-pr12-r2-7f3a --input round-2.json
```

```json
{
  "findings": [
    {"id": "S1", "severity": "P1", "file": "src/app.py", "line": 42,
     "title": "Token refresh races the retry loop",
     "body": "Markdown explanation and the fix.",
     "found_by": [{"model": "GPT-6.2 Sol", "severity": "P0"}, "Claude Fable 5.2"]}
  ],
  "resolved": [{"id": "S0", "outcome": "fixed"}],
  "declined": [{"id": "S4", "title": "Signers file named 'conditional'", "severity": "P1",
                "reason": "Invented input", "found_by": ["GPT-6.2 Sol"]}],
  "note": "One real race left; the rest is polish."
}
```

`findings` is every finding still open after the round (new and carried over).
`found_by` entries are model names, or objects with the severity that model
gave. `resolved` lists the ids closed since the last round, as plain ids or
with an outcome (`fixed`, `declined`, `disagree`, `narrowed`). A `narrowed`
outcome is a fix that took away part of what the user asked for, with the
user's agreement; it needs `"narrowed": "<what users lose>"`, which the card
shows next to the id. `declined` (optional) holds
findings you rejected as not-a-finding: they go to the review record only.
`note` is an optional one-line verdict, and `"kind": "confirm"` marks a P2
confirmation round. `--reviewers` lists who reviewed this round's change,
`--coverage` who reviewed everything since they last looked (coverage review),
and `--confirmers` who only checked named fixes; the card footer shows all
three. `--run` (optional, repeatable) is the round's run id; the
review record gets the token counts of the reviewer sessions whose brief starts
with `Crossfire run: <id>`. Each reviewer in the record also gets its review
`method` (a skill folder name, or `null` for none) and a hash of that skill
file, so the dashboard can compare a model with and without its method. The
method comes from the reviewer's brief when its session is found, otherwise
from the config. Each round posts exactly one score card ("Confidence Score:
N/5", the open findings linked to their threads, "Resolved since last round",
and a footer with the round, commit and reviewers):

- with new findings in the diff, the card is the body of one review that holds
  their inline threads;
- with no open findings, the card is the body of an approval;
- otherwise it is a plain PR comment.

Findings that already have a thread are linked, not posted again; findings
outside the diff appear only in the card. A round with open findings dismisses
the bot's earlier approval.

Every result lists `coverage_gaps`: round 1 reviewers that have not reviewed
more than `new_change_lines` changed lines of this head (lockfiles excluded),
counted from the rounds they were not in, with the commit they last reviewed
(`since_sha`) and the base of the change at that commit (`since_base`).
A 5/5 round with a gap is refused and posts nothing. `--accept-stale REASON`
approves anyway and puts the gap and the reason on the card. `--base` is the
base of the change at that head (default: the PR's base) and goes on the card
as a hidden marker. When history was rewritten between two rounds (a rebase,
an amended commit), the command reads the versions of each changed file from
GitHub and compares two sets of files: the old version replayed on the new
base, as a rebase alone gives it, and the new version. The lines by which
the two sets differ count: what the author added, removed, changed or moved.
So a rebase alone counts as zero changed lines, and a block that moved to
another place counts as removed lines and added lines, as in a normal diff.
A file is followed across a rename, by the base branch or by either version
of the change, so a file that only has another name counts no line. A file
that the author removed or added counts all its lines, and so does a copy.
Lines are counted as Git counts them.

GitHub's lists do not always say which file of the old version is which
file of the new one. So the command asks GitHub which content is at each
path that a version touches, in the two bases and the two versions, and
pairs the files of the two sets. A file has one partner at most. Two files
can be partners when they have the same content, are at the same path, are
one file in GitHub's lists, or have at least half of their lines in common.
The command pairs the files in each order of these four and uses the lowest
count. A pair counts the lines by which its two files differ, and a file
with no partner counts all its lines. So every line that only one of the
two sets has counts, whatever the pairs are. That is not so for lines that
only changed place, because the lines that two files have in common do not
say where the lines are.

One pair is made before all others. A file stays one pair with itself when
its two versions have at least half of the lines of the shorter one in
common, or when one of them cannot be read. Itself is the file at the same
path in both sets, as it is for Git, and then the file that GitHub's lists
know as one file under a new name. The reason: the same two sets of files
can come from two histories. Two files that are almost the same exchanged
their paths or their names, or a block moved to another place in each of
them. GitHub's data does not say which one it was, and a count that is too
low lets a reviewer miss a review. So the command compares such a file with
itself, which gives the higher count. Files that are almost the same and
that exchanged their paths then count the lines by which they differ, and so
does a file that moved to the path that a file like it left.

The file that GitHub's old list names as the renamed file is not always the
file that has the base branch's changes after a rebase. The old version can
have more files that come from one file of the base: a copy, a copy with an
edit, or a second file that the change renamed from an equal file. GitHub
lists the nearest one. Git decides it commit by commit, and a rebase gives
the base branch's changes to the file that Git renamed. The command does not
change which file is which. It moves only the base branch's changes, from
the listed file to another file of the old version, when the new version
shows that. All of these must be true:

- The other file has at least half of its lines in common with the file of
  the base. It has the same content as the listed file in the old version,
  or the lists know it as a new file, or as a file of the base with the
  same content.
- In the new version, the other file is nearer to its replay on the new
  base's file than to its old content, and it still has its own changes to
  that file. It is at its own path. When no file is at that path and the
  listed file stays at its own, it is a file under a new name.
- In the new version, the listed file is nearer to its old content than to
  its replay. If it is not exactly as the old version has it, the other file
  must be the one that the new list names, with exactly the replay.
- One listed file gives to the other file, and that file does not keep
  changes of the base branch of its own.

In each other case the listed file keeps the base branch's changes.

GitHub's lists know no such file when only the change adds a file and the
new version has it under another name. Its content then says which file it
is, as it does for Git: the same content under another name counts no line,
and a block that moved in such a file counts.

This costs about one request for each 15 listed files, also when a rebase
changed nothing.

GitHub's data does not decide every case. In two cases the same data comes
from two histories, and the command uses the lower count:

- **Whole texts under new names.** When no path of two files is in both
  versions, and each new name has the whole text of one of them, they are
  renamed files and count no line. For two files that are almost the same,
  the same data comes from a rename of both and a block that moved in each.
  A file whose path is in both versions is not read this way: it is
  compared with itself (see above).
- **The base branch's changes in another file.** When the rule above moves
  the base branch's changes to a file that the old list does not name, the
  new version is a rebase alone and counts no line. The author can make the
  same data by hand: a move of those lines from the listed file to the other
  file. The same is true the other way: when the new version has the base
  branch's changes in the listed file, they count no line there, also if
  Git's rebase gave them to another file and the author exchanged the two
  texts.

In the other cases the command counts too much or gives no count:

- **A conflict that the author resolved.** Where the new base and the change
  both changed the same lines, the replay keeps the lines of both. So a
  resolved conflict counts a few lines, and so does a line of the base
  branch that the new version dropped. The same applies to a file that the
  change removes: the lines that the base branch added to it go with the
  file, so they count while the new version does not have them in that
  file, also after a rebase alone. In another file of the new version they
  are added lines, and count as such. A file that the change and the base
  branch both added is replayed in the same way: the lines that the two
  share stay once. So when the base branch took the first commits of the
  change, only the lines that the later commits replaced count.
- **Two files at one path.** When the change moves a file to a path where
  the new base has another file, a rebase alone has no result. The command
  takes the change's file at that path. So the base's file counts in full
  when the new version has it, also when the new version has both files.
- **A rename that GitHub does not report as one.** The command then finds
  the file by its content, or by the lines that it has in common with a file
  of the other set. A file that a version replaces by a file with another
  name and less than half of its lines is a removed file and an added file,
  as it is for Git. Files are not paired by the lines that they have in
  common when more than 400 pairs of files would have to be compared: a file
  that was renamed and edited then counts in full. When the base branch
  renamed a file this way, and only the old version lists it, the count is
  unknown if the base branch added a file with the same content. If the
  content changed too, the two are different files.
- **Files that are almost the same.** A file at the same path in both sets,
  or one that GitHub's lists know in both, is compared with itself when its
  two versions are almost the same (see above). So files that only moved
  can count lines: two 300-line files that differ in 120 lines and that
  exchanged their paths count 480 lines. The cost is one coverage review
  that was not necessary.
- **More files from one file of the base.** When the new version does not
  show which file took the base branch's changes (see the rule above), the
  listed file keeps them, and each file is compared with itself. The base
  branch's lines then count two times: as lines that went from the listed
  file, and as lines that came to the other file. That is so when two listed
  files can give to one file, for example two equal files of the base that
  the base branch changed in the same way. It is also so when the author
  changed the listed file and the new list names the other file for another
  file of the base. The cost is one coverage review that was not necessary.
- **The lines of a changed block.** The count can differ from
  `git diff --numstat` by a few lines, because the two can pair the lines of
  a changed block in different ways.
- **A file that cannot be compared** counts every line of both of its diffs:
  a binary file, a version above 1 MB, a file too long to compare line by
  line, each file after the first 200 whose text the command must read, or
  no answer from GitHub. A file that is paired with a file of another list
  entry then counts together with it: every line of the diffs of both. Two
  different files that have each other's place count all their lines when
  they are too long to compare, and the count is unknown when they were not
  read: no diff of GitHub compares one of them with the other. The count is
  also unknown when one of them is the base's file of two files at one path
  (see above).
- **No file versions.** When GitHub does not answer the request for the
  file versions, only its lists are used. A file with the same content in
  both versions then counts no line if the base branch did not change it,
  and so does a file that only got another name. Each other file counts
  every line of both of its diffs. The count is unknown when the old version
  moved a file to a path that the base branch changed, or to any path when
  the changes of the base branch are not known, unless the new version lists
  another file there: the new base can have a file of its own at that path,
  and the lists then do not show a copy next to it. The count is also
  unknown when the two lists have two different files of the base at one
  path, with another content.
- **A list of files that is cut off.** When a comparison of a version with
  its base lists 300 files or more, the count is unknown: an unknown count is
  a gap.
- **Renames by the base branch that are not known.** The list of what the
  base branch changed between the two bases can be cut off or missing. The
  count is then unknown when a file of the old base that only the old version
  lists is not at its path in the new base: the base branch removed it or
  renamed it, and the command cannot tell which.

Every result also has `loop`: the open P0/P1 count of each round
(`"trend": "P0/P1 per round: r1 1, r2 2, r3 1"`), the rethinks so far, and
`rethink` with `due`, `after_round` and `reasons`. The command refuses a round
(`crossfire: not posted: …`, nothing is posted) in two cases:

- a rethink is due after the last round, and no [`rethink`](#rethink) is
  recorded for it;
- the round lists only `--confirmers`, and the round before it left a P0/P1
  open. That makes it a fix round, and its reviewers go in `--reviewers`.

A confirmation round checks named fixes. A fix that it does not confirm
stays open, and a new finding that it has all the same goes on the card.
After a P0/P1 the next round is a fix round. A P2 is fixed and confirmed in
the next confirmation round. Each confirmation round that leaves a finding
open counts toward the rethink: after `confirmation_rounds` such rounds (2
unless [the config](#configure) says otherwise) the strategists step in.

If the PR has moved on since the review, inline comments are placed with the
reviewed commit's own diff. If GitHub still refuses them, the round is posted
with those findings in full on the card, marked "inline comment refused", and
a warning. The same happens when GitHub refuses to publish the review that
holds the inline comments: the command deletes that pending review, because
GitHub accepts no other review from the account while it is there. If the
deletion fails, the next run deletes it before it posts a review. With your
own account (the `gh` fallback) a pending review is also where you draft your
own comments. So there the command publishes or deletes a pending review only
when all of its text is the command's own, and leaves it as it is otherwise,
with a warning that says what to do. It reads the review again just before it
publishes or deletes it: its text, its comments and their number. If GitHub
does not show the review at that moment, the command leaves it too, and the
warning says that it was not read. It also leaves a review when GitHub's
list does not have all of its comments: the warning then gives the two
numbers, and does not say that you wrote in it. GitHub has
no request that changes a review only if nobody wrote in it, so what you
write in the moment after that read is deleted or published with the review. A comment of a pending review is never
linked from a card, because only its author can read it: the card carries
that finding in full. GitHub's list of the comments of a pending review can
leave one out. The card then carries that finding in full too, marked
"inline comment not found", and does not call it outside the diff. When the
review is public, the command reads the threads again, and its result has
the link of each one that GitHub then shows. If that read fails, the result
has a warning and no such link: `crossfire status` then shows which findings
have a thread. A card that is too long for one GitHub
comment (65,536 characters) keeps as much of each finding's details as fits,
and marks each cut.

The command is idempotent: hidden
`<!-- crossfire:... -->` markers let it find its own threads and rounds, so a run
that failed half way can simply run again. A round that is already posted
gives `"status": "exists"`, with `loop` and `coverage_gaps` as they are on the
PR now (later rounds included). When the config sets `record_dir`,
the round is also added to the review record (see [`record`](#record)).

### `record`

```sh
crossfire record --repo OWNER/REPO (--pr 12 | --branch feat/x) --head SHA \
  --round 1 --reviewers "GPT-6.2 Sol (high)" [--run ID] --input round-1.json
```

Adds a round to `<record_dir>/<repo>-pr<N>.json` (or `<repo>-<branch>.json`)
without posting anything. Same input as `round`. Use it for local reviews;
`round` already records PR rounds. Running a round again replaces it.
A filename collision with another repository or branch adds a short hash to the new record name.
With `--branch`, the record is where the loop rules read the earlier rounds:
the result has the same `loop`, and the same refusals apply. Each round keeps
the severities its findings had in that round, so a later change of severity
does not change the trend of the earlier rounds.

### `rethink`

```sh
crossfire rethink --repo OWNER/REPO (--pr 12 | --branch feat/x) --after-round 3 \
  --head SHA --by "Claude Fable 5.2 (xhigh), GPT-6.3 Astra (xhigh)" --input rethink.json
```

```json
{
  "verdict": "change-approach",
  "diagnosis": "Each fix made the matcher guess more; four of the last five P1s are in fix code.",
  "plan": "Match one clear candidate or ask the user. Delete the tie-break rules added in rounds 2-4.",
  "narrows": "",
  "agreement": "agreed-after-debate"
}
```

Records the verdict of a rethink: `continue`, `change-approach`,
`merge-with-follow-ups` or `stop`. The strategists decide between the first
two. The last two end the review below 5/5, so they are your decision: the
strategists can only advise them, and the command records one of them only
with `--by "the user"`. With another value it refuses the verdict
(`crossfire: not recorded: …`) and posts nothing. `diagnosis` and `plan` are
required.
`agreement` (optional) says how the strategists came to their position:
`agreed`, `agreed-after-debate` or `not-agreed`; leave it out when no
strategist could run. With `not-agreed` the verdict
is your decision, and `"positions": [{"by": "…", "position": "…"}, …]` must
give the final position of each strategist; the card lists them. It
posts a rethink card on the PR (why the rethink ran, the verdict, the
diagnosis, the plan), adds the rethink to the review
record, and lets the next round through. The input has no rule for the end of
the review: a `stop_rule` in it is not used. The counts that made the rethink due
start again. A non-empty `narrows` puts a ⚠️ line on the card: the plan takes
away part of what the user asked for and needs their yes. The number of
rethinks that already ran on a change changes nothing. `--by "the user"` is
for a verdict that you decided. The first verdict for a round stays:
running it again for the same round gives `"status": "exists"` with that
verdict. If the input is not the one on the card, it is not written to the
review record either, and the result has a warning. With `--branch` it needs
`record_dir`, and the round must be in the record.

### `reply`

```sh
crossfire reply --repo OWNER/REPO --pr 12 --finding S1 --body-file reply.md --resolve
```

Put only the reply text in the file. Crossfire posts from your signed-in `gh`
account and uses the login GitHub returns. If it cannot read the login, it
stops before posting. With `--resolve`, it resolves the thread after posting.

Crossfire reads the implementing model from the current Claude Code or Codex
session log. If it cannot identify the model, the note says “Implementing
agent”. Reviewer names stay on the findings and score cards. The old
`--model` and `--user` options are no longer accepted.

### `status`

```sh
crossfire status --repo OWNER/REPO --pr 12
```

The bot's finding threads, open ids, every round with its score, the latest
round, the current `coverage_gaps`, and `loop` (the trend, and whether a
rethink is due).

### `config`

```sh
crossfire config [--repo-dir PATH]
```

The merged reviewer config and the files it came from (see
[Configure](#configure)).

### `tokens`

```sh
crossfire tokens --run myapp-pr52-r2-7f3a [--run ...] [--since-hours 72]
```

Finds the reviewer sessions whose brief starts with `Crossfire run: <id>` in the
local Codex and Claude Code session logs, and prints each session's model and
token counts. `round` and `record` use the same lookup for `--run`; nothing
about tokens is posted.

### Environment

| Variable | Meaning |
| --- | --- |
| `CROSSFIRE_CONFIG` | Config folder (default `~/.config/crossfire`). |
| `CROSSFIRE_APP_ID` | App id, instead of `app.env`. |
| `CROSSFIRE_OPENSSL` | Path to `openssl`. |
| `CROSSFIRE_CA_BUNDLE` | CA bundle for HTTPS to GitHub. |
| `CROSSFIRE_ASSET_BASE` | Where badge images are served from (default: this repo's `assets/` through jsDelivr). |

## Roadmap

- **Review-only mode** for other people's PRs: run the panel on an incoming PR
  and post the findings, with no implementer fixing them. Then the bot is not
  performative any more.
- **Benchmarks** against hosted review bots on real open-source PRs.
- Screenshots of a full review in this README.

## Development

```sh
python3 -m unittest discover -s tests -v
```

The tests mock all network and subprocess calls.

Edit the Afterburn logo in [`assets/logo.svg`](assets/logo.svg). Run
`python3 assets/src/render_png.py` to render `assets/logo.png` with headless
Chrome. Run `python3 assets/src/build_assets.py` to regenerate the severity badges.

## License

[MIT](LICENSE)
