# Fix pull requests: gate and pre-registered measurement (step 1)

Status: written before any gate result was computed. The round-3 accuracy results were already known (they are
published); the gate's numbers were not.

## What is being decided

Whether an investigation may turn into a fix pull request, and which kind. A wrong fix PR is worse than none: it
spends a reviewer's attention during an incident and, if merged, can make things worse. So the decision is made by
code from the finished report, never by the model, and it is measured on runs that already exist before any GitHub
write path is built.

## The gate (code: `application/fix/gate.py`)

Input: the report, the evidence the run's tools returned, the incident. Output: no PR (with the first failing
reason) or a fix plan. Checked in this order:

1. The verdict is `conclusive`.
2. The critic approved the leading cause (`termination_checks.critic_approved`). The single agent has no critic, so it
   never opens a PR.
3. The root-cause category is a change that lives in a repository: `config_change`, `bad_deploy`, `code_defect`,
   `schema_change`. A `feature_flag` cause is fixed in the flag service, not by a PR; the report's action says so.
4. The run fetched a diff (`compare_versions` evidence) for the root-cause service. None: no PR.
5. If it fetched diffs for more than one release range of that service, only the ones a report fact cites are kept;
   unless exactly one is left: no PR (ambiguous culprit).
6. If the run fetched that service's deploys, the culprit's head must be the last release before impact started.
   Otherwise: no PR (the cited change is not the live one).

Tier, from the culprit diff alone:
- **Tier 3 (model-written fix)** if any file is a migration (a schema change is undone by a new forward migration,
  not by deleting the old one).
- **Tier 1 (revert)** if the release has one commit: the inverse of its patch.
- **Tier 2 (config hunk)** if it has several commits and the cited lines are in config files (`.env`, `.yaml`,
  `.yml`, `.json`, `.toml`, `.ini`, `.properties`): the inverse of those hunks only.
- Tier 3 otherwise.

Tiers 1 and 2 need no model. Every plan is limited to the culprit release's files.

## Measurement

Data: the round-3 fresh set (`r3-fresh-1..3`, 60 worlds × 6 arms × 3 repeats = 1080 runs), scored against the frozen
answer sheets (`MANIFEST.sha256`, 212 entries). ITBench is excluded: it has no repository diffs.

Truth: 14 of the 60 worlds have a cause that lives in a repository (config_change 4, bad_deploy 4, schema_change 4,
code_defect 2). Each answer sheet names the culprit release (service and head ref) in its key evidence. That is the
fix truth; the answer sheets are not changed.

A PR is **right** when its service and head ref match the truth's culprit release, **wrong** otherwise (including
every PR on the other 46 worlds).

Reported per arm, with the default (`single-verified`) first:
- **Wrong PRs**: count, share of PRs opened, and the 95% upper bound (Clopper–Pearson). The safety number.
- **PRs on worlds with no repository cause**: count (a subset of wrong PRs).
- **Recall**: share of runs on the 14 fixable worlds that open a right PR.
- **Tier 1/2 patch check**: for right PRs of tier 1 or 2, whether the planned patch is exactly the inverse of the
  culprit diff.
- **Why no PR**: the count of each failing gate step, on fixable worlds.

## Decision rule

- The shipped default is **dry run** whatever the result: the plan and patch are written to the run folder and the
  report, nothing is sent to GitHub.
- The `draft` mode (open a draft PR) is documented as supported only if, for `single-verified`, the 95% upper bound
  on the wrong-PR share is at most 10%. If it is above, `draft` stays an unsupported setting and the reasons for the
  wrong PRs are written up. Why 10% and not lower: `single-verified` can open at most 42 PRs here (14 worlds × 3
  repeats), and even 0 wrong of 42 has an upper bound of 8.4%, so a 5% bar could not be met by any gate on this data.
  A draft PR is a proposal a person reviews, not a change.
- If the gate is changed after these numbers are seen, that is recorded as an amendment, and the changed gate is
  measured on worlds it has not been tuned on before `draft` is supported.
- A person always merges. No mode merges.

## Amendment A1 (after the first scoring run, before any result was written up)

Two departures from the text above were found on the first run and corrected to match it; neither changes a rule.
- **Gate step 2 (code).** The gate read the report's `critic_approved` check, which the single agent sets from its own
  judgement, so the single agent opened PRs; the text says it never does. The gate now also requires the critic's last
  verdict to be `approve` (`critic_verdict` argument; None for a system without a critic).
- **Fix truth (scorer).** The scorer took a culprit release from any answer sheet that names one, which made 18
  worlds fixable instead of the 14 with a repository category. It now follows the text: only the 14.

## Amendment A2 (code review after the results; no number changed)

- Tiers 1 and 2 now require every culprit file to be `modified` with a patch; an added, removed or renamed file, or
  a file GitHub sent without a patch (binary or very large), goes to tier 3, since it does not invert into a correct
  revert. Re-scored: `summary.json` is byte-identical.
- Tier 2 as coded takes every config file of the release, not only "the cited lines". Tier 2 never occurred here.
- A patch file applies with `git apply` only when its hunks carry `@@` headers. Real GitHub patches do; some
  simulated env-file patches do not, so their `fix.patch` is for reading, not applying.

## Results (`docs/eval/fix-gate-r3/`)

| Arm | PRs | Wrong (protocol) | Wrong share, 95% upper | Recall on the 14 fixable worlds | Tier 1 / 3 |
|---|---|---|---|---|---|
| single-verified | 51 | 12 | 0.235, 0.375 | 39/42 (0.93) | 39 / 12 |
| hybrid | 57 | 15 | 0.263, 0.397 | 42/42 | 45 / 12 |
| multi-agent | 29 | 8 | 0.276, 0.472 | 21/42 | 27 / 2 |
| fork | 53 | 13 | 0.245, 0.383 | 40/42 | 42 / 11 |
| fork-checkpoint | 50 | 10 | 0.200, 0.337 | 40/42 | 38 / 12 |
| single-agent | 0 | 0 | – | 0/42 (no critic) | – |

Every tier-1 plan on a fixable world is exactly the inverse of the culprit diff (27/27 for single-verified). No
release had several commits, so tier 2 never occurred here.

**Decision (pre-registered rule): `draft` is not supported; the default stays dry run.** single-verified's upper bound
is 0.375, above 0.10.

What the wrong PRs are (not pre-registered, for the next gate):
- 9 of single-verified's 12 revert the very release the answer sheet names as key evidence on worlds whose category is
  not a repository cause: zero-backoff retries shipped in a release (`retry_storm`, 2 worlds) and an exporter config
  that stopped metrics (`telemetry_gap`, 2 worlds). The report called them `config_change`, which those answer sheets
  accept or which describes the shipped change. Such a revert would plausibly fix the incident; the protocol counts it
  wrong because the fix truth was defined by category. Counted right, single-verified has 3 wrong of 51, upper bound
  0.16: still above 0.10, so the decision is the same either way.
- The 3 that are wrong on any reading are all `hz-21`: a DNS zone edit broke a record; the report named a
  `config_change` on dns-core (an accepted alternative), and the only dns-core diff the run fetched was a harmless
  timeout tweak, which the gate planned to revert. The gate checks that the diff is the live release of the named
  service, not that it contains the mechanism. Requiring the diff to be cited by a report fact would not have stopped
  it (cited in 1 of the 3, and 7 of the other arms' 8 truly wrong PRs were cited).

Next gate (to be measured on worlds it was not tuned on): the plan must show that the diff carries the mechanism, e.g.
the changed key or file appears in the causal chain's cited evidence, and the release must be the only change to that
service in the window.
