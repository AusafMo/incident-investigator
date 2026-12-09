# Regression check by replay (instead of a new benchmark)

Question: does the release code (commit 797875e) investigate the same way as the code round 3 measured
(tag `eval-r3-code` = 8cfb8f4)? If so, round 3's results (`docs/eval/r3-fresh-analysis.md`,
`docs/itbench/r3-itb-analysis.md`) describe the release and no new benchmark is needed.

Since the freeze, the only change on the investigation path is a hook in `application/agents/runtime.py` that
team-fork uses; the rest is team-fork itself (an experiment), CLI, console, packaging and grader bookkeeping.

Method: the 120 single-agent and single-verified runs of `r3-fresh-1` (60 worlds) replayed offline from their
recordings (`LLM_MODE=replay`, per-run cache, the launch command's settings), once on the release code and once on
the frozen code. No model calls.

| | Release code | Frozen round-3 code |
|---|---|---|
| Runs replayed to the end | 100 | 100 |
| Replay misses | 20 (12 single-agent, 8 single-verified) | the same 20 |
| Outcome, verdict, root cause, cited ids, queries, strict score, termination: identical to the other column | 120 of 120 | |
| Of the 100 that replayed, identical to the original recorded run on those fields | 100 of 100 | 100 of 100 |

Result: the release code behaves identically to the frozen code on every run checked, so the round-3 numbers stand
for the release. Hybrid and the multi-agent team are not covered: they run agents in parallel and are not claimed to
replay (EVAL_PROTOCOL_R3 row 16); their code path is unchanged since the freeze apart from the same runtime hook.

Found on the way: 20 of 120 single-agent and single-verified runs (17%) do not replay even on the frozen code; they
diverge late in the run (after 24–54 model calls). The protocol's pre-freeze check (6 of 6) did not show it. It does
not affect round 3's scores, which come from the recorded live runs, but "replays exactly" holds for 83% of these runs,
not all. Not investigated further yet.
