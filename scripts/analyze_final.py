"""Pre-registered analysis of an evaluation batch (docs/EVAL_PROTOCOL.md §2.2-2.4, §2.7; round 3: EVAL_PROTOCOL_R3.md).

    uv run python scripts/analyze_final.py docs/eval/<batch> [more batches ...] [--round 3] [--out <file>.md]
    uv run python scripts/analyze_final.py --default-rule <fresh analysis.json> <itbench analysis.json>

Several batches (one repeat each) are pooled. ITBench batches (docs/itbench/<batch>) are read too: strict = the
ITBench strict hit; itb-001 is left out; the 4 contaminated scenarios are reported apart from the new ones.

Unit of analysis: the scenario. Per scenario and arm, the score is the mean over repeats; a contrast is the mean over
scenarios of the paired difference. Inference:
    - two-level bootstrap (scenarios with replacement, then repeats within each scenario), 10 000 resamples
    - sign-flip permutation test on the per-scenario paired differences (exact when 2^n <= 200 000, otherwise
      Monte Carlo with 100 000 flips)
    - Holm correction over the primary contrasts; secondary contrasts are exploratory (unadjusted)
Decision per contrast (delta = 0.15, alpha = 0.05):
    helps          Holm-adjusted p < alpha and estimate >= +delta
    hurts          Holm-adjusted p < alpha and estimate <= -delta
    equivalent     90% CI inside [-delta, +delta] (TOST)
    inconclusive   anything else
Cost (tokens, model calls) is descriptive: the ratio to the single agent with a bootstrap 95% CI; crashed runs are
left out of cost (they record no usage).
Round 3 adds: every contrast split by the expected verdict (exploratory), floors that show what a trivial policy
would score, the fork-checkpoint/single-verified cost ratio, and the pre-registered rule for changing the default.
"""

import argparse
import itertools
import json
import random
import statistics
from collections import defaultdict
from pathlib import Path

DELTA, ALPHA, RESAMPLES, SEED = 0.15, 0.05, 10_000, 20261120
A, V, H, M, F, C = "single-agent", "single-verified", "hybrid", "multi-agent", "fork", "fork-checkpoint"
T = "team-fork"
# Contrasts per round. Round 1 (docs/EVAL_PROTOCOL.md) is the default and unchanged; round 3
# (docs/EVAL_PROTOCOL_R3.md) adds the fork arm and compares the experiments with the shipped default.
CONTRASTS = {1: ([(V, A), (H, A), (M, A)], [(H, V), (M, H)]),
             3: ([(V, A), (H, A), (M, A), (F, A), (C, A)], [(H, V), (M, V), (F, V), (C, V), (F, C)]),
             # Round 4 (docs/EVAL_PROTOCOL_R4.md): the forked team against the multi-agent team and the default.
             4: ([(T, M), (T, V)], [(M, V), (T, A), (V, A), (M, A)])}
# The arm a round's default-change rule considers, and the protocol that states the rule.
CANDIDATE = {3: (C, "EVAL_PROTOCOL_R3 §1"), 4: (T, "EVAL_PROTOCOL_R4 §1")}
PRIMARY, SECONDARY = CONTRASTS[1]
METRICS = [("score_strict", "Strict accuracy (primary)"), ("score_calibrated", "Calibrated score"),
           ("score", "Lenient score (legacy)")]


ITB_EXCLUDED = {"itb-001"}  # round 1 A7.4: no application alert, no usable answer
ITB_CONTAMINATED = {"itb-016", "itb-021", "itb-034", "itb-080"}


def load(batches: list[Path]) -> list[dict]:
    rows = []
    for batch in batches:
        rows += [json.loads(line) for line in (batch / "grades.jsonl").read_text().splitlines() if line.strip()]
    out = []
    for r in rows:
        if "outcome" not in r:  # an ITBench row
            if r["scenario"] in ITB_EXCLUDED:
                continue
            crashed = r.get("verdict") == "crash"
            r |= {"itbench": True, "score_strict": 1.0 if r.get("strict") else 0.0, "score_calibrated": None,
                  "score": 1.0 if r.get("strict") else 0.0, "outcome": "CRASH" if crashed else "",
                  "input_tokens": r.get("tokens", 0), "output_tokens": 0, "model_calls": None,
                  "expected_verdict": "conclusive"}
        r.setdefault("score_strict", 1.0 if r["outcome"] in ("MATCH", "PASS") else 0.0)  # batches graded before
        r.setdefault("score_calibrated", None)                                            # these scores existed
        r["crashed"] = r["outcome"] == "CRASH" or r.get("outcome_v2") == "CRASH"
        out.append(r)
    return out


def cells(rows: list[dict], metric: str) -> dict[str, dict[str, list[float]]]:
    """scenario -> arm -> per-repeat values."""
    out: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for r in rows:
        if r.get(metric) is not None:
            out[r["scenario"]][r["system"]].append(float(r[metric]))
    return out


def paired(c: dict, x: str, y: str) -> list[tuple[list[float], list[float]]]:
    return [(arms[x], arms[y]) for arms in c.values() if arms.get(x) and arms.get(y)]


def estimate(pairs: list[tuple[list[float], list[float]]]) -> float:
    return statistics.fmean(statistics.fmean(a) - statistics.fmean(b) for a, b in pairs)


def bootstrap(pairs, rng: random.Random, level: float) -> tuple[float, float]:
    stats = []
    for _ in range(RESAMPLES):
        sample = [pairs[rng.randrange(len(pairs))] for _ in pairs]
        stats.append(statistics.fmean(
            statistics.fmean(rng.choices(a, k=len(a))) - statistics.fmean(rng.choices(b, k=len(b))) for a, b in sample))
    stats.sort()
    lo, hi = (1 - level) / 2, 1 - (1 - level) / 2
    return stats[int(lo * (RESAMPLES - 1))], stats[int(hi * (RESAMPLES - 1))]


def sign_flip(pairs, rng: random.Random) -> float:
    diffs = [statistics.fmean(a) - statistics.fmean(b) for a, b in pairs]
    observed = abs(statistics.fmean(diffs))
    if 2 ** len(diffs) <= 200_000:
        flips = itertools.product((1, -1), repeat=len(diffs))
        hits = total = 0
        for f in flips:
            total += 1
            hits += abs(statistics.fmean(d * s for d, s in zip(diffs, f, strict=True))) >= observed - 1e-12
        return hits / total
    n, hits = 100_000, 0
    for _ in range(n):
        hits += abs(statistics.fmean(d * rng.choice((1, -1)) for d in diffs)) >= observed - 1e-12
    return (hits + 1) / (n + 1)


def holm(pvalues: dict) -> dict:
    """Holm step-down adjusted p-values."""
    order = sorted(pvalues, key=pvalues.get)
    adjusted, running = {}, 0.0
    for i, key in enumerate(order):
        running = max(running, min(1.0, (len(order) - i) * pvalues[key]))
        adjusted[key] = running
    return adjusted


def decide(est: float, p_adj: float, ci90: tuple[float, float]) -> str:
    if p_adj < ALPHA and est >= DELTA:
        return "helps"
    if p_adj < ALPHA and est <= -DELTA:
        return "hurts"
    if -DELTA <= ci90[0] and ci90[1] <= DELTA:
        return "equivalent"
    return "inconclusive"


def cost_ratio(rows: list[dict], arm: str, key, rng: random.Random, ref: str = A) -> tuple[float, float, float] | None:
    per = defaultdict(lambda: defaultdict(list))
    for r in rows:
        if not r["crashed"] and key(r) is not None:
            per[r["scenario"]][r["system"]].append(key(r))
    pairs = [(v[arm], v[ref]) for v in per.values() if v.get(arm) and v.get(ref)]
    if not pairs:
        return None
    ratio = lambda ps: sum(statistics.fmean(a) for a, _ in ps) / max(sum(statistics.fmean(b) for _, b in ps), 1e-9)  # noqa: E731
    boots = sorted(ratio([pairs[rng.randrange(len(pairs))] for _ in pairs]) for _ in range(2000))
    return ratio(pairs), boots[50], boots[1949]


def split_contrasts(rows: list[dict], pairs_wanted: list[tuple[str, str]], rng: random.Random) -> tuple[dict, list[str]]:
    """Round 3: each contrast on the strict metric within subsets of scenarios (exploratory, unadjusted)."""
    if rows[0].get("itbench"):
        subsets = {"new ITBench scenarios": lambda r: r["scenario"] not in ITB_CONTAMINATED,
                   "contaminated ITBench scenarios": lambda r: r["scenario"] in ITB_CONTAMINATED}
    else:
        subsets = {"conclusive truths": lambda r: r["expected_verdict"] == "conclusive",
                   "inconclusive or no-incident truths": lambda r: r["expected_verdict"] != "conclusive"}
    out, lines = {}, ["## Strict accuracy by subset (exploratory, unadjusted)", "",
                      "| Subset | Contrast | Scenarios | Estimate | 95% CI |", "|---|---|---|---|---|"]
    for name, keep in subsets.items():
        c = cells([r for r in rows if keep(r)], "score_strict")
        for x, y in pairs_wanted:
            pairs = paired(c, x, y)
            if not pairs:
                continue
            est, ci = round(estimate(pairs), 4), bootstrap(pairs, rng, 0.95)
            out[f"{name}: {x} - {y}"] = {"n": len(pairs), "estimate": est, "ci95": ci}
            lines.append(f"| {name} | {x} − {y} | {len(pairs)} | {est:+.3f} | [{ci[0]:+.3f}, {ci[1]:+.3f}] |")
    return out, lines + [""]


def floors(rows: list[dict]) -> tuple[dict, list[str]]:
    """What a trivial policy would score on the strict metric, averaged over scenarios."""
    by_sc = {r["scenario"]: r for r in rows}
    n = len(by_sc)
    if rows[0].get("itbench"):
        from incident_investigator.evaluation.itbench import CATEGORY_MAP, OUT, fault_category

        def flagd(sc: str) -> bool:
            entities = json.loads((OUT / "answers" / f"{sc}.entities.json").read_text())
            category, _ = fault_category((OUT / "answers" / f"{sc}.yaml").read_text())
            return "flagd" in entities and "feature_flag" in CATEGORY_MAP.get(category, set())
        floor = {r["scenario"]: bool(r["alert_service_floor"]) for r in rows if "alert_service_floor" in r}  # not crashes
        result = {"name the first alerting service": sum(floor.get(sc, False) for sc in by_sc) / n,
                  "always 'flagd, feature_flag, conclusive'": sum(flagd(sc) for sc in by_sc) / n}
    else:
        verdicts = [r["expected_verdict"] for r in by_sc.values()]
        result = {"always inconclusive, naming the missing source": verdicts.count("inconclusive") / n,
                  "always no incident": verdicts.count("no_incident") / n}
    lines = ["## Floors (strict accuracy of a trivial policy)", "", "| Policy | Strict |", "|---|---|"]
    lines += [f"| {k} | {v:.3f} |" for k, v in result.items()]
    return result, lines + [""]


def default_rule(fresh: dict, itb: dict, round_: int = 3) -> tuple[bool, list[str]]:
    """The round's candidate replaces single-verified only if every condition holds (EVAL_PROTOCOL_R3 §1, R4 §1). A
    missing input keeps the default."""
    try:
        return _default_rule(fresh, itb, round_)
    except (KeyError, TypeError, IndexError) as exc:
        return False, [f"# Default-change rule ({CANDIDATE[round_][1]})", "", f"- FAIL: input missing ({exc!r})", "",
                       "**Decision: keep single-verified.**"]


def _default_rule(fresh: dict, itb: dict, round_: int = 3) -> tuple[bool, list[str]]:
    arm, source = CANDIDATE[round_]
    x = {C: "C", T: "T"}[arm]
    cv = fresh["metrics"]["score_strict"][f"{arm} - {V}"]
    conclusive = fresh["subsets"][f"conclusive truths: {arm} - {V}"]["estimate"]
    itb_new = itb["subsets"][f"new ITBench scenarios: {arm} - {V}"]["estimate"]
    tokens = fresh["cost_vs_default"][arm]["tokens"][0]
    accuracy = [(f"{x} − V strict = {cv['estimate']:+.3f} ≥ +0.05", cv["estimate"] >= 0.05),
                (f"its 95% CI lower bound {cv['ci95'][0]:+.3f} > 0", cv["ci95"][0] > 0),
                (f"{x} − V on conclusive truths = {conclusive:+.3f} ≥ −0.05", conclusive >= -0.05),
                (f"{x} − V on new ITBench scenarios = {itb_new:+.3f} ≥ −0.05", itb_new >= -0.05)]
    cost = (f"{x} / V tokens = {tokens:.2f} ≤ 1.15", tokens <= 1.15)
    ok = all(passed for _, passed in accuracy + [cost])
    lines = [f"# Default-change rule ({source})", ""] + [f"- {'pass' if p else 'FAIL'}: {t}" for t, p in accuracy + [cost]]
    if ok:
        decision = f"change the default to {arm}"
    elif round_ >= 4 and all(passed for _, passed in accuracy):
        decision = f"keep single-verified; offer {arm} as an opt-in for accuracy at its cost"
    else:
        decision = "keep single-verified"
    lines += ["", f"**Decision: {decision}.**"]
    return ok, lines


def analyse(batches: list[Path], round_: int = 1) -> tuple[dict, str]:
    primary, secondary = CONTRASTS[round_]
    rows = load(batches)
    rng = random.Random(SEED)
    arms = sorted({r["system"] for r in rows})
    name = " + ".join(b.name for b in batches)
    result: dict = {"batch": name, "runs": len(rows), "arms": arms, "delta": DELTA, "alpha": ALPHA, "metrics": {}}
    lines = [f"# Pre-registered analysis: {name}", "",
             f"{len(rows)} runs; arms: {', '.join(arms)}; delta = {DELTA}, alpha = {ALPHA} (Holm over primary contrasts).",
             "Unit = scenario; estimate = mean paired difference; CIs from a two-level bootstrap.", ""]
    for metric, label in METRICS:
        c = cells(rows, metric)
        if not c:
            continue
        contrasts = [(x, y, "primary") for x, y in primary] + [(x, y, "secondary") for x, y in secondary]
        contrasts = [(x, y, kind) for x, y, kind in contrasts if paired(c, x, y)]
        stats = {}
        for x, y, kind in contrasts:
            pairs = paired(c, x, y)
            stats[(x, y)] = {"kind": kind, "n": len(pairs), "estimate": round(estimate(pairs), 4),
                             "ci95": bootstrap(pairs, rng, 0.95), "ci90": bootstrap(pairs, rng, 0.90),
                             "p": sign_flip(pairs, rng)}
        adjusted = holm({k: v["p"] for k, v in stats.items() if v["kind"] == "primary"})
        lines += [f"## {label}", "", "| Contrast | Kind | Scenarios | Estimate | 95% CI | 90% CI | p | p (Holm) | Decision |",
                  "|---|---|---|---|---|---|---|---|---|"]
        out = {}
        for (x, y), s in stats.items():
            p_adj = adjusted.get((x, y), s["p"])
            verdict = decide(s["estimate"], p_adj, s["ci90"]) if s["kind"] == "primary" else "exploratory"
            out[f"{x} - {y}"] = s | {"p_holm": p_adj, "decision": verdict}
            lines.append(f"| {x} − {y} | {s['kind']} | {s['n']} | {s['estimate']:+.3f} | "
                         f"[{s['ci95'][0]:+.3f}, {s['ci95'][1]:+.3f}] | [{s['ci90'][0]:+.3f}, {s['ci90'][1]:+.3f}] | "
                         f"{s['p']:.4f} | {p_adj:.4f} | {verdict} |")
        lines.append("")
        result["metrics"][metric] = out
    lines += ["## Cost relative to the single agent (descriptive)", "",
              "| Arm | Tokens ratio [95% CI] | Model calls ratio [95% CI] |", "|---|---|---|"]
    for arm in [a for a in arms if a != A]:
        tok = cost_ratio(rows, arm, lambda r: r["input_tokens"] + r["output_tokens"], rng)
        calls = cost_ratio(rows, arm, lambda r: r["model_calls"], rng)
        if tok and calls:
            lines.append(f"| {arm} | {tok[0]:.2f} [{tok[1]:.2f}, {tok[2]:.2f}] | {calls[0]:.2f} [{calls[1]:.2f}, {calls[2]:.2f}] |")
            result.setdefault("cost", {})[arm] = {"tokens": tok, "model_calls": calls}
        elif tok:
            lines.append(f"| {arm} | {tok[0]:.2f} [{tok[1]:.2f}, {tok[2]:.2f}] | n/a |")
            result.setdefault("cost", {})[arm] = {"tokens": tok}
    if round_ >= 3:
        lines.append("")
        cand = CANDIDATE.get(round_, (C, ""))[0]
        if cand in arms and V in arms and (tok := cost_ratio(rows, cand, lambda r: r["input_tokens"] + r["output_tokens"],
                                                            rng, ref=V)):
            result["cost_vs_default"] = {cand: {"tokens": tok}}
            lines += [f"Tokens (input + output, crashes excluded), {cand} / {V}: {tok[0]:.2f} [{tok[1]:.2f}, {tok[2]:.2f}].", ""]
        result["subsets"], more = split_contrasts(rows, primary + secondary, rng)
        lines += more
        result["floors"], more = floors(rows)
        lines += more
    return result, "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("batches", type=Path, nargs="*")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--round", type=int, choices=sorted(CONTRASTS), default=1, help="Protocol round (contrast set)")
    parser.add_argument("--default-rule", nargs=2, type=Path, metavar=("FRESH_JSON", "ITBENCH_JSON"))
    args = parser.parse_args()
    if args.default_rule:
        fresh, itb = (json.loads(p.read_text()) for p in args.default_rule)
        _, lines = default_rule(fresh, itb, args.round if args.round >= 3 else 3)
        text = "\n".join(lines) + "\n"
        (args.out or args.default_rule[0].with_name("default-rule.md")).write_text(text)
        print(text)
        return
    result, text = analyse(args.batches, args.round)
    out = args.out or args.batches[0] / "analysis.md"
    out.write_text(text)
    out.with_suffix(".json").write_text(json.dumps(result, indent=2, default=list))
    print(text)


if __name__ == "__main__":
    main()
