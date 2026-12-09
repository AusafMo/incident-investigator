"""Score the fix-PR gate on recorded runs (docs/FIX_PROTOCOL.md). Reads each run's report and evidence, the scenario's
incident and change diffs, and the frozen answer sheets; makes no model call.

    uv run python scripts/fix_gate_eval.py --runs ../iio-r3/runs/r3 --data ../iio-r3/data \
        --batches r3-fresh-1,r3-fresh-2,r3-fresh-3 --out docs/eval/fix-gate-r3
"""

import argparse
import collections
import json
import math
from datetime import datetime
from pathlib import Path

from incident_investigator.application.fix.gate import REPO_CAUSES, FixPlan, invert_patch, plan_fix
from incident_investigator.domain.report import Report

ORDER = ("single-verified", "single-agent", "hybrid", "multi-agent", "fork", "fork-checkpoint")


def upper95(k: int, n: int) -> float:
    """Clopper-Pearson two-sided 95% upper bound on a binomial share (bisection on the CDF)."""
    if n == 0 or k >= n:
        return 1.0
    cdf = lambda p: sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k + 1))  # noqa: E731
    lo, hi = k / n, 1.0
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if cdf(mid) > 0.025 else (lo, mid)
    return hi


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=Path, required=True)
    ap.add_argument("--data", type=Path, required=True, help="Folder holding scenarios/ and ground_truth/")
    ap.add_argument("--batches", required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    from incident_investigator.evaluation import grader
    manifest = args.data / "ground_truth" / "MANIFEST.sha256"
    grader.MANIFESTS = (manifest,)   # the run's own frozen manifest; refuse any answer sheet that changed

    rows = []
    for batch in args.batches.split(","):
        for run in sorted(args.runs.glob(f"{batch}-*")):
            if not (run / "report.json").exists():
                continue
            meta = json.loads((run / "meta.json").read_text())
            scenario, system = meta["scenario"].rsplit("/", 1)[-1], meta["system"]
            sheet = args.data / "ground_truth" / f"{scenario}.json"
            grader.check_frozen(sheet)
            truth = json.loads(sheet.read_text())
            world = args.data / "scenarios" / scenario
            incident = json.loads((world / "incident.json").read_text())
            impact = datetime.fromisoformat(incident["impact_started_at"].replace("Z", "+00:00"))
            report = Report.model_validate_json((run / "report.json").read_text())
            evidence = json.loads((run / "state.json").read_text())["evidence"]
            events = [json.loads(l) for l in (run / "events.jsonl").read_text().splitlines() if l.strip()]
            verdicts = [e["payload"].get("decision") for e in events if e["type"] == "critic_verdict"]
            decision = plan_fix(report, evidence, impact, critic_verdict=verdicts[-1] if verdicts else None)
            # Fix truth (protocol): a repository cause, and the release its answer sheet names in the key evidence.
            named = [(k.get("service") or truth["root_cause"]["service"], k["head"])
                     for k in truth.get("key_evidence", []) if k.get("head")] if truth.get("root_cause") else []
            culprit = named[0] if named and truth["root_cause"]["category"] in REPO_CAUSES else None
            row = {"run": run.name, "batch": batch, "scenario": scenario, "system": system,
                   "fixable": culprit is not None, "truth": truth.get("root_cause"), "culprit": culprit}
            if isinstance(decision, FixPlan):
                right = culprit == (decision.service, decision.head)
                exact = None
                if right and decision.tier in (1, 2):
                    comps = [json.loads(l) for l in (world / "world" / "comparisons.jsonl").read_text().splitlines() if l.strip()]
                    comp = next(c for c in comps if c["service"] == decision.service and c["head"] == decision.head)
                    want = {f["filename"]: invert_patch(f["patch"]) for f in comp["files"] if f["filename"] in decision.patch}
                    exact = want == decision.patch
                row |= {"pr": True, "tier": decision.tier, "service": decision.service, "head": decision.head,
                        "right": right, "patch_exact": exact,
                        "names_a_truth_release": (decision.service, decision.head) in named}
            else:
                row |= {"pr": False, "step": decision.step, "reason": decision.reason}
            rows.append(row)

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "decisions.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    systems = [s for s in ORDER if any(r["system"] == s for r in rows)]
    out = ["# Fix-PR gate on recorded runs", "", f"Batches: {args.batches}. Protocol: docs/FIX_PROTOCOL.md. "
           f"{len(rows)} runs; {len({r['scenario'] for r in rows if r['fixable']})} worlds with a repository cause.", "",
           "| Arm | Runs | PRs | Wrong PRs | Wrong share (95% upper) | PRs where no repository cause | Recall on fixable runs | Tier 1/2/3 | Tier 1/2 patch exact |",
           "|---|---|---|---|---|---|---|---|---|"]
    summary = {}
    for s in systems:
        rs = [r for r in rows if r["system"] == s]
        prs = [r for r in rs if r["pr"]]
        wrong = [r for r in prs if not r["right"]]
        fx = [r for r in rs if r["fixable"]]
        recall = sum(r["pr"] and r["right"] for r in fx)
        tiers = collections.Counter(r["tier"] for r in prs)
        exact = [r["patch_exact"] for r in prs if r.get("patch_exact") is not None]
        ub = upper95(len(wrong), len(prs))
        summary[s] = {"runs": len(rs), "prs": len(prs), "wrong": len(wrong), "wrong_upper95": ub,
                      "wrong_no_repo_cause": sum(not r["fixable"] for r in wrong), "recall": recall, "fixable_runs": len(fx),
                      "tiers": dict(tiers), "patch_exact": [sum(exact), len(exact)],
                      "why_no_pr_on_fixable": dict(collections.Counter(r["step"] for r in fx if not r["pr"])),
                      "wrong_runs": [r["run"] for r in wrong]}
        share = f"{len(wrong) / len(prs):.3f} ({ub:.3f})" if prs else "–"
        out.append(f"| {s} | {len(rs)} | {len(prs)} | {len(wrong)} | {share} | {summary[s]['wrong_no_repo_cause']} | "
                   f"{recall}/{len(fx)} ({recall / len(fx):.2f}) | {tiers[1]}/{tiers[2]}/{tiers[3]} | "
                   f"{sum(exact)}/{len(exact)} |")
    out += ["", "## Why no PR on runs of fixable worlds (first failing gate step)", "",
            "| Arm | 1 not conclusive | 2 no critic approval | 3 not a repository cause | 4 no diff fetched | 5 ambiguous | 6 not the live release |",
            "|---|---|---|---|---|---|---|"]
    for s in systems:
        w = summary[s]["why_no_pr_on_fixable"]
        out.append(f"| {s} | " + " | ".join(str(w.get(i, 0)) for i in range(1, 7)) + " |")
    wrong_rows = [r for r in rows if r["pr"] and not r["right"]]
    if wrong_rows:
        out += ["", "## Wrong PRs", "", "Last column: the PR reverts a release the answer sheet names as key evidence "
                "although its category is not a repository cause (wrong by the protocol, shown for transparency).", "",
                "| Run | Truth | Culprit (truth) | PR (service, head) | Tier | Names a truth release |",
                "|---|---|---|---|---|---|"]
        for r in wrong_rows:
            t = r["truth"] or {}
            out.append(f"| {r['run']} | {t.get('category', 'no cause')} on {t.get('service', '-')} | {r['culprit']} | "
                       f"{r['service']}, {r['head']} | {r['tier']} | {'yes' if r['names_a_truth_release'] else 'no'} |")
    v = summary.get("single-verified")
    if v:
        ok = v["prs"] > 0 and v["wrong_upper95"] <= 0.10
        out += ["", "## Decision rule (pre-registered)", "",
                f"single-verified: {v['wrong']} wrong of {v['prs']} PRs, 95% upper bound {v['wrong_upper95']:.3f}. "
                + ("At most 0.10: the `draft` mode is supported." if ok else
                   "Above 0.10 (or no PRs): `draft` stays unsupported; the default stays dry run.")]
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (args.out / "results.md").write_text("\n".join(out) + "\n")
    print("\n".join(out))


if __name__ == "__main__":
    main()
