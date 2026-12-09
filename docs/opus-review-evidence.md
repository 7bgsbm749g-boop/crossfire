# Evidence for opus-review (2026-12-09)

Where the rules in `skills/opus-review/SKILL.md` come from. Only totals are
given here. The raw reviews, judge verdicts and audit labels are kept
privately.

This file is kept out of the skill folder on purpose. The skill holds only
general rules, never examples from the bugs it is tested on, so that a test
does not reward the skill for knowing the answers.

## The test

- 31 PRs from 8 real projects. Each PR has a list of known bugs from its
  crossfire history. An audit by four models (GPT-6.2 Astra, GPT-6.2 Sol,
  Claude Fable 5.2, Claude Opus 5.5) labelled each bug.
- Each PR was reviewed again by Astra, Sol, Fable and Opus, twice: arm A with
  the crossfire severity definitions, arm B with the labels only. That makes
  62 reviews per model.
- A blind judge (Sol) matched each new finding to the known bugs, and checked
  the findings that matched no known bug.
- The transcripts of the reviews were measured with scripts. No model calls
  were made for this part.

## Results

| Measure | Astra | Sol | Fable | Opus |
|---|---|---|---|---|
| Confirmed bugs found (arm A / B) | 53% / 47% | 42% / 43% | 26% / 24% | 14% / 15% |
| Important bugs rated P0/P1 (A / B) | 93% / 53% | 97% / 52% | 56% / 32% | 50% / 42% |
| Minor bugs rated P0/P1 (A / B) | 71% / 22% | 71% / 27% | 9% / 4% | 0% / 0% |

How they worked (median per review):

| Measure | Astra | Sol | Fable | Opus |
|---|---|---|---|---|
| Tool calls | 38 | 27.5 | 27 | 18 |
| Characters read | 334k | 395k | 222k | 115k |
| File reads | 23 | 18 | 18 | 11 |
| Findings | 6 | 5 | 3 | 2 |
| Seconds | 149 | 167 | 357 | 149 |
| Reviews that cut the diff with `head` | 29% | 27% | 47% | 53% |
| Reviews that used git history | 84% | 100% | 90% | 34% |
| Reviews that ran tests | 8% | 6% | 44% | 37% |

- Opus opened the file of every confirmed bug that it missed and that a GPT
  model found (61 bugs, 122 of 122 Claude reviews).
- Opus also had the exact line of the bug in its tool output in 120 of its 122
  reviews of those bugs, and 59 of the 61 bugs are on changed lines. So the gap
  is not what Opus read. It read the line and did not question what the line
  assumes. Astra read whole files, callers and old versions, which is the
  context that shows whether an assumption is true.
- About 27% of Opus's findings matched a confirmed bug; for Astra, 30%. When
  Opus reported a bug, it was right as often as Astra.

## The 61 bugs that only GPT found

| Kind | Count | Example (made general) |
|---|---|---|
| State over time | 17 | A dialog keeps an old item and saves it to another project |
| Real outside behaviour | 16 | An API returns `null` for an empty list, and the page crashes |
| Scope and side effects | 15 | Linking a second platform also syncs a platform the user paused |
| Other people and programs | 10 | Another OS user reads a secret token from the system log |
| False success | 3 | A fill is reported as done after the device changed the value |

## Severity

Opus (arm A) found 19 bugs that the audit called important, and rated 11 of
them P2. Most of the 11 were a sequence of normal user actions that Opus marked
as an "invented input", or a false success, such as exit status 0 after a
failed job.

## Worth the code

A blind check of 15 large fixes, each from a finding that only a GPT model
reported:

| Verdict | Fixes | Code lines added |
|---|---|---|
| Worth it | 9 | 555 |
| Fix too big (the problem was real) | 3 | 1,179 |
| Not worth fixing (rare, small harm) | 3 | 151 |

So most of the extra findings were worth fixing. The extra code came from large
fixes, and the findings that were not worth it were rare cases with a small
harm. The judge was a single Claude model.
