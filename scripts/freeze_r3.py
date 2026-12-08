"""Freeze round 3 (docs/EVAL_PROTOCOL_R3.md §5).

    uv run python scripts/freeze_r3.py            # freeze: tag, wait for the beacon, generate, validate, record
    uv run python scripts/freeze_r3.py --dry-run  # everything except the tag, with a stand-in beacon value
    uv run python scripts/freeze_r3.py --verify   # before launch: regenerate the worlds from the recorded seeds and
                                                  # check every world and answer sheet against the manifest

Steps, in order; it stops on the first failure:
    1. the working tree is clean, the protocol says `Status: FROZEN` and names a drand quicknet round that has not
       been published yet; tag HEAD `eval-r3-code` (once: the tag must not exist)
    2. wait for that round; read its randomness from two independent drand relays, which must agree
    3. S1 = SHA-256("<tag SHA>:<randomness>") (first 40 hex), S2 = SHA-256(S1) (first 40 hex). Neither the author nor
       anyone else can know the worlds before the commit is tagged.
    4. generate hy-01..30 with S1 and hz-01..30 with S2 (scripts/scenarios/heldout.py, unchanged) and validate each
       set of 30. If a set fails validation, attempt k (k = 1..9) uses SHA-256("<seed>:<k>"); every attempt is logged
       in the protocol. Ten failures stop the freeze.
    5. write data/ground_truth/MANIFEST.sha256 over every answer sheet round 3 grades (hy, hz, hx and the 16 ITBench
       answers and entity sets) and over every world directory (a hash of all its files)
    6. fill the beacon value, seeds, attempts, manifest hash and launch commands into the protocol
Then review the diff and commit it; the launch commands are run unchanged.
"""

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "docs" / "EVAL_PROTOCOL_R3.md"
CHAIN = "52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971"  # drand quicknet
GENESIS, PERIOD = 1692803367, 3
RELAYS = ("https://api.drand.sh", "https://drand.cloudflare.com")
MORE_RELAYS = ("https://api2.drand.sh", "https://api3.drand.sh")  # amendment A1: used by --resume
ITB = [1, 2, 4, 5, 6, 7, 8, 9, 12, 13, 14, 15, 16, 21, 34, 80]
ARMS = "single-agent,single-verified,hybrid,multi-agent,fork,fork-checkpoint"
CAPS = "--rounds 3 --tool-calls 60 --tokens 4000000 --wall-seconds 3000 --web-searches 0"
# Non-empty values only: empty ones are ignored by the settings loader, so leaks are refused by --sealed instead.
ENV = ("LLM_MODEL=deepseek-v4-1-flash-261017 LLM_MODE=record LLM_THINKING=enabled LLM_REASONING_EFFORT=high "
       "WEB_SEARCHES_PER_RUN=0 AGENT_MAX_SECONDS=3000 LLM_CACHE_PER_RUN=true LLM_CACHE_DIR=runs/llm-cache-r3 RUNS_DIR=runs/r3")


def run(*cmd: str) -> str:
    out = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if out.returncode:
        sys.exit(f"failed: {' '.join(cmd)}\n{out.stdout[-4000:]}\n{out.stderr[-4000:]}")
    return out.stdout.strip()


def ids(prefix: str) -> list[str]:
    return [f"{prefix}-{i:02d}" for i in range(1, 31)]


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:40]


def beacon(round_: int, relay: str) -> str | None:
    try:
        request = urllib.request.Request(f"{relay}/{CHAIN}/public/{round_}", headers={"User-Agent": "freeze-r3"})
        with urllib.request.urlopen(request, timeout=15) as r:  # cloudflare refuses urllib's default agent
            data = json.load(r)
        return data["randomness"] if data.get("round") == round_ else None
    except Exception:
        return None


def tree_hash(path: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(path.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(path).as_posix().encode() + b"\0" + hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def generate(prefix: str, seed: str) -> tuple[str, list[str]]:
    """Generate and validate one set; returns the seed used and the attempt log."""
    log = []
    for k in range(10):
        attempt = seed if k == 0 else sha(f"{seed}:{k}")
        run("uv", "run", "python", "scripts/scenarios/heldout.py", "--seed", attempt, "--prefix", prefix)
        out = subprocess.run(["uv", "run", "python", "scripts/scenarios/validate.py", *ids(prefix)], cwd=ROOT,
                             capture_output=True, text=True)
        ok = out.returncode == 0
        fails = [line for line in out.stdout.splitlines() if line.startswith("FAIL")]
        log.append(f"{prefix} attempt {k}: seed {attempt}: {'VALID' if ok else f'{len(fails)} failure(s): ' + '; '.join(fails[:3])}")
        print(log[-1])
        if ok:
            return attempt, log
    sys.exit(f"{prefix}: ten validation failures; stop and amend the protocol")


def manifest_lines() -> list[str]:
    truth = ROOT / "data" / "ground_truth"
    sheets = [truth / f"{sid}.json" for p in ("hy", "hz", "hx") for sid in ids(p)]
    answers = ROOT / "data" / "itbench" / "answers"
    sheets += [answers / f"itb-{n:03d}.{ext}" for n in ITB for ext in ("yaml", "entities.json")]
    lines = [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}" for p in sheets]
    worlds = ROOT / "data" / "scenarios"
    return lines + [f"{tree_hash(worlds / sid)}  {sid}/" for p in ("hy", "hz", "hx") for sid in ids(p)]


def verify(text: str) -> None:
    """Regenerate hy and hz from the seeds the record says were used, then compare everything with the manifest."""
    for prefix in ("hy", "hz"):
        m = re.search(rf"^- {prefix} generated with seed `([0-9a-f]{{40}})`", text, re.M)
        if not m:
            sys.exit(f"no recorded seed for {prefix}: freeze first")
        run("uv", "run", "python", "scripts/scenarios/heldout.py", "--seed", m.group(1), "--prefix", prefix)
    hx = ROOT / "data" / "scenarios" / "hx-01"
    if not hx.exists():
        sys.exit("hx worlds missing: generate them with the round-1 seed (EVAL_PROTOCOL.md) or copy them in")
    manifest = (ROOT / "data" / "ground_truth" / "MANIFEST.sha256").read_text().splitlines()
    got = manifest_lines()
    bad = sorted(set(manifest) ^ set(got))
    if bad:
        sys.exit("manifest mismatch:\n  " + "\n  ".join(bad[:20]))
    print(f"worlds and answer sheets match the manifest ({len(got)} entries)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="No tag, a stand-in beacon value; nothing is recorded")
    parser.add_argument("--verify", action="store_true", help="Check the run location against the manifest")
    parser.add_argument("--resume", action="store_true",
                        help="Amendment A1: finish a freeze whose tag exists but whose beacon read failed")
    args = parser.parse_args()
    text = PROTOCOL.read_text()
    if args.verify:
        verify(text)
        return
    m = re.search(r"drand quicknet round `(\d+)`", text)
    if not m:
        sys.exit("the protocol must name the drand quicknet round")
    round_ = int(m.group(1))
    due = GENESIS + (round_ - 1) * PERIOD

    if args.dry_run:
        head, randomness = run("git", "rev-parse", "HEAD"), "0" * 64
    elif args.resume:
        head = run("git", "rev-parse", "eval-r3-code^{commit}")
        if "<!-- freeze record -->" not in text:
            sys.exit("the freeze record is already filled in")
        values = {beacon(round_, relay) for relay in RELAYS + MORE_RELAYS}
        if None in values or len(values) != 1:
            sys.exit(f"beacon round {round_}: relays disagree or are unreachable: {values}")
        randomness = values.pop()
        print(f"resuming eval-r3-code = {head}; round {round_} agreed by {len(RELAYS + MORE_RELAYS)} relays")
    else:
        if run("git", "status", "--porcelain", "--untracked-files=no"):
            sys.exit("working tree not clean: commit first")
        if "Status: FROZEN" not in text:
            sys.exit("set `Status: FROZEN` in the protocol and commit before freezing")
        if any(beacon(round_, relay) for relay in RELAYS) or time.time() >= due:
            sys.exit(f"round {round_} is already published: name a later round, commit, and freeze again")
        head = run("git", "rev-parse", "HEAD")
        run("git", "tag", "eval-r3-code", head)  # fails if the tag exists: a freeze happens once
        print(f"tagged eval-r3-code = {head}; waiting for round {round_} (~{max(0, due - time.time()):.0f} s)")
        while time.time() < due + 5:
            time.sleep(5)
        values = set()
        for _ in range(60):
            values = {beacon(round_, relay) for relay in RELAYS}
            if None not in values:
                break
            time.sleep(10)
        if None in values or len(values) != 1:
            sys.exit(f"beacon round {round_}: relays disagree or are unreachable: {values}")
        randomness = values.pop()

    s1, s2 = sha(f"{head}:{randomness}"), None
    s2 = sha(s1)
    seed_hy, log_hy = generate("hy", s1)
    seed_hz, log_hz = generate("hz", s2)

    lines = manifest_lines()
    if args.dry_run:
        print(f"dry run: S1 {s1}, S2 {s2}; {len(lines)} manifest lines; nothing recorded")
        return
    manifest = ROOT / "data" / "ground_truth" / "MANIFEST.sha256"
    manifest.write_text("\n".join(lines) + "\n")
    digest = hashlib.sha256(manifest.read_bytes()).hexdigest()

    fresh = ",".join(ids("hy") + ids("hz"))
    commands = []
    for r in (1, 2, 3):  # repeats outermost across the sets too; one batch per repeat, so a void repeat re-runs alone
        common = f"--systems {ARMS} --repeats 1 --first-repeat {r} --concurrency 16 --shuffle-seed {s1} --sealed {CAPS}"
        commands.append(f"{ENV} uv run investigator eval --batch r3-fresh-{r} --scenarios {fresh} {common}")
        commands.append(f"{ENV} uv run investigator itbench run {' '.join(map(str, ITB))} --batch r3-itb-{r} {common}")
    hx_common = f"--systems {ARMS} --repeats 1 --first-repeat 1 --concurrency 16 --shuffle-seed {s1} --sealed {CAPS}"
    commands.append(f"{ENV} uv run investigator eval --batch r3-hx-1 --scenarios {','.join(ids('hx'))} {hx_common}")
    block = (
        "Run at the commit that records this freeze (`git diff --stat eval-r3-code HEAD` lists only this protocol, the\n"
        "manifest and scripts/freeze_r3.py, amendment A1), from a worktree whose `.env` holds only `LLM_BASE_URL` and `LLM_API_KEY`, after\n"
        "`uv run python scripts/freeze_r3.py --verify` passes there. After each batch,\n"
        "`uv run python scripts/outage.py <batch dir>`. A void batch is renamed `<batch>-void` and re-run with the same\n"
        "line under the batch name `<batch>b` (a second void: `<batch>c`, and so on; every void is kept and reported).\n"
        "The analysis takes, for each repeat, the last non-void batch of that repeat.\n\n"
        "```bash\n" + "\n".join(commands) + "\n```\n\nAnalysis (with `b`/`c` names substituted for any void batch):\n\n```bash\n"
        "uv run python scripts/analyze_final.py docs/eval/r3-fresh-{1,2,3} --round 3 --out docs/eval/r3-fresh-analysis.md\n"
        "uv run python scripts/analyze_final.py docs/itbench/r3-itb-{1,2,3} --round 3 --out docs/itbench/r3-itb-analysis.md\n"
        "uv run python scripts/analyze_final.py docs/eval/r3-hx-1 --round 3 --out docs/eval/r3-hx-analysis.md\n"
        "uv run python scripts/analyze_final.py --default-rule docs/eval/r3-fresh-analysis.json "
        "docs/itbench/r3-itb-analysis.json\n```\n")
    record = (f"- Beacon: drand quicknet round `{round_}`, randomness `{randomness}`\n"
              f"- `eval-r3-code` = `{head}`\n- S1 = `{s1}` (also the shuffle seed)\n- S2 = `{s2}`\n"
              f"- hy generated with seed `{seed_hy}`\n- hz generated with seed `{seed_hz}`\n"
              f"- Answer-sheet and world manifest: `{digest}` ({len(lines)} entries)\n"
              f"- Generation attempts:\n" + "".join(f"  - {line}\n" for line in log_hy + log_hz))
    for old, new in (("<!-- freeze record -->", record), ("To be written at freeze.", block)):
        if old not in text:
            sys.exit(f"placeholder missing from the protocol: {old}")
        text = text.replace(old, new)
    PROTOCOL.write_text(text)
    print(f"frozen {head[:12]}; S1 {s1[:12]}; S2 {s2[:12]}; manifest {digest[:12]}")
    print("next: review the diff, commit the manifest and protocol, then launch")


if __name__ == "__main__":
    main()
