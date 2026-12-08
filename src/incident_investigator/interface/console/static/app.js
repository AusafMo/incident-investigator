import { AGENTS, PHASES, SOURCES, SYSTEMS, apply, emptyState, esc, fmt, follow, listCases, listRuns, replay, startRun }
  from '/static/core.js?v=7';

const $ = id => document.getElementById(id);
const NS = 'http://www.w3.org/2000/svg';
const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;

// --- layout: where things sit on the 960 x 540 stage ------------------------------------------------------------
const SOURCE_AT = {
  metrics: [78, 92], logs: [78, 212], traces: [78, 332], web: [78, 452],
  github: [882, 82], flags: [882, 182], k8s: [882, 282], knowledge: [882, 382], slack: [882, 482],
};
const LAYOUTS = {
  'multi-agent': {
    nodes: { orchestrator: [458, 64], observability: [268, 190], reconciler: [458, 190], change: [648, 190],
             reasoning: [352, 330], critic: [564, 330], reporter: [458, 462] },
    edges: [['orchestrator', 'observability'], ['orchestrator', 'change'], ['orchestrator', 'reconciler'],
            ['orchestrator', 'reasoning'], ['orchestrator', 'critic'], ['reasoning', 'critic'], ['critic', 'reporter']],
  },
  'single-agent': { nodes: { 'single-agent': [480, 270] }, edges: [] },
  'single-verified': { nodes: { 'single-verified': [480, 220], critic: [480, 420] }, edges: [['single-verified', 'critic']] },
  hybrid: { nodes: { hybrid: [480, 200], observability: [300, 400], change: [660, 400], critic: [480, 470] },
            edges: [['hybrid', 'observability'], ['hybrid', 'change'], ['hybrid', 'critic']] },
};
const NODE_W = 160, NODE_H = 56;

let cases = [], icons = {}, state = emptyState(), stop = null, renderQueued = false, tab = 'story', system = 'single-verified';
let story = [], liveAvailable = true, liveReason = '';

// --- plain language ---------------------------------------------------------------------------------------------
const STEP = { survey: 'Looking around', hypothesize: 'Forming theories', execute: 'Testing',
               reconcile: 'Resolving conflicts', score: 'Weighing evidence', critique: 'Double-checking',
               report: 'Writing up' };
// A hypothesis id (H1) shown as the service it blames, which a reader can follow.
const named = id => { const h = state.hypotheses?.rows.find(r => r.id === id); return h ? `${h.service} (${h.category.replaceAll('_', ' ')})` : id; };
const SAYS = { REQUEST_EVIDENCE: 'asks', INFORM: 'answers', PROPOSE_HYPOTHESES: 'proposes causes', CHALLENGE: 'pushes back',
               APPROVE: 'approves', REFUSE: 'declines', FAILURE: 'reports a problem', QUERY: 'asks' };
const who = name => AGENTS[name]?.label || name;
function did(tool, a = {}) {
  const svc = a.service ? ` on ${a.service}` : '';
  return ({
    scan_metrics: 'scanned every service\'s metrics for what changed', scan_errors: 'scanned every service\'s error logs',
    list_metrics: `listed the metrics available${svc}`, query_metric: `checked the ${(a.metric || 'metric').replaceAll('_', ' ')}${svc}`,
    query_logs: `read the logs${svc}`, search_traces: `looked at request traces${svc}`,
    list_deployments: `checked recent deploys${svc}`, compare_versions: `read what changed in the code or config${svc}`,
    flag_history: 'checked feature-flag changes', object_changes: 'checked recent Kubernetes changes',
    describe_object: `inspected the Kubernetes ${a.kind || 'object'} ${a.name || ''}`.trim(),
    topology: `mapped what${svc ? svc.replace(' on', '') : ' the service'} depends on`, baselines: `looked up normal values${svc}`,
    find_services: 'searched the service catalogue', similar_incidents: 'looked for similar past incidents',
    search_tickets: 'searched support tickets', search_error: 'searched the web for the error message',
  })[tool] || `ran ${tool}`;
}
function narrate(e) {
  const p = e.payload || {}, add = (kind, text) => story.push({ kind, text, at: e.at });
  switch (e.type) {
    case 'run_started': add('step', `Alert received: ${p.incident?.title || 'incident'}. Investigation starts.`); break;
    case 'phase_changed': if (STEP[p.phase]) add('step', `${STEP[p.phase]}${p.round > 1 ? ` (round ${p.round})` : ''}`); break;
    case 'tool_result': {
      if (p.tool === 'intake') break;
      const row = [...state.tools].reverse().find(t => t.tool === p.tool && t.status === 'running');
      const outcome = { OK: ['data', 'found data'], PARTIAL: ['data', 'found partial data'], NO_DATA: ['nothing', 'found nothing'] }[p.status]
        || ['failed', 'the query failed'];
      add(outcome[0], `${who(row?.agent || e.agent)} ${did(p.tool, row?.args || p.args)}: ${outcome[1]}.`);
      break;
    }
    case 'tool_retry': add('failed', `A data source was slow or busy (${(p.error_kind || '').replaceAll('_', ' ')}); retrying.`); break;
    case 'hypotheses_proposed': {
      const h = p.hypothesis || {};
      add('cause', `${who(e.agent)} suggests a possible cause: ${h.service} (${(h.category || '').replaceAll('_', ' ')}).`);
      break;
    }
    case 'scores_updated': {
      const top = [...(p.rows || [])].filter(r => r.status === 'active').sort((a, b) => b.p - a.p)[0];
      const prev = state.hypotheses && [...state.hypotheses.rows].filter(r => r.status === 'active').sort((a, b) => b.p - a.p)[0];
      if (top && (!prev || prev.id !== top.id || Math.abs(top.p - prev.p) >= 0.15))
        add('cause', `Most likely cause now: ${top.service} (${top.category.replaceAll('_', ' ')}), ${Math.round(top.p * 100)}% likely.`);
      break;
    }
    case 'critic_verdict': {
      const i = p.intent || {};
      add('check', { approve: `The critic double-checked the evidence and agrees: ${named(i.target)} is the cause.`,
                     challenge: `The critic isn't convinced yet and asks: ${i.question || i.gap || 'for one more test'}`,
                     insufficient: `The critic says there isn't enough evidence to decide.`,
                     no_incident: `The critic concludes nothing is actually broken.` }[p.decision] || `The critic: ${p.decision}.`);
      break;
    }
    case 'slack_posted': if (p.final) add('check', `Posted the answer to the ${fb.runId === state.runId && fb.info?.shadow ? 'review' : 'on-call'} channel.`); break;
    case 'report_ready': {
      const r = p.report, rc = r?.root_cause;
      add('step', r?.verdict === 'conclusive' && rc ? `Done: ${rc.category.replaceAll('_', ' ')} in ${rc.service}.`
        : r?.verdict === 'no_incident' ? 'Done: nothing is broken.' : 'Done: not enough evidence to name a cause.');
      break;
    }
  }
}

// --- icons: inline the vendored brand SVG paths, so they take theme colours -------------------------------------
async function loadIcons() {
  const names = [...new Set(Object.values(SOURCES).map(s => s.icon).filter(Boolean))];
  await Promise.all(names.map(async n => {
    const text = await (await fetch(`/static/icons/${n}.svg?v=2`)).text();
    // A logo with its own colours (the four-colour Slack mark) is kept whole; a one-colour mark keeps just its path.
    const colored = / fill="#/.test(text);
    icons[n] = { d: (text.match(/ d="([^"]+)"/) || [])[1], colored,
                 viewBox: (text.match(/viewBox="([^"]+)"/) || [])[1] || '0 0 24 24',
                 inner: colored ? text.replace(/^[\s\S]*?<svg[^>]*>|<\/svg>\s*$/g, '') : '' };
  }));
}
const GLYPH = { flags: 'M6 3v18M6 4h11l-2.5 4L17 12H6', web: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18' };
function iconSvg(key, size = 16) {
  const src = SOURCES[key];
  const icon = src.icon && icons[src.icon];
  const color = src.color || 'currentColor';
  if (icon?.colored) return `<svg viewBox="${icon.viewBox}" width="${size}" height="${size}" aria-hidden="true">${icon.inner}</svg>`;
  if (icon?.d) return `<svg viewBox="${icon.viewBox}" width="${size}" height="${size}" aria-hidden="true"><path d="${icon.d}" fill="${color}"/></svg>`;
  return `<svg viewBox="0 0 24 24" width="${size}" height="${size}" aria-hidden="true"><path d="${GLYPH[key] || GLYPH.web}" fill="none" stroke="${color}" stroke-width="2" stroke-linecap="round"/></svg>`;
}

// --- the graph ---------------------------------------------------------------------------------------------------
function el(name, attrs = {}, parent) {
  const node = document.createElementNS(NS, name);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (parent) parent.appendChild(node);
  return node;
}
function point(key) { return LAYOUTS[system].nodes[key] || SOURCE_AT[key]; }

function buildGraph() {
  const svg = $('graph');
  svg.innerHTML = '';
  const layout = LAYOUTS[system];
  const edges = el('g', { class: 'edges' }, svg);
  for (const [a, b] of layout.edges) {
    const [x1, y1] = layout.nodes[a], [x2, y2] = layout.nodes[b];
    el('path', { class: 'edge', d: `M${x1},${y1} C${x1},${(y1 + y2) / 2} ${x2},${(y1 + y2) / 2} ${x2},${y2}` }, edges);
  }
  el('g', { id: 'beams' }, svg);
  const sources = el('g', { class: 'sources' }, svg);
  for (const [key, [x, y]] of Object.entries(SOURCE_AT)) {
    const left = x < 480, g = el('g', { class: 'node-source', id: `src-${key}`, transform: `translate(${x},${y})` }, sources);
    el('circle', { class: 'ring', r: 23 }, g);
    const icon = el('g', { transform: 'translate(-11,-11)' }, g);
    icon.innerHTML = iconSvg(key, 22);  // a nested <svg> sizes any logo to 22 px
    const tx = left ? 32 : -32, anchor = left ? 'start' : 'end';
    el('text', { class: 'label', x: tx, y: -4, 'text-anchor': anchor }, g).textContent = SOURCES[key].label;
    el('text', { class: 'sub', x: tx, y: 11, 'text-anchor': anchor }, g).textContent = SOURCES[key].kind;
    el('text', { class: 'tally', x: tx, y: 25, 'text-anchor': anchor, id: `tally-${key}` }, g);
  }
  const agents = el('g', { class: 'agents' }, svg);
  for (const [name, [x, y]] of Object.entries(layout.nodes)) {
    const g = el('g', { class: 'node-agent', id: `agent-${name}`, transform: `translate(${x - NODE_W / 2},${y - NODE_H / 2})` }, agents);
    el('rect', { width: NODE_W, height: NODE_H, rx: 10 }, g);
    el('text', { class: 'name', x: 14, y: 24 }, g).textContent = AGENTS[name].label;
    el('text', { class: 'role', x: 14, y: 42 }, g).textContent = AGENTS[name].role;
    el('text', { class: 'count', x: NODE_W - 4, y: -7, 'text-anchor': 'end', id: `count-${name}` }, g);
  }
  el('g', { id: 'pulses' }, svg);
}

function beam(fromAgent, source, kind) {
  const a = point(fromAgent), b = SOURCE_AT[source];
  if (!a || !b || reduced) return;
  const [x1, y1] = a, [x2, y2] = b;
  const sx = x2 < 480 ? x2 + 24 : x2 - 24, ax = x2 < 480 ? x1 - NODE_W / 2 : x1 + NODE_W / 2;
  const path = el('path', { class: `beam ${kind}`, d: `M${ax},${y1} C${(ax + sx) / 2},${y1} ${(ax + sx) / 2},${y2} ${sx},${y2}` }, $('beams'));
  setTimeout(() => path.remove(), kind === 'query' ? 1500 : 900);
}

function messagePulse(from, to, performative) {
  const a = point(from), b = point(to);
  if (!a || !b || from === to || reduced) return;
  const g = el('g', {}, $('pulses'));
  const dot = el('circle', { class: 'pulse', r: 6 }, g);
  const label = el('text', { class: 'pulse-label', 'text-anchor': 'middle' }, g);
  label.textContent = SAYS[performative] || (performative || '').replaceAll('_', ' ').toLowerCase();
  const t0 = performance.now(), dur = 850;
  const step = now => {
    const t = Math.min(1, (now - t0) / dur), e = t < .5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2;
    const x = a[0] + (b[0] - a[0]) * e, y = a[1] + (b[1] - a[1]) * e;
    dot.setAttribute('cx', x); dot.setAttribute('cy', y);
    label.setAttribute('x', x); label.setAttribute('y', y - 12);
    if (t < 1) requestAnimationFrame(step); else setTimeout(() => g.remove(), 250);
  };
  requestAnimationFrame(step);
}

function drainPulses() {
  for (const p of state.pulses.splice(0)) {
    if (p.kind === 'query') beam(p.from, p.to, 'query');
    else if (p.kind === 'result' && p.from) beam(p.to, p.from, p.status === 'OK' || p.status === 'PARTIAL' ? 'ok' : p.status === 'NO_DATA' ? 'empty' : 'fail');
    else if (p.kind === 'message') messagePulse(p.from, p.to, p.performative);
    else if (p.kind === 'slack') { const reporter = state.system === 'multi-agent' ? 'reporter' : state.system; beam(reporter, 'slack', 'ok'); }
  }
}

// --- rendering ---------------------------------------------------------------------------------------------------
function schedule() {
  if (renderQueued) return;
  renderQueued = true;
  requestAnimationFrame(() => { renderQueued = false; render(); });
}

function render() {
  drainPulses();
  renderIncident(); renderPhases(); renderMeters(); renderNodes(); renderHypotheses(); renderVerdict(); renderFeed(); renderReport();
}

function renderIncident() {
  const inc = state.incident || previewIncident();
  if (!inc) return;
  const alerts = (inc.alerts || []).slice(0, 4).map(a =>
    `<span class="alert"><b>${esc(a.service)}</b> ${esc(a.summary || a.name)}</span>`).join('');
  $('incident').innerHTML = `
    <div class="title"><span class="sev ${esc(inc.severity)}">${esc(inc.severity)}</span>
      <span class="mono muted">${esc(inc.id)}</span></div>
    <h1>${esc(inc.title)}</h1>
    <p class="desc">${esc(inc.description)}</p>
    <div class="alerts">${alerts}</div>
    <p class="muted" style="font-size:13px">Impact started ${fmt.time(inc.impact_started_at)} UTC</p>`;
}
function previewIncident() {
  const c = cases.find(c => c.name === $('case').value);
  return c && { id: c.incident_id, title: c.title, severity: c.severity, description: c.description,
                impact_started_at: c.impact_started_at, alerts: (c.services || []).map(s => ({ service: s, summary: 'affected' })) };
}

function renderPhases() {
  const now = PHASES.indexOf(state.phase), finished = !!state.report;
  $('phases').innerHTML = PHASES.map((p, i) =>
    `<li class="${finished || i < now ? 'done' : i === now ? 'now' : ''}" title="${STEP[p]}">${STEP[p]}</li>`).join('');
  $('intro').hidden = state.events > 0;
}

function renderMeters() {
  const u = state.usage || {}, c = state.caps || {};
  const items = [['Tool calls', u.tool_calls, c.tool_calls, fmt.num], ['Tokens', u.tokens, c.tokens, fmt.tokens],
                 ['Rounds', u.rounds, c.rounds, fmt.num], ['Time', u.wall_seconds, c.wall_seconds, fmt.secs]];
  $('meters').innerHTML = items.map(([label, v, cap, f]) => {
    const share = cap ? Math.min(1, (v || 0) / cap) : 0;
    return `<div class="meter"><span class="label">${label}</span><b>${f(v || 0)}${cap ? `<span class="muted"> / ${f(cap)}</span>` : ''}</b>
      <div class="track"><div class="fill ${share > .8 ? 'hot' : ''}" style="width:${share * 100}%"></div></div></div>`;
  }).join('');
}

function renderNodes() {
  for (const name of Object.keys(LAYOUTS[system].nodes)) {
    const node = $(`agent-${name}`), a = state.agents[name];
    if (!node) continue;
    node.setAttribute('class', `node-agent ${a ? a.status : state.events ? 'dim' : ''}`);
    $(`count-${name}`).textContent = a && a.tools ? `${a.tools} calls` : '';
  }
  for (const key of Object.keys(SOURCE_AT)) {
    const src = state.sources[key], node = $(`src-${key}`);
    if (!node) continue;
    const slackCount = key === 'slack' ? state.slack.length : 0;
    node.setAttribute('class', `node-source ${src?.active ? 'busy' : src?.last ? ({ OK: 'ok', PARTIAL: 'ok', NO_DATA: 'empty' }[src.last] || 'fail') : slackCount ? 'ok' : ''}`);
    $(`tally-${key}`).textContent = src ? `${src.calls} ${src.calls === 1 ? 'query' : 'queries'}${src.empty ? `, ${src.empty} empty` : ''}${src.failed ? `, ${src.failed} failed` : ''}`
      : slackCount ? `${slackCount} ${slackCount === 1 ? 'post' : 'posts'}` : '';
  }
  const banner = $('mode-banner'), calls = state.modelCalls || 0;
  if (state.mode === 'live') { banner.className = 'mode-banner live'; banner.innerHTML = `<b>Live investigation</b> AI agents are working on this incident right now: ${calls} model calls so far.`; }
  else if (state.mode === 'done') { banner.className = 'mode-banner done'; banner.innerHTML = `<b>Live investigation finished</b> ${calls} model calls.`; }
  else if (state.mode === 'replay' || state.mode === 'replayed') { banner.className = 'mode-banner replay'; banner.innerHTML = `<b>Replay</b> A recorded run, sped up. No agents are being called.`; }
  else if (!liveAvailable) { banner.className = 'mode-banner off'; banner.innerHTML = `<b>Replay only</b> ${esc(liveReason)}`; }
  else { banner.className = 'mode-banner'; banner.textContent = ''; }
  const live = $('live');
  live.className = `status ${state.mode === 'live' ? 'live' : state.mode === 'replay' ? 'replaying' : ''}`;
  live.textContent = { idle: 'Idle', live: `Live, ${state.events} events`, replay: `Replay, ${state.events} events`,
                       done: 'Finished', replayed: 'Replay finished' }[state.mode] || '';
}

function renderHypotheses() {
  const h = state.hypotheses;
  if (!h || !h.rows.length) return;
  const rows = [...h.rows].sort((a, b) => b.p - a.p);
  const lead = rows.find(r => r.status === 'active');
  $('hypotheses').innerHTML = rows.slice(0, 6).map(r => `
    <li class="hyp ${r === lead ? 'lead' : ''} ${r.status === 'refuted' ? 'refuted' : ''}">
      <div class="top"><span class="id">${esc(r.id)}</span><span class="chip svc">${esc(r.service)}</span>
        <span class="chip">${esc(fmt.cat(r.category))}</span>${r.status !== 'active' ? `<span class="chip">${esc(r.status)}</span>` : ''}</div>
      <p class="stmt">${esc(r.statement)}</p>
      <div class="prob"><div class="track"><div class="mark"></div><div class="fill" style="width:${(r.p * 100).toFixed(1)}%"></div></div>
        <b>${fmt.pct(r.p)}</b></div>
    </li>`).join('') + `
    <li class="hyp unexplained" title="The chance that none of these is the real cause"><div class="top"><span class="chip">Something else</span></div>
      <div class="prob"><div class="track"><div class="mark"></div><div class="fill" style="width:${((h.unexplained || 0) * 100).toFixed(1)}%"></div></div>
        <b>${fmt.pct(h.unexplained)}</b></div></li>`;
}

function renderVerdict() {
  const v = state.verdicts.at(-1), box = $('verdict');
  if (!v) { box.hidden = true; return; }
  box.hidden = false;
  box.className = `verdict ${v.decision}`;
  const title = { approve: `The critic agrees: ${named(v.target)} is the cause`, challenge: `The critic isn't convinced about ${named(v.target)} yet`,
                  insufficient: 'The critic: not enough evidence to decide', no_incident: 'The critic: nothing is broken' }[v.decision] || v.decision;
  box.innerHTML = `<b>${esc(title)}</b>${v.gap ? `<span>${esc(v.gap)}</span>` : ''}${v.question ? `<span class="muted">Asks next: ${esc(v.question)}</span>` : ''}${v.partial ? `<span class="muted">Missing: ${esc(v.partial)}</span>` : ''}`;
}

function sourceIcon(key) {
  return key && SOURCES[key] ? iconSvg(key, 16) : `<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><circle cx="12" cy="12" r="5" fill="currentColor" opacity=".5"/></svg>`;
}

function renderFeed() {
  const ledgerCount = Object.values(state.ledger).reduce((n, l) => n + l.length, 0) + state.rejected.length;
  $('n-story').textContent = story.length; $('n-tools').textContent = state.tools.length; $('n-messages').textContent = state.messages.length; $('n-ledger').textContent = ledgerCount;
  let rows = '';
  if (tab === 'story') {
    $('feed').innerHTML = [...story].reverse().slice(0, 200).map(x =>
      `<li class="story ${x.kind}"><span class="mark" aria-hidden="true"></span><span>${esc(x.text)}</span><time>${fmt.time(x.at)}</time></li>`).join('')
      || '<li class="story"><span></span><span class="muted">The story of the investigation appears here, one step at a time.</span><span></span></li>';
    return;
  }
  if (tab === 'tools') {
    rows = [...state.tools].reverse().slice(0, 120).map(t => `
      <li class="row"><span class="ico" title="${esc(SOURCES[t.source]?.label || t.connector)}">${sourceIcon(t.source)}</span>
        <div><div class="line1"><b>${esc(t.tool)}</b><span class="who">by ${esc(AGENTS[t.agent]?.label || t.agent)}</span>
          <span class="badge ${esc(t.status)}">${esc(t.status === 'running' ? 'running' : t.status)}</span>
          ${t.retries ? `<span class="badge PARTIAL">retried ${t.retries}×</span>` : ''}${t.cached ? '<span class="badge perf">cached</span>' : ''}</div>
          <div class="line2">${esc(t.summary ? t.summary.split('\n').slice(0, 3).join('  ') : JSON.stringify(t.args || {}))}</div></div>
        <time>${fmt.time(t.at)}</time></li>`).join('');
  } else if (tab === 'messages') {
    rows = [...state.messages].reverse().slice(0, 120).map(m => `
      <li class="row"><span class="ico"><svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path d="M4 6h16v10H9l-5 4z" fill="none" stroke="var(--violet)" stroke-width="2" stroke-linejoin="round"/></svg></span>
        <div><div class="line1"><span class="badge perf">${esc((m.performative || '').toLowerCase().replaceAll('_', ' '))}</span>
          <b>${esc(AGENTS[m.from]?.label || m.from)}</b><span class="who">to ${esc(AGENTS[m.to]?.label || m.to)}</span></div>
          <div class="line2">${esc(m.text)}</div></div><time>${fmt.time(m.at)}</time></li>`).join('');
  } else {
    const entries = Object.entries(state.ledger).flatMap(([kind, list]) => list.map(x => ({ kind, ...x })))
      .concat(state.rejected.map(r => ({ kind: 'rejected', claim: `${r.tool}: ${r.reason}`, recorded_by: r.agent, at: r.at })))
      .sort((a, b) => (a.at < b.at ? 1 : -1));
    rows = entries.slice(0, 150).map(x => `
      <li class="row"><span class="ico"><span class="badge ${x.kind}" style="padding:2px 4px">${x.kind[0].toUpperCase()}</span></span>
        <div><div class="line1"><span class="badge ${x.kind}">${x.kind === 'rejected' ? 'refused by the gate' : x.kind}</span>
          <span class="who">${esc(AGENTS[x.recorded_by]?.label || x.recorded_by || '')}</span></div>
          <div class="line2" style="font-family:var(--sans);font-size:13px;color:var(--text)">${esc(x.claim || x.question || '')}</div>
          ${x.evidence_ids?.length ? `<div class="line2">${esc(x.evidence_ids.join(', '))}</div>` : ''}
          ${x.how_to_verify ? `<div class="line2">verify: ${esc(x.how_to_verify)}</div>` : ''}</div>
        <time>${fmt.time(x.at)}</time></li>`).join('');
  }
  $('feed').innerHTML = rows || `<li class="row"><span></span><p class="muted">Nothing yet.</p><span></span></li>`;
}

function ring(p, label) {  // confidence as a ring: the leading cause's probability
  const r = 30, c = 2 * Math.PI * r, v = Math.max(0, Math.min(1, p || 0));
  return `<svg class="ring" viewBox="0 0 80 80" role="img" aria-label="${label} ${fmt.pct(v)}"><circle cx="40" cy="40" r="${r}" class="ring-bg"/>
    <circle cx="40" cy="40" r="${r}" class="ring-fg" stroke-dasharray="${c * v} ${c}" transform="rotate(-90 40 40)"/>
    <line x1="40" y1="${40 - r - 6}" x2="40" y2="${40 - r + 6}" class="ring-gate" transform="rotate(${0.6 * 360} 40 40)"/>
    <text x="40" y="45" text-anchor="middle">${fmt.pct(v)}</text></svg>`;
}

function renderReport() {
  const r = state.report;
  $('report-state').textContent = r ? '' : state.termination ? 'Writing' : state.events ? 'In progress' : 'Waiting';
  $('report').classList.toggle('ready', !!r);
  if (!r) return;
  const rc = r.root_cause, hyps = r.hypotheses || [], lead = hyps[0], next = hyps[1];
  const checks = r.termination_checks || {}, approved = checks.critic_approved;
  const verdictWord = { conclusive: 'Cause found', inconclusive: "Can't tell yet", no_incident: 'No incident' }[r.verdict] || r.verdict;
  const cap = x => x.charAt(0).toUpperCase() + x.slice(1);
  const headline = r.verdict === 'conclusive' && rc ? cap(`${fmt.cat(rc.category)} in ${rc.service}`)
    : r.verdict === 'no_incident' ? 'Nothing is actually broken' : 'Not enough evidence to name a cause';
  const margin = lead && next ? Math.round((lead.probability - next.probability) * 100) : null;
  const missing = r.missing_evidence?.length ? `<section class="rep-block settle"><h3>What would settle it</h3>
    <ul class="clean">${r.missing_evidence.map(m => `<li>${esc(m)}</li>`).join('')}</ul></section>` : '';
  const causes = hyps.length ? `<section class="rep-block"><h3>Possible causes, ranked</h3>
    <ol class="ranked">${hyps.slice(0, 5).map((h, i) => `<li class="${h.status === 'refuted' ? 'refuted' : ''}${i === 0 ? ' lead' : ''}">
      <span class="rank">${i + 1}</span>
      <div class="body"><div class="top"><b>${esc(h.service)}</b><span class="cat">${esc(fmt.cat(h.category))}</span>${h.status !== 'active' ? `<span class="chip">${esc(h.status)}</span>` : ''}</div>
        <p class="stmt" title="${esc(h.statement)}">${esc(h.statement)}</p>
        <p class="ev"><span class="for">${h.supporting?.length || 0} for</span><span class="against">${h.contradicting?.length || 0} against</span></p></div>
      <div class="prob"><div class="track"><div class="mark"></div><div class="fill" style="width:${(h.probability * 100).toFixed(1)}%"></div></div><b>${fmt.pct(h.probability)}</b></div>
    </li>`).join('')}</ol>${r.unexplained_probability != null ? `<p class="note">Something not listed: ${fmt.pct(r.unexplained_probability)}</p>` : ''}</section>` : '';
  const chain = rc?.causal_chain?.length ? `<section class="rep-block"><h3>How it happened</h3><ol class="chain">${rc.causal_chain.map(x => `<li>${esc(x)}</li>`).join('')}</ol></section>` : '';
  const facts = (r.facts || []).slice(0, 6), assumptions = r.assumptions || [];
  const ledger = facts.length ? `<section class="rep-block"><h3>Facts <span class="count">${(r.facts || []).length}</span></h3>
      <ul class="clean facts">${facts.map(f => `<li>${esc(f.claim)}<span class="ids">${(f.evidence_ids || []).slice(0, 3).map(e => `<code>${esc(e)}</code>`).join('')}</span></li>`).join('')}</ul></section>` : '';
  const assumed = assumptions.length ? `<section class="rep-block"><h3>Assumed, not proven <span class="count">${assumptions.length}</span></h3>
      <ul class="clean">${assumptions.map(a => `<li>${esc(a.claim)}<span class="verify">Check: ${esc(a.how_to_verify)}</span></li>`).join('')}</ul></section>` : '';
  const actions = r.actions?.length ? `<section class="rep-block"><h3>What to do now</h3><ol class="todo">${r.actions.slice(0, 5).map(a => `<li>
    <p class="what">${esc(a.action)}</p>${a.rationale ? `<p class="why">${esc(a.rationale)}</p>` : ''}
    ${a.fact_ids?.length ? `<p class="based">Based on ${a.fact_ids.map(f => `<code>${esc(f)}</code>`).join(' ')}</p>` : ''}</li>`).join('')}</ol></section>` : '';
  const ruled = r.ruled_out?.length ? `<section class="rep-block"><h3>Ruled out</h3><ul class="clean">${r.ruled_out.slice(0, 5).map(m => `<li>${esc(m)}</li>`).join('')}</ul></section>` : '';
  const slack = state.slack.filter(m => m.final).at(-1);
  const u = state.usage || {};
  $('report-body').innerHTML = `
    <header class="hero ${esc(r.verdict)}">
      <div class="hero-text"><span class="kicker">${esc(verdictWord)}</span><p class="headline">${esc(headline)}</p>
        <p class="facts-line">${lead ? `${fmt.pct(lead.probability)} likely` : ''}${margin != null ? `, ${margin} points ahead of the next cause` : ''}.
          ${approved ? 'The critic checked the evidence and agreed.' : r.verdict === 'conclusive' ? '' : 'The critic did not sign off on a cause.'}</p>
        <p class="summary">${esc(r.summary)}</p></div>
      ${lead ? ring(lead.probability, 'Confidence in the leading cause') : ''}
    </header>
    <div class="report-cols">
      <div class="col-main">${r.verdict !== 'conclusive' ? missing : ''}${causes}${chain}${actions}</div>
      <div class="col-side">${ledger}${assumed}${ruled}
        ${slack ? `<section class="rep-block"><h3>${fb.info?.shadow ? 'Posted to the review channel' : 'Posted to on-call'}</h3><div class="slack"><span class="who">${iconSvg('slack', 14)} incident-bot</span>${esc(slack.text)}</div></section>` : ''}</div>
    </div>
    <p class="report-foot">${u.tool_calls || 0} data queries · ${state.modelCalls || 0} model calls · ${fmt.secs(u.wall_seconds || 0)} · stopped because ${esc(r.termination_reason)}</p>`;
  const node = feedbackNode();
  if (node) $('report-body').insertBefore(node, $('report-body').querySelector('.report-foot'));
}

// --- feedback: was this answer right? One node per run, kept across re-renders so typed text survives -------------
let fb = { runId: null, node: null, info: null, pick: null };
const VERDICTS = [['correct', 'Correct'], ['partly', 'Partly'], ['wrong', 'Wrong']];

function feedbackNode() {
  if (!state.runId) return null;
  if (fb.runId !== state.runId) {
    const node = Object.assign(document.createElement('section'), { className: 'fb', hidden: true });
    node.setAttribute('aria-label', 'Feedback on this answer');
    node.addEventListener('click', onFeedbackClick);
    node.addEventListener('submit', onFeedbackSubmit);
    fb = { runId: state.runId, node, info: null, pick: null };
    loadFeedback(fb, 0);
  }
  return fb.node;
}

async function loadFeedback(f, tries) {
  try {
    const res = await fetch(`/api/runs/${encodeURIComponent(f.runId)}/feedback`);
    if (!res.ok) return;
    f.info = await res.json();
  } catch { return; }
  if (fb !== f) return;
  // A live run's report event arrives just before its report is saved: ask again shortly.
  if (!f.info.finished && !f.info.recorded && tries < 10) setTimeout(() => loadFeedback(f, tries + 1), 1500);
  drawFeedback(); schedule();
}

function feedbackStatus() {
  const saved = fb.info?.feedback;
  if (!saved) return '';
  const ac = saved.actual_cause;
  const what = { correct: 'correct', partly: 'partly right', wrong: 'wrong' }[saved.verdict];
  return `Saved: ${what}${ac ? `, actually ${fmt.cat(ac.category)} in ${ac.service}` : ''}. ${saved.learning?.reason || ''}`;
}

function drawFeedback() {
  const { node, info } = fb;
  node.hidden = !info?.accepts_feedback;
  if (node.hidden) return;
  const pick = fb.pick || info.feedback?.verdict, ac = info.feedback?.actual_cause || {};
  node.innerHTML = `
    <div class="fb-row"><span class="fb-q">Was this right?</span>
      <div class="segmented" role="radiogroup" aria-label="Was this answer right?">${VERDICTS.map(([v, label]) =>
        `<button type="button" role="radio" data-verdict="${v}" aria-checked="${pick === v}">${label}</button>`).join('')}</div>
      <span class="fb-state" role="status">${esc(feedbackStatus())}</span></div>
    <form class="fb-form"${pick === 'partly' || pick === 'wrong' ? '' : ' hidden'}>
      <label class="field"><span class="label">Actual service</span>
        <input name="service" type="text" maxlength="200" autocomplete="off" value="${esc(ac.service || '')}"></label>
      <label class="field"><span class="label">Category</span><select name="category"><option value="">Choose…</option>
        ${info.categories.map(c => `<option value="${esc(c)}"${ac.category === c ? ' selected' : ''}>${esc(fmt.cat(c))}</option>`).join('')}</select></label>
      <label class="field fb-note"><span class="label">Note</span>
        <input name="note" type="text" maxlength="2000" autocomplete="off" value="${esc(ac.note || '')}"></label>
      <button type="submit" class="primary">Save</button>
    </form>`;
}

function onFeedbackClick(e) {
  const b = e.target.closest('button[data-verdict]');
  if (!b) return;
  fb.pick = b.dataset.verdict;
  for (const x of fb.node.querySelectorAll('[data-verdict]')) x.setAttribute('aria-checked', x === b);
  const form = fb.node.querySelector('.fb-form');
  form.hidden = fb.pick === 'correct';
  if (fb.pick === 'correct') saveFeedback({ verdict: 'correct' });
  else form.querySelector('input[name=service]').focus();
}

function onFeedbackSubmit(e) {
  e.preventDefault();
  const data = new FormData(e.target), service = data.get('service').trim(), category = data.get('category');
  if (service && !category) { fb.node.querySelector('.fb-state').textContent = 'Choose a category for the actual cause.'; return; }
  saveFeedback({ verdict: fb.pick, ...(service ? { actual_cause: { service, category, note: data.get('note').trim() } } : {}) });
}

async function saveFeedback(body) {
  const f = fb, status = f.node.querySelector('.fb-state'), save = f.node.querySelector('.fb-form button');
  status.textContent = 'Saving…'; save.disabled = true;
  try {
    const res = await fetch(`/api/runs/${encodeURIComponent(f.runId)}/feedback`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const out = await res.json();
    if (!res.ok) throw new Error(typeof out.detail === 'string' ? out.detail : 'check the fields');
    f.info.feedback = out.feedback;
    status.textContent = feedbackStatus();
  } catch (err) {
    status.textContent = `Could not save: ${err.message}`;
  } finally { save.disabled = false; }
}

// --- controls ----------------------------------------------------------------------------------------------------
function reset(mode, sys) {
  if (stop) stop();
  state = emptyState(); state.mode = mode; state.system = sys; system = sys; story = [];
  for (const b of $('arms').children) b.setAttribute('aria-checked', b.dataset.system === sys);
  buildGraph();
  $('hypotheses').innerHTML = '<li class="placeholder">Possible causes appear here once the agents have looked at some data.</li>';
  $('report-body').innerHTML = '<p class="muted">The report is written when the investigation stops.</p>';
  render();
}
const onEvent = e => { narrate(e); apply(state, e); schedule(); };
const speed = () => Number($('speed').value);

function toast(text) {
  const t = Object.assign(document.createElement('div'), { className: 'toast', textContent: text, role: 'status' });
  document.body.appendChild(t); setTimeout(() => t.remove(), 4000);
}

async function investigate(ev) {
  ev.preventDefault();
  const go = $('go');
  go.disabled = true; go.textContent = 'Starting';
  try {
    const runId = await startRun({ scenario: $('case').value, system, fast: $('fast').checked });
    $('replay').value = '';
    reset('live', system);
    state.runId = runId;
    history.replaceState(null, '', `#run=${encodeURIComponent(runId)}`);
    stop = follow(runId, onEvent, () => { state.mode = state.report ? 'done' : state.mode; schedule(); refreshRuns(); });
  } catch (err) {
    toast(`Could not start: ${err.message}`);
  } finally {
    go.disabled = false; go.textContent = 'Investigate';
  }
}

function startReplay(runId, sys) {
  reset('replay', sys || 'multi-agent');
  state.runId = runId;
  stop = replay(runId, e => {
    if (e.type === 'run_started' && e.payload.system && e.payload.system !== system) { system = e.payload.system; buildGraph(); }
    onEvent(e);
  }, () => { state.mode = 'replayed'; schedule(); }, speed);
}

async function refreshRuns() {
  const runs = (await listRuns()).filter(r => !r.live && r.verdict);
  const label = r => `${r.scenario || r.incident_id || ''}, ${SYSTEMS[r.system]?.label || r.system || ''}, ${({ conclusive: 'cause found', inconclusive: "can't tell", no_incident: 'no incident' })[r.verdict] || r.verdict}`;
  const option = r => `<option value="${esc(r.run_id)}" data-system="${esc(r.system || '')}">${esc(label(r))}</option>`;
  const recorded = runs.filter(r => r.recorded), mine = runs.filter(r => !r.recorded).slice(0, 60);
  $('replay').innerHTML = '<option value="">Choose a run…</option>'
    + (recorded.length ? `<optgroup label="Recorded with the project">${recorded.map(option).join('')}</optgroup>` : '')
    + (mine.length ? `<optgroup label="Your runs">${mine.map(option).join('')}</optgroup>` : '');
}

async function init() {
  try { const t = localStorage.getItem('theme'); if (t) document.documentElement.dataset.theme = t; } catch {}
  $('theme').addEventListener('click', () => {
    const dark = getComputedStyle(document.documentElement).getPropertyValue('--bg').trim().toLowerCase() === '#1b1a1e';
    document.documentElement.dataset.theme = dark ? 'light' : 'dark';
    try { localStorage.setItem('theme', document.documentElement.dataset.theme); } catch {}
  });
  $('arms').innerHTML = Object.entries(SYSTEMS).map(([key, s]) =>
    `<button type="button" role="radio" data-system="${key}" aria-checked="${key === system}">${s.label}</button>`).join('');
  $('arms').addEventListener('click', e => {
    const b = e.target.closest('button'); if (!b || state.mode === 'live') return;
    system = b.dataset.system; reset('idle', system);
  });
  for (const t of document.querySelectorAll('[role=tab]')) t.addEventListener('click', () => {
    tab = t.dataset.tab;
    for (const o of document.querySelectorAll('[role=tab]')) o.setAttribute('aria-selected', o === t);
    renderFeed();
  });
  $('run-form').addEventListener('submit', investigate);
  $('case').addEventListener('change', () => { if (state.mode === 'idle') renderIncident(); });
  $('replay').addEventListener('change', e => {
    const opt = e.target.selectedOptions[0];
    if (opt.value) startReplay(opt.value, opt.dataset.system);
  });
  const status = await (await fetch('/api/status')).json();
  liveAvailable = status.live; liveReason = status.reason || '';
  if (!liveAvailable) { $('go').disabled = true; $('go').title = liveReason; }
  await loadIcons();
  cases = await listCases();
  const groups = [...new Set(cases.map(c => c.set))];
  $('case').innerHTML = groups.map(g => `<optgroup label="${esc(g)}">${cases.filter(c => c.set === g).map(c =>
    `<option value="${esc(c.name)}">${esc(c.severity)}  ${esc(c.title)} (${esc(c.name)})</option>`).join('')}</optgroup>`).join('');
  $('case').value = cases.some(c => c.name === 'sc-04') ? 'sc-04' : cases[0]?.name;
  reset('idle', system);
  await refreshRuns();
  route();
  addEventListener('hashchange', route);
}

// --- sections: the live console plus the docs, one page --------------------------------------------------------
function showView(id) {
  const views = [...document.querySelectorAll('.view')];
  const target = views.some(v => v.id === id) ? id : (views.some(v => v.id === 'overview') ? 'overview' : 'investigate');
  for (const v of views) v.hidden = v.id !== target;
  for (const a of document.querySelectorAll('#views a'))
    a.dataset.view === target ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current');
  document.body.classList.toggle('on-investigate', target === 'investigate');
}
function route() {
  const hash = decodeURIComponent(location.hash.slice(1));
  if (hash.startsWith('run=')) {  // a recorded or finished run: replay it in the console
    const runId = hash.slice(4), opt = [...$('replay').options].find(o => o.value === runId);
    showView('investigate');
    if (state.runId !== runId) startReplay(runId, opt?.dataset.system);
  } else if (hash && !document.getElementById(hash)?.classList.contains('view') && /\d{8}T|-r\d+$/.test(hash)) {
    location.hash = `run=${hash}`;  // links from before sections existed
  } else {
    showView(hash);
    window.scrollTo(0, 0);
  }
}
init();
