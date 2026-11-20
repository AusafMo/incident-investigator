> Final review of the pre-registered sample run, by the AI model that designed the protocol.
>
> **About the review.** The protocol and the final review were written by an AI model (Claude Fable), run as a
> sub-agent of the coding assistant, not by a person. It is a second model, not an independent party: it had the
> project's context, designed the protocol, and later reviewed the run it designed. Its numbers can be checked
> against the committed grade files with `scripts/analyze_final.py`.

# Final review: pre-registered sample run (30 held-out worlds × 2 repeats, 240 runs)

The run was executed as frozen and the analysis reproduces exactly. Most figures in the write-up are correct, but several are presented too favourably. The main conclusion holds only in a weaker form: no detectable gain, rather than "buys nothing", and the verifier result is only a trend.

## 1. Corrections to the numbers

I recomputed from `grades.jsonl` and the run logs. `analyze_final.py` reproduces `analysis.md` byte for byte (only the header line differs).

These figures are correct:
- **Per arm:** strict 0.80 / 0.85 / 0.80 / 0.75; lenient 0.825 / 0.883 / 0.858 / 0.800.
- **Confident wrong:** 0.18 / 0.15 / 0.10 / 0.15.
- **By truth type:** conclusive 0.91 / 0.91 / 0.80 / 0.83; no-incident 0.50 / 0.62 / 0.75 / 0.75; inconclusive 0.33 / 0.67 / 0.83 / 0.17.
- **Cap-bound runs:** 26 / 26 / 19 / 0. **Crashes:** 0.
- **Cost ratios:** tokens and model calls, with their CIs.
- **Agent failures:** 0.74 per 1,000 model calls (11 failures in 14,893 calls).
- **hx-26 sensitivity:** confirmed. Hybrid − single becomes −0.033, 90% CI [−0.167, +0.100], so inconclusive; multi-agent − single becomes −0.083.
- **ITBench:** strict 5 / 3 / 5 / 5; contaminated 3 / 2 / 2 / 1; floor 0/16.

These need correcting:
- **"Grounding precision 1.000 in every arm" is false.** The single agent's run hx-03 r1 scores 0.985: its free text cites `ev:log-3bd5cc5c`, which no tool returned. The arm mean is 0.9997. §2.6 says anything below 1.000 is filed as a bug, so disclose it.
- **The cost headline understates.** §2.7 pre-registered reporting uncached input, cached input and output separately, but "1.75× tokens" is a total dominated by cached input.

  | vs single | Uncached input | Output tokens | Data tool calls per run |
  |---|---|---|---|
  | Multi-agent | 5.2× | 3.4× | 35.0 vs 50.3 |
  | Hybrid | 2.3× | 1.6× | |
  | Single + verifier | 1.65× | 1.3× | |

- **The short write-up contradicted the pre-registered decision.** It says "every contrast with the single agent is inconclusive". By rule, hybrid − single is "equivalent", with the 90% upper bound exactly at 0.150. It becomes inconclusive only under the hx-26 sensitivity row. `EVAL_RESULTS.md` states this correctly; the write-up should have matched it.
- **The ITBench "service the flag acts on" row (2 / 3 / 3 / 3) is not strict.** It counts named services whatever the verdict. Strictly (conclusive with a matching category) it is 2 / **0** / 2 / 2: all three of single + verifier's hits were inconclusive.
- **"Lowest point estimate on every score" is selective.** It holds for the strict, calibrated and lenient scores. On no-incident truths, though, multi-agent ties for best (0.75), and on confident-wrong it beats the single agent.

## 2. Method verdict: executed as frozen; one disclosed deviation

All 304 runs have `meta.json` with:
- git_sha `9d4ca5d` and git_dirty false;
- `record` mode, thinking enabled, effort high;
- caps {60 tool calls, 3 rounds, 4M tokens, 3000 s, no extension};
- concurrency 16 and the model id;
- manifest `027d7687…` (the 240 held-out runs carry it; ITBench runs lack the field, as known).

`usage.web_searches` totals 22, but these were refused calls. Each one returned "web search is not configured", and the web cache is empty, so no external search happened.

A8 (the two batches running in parallel) pushed peak concurrency to 32. Arms were interleaved within each batch, so accuracy and cost comparisons are unaffected. Latency is rightly not compared.

The known loophole in the missing-evidence check was barely used: `search_error` was cited once and `none_available` in 12 runs across the arms.

A1–A8 are acceptable as disclosed.

## 3. Verdict on each conclusion

1. **"Splitting across peers buys nothing": overstated.** The data are inconclusive, not null. Reword: "Splitting the investigation produced no detectable gain. Strict-accuracy benefits above +0.10 (multi-agent) and +0.17 (hybrid) are excluded at 95%, while model calls rose 2.7× and 1.4×." The handoff mechanism ("handoffs lose it") was not tested in this run.
2. **"The verifier tends to fix over-claiming": overstated, and confounded.** It rests on 7 worlds (14 runs per arm). Correct abstentions were 6/14 for single, 9/14 for single + verifier, 11/14 for hybrid, and 7/14 for multi-agent.
   - Paired by scenario: single + verifier +0.21 [−0.29, +0.64]; hybrid +0.36 [0.00, +0.71].
   - The multi-agent arm has the same verifier, yet scored 1/6 on inconclusive truths. So the effect is not "the verifier" alone; at most it is a verifier gating a single-context investigator.
   - All 6 inconclusive-truth runs in every single-context arm hit the tool cap. The single agent's over-claims were made when the cap forced it to report, so the abstention gain is measured under cap pressure.
   - Reword: "A verifier on a single-context investigator abstained correctly more often (not significant, 7 worlds); the same verifier inside the multi-agent arm did not."
3. **"Every arm finds real causes at similar rates (0.80–0.91)": overstated.** Single + verifier equals the single agent exactly (0.91 vs 0.91; paired +0.00 [−0.07, +0.07]). The hybrid is −0.11 [−0.24, 0.00] and multi-agent −0.09 [−0.22, +0.04]. Reword: "The verifier alone costs no root-cause accuracy. The hybrid and multi-agent arms trade 9–11 points of finding real causes for better abstention."
4. **"On real telemetry no arm is reliable and none is better": supported.** Excluding the flagd answer, strict hits are 0–2 of 11 for every arm, with one repeat.
5. **Cap asymmetry: the direction is stated correctly but the reason is incomplete.** Single-context runs that hit the cap scored 0.62 strict, against 0.94 for those that did not. Capped runs are concentrated in the hard truths, so this is partly selection. The multi-agent arm is bound by its round structure (35 data calls per run on average), not by the tool cap. If the cap handicaps anyone, it is the single-context arms, so the multi-agent arm not winning is robust to it. But claim 2's abstention gain is entangled with the cap.

**Alternative explanations that remain open:**
- one model and two repeats;
- synthetic worlds whose evidence is reachable within 60 tool calls;
- verifier effects specific to this model;
- answer-sheet taxonomy choices (hx-26);
- the strict metric's binary variance;
- no test of scale beyond what one context can handle.

## 4. Literature

| Claim | Source | Stance | Strength |
|---|---|---|---|
| A multi-agent system beat a single agent by 90.2% on breadth-first research; token usage explains 80% of the variance; it uses about 15× chat tokens | Anthropic engineering, https://www.anthropic.com/engineering/built-multi-agent-research-system | Multi-agent wins on parallel breadth; consistent here, since RCA was not breadth-parallel | Engineering blog, internal eval |
| Share full context; a single-threaded linear agent "will get you very far" | Cognition, https://cognition.com/blog/dont-build-multi-agents | For | Practitioner opinion |
| Follow-up: multi-agent works when "writes stay single-threaded" and the extra agents contribute intelligence (the verifier and hybrid pattern) | https://x.com/walden_yan/status/2047054401341370639 | For, with nuance | Social post, weak |
| Over 180 configurations: multi-agent +81% on parallelisable tasks, −70% on sequential ones | Kim et al., https://arxiv.org/abs/2512.08296 | Conditional; for, if RCA is sequential | Preprint, controlled |
| Multi-agent gains on benchmarks are "often minimal"; 14 failure modes, including inter-agent misalignment and weak verification | Cemri et al., https://openreview.net/forum?id=fAjbYBmonr | For | NeurIPS 2025 D&B (spotlight) |
| A single agent with strong prompts matches the best multi-agent discussion | Wang et al., https://aclanthology.org/2024.acl-long.331/ | For | ACL 2024 |
| Intrinsic self-correction does not improve reasoning; external feedback does | Huang et al., https://openreview.net/forum?id=IkmD3fKBPQ | Qualifies claim 2: expect a same-model verifier to help abstention more than accuracy, as observed | ICLR 2024 |
| Multi-agent Chain-of-Agents beats a 200k full-context model on long inputs | Zhang et al., https://openreview.net/forum?id=LuCLf4BJsr | Against "one context" once the input exceeds context (not exercised here) | NeurIPS 2024 |
| State-of-the-art agents resolve 13.8% of ITBench SRE scenarios | Jha et al., https://arxiv.org/abs/2502.05352 | Consistent with "no arm reliable on real telemetry" | ICML 2025 |
| The best model with an RCA agent solves 11.34% of OpenRCA | Xu et al., https://openreview.net/forum?id=M4qNIzQYpd | Consistent | ICLR 2025 |
| A multi-agent RCA system (a judge agent plus an observation-compressing agent) reports gains over a ReAct baseline | Flow-of-Action, https://arxiv.org/abs/2502.08224 | Against, but its roles are a check plus compression, not a split theory | WWW 2025 companion; baselines not budget-matched |
| Multi-agent collaboration for microservice RCA | mABC, https://arxiv.org/abs/2404.12135 | Against | Preprint |

I found no controlled study of single- versus multi-agent RCA with matched tools and budgets.

**Where the field agrees and disagrees with this result:**
- **Agrees:** decomposition rarely pays on sequential, context-dependent tasks, and multi-agent failures cluster in misalignment and verification.
- **Disagrees:** multi-agent clearly wins when breadth can be parallelised, when the input exceeds one context, and when cost is tolerated. These benchmarks exercised none of the three.

## 5. Final assertion

On 30 pre-registered, held-out synthetic incident worlds (one model, two repeats), adding peers that split the investigation, or workers that dig for a single investigator, did not detectably improve root-cause accuracy. Strict-accuracy gains above about +0.10 (multi-agent) and +0.17 (hybrid) are excluded at 95%. Meanwhile model calls rose 2.7× and 1.4×, and output tokens 3.4× and 1.6×. Adding only an independent verifier cost about 21% more model calls and no root-cause accuracy, and it had the best point estimates for knowing when not to answer, but that difference is not significant and is confounded with the tool cap. This **qualifies, rather than confirms,** the author's hypothesis. It is consistent with the literature: decomposition pays for parallelisable breadth or context overflow, and these worlds needed neither. The data do not show that splitting cannot help at production scale, and they do not yet show that verification helps. The committed full run, and worlds that exceed one context, are needed to decide either point.
