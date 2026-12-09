"""Exploratory, not pre-registered: what the R3 `fork` arm's investigation looked like when it forked, against
fork-checkpoint on the same scenario and repeat (fresh set only). Strata are defined by events inside F's run, after
the arm was assigned, so they describe; they do not test. Defined after the round-3 fresh results were seen.

    cd <run location> && python scripts/fork_diag.py    (reads docs/eval/r3-fresh-{1,2,3} and runs/r3)
"""
import json, collections, statistics, sys
from pathlib import Path
R = Path('runs/r3')
rows = []
for b in ['r3-fresh-1','r3-fresh-2','r3-fresh-3']:
    rows += [json.loads(l) for l in open(f'docs/eval/{b}/grades.jsonl') if l.strip()]
key = lambda r: (r['scenario'], r['run_id'].rsplit('-r',1)[1], r['run_id'].split('-')[2])
by = {(r['system'],)+key(r): r for r in rows}
def ok(h, exp): return exp and h['service']==exp.get('service') and h['category']==exp.get('category')
out = collections.Counter(); stats = collections.defaultdict(list); trans = collections.Counter()
for r in rows:
    if r['system'] != 'fork': continue
    exp = r['expected_root_cause'] if r['expected_verdict']=='conclusive' else None
    c = by.get(('fork-checkpoint',)+key(r)); a = by.get(('single-agent',)+key(r))
    ev = [json.loads(l) for l in open(R/r['run_id']/'events.jsonl')]
    acts = [e for e in ev if e['type']=='agent_activated' and e['payload'].get('forked_from')]
    if not acts:
        out['not fired'] += 1; continue
    seq = acts[0]['seq']
    tc = [e['payload']['usage']['tool_calls'] for e in ev if e['type']=='budget_tick' and e['seq']<seq]
    sc = [e['payload'] for e in ev if e['type']=='scores_updated' and e['seq']<seq]
    hyps = sc[-1]['rows'] if sc else []
    forked = {e['payload']['hypothesis'] for e in acts}
    stats['tool_calls_at_fork'].append(tc[-1] if tc else 0)
    stats['k'].append(len(acts)); stats['budget_each'].append(acts[0]['payload']['query_budget'])
    stats['fork_tool_calls'].append(sum(1 for e in ev if e['type']=='tool_called' and str(e.get('agent','')).startswith('fork-')))
    strict = r['score_strict']; cs = c['score_strict'] if c else None
    if exp is None:
        trans[('no-cause truth', strict, cs)] += 1; continue
    active = [h for h in hyps if h['status']=='active']
    leader = max(active, key=lambda h: h['p']) if active else None
    truth_proposed = any(ok(h,exp) for h in hyps)
    truth_forked = any(ok(h,exp) for h in hyps if h['id'] in forked)
    lead_ok = bool(leader and ok(leader,exp))
    state = 'truth leading' if lead_ok else 'truth forked, not leading' if truth_forked else 'truth proposed, not forked' if truth_proposed else 'truth never proposed'
    trans[(state, strict, cs)] += 1
    out[state] += 1
print('fired breakdown (conclusive truths):', dict(out))
for k,v in stats.items(): print(k, 'median', statistics.median(v), 'mean', round(statistics.fmean(v),1))
print('\nstate | F strict | C strict | n')
for (s,f,c),n in sorted(trans.items(), key=lambda x:(x[0][0],-x[1])): print(f'{s} | {f} | {c} | {n}')
