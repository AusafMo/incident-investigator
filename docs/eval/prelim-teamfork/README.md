# Preliminary: team-fork vs multi-agent (D-55)

15 odd-numbered hx worlds (already seen in earlier rounds, so not held out), 1 repeat, `--sealed`, DeepSeek V4.1 Flash.
`grades.jsonl` and `results.md` are written by the runner; nothing here is hand-copied.

Caveats:
- Ran at commit 864c715, before the review fixes to team-fork (nudge isolation, logged refusals, the removed
  efficiency instruction).
- The single-verified comparison uses its existing runs on the same worlds from `docs/eval/sample-hx` (2 repeats),
  made with older code: before D-51/D-52 and with a 300 s per-agent limit.
- 15 runs per arm: 0.80 vs 0.87 strict is one world. It shows team-fork is not better than the default at about 5x the
  tokens, not that it is worse.

| Arm | Strict | Tokens per run | Uncached input | Latency | Past the 4M token cap |
|---|---|---|---|---|---|
| team-fork | 0.80 | 3.15M | 104k | 336 s | 4 of 15 (6.0–7.2M) |
| multi-agent | 0.73 | 1.10M | 170k | 540 s | 0 |
| single-verified (sample-hx) | 0.87 | 0.60M | 46k | 273 s | 0 |

The token cap stops data queries, not model calls; every team-fork role resends the growing shared history, so long
investigations snowball. Descriptive table from `scripts/r4_descriptive.py`:
`uv run python scripts/r4_descriptive.py docs/eval/prelim-teamfork --runs-dir runs/prelim-tf` (the runs are not committed).
