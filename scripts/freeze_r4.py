"""Freeze round 4 (docs/EVAL_PROTOCOL_R4.md §5). The same procedure as round 3 (scripts/freeze_r3.py), whose beacon,
seed and generation code it reuses unchanged; only the sets, arms and batch names differ.

    uv run python scripts/freeze_r4.py            # freeze: tag, wait for the beacon, generate, validate, record
    uv run python scripts/freeze_r4.py --dry-run  # everything except the tag, with a stand-in beacon value
    uv run python scripts/freeze_r4.py --verify   # before launch: regenerate the worlds from the recorded seeds and
                                                  # check every world and answer sheet against the manifest

Steps, in order; it stops on the first failure:
    1. the working tree is clean, the protocol says `Status: FROZEN` and names a drand quicknet round that has not
       been published yet; tag HEAD `eval-r4-code` (once: the tag must not exist)
    2. wait for that round; read its randomness from four drand relays: at least three must answer and every answer
       must agree (round 3 needed amendment A1 when one relay refused; `--resume` finishes a freeze whose tag exists)
    3. S1 = SHA-256("<tag SHA>:<randomness>") (first 40 hex), S2 = SHA-256(S1) (first 40 hex)
    4. generate hv-01..30 with S1 and hw-01..30 with S2 (scripts/scenarios/heldout.py, unchanged) and validate each
       set; logged deterministic retries as in round 3
    5. write data/ground_truth/MANIFEST-R4.sha256 over every answer sheet round 4 grades (hv, hw and the 16 ITBench
       answers and entity sets) and over every world directory
    6. fill the beacon value, seeds, attempts, manifest hash and launch commands into the protocol
"""

import argparse
import hashlib
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import freeze_r3 as r3  # noqa: E402  (beacon, seeds, generation and hashing, unchanged)

ROOT = r3.ROOT
PROTOCOL = ROOT / "docs" / "EVAL_PROTOCOL_R4.md"
MANIFEST = ROOT / "data" / "ground_truth" / "MANIFEST-R4.sha256"
TAG = "eval-r4-code"
SETS = ("hv", "hw")
RELAYS = r3.RELAYS + r3.MORE_RELAYS
ARMS = "single-agent,single-verified,multi-agent,team-fork"
ENV = r3.ENV.replace("runs/llm-cache-r3", "runs/llm-cache-r4").replace("RUNS_DIR=runs/r3", "RUNS_DIR=runs/r4")


def manifest_lines() -> list[str]:
    truth = ROOT / "data" / "ground_truth"
    sheets = [truth / f"{sid}.json" for p in SETS for sid in r3.ids(p)]
    answers = ROOT / "data" / "itbench" / "answers"
    sheets += [answers / f"itb-{n:03d}.{ext}" for n in r3.ITB for ext in ("yaml", "entities.json")]
    lines = [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}" for p in sheets]
    worlds = ROOT / "data" / "scenarios"
    return lines + [f"{r3.tree_hash(worlds / sid)}  {sid}/" for p in SETS for sid in r3.ids(p)]


def verify(text: str) -> None:
    """The run location holds the frozen code and the frozen worlds."""
    changed = r3.run("git", "diff", "--name-only", TAG, "HEAD", "--", "src", "scripts", "tests", "pyproject.toml",
                     "uv.lock")
    if changed or r3.run("git", "status", "--porcelain", "--untracked-files=no"):
        sys.exit(f"the code here differs from {TAG}: {changed or 'uncommitted changes'}")
    for prefix in SETS:
        m = re.search(rf"^- {prefix} generated with seed `([0-9a-f]{{40}})`", text, re.M)
        if not m:
            sys.exit(f"no recorded seed for {prefix}: freeze first")
        r3.run("uv", "run", "python", "scripts/scenarios/heldout.py", "--seed", m.group(1), "--prefix", prefix)
    bad = sorted(set(MANIFEST.read_text().splitlines()) ^ set(manifest_lines()))
    if bad:
        sys.exit("manifest mismatch:\n  " + "\n  ".join(bad[:20]))
    print(f"worlds and answer sheets match the manifest ({len(manifest_lines())} entries)")


QUORUM = 3


def read_beacon(round_: int) -> str:
    """The round's randomness: at least QUORUM of the relays answer, and every answer agrees."""
    answers: list[str] = []
    for _ in range(60):
        answers = [v for v in (r3.beacon(round_, relay) for relay in RELAYS) if v is not None]
        if len(answers) >= QUORUM:
            break
        time.sleep(10)
    if len(answers) < QUORUM or len(set(answers)) != 1:
        sys.exit(f"beacon round {round_}: {len(answers)} relays answered, values {set(answers)}")
    print(f"beacon round {round_}: {len(answers)} of {len(RELAYS)} relays agree")
    return answers[0]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="No tag, a stand-in beacon value; nothing is recorded")
    parser.add_argument("--verify", action="store_true", help="Check the run location against the manifest")
    parser.add_argument("--resume", action="store_true",
                        help="Finish a freeze whose tag exists but which stopped before recording (e.g. a relay)")
    args = parser.parse_args()
    text = PROTOCOL.read_text()
    if args.verify:
        verify(text)
        return
    m = re.search(r"^R = drand quicknet round `(\d+)`", text, re.M)
    if not m:
        sys.exit("the protocol must name the drand quicknet round")
    round_ = int(m.group(1))
    due = r3.GENESIS + (round_ - 1) * r3.PERIOD

    if args.dry_run:
        head, randomness = r3.run("git", "rev-parse", "HEAD"), "0" * 64
    elif args.resume:
        if "<!-- freeze record -->" not in text:
            sys.exit("the freeze record is already filled in")
        head = r3.run("git", "rev-parse", f"{TAG}^{{commit}}")
        if time.time() < due + 5:
            sys.exit(f"round {round_} is not published yet")
        randomness = read_beacon(round_)
        print(f"resuming {TAG} = {head}")
    else:
        if r3.run("git", "status", "--porcelain", "--untracked-files=no"):
            sys.exit("working tree not clean: commit first")
        if "Status: FROZEN" not in text or "<!-- freeze record -->" not in text:
            sys.exit("set `Status: FROZEN` in the protocol (with its placeholders) and commit before freezing")
        if any(r3.beacon(round_, relay) for relay in RELAYS) or time.time() >= due:
            sys.exit(f"round {round_} is already published: name a later round, commit, and freeze again")
        head = r3.run("git", "rev-parse", "HEAD")
        r3.run("git", "tag", TAG, head)  # fails if the tag exists: a freeze happens once
        print(f"tagged {TAG} = {head}; waiting for round {round_} (~{max(0, due - time.time()):.0f} s)")
        while time.time() < due + 5:
            time.sleep(5)
        randomness = read_beacon(round_)

    s1 = r3.sha(f"{head}:{randomness}")
    s2 = r3.sha(s1)
    (seed_a, log_a), (seed_b, log_b) = r3.generate(SETS[0], s1), r3.generate(SETS[1], s2)
    lines = manifest_lines()
    if args.dry_run:
        print(f"dry run: S1 {s1}, S2 {s2}; {len(lines)} manifest lines; nothing recorded")
        return
    MANIFEST.write_text("\n".join(lines) + "\n")
    digest = hashlib.sha256(MANIFEST.read_bytes()).hexdigest()

    fresh = ",".join(r3.ids(SETS[0]) + r3.ids(SETS[1]))
    commands = []
    for r in (1, 2, 3):
        common = (f"--systems {ARMS} --repeats 1 --first-repeat {r} --concurrency 16 --shuffle-seed {s1} --sealed "
                  f"{r3.CAPS}")
        commands.append(f"{ENV} uv run investigator eval --batch r4-fresh-{r} --scenarios {fresh} {common}")
        commands.append(f"{ENV} uv run investigator itbench run {' '.join(map(str, r3.ITB))} --batch r4-itb-{r} {common}")
    block = (
        f"Run at the commit that records this freeze (`git diff --stat {TAG} HEAD` lists only this protocol and the\n"
        "manifest), from a worktree whose `.env` holds only `LLM_BASE_URL` and `LLM_API_KEY`, after\n"
        "`uv run python scripts/freeze_r4.py --verify` passes there. After each batch,\n"
        "`uv run python scripts/outage.py <batch dir> --runs-dir runs/r4`. A void batch is renamed `<batch>-void` and\n"
        "re-run with the same line under `<batch>b` (then `c`, …); every void is kept and reported. The analysis takes,\n"
        "for each repeat, the last non-void batch of that repeat.\n\n"
        "```bash\n" + "\n".join(commands) + "\n```\n\nAnalysis (with `b`/`c` names substituted for any void batch):\n\n"
        "```bash\n"
        "uv run python scripts/analyze_final.py docs/eval/r4-fresh-{1,2,3} --round 4 --out docs/eval/r4-fresh-analysis.md\n"
        "uv run python scripts/analyze_final.py docs/itbench/r4-itb-{1,2,3} --round 4 --out docs/itbench/r4-itb-analysis.md\n"
        "uv run python scripts/analyze_final.py --round 4 --default-rule docs/eval/r4-fresh-analysis.json "
        "docs/itbench/r4-itb-analysis.json --out docs/eval/r4-default-rule.md\n```\n")
    record = (f"- Beacon: drand quicknet round `{round_}`, randomness `{randomness}` (at least {QUORUM} of {len(RELAYS)} relays answered, all agreeing)\n"
              f"- `{TAG}` = `{head}`\n- S1 = `{s1}` (also the shuffle seed)\n- S2 = `{s2}`\n"
              f"- {SETS[0]} generated with seed `{seed_a}`\n- {SETS[1]} generated with seed `{seed_b}`\n"
              f"- Answer-sheet and world manifest: `{digest}` ({len(lines)} entries)\n"
              f"- Generation attempts:\n" + "".join(f"  - {line}\n" for line in log_a + log_b))
    for old, new in (("<!-- freeze record -->", record), ("To be written at freeze.", block)):
        if old not in text:
            sys.exit(f"placeholder missing from the protocol: {old}")
        text = text.replace(old, new)
    PROTOCOL.write_text(text)
    print(f"frozen {head[:12]}; S1 {s1[:12]}; S2 {s2[:12]}; manifest {digest[:12]}")
    print("next: review the diff, commit the manifest and protocol, then launch")


if __name__ == "__main__":
    main()
