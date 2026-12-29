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
- **Loops that end cleanly at 5/5.** Rules stop runaway review loops: fixes of
  fixes, chasing invented inputs, test-mutation fuzzing on verified code,
  README prose nitpicking, and variants of one weakness. When a loop stops
  converging, two strong models study it and decide how it goes on. A review
  merges at **5/5** (0 unresolved in-scope bugs): genuinely real low-severity
  P2s explicitly tracked in a follow-up issue, declined as a new mechanism, or
  documented as a known bound count as resolved/tracked rather than holding
  the score at 4/5 forever. Only you end a review below 5/5. You get a plain
  status card after every round, not a question.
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
   reply with JSON findings (id, severity, file, line, claim, evidence, and
   where the triggering input comes from) plus non-scoring `notes` for
   unsettled doubts, invented-input remarks, test-hardening ideas on verified
   code, and prose caveats.
3. **Answer.** The implementer checks each finding and reviewer `note`, merges
   duplicates, fixes the real ones with the most direct change that keeps your
   requirements, and disputes the rest with evidence. A fix may not limit,
   remove or refuse something you asked for unless you agree; reviewers report
   such a fix as a P1, and an agreed narrowing shows on the PR card with a ⚠️
   mark. A P0/P1 in an extra (an option, a mode, a file or a separate
   behaviour that the agent added, that you did not ask for or agree to, and
   that your request is met without) is ended by removing the extra, and the
   agent says so. Every other real P0/P1 is fixed in this review, also when it
   is in older code that the change uses or when the fix is large. While a
   P0/P1 is open, a fix round changes code only for the P0/P1s, and for a P2
   only when the change only deletes code or edits an error/status text,
   actively wrong docs, or a missing regression test for a P0/P1 fix or new
   behaviour, when a P0/P1 fix ends it too, or when it would lose, corrupt or
   leak user data. Every other genuinely real P2 stays deferred while P0/P1s
   are open: large fix rounds are where the next P0/P1 comes from. A P0/P1 in
   the code of an earlier fix, or a variant of an earlier finding, is fixed by
   simplifying or reverting that fix, with no more code lines than it removes,
   unless a requirement needs more. At triage from round 1 on, four P2 noise
   classes are declined or routed to non-scoring `notes`: test-mutation
   coverage gaps on verified-correct code, invented inputs and unsettled doubts
   (unless user data could be lost, corrupted or leaked, or a reviewer rated it
   P0/P1), README summary prose caveats that are not actively wrong, and P2s
   that only a new mechanism (such as a queue, quota, cache, backoff map,
   timer, or background job) would end. A serious bug in older code still gets
   its full fix. Once no P0/P1 is open, remaining genuinely real P2s are
   explicitly tracked in one follow-up issue so the review finishes cleanly at
   **5/5**. With the shipping skill the agent fixes non-P2 follow-ups in their
   own PRs, without a new request from you, while the tracked P2 issue waits
   until you ask for it.
4. **Mirror.** In PR mode the round is pushed and posted: one score card per
   round, inline threads for new findings, replies in each thread, fixed
   threads resolved.
5. **Bounds.** Some problems have no complete answer: the data cannot decide
   a case, or two requirements cannot both hold. A loop on such a problem
   never ends, because each fix is wrong for a new case. From round 2 the
   implementer checks for this before every fix. At a bound it does not write
   the next rule. It says the bound in plain words, gives everything past it
   one simple rule on the safe side, removes the code that tried to go past
   it, writes the bound in the docs and the PR body, and declines the findings
   past it, with the bound as the reason. A fix that costs much is not a bound.
   A commit that sets or changes a bound is a design change: every round 1
   reviewer reviews it in the next round, whatever its size.
   Reviewers get the known bounds in their brief. They can dispute a bound
   one time, with a real input. If what you asked for is itself past a
   bound, the agent builds the part that can be done and tells you at once
   what cannot be done, and why.
6. **Next round.** Each fixed P0/P1 is re-checked by a model that found it,
   on the code that changed. When no P0/P1 is left, there is no next code-fix
   round: remaining genuinely real P2s are tracked in one follow-up issue (and
   noisy or new-mechanism P2s are declined), and the round closes cleanly at
   **5/5**.
7. **Coverage.** A round 1 reviewer that has not seen more than 200 changed
   lines (it sat out rounds while the fixes grew) gets one coverage review of
   everything since it last looked, run alongside the next round. The bot
   refuses to approve until then, so an approval means the whole panel
   reviewed the code that merges.
8. **Rethink.** The command watches the loop. It can stop converging: three
   rounds in a row do not bring the open P0/P1 count down, or a P0/P1 is still
   open after four rounds. Then
   the next round is refused until two **strategists** have studied every
   round and decided how to go on: continue, or change the approach. Their job
   is a view from outside the loop: where the problem ends, and the smallest
   change that does what you asked for inside that bound. If reviewers only
   prefer a different design, the strategists can keep the code as it is.
   The agent records why the current choice works and runs the next required
   round. Reopening that choice needs new evidence of a bug or an unmet
   requirement. At a bound the strategists' plan removes the
   code that tried to go past it. They do not get the implementer's plan. If
   the same problem at a bound returns after a rethink, the next rethink
   moves the bound back: that part is removed, or goes back to what it was,
   unless a real input needs more.
   The strategists are your strongest models, from different companies,
   each with a fresh context. There are always two: if one cannot run,
   another model takes its seat. If no model at all can run as a strategist,
   the agent asks you how to go on. If they do not agree, each one gets the
   other's reply and they debate, until they agree, find a joint plan, or both
   say that they cannot agree. Only the strategists end a debate; no limit
   on exchanges does. Even if the strategists agree, the agent asks you
   before acting if a P0 is disputed or a P1 stays disputed after two
   replies. A dispute about a bound goes to a rethink first.
   Otherwise the agent acts on an agreed verdict and tells you. It asks you when the
   strategists cannot agree, when the plan takes away something you asked for
   (at a bound: only when it must choose between two things that you asked
   for and neither is the safe one),
   or when the strategists advise to end the review below 5/5. The strategists
   do not decide when a review ends, and they set no rule for that. No number
   of rounds or of rethinks ends a review: it goes on until no P0/P1 is open.
9. **Done** at **5/5** (0 unresolved in-scope bugs; the bot approves; any
   genuinely real low-severity P2s are tracked in one follow-up issue linked on
   the 5/5 card). Only you end a review below 5/5: you choose to merge with
   follow-ups, or to stop.

After every round the agent shows you a status card: the goal, the state before
review, what "done" means, what this round found (new bugs, variants, fixes of
fixes, invented inputs), the P0/P1 trend, the code lines that the last fixes
added and removed, the known bounds, any rethink, and what happens next.

### Severity and score

| Level | Meaning | Blocks merge |
| --- | --- | --- |
| <img src="assets/badges/p0.svg" height="18" alt="P0"> | A reachable security hole (a named attacker gains something past a defence the project has), a secret leak, loss or corruption of user data, or a crash. | yes |
| <img src="assets/badges/p1.svg" height="18" alt="P1"> | A reachable path the change adds or touches where users get a wrong result they rely on. | yes |
| <img src="assets/badges/p2.svg" height="18" alt="P2"> | A real but unreachable bug, a safe refusal, a wrong message or display a retry fixes, actively wrong docs, a P0/P1 fix or new user-facing behaviour with no regression test at all, or a real bug in older code that the change uses (a bug there that the change makes reachable is rated as the change's own). | tracked in a follow-up issue (or declined if new mechanism / known bound) so the review finishes at 5/5 |

A scoring finding needs a real input: one seen in real use, documented, a
sequence of normal user actions, or one an attacker would send. Invented inputs
and unsettled doubts go to non-scoring `notes` from round 1 on (unless user
data could be lost, corrupted or leaked). The full rules are in
[`skills/crossfire/SKILL.md`](skills/crossfire/SKILL.md).

| Open findings | Score | Review |
| --- | --- | --- |
| none (0 unresolved; real P2s may be tracked in a follow-up issue) | 5/5 | Approved |
| unhandled P2 only | 4/5 | Comment (not approved until tracked or resolved) |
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
| `debate_rounds` | 3 | Exchanges in a debate after which the strategists are asked what new evidence the last one brought. No number of exchanges ends a debate: only the strategists do. |
| `review_minutes` | 30 | Minutes with no reply after which a reviewer has failed and is started again or replaced. |

`record_dir` (default `null`): a folder for one JSON record per reviewed PR
(rounds, scores, reviewers, findings with their finders and outcomes, tokens)
to compare reviewer models over time. `crossfire round` writes it on every
round. Local reviews use `crossfire record`. To index these records in SQLite
and explore findings and PR growth, see the [dashboard setup](docs/dashboard.md).

`miss_watch` (default unset; needs `record_dir`): reports the bugs one reviewer
missed, so that its review method can be improved over time. Example:
`{"model": "Claude Opus 5.6", "min_severity": "P1", "url_file": "~/.config/crossfire/miss-webhook-url"}`.
When a round resolves a finding as `fixed` or `narrowed`, and that model
reviewed the round that found it but was not a finder, crossfire POSTs one JSON
event (`"kind": "crossfire.miss"`, with the finding, the found-at and base
commits and the record path) to the URL in `url_file`. Misses below
`min_severity` are only marked in the record. Each miss is sent once; a failed
send is a warning and is tried again in the next round. Keep the URL file
private (mode 600): the URL is the webhook's secret. `tools/replay-review`
reruns one reviewer on the found-at commit to test a method change.

### Rethink alerts

To watch for repeated rethinks, put one private webhook URL in
`~/.config/crossfire/rethink-webhook-url` (mode 600, or the equivalent
Windows permissions). Use the same folder as the user config if you set
`CROSSFIRE_CONFIG`. Remove the URL file to disable alerts. Repository
settings cannot choose the destination.

On each machine, `crossfire rethink` counts new verdicts from the time you
enable the watch. It sends a JSON POST with `kind` set to `crossfire.rethink`,
an `event_id`, the triggering `after_round`, a list of `reviews` (repo and PR
number or local branch), and one of two reasons:

- `repeat` fires once on the second distinct rethink for a review. That
  review leaves any unfinished batch.
- `batch` fires for every three distinct reviews with a first rethink.
  A review in a completed batch can still trigger its own repeat alert.

Counts and pending alerts live in `rethink-watch.sqlite3` beside the URL
file. Keep this folder on local disk. Replaying a verdict does not count
again. Use the final URL for both webhook types. A redirect fails delivery
because it can discard the POST body. A failed rethink alert gives a warning
and moves to the back of the queue. Each rethink command tries up to two
pending alerts. Deduplicate deliveries by `event_id`.
Alerts do not change the score or stop a review. For reviews of changes
made in response to an alert, set `CROSSFIRE_SKIP_RETHINK_WATCH=1` on the
rethink command to prevent the alert from triggering itself.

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

Say **"ship it"** to merge the current work and release it, or **"slip
it"** to stop at a PR that is ready for you to merge. The agent then works
without asking, except when it truly needs you:

1. finish the change on a branch, and prove it (reproduction, tests, running the
   app);
2. file the PR;
3. run crossfire in PR mode (or skip it, with a reason, for docs-only changes
   and similar);
4. babysit CI and human reviews;
5. merge when the gate passes: **5/5** from crossfire with the bot's approval
   (0 unresolved in-scope bugs; any tracked P2s linked in a follow-up issue),
   or your "merge with follow-ups", green checks, up to date (ship only);
6. take each follow-up issue that the review left through the same steps as
   its own PR, without a new request. The ones that wait for your decision
   are named in the report;
7. release once, when every PR of the ship is merged (ship only). The agent uses
   the release workflow or script that the repo has, or tags the release by
   hand. It never releases each PR separately and adds no release automation
   unless you ask for it.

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
     "found_by": [{"model": "GPT-6.2 Sol", "severity": "P0"}, "Claude Fable 5.2"],
     "origin": "fix", "of": ["S0"], "input_source": "observed"}
  ],
  "resolved": [{"id": "S0", "outcome": "fixed"}, {"id": "S2", "outcome": "tracked", "issue": "#42"}],
  "tracked": [{"id": "S5", "severity": "P2", "file": "src/app.py", "line": 88,
               "title": "Retry backoff skips jitter on cold start", "issue": "#42",
               "found_by": ["GPT-6.3 Astra"]}],
  "declined": [{"id": "S4", "title": "Signers file named 'conditional'", "severity": "P2",
                "reason": "Invented input", "found_by": ["GPT-6.3 Astra"]}],
  "notes": [{"file": "src/app.py", "line": 12, "title": "Check whether caller retries on 503",
             "kind": "doubt", "found_by": ["Claude Opus 5.6"]}],
  "note": "One real race left. Declined, no real input: S4."
}
```

`findings` is every finding still open after the round (new and carried over).
`found_by` entries are model names, or objects with the severity that model
gave. `origin` (optional) says where a finding came from: `new` (a separate
bug), `variant` (an earlier finding's weakness with a new input) or `fix` (a
bug in an earlier round's fix), and `of` names those earlier ids. The card
marks a finding in an earlier fix or a variant (`· in the fix of S0`), and the
review record keeps `origin`, `of` and `input_source` (`observed`,
`documented`, `attacker`, `invented` or `n/a`). `resolved` lists the ids closed since the last round, as plain ids or
with an outcome (`fixed`, `declined`, `disagree`, `narrowed`, `tracked`). A `narrowed`
outcome is a fix that took away part of what the user asked for, with the
user's agreement; it needs `"narrowed": "<what users lose>"`, which the card
shows next to the id. A `tracked` outcome (P2 only) closes a carried-over P2
that was moved to a follow-up issue; it needs `"issue": "<issue link or #N>"`
(or a local tracking note in `record` mode), and the card marks it with 📌.
`tracked` (optional) holds newly-reported real P2s tracked directly in a
follow-up issue (also P2 only, with required `"issue"`): they appear under
"Tracked for follow-up (P2)" on the card and in the review record without
holding the score at 4/5. `crossfire` refuses `tracked` on any P0 or P1.
`declined` (optional) holds findings rejected at triage (not-a-finding,
invented input or unsettled doubt, needs a new mechanism, past a known bound):
they go to the review record only, so name the ids of declined P2s in `note`.
`notes` (optional) holds non-scoring observations (unsettled doubts,
invented-input remarks, test-hardening ideas, prose caveats) in the review
record only; they never affect the score.
`note` is an optional one-line verdict, and `"kind": "confirm"` marks a round
whose reviewers only checked named fixes. `--reviewers` lists who reviewed this round's change,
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
A 5/5 round with a gap is refused and posts nothing. A 4/5 round is posted as a
comment without approval. `--accept-stale REASON` approves a 5/5 round anyway
and puts the gap and the reason on the card. `--base` is the
base of the change at that head (default: the PR's base) and goes on the card
as a hidden marker. When history was rewritten between two rounds (a rebase,
an amended commit), the two versions of the change are compared, so a rebase
alone counts as zero changed lines. A changed line that moved among the other
changed lines counts. When GitHub gives no patch for a file, both of its
versions count in full. When any comparison lists 300 files or more, the list
can be cut off and the count is unknown: an unknown count is a gap.

**The bound of this count.** After rewritten history the command has only
GitHub's two diffs, and it compares their added and removed lines in order. A
block that moved as a whole to another place in its file, with no other change
in that file, is not seen: the two diffs then have the same lines in the same
order. The diffs do not say where a block is in a way that stays the same
across a rebase or a fix: the lines around a block and its line number also
change when the base branch or a fix changes code near it, so a count that
uses them is hundreds of lines too high on real rebases. The command does not
read the versions of the files. For a file that the base branch changed too,
that needs a replay of the rebase, and after renames and copies GitHub's data
does not say which file of one version is which file of the other. The lines of
a block that only moved were reviewed, at another place, and no real case is
known. The command does not follow a renamed file either: a file that has
another name in one of the two versions counts every changed line of both
diffs.

Every result also has `loop`: the open P0/P1 count of each round
(`"trend": "P0/P1 per round: r1 1, r2 2, r3 1"`), the rethinks so far, and
`rethink` with `due`, `after_round` and `reasons`. The command refuses a round
(`crossfire: not posted: …`, nothing is posted) in two cases:

- a rethink is due after the last round, and no [`rethink`](#rethink) is
  recorded for it;
- the round lists only `--confirmers`, and the round before it left a P0/P1
  open. That makes it a fix round, and its reviewers go in `--reviewers`.

A rethink is due only after a round that left a P0/P1 open: a round with
no P0/P1 open triggers no rethink.
The automatic rethink counts restart after a rethink or a 5/5 score.

`loop.growth` gives the code lines that the fixes added and removed from the
last round's head to this one (`from_round`, `to_round`, `added`, `removed`,
`net`), tests, docs and lockfiles not counted; the review record keeps it
with the round. The numbers are `null` when they cannot be measured: the
history was rewritten between the two heads, or a merge or a new base brought
in lines that are not the fixes' own. `loop.next_fix` names the P0/P1s of this
round that are in an earlier fix or are variants: their fix simplifies or
reverts that code. While a P0/P1 is open, it also names the open P2s, which
the next fix round leaves open, and the exceptions. The result then also
warns when the code grew after such findings or after a rethink
(`growth.after` says which). A warning refuses nothing.
If the change needs review again after 5/5, that review starts a new count.
The trend still shows the full history.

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
  --head SHA --by "Claude Opus 5.6 (xhigh), GPT-6.3 Astra (xhigh)" --input rethink.json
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

Crossfire reads the implementing model from the current Claude Code, Codex or
Antigravity session log. If it cannot identify the model, the note says
“Implementing agent”. Reviewer names stay on the findings and score cards. The
old `--model` and `--user` options are no longer accepted.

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

### `probe`

```
crossfire probe --repo-dir . [--only reviewers|strategists] [--timeout 90]
```

Runs the `command` of each configured model with a one-word prompt, all at the
same time, and prints `ready`, `failed` (with the runner's own error,
such as a usage limit) or `unknown` (the entry has no `command`). The agent runs
it before it starts reviewers or strategists, so that a model with no usage left
is replaced at once. Each probe uses a small amount of that model's usage.

### `tokens`

```sh
crossfire tokens --run myapp-pr52-r2-7f3a [--run ...] [--since-hours 72]
```

Finds the reviewer sessions whose brief starts with `Crossfire run: <id>` in the
local Codex, Claude Code and Antigravity session logs, and prints each
session's model and token counts. `round` and `record` use the same lookup for
`--run`; nothing about tokens is posted.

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
