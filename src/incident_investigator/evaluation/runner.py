"""Runs scenarios × systems × repeats, grades every run, and writes the comparison.

Output for a batch:
    docs/eval/<batch>/grades.jsonl   one Grade per run
    docs/eval/<batch>/summary.json   aggregates per system and per scenario
    docs/eval/<batch>/results.md     the comparison table
Recorded runs (LLM_MODE=record) can be replayed offline with LLM_MODE=replay and no API key.
"""

import asyncio
import json
import random
import statistics
from collections import Counter, defaultdict
from pathlib import Path

from incident_investigator.application.service import investigate
from incident_investigator.application.systems import runner_for
from incident_investigator.config import Settings
from incident_investigator.domain.budget import BudgetCaps
from incident_investigator.evaluation.grader import Grade, crash_grade, grade_run, manifest_sha

SCENARIOS = Path("data/scenarios")


def ordered(jobs: list[tuple], shuffle_seed: str | None) -> list[tuple]:
    """Jobs as (scenario, system, repeat), repeats outermost. With a seed, the jobs inside each repeat are shuffled
    reproducibly, so no system always starts first (and runs at the busiest moments) for every scenario. Without one,
    the order is unchanged: scenario, then system, as round 1 ran."""
    if shuffle_seed is None:
        return jobs
    out: list[tuple] = []
    for r in sorted({j[2] for j in jobs}):
        block = [j for j in jobs if j[2] == r]
        random.Random(f"{shuffle_seed}:{r}").shuffle(block)
        out += block
    return out


def unsealed(settings: Settings, caps: BudgetCaps | None = None) -> list[str]:
    """Why a benchmark run would not be sealed: anything that reaches outside the run or differs between arms.
    Empty means sealed. Checked on the parsed settings, because empty values in the environment are ignored."""
    from incident_investigator.infrastructure.delivery import report_route

    problems = []
    if settings.web_search_enabled:
        problems.append("web search is enabled (a web search key is set)")
    if report_route(settings).token is not None or settings.slack_bot_token or settings.slack_channel_id:
        problems.append("a Slack bot token or channel is set (reports could reach a real channel)")
    if settings.simulated_via_mcp:
        problems.append("SIMULATED_VIA_MCP is on (round 3 runs the native connectors)")
    if caps is not None and settings.agent_max_seconds < caps.wall_seconds:
        problems.append(f"AGENT_MAX_SECONDS={settings.agent_max_seconds:g} is below the run wall cap "
                        f"({caps.wall_seconds}s): systems that split work across agents would get more time")
    if settings.kb_dir is not None:
        problems.append("KB_DIR is set")
    if settings.llm_mode != "record":
        problems.append(f"LLM_MODE is {settings.llm_mode}, not record")
    if not settings.llm_cache_per_run:
        problems.append("LLM_CACHE_PER_RUN is off (repeats would overwrite each other's recordings)")
    return problems


def scored_scenarios() -> list[str]:
    if not SCENARIOS.is_dir():
        raise SystemExit("eval runs the scored scenarios in the repository's data/scenarios: run it from a clone of "
                         "the repository (a pip install has only the demo worlds dev-01..03).")
    return sorted(p.name for p in SCENARIOS.iterdir() if p.name.startswith("sc-"))


async def run_batch(batch: str, scenarios: list[str], systems: list[str], repeats: int, settings: Settings, *,
                    concurrency: int = 4, caps: BudgetCaps | None = None, on_done=None,
                    shuffle_seed: str | None = None, first_repeat: int = 1) -> list[Grade]:
    out_dir = Path("docs/eval") / batch
    out_dir.mkdir(parents=True, exist_ok=True)
    sem = asyncio.Semaphore(concurrency)
    grades: list[Grade] = []
    jobs = ordered([(sc, system, r) for r in range(first_repeat, first_repeat + repeats) for sc in scenarios
                    for system in systems],
                   shuffle_seed)

    async def one(sc: str, system: str, r: int) -> None:
        async with sem:
            run_id = f"{batch}-{sc}-{system}-r{r}"
            try:
                result = await investigate(SCENARIOS / sc, settings, system=system, runner=runner_for(system),
                                           caps=caps, run_id=run_id, knowledge="ephemeral",
                                           meta_extra={"batch": batch, "concurrency": concurrency, "repeat": r,
                                                       "truth_manifest_sha": manifest_sha()})
                grade = grade_run(result.run_dir)
            except Exception as exc:  # a crashed run is recorded and scored, never dropped
                print(f"  {run_id}: crashed: {type(exc).__name__}: {exc}")
                grade = crash_grade(run_id, sc, system, f"{type(exc).__name__}: {exc}")
            grades.append(grade)
            with (out_dir / "grades.jsonl").open("a") as f:
                f.write(grade.model_dump_json() + "\n")
            if on_done:
                on_done(grade)

    await asyncio.gather(*(one(*job) for job in jobs))
    summary = summarise(grades)
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2))
    (out_dir / "results.md").write_text(to_markdown(batch, summary))
    return grades


def _mean(values: list[float | None]) -> float | None:
    values = [v for v in values if v is not None]
    return round(statistics.fmean(values), 3) if values else None


def summarise(grades: list[Grade]) -> dict:
    by_system: dict[str, list[Grade]] = defaultdict(list)
    by_cell: dict[tuple[str, str], list[Grade]] = defaultdict(list)
    for g in grades:
        by_system[g.system].append(g)
        by_cell[(g.scenario, g.system)].append(g)
    systems = {}
    for system, gs in sorted(by_system.items()):
        majority = []
        for (sc, sy), cell in by_cell.items():
            if sy == system:
                majority.append(statistics.median(g.score for g in cell))
        systems[system] = {
            "runs": len(gs),
            "accuracy_mean": _mean([g.score for g in gs]),
            "accuracy_median_of_repeats": _mean(majority),
            # Strict: only a full MATCH or PASS counts. Confident wrong: a conclusive verdict that is not a MATCH.
            "accuracy_strict": _mean([g.score_strict for g in gs]),
            "score_calibrated": _mean([g.score_calibrated for g in gs]),
            "confident_wrong": _mean([1.0 if g.verdict == "conclusive" and g.outcome_v2 != "MATCH" and
                                      g.expected_verdict == "conclusive" or g.outcome_v2 == "FAIL" else 0.0 for g in gs]),
            "outcomes_v2": dict(sorted(Counter(g.outcome_v2 for g in gs).items())),
            "crashes": sum(g.outcome_v2 == "CRASH" for g in gs),
            "cap_bound": sum(g.termination_reason.startswith("budget") for g in gs),
            "outcomes": dict(sorted(Counter(g.outcome for g in gs).items())),
            "chain_coverage": _mean([g.chain_coverage for g in gs]),
            "grounding_precision": _mean([g.grounding_precision for g in gs]),
            "key_evidence_recall": _mean([g.key_evidence_recall for g in gs]),
            "tool_calls": _mean([g.tool_calls for g in gs]),
            "model_calls": _mean([g.model_calls for g in gs]),
            "input_tokens": _mean([g.input_tokens for g in gs]),
            "cached_tokens": _mean([g.cached_tokens for g in gs]),
            "output_tokens": _mean([g.output_tokens for g in gs]),
            "latency_s": _mean([g.latency_s for g in gs]),
            "failed_tasks": _mean([g.failed_tasks for g in gs]),
        }
    scenarios = {}
    for (sc, system), cell in sorted(by_cell.items()):
        scenarios.setdefault(sc, {})[system] = {
            "outcomes": [g.outcome for g in cell], "score": _mean([g.score for g in cell]),
            "root_causes": [g.root_cause for g in cell], "expected": cell[0].expected_root_cause,
            "expected_verdict": cell[0].expected_verdict, "verdicts": [g.verdict for g in cell],
            "tokens": _mean([g.input_tokens + g.output_tokens for g in cell]), "latency_s": _mean([g.latency_s for g in cell]),
        }
    return {"systems": systems, "scenarios": scenarios}


def to_markdown(batch: str, summary: dict) -> str:
    rows = [("Root-cause accuracy (mean score)", "accuracy_mean", "{:.2f}"),
            ("Accuracy, median of repeats per scenario", "accuracy_median_of_repeats", "{:.2f}"),
            ("Strict accuracy (MATCH or PASS only)", "accuracy_strict", "{:.2f}"),
            ("Calibrated score (confident wrong = -0.5)", "score_calibrated", "{:.2f}"),
            ("Confident wrong, share of runs", "confident_wrong", "{:.2f}"),
            ("Crashed runs", "crashes", "{:d}"), ("Runs stopped by a budget cap", "cap_bound", "{:d}"),
            ("Causal-chain coverage", "chain_coverage", "{:.2f}"),
            ("Grounding precision (cited ids that tools returned)", "grounding_precision", "{:.3f}"),
            ("Key-evidence recall", "key_evidence_recall", "{:.2f}"),
            ("Tool calls per run", "tool_calls", "{:.1f}"), ("Model calls per run", "model_calls", "{:.1f}"),
            ("Input tokens per run", "input_tokens", "{:,.0f}"), ("of which cached", "cached_tokens", "{:,.0f}"),
            ("Output tokens per run", "output_tokens", "{:,.0f}"), ("Latency per run (s)", "latency_s", "{:.0f}"),
            ("Failed agent tasks per run", "failed_tasks", "{:.2f}")]
    systems = list(summary["systems"])
    out = [f"# Evaluation results: {batch}", "", "| Metric | " + " | ".join(systems) + " |",
           "|---|" + "---|" * len(systems)]
    for label, key, fmt in rows:
        cells = [(fmt.format(summary["systems"][s][key]) if summary["systems"][s][key] is not None else "-") for s in systems]
        out.append(f"| {label} | " + " | ".join(cells) + " |")
    out.append("| Outcomes (pre-registered) | " + " | ".join(", ".join(f"{k} {v}" for k, v in summary["systems"][s]["outcomes_v2"].items())
                                                         for s in systems) + " |")
    out.append("| Outcomes (legacy) | " + " | ".join(", ".join(f"{k} {v}" for k, v in summary["systems"][s]["outcomes"].items())
                                          for s in systems) + " |")
    out += ["", "## Per scenario", "", "| Scenario | Expected | " + " | ".join(systems) + " |", "|---|---|" + "---|" * len(systems)]
    for sc, cells in summary["scenarios"].items():
        any_cell = next(iter(cells.values()))
        exp = any_cell["expected"]
        expected = f"{exp['category']} on {exp['service']}" if exp else any_cell["expected_verdict"]
        out.append(f"| {sc} | {expected} | " + " | ".join(
            " ".join(cells[s]["outcomes"]) if s in cells else "-" for s in systems) + " |")
    return "\n".join(out) + "\n"
