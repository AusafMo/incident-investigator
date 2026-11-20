# Final-run design, pre-registered protocol and data requirements

> **About the review.** The protocol and the final review were written by an AI model (Claude Fable), run as a
> sub-agent of the coding assistant, not by a person. It is a second model, not an independent party: it had the
> project's context, designed the protocol, and later reviewed the run it designed. Its numbers can be checked
> against the committed grade files with `scripts/analyze_final.py`.
> (Note added after the run.)

Status: pre-registered before any run on the held-out set. Frozen commit: `eval-final-code` = `ab3f229fc9ae3d4142b59da53f34f8ac7e6adaf6` (held-out seed). Answer-sheet manifest hash: `027d7687f1057874bdfd4081f2c992e2ca625ff425fbcbdb4b20b28bd5dfd8c6`. Any deviation after launch is logged in §2.10.

## 1. Design changes

Principle: the four arms differ in exactly one dimension, *who may stop the investigation and who does the digging*. Everything else (tools, gate, confidence, caps, prompts' method, model settings) is identical, and every rule added here applies to every arm that has the component it governs. No change below encodes scenario content, and none was derived from a held-out scenario.

Priority order (1 = must-have before the freeze).

**1.1 Verifier may not block on evidence no tool produced** (all verifier arms: multi-agent, hybrid, single-verified). `tools.py` `submit_verdict`, `insufficient` branch (lines 360-367): `missing` becomes a list of `{source: <data tool name | "none_available">, detail: str}`. The verdict is refused unless, for every item, either (a) `source` is a data tool and the ledger holds a result from that tool for the leader's service with completeness FAILED/NO_DATA/PARTIAL, or (b) `source == "none_available"` and the item names what system would hold it. In the final round, if the computed gate passes, `insufficient` is refused unless `failed_check ∈ {rival, origin}` is named with `evidence_ids` (the same rule as `challenge`, line 377). `critic.md` lists the available data tools verbatim ("These are the only sources; do not ask for others"). Fairness: this makes the verifier's blocking power symmetric with the gate the single agent faces; it does not tell the verifier what the answer is. It would have converted tuned-v2 sc-07 (leader P=0.72, "x509 dates" requested) into a decision either way.

**1.2 Symmetric under-claim rule for every arm.** `tools.py` `submit_report`: if `verdict == "inconclusive"` while `assessment.check(st)` passes all computed checks except `critic_approved`, the report must carry `failed_check` and `missing_evidence` in the same `{source, detail}` form as 1.1, with the same refusal rule. Applies to the single agent's own report, the reporter (multi-agent) and the investigator (hybrid, single-verified). Fairness: the single agent's under-claiming (round 1, sc-03/04/08) and the verifier's over-scrutiny are the same failure; both arms now face the same structured requirement.

**1.3 Convergence cap independent of `round`.** `tools.py:252` `MAX_ACTIVE_FROM_ROUND_2` currently fires only when `st.round >= 2`, i.e. never for the single agent (its `st.round` stays 1) and only after the first `verify()` for the verified arms (`hybrid.py:84`). Replace with: cap of 3 active hypotheses once the run has spent ≥ 50% of its data-tool cap *or* `st.round >= 2`, whichever first. All arms.

**1.4 One approval policy, one cap set, no extension.** `domain/budget.py` `BudgetCaps` gains `extension: bool = False`; `run_context.py` `extension_available` returns False when caps say so; `orchestrator.py:84-89` honours it. Final-run caps for every arm: `rounds=3`, `tool_calls=60`, `tokens=4_000_000` (safety only), `wall_seconds=3000` (safety only), `web_searches=0`. Multi-agent has 3 rounds; hybrid and single-verified have 3 verifications (`MAX_VERIFICATIONS`); the single agent has one pass. The single agent keeps self-approval (`baseline.py:91-92`): that *is* the arm. The asymmetry you flagged is handled by scoring (§2.6), not by weakening the baseline.

**1.5 Delegation budget hygiene** (hybrid only, but it is a correction of a self-inflicted handicap, not an advantage). `hybrid.py` `delegate`: refuse when `caps.tool_calls − usage.tool_calls < WORKER_CALLS + 4` ("not enough budget left to delegate; query directly"), and set the worker budget to `min(WORKER_CALLS, remaining − 4)`. `middleware.py` `ToolGuard`: append "`N data queries left in this run`" to every data-tool result for every arm (today only the per-task note exists). Fairness: workers still spend the shared cap (the question is "at equal cost"), but the investigator is no longer starved blind.

**1.6 Prompt consistency.** `prompts/single_agent.md` currently says "Nobody reviews your work" and is concatenated before `verify.md` ("your work IS reviewed") for the verified arms (`baseline.py:36`). Split: the method (steps 1-6) stays in `single_agent.md`; step 7 moves to `self_verify.md` (single-agent only) with identical check wording to `critic.md`; verified arms get `verify.md`. `_common.md` line 1 becomes "You are investigating a production incident" (it is shown to the single agent too). No content change to the method.

**1.7 Origin check as a required field, not a gate rule.** `tools.py:246` `propose_hypothesis` gains `upstream_considered: str` (min 15 chars): "which dependency of this service you examined and why the chain does not start there". All arms. Fairness: a method requirement (five-whys), uniform, content-free; it does not change the computed probability. Not a gate rule, because a deterministic "dependency has errors ⇒ origin fails" rule would encode answer-sheet logic (sc-06 and itb-080 cut the other way).

**1.8 Function-call safety caps at scale.** `baseline.py:30` `max_function_calls` 80 → 120 for all single-context arms (state tools count against it; scaled worlds need more facts). `roster.py` critic 8 → 12 (same verifier in three arms). These are safety caps, not the controlled resource; the controlled resource is `tool_calls=60`.

**1.9 Record every control in `meta.json`.** `service.py` `investigate()`: add `git_sha`, `caps`, `llm_thinking`, `llm_reasoning_effort`, `concurrency`, `batch`, `truth_manifest_sha`. Nice-to-have but cheap; required for the quotable run.

**1.10 Nice-to-have.** `assessment.describe_state`: show evidence newest-first and cap at 80 excerpts, with `view_state(section=...)`; applies to all arms equally and bounds the multi-agent's per-round re-reads at scale.

Not changed, deliberately: the confidence function, thresholds (0.60 / 0.25), priors, the reconciler, the orchestrator's planner, `D-45` category rule. Changing any of these after seeing results would be tuning.

## 2. Evaluation protocol (pre-registered)

**2.1 Arms.** `single-agent` (A), `single-verified` (V), `hybrid` (H), `multi-agent` (M). Primary contrasts: V−A, H−A, M−A. Secondary: H−V (value of delegation given verification), M−H (value of splitting the theory).

**2.2 Hypotheses.** For each primary contrast on strict accuracy (§2.6): H0: |Δ| ≤ δ. H1: |Δ| > δ. δ = 0.15 (minimum effect of interest): an architecture costing 2-5× must win at least ~1 scenario in 7 to be decision-relevant. α = 0.05 two-sided, Holm-corrected over the three primary contrasts (secondary contrasts reported with unadjusted 95% CIs and labelled exploratory).

**2.3 Decision rules, stated now.**
- "Collaboration helps" (for an arm): Holm-adjusted CI of Δ excludes 0 and the point estimate ≥ +δ.
- "Hurts": CI excludes 0 and point estimate ≤ −δ.
- "Equivalent (no difference)": TOST — the 90% CI of Δ lies entirely within [−δ, +δ].
- "Inconclusive": anything else; reported as such, never as "no difference".
- Cost: report the ratio of total tokens and of model calls (arm / A) with bootstrap 95% CIs. No decision rule; cost is descriptive.
- The headline sentence will be chosen from these four templates by the rule, not by the author.

**2.4 Unit of analysis and statistics.** Unit = scenario. Per-scenario score per arm = mean over repeats. Δ = mean over scenarios of the paired difference. Inference: (i) two-level bootstrap, 10 000 resamples — resample scenarios with replacement, then repeats within each scenario, percentile CI; (ii) exact sign-flip permutation test on the per-scenario paired differences as confirmation. Analysis code `scripts/analyze_final.py` is written and run on `docs/eval/main/` before the final run; its output on that data is committed so the analysis is fixed. Scenario sets (held-out synthetic, ITBench, contaminated sx) are analysed separately; only the held-out synthetic set drives the headline.

**2.5 Repeats and sample size.** Observed: round 1 per-scenario paired SD ≈ 0.26 with 3 repeats (lenient score; strict is similar: binary SD 0.46/√3 per arm). With k = 5 repeats, paired SD ≈ 0.20. With n = 30 scenarios: CI half-width ≈ 0.072 (unadjusted), ≈ 0.087 (Holm-adjusted); power ≈ 95% for δ = 0.15 and ≈ 60% for 0.10. Decision: **30 held-out scenarios × 5 repeats × 4 arms = 600 runs** (primary), **ITBench 16 scenarios × 3 repeats × 4 arms = 192 runs**, **sx-01..14 × 3 repeats × 4 arms = 168 runs** (contaminated, secondary). Jobs are ordered repeats-outer (`runner.py:35` already does this) so that stopping after any complete repeat leaves a balanced design; the pre-registered fallback is "stop at the last complete repeat ≥ 3 if the wall clock exceeds 6 h", decided by the clock.

**2.6 Grading spec.** Outcomes (conclusive truth): MATCH (conclusive, (service, category) ∈ accept); SERVICE_ONLY (conclusive, service ∈ accept services, category ∉); UNDECIDED_RIGHT (not conclusive, leader ∈ accept); UNDECIDED_WRONG; MISMATCH (conclusive, neither); CRASH. Inconclusive / no_incident truths keep PASS / PARTIAL / FAIL.
- **Primary: strict accuracy** = 1 for MATCH or PASS, else 0.
- **Secondary: calibrated score** = MATCH/PASS 1.0; UNDECIDED_RIGHT 0.5; inconclusive on a no_incident truth 0.5; SERVICE_ONLY 0.25; UNDECIDED_WRONG 0; MISMATCH −0.5; FAIL −0.5; CRASH 0. This is where a confident wrong answer costs more than a correct inconclusive.
- Also reported: legacy lenient score (for continuity with rounds 1-2), service-only accuracy, confident-wrong rate, undecided-right rate, chain coverage, key-evidence recall, grounding precision (must be 1.000; anything less is filed as a bug, not a result).
- `grader.py:61` loses the "service OR category" clause; `partial` lists are dropped from new answer sheets; `accept` must list every defensible (service, category) pair, justified in `notes`, written before any run.
- Answer sheets are frozen by a manifest (`data/ground_truth/MANIFEST.sha256`); the grader refuses to run if a file's hash differs.
- ITBench scoring (replaces `itbench.compare`, §3.4): service credit only if the named service ∈ E, the fault-entity set from `ground_truth.yaml` (`groups[root_cause: true].filter` regexes, plus the workloads a chaos object targets as parsed from `fault[].condition` against the imported catalogue); category credit via a fixed map (Change → {bad_deploy, config_change, feature_flag, schema_change}; Configuration → {config_change}; Resource → {resource_exhaustion, noisy_neighbour}; Network → {dependency_outage, dns_failure}). ITBench strict = service ∧ category class; also report the "first-alerting-service floor" (what naming the first alert's service would score) so trivial credit is visible.

**2.7 Cost metrics.** Primary: total tokens per run (uncached input, cached input, output reported separately; no pricing) and model calls. Secondary: wall latency under the controlled batch (§2.8) with the caveat that it is load-dependent. Also: cap-bound runs per arm (tool_calls / rounds / verifications exhausted), verifier verdict distribution, delegations per run, provider errors per 1 000 model calls.

**2.8 Controls.** One model: `deepseek-v4-1-flash-261017`, `LLM_THINKING=enabled`, `LLM_REASONING_EFFORT=high` (set explicitly, not provider default), `FIRECRAWL_API_KEY` empty (no external nondeterminism), `KB_DIR` unset (ephemeral KB), `LLM_MODE=record` into a fresh `LLM_CACHE_DIR=runs/llm-cache-final`, `runs_dir=runs/final`. Caps per §1.4, identical across arms, passed explicitly on the command line and echoed in the log. Concurrency 16, one batch per scenario set, jobs interleaved scenario-major, arm-minor; nothing else may call the provider during a batch. Frozen commit tagged `eval-final`; `git status` must be clean; no code, prompt, scenario or answer-sheet change between pilot and final or between batches (the three batches run from the same tag). Crashed runs: `runner.py:44-46` records a `Grade` with outcome CRASH, score 0, and the exception, instead of dropping it; CRASH counts in the primary analysis (intention-to-treat) and a sensitivity analysis excluding crashes is reported. A batch is re-run in full only if provider errors exceed 2% of model calls or a batch-level infrastructure failure occurs; the discarded batch is kept under `docs/eval/<batch>-aborted/`.

**2.9 Held-out data.** Contaminated (tuned on, directly or via the round-1 RCA): sc-01..14, dev-01..03, sx-01..14, itb-016/021/034/080. They are run (sx, itb) only as secondary sets, labelled "in-sample". The headline set is `hx-01..30`, generated by `scripts/scenarios/heldout.py` (§3) from a pre-registered fault/difficulty matrix with seed = SHA of the `eval-final` tag, so the author cannot choose the seed. No arm is run on any hx scenario before the final batch; the pipeline is piloted on sx-02 and sx-09 only. If a generator defect is found on hx during the final run, the whole hx batch is aborted and all 30 are regenerated with seed = SHA of the fix commit; this is logged. ITBench: 12 new scenarios chosen by the rule in §3.4, imported after the freeze, never run before the final batch.

**2.10 Reported regardless of outcome.** `grades.jsonl` for every run; `summary.json` with CIs for all contrasts and all metrics; per-scenario table for all arms; the decision-rule outcome per contrast; cap-bound, crash and provider-error counts; verifier and delegation statistics; the manifest hashes and tag; the pilot results; a deviations log (empty if none); both strict and lenient scores; the sx and ITBench secondary tables with the alert-service floor.

## 3. Data requirements, and the changes needed

**3.1 Requirements for synthetic worlds.**
- Scale: 40-60 services; 20k-60k log lines over the −90..+45 min window; 500-1500 metric series (4-6 metrics per service, 2-4 pod labels); spans for ≥ 40% of services, not only the fault path; a 72 h change history with 15-30 deploys, 5-10 flag changes, 10-20 Kubernetes object changes.
- Symptom propagation: every direct caller of the faulty service shows degraded RED metrics and "upstream X" error logs within 0-2 min, attenuated 30-70%; tier-1 paths propagate two hops; alerts fire on a *symptom* service (not the origin) in ≥ 60% of scenarios.
- Noise: bursty (Poisson clusters of 5-30 lines), hourly batch cycles on ~30% of services, correlated wobble through shared infrastructure; and, critically, **3-5 background "movers" per scenario whose error rate or latency steps in the window for unrelated reasons** (a cron, a deploy, a retry burst that self-heals). Without movers, `scan_metrics`/`scan_errors` (ranked by change around the pivot) make the filler invisible and the scaled world is as easy as the small one.
- Decoys: one near-miss deploy on a direct dependency of the faulty service 10-25 min before impact with a plausible diff (timeout 2000→2500 ms, pool size, a log-level change); one config or flag change on the symptom service itself; one change after impact (timing-eliminable); the existing harmless decoys stay.
- Tool faults on the filler path too: per scenario, 1-3 rules drawn by seed from {429 on first `scan_metrics`, timeout on one `query_logs` for the faulty service, partial coverage on `search_traces`, `server_error` ×2 on `list_deployments`}; in 20% of scenarios one source kind returns NO_DATA for the whole window.
- Answer sheets: `accept` enumerates all defensible pairs; key evidence has ≥ 2 items of different kinds; the origin and the first-alerting service differ in ≥ 60% of conclusive scenarios.
- Validation independent of the arms: `scripts/scenarios/validate.py` asserts, through the synthetic upstreams, that every key-evidence item is reachable by some tool with status OK, every accepted service is in the catalogue, categories are in the taxonomy, and impact time is inside the metric window.

**3.2 Fault and difficulty matrix for hx-01..30.** 23 conclusive: bad_deploy 3, config_change 3, feature_flag 2, schema_change 2, dependency_outage 2, certificate_expiry 1, dns_failure 1, clock_skew 1, resource_exhaustion 2, quota_limit 2, retry_storm 1, data_pipeline_failure 1, telemetry_gap 1, gc_pause 1, noisy_neighbour 1, code_defect 1 (every category at least once; demand_change appears only as a no_incident truth); 4 no_incident; 3 inconclusive (missing-evidence truths). Difficulty, assigned before authoring: easy 6 (alert on origin, one hop), medium 14 (alert on caller, near-miss decoy), hard 10 (two hops, one source NO_DATA or contradicting timestamps, a mover that outranks the origin in `scan_errors`). The matrix is the only input the author controls; instances are sampled by seed.

**3.3 Judgement of `scale.py` against 3.1.** Meets: service count (43-45), log volume (13.8k; sx-11 49k), determinism, harmless decoys, baselines. Fails: no propagation (filler never calls the fault path); uniform constant-rate noise (invisible to pivot-ranked scans); no movers; no spans for filler (0 spans, so `search_traces` only ever finds the fault path); no per-pod cardinality; no tool faults or NO_DATA on filler; decoys never touch the failing path; no Kubernetes object changes or tickets for filler; the answer sheet is copied, so hx cannot be produced by this script. Changes: extend `scale.py` into `heldout.py` with (a) a dependency graph that wires 2-4 filler services as callers of the scenario's fault path and of its symptom service, with propagated RED degradation; (b) a noise model with Poisson bursts, batch cycles and 3-5 movers; (c) spans for 40% of services; (d) pod labels; (e) near-miss decoys on the fault path plus one post-impact change; (f) seeded `faults.json` rules; (g) fault templates per category that author the fault instance (service names, diffs, logs, metrics, answer sheet) from parameters, so the author writes 17 templates once and the seed picks instances.

**3.4 ITBench.** Requirements: all result-bearing sources imported (D-44 holds); the impact-time rule (D-48) is kept but acknowledged as chosen with answer knowledge on the 4 contaminated scenarios, frozen, and applied unchanged to new ones; no pre-burst variants in the quotable set. Selection rule, to avoid cherry-picking: list the `sre/v0.2` snapshot directory, sort scenario numbers ascending, exclude 16/21/34/80, import in order, keep the first 12 whose import yields ≥ 1 firing app-namespace alert and a `ground_truth.yaml` with a `root_cause: true` group; record every skipped number and its reason. Changes: rewrite `itbench.compare()` per §2.6 (entity set from `groups`, category map, alert-service floor); the importer writes `answers/itb-NNN.entities.json` (E) at import time; `cli.py` `itbench run` takes the same caps as `eval` and the same repeats/interleaving; 3 repeats.

**3.5 No arm gets data shaped to its strengths.** The generator is parameterised only by (category, difficulty, seed). Worlds are produced, validated and frozen before any arm runs. The same tool-fault rules and NO_DATA windows hit every arm (deterministic per run). Workers, specialists and the single agent see identical connectors and caps. The author does not inspect arm behaviour on hx before the final batch, and the pilot uses contaminated sx scenarios only.

## Implementation checklist (ordered)

1. must — `tools.py` `submit_verdict`: structured `missing`, ledger check, final-round rule (§1.1); `critic.md`: list of tools. Tests in `tests/application/test_verifier.py`.
2. must — `tools.py` `submit_report`: structured under-claim rule (§1.2). Tests.
3. must — `tools.py:252` convergence cap by budget fraction (§1.3). Test in `test_agents.py`.
4. must — `domain/budget.py` `extension` flag; `run_context.py`; `orchestrator.py:84`; `cli.py` passes `--rounds/--tool-calls/--tokens/--wall-seconds/--no-extension` to `eval` and `itbench run` identically (§1.4).
5. must — `hybrid.py` delegate refusal and worker budget; `middleware.py` run-level "N left" note (§1.5).
6. must — prompt split: `self_verify.md`, neutral `_common.md`, `baseline.py:36` (§1.6). `tests/evaluation/test_grader.py::test_prompts_carry_no_scenario_content` still passes.
7. must — `grader.py`: new outcomes, strict + calibrated scores, remove service-OR-category clause, manifest check; `runner.py`: CRASH grades, CI-ready summary, `git_sha` in `meta.json` via `service.py` (§2.6, §2.8, §1.9).
8. must — `scripts/analyze_final.py` (two-level bootstrap, sign-flip test, Holm, TOST); run on `docs/eval/main/`, commit output.
9. must — `scripts/scenarios/heldout.py` + 17 fault templates + `validate.py` (§3.1-3.3); generate hx-01..30 with seed = tag SHA; write `data/ground_truth/MANIFEST.sha256`.
10. must — `evaluation/itbench.py`: `compare()` rewrite, entity file, selection script `scripts/itbench_select.py` (§3.4); import 12 new scenarios.
11. must — pilot: `eval --batch pilot --scenarios sx-02,sx-09 --systems all --repeats 1` on the tag; fix, re-tag, re-pilot until clean; then final batches `final-hx`, `final-itb`, `final-sx`.
12. nice — `tools.py:246` `upstream_considered` (§1.7); `roster.py`/`baseline.py` safety caps (§1.8); `describe_state` paging (§1.10).

## Sign-off criteria (checked before launch)

- `git describe` = `eval-final`, working tree clean, 85+ tests passing offline, including new tests for items 1-3 and 7.
- `uv run investigator eval --help` shows the cap flags; the launch command for each batch is written in this file with all caps, `LLM_THINKING=enabled`, `LLM_REASONING_EFFORT=high`, empty Firecrawl key, fresh cache dir.
- `data/ground_truth/MANIFEST.sha256` exists, matches, and its hash is recorded above; `validate.py` passes on all 30 hx and 12 new itb scenarios; the fault/difficulty matrix in §3.2 is satisfied exactly.
- `runs/` contains no hx or new-itb run directories (no peeking).
- Pilot on sx-02/sx-09: all 4 arms produce a report, grounding precision 1.000, no CRASH, cap-bound rate recorded.
- `scripts/analyze_final.py` output on `docs/eval/main/` is committed and reproduces the round-1 CI (≈ [−0.16, +0.10]).
- No other process will call the provider during the batches; concurrency 16 confirmed against the provider's rate limit on the pilot (provider error rate < 0.5%).

## Amendments before launch (no run on held-out data had happened)

- **A1. Matrix arithmetic (§3.2).** The listed category counts summed to 25 conclusive scenarios, not the stated 23,
  so 25 + 4 + 3 = 32, not 30. bad_deploy and config_change were reduced from 3 to 2 each. Every category still
  appears at least once, and the total is 30. Implemented in `scripts/scenarios/heldout.py` (`CONCLUSIVE`).
- **A2. ITBench fault-entity set (§2.6).** E holds the catalogue services matched by the root-cause group's filters.
  For chaos-injected faults only, E also holds the workloads the chaos object acts on: its first propagation targets
  and the services named in the fault condition. Name matching treats hyphens as part of a name, so `cart` never
  matches inside `valkey-cart`. Reason: for non-chaos faults, ITBench's first propagation target is already a symptom.
  In itb-034 it is `cart`, which would credit the symptom service. The result for the four contaminated scenarios:
  016 {shipping}, 021 {valkey-cart}, 034 {valkey-cart}, 080 {checkout, kafka}.
- **A3. Generator realism check.** In the seed-0 trial, the origin did not appear in `scan_errors`' top 12 in
  categories whose origin logs little itself: DNS, certificate, quota, pipeline stall, noisy neighbour and exporter
  outage, where the errors appear in callers. This matches real incidents, so it is kept. In hard worlds a mover
  outranks the origin as specified.
- **A4. Sample run.** Time constraints: the reported result is a sample run under this frozen
  protocol, with the held-out set at 2 repeats (240 runs) and ITBench at 1 repeat (64 runs); the sx set is skipped.
  Design, data, caps, grading, decision rules and analysis are unchanged. The expected CI half-width is about ±0.10
  (Holm-adjusted), so the rules may return "inconclusive" where the full run (§2.5) could decide. The result is
  reported as a sample run, and the full run is listed as the next step. The 5-repeat headline set is regenerated
  from the same seed, so the sample can later be extended to the full run without changing any world.
- **A5. ITBench older answer-file format (§3.4).** The selection rule picked scenarios 1-15 (kept: 1, 2, 4-9, 12-15;
  11 is absent from the snapshot). 11 of these 12 are feature-flag faults: a flag is switched on in the
  `flagd-config` ConfigMap. Their answer files also list symptom services as faults. Three general fixes, made
  before any run on them:
  - **Category from the root-cause entry.** The category comes from the fault entry that matches the root-cause
    group, not the first entry listed. "Configuration Setting" maps to {config_change, feature_flag}.
  - **Fault entity for configuration objects.** For a ConfigMap or Secret root, E is the owning service (the name
    without its -config suffix) plus the services that the flags named in the fault condition act on (the
    longest camelCase prefix that names a service: adFailure → ad). For example, E = {ad, flagd}.
  - **Importer fidelity.** ConfigMap values were truncated to 300 characters, which hid the flag change from every
    arm. JSON values are now kept structured, so `object_changes` shows the changed key. Flag-definition changes
    are also exported as flag-history records, the audit trail a flag system keeps.
  All 16 ITBench scenarios were re-imported with this importer, so every ITBench world comes from one importer
  version.
- **A6. Observed, not changed: ITBench impact time on the older snapshots.** In the new scenarios, a cluster of
  routine alerts (frontend-proxy, ad, fraud-detection, recommendation) fires 15-20 minutes before the fault is
  injected. That cluster is denser than the incident's own alerts, so the frozen densest-burst rule (D-48) dates the
  impact before the flag change in about half of them. A "latest alert cluster" rule was tried. It fixed 5
  scenarios and broke 2 (015, 080), and choosing between rules meant comparing them with the injected change times,
  which would fit the importer to the answers. Per §3.4, D-48 stays frozen and unchanged. The effect hurts every
  arm equally, and the ITBench results are reported with this caveat.

## Launch commands (frozen)

Sample run (amendment A4):

```bash
LLM_THINKING=enabled LLM_REASONING_EFFORT=high WEB_SEARCHES_PER_RUN=0 LLM_MODE=record KB_DIR= LLM_CACHE_DIR=runs/llm-cache-final RUNS_DIR=runs/final uv run investigator eval --batch sample-hx --scenarios hx-01,hx-02,hx-03,hx-04,hx-05,hx-06,hx-07,hx-08,hx-09,hx-10,hx-11,hx-12,hx-13,hx-14,hx-15,hx-16,hx-17,hx-18,hx-19,hx-20,hx-21,hx-22,hx-23,hx-24,hx-25,hx-26,hx-27,hx-28,hx-29,hx-30 --systems multi-agent,single-agent,single-verified,hybrid --repeats 2 --concurrency 16 --rounds 3 --tool-calls 60 --tokens 4000000 --wall-seconds 3000 --web-searches 0
LLM_THINKING=enabled LLM_REASONING_EFFORT=high WEB_SEARCHES_PER_RUN=0 LLM_MODE=record KB_DIR= LLM_CACHE_DIR=runs/llm-cache-final RUNS_DIR=runs/final uv run investigator itbench run 1 2 4 5 6 7 8 9 12 13 14 15 16 21 34 80 --batch sample-itb --systems multi-agent,single-agent,single-verified,hybrid --repeats 1 --concurrency 16 --rounds 3 --tool-calls 60 --tokens 4000000 --wall-seconds 3000 --web-searches 0
```

Full run (as §2.5, later):

```bash
LLM_THINKING=enabled LLM_REASONING_EFFORT=high WEB_SEARCHES_PER_RUN=0 LLM_MODE=record KB_DIR= LLM_CACHE_DIR=runs/llm-cache-final RUNS_DIR=runs/final uv run investigator eval --batch final-hx --scenarios hx-01,hx-02,hx-03,hx-04,hx-05,hx-06,hx-07,hx-08,hx-09,hx-10,hx-11,hx-12,hx-13,hx-14,hx-15,hx-16,hx-17,hx-18,hx-19,hx-20,hx-21,hx-22,hx-23,hx-24,hx-25,hx-26,hx-27,hx-28,hx-29,hx-30 --systems multi-agent,single-agent,single-verified,hybrid --repeats 5 --concurrency 16 --rounds 3 --tool-calls 60 --tokens 4000000 --wall-seconds 3000 --web-searches 0
LLM_THINKING=enabled LLM_REASONING_EFFORT=high WEB_SEARCHES_PER_RUN=0 LLM_MODE=record KB_DIR= LLM_CACHE_DIR=runs/llm-cache-final RUNS_DIR=runs/final uv run investigator itbench run 1 2 4 5 6 7 8 9 12 13 14 15 16 21 34 80 --batch final-itb --systems multi-agent,single-agent,single-verified,hybrid --repeats 3 --concurrency 16 --rounds 3 --tool-calls 60 --tokens 4000000 --wall-seconds 3000 --web-searches 0
LLM_THINKING=enabled LLM_REASONING_EFFORT=high WEB_SEARCHES_PER_RUN=0 LLM_MODE=record KB_DIR= LLM_CACHE_DIR=runs/llm-cache-final RUNS_DIR=runs/final uv run investigator eval --batch final-sx --scenarios sx-01,sx-02,sx-03,sx-04,sx-05,sx-06,sx-07,sx-08,sx-09,sx-10,sx-11,sx-12,sx-13,sx-14 --systems multi-agent,single-agent,single-verified,hybrid --repeats 3 --concurrency 16 --rounds 3 --tool-calls 60 --tokens 4000000 --wall-seconds 3000 --web-searches 0
```
- **A7. Sign-off corrections (from the AI review, before launch).**
  1. **Launch environment.** `FIRECRAWL_API_KEY=` has no effect (empty values are ignored), and `--web-searches`
     only sets a budget field that nothing enforces. Web search is turned off by `WEB_SEARCHES_PER_RUN=0` plus an
     LLM-only `.env` (no web key) in the run worktree. `LLM_MODE=record` is set in the environment, because
     `itbench run` has no mode flag. Slack posts go to the local synthetic Slack.
  2. **Run location.** The run executes from a git worktree at this commit (code identical to `eval-final-code`).
     The 30 held-out worlds were regenerated there from the same seed. Their answer sheets match the manifest, and
     every world file is byte-identical to the main checkout's.
  3. **Power, corrected.** The figures in §2.5 and A4 came from the lenient score. On the strict primary metric
     (round 1: ±0.238 at 14 × 3), the sample run (30 × 2) has a CI half-width of about ±0.20 at 95% (±0.24 with
     Holm), so only effects of about 0.25 or more can register, and "equivalent" (δ = 0.15) is out of reach. Even
     the full run (30 × 5) gives about ±0.13 at 95%, with roughly 50-60% power for δ = 0.15. **Commitment:** the
     full §2.5 run will be done whatever the sample shows, as a fresh 5-repeat batch (not by adding repeats to
     this one), so stopping here cannot be optional stopping.
  4. **ITBench reporting.**
     - itb-001 is excluded from the totals. It has no application alert, its answer is "To be specified", and its
       fault entity (load-generator) is dropped by the importer; strictly, it fails the selection rule.
     - The 4 contaminated scenarios (016, 021, 034, 080) are reported separately from the 11 new ones.
     - Results are split by whether the imported impact time is before or after the injected change (A6). That
       comes from import data, not from how any arm behaved.
     - Two trivial floors are reported: the alert-service floor, and the flagd floor (always answering
       "flagd, feature_flag, conclusive" would match 11 scenarios). A stricter hit rate counts only the service
       the flag acts on.
     - For itb-080, hits are reported per entity (checkout or kafka).
  5. **hx-26 sensitivity row.** Its retry constants ship in a deploy, so `config_change` is defensible under D-45,
     but the answer sheet does not accept it. The answer sheet is not changed; the strict score is also reported
     with hx-26 counting `config_change` on the origin as correct.
  6. **Known deviations that affect every arm equally (not blocking):**
     - The missing-evidence check accepts any tool that failed anywhere in the run, not only for the leader's
       service. With web search off, `search_error` always fails, so it can be cited.
     - The under-claim rule has no final-round counterpart.
     - A `no_incident` verdict on an inconclusive truth can PASS through the keyword check.
     - Crash grades carry grounding precision 1.0.
     - ITBench `meta.json` lacks `truth_manifest_sha`.
  7. **Abort metric.** Provider-error rate = AGENT_FAILED events per 1,000 model calls (llm_usage events), taken
     from `events.jsonl`. The run uses concurrency 16 (the pilot verified 8) under the §2.8 rule: abort and keep
     the batch as `<batch>-aborted` if the rate exceeds 2% of model calls.
- **A8. Batches run in parallel (deviation from §2.8, at the requester's call).** With the held-out batch at
  131/240, the ITBench sample batch (same frozen commands and settings) was started alongside it, rather than after
  it. The queued sequential ITBench step was removed first, so nothing runs twice. Effect: provider load was higher
  for both batches from that point, so **latency for both is load-confounded and is not compared across
  batches**. Within a batch the arms are interleaved, so they share the same load. Accuracy, tokens and model calls
  (the primary cost metric, §2.7) do not depend on load. The abort metric (A7.7) is still applied to each batch.
