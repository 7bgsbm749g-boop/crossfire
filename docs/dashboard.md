# Dashboard

The dashboard is optional. The command does not send data to a server by
default. Set `record_dir` first. Put a separate `dashboard.json` beside
the user configuration file, outside all repositories. For example, a local
installation can use this configuration.

```json
{
  "database": "~/.local/share/crossfire/stats/dashboard.db",
  "export": "~/www/crossfire/data/daily.json"
}
```

Keep the database and the review records outside the web root. Copy the files
from `dashboard/` to the root of the site and copy `assets/logo.svg` and
`assets/wordmark.svg` to its `assets/` folder. Serve the JSON with revalidation
enabled. To rebuild the snapshot from SQLite, run
`python3 bin/crossfire_stats.py --refresh`.

Both `round` and `record` update the index after saving the JSON record. Each
finding has one key per repository, PR or branch, and finding id. Repeated
submissions update the existing row. A publication error leaves a warning in
the command result. Use a local filesystem for SQLite. Back up the database
with SQLite's backup command.

To use one index from a second computer, install the executable
`bin/crossfire_stats.py` as `~/.local/bin/crossfire-stats` on the index host.
The second computer's user-level `dashboard.json` can then contain
`{"ssh_host":"my-index-host"}`. Set `ssh_executable` to an absolute executable
path if needed. This uses an existing SSH account with batch access. The client
queues records while offline and retries them on subsequent submissions or
with `--refresh`. Only configure a trusted host. Private paths, repository
names and finding identifiers stay in the private index and transfer queue.

## Interpretation

- The public file contains dates in UTC, model names, outcomes, severity,
  round scores and line counts. Public PRs can also include links, titles
  and published finding summaries. Private and local records are anonymous
  in the export. Numbers and dates can still reveal activity. Check the
  snapshot before publishing. If a public repository changes visibility,
  remove its public labels from the index and refresh the snapshot.
- Bugs found counts rated findings once, on their first day. Declines and
  disagreements appear under Rejections. They include real P2s that the review
  rules decline, so they do not measure how accurate a model is. Each model
  gets an equal share of a joint discovery. Findings with no recorded finder are left out. Other includes
  names outside the display list in `bin/crossfire_stats.py`.
- Cumulative totals start at the first day in the selected UTC range.
  By round counts first reports at each recorded round. Fewer PRs reach
  later rounds. The tooltip shows how many reached each round. Select a
  point and open a review to plot its P0, P1 and P2 trends. Zero means
  no new bugs of that severity were recorded in that round. Findings with
  no known round appear in Daily and Per review. Back restores the overview.
- Convergence flags new P0 or P1 reports on a line added or changed since
  the previous review. Repeat files counts new findings in a file after
  two earlier rounds with new findings there. Late finds starts at round
  three. These are leads for inspection. They cannot prove that a fix
  caused a fault or that a report was unnecessary.
- Growth measures additions plus deletions against the merge base, including
  tests and documentation. Daily groups paired PR sizes by
  first review date. By round compares mean original size with mean size at
  the next reviewed commit for the same PRs. This round shows the change
  since the preceding snapshot. The overall comparison stops at the first
  gap. Selecting a reviewer compares only their individual pairs, summing
  their before and after sizes by first review date. The reviewer table uses the
  median change in size from one review to the next. A round can have
  multiple reviewers. These changes include any other edits between reviews.
  Missing and rebased commit pairs do not supply round deltas.

## Confidence

Crossfire scores each round from its open (unresolved) findings. Any P0 gives
1/5, multiple P1s give 2/5, one P1 gives 3/5, unhandled P2s alone give 4/5, and
no open findings gives 5/5 (real low-severity P2s that are explicitly tracked
in a follow-up issue, declined as a new mechanism, or documented as a known
bound count as resolved/tracked rather than holding the score at 4/5). The
score can fall when a later review finds a new bug.

Confidence compares the first and latest recorded scores for the same PRs.
The headline shows the mean latest score. At 5/5 is the share whose latest
score is 5. A model filter selects PRs that model reviewed. Each PR counts
once, including when multiple models reviewed it.

- Daily groups PRs by the UTC date of the first scored review.
- Cumulative shows the running mean through each date or review.
- By round compares the first score with the score at that round for PRs
  that reached it. The tooltip gives the number of PRs behind each point.

Open a PR to see its score history. Within a PR, Daily uses the last score
for each day and Cumulative carries that score forward across quiet days.
The Findings tab shows new P0, P1 and P2 counts for the same PR.

## Per review and repository filters

Choose Daily or Per review independently of the chart scale. Cumulative
adds findings or PR sizes through each point, starting at the beginning
of the selected range. Points with no matching findings stay at zero.
By round groups the data separately.

Per review gives each reviewed PR one point, in order of its first review.
The date range selects PRs by that date. Findings includes all rounds of
each selected PR, including reviews with zero matching bugs. Entries with
only finding history use the earliest finding date. Confidence compares the
first and latest scores. PR growth includes reviews with comparable sizes.
Open a point to inspect that PR, even in Cumulative, or use the arrows
to step between reviews.
Within a PR, By round shows the individual rounds.

The repository filter applies to all charts and CSV downloads. Public
repositories appear by name. Private and local reviews share one anonymous
option. The export includes relative review order without precise times.

## Models and review methods

The legend chips under each chart are the model filter. Select one or more
chips to keep only those reviewers; select a chip again to remove it. With
none selected, all reviewers count. Hovering a chip highlights its series.
The chips keep each reviewer's unfiltered share, so the selection does not
change them. In Findings a finding counts once, split equally among its
selected finders, and Per review and By round keep only the PRs and rounds
the selected reviewers reviewed. In Confidence and PR growth the filter
selects the PRs and rounds the selected reviewers reviewed. By severity
draws P0, P1 and P2 lines and keeps the reviewer chips.

A model can follow a review method, a skill in this repository such as
`opus-review`. The review record stores the method of each reviewer, read
from the reviewer's brief or else from the config. A model with a method is
a separate reviewer everywhere: "Claude Opus 5.5" means its reviews without
a method and "Claude Opus 5.5 + opus-review" its reviews with that method,
drawn in a lighter tint. A finding belongs to the reviewer of the round that
first reported it. A round with no recorded method counts as no method.
