"""Round-4 descriptive measures per arm (docs/EVAL_PROTOCOL_R4.md §4, exploratory).

    uv run python scripts/r4_descriptive.py docs/eval/<batch> [more batches ...] [--runs-dir runs/r4]

Per arm: how runs ended (a budget cap, the token cap in particular), the prompt-cache share of input tokens, the
critic's decisions over all its verdicts, the share of runs whose last verdict approved, and the confident-and-wrong
rate (a conclusive answer graded MISMATCH or FAIL). It reads grades and run events only and changes nothing.
"""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

WRONG = {"MISMATCH", "FAIL"}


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
    print("| Arm | Runs | Ended on a budget cap | On the token cap | Cache share of input | Critic verdicts "
          "(approve / challenge / insufficient / no incident) | Last verdict approve | Confident and wrong |")
    print("|---|---|---|---|---|---|---|---|")
    for arm, rs in sorted(by.items()):
        n = len(rs)
        budget = sum(1 for r in rs if str(r.get("termination_reason", "")).startswith("budget"))
        tokens = sum(1 for r in rs if r.get("termination_reason") == "budget: tokens")
        inp = sum(r.get("input_tokens") or 0 for r in rs)
        cached = sum(r.get("cached_tokens") or 0 for r in rs)
        verdicts, last_approve = Counter(), 0
        for r in rs:
            events = args.runs_dir / r["run_id"] / "events.jsonl"
            if not events.exists():
                continue
            mine = [json.loads(line)["payload"].get("decision") for line in events.read_text().splitlines()
                    if '"critic_verdict"' in line]
            verdicts.update(mine)
            last_approve += bool(mine) and mine[-1] == "approve"
        wrong = sum(1 for r in rs if r.get("verdict") == "conclusive" and r.get("outcome") in WRONG)
        v = "/".join(str(verdicts.get(k, 0)) for k in ("approve", "challenge", "insufficient", "no_incident"))
        print(f"| {arm} | {n} | {budget / n:.2f} | {tokens / n:.2f} | {cached / inp if inp else 0:.2f} | {v} | "
              f"{last_approve / n:.2f} | {wrong / n:.2f} |")


if __name__ == "__main__":
    main()
