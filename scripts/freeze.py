"""Freeze the final evaluation (docs/EVAL_PROTOCOL.md §2.8-2.9).

    uv run python scripts/freeze.py --itbench 1,2,4,...

Steps, in order; it stops on the first failure:
    1. the working tree must be clean; tag HEAD `eval-final-code`
    2. generate the held-out worlds with seed = that commit's SHA, so nobody chooses the instances
    3. validate them (scripts/scenarios/validate.py)
    4. write data/ground_truth/MANIFEST.sha256 over every answer sheet the final batches grade: hx, sx and the
       selected ITBench answers and entity sets; the grader refuses a sheet whose hash differs
    5. fill the frozen SHA, manifest hash and launch commands into the protocol header
Then commit and tag `eval-final` by hand after reading the diff.
"""

import argparse
import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CAPS = "--rounds 3 --tool-calls 60 --tokens 4000000 --wall-seconds 3000 --web-searches 0"
ENV = ("LLM_THINKING=enabled LLM_REASONING_EFFORT=high FIRECRAWL_API_KEY= KB_DIR= "
       "LLM_CACHE_DIR=runs/llm-cache-final RUNS_DIR=runs/final")
ARMS = "multi-agent,single-agent,single-verified,hybrid"


def run(*cmd: str) -> str:
    out = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if out.returncode:
        sys.exit(f"failed: {' '.join(cmd)}\n{out.stdout}\n{out.stderr}")
    return out.stdout.strip()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--itbench", required=True, help="Comma-separated ITBench numbers kept by `itbench select`")
    args = parser.parse_args()
    itb = [int(n) for n in args.itbench.split(",")]
    if run("git", "status", "--porcelain", "--untracked-files=no"):
        sys.exit("working tree not clean: commit first")
    sha = run("git", "rev-parse", "HEAD")
    run("git", "tag", "-f", "eval-final-code", sha)
    print(run("uv", "run", "python", "scripts/scenarios/heldout.py", "--seed", sha).splitlines()[-1])
    print(run("uv", "run", "python", "scripts/scenarios/validate.py").splitlines()[-1])
    truth = ROOT / "data" / "ground_truth"
    sheets = sorted(truth.glob("hx-*.json")) + sorted(truth.glob("sx-*.json"))
    answers = ROOT / "data" / "itbench" / "answers"
    sheets += [answers / f"itb-{n:03d}.{ext}" for n in itb for ext in ("yaml", "entities.json")]
    lines = [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}" for p in sheets]
    manifest = truth / "MANIFEST.sha256"
    manifest.write_text("\n".join(lines) + "\n")
    digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
    hx = ",".join(f"hx-{i:02d}" for i in range(1, 31))
    sx = ",".join(f"sx-{i:02d}" for i in range(1, 15))
    commands = (f"Sample run (amendment A4):\n\n```bash\n"
                f"{ENV} uv run investigator eval --batch sample-hx --scenarios {hx} --systems {ARMS} "
                f"--repeats 2 --concurrency 16 {CAPS}\n"
                f"{ENV} uv run investigator itbench run {' '.join(map(str, itb))} --batch sample-itb --systems {ARMS} "
                f"--repeats 1 --concurrency 16 {CAPS}\n```\n\nFull run (as §2.5, later):\n\n```bash\n"
                f"{ENV} uv run investigator eval --batch final-hx --scenarios {hx} --systems {ARMS} "
                f"--repeats 5 --concurrency 16 {CAPS}\n"
                f"{ENV} uv run investigator itbench run {' '.join(map(str, itb))} --batch final-itb --systems {ARMS} "
                f"--repeats 3 --concurrency 16 {CAPS}\n"
                f"{ENV} uv run investigator eval --batch final-sx --scenarios {sx} --systems {ARMS} "
                f"--repeats 3 --concurrency 16 {CAPS}\n```")
    protocol = ROOT / "docs" / "EVAL_PROTOCOL.md"
    text = protocol.read_text()
    text = text.replace("`<tag eval-final, SHA to be filled before launch>`", f"`eval-final-code` = `{sha}` (held-out seed)")
    text = text.replace("Answer-sheet manifest hash: `<to be filled>`", f"Answer-sheet manifest hash: `{digest}`")
    if "## Launch commands" not in text:
        text += f"\n## Launch commands (frozen)\n\n{commands}\n"
    protocol.write_text(text)
    print(f"frozen code {sha[:12]}; {len(lines)} answer sheets; manifest {digest[:12]}")
    print("next: review the diff, commit the manifest and protocol, then `git tag eval-final`")


if __name__ == "__main__":
    main()
