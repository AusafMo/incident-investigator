"""Pre-registered analysis of an evaluation batch (docs/EVAL_PROTOCOL.md §2.2-2.4, §2.7).

    uv run python scripts/analyze_final.py docs/eval/<batch> [--out docs/eval/<batch>/analysis.md]

Unit of analysis: the scenario. Per scenario and arm, the score is the mean over repeats; a contrast is the mean over
scenarios of the paired difference. Inference:
    - two-level bootstrap (scenarios with replacement, then repeats within each scenario), 10 000 resamples
    - sign-flip permutation test on the per-scenario paired differences (exact when 2^n <= 200 000)
    - Holm correction over the primary contrasts; secondary contrasts are exploratory (unadjusted)
Decision per contrast (delta = 0.15, alpha = 0.05):
    helps          Holm-adjusted p < alpha and estimate >= +delta
    hurts          Holm-adjusted p < alpha and estimate <= -delta
    equivalent     90% CI inside [-delta, +delta] (TOST)
    inconclusive   anything else
Cost (tokens, model calls) is descriptive: the ratio to the single agent with a bootstrap 95% CI.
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
# Contrasts per round. Round 1 (docs/EVAL_PROTOCOL.md) is the default and unchanged; round 3
# (docs/EVAL_PROTOCOL_R3.md) adds the fork arm and compares the experiments with the shipped default.
CONTRASTS = {1: ([(V, A), (H, A), (M, A)], [(H, V), (M, H)]),
             3: ([(V, A), (H, A), (M, A), (F, A), (C, A)], [(H, V), (M, V), (F, V), (C, V), (F, C)])}
PRIMARY, SECONDARY = CONTRASTS[1]
METRICS = [("score_strict", "Strict accuracy (primary)"), ("score_calibrated", "Calibrated score"),
           ("score", "Lenient score (legacy)")]


def load(batch: Path) -> list[dict]:
    rows = [json.loads(line) for line in (batch / "grades.jsonl").read_text().splitlines() if line.strip()]
    for r in rows:  # batches graded before the pre-registered scores existed
        r.setdefault("score_strict", 1.0 if r["outcome"] in ("MATCH", "PASS") else 0.0)
        r.setdefault("score_calibrated", None)
    return rows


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


def cost_ratio(rows: list[dict], arm: str, key, rng: random.Random) -> tuple[float, float, float] | None:
    per = defaultdict(lambda: defaultdict(list))
    for r in rows:
        per[r["scenario"]][r["system"]].append(key(r))
    pairs = [(v[arm], v[A]) for v in per.values() if v.get(arm) and v.get(A)]
    if not pairs:
        return None
    ratio = lambda ps: sum(statistics.fmean(a) for a, _ in ps) / max(sum(statistics.fmean(b) for _, b in ps), 1e-9)  # noqa: E731
    boots = sorted(ratio([pairs[rng.randrange(len(pairs))] for _ in pairs]) for _ in range(2000))
    return ratio(pairs), boots[50], boots[1949]


def analyse(batch: Path, round_: int = 1) -> tuple[dict, str]:
    primary, secondary = CONTRASTS[round_]
    rows = load(batch)
    rng = random.Random(SEED)
    arms = sorted({r["system"] for r in rows})
    result: dict = {"batch": batch.name, "runs": len(rows), "arms": arms, "delta": DELTA, "alpha": ALPHA, "metrics": {}}
    lines = [f"# Pre-registered analysis: {batch.name}", "",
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
    return result, "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("batch", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--round", type=int, choices=sorted(CONTRASTS), default=1, help="Protocol round (contrast set)")
    args = parser.parse_args()
    result, text = analyse(args.batch, args.round)
    out = args.out or args.batch / "analysis.md"
    out.write_text(text)
    out.with_suffix(".json").write_text(json.dumps(result, indent=2, default=list))
    print(text)


if __name__ == "__main__":
    main()
