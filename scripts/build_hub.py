"""Fill the app page's doc tabs (architecture, results, dataset and tests, run it) next to the live console.

    uv run --with markdown python scripts/build_hub.py

Tabs render the committed docs, the evaluation charts (data embedded, computed from the grade files), the dataset
and the test inventory, so the page cannot drift from the repo. Rebuild after changing any doc.
"""

import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from html import escape
from pathlib import Path

import markdown
from hub_diagrams import DOC_DIAGRAMS

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
STATIC = ROOT / "src" / "incident_investigator" / "interface" / "console" / "static"
sys.path.insert(0, str(ROOT / "src"))


def md(path: Path) -> str:
    html = markdown.markdown(path.read_text(), extensions=["tables", "fenced_code", "sane_lists"])
    # Mermaid blocks are swapped for the matching inline SVG, so the page needs no diagram library.
    svgs = iter(DOC_DIAGRAMS.get(path.name, []))
    html = re.sub(r'<pre><code class="language-mermaid">.*?</code></pre>', lambda m: next(svgs, ""), html, flags=re.S)
    # Links between docs point at the matching tab.
    for name, tab in TAB_OF_DOC.items():
        html = re.sub(rf'href="(\./|docs/)?{re.escape(name)}(#[^"]*)?"', f'href="#{tab}"', html)
    return html


TAB_OF_DOC = {"EVAL_RESULTS.md": "evaluation", "EVAL_PROTOCOL.md": "protocol", "FINAL_REVIEW.md": "protocol",
              "ITBENCH.md": "itbench", "DECISIONS.md": "decisions",
              "ARCHITECTURE.md": "architecture", "RCA.md": "protocol"}

FLOW = """<figure class="diagram"><svg viewBox="0 0 1000 470" role="img"
  aria-label="One investigation: the orchestrator sends two specialists to query data sources; only cited evidence enters the
  ledger; the reasoning agent ranks causes; the verifier either approves, which goes to the reporter, or sends one question back
  for another round.">
  <defs><marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
    <path d="M0 0L10 5L0 10z" fill="currentColor"/></marker>
    <marker id="arv" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
    <path d="M0 0L10 5L0 10z" fill="var(--violet)"/></marker></defs>
  <g fill="none" stroke="currentColor" stroke-width="1.5">
    <rect x="20" y="180" width="120" height="56" rx="8"/><rect x="200" y="180" width="140" height="56" rx="8"/>
    <rect x="400" y="80" width="150" height="56" rx="8"/><rect x="400" y="280" width="150" height="56" rx="8"/>
    <rect x="620" y="60" width="160" height="340" rx="10" stroke-dasharray="5 4"/>
    <rect x="400" y="180" width="150" height="56" rx="8"/>
    <rect x="840" y="80" width="140" height="56" rx="8"/><rect x="840" y="180" width="140" height="56" rx="8" stroke="var(--violet)" stroke-width="2.5"/>
    <rect x="840" y="300" width="140" height="56" rx="8"/>
  </g>
  <g font-size="14" fill="currentColor" text-anchor="middle" font-family="var(--sans)">
    <text x="80" y="204">Incident</text><text x="80" y="222" font-size="11" opacity=".7">an alert fires</text>
    <text x="270" y="204">Orchestrator</text><text x="270" y="222" font-size="11" opacity=".7">plans each round</text>
    <text x="475" y="104">Observability</text><text x="475" y="122" font-size="11" opacity=".7">metrics, logs, traces</text>
    <text x="475" y="304">Dependency</text><text x="475" y="322" font-size="11" opacity=".7">deploys, flags, Kubernetes</text>
    <text x="475" y="204">Evidence gate</text><text x="475" y="222" font-size="11" opacity=".7">only cited facts get in</text>
    <text x="700" y="86">Data sources</text>
    <text x="700" y="120" font-size="12" opacity=".8">Prometheus</text><text x="700" y="156" font-size="12" opacity=".8">Loki</text>
    <text x="700" y="192" font-size="12" opacity=".8">Traces</text><text x="700" y="228" font-size="12" opacity=".8">GitHub deploys</text>
    <text x="700" y="264" font-size="12" opacity=".8">Feature flags</text><text x="700" y="300" font-size="12" opacity=".8">Kubernetes</text>
    <text x="700" y="336" font-size="12" opacity=".8">Knowledge base</text>
    <text x="700" y="384" font-size="11" opacity=".7">capped, retried, may fail</text>
    <text x="910" y="104">Reasoning</text><text x="910" y="122" font-size="11" opacity=".7">ranks causes</text>
    <text x="910" y="204">Critic</text><text x="910" y="222" font-size="11" opacity=".7">checks the leader</text>
    <text x="910" y="324">Reporter</text><text x="910" y="342" font-size="11" opacity=".7">report and Slack</text>
  </g>
  <g fill="none" stroke="currentColor" stroke-width="1.5" marker-end="url(#ar)">
    <path d="M140 208H196"/><path d="M340 196L396 116"/><path d="M340 220L396 300"/>
    <path d="M550 104H616"/><path d="M550 312H616"/>
    <path d="M475 136V176"/><path d="M475 280V240"/>
    <path d="M550 196H585V32H910V76"/><path d="M910 136V176"/><path d="M910 236V296"/>
  </g>
  <path d="M840 220H815V432H270V242" fill="none" stroke="var(--violet)" stroke-width="2" stroke-dasharray="6 4" marker-end="url(#arv)"/>
  <g font-size="11" fill="currentColor" font-family="var(--sans)" opacity=".85">
    <text x="146" y="200">alert</text><text x="330" y="150">ask</text><text x="330" y="276">ask</text>
    <text x="555" y="122">query</text><text x="555" y="330">query</text>
    <text x="482" y="160">facts</text><text x="482" y="264">facts</text>
    <text x="700" y="24" text-anchor="middle">labelled evidence</text>
    <text x="918" y="162">ranking</text><text x="918" y="276">approve</text>
  </g>
  <text x="540" y="456" text-anchor="middle" font-size="12" fill="var(--violet)" font-family="var(--sans)">challenge: one targeted question, next round</text>
</svg><figcaption>Dashed purple: the critic sends one question back for another round.</figcaption></figure>"""

SETUPS = """<figure class="diagram"><svg viewBox="0 0 1000 250" role="img"
  aria-label="The four setups side by side: they share tools, gate and budgets, and differ in who works and who checks.">
  <defs><marker id="a2" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0 0L10 5L0 10z" fill="currentColor"/></marker></defs>
  <g font-family="var(--sans)" fill="currentColor" text-anchor="middle">
    <text x="125" y="24" font-size="15" font-weight="600">Single agent</text><text x="375" y="24" font-size="15" font-weight="600">Single + critic</text>
    <text x="625" y="24" font-size="15" font-weight="600">Hybrid</text><text x="875" y="24" font-size="15" font-weight="600">Multi-agent team</text>
  </g>
  <g fill="none" stroke="currentColor" stroke-width="1.5">
    <rect x="70" y="80" width="110" height="40" rx="7"/>
    <rect x="320" y="60" width="110" height="40" rx="7"/><rect x="320" y="150" width="110" height="40" rx="7" stroke="var(--violet)" stroke-width="2.5"/>
    <rect x="570" y="50" width="110" height="40" rx="7"/><rect x="520" y="130" width="90" height="34" rx="6"/><rect x="640" y="130" width="90" height="34" rx="6"/>
    <rect x="570" y="196" width="110" height="40" rx="7" stroke="var(--violet)" stroke-width="2.5"/>
    <rect x="830" y="40" width="90" height="30" rx="6"/><rect x="752" y="96" width="78" height="30" rx="6"/><rect x="836" y="96" width="78" height="30" rx="6"/>
    <rect x="920" y="96" width="78" height="30" rx="6"/><rect x="790" y="150" width="80" height="30" rx="6"/>
    <rect x="880" y="150" width="80" height="30" rx="6" stroke="var(--violet)" stroke-width="2.5"/><rect x="835" y="204" width="80" height="30" rx="6"/>
  </g>
  <g font-family="var(--sans)" font-size="12" fill="currentColor" text-anchor="middle">
    <text x="125" y="104">Investigator</text><text x="125" y="150" font-size="11" opacity=".7">holds everything,</text><text x="125" y="165" font-size="11" opacity=".7">decides alone</text>
    <text x="375" y="84">Investigator</text><text x="375" y="174">Critic</text>
    <text x="625" y="74">Lead</text><text x="565" y="151" font-size="11">Helper</text><text x="685" y="151" font-size="11">Helper</text><text x="625" y="220">Critic</text>
    <text x="875" y="60" font-size="11">Orchestrator</text><text x="791" y="115" font-size="10">Observability</text><text x="875" y="115" font-size="10">Dependency</text>
    <text x="959" y="115" font-size="10">Reconciler</text><text x="830" y="169" font-size="10">Reasoning</text><text x="920" y="169" font-size="10">Critic</text><text x="875" y="223" font-size="10">Reporter</text>
  </g>
  <g fill="none" stroke="currentColor" stroke-width="1.2" marker-end="url(#a2)">
    <path d="M375 100V146"/><path d="M600 90L570 126"/><path d="M650 90L680 126"/><path d="M625 90V192"/>
    <path d="M860 70L795 92"/><path d="M875 70V92"/><path d="M890 70L955 92"/><path d="M830 126L830 146"/><path d="M870 165H876"/><path d="M915 180L885 200"/>
  </g>
  <g font-family="var(--sans)" font-size="10" fill="currentColor" opacity=".75">
    <text x="382" y="128">must agree</text><text x="535" y="112">scoped question</text><text x="630" y="185">must agree</text>
  </g>
</svg><figcaption>Purple: the same critic agent in three setups.</figcaption></figure>"""


def results_section() -> tuple[str, str, str]:
    from incident_investigator.interface.console.app import summarise_results

    page = (STATIC / "results.html").read_text()
    style = re.search(r"<style>(.*?)</style>", page, re.S).group(1)
    main = re.search(r'<main class="page">(.*?)</main>', page, re.S).group(1)
    script = re.search(r'<script type="module">(.*?)</script>', page, re.S).group(1)
    data = summarise_results(DOCS / "eval" / "sample-hx", DOCS / "itbench" / "sample-itb")
    return style, main, f"window.RESULTS = {json.dumps(data)};\n{script}"


def dataset_facts() -> dict:
    """What the dataset and tests are, read from data/ and tests/ (shared by the page and docs/DATASET.md)."""
    rows = []
    for d in sorted((ROOT / "data" / "scenarios").glob("*")):
        if not d.name.startswith(("sc-", "dev-")):
            continue
        inc = json.loads((d / "incident.json").read_text())
        truth = json.loads((ROOT / "data" / "ground_truth" / f"{d.name}.json").read_text())
        answer = (f"{truth['root_cause']['category'].replace('_', ' ')} in {truth['root_cause']['service']}"
                  if truth.get("root_cause") else truth["verdict"].replace("_", " "))
        rows.append((d.name, inc["title"], answer))
    sys.path.insert(0, str(ROOT / "scripts" / "scenarios"))
    import heldout

    matrix = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in heldout.CONCLUSIVE.items())
    selection = (DOCS / "itbench" / "selection.md").read_text() if (DOCS / "itbench" / "selection.md").exists() else ""
    tests = subprocess.run(["uv", "run", "pytest", "--collect-only", "-q", "-p", "no:logging"], cwd=ROOT,
                           capture_output=True, text=True).stdout.splitlines()
    by_file: dict[str, int] = {}
    for line in tests:
        if "::" in line:
            by_file[line.split("::")[0]] = by_file.get(line.split("::")[0], 0) + 1
    return {"rows": rows, "matrix": matrix, "selection": selection, "tests": by_file}


def dataset_section(f: dict) -> str:
    rows = "".join(f"<tr><td>{n}</td><td>{escape(t)}</td><td>{escape(a)}</td></tr>" for n, t, a in f["rows"])
    test_rows = "".join(f"<tr><td><code>{escape(n)}</code></td><td>{c}</td></tr>" for n, c in sorted(f["tests"].items()))
    return f"""<h2>Dataset</h2>
<ul><li><b>17 selected incidents</b> used while building, each with a trap: decoys, misleading tickets, failing tools</li>
<li><b>30 held-out incidents</b> generated after the code froze: 40-60 services, 20k+ log lines, noise and red herrings</li>
<li><b>11 real outages</b> from ITBench-Lite</li><li>Answer keys are read only by the grader; a test enforces it</li></ul>
<details class="more"><summary>The 17 selected incidents and their answers</summary>
<table><tr><th>Id</th><th>What on-call sees</th><th>Answer</th></tr>{rows}</table></details>
<details class="more"><summary>The held-out fault mix</summary><p>{escape(f["matrix"])}, plus 4 "nothing is broken" and 3
"data can't tell".</p></details>
<details class="more"><summary>How the real outages were chosen</summary>{markdown.markdown(f["selection"])}</details>
<h2>Tests</h2>
<ul><li>{sum(f["tests"].values())} tests, offline, no API key: <code>uv run pytest -q</code></li></ul>
<details class="more"><summary>Tests per file</summary><table><tr><th>File</th><th>Tests</th></tr>{test_rows}</table></details>"""


def dataset_doc(f: dict) -> str:
    """docs/DATASET.md: the dataset and tests, as a file with the same content as the page's tab."""
    rows = "\n".join(f"| `{n}` | {t} | {a} |" for n, t, a in f["rows"])
    tests = "\n".join(f"| `{n}` | {c} |" for n, c in sorted(f["tests"].items()))
    return f"""# Dataset and tests

Generated by `scripts/build_hub.py` from `data/` and `tests/`; do not edit by hand.

## Dataset

| Set | Where | Answers |
|---|---|---|
| 17 selected incidents (14 scored, 3 for development), each with a trap: decoys, misleading tickets, failing tools | `data/scenarios/sc-*`, `dev-*` | `data/ground_truth/` |
| 30 held-out incidents, generated after the code froze: 40-60 services, 20k+ log lines, noise and red herrings | `data/scenarios/hx-*` (`scripts/scenarios/heldout.py`, seeded by the `eval-final-code` tag) | `data/ground_truth/hx-*`, hash-locked in `MANIFEST.sha256` |
| 14 scale incidents | `data/scenarios/sx-*` (`scripts/scenarios/scale.py`) | `data/ground_truth/sx-*` |
| Real outages from ITBench-Lite | `data/itbench/` | `data/itbench/answers/` |

Answer keys are read only by the grader (`evaluation/grader.py`); a test fails if any prompt names a scenario.
The held-out and scale worlds are generated files: they ship in the folder, and the generators rebuild them
byte for byte (`MANIFEST.sha256` checks the answers).

### The 17 selected incidents

| Id | What on-call sees | Answer |
|---|---|---|
{rows}

### Held-out fault mix

{f["matrix"]}, plus 4 "nothing is broken" and 3 "data can't tell".

### {f["selection"].lstrip("# ")}

## Tests

{sum(f["tests"].values())} tests, offline, no API key: `uv run pytest -q`.

| File | Tests |
|---|---|
{tests}
"""


DIAGRAMS = DOCS / "diagrams"
# The page's tokens, resolved for standalone files.
TOKENS = {"var(--violet)": "#5D4BC9", "var(--sans)": "system-ui, -apple-system, 'Segoe UI', sans-serif"}


def write_diagrams() -> list[Path]:
    """Every diagram on the page, also as a standalone SVG file in docs/diagrams/."""
    named = {"investigation-flow": FLOW, "four-setups": SETUPS} | dict(zip(
        ("system", "phases", "round-sequence", "hybrid", "scale-out"), DOC_DIAGRAMS["ARCHITECTURE.md"]))
    DIAGRAMS.mkdir(exist_ok=True)
    out = []
    for name, figure in named.items():
        attrs, body = re.search(r"<svg (.*?)>(.*)</svg>", figure, re.S).groups()
        caption = re.search(r"<figcaption>(.*?)</figcaption>", figure, re.S).group(1)
        for token, value in TOKENS.items():
            body = body.replace(token, value)
        path = DIAGRAMS / f"{name}.svg"
        path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" {attrs} style="color:#1d1d1f">\n<title>{caption}</title>'
                        f'<rect width="100%" height="100%" fill="#ffffff"/>{body}</svg>\n')
        out.append(path)
    return out


APP = STATIC / "app.html"


def folded(title: str, bullets: list[str], full: str) -> str:
    """A tab: a heading, a few short bullets, and the full document folded away."""
    items = "".join(f"<li>{b}</li>" for b in bullets)
    return f'<h2>{title}</h2><ul>{items}</ul><details class="more"><summary>Full document</summary>{full}</details>'


def inject(page: str, marker: str, content: str) -> str:
    """Replace what sits between <!-- hub:MARKER:start --> and <!-- hub:MARKER:end --> in the app page."""
    a, b = f"<!-- hub:{marker}:start -->", f"<!-- hub:{marker}:end -->"
    i, j = page.index(a) + len(a), page.index(b)
    return page[:i] + content + page[j:]


def build() -> Path:
    facts = dataset_facts()
    (DOCS / "DATASET.md").write_text(dataset_doc(facts))
    write_diagrams()
    style, results_main, results_script = results_section()
    # The results page's own ids would clash with the tab ids inside one page.
    results_main = results_main.replace('id="results"', 'id="results-h"').replace('aria-labelledby="results"', 'aria-labelledby="results-h"')
    def fold(title: str, html: str) -> str:
        return f'<details class="more"><summary>{title}</summary>{html}</details>'

    def brief(title: str, bullets: list[str], full: str) -> str:
        """A folded document: a few bullets first, the full text folded once more inside."""
        items = "".join(f"<li>{b}</li>" for b in bullets)
        return (f'<details class="more"><summary>{title}</summary><ul>{items}</ul>'
                f'<details class="more"><summary>Full text</summary>{full}</details></details>')

    # A few tabs; everything else is folded inside them.
    tabs = [
        ("architecture", "Architecture", f"""<h2>How one investigation runs</h2>
<ul><li>Specialists query data sources in parallel</li><li>Only facts citing real data pass the gate</li>
<li>Causes are ranked by computed probability</li><li>The critic approves, or asks for one more test</li></ul>
<div class="diagram-wrap">{FLOW}</div>
<h2>The four setups</h2>
<ul><li>Same tools, gate and budget; only who digs and who checks changes</li></ul>
<div class="diagram-wrap">{SETUPS}</div>
{fold("Full architecture", md(DOCS / "ARCHITECTURE.md"))}
{fold("Design decisions", md(DOCS / "DECISIONS.md"))}"""),
        ("results", "Results", f"""<div class="results-embed">{results_main}</div>
{brief("Full evaluation", [
    "240 runs: 30 held-out incidents × 4 setups × 2 tries",
    "No setup beat the single agent by the pre-registered 15-point margin",
    "The team cost 2.7× the model calls; earlier rounds kept as history"], md(DOCS / "EVAL_RESULTS.md"))}
{brief("Pre-registered protocol and AI review", [
    "Rules, metrics and thresholds fixed before the run; answer files hash-locked",
    "Held-out incidents generated from the frozen code's commit",
    "Designed and reviewed by a second AI model (Claude Fable) run as a sub-agent, not by a person",
    "Its review: run executed as frozen; analysis reproduces exactly",
    "Its corrections applied: grounding 0.9997, cost split by token type, strict ITBench counts"],
    md(DOCS / "EVAL_PROTOCOL.md") + "<hr>" + md(DOCS / "FINAL_REVIEW.md"))}
{fold("Real telemetry (ITBench-Lite)", md(DOCS / "ITBENCH.md"))}"""),
        ("dataset", "Dataset and tests", dataset_section(facts)),
        ("run", "Run it", """<h2>Run it</h2>
<ol><li>Install <a href="https://docs.astral.sh/uv/getting-started/installation/">uv</a></li>
<li>Optional: put an LLM API key in <code>.env</code> (made for you on first run)</li>
<li><code>uv run investigator up</code></li></ol>
<ul><li>With a key: run live investigations</li><li>Without one: everything else, plus recorded replays</li>
<li>Tests: <code>uv run pytest -q</code> (offline)</li></ul>"""),
    ]
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    nav = "".join(f'<a href="#{k}" data-view="{k}">{escape(t)}</a>' for k, t, _ in tabs)
    panes = "".join(f'<section class="view pane" id="{k}" hidden>{body}</section>' for k, _, body in tabs)
    panes += f'<p class="stamp pane">Doc tabs built {datetime.now(UTC):%Y-%m-%d %H:%M} UTC from commit {commit}.</p>'
    scripts = (f"<style>{style}</style>"
               f'<script type="module">{results_script}</script>')
    page = APP.read_text()
    page = inject(page, "nav", nav)
    page = inject(page, "panes", panes)
    page = inject(page, "scripts", scripts)
    APP.write_text(page)
    old = DOCS / "index.html"
    if old.exists():
        old.unlink()  # retired: the app page now holds the docs
    return APP


if __name__ == "__main__":
    out = build()
    print(f"wrote {out.relative_to(ROOT)} ({out.stat().st_size // 1024} KB)")
