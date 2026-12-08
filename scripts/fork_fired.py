"""How often the fork arm forked, and its strict accuracy split by fired / not fired (EVAL_PROTOCOL_R3 §4).

    uv run python scripts/fork_fired.py docs/eval/<batch> [more batches ...] [--runs-dir runs/r3]

Descriptive only: whether a run forks is decided during the run (two hypotheses active), so the split conditions on
something that happens after the arm is assigned. Paired with fork-checkpoint (C) on the same scenario and repeat,
which shows whether forked runs were harder scenarios to begin with.
"""

import argparse
import json
import statistics
from pathlib import Path


def fired(run_dir: Path) -> bool | None:
    events = run_dir / "events.jsonl"
    if not events.exists():
        return None
    return any('"forked_from"' in line for line in events.read_text().splitlines())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("batches", type=Path, nargs="+")
    parser.add_argument("--runs-dir", type=Path, default=Path("runs/r3"))
    args = parser.parse_args()
    rows = []
    for b in args.batches:
        rows += [json.loads(line) for line in (b / "grades.jsonl").read_text().splitlines() if line.strip()]
    strict = lambda r: r.get("score_strict", 1.0 if r.get("outcome") in ("MATCH", "PASS") or r.get("strict") else 0.0)  # noqa: E731
    key = lambda r: (r["scenario"], r.get("repeat") or r["run_id"].rsplit("-r", 1)[1])  # noqa: E731
    c_by = {key(r): strict(r) for r in rows if r["system"] == "fork-checkpoint"}
    groups: dict[str, list[tuple[float, float | None]]] = {"fired": [], "not fired": [], "unknown": []}
    for r in rows:
        if r["system"] != "fork":
            continue
        f = fired(args.runs_dir / r["run_id"])
        groups["unknown" if f is None else "fired" if f else "not fired"].append((strict(r), c_by.get(key(r))))
    total = sum(len(v) for v in groups.values())
    print(f"fork runs: {total}")
    print("| Group | Runs | Share | F strict | C strict, same scenario and repeat |\n|---|---|---|---|---|")
    for name, vals in groups.items():
        if not vals:
            continue
        cs = [c for _, c in vals if c is not None]
        print(f"| {name} | {len(vals)} | {len(vals) / total:.2f} | {statistics.fmean(v for v, _ in vals):.3f} | "
              f"{statistics.fmean(cs):.3f} |" if cs else f"| {name} | {len(vals)} | {len(vals) / total:.2f} | "
              f"{statistics.fmean(v for v, _ in vals):.3f} | n/a |")


if __name__ == "__main__":
    main()
