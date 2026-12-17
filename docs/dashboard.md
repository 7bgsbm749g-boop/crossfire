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
  disagreements appear under Rejections. Each model gets an equal share of a
  joint discovery. Unknown means the record has no finder. Other includes
  names outside the display list in `bin/crossfire_stats.py`.
- Cumulative totals start at the first day in the selected UTC range.
  By round counts first reports at each recorded round. Fewer PRs reach
  later rounds. The tooltip shows how many reached each round. Select a
  point and open a review to plot its P0, P1 and P2 trends. Zero means
  no new bugs of that severity were recorded in that round. Findings with
  no known round appear only in date views. Back restores the overview.
- Convergence flags new P0 or P1 reports on a line added or changed since
  the previous review. Repeat files counts new findings in a file after
  two earlier rounds with new findings there. Late finds starts at round
  three. These are leads for inspection. They cannot prove that a fix
  caused a fault or that a report was unnecessary.
- Growth measures additions plus deletions against the merge base, including
  tests and documentation. Daily and cumulative group paired PR sizes by
  first review date. By round compares mean original size with mean size at
  the next reviewed commit for the same PRs. This round shows the change
  since the preceding snapshot. The overall comparison stops at the first
  gap. Selecting a reviewer compares only their individual pairs, summing
  their before and after sizes by first review date. The reviewer table uses the
  median change in size from one review to the next. A round can have
  multiple reviewers. These changes include any other edits between reviews.
  Missing and rebased commit pairs do not supply round deltas.
