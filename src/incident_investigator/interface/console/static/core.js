// Shared engine for both views: cases, runs, live streaming, replay and one state reducer over the event log.
// Everything shown comes from the investigation's own event stream; nothing here invents data.

export const SOURCES = {
  metrics:   { label: 'Prometheus',    kind: 'Metrics',          icon: 'prometheus',    color: '#E6522C' },
  logs:      { label: 'Loki',          kind: 'Logs',             icon: 'grafana',       color: '#F46800' },
  traces:    { label: 'OpenTelemetry', kind: 'Traces',           icon: 'opentelemetry', color: '#F5A800' },
  github:    { label: 'GitHub',        kind: 'Deploys and diffs', icon: 'github',       color: null },
  flags:     { label: 'Feature flags', kind: 'Flag history',     icon: null,            color: '#3FB8AF' },
  k8s:       { label: 'Kubernetes',    kind: 'Object specs',     icon: 'kubernetes',    color: '#326CE5' },
  knowledge: { label: 'Knowledge base', kind: 'Topology and history', icon: 'mongodb',  color: '#47A248' },
  web:       { label: 'Web search',    kind: 'Firecrawl',        icon: null,            color: '#FF6A33' },
  slack:     { label: 'Slack',         kind: 'On-call channel',  icon: 'slack',         color: '#E01E5A' },
};

const CONNECTOR_SOURCE = {
  prometheus: 'metrics', loki: 'logs', traces: 'traces', 'github-deployments': 'github', 'github-compare': 'github',
  issues: 'github', flags: 'flags', kubernetes: 'k8s', context: 'knowledge', 'incident-history': 'knowledge',
  firecrawl: 'web',
};

export const AGENTS = {
  orchestrator:      { label: 'Orchestrator',  role: 'Plans each round' },
  observability:     { label: 'Observability', role: 'Metrics, logs, traces' },
  change:            { label: 'Dependency',    role: 'Deploys, configs, dependencies' },
  reconciler:        { label: 'Reconciler',    role: 'Settles conflicting evidence' },
  reasoning:         { label: 'Reasoning',     role: 'Ranks the theories' },
  critic:            { label: 'Critic',        role: 'Checks the leading cause' },
  reporter:          { label: 'Reporter',      role: 'Writes the report' },
  'single-agent':    { label: 'Investigator',  role: 'One agent, every tool' },
  'single-verified': { label: 'Investigator',  role: 'One agent, reviewed' },
  hybrid:            { label: 'Investigator',  role: 'Delegates the digging' },
};

export const SYSTEMS = {
  'multi-agent':     { label: 'Multi-agent', agents: ['orchestrator', 'observability', 'change', 'reconciler', 'reasoning', 'critic', 'reporter'] },
  'single-agent':    { label: 'Single agent', agents: ['single-agent'] },
  'single-verified': { label: 'Single + critic', agents: ['single-verified', 'critic'] },
  hybrid:            { label: 'Hybrid', agents: ['hybrid', 'observability', 'change', 'critic'] },
};

export const PHASES = ['survey', 'hypothesize', 'execute', 'reconcile', 'score', 'critique', 'report'];

export function sourceOf(connector) { return CONNECTOR_SOURCE[connector] || null; }

export function emptyState() {
  return {
    runId: null, system: 'multi-agent', mode: 'idle', incident: null, phase: null, round: 0,
    caps: null, usage: null, agents: {}, sources: {}, tools: [], messages: [], hypotheses: null,
    ledger: { fact: [], inference: [], assumption: [], question: [] }, rejected: [], verdicts: [], slack: [],
    report: null, termination: null, events: 0, startedAt: null, lastAt: null, pulses: [],
  };
}

// The reducer: one event in, the state updated in place. `pulses` collects transient visual events for the views.
export function apply(s, e) {
  const p = e.payload || {};
  s.events += 1;
  s.lastAt = e.at;
  const agent = e.agent;
  const touch = (name, status) => {
    if (!name) return;
    const a = s.agents[name] || (s.agents[name] = { status: 'idle', tools: 0, tasks: 0 });
    if (status) a.status = status;
  };
  switch (e.type) {
    case 'run_started':
      s.incident = p.incident; s.caps = p.caps || s.caps; s.startedAt = e.at;
      if (p.system) s.system = p.system;
      break;
    case 'phase_changed':
      s.phase = p.phase; s.round = p.round || s.round;
      break;
    case 'agent_activated':
      for (const [name, a] of Object.entries(s.agents)) if (a.status === 'active' && name !== agent) a.status = 'done';
      touch(agent, 'active'); s.agents[agent].tasks += 1;
      break;
    case 'agent_failed':
      touch(agent, 'failed');
      break;
    case 'task_updated':
      if (p.task && ['done', 'failed'].includes(p.task.status)) touch(p.task.agent, p.task.status === 'done' ? 'done' : 'failed');
      break;
    case 'a2a_message': {
      const i = p.intent || {};
      const from = p.direction === 'reply' ? agent : i.sender;
      const to = p.direction === 'reply' ? (i.recipient || 'orchestrator') : (p.to || i.recipient);
      const text = i.question || i.answer || i.note || i.gap || i.reason || (i.target ? `target ${i.target}` : '');
      s.messages.push({ seq: e.seq, at: e.at, from, to, performative: i.performative || p.direction, text });
      s.pulses.push({ kind: 'message', from, to, performative: i.performative });
      break;
    }
    case 'tool_called': {
      const source = sourceOf(p.connector);
      s.tools.push({ seq: e.seq, at: e.at, agent, tool: p.tool, connector: p.connector, source, args: p.args, status: 'running' });
      touch(agent); s.agents[agent].tools += 1;
      if (source) {
        const src = s.sources[source] || (s.sources[source] = { calls: 0, ok: 0, empty: 0, failed: 0, last: null });
        src.calls += 1; src.active = true;
        s.pulses.push({ kind: 'query', from: agent, to: source });
      }
      break;
    }
    case 'tool_result': {
      if (p.tool === 'intake') {
        s.tools.push({ seq: e.seq, at: e.at, agent: 'intake', tool: 'intake', connector: 'intake', status: p.status,
                       summary: p.summary, evidence_id: p.evidence_id });
        break;
      }
      const open = [...s.tools].reverse().find(t => t.status === 'running' && t.tool === p.tool && (!agent || t.agent === agent))
        || [...s.tools].reverse().find(t => t.status === 'running' && t.tool === p.tool);
      const row = open || { seq: e.seq, at: e.at, agent, tool: p.tool, connector: p.connector, source: sourceOf(p.connector) };
      Object.assign(row, { status: p.status, summary: p.summary, evidence_id: p.evidence_id, completeness: p.completeness,
                           attempts: p.attempts, cached: p.cached, error_kind: p.error_kind, doneAt: e.at });
      if (!open) s.tools.push(row);
      const src = row.source && s.sources[row.source];
      if (src) { src.active = false; src.last = p.status; p.status === 'OK' || p.status === 'PARTIAL' ? src.ok++ : p.status === 'NO_DATA' ? src.empty++ : src.failed++; }
      s.pulses.push({ kind: 'result', from: row.source, to: row.agent, status: p.status });
      break;
    }
    case 'tool_retry': {
      const row = [...s.tools].reverse().find(t => t.status === 'running' && t.tool === p.tool);
      if (row) row.retries = (row.retries || 0) + 1, row.lastError = p.error_kind;
      break;
    }
    case 'circuit_opened':
      s.pulses.push({ kind: 'circuit', source: sourceOf(p.connector) });
      break;
    case 'ledger_written':
      if (s.ledger[p.kind]) s.ledger[p.kind].push({ ...p.entry, at: e.at });
      break;
    case 'ledger_rejected':
      s.rejected.push({ agent, tool: p.tool, reason: p.reason, at: e.at });
      break;
    case 'scores_updated':
      s.hypotheses = { rows: p.rows || [], unexplained: p.unexplained, margin: p.margin, untested: p.untested || [] };
      break;
    case 'critic_verdict': {
      const i = p.intent || {};
      s.verdicts.push({ decision: p.decision, target: i.target, gap: i.gap, question: i.question, reason: i.reason,
                        partial: i.partial, checks: i.checks, round: i.round, at: e.at });
      break;
    }
    case 'budget_tick':
      if (p.usage) s.usage = p.usage;
      if (p.caps) s.caps = p.caps;
      break;
    case 'llm_usage':
      s.modelCalls = (s.modelCalls || 0) + 1;
      break;
    case 'slack_posted':
      s.slack.push({ text: p.text, final: p.final, at: e.at });
      s.pulses.push({ kind: 'slack' });
      break;
    case 'run_terminated':
      s.termination = { reason: p.reason, verdict: p.verdict }; if (p.usage) s.usage = p.usage;
      for (const a of Object.values(s.agents)) if (a.status === 'active') a.status = 'done';
      break;
    case 'report_ready':
      s.report = p.report; s.mode = s.mode === 'replay' ? 'replayed' : 'done';
      break;
  }
}

// --- transport -------------------------------------------------------------------------------------------------
export async function listCases() { return (await fetch('/api/scenarios')).json(); }
export async function listRuns() { return (await fetch('/api/runs')).json(); }

export async function startRun({ scenario, system, fast }) {
  const res = await fetch('/api/runs', { method: 'POST', headers: { 'content-type': 'application/json' },
                                          body: JSON.stringify({ scenario, system, fast }) });
  if (!res.ok) throw new Error((await res.json()).detail || `could not start (${res.status})`);
  return (await res.json()).run_id;
}

// Live: follow the run's event stream. Returns a stop function.
export function follow(runId, onEvent, onEnd) {
  const source = new EventSource(`/api/runs/${encodeURIComponent(runId)}/stream`);
  source.addEventListener('event', m => onEvent(JSON.parse(m.data)));
  source.addEventListener('end', () => { source.close(); onEnd && onEnd(); });
  source.onerror = () => { /* the browser reconnects on its own; the server resends from the start of the log */ };
  return () => source.close();
}

// Replay: play a finished run's log, compressing real time by `speed()` (read on every step so it can change).
export function replay(runId, onEvent, onEnd, speed) {
  let stopped = false;
  (async () => {
    const events = await (await fetch(`/api/runs/${encodeURIComponent(runId)}/events`)).json();
    for (let i = 0; i < events.length && !stopped; i++) {
      onEvent(events[i]);
      const next = events[i + 1];
      if (!next) break;
      const gap = (new Date(next.at) - new Date(events[i].at)) / speed();
      await new Promise(r => setTimeout(r, Math.max(8, Math.min(gap, 1400))));
    }
    if (!stopped && onEnd) onEnd();
  })();
  return () => { stopped = true; };
}

export const fmt = {
  pct: v => `${Math.round((v || 0) * 100)}%`,
  num: v => (v ?? 0).toLocaleString('en'),
  tokens: v => v >= 1e6 ? `${(v / 1e6).toFixed(2)}M` : v >= 1e3 ? `${Math.round(v / 1e3)}k` : `${v ?? 0}`,
  secs: v => v >= 60 ? `${Math.floor(v / 60)}m ${Math.round(v % 60)}s` : `${Math.round(v || 0)}s`,
  time: iso => iso ? new Date(iso).toISOString().slice(11, 19) : '',
  cat: c => (c || '').replaceAll('_', ' '),
};

export function esc(text) {
  return String(text ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
}
