"""Inline SVG versions of the diagrams in docs/ARCHITECTURE.md, in the order they appear there.

The markdown keeps its mermaid source (it renders on code hosts); the app page shows these instead, so it needs no
diagram library and matches the app's own style.
"""


def _marker(mid: str, colour: str = "currentColor") -> str:
    return (f'<marker id="{mid}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
            f'orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="{colour}"/></marker>')


def _figure(view: str, label: str, body: str, caption: str) -> str:
    return (f'<div class="diagram-wrap"><figure class="diagram"><svg viewBox="{view}" role="img" aria-label="{label}">'
            f"{body}</svg><figcaption>{caption}</figcaption></figure></div>")


SYSTEM = _figure("0 0 1000 420", "The system: the control loop drives seven A2A agents; agents reach data and state only "
                 "through tools; the reporter posts to Slack; the grader reads only the final report and run log.", f"""
  <defs>{_marker("s1")}</defs>
  <g fill="none" stroke="currentColor" stroke-width="1.5">
    <rect x="20" y="196" width="120" height="60" rx="8"/><rect x="180" y="176" width="150" height="100" rx="8"/>
    <rect x="400" y="30" width="180" height="375" rx="10" stroke-dasharray="5 4"/>
    <rect x="415" y="66" width="150" height="36" rx="6"/><rect x="415" y="114" width="150" height="36" rx="6"/>
    <rect x="415" y="162" width="150" height="36" rx="6"/><rect x="415" y="210" width="150" height="36" rx="6"/>
    <rect x="415" y="258" width="150" height="36" rx="6"/>
    <rect x="415" y="306" width="150" height="36" rx="6" stroke="var(--violet)" stroke-width="2.5"/>
    <rect x="415" y="354" width="150" height="36" rx="6"/>
    <rect x="640" y="30" width="210" height="190" rx="10" stroke-dasharray="5 4"/>
    <rect x="640" y="250" width="210" height="86" rx="8"/><rect x="640" y="362" width="210" height="40" rx="8"/>
    <rect x="875" y="150" width="115" height="250" rx="10" stroke-dasharray="5 4"/>
    <rect x="887" y="196" width="91" height="50" rx="6"/><rect x="887" y="290" width="91" height="70" rx="6"/>
  </g>
  <g font-family="var(--sans)" fill="currentColor" text-anchor="middle" font-size="14">
    <text x="80" y="221">Incident</text><text x="80" y="239" font-size="11" opacity=".7">alerts, signature</text>
    <text x="255" y="206">Control loop</text>
    <text x="255" y="226" font-size="11" opacity=".7">phases · task graph</text>
    <text x="255" y="242" font-size="11" opacity=".7">budgets · stop rules</text>
    <text x="255" y="258" font-size="11" opacity=".7">recovery</text>
    <text x="490" y="52" font-size="12" font-weight="600">Agents · A2A servers</text>
    <g font-size="13"><text x="490" y="89">Orchestrator</text><text x="490" y="137">Observability</text>
    <text x="490" y="185">Dependency</text><text x="490" y="233">Reconciler</text><text x="490" y="281">Reasoning</text>
    <text x="490" y="329">Critic</text><text x="490" y="377">Reporter</text></g>
    <text x="745" y="52" font-size="12" font-weight="600">Data sources</text>
    <g font-size="12" opacity=".85"><text x="745" y="84">Metrics · logs · traces</text>
    <text x="745" y="112">Deploys · config · flags</text><text x="745" y="140">Tickets · past incidents</text>
    <text x="745" y="168">Web search (Firecrawl, gated)</text></g>
    <text x="745" y="200" font-size="11" opacity=".7">retried · capped · may fail</text>
    <text x="745" y="276">Investigation state</text>
    <text x="745" y="296" font-size="11" opacity=".7">evidence · facts · assumptions</text>
    <text x="745" y="312" font-size="11" opacity=".7">hypotheses · tasks</text>
    <text x="745" y="387">Slack</text>
    <text x="932" y="170" font-size="12" font-weight="600">Evaluation</text>
    <text x="932" y="184" font-size="10" opacity=".7">walled off</text>
    <text x="932" y="217" font-size="12">Ground</text><text x="932" y="233" font-size="12">truth</text>
    <text x="932" y="316" font-size="13">Grader</text>
    <text x="932" y="334" font-size="10" opacity=".7">reads report</text><text x="932" y="348" font-size="10" opacity=".7">+ run log</text>
  </g>
  <g fill="none" stroke="currentColor" stroke-width="1.5" marker-end="url(#s1)">
    <path d="M140 226H176"/><path d="M255 176V84H411" marker-start="url(#s1)"/><path d="M330 240H396"/>
    <path d="M580 150H636"/><path d="M580 293H636"/><path d="M565 382H636"/>
    <path d="M932 246V286"/><path d="M887 310H854"/>
  </g>
  <g font-family="var(--sans)" font-size="10" fill="currentColor" opacity=".8" text-anchor="middle">
    <text x="330" y="76">plan each round</text><text x="363" y="232">intents</text>
    <text x="608" y="142">tool calls</text><text x="608" y="285">writes</text><text x="608" y="374">report</text>
  </g>""", "Agents never touch data or state directly: every read is a tool call and every write passes the evidence "
         "gate. The grader sees only the final report and run log.")

ROUND = _figure("0 0 1000 290", "The phases of an investigation: triage, plan, dispatch specialists in parallel, "
                "reconcile conflicts, reason, critique; a challenge goes back to planning, approval goes to the report.", f"""
  <defs>{_marker("r1")}{_marker("r2", "var(--violet)")}</defs>
  <g fill="none" stroke="currentColor" stroke-width="1.5">
    <rect x="20" y="130" width="100" height="46" rx="8"/><rect x="135" y="30" width="100" height="46" rx="8"/>
    <rect x="250" y="130" width="100" height="46" rx="8"/><rect x="390" y="130" width="100" height="46" rx="8"/>
    <rect x="490" y="30" width="100" height="46" rx="8"/><rect x="590" y="130" width="100" height="46" rx="8"/>
    <rect x="730" y="130" width="100" height="46" rx="8" stroke="var(--violet)" stroke-width="2.5"/>
    <rect x="880" y="130" width="100" height="46" rx="8"/>
  </g>
  <g font-family="var(--sans)" fill="currentColor" text-anchor="middle" font-size="13">
    <text x="70" y="150">Triage</text><text x="70" y="166" font-size="10" opacity=".7">read the alert</text>
    <text x="185" y="50">Hypothesize</text><text x="185" y="66" font-size="10" opacity=".7">first guesses</text>
    <text x="300" y="150">Plan</text><text x="300" y="166" font-size="10" opacity=".7">orchestrator</text>
    <text x="440" y="150">Dispatch</text><text x="440" y="166" font-size="10" opacity=".7">specialists, parallel</text>
    <text x="540" y="50">Reconcile</text><text x="540" y="66" font-size="10" opacity=".7">explain conflicts</text>
    <text x="640" y="150">Reason</text><text x="640" y="166" font-size="10" opacity=".7">rank causes</text>
    <text x="780" y="150">Critique</text><text x="780" y="166" font-size="10" opacity=".7">critic checks</text>
    <text x="930" y="150">Report</text><text x="930" y="166" font-size="10" opacity=".7">reporter, Slack</text>
  </g>
  <g fill="none" stroke="currentColor" stroke-width="1.5" marker-end="url(#r1)">
    <path d="M70 130V53H131"/><path d="M235 53H300V126"/><path d="M120 153H246"/><path d="M350 153H386"/>
    <path d="M490 153H586"/><path d="M440 130V53H486"/><path d="M590 53H640V126"/><path d="M690 153H726"/>
    <path d="M830 153H876"/>
  </g>
  <path d="M780 176V250H300V180" fill="none" stroke="var(--violet)" stroke-width="2" stroke-dasharray="6 4" marker-end="url(#r2)"/>
  <g font-family="var(--sans)" font-size="10" fill="currentColor" opacity=".8">
    <text x="76" y="100">error signature</text><text x="183" y="146" text-anchor="middle">symptom only</text>
    <text x="446" y="100">conflicts open</text><text x="538" y="146" text-anchor="middle">no conflicts</text>
    <g text-anchor="middle"><text x="855" y="196">approve</text><text x="855" y="209">no incident</text>
    <text x="855" y="222">cap: inconclusive</text></g>
  </g>
  <text x="540" y="270" text-anchor="middle" font-size="12" fill="var(--violet)" font-family="var(--sans)">challenge: one targeted question, next round</text>
""", "Purple: a critic challenge sends the investigation back to planning with one targeted question.")


def _lane(x: int, name: str, critic: bool = False) -> str:
    stroke = 'stroke="var(--violet)" stroke-width="2.5"' if critic else 'stroke="currentColor"'
    return (f'<rect x="{x - 60}" y="14" width="120" height="34" rx="6" fill="none" {stroke}/>'
            f'<text x="{x}" y="36" text-anchor="middle" font-size="12">{name}</text>'
            f'<path d="M{x} 48V470" stroke="currentColor" stroke-dasharray="3 4" opacity=".35"/>')


def _msg(y: int, a: int, b: int, label: str, back: bool = False, colour: str = "currentColor", mid: str = "q1") -> str:
    dash = ' stroke-dasharray="5 4"' if back else ""
    end = b + (4 if b < a else -4)
    return (f'<path d="M{a} {y}H{end}" stroke="{colour}" stroke-width="1.4"{dash} marker-end="url(#{mid})"/>'
            f'<text x="84" y="{y - 6}" font-size="10.5" fill="{colour}" opacity=".9">{label}</text>')


_L = (75, 215, 355, 495, 635, 775, 915)
ROUND_SEQUENCE = _figure("0 0 1000 480", "One round as messages: the control loop asks the orchestrator for a plan, "
                         "dispatches observability and dependency in parallel, the reconciler if conflicts are open, "
                         "then reasoning, then the critic.", f"""
  <defs>{_marker("q1")}{_marker("q2", "var(--violet)")}</defs>
  <g font-family="var(--sans)" fill="currentColor">
    {_lane(_L[0], "Control loop")}{_lane(_L[1], "Orchestrator")}{_lane(_L[2], "Observability")}
    {_lane(_L[3], "Dependency")}{_lane(_L[4], "Reconciler")}{_lane(_L[5], "Reasoning")}{_lane(_L[6], "Critic", True)}
    <rect x="20" y="126" width="530" height="130" rx="6" fill="none" stroke="currentColor" opacity=".5"/>
    <text x="544" y="141" text-anchor="end" font-size="10" opacity=".7">parallel · state frozen at dispatch</text>
    <rect x="20" y="268" width="670" height="80" rx="6" fill="none" stroke="currentColor" opacity=".5"/>
    <text x="684" y="283" text-anchor="end" font-size="10" opacity=".7">only if conflicts are open</text>
    {_msg(82, _L[0], _L[1], "plan round n")}
    {_msg(110, _L[1], _L[0], "plan: at most one ask per specialist", back=True)}
    {_msg(160, _L[0], _L[2], "question · done criteria · budget")}
    {_msg(185, _L[2], _L[0], "answer · evidence ids", back=True)}
    {_msg(215, _L[0], _L[3], "question · done criteria · budget")}
    {_msg(240, _L[3], _L[0], "answer · evidence ids", back=True)}
    {_msg(300, _L[0], _L[4], "resolve the conflict")}
    {_msg(328, _L[4], _L[0], "explained · one side wins · both true · unresolved", back=True)}
    {_msg(375, _L[0], _L[5], "propose, label, rank")}
    {_msg(400, _L[5], _L[0], "ranked hypotheses (computed probability)", back=True)}
    {_msg(430, _L[0], _L[6], "ranked hypotheses")}
    {_msg(455, _L[6], _L[0], "approve · challenge · no incident", back=True, colour="var(--violet)", mid="q2")}
  </g>""", "Solid: a typed A2A request. Dashed: the typed reply. Each specialist works on a snapshot of the state "
           "taken at dispatch, so parallel work never sees half-written results.")


def _row(y: int, name: str, sub: str, out: str, back: str | None, critic: bool = False) -> str:
    mid = y + 28
    stroke = 'stroke="var(--violet)" stroke-width="2.5"' if critic else 'stroke="currentColor" stroke-width="1.5"'
    colour = "var(--violet)" if critic else "currentColor"
    parts = [f'<rect x="700" y="{y}" width="240" height="56" rx="8" fill="none" {stroke}/>',
             f'<text x="820" y="{mid - 4}" text-anchor="middle" font-size="13">{name}</text>',
             f'<text x="820" y="{mid + 13}" text-anchor="middle" font-size="10" opacity=".7">{sub}</text>']
    if back is None:
        parts += [f'<path d="M260 {mid}H696" stroke="currentColor" stroke-width="1.5" marker-end="url(#h1)"/>',
                  f'<text x="480" y="{mid - 8}" text-anchor="middle" font-size="11" opacity=".85">{out}</text>']
    else:
        parts += [f'<path d="M260 {mid - 8}H696" stroke="currentColor" stroke-width="1.5" marker-end="url(#h1)"/>',
                  f'<path d="M700 {mid + 8}H264" stroke="{colour}" stroke-width="1.5" stroke-dasharray="5 4" '
                  f'marker-end="url(#{"h2" if critic else "h1"})"/>',
                  f'<text x="480" y="{mid - 14}" text-anchor="middle" font-size="11" opacity=".85">{out}</text>',
                  f'<text x="480" y="{mid + 24}" text-anchor="middle" font-size="11" fill="{colour}" opacity=".9">{back}</text>']
    return "".join(parts)


HYBRID = _figure("0 0 1000 330", "The hybrid: one investigator holds the whole investigation, delegates scoped "
                 "questions to two workers, asks the critic to verify, and every write passes the evidence gate.", f"""
  <defs>{_marker("h1")}{_marker("h2", "var(--violet)")}</defs>
  <g font-family="var(--sans)" fill="currentColor">
    <rect x="40" y="20" width="220" height="296" rx="10" fill="none" stroke="currentColor" stroke-width="1.5"/>
    <text x="150" y="150" text-anchor="middle" font-size="16" font-weight="600">Investigator</text>
    <text x="150" y="172" text-anchor="middle" font-size="11" opacity=".7">all connectors</text>
    <text x="150" y="188" text-anchor="middle" font-size="11" opacity=".7">full timeline</text>
    <text x="150" y="204" text-anchor="middle" font-size="11" opacity=".7">hypothesis board</text>
    {_row(20, "Observability worker", "A2A agent, 8 data queries", "delegate: scoped question", "short answer + evidence ids")}
    {_row(100, "Dependency worker", "A2A agent, 8 data queries", "delegate: scoped question", "short answer + evidence ids")}
    {_row(180, "Critic", "same A2A agent as the team's", "verify (at most 3 times)",
          "approve · challenge · insufficient · no incident", critic=True)}
    {_row(260, "Evidence gate", "computed confidence", "every write", None)}
  </g>""", "Workers dig but never hold the theory; the investigator keeps the whole picture. Only the critic's "
           "approval allows a conclusive report.")

SCALE = _figure("0 0 1000 310", "Scaling out: stateless consoles enqueue runs; workers claim them from a leased queue, "
                "write events and checkpoints to the run store, share a knowledge base, and can call agents over A2A.", f"""
  <defs>{_marker("d1")}</defs>
  <g fill="none" stroke="currentColor" stroke-width="1.5">
    <rect x="20" y="30" width="160" height="230" rx="10" stroke-dasharray="5 4"/>
    <rect x="35" y="84" width="130" height="44" rx="6"/><rect x="35" y="160" width="130" height="44" rx="6"/>
    <rect x="250" y="60" width="140" height="56" rx="8"/><rect x="250" y="190" width="140" height="66" rx="8"/>
    <rect x="470" y="30" width="180" height="260" rx="10" stroke-dasharray="5 4"/>
    <rect x="490" y="70" width="140" height="44" rx="6"/><rect x="490" y="140" width="140" height="44" rx="6"/>
    <rect x="490" y="210" width="140" height="44" rx="6"/>
    <rect x="720" y="40" width="150" height="56" rx="8"/>
    <rect x="720" y="130" width="270" height="160" rx="10" stroke-dasharray="5 4"/>
    <rect x="735" y="180" width="115" height="36" rx="6"/><rect x="860" y="180" width="115" height="36" rx="6"/>
    <rect x="735" y="232" width="115" height="36" rx="6"/>
    <rect x="860" y="232" width="115" height="36" rx="6" stroke="var(--violet)" stroke-width="2.5"/>
  </g>
  <g font-family="var(--sans)" fill="currentColor" text-anchor="middle" font-size="13">
    <text x="100" y="52" font-size="12" font-weight="600">Consoles</text><text x="100" y="66" font-size="10" opacity=".7">stateless</text>
    <text x="100" y="111">console</text><text x="100" y="187">console</text>
    <text x="320" y="84">Run queue</text><text x="320" y="100" font-size="11" opacity=".7">leases</text>
    <text x="320" y="214">Run store</text><text x="320" y="231" font-size="11" opacity=".7">events · checkpoints</text>
    <text x="320" y="246" font-size="11" opacity=".7">reports</text>
    <text x="560" y="52" font-size="12" font-weight="600">Workers</text>
    <text x="560" y="97">worker</text><text x="560" y="167">worker</text><text x="560" y="237">worker</text>
    <text x="795" y="64">Knowledge base</text><text x="795" y="80" font-size="11" opacity=".7">past runs · lessons</text>
    <text x="855" y="150" font-size="12" font-weight="600">Agent services (optional)</text>
    <text x="855" y="164" font-size="10" opacity=".7">A2A over HTTP</text>
    <g font-size="11"><text x="792" y="203">observability</text><text x="917" y="203">dependency</text>
    <text x="792" y="255">reasoning</text><text x="917" y="255">critic</text></g>
  </g>
  <g fill="none" stroke="currentColor" stroke-width="1.5" marker-end="url(#d1)">
    <path d="M180 88H246"/><path d="M470 88H394"/><path d="M470 230H394"/><path d="M180 223H246"/>
    <path d="M650 68H716" marker-start="url(#d1)"/><path d="M650 230H716" stroke-dasharray="5 4"/>
  </g>
  <g font-family="var(--sans)" font-size="10" fill="currentColor" opacity=".8" text-anchor="middle">
    <text x="213" y="80">enqueue</text><text x="430" y="80">claim, renew</text><text x="430" y="222">append</text>
    <text x="213" y="215">tail (SSE)</text><text x="683" y="60">read, write</text><text x="683" y="222">A2A</text>
  </g>""", "Any console can stream any run, because runs live in the store, not in a process. A crashed worker's "
         "lease expires and another worker resumes from the last checkpoint.")

# Keyed by document name; one entry per mermaid block, in order.
DOC_DIAGRAMS = {"ARCHITECTURE.md": [SYSTEM, ROUND, ROUND_SEQUENCE, HYBRID, SCALE]}
