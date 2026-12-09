"""Provider-outage check for one batch (docs/EVAL_PROTOCOL_R3.md §3, the void rule).

    uv run python scripts/outage.py docs/eval/<batch> [--runs-dir runs/r3]

A run counts as hit by the provider if it crashed, or if any agent failure it recorded (AGENT_FAILED events, or the
failures list in state.json) names a model-client error. Tool failures (the simulated sources' own faults) do not
count. The decision uses error logs only, never results, and treats every arm the same way. A batch is void when
more than 5% of its runs were hit; it is then archived and re-run in full under a new batch name.
"""

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

from incident_investigator.application.tools import DATA_TOOLS

# Model-client errors only. Not bare TimeoutError (the runtime's own per-task limit) and not httpx connection errors
# (the simulated sources and ITBench logs mention those); "Error code: NNN" is how a status error reads once
# only its message survives.
PROVIDER = re.compile(r"\b(APIError|APIConnectionError|APITimeoutError|APIStatusError|RateLimitError|"
                      r"InternalServerError|BadRequestError|AuthenticationError|PermissionDeniedError|"
                      r"ServiceResponseException|ServiceInvalidResponseError|ChatClientException)\b|"
                      r"Error code: (?:429|5\d\d)\b")
VOID_SHARE = 0.05
# A request longer than the model's context window is the arm's own failure (round 4: the forked team's shared
# history), not the provider's, so it never voids a batch.
CONTEXT = re.compile(r"context.length|context_length|maximum context|too many tokens|input is too long|"
                     r"prompt is too long", re.I)


def hit(run_dir: Path, row: dict) -> str | None:
    if row.get("outcome") == "CRASH" or row.get("verdict") == "crash":
        return "crash"
    texts = []
    if (events := run_dir / "events.jsonl").exists():
        for line in events.read_text().splitlines():
            if '"agent_failed"' in line:
                event = json.loads(line)
                if event.get("type") == "agent_failed":
                    error = (event.get("payload") or {}).get("error", "")
                    if not error.startswith("ended without"):  # the nudge quotes the model's own text
                        texts.append(error)
    if (state := run_dir / "state.json").exists():
        texts += [f.get("error", "") for f in json.loads(state.read_text()).get("failures", [])
                  if f.get("what") not in DATA_TOOLS]  # a source's own failure is not the provider's
    for text in texts:
        if CONTEXT.search(text or ""):
            continue
        if m := PROVIDER.search(text or ""):
            return m.group(0)
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("batch", type=Path)
    parser.add_argument("--runs-dir", type=Path, default=Path("runs/r3"))
    args = parser.parse_args()
    rows = [json.loads(line) for line in (args.batch / "grades.jsonl").read_text().splitlines() if line.strip()]
    hits = {r["run_id"]: why for r in rows if (why := hit(args.runs_dir / r["run_id"], r))}
    by_arm = Counter(r["system"] for r in rows if r["run_id"] in hits)
    share = len(hits) / max(len(rows), 1)
    print(f"{args.batch.name}: {len(hits)}/{len(rows)} runs hit by the provider ({share:.1%}); by arm: {dict(by_arm)}")
    for run_id, why in sorted(hits.items()):
        print(f"  {run_id}: {why}")
    void = share > VOID_SHARE
    print("VOID: archive the batch and re-run it in full" if void else "ok")
    return 1 if void else 0


if __name__ == "__main__":
    sys.exit(main())
