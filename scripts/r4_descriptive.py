"""Round-4 descriptive measures per arm (docs/EVAL_PROTOCOL_R4.md §4, exploratory).

    uv run python scripts/r4_descriptive.py docs/eval/<batch> [more batches ...] [--runs-dir runs/r4]

Per arm: the share of runs that ended on a budget cap; the share whose token use reached the token cap at any point
(from the run's final usage, since the recorded reason names the first cap checked); the prompt-cache share of input
tokens; the critic's decisions over all its verdicts and the share of runs whose last verdict approved; tool calls
refused for being another role's (the forked team only), per run; and the confident-and-wrong rate as the runner
defines it (a conclusive verdict that is not a MATCH on a conclusive truth, or any FAIL). Synthetic batches only:
ITBench rows carry no termination reason or cache counts. It reads grades, state and events and changes nothing.
"""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("batches", type=Path, nargs="+")
    parser.add_argument("--runs-dir", type=Path, default=Path("runs/r4"))
    args = parser.parse_args()
    rows = []
    for b in args.batches:
        rows += [json.loads(line) for line in (b / "grades.jsonl").read_text().splitlines() if line.strip()]
    by = defaultdict(list)
    for r in rows:
        by[r["system"]].append(r)
    if rows and "outcome" not in rows[0]:
        raise SystemExit("ITBench batch: these measures need synthetic-batch grades")
    print("| Arm | Runs | Ended on a budget cap | Reached the token cap | Cache share of input | Critic verdicts "
          "(approve / challenge / insufficient / no incident) | Last verdict approve | Refused calls per run | "
          "Confident and wrong |")
    print("|---|---|---|---|---|---|---|---|---|")
    for arm, rs in sorted(by.items()):
        n = len(rs)
        budget = sum(1 for r in rs if str(r.get("termination_reason", "")).startswith("budget"))
        tokens = 0
        inp = sum(r.get("input_tokens") or 0 for r in rs)
        cached = sum(r.get("cached_tokens") or 0 for r in rs)
        verdicts, last_approve, refused = Counter(), 0, 0
        for r in rs:
            run = args.runs_dir / r["run_id"]
            if (state := run / "state.json").exists():
                st = json.loads(state.read_text())
                tokens += (st.get("usage") or {}).get("tokens", 0) >= (st.get("caps") or {}).get("tokens", float("inf"))
            if not (events := run / "events.jsonl").exists():
                continue
            lines = events.read_text().splitlines()
            mine = [json.loads(line)["payload"].get("decision") for line in lines if '"critic_verdict"' in line]
            verdicts.update(mine)
            last_approve += bool(mine) and mine[-1] == "approve"
            refused += sum(1 for line in lines if '"tool_refused"' in line)
        wrong = sum(1 for r in rs if (r.get("verdict") == "conclusive" and r.get("outcome_v2") != "MATCH"
                                      and r.get("expected_verdict") == "conclusive") or r.get("outcome_v2") == "FAIL")
        v = "/".join(str(verdicts.get(k, 0)) for k in ("approve", "challenge", "insufficient", "no_incident"))
        print(f"| {arm} | {n} | {budget / n:.2f} | {tokens / n:.2f} | {cached / inp if inp else 0:.2f} | {v} | "
              f"{last_approve / n:.2f} | {refused / n:.2f} | {wrong / n:.2f} |")


if __name__ == "__main__":
    main()
