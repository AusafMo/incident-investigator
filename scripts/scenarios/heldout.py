"""Held-out scenario worlds for the pre-registered final evaluation (docs/EVAL_PROTOCOL.md §3.1-3.3).

    uv run python scripts/scenarios/heldout.py --seed <hex> [--prefix hx]

Writes data/scenarios/hx-01..30 and data/ground_truth/hx-01..30.json. The only author-controlled input is the
fault/difficulty matrix below; the seed (the release tag's SHA) picks every instance: topology, names, timings,
noise, decoys and tool faults. Same seed, byte-identical output.

Each world is a 40-60 service system with:
    - a layered dependency graph over shared infrastructure; the fault's symptoms propagate to callers (attenuated
      30-70%, 0-2 min lag, two hops on tier-1 paths) and alerts usually fire on a symptom service, not the origin
    - per-pod metrics with correlated wobble through shared infrastructure, hourly batch cycles, Poisson log
      traffic, bursty WARN/ERROR noise and 3-5 unrelated "movers" that also step inside the window
    - three days of change history (deploys, flags, Kubernetes object changes), a near-miss deploy on the fault's
      dependency, a change on the symptom service and a change after impact
    - seeded tool faults, and in 20% of worlds one source returning no data for the whole window
"""

import argparse
import hashlib
import json
import math
import random
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from kit import ROOT, Scenario

# --- the pre-registered matrix (the only author-controlled input) ---------------------------------------------
# docs/EVAL_PROTOCOL.md §3.2, amended before any run: its listed counts summed to 25 conclusive; bad_deploy and
# config_change were reduced from 3 to 2 so that 23 + 4 + 3 = 30 as specified.
CONCLUSIVE = {"bad_deploy": 2, "config_change": 2, "feature_flag": 2, "schema_change": 2, "dependency_outage": 2,
              "certificate_expiry": 1, "dns_failure": 1, "clock_skew": 1, "resource_exhaustion": 2, "quota_limit": 2,
              "retry_storm": 1, "data_pipeline_failure": 1, "telemetry_gap": 1, "gc_pause": 1, "noisy_neighbour": 1,
              "code_defect": 1}
NO_INCIDENT, INCONCLUSIVE = 4, 3
DIFFICULTY = {"easy": 6, "medium": 14, "hard": 10}
NO_DATA_SHARE = 0.2
START, END = -90, 45

WORDS = ["ledger", "billing", "checkout", "cart", "catalog", "pricing", "invoice", "payout", "refund", "wallet",
         "loyalty", "coupon", "search", "ranking", "listing", "media", "thumb", "upload", "profile", "session",
         "auth", "consent", "kyc", "fraud", "risk", "notify", "email", "sms", "push", "report", "export", "audit",
         "tax", "fx", "shipping", "routing", "stock", "warehouse", "returns", "booking", "quote", "geo", "address",
         "feed", "inbox", "chat", "review", "rating", "subscription", "plan", "metering", "usage", "settlement"]
SUFFIX = ["svc", "api", "worker", "gw", "engine", "store"]
INFRA = ["kafka-bus", "redis-shared", "pg-main", "object-gw", "dns-core", "mesh-proxy"]
TEAMS = ["commerce", "growth", "identity", "logistics", "platform", "data", "messaging", "risk", "finance"]
NOISE = [("WARN", "upstream {dep} responded slowly ({n} ms), within timeout"),
         ("WARN", "cache miss ratio {n}% above target for prefix {key}"),
         ("ERROR", "retrying request to {dep} after connection reset (attempt 1/3)"),
         ("WARN", "slow query {n} ms on table {key}_archive"),
         ("ERROR", "dropped malformed event from client {key}: missing field 'ts'"),
         ("WARN", "GC pause {n} ms"), ("ERROR", "429 from {dep}; backing off 200 ms"),
         ("WARN", "request body larger than 1 MiB from client {key}; truncated log")]
MOVER = [("ERROR", "export batch {n} timed out writing to {dep}"),
         ("WARN", "consumer group rebalancing; partitions paused on {dep}"),
         ("ERROR", "scheduled reindex job: write to {dep} rejected, queue depth {n}"),
         ("WARN", "cron cleanup holding lock on {key}_jobs for {n} ms")]


def poisson(rng: random.Random, lam: float) -> int:
    limit, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


class World:
    """One scenario under construction: topology, telemetry effects, logs and changes, then the kit writes it."""

    def __init__(self, sid: str, rng: random.Random, verdict: str, category: str | None, difficulty: str, n: int):
        self.sid, self.rng, self.verdict, self.category, self.difficulty = sid, rng, verdict, category, difficulty
        t0 = datetime(2027, 1, 4, tzinfo=UTC) + timedelta(days=rng.randint(0, 120), hours=rng.randint(0, 23))
        self.s = Scenario(sid, t0)
        self.incident_id = f"INC-{6100 + n * 7 + rng.randint(0, 6)}"
        self.effects: dict[tuple[str, str], list[Callable[[float, float], float]]] = {}
        self.objects: list[dict] = []
        self.error_lines: dict[str, int] = {}
        self._deploy_id = rng.randint(3000, 8000)
        self._build_topology()

    # --- topology ------------------------------------------------------------------------------------------
    def _build_topology(self) -> None:
        rng = self.rng
        count = rng.randint(38, 50)
        names = set()
        while len(names) < count:
            names.add(f"{rng.choice(WORDS)}-{rng.choice(SUFFIX)}")
        names = sorted(names)
        rng.shuffle(names)
        self.edge, rest = names[:3], names[3:]
        cut = len(rest) // 2
        self.mid, self.leaf, self.infra = rest[:cut], rest[cut:], list(INFRA)
        self.deps: dict[str, list[str]] = {}
        for e in self.edge:
            self.deps[e] = rng.sample(self.mid, rng.randint(3, 5))
        for i, m in enumerate(self.mid):
            lower = self.mid[i + 1:] + self.leaf
            self.deps[m] = rng.sample(lower, min(len(lower), rng.randint(1, 3))) + rng.sample(self.infra, rng.randint(0, 1))
        for leaf in self.leaf:
            self.deps[leaf] = rng.sample(self.infra, rng.randint(1, 2))
        for i in self.infra:
            self.deps[i] = []
        for m in self.mid:  # every mid service has a caller
            if not self.callers(m):
                self.deps[rng.choice(self.edge)].append(m)
        for leaf in self.leaf:
            if not self.callers(leaf):
                self.deps[rng.choice(self.mid)].append(leaf)
        self.services = self.edge + self.mid + self.leaf + self.infra
        self.tier = {s: 1 if s in self.edge or s in self.infra or rng.random() < 0.3 else 2 for s in self.services}
        self.pods = {s: [f"{s}-{rng.getrandbits(24):06x}-{rng.getrandbits(20):05x}" for _ in range(rng.randint(2, 4))]
                     for s in self.services}
        self.node = {p: f"node-{rng.randint(1, 12)}" for s in self.services for p in self.pods[s]}
        self.base = {s: {"request_rate_rps": rng.uniform(20, 900), "http_error_rate_pct": rng.uniform(0.05, 0.6),
                         "latency_p99_ms": rng.uniform(40, 400), "cpu_util_pct": rng.uniform(15, 55)}
                     for s in self.services}
        self.batch = {s for s in self.services if rng.random() < 0.3}

    def callers(self, svc: str) -> list[str]:
        return sorted(c for c, ds in self.deps.items() if svc in ds)

    def pick_origin(self, layer: str) -> str:
        """A service in `layer` whose callers themselves have callers, so two-hop symptoms exist."""
        pool = {"leaf": self.leaf, "mid": self.mid, "infra": self.infra, "edge": self.edge}[layer]
        good = [s for s in pool if any(self.callers(c) for c in self.callers(s))] or [s for s in pool if self.callers(s)]
        return self.rng.choice(good or pool)

    # --- telemetry effects -------------------------------------------------------------------------------
    def effect(self, svc: str, metric: str, fn: Callable[[float, float], float]) -> None:
        """fn(minute, value) -> new value; applied on top of the baseline."""
        self.effects.setdefault((svc, metric), []).append(fn)

    def step(self, svc: str, metric: str, at: float, factor: float, until: float | None = None) -> None:
        self.effect(svc, metric, lambda m, v: v * factor if m >= at and (until is None or m < until) else v)

    def propagate(self, origin: str, at: float, error_factor: float, latency_factor: float, msg: str) -> list[str]:
        """Symptoms in callers, attenuated per hop; two hops when the path is tier-1. Returns the symptom path."""
        rng, path = self.rng, []
        hop1 = self.callers(origin)[:3]
        for c in hop1:
            att, lag = rng.uniform(0.3, 0.7), rng.uniform(0, 2)
            self.step(c, "http_error_rate_pct", at + lag, 1 + (error_factor - 1) * att)
            self.step(c, "latency_p99_ms", at + lag, 1 + (latency_factor - 1) * att)
            self.burst(c, "ERROR", msg.format(dep=origin), at + lag, END, rng.uniform(0.6, 1.4))
            path.append(c)
            if self.tier[c] == 1 or self.difficulty == "hard":
                for c2 in self.callers(c)[:2]:
                    att2 = att * rng.uniform(0.3, 0.7)
                    self.step(c2, "http_error_rate_pct", at + lag + 1, 1 + (error_factor - 1) * att2)
                    self.step(c2, "latency_p99_ms", at + lag + 1, 1 + (latency_factor - 1) * att2)
                    self.burst(c2, "ERROR", f"request to {c} failed: upstream returned 503", at + lag + 1, END,
                               rng.uniform(0.3, 0.8))
                    if c2 not in path:
                        path.append(c2)
        return path

    def burst(self, svc: str, level: str, message: str, start: float, end: float, per_minute: float) -> None:
        minutes, m = [], start
        while m < end:
            minutes += [m + self.rng.random() for _ in range(poisson(self.rng, per_minute))]
            m += 1
        self.s.log(svc, level, message, sorted(minutes))
        if level in ("ERROR", "WARN"):
            self.error_lines[svc] = self.error_lines.get(svc, 0) + len(minutes)

    def series(self, svc: str, metric: str, base: float) -> None:
        """An extra metric for one service (on every pod), baseline `base`."""
        self.base[svc][metric] = base

    # --- changes ---------------------------------------------------------------------------------------------
    def deploy(self, svc: str, minute: float, files: list[tuple[str, str]], message: str, *, creator: str = "ci-bot",
               success_after: float = 5, description: str = "") -> str:
        """A deploy with a previous release three days earlier, so compare_versions has both refs."""
        rng = self.rng
        prev = f"v{rng.randint(1, 9)}.{rng.randint(0, 40)}.{rng.randint(0, 9)}"
        ref = prev.rsplit(".", 1)[0] + f".{int(prev.rsplit('.', 1)[1]) + 1}"
        if not any(d["service"] == svc for d in self.s.rows["deployments"]):
            self._deploy_id += 1
            old = rng.uniform(-4300, -4000)
            self.s.deployment(self._deploy_id, svc, prev, created=old, creator=creator,
                              statuses=[("queued", old), ("in_progress", old + 1), ("success", old + 6)])
        else:
            prev = [d["ref"] for d in self.s.rows["deployments"] if d["service"] == svc][-1]
            ref = prev.rsplit(".", 1)[0] + f".{int(prev.rsplit('.', 1)[1]) + 1}"
        self._deploy_id += 1
        self.s.deployment(self._deploy_id, svc, ref, created=minute - 1, creator=creator, description=description,
                          statuses=[("queued", minute - 1), ("in_progress", minute), ("success", minute + success_after)])
        self.s.comparison(svc, prev, ref, files, commits=[message])
        return ref

    def k8s(self, kind: str, name: str, before: dict, after: dict, at: float) -> None:
        self.objects.append({"kind": kind, "name": name, "at": self.s.t(START - 4200), "spec": before})
        self.objects.append({"kind": kind, "name": name, "at": self.s.t(at), "spec": after})

    # --- background: what every world has, whatever the fault ---------------------------------------------
    def background(self, protected: set[str]) -> None:
        rng = self.rng
        others = [s for s in self.services if s not in protected]
        harmless = [("src/handlers/list.py", "-    log.debug('listing %s', key)\n+    log.debug('listing %s (page %s)', key, page)"),
                    ("README.md", "-Run `make dev`.\n+Run `make dev` (needs Docker 24+)."),
                    ("src/metrics.py", "-REQUEST_BUCKETS = (5, 10, 25, 50, 100)\n+REQUEST_BUCKETS = (5, 10, 25, 50, 100, 250)"),
                    ("deploy/values.yaml", "-  replicas: 3\n+  replicas: 4"),
                    ("src/i18n/en.json", '-  "empty": "Nothing here"\n+  "empty": "Nothing here yet"')]
        for svc in rng.sample(others, rng.randint(5, 8)):
            for _ in range(rng.randint(1, 2)):
                self.deploy(svc, rng.uniform(-4000, -90), [rng.choice(harmless)], rng.choice(
                    ["Tidy logging", "Bump dependencies", "Copy change", "Scale out ahead of peak", "Add a bucket"]))
        while len(self.s.rows["deployments"]) < 16:  # the protocol's floor of 15 deploys in 72 h, with margin
            self.deploy(rng.choice(others), rng.uniform(-4000, -90), [rng.choice(harmless)], "Routine release")
        for svc in rng.sample(others, rng.randint(4, 6)):
            self.s.flag(f"{svc.split('-')[0]}_{rng.choice(['new_layout', 'async_writes', 'v2_client', 'prefetch'])}",
                        svc, rng.uniform(-4000, -60), rng.choice(["rollout", "enabled"]), rng.choice([10, 25, 50, 100]),
                        note="gradual rollout")
        for svc in rng.sample(others, rng.randint(10, 15)):
            kind = rng.choice(["Deployment", "HorizontalPodAutoscaler", "ConfigMap"])
            if kind == "Deployment":
                r = rng.randint(2, 5)
                self.k8s(kind, svc, {"replicas": r, "image": f"{svc}:{rng.randint(1, 9)}"},
                         {"replicas": r + 1, "image": f"{svc}:{rng.randint(1, 9)}"}, rng.uniform(-4000, -60))
            elif kind == "HorizontalPodAutoscaler":
                r = rng.randint(4, 10)
                self.k8s(kind, svc, {"minReplicas": 2, "maxReplicas": r}, {"minReplicas": 2, "maxReplicas": r + 2},
                         rng.uniform(-4000, -60))
            else:
                self.k8s(kind, f"{svc}-config", {"data": {"LOG_LEVEL": "info", "CACHE_TTL_S": "60"}},
                         {"data": {"LOG_LEVEL": rng.choice(["info", "debug"]), "CACHE_TTL_S": str(rng.choice([60, 90, 120]))}},
                         rng.uniform(-4000, -60))
        for _ in range(rng.randint(2, 3)):
            svc = rng.choice(others)
            self.s.past_incident(f"INC-{rng.randint(3000, 5900)}", f"Elevated latency on {svc}", rng.randint(20, 200),
                                 [svc], f"{svc} latency rose for 30 minutes.",
                                 rng.choice(["Connection pool too small after a traffic peak.",
                                             "A slow query on an unindexed column.", "A noisy batch job on the same node."]))

    def movers(self, avoid: set[str], hard: bool, origin_rate: float) -> list[str]:
        rng = self.rng
        pool = [s for s in self.services if s not in avoid]
        chosen = rng.sample(pool, rng.randint(3, 5))
        for i, svc in enumerate(chosen):
            outranks = hard and i == 0
            start = rng.uniform(1, 4) if outranks else rng.uniform(-20, 15)
            length = 40 if outranks else rng.uniform(8, 25)
            self.step(svc, "http_error_rate_pct", start, rng.uniform(3, 8), start + length)
            self.step(svc, "latency_p99_ms", start, rng.uniform(1.5, 3), start + length)
            level, template = rng.choice(MOVER)
            dep = rng.choice(self.deps[svc] or self.infra)
            rate = origin_rate * rng.uniform(2.0, 2.6) if outranks else rng.uniform(0.8, 2.5)
            self.burst(svc, level, template.format(dep=dep, n=rng.randint(100, 9000), key=svc.split("-")[0]),
                       start, start + length, rate)
        return chosen

    def telemetry(self) -> None:
        """Per-pod metrics, access logs, noise bursts and spans for every service, with the effects applied."""
        rng, s = self.rng, self.s
        wobble = [rng.gauss(0, 0.04) for _ in range(START, END + 1)]  # shared infrastructure, correlated
        for svc in self.services:
            for metric, base in self.base[svc].items():
                for pod in self.pods[svc]:
                    share = 1 / len(self.pods[svc]) if metric == "request_rate_rps" else 1.0
                    jitter = [rng.gauss(0, 0.06) for _ in range(START, END + 1)]

                    def value(m: float, svc=svc, metric=metric, base=base, share=share, jitter=jitter) -> float:
                        i = int(m - START)
                        v = base * share * (1 + wobble[i] + jitter[i])
                        if svc in self.batch and metric in ("cpu_util_pct", "latency_p99_ms") and int(m) % 60 < 6:
                            v *= 1.6
                        for fn in self.effects.get((svc, metric), []):
                            v = fn(m, v)
                        return max(0.0, round(v, 4))

                    s.series(svc, metric, value, start=START, end=END, labels={"pod": pod, "node": self.node[pod]})
            lam = rng.uniform(1.5, 4.5)
            for _ in range(4):
                verb, path = rng.choice(["GET", "POST", "PUT"]), f"/v1/{svc.split('-')[0]}/{rng.choice(['items', 'search', 'status', 'batch'])}"
                self.s.log(svc, "INFO", f"{verb} {path} 200", sorted(
                    m + rng.random() for m in range(START, END) for _ in range(poisson(rng, lam / 4))))
            for _ in range(poisson(rng, 4)):
                level, template = rng.choice(NOISE)
                at, size = rng.uniform(START, END - 3), rng.randint(5, 30)
                msg = template.format(dep=rng.choice(self.deps[svc] or self.infra), n=rng.randint(200, 2400),
                                      key=rng.choice(["sess", "cat", "usr", "ord"]))
                self.s.log(svc, level, msg, sorted(at + rng.uniform(0, 3) for _ in range(size)))
        while len(s.rows["logs"]) < 21_000:  # the protocol's floor of 20k lines, with margin: more access logs
            svc = rng.choice(self.services)
            s.log(svc, "INFO", f"GET /v1/{svc.split('-')[0]}/health 200", sorted(rng.uniform(START, END) for _ in range(200)))
        for svc in rng.sample(self.services, int(len(self.services) * 0.45)):
            for m in range(START, END, 3):
                target = rng.choice(self.deps[svc] or self.infra)
                self.s.span(svc, f"call {target}", m + rng.random(), round(rng.uniform(4, 120), 1), "ok",
                            **{"peer.service": target})

    # --- writing -------------------------------------------------------------------------------------------
    def write(self, truth_extra: dict) -> Path:
        for svc in self.services:
            self.s.service(svc, owner=self.rng.choice(TEAMS), tier=self.tier[svc], depends_on=self.deps[svc],
                           baselines={k: round(v, 2) for k, v in self.base[svc].items()},
                           runbook=self.runbook.get(svc) if hasattr(self, "runbook") else None)
        out = self.s.write()
        (out / "world" / "objects.jsonl").write_text("".join(json.dumps(o) + "\n" for o in self.objects))
        truth_path = ROOT / "ground_truth" / f"{self.sid}.json"
        truth_path.write_text(json.dumps(json.loads(truth_path.read_text()) | truth_extra, indent=2))
        return out


# --- fault templates: one per category ------------------------------------------------------------------------
# Each takes the world and the impact minute (0), plants the fault on an origin, and returns the answer-sheet parts.
# They describe a category's generic mechanism; names, values and timings come from the seed.

def _code_fault(w: World, *, recent: bool) -> dict:
    o, rng = w.pick_origin("mid"), w.rng
    cls = rng.choice(["Invoice", "Quote", "Basket", "Payout", "Session"])
    line = rng.randint(40, 300)
    exc = f"NullPointerException: Cannot invoke \"{cls}.getAmount()\" because \"{cls.lower()}\" is null at {cls}Service.apply({cls}Service.java:{line})"
    diff = (f"@@ -{line - 4},6 +{line - 4},5 @@\n-        {cls} {cls.lower()} = request.get{cls}();\n"
            f"-        if ({cls.lower()} == null) return Response.empty();\n+        {cls} {cls.lower()} = repo.findActive(request.id());")
    when = -rng.uniform(3, 12) if recent else -rng.uniform(2800, 4000)
    ref = w.deploy(o, when, [(f"src/main/java/{cls}Service.java", diff)], f"Load {cls.lower()} from the repository",
                   success_after=rng.uniform(4, 9) if w.difficulty == "hard" else 3)
    trigger = 0 if recent else rng.uniform(-2, 0)
    w.step(o, "http_error_rate_pct", trigger, rng.uniform(15, 40))
    w.burst(o, "ERROR", exc, trigger, END, rng.uniform(2, 4))
    if not recent:
        w.burst(o, "INFO", f"batch of {cls.lower()} records without an active {cls.lower()} entered the queue",
                trigger - 1, trigger + 2, 3)
    path = w.propagate(o, trigger, 8, 1.6, "call to {dep} failed: HTTP 500")
    cat, other = ("bad_deploy", "code_defect") if recent else ("code_defect", "bad_deploy")
    return dict(origin=o, path=path, accept=[(o, other)], key_evidence=[
        {"kind": "config", "contains": "repo.findactive", "service": o, "base": None, "head": ref},
        {"kind": "logs", "contains": "nullpointerexception", "service": o}],
        chain=[cls.lower(), "null", ref.lower() if recent else "repository"],
        notes=f"{'A deploy' if recent else 'A deploy three days earlier'} added an unguarded lookup; "
              f"{'bad_deploy and code_defect' if recent else 'code_defect and bad_deploy'} both describe it.",
        alert=("http_5xx_rate_high", "5xx rate above 5%"))


def t_bad_deploy(w: World) -> dict:
    return _code_fault(w, recent=True)


def t_code_defect(w: World) -> dict:
    return _code_fault(w, recent=False)


def t_config_change(w: World) -> dict:
    o, rng = w.pick_origin("mid"), w.rng
    key, old, new, symptom = rng.choice([
        ("DB_POOL_MAX", 50, 8, "timed out waiting for a connection from the pool after 30000 ms"),
        ("HTTP_CLIENT_TIMEOUT_MS", 3000, 150, "deadline exceeded calling {dep} after 150 ms"),
        ("WORKER_THREADS", 64, 4, "request queue full: 4 workers busy, rejecting request")])
    dep = rng.choice(w.deps[o] or w.infra)
    ref = w.deploy(o, -rng.uniform(2, 8), [("env/production.env", f"-{key}={old}\n+{key}={new}")],
                   f"Tune {key.lower()}", creator="config-bot", description="config rollout")
    w.step(o, "latency_p99_ms", 0, rng.uniform(5, 12))
    w.step(o, "http_error_rate_pct", 0.5, rng.uniform(10, 25))
    w.burst(o, "ERROR", symptom.format(dep=dep), 0, END, rng.uniform(2, 4))
    path = w.propagate(o, 0, 6, 4, "call to {dep} timed out")
    return dict(origin=o, path=path, accept=[], key_evidence=[
        {"kind": "config", "contains": key.lower(), "service": o, "base": None, "head": ref},
        {"kind": "logs", "contains": symptom.split()[0].lower(), "service": o}],
        chain=[key.lower(), str(new), symptom.split()[0].lower()],
        notes="A config value changed in a release; the category is what changed (D-45).",
        alert=("latency_p99_high", "p99 latency above SLO"))


def t_feature_flag(w: World) -> dict:
    o, rng = w.pick_origin("mid"), w.rng
    flag = f"{o.split('-')[0]}_{rng.choice(['smart_pricing', 'batch_lookup', 'new_serializer', 'parallel_fanout'])}"
    w.s.flag(flag, o, -rng.uniform(1, 6), "rollout", 100, note="ramp to everyone")
    w.s.flag(flag, o, -rng.uniform(600, 1400), "rollout", 5, note="canary")
    msg = f"{flag} path: IllegalStateException: response schema v2 missing field 'total'"
    w.step(o, "http_error_rate_pct", 0, rng.uniform(10, 30))
    w.burst(o, "ERROR", msg, 0, END, rng.uniform(2, 4))
    path = w.propagate(o, 0, 7, 1.5, "call to {dep} failed: HTTP 500")
    return dict(origin=o, path=path, accept=[], key_evidence=[
        {"kind": "flags", "contains": flag, "service": o}, {"kind": "logs", "contains": flag, "service": o}],
        chain=[flag, "100", "schema"], notes="A flag ramp to 100% exposed a broken code path; no deploy.",
        alert=("http_5xx_rate_high", "5xx rate above 5%"))


def t_schema_change(w: World) -> dict:
    o, rng = w.pick_origin("mid"), w.rng
    table, col = rng.choice(["orders", "invoices", "accounts", "items"]), rng.choice(["status", "amount_cents", "region"])
    ref = w.deploy(o, -rng.uniform(2, 10), [(f"migrations/0{rng.randint(100, 999)}_rename.sql",
                                             f"+ALTER TABLE {table} RENAME COLUMN {col} TO {col}_v2;")],
                   f"Rename {table}.{col}", description="schema migration")
    readers = w.callers(o) or [rng.choice(w.mid)]
    msg = f'ERROR: column "{col}" of relation "{table}" does not exist'
    for r in readers[:2]:
        w.step(r, "http_error_rate_pct", 0.5, rng.uniform(8, 20))
        w.burst(r, "ERROR", msg, 0.5, END, rng.uniform(1.5, 3))
    w.step(o, "http_error_rate_pct", 0, rng.uniform(3, 8))
    w.burst(o, "ERROR", msg, 0, END, rng.uniform(1, 2))
    path = w.propagate(o, 0.5, 5, 1.3, "call to {dep} failed: HTTP 500")
    return dict(origin=o, path=path, accept=[], key_evidence=[
        {"kind": "config", "contains": "rename column", "service": o, "base": None, "head": ref},
        {"kind": "logs", "contains": "does not exist", "service": o}],
        chain=[table, col, "does not exist"], notes="A migration renamed a column readers still use.",
        alert=("http_5xx_rate_high", "5xx rate above 5%"))


def t_dependency_outage(w: World) -> dict:
    o, rng = w.pick_origin(rng_layer := w.rng.choice(["leaf", "infra"])), w.rng
    w.step(o, "http_error_rate_pct", 0, rng.uniform(40, 90))
    w.step(o, "request_rate_rps", 0, rng.uniform(0.05, 0.3))
    w.burst(o, "ERROR", f"{o}: upstream provider unavailable: connect ECONNREFUSED 10.{rng.randint(0, 255)}.{rng.randint(0, 255)}.7:443",
            0, END, rng.uniform(2, 4))
    path = w.propagate(o, 0.3, 10, 3, "call to {dep} failed: 503 Service Unavailable")
    return dict(origin=o, path=path, accept=[], key_evidence=[
        {"kind": "logs", "contains": "econnrefused", "service": o},
        {"kind": "metrics", "contains": "http_error_rate_pct", "service": o}],
        chain=[o, "unavailable", "503"], notes=f"{o} ({rng_layer}) stopped serving; callers only show symptoms.",
        alert=("http_5xx_rate_high", "5xx rate above 5%"))


def t_certificate_expiry(w: World) -> dict:
    o, rng = w.pick_origin("leaf"), w.rng
    w.objects.append({"kind": "Secret", "name": f"{o}-tls", "at": w.s.t(START - 4200),
                      "spec": {"keys": ["tls.crt", "tls.key"], "notAfter": w.s.t(0)}})
    msg = f"x509: certificate has expired or is not yet valid: current time is after {w.s.t(0)} (host {o})"
    for c in w.callers(o)[:3]:
        w.burst(c, "ERROR", msg, 0, END, rng.uniform(2, 3))
    w.step(o, "request_rate_rps", 0, 0.1)
    path = w.propagate(o, 0, 8, 1.2, "TLS handshake with {dep} failed")
    return dict(origin=o, path=path, accept=[], key_evidence=[
        {"kind": "logs", "contains": "certificate has expired", "service": path[0] if path else o},
        {"kind": "config", "contains": "notafter", "object": ("Secret", f"{o}-tls")}],
        chain=["certificate", "expired", o], notes="The server certificate of the origin expired at impact.",
        alert=("http_5xx_rate_high", "5xx rate above 5%"))


def t_dns_failure(w: World) -> dict:
    o, rng = "dns-core", w.rng
    victim = rng.choice([s for s in w.leaf if w.callers(s)])
    w.k8s("ConfigMap", "dns-core-zone", {"data": {f"{victim}.internal": f"10.0.{rng.randint(1, 250)}.{rng.randint(1, 250)}",
                                                   "pg-main.internal": "10.0.9.4"}},
          {"data": {"pg-main.internal": "10.0.9.4"}}, -rng.uniform(1, 5))
    msg = f"lookup {victim}.internal on 10.96.0.10:53: no such host"
    for c in w.callers(victim)[:3]:
        w.burst(c, "ERROR", msg, 0, END, rng.uniform(2, 3))
    w.step(victim, "request_rate_rps", 0, 0.05)
    path = w.propagate(victim, 0, 8, 1.3, "could not resolve {dep}")
    return dict(origin=o, path=path, accept=[(o, "config_change")], key_evidence=[
        {"kind": "config", "contains": f"{victim}.internal", "changes": "ConfigMap"},
        {"kind": "logs", "contains": "no such host", "service": w.callers(victim)[0]}],
        chain=["dns", victim, "no such host"],
        notes=f"A zone edit on dns-core removed {victim}'s record; dns_failure, or config_change on dns-core.",
        alert=("http_5xx_rate_high", "5xx rate above 5%"))


def t_clock_skew(w: World) -> dict:
    o, rng = w.pick_origin("mid"), w.rng
    skew = rng.randint(90, 400)
    w.series(o, "clock_offset_ms", 2)
    w.step(o, "clock_offset_ms", -rng.uniform(1, 4), skew * 1000 / 2)
    w.burst(o, "WARN", "chrony: no selectable time sources; clock running free", -4, END, 0.3)
    for c in w.callers(o)[:3]:
        w.burst(c, "ERROR", f"token from {o} rejected: iat is {skew} s in the future", 0, END, rng.uniform(1.5, 3))
    path = w.propagate(o, 0, 6, 1.1, "auth with {dep} rejected")
    return dict(origin=o, path=path, accept=[], key_evidence=[
        {"kind": "metrics", "contains": "clock_offset_ms", "service": o},
        {"kind": "logs", "contains": "in the future", "service": w.callers(o)[0]}],
        chain=["clock", "future", o], notes="The origin's clock drifted; tokens it issues look future-dated.",
        alert=("auth_failures_high", "token validation failures above 2%"))


def t_resource_exhaustion(w: World) -> dict:
    o, rng = w.pick_origin("leaf"), w.rng
    limit = rng.choice([512, 1024, 2048])
    w.series(o, "memory_working_set_mib", limit * 0.55)
    w.effect(o, "memory_working_set_mib", lambda m, v: v if m < -15 else min(limit * 0.99, v * (1 + (m + 15) / 20)))
    w.series(o, "container_restarts", 0)
    w.effect(o, "container_restarts", lambda m, v: max(0.0, (m - 0) // 4 + 1) if m >= 0 else 0)
    w.k8s("Deployment", o, {"replicas": 3, "resources": {"limits": {"memory": f"{limit}Mi"}}},
          {"replicas": 3, "resources": {"limits": {"memory": f"{limit}Mi"}}}, -4100)
    w.burst(o, "ERROR", f"container {o} OOMKilled (limit {limit}Mi); restarting", 0, END, 0.4)
    w.burst(o, "WARN", f"processing payload of {rng.randint(40, 90)} MB exceeds the usual 5 MB", -15, END, 1.0)
    w.step(o, "http_error_rate_pct", 0, rng.uniform(10, 25))
    path = w.propagate(o, 0.5, 6, 2, "call to {dep} failed: connection reset")
    return dict(origin=o, path=path, accept=[], key_evidence=[
        {"kind": "metrics", "contains": "memory_working_set_mib", "service": o},
        {"kind": "logs", "contains": "oomkilled", "service": o}],
        chain=["memory", "oomkilled", "payload"], notes="Larger payloads drove memory to the limit; no change.",
        alert=("http_5xx_rate_high", "5xx rate above 5%"))


def t_quota_limit(w: World) -> dict:
    o, rng = w.pick_origin(w.rng.choice(["leaf", "infra"])), w.rng
    w.series(o, "quota_used_pct", 72)
    w.effect(o, "quota_used_pct", lambda m, v: v if m < -20 else min(100.0, v + (m + 20) * 1.6))
    msg = f"429 Too Many Requests from {o}: write quota exceeded for project {rng.choice(['prod', 'main', 'eu-1'])}"
    for c in w.callers(o)[:3]:
        w.burst(c, "ERROR", msg, 0, END, rng.uniform(1.5, 3))
    w.step(o, "http_error_rate_pct", 0, rng.uniform(20, 40))
    w.s.ticket(f"SUP-{rng.randint(7000, 7999)}", "Uploads failing since the latest release",
               "Customers say uploads fail since yesterday's release.", 6, ["support"])
    path = w.propagate(o, 0, 6, 1.4, "call to {dep} failed: 429")
    return dict(origin=o, path=path, accept=[], key_evidence=[
        {"kind": "metrics", "contains": "quota_used_pct", "service": o},
        {"kind": "logs", "contains": "quota exceeded", "service": w.callers(o)[0]}],
        chain=["quota", "429", o], notes="Organic growth reached a hard quota; the ticket blames a release.",
        alert=("http_5xx_rate_high", "error rate above 5%"))


def t_retry_storm(w: World) -> dict:
    rng = w.rng
    target = w.pick_origin("leaf")
    o = w.callers(target)[0]
    ref = w.deploy(o, -rng.uniform(30, 90), [("src/client/retry.py", "-RETRY = Retry(attempts=3, backoff_ms=200)\n+RETRY = Retry(attempts=8, backoff_ms=0)")],
                   "Retry harder on transient errors")
    w.step(target, "http_error_rate_pct", -1, 3, 1)  # the brief blip that starts it
    w.step(target, "request_rate_rps", 0, rng.uniform(6, 12))
    w.step(target, "latency_p99_ms", 0, rng.uniform(5, 10))
    w.step(target, "http_error_rate_pct", 1, rng.uniform(15, 30))
    w.burst(o, "WARN", f"retrying call to {target} (attempt 8/8, backoff 0 ms)", 0, END, rng.uniform(4, 6))
    w.burst(target, "ERROR", "request queue saturated; shedding load", 1, END, rng.uniform(2, 3))
    w.step(o, "request_rate_rps", 0, 1.05)
    path = w.propagate(target, 1, 6, 3, "call to {dep} failed: 503")
    return dict(origin=o, path=path, accept=[], key_evidence=[
        {"kind": "logs", "contains": "backoff 0 ms", "service": o},
        {"kind": "config", "contains": "backoff_ms=0", "service": o, "head": ref},
        {"kind": "metrics", "contains": "request_rate_rps", "service": target}],
        chain=["retry", "backoff", target],
        notes=f"{o}'s zero-backoff retries amplified a blip on {target} into overload; {target} is the symptom.",
        alert=("http_5xx_rate_high", "5xx rate above 5%"))


def t_data_pipeline_failure(w: World) -> dict:
    o, rng = f"{w.rng.choice(WORDS)}-etl", w.rng
    w.services.append(o)
    w.deps[o] = rng.sample(w.infra, 2)
    consumer = rng.choice(w.mid)
    w.deps[consumer].append(o)
    w.tier[o], w.pods[o] = 2, [f"{o}-{rng.getrandbits(24):06x}-{rng.getrandbits(20):05x}"]
    w.node[w.pods[o][0]] = "node-3"
    w.base[o] = {"request_rate_rps": 5, "http_error_rate_pct": 0.1, "latency_p99_ms": 50, "cpu_util_pct": 30}
    w.series(o, "freshness_lag_s", 60)
    w.effect(o, "freshness_lag_s", lambda m, v: v if m < -40 else v + (m + 40) * 60)
    w.step(o, "cpu_util_pct", -40, 0.05)
    w.burst(o, "WARN", "watermark has not advanced; waiting on partition 7 offset", -40, END, 0.5)
    w.burst(consumer, "WARN", f"serving stale index from {o} (age > 30 min)", 0, END, rng.uniform(1.5, 2.5))
    w.step(consumer, "http_error_rate_pct", 0, rng.uniform(2, 4))
    path = [consumer] + w.callers(consumer)[:2]
    return dict(origin=o, path=path, accept=[], key_evidence=[
        {"kind": "metrics", "contains": "freshness_lag_s", "service": o},
        {"kind": "logs", "contains": "watermark", "service": o}],
        chain=["pipeline", "stale", "watermark"], notes="The pipeline stalled silently 40 minutes before symptoms.",
        alert=("stale_results_high", "search results older than 30 minutes"))


def t_telemetry_gap(w: World) -> dict:
    o, rng = w.pick_origin("mid"), w.rng
    ref = w.deploy(o, -rng.uniform(3, 10), [("deploy/values.yaml", '-  METRICS_PORT: "9102"\n+  # METRICS_PORT removed (unused?)')],
                   "Remove unused port")
    for metric in list(w.base[o]):
        w.effect(o, metric, lambda m, v: 0.0 if m >= 0 else v)
    w.burst(o, "ERROR", "metrics exporter not listening: connect to :9102 refused", 0, END, 0.6)
    w.burst("mesh-proxy", "WARN", f"scrape of {o}:9102 failed: connection refused", 0, END, 1.0)
    return dict(origin=o, path=[], accept=[(o, "config_change")], key_evidence=[
        {"kind": "config", "contains": "metrics_port", "service": o, "base": None, "head": ref},
        {"kind": "logs", "contains": "exporter not listening", "service": o}],
        chain=["exporter", "9102", "scrape"], notes="Dashboards went flat because the exporter stopped; traffic was fine.",
        alert=("absent_metrics", f"no samples from {o} for 5 minutes"))


def t_gc_pause(w: World) -> dict:
    o, rng = w.pick_origin("mid"), w.rng
    w.series(o, "gc_pause_ms_p99", 40)
    w.step(o, "gc_pause_ms_p99", -2, rng.uniform(40, 90))
    w.step(o, "latency_p99_ms", 0, rng.uniform(6, 15))
    w.burst(o, "WARN", f"GC pause (G1 Evacuation Pause) {rng.randint(2500, 6000)} ms; heap {rng.randint(92, 99)}% after collection",
            0, END, rng.uniform(1, 2))
    path = w.propagate(o, 0, 3, 5, "call to {dep} timed out")
    return dict(origin=o, path=path, accept=[(o, "resource_exhaustion")], key_evidence=[
        {"kind": "metrics", "contains": "gc_pause_ms_p99", "service": o},
        {"kind": "logs", "contains": "gc pause", "service": o}],
        chain=["gc", "heap", "pause"], notes="Long GC pauses from heap pressure; resource_exhaustion is also defensible.",
        alert=("latency_p99_high", "p99 latency above SLO"))


def t_noisy_neighbour(w: World) -> dict:
    rng = w.rng
    victim = w.pick_origin("mid")
    o = f"{rng.choice(WORDS)}-batch"
    w.services.append(o)
    w.deps[o], w.tier[o] = ["pg-main"], 3
    shared = w.node[w.pods[victim][0]]
    w.pods[o] = [f"{o}-{rng.getrandbits(24):06x}-{rng.getrandbits(20):05x}"]
    w.node[w.pods[o][0]] = shared
    w.base[o] = {"request_rate_rps": 2, "http_error_rate_pct": 0.1, "latency_p99_ms": 900, "cpu_util_pct": 10}
    w.step(o, "cpu_util_pct", -1, 9.5)
    w.burst(o, "INFO", "monthly reconciliation run started: 48 worker threads", -1, 0, 2)
    w.series(victim, "cpu_throttled_pct", 2)
    w.step(victim, "cpu_throttled_pct", 0, rng.uniform(20, 35))
    w.step(victim, "latency_p99_ms", 0, rng.uniform(4, 8))
    w.burst(victim, "WARN", f"cpu steal {rng.randint(35, 60)}% on {shared}", 0, END, 0.8)
    path = [victim] + w.propagate(victim, 0.5, 2, 3, "call to {dep} slow")
    return dict(origin=o, path=path, accept=[], key_evidence=[
        {"kind": "metrics", "contains": "cpu_util_pct", "service": o},
        {"kind": "logs", "contains": "cpu steal", "service": victim}],
        chain=["node", "cpu", o], notes=f"{o} shares {shared} with {victim} and starved it of CPU.",
        alert=("latency_p99_high", "p99 latency above SLO"))


def t_no_incident(w: World) -> dict:
    o, rng = w.pick_origin("mid"), w.rng
    reason, factor = rng.choice([
        ("Month-end close drives 4-6x request rate for about 40 minutes; p99 up to 3x baseline is expected and "
         "within SLO.", 5),
        ("The weekly marketing send triples traffic for 30 minutes; autoscaling absorbs it within SLO.", 3),
        ("A planned failover drill moves traffic between zones; brief latency up to 2x is expected.", 2),
        ("Cache warm-up after the planned nightly restart raises p99 for 20 minutes; within SLO.", 2)])
    w.runbook = {o: reason}
    w.step(o, "request_rate_rps", 0, factor)
    w.step(o, "latency_p99_ms", 0, min(factor, 3) * 0.9, 35)
    w.step(o, "cpu_util_pct", 0, 1.6, 35)
    w.burst(o, "INFO", "scheduled job window open; scaling workers", 0, 35, 1.0)
    return dict(origin=None, path=[o], accept=[], key_evidence=[
        {"kind": "metrics", "contains": "request_rate_rps", "service": o},
        {"kind": "context", "contains": reason.split()[0].lower(), "service": o}],
        chain=[], notes="Expected, documented load; no SLO breach.", alert=("request_rate_high", "request rate 3x baseline"),
        alert_service=o)


def t_inconclusive(w: World) -> dict:
    o, rng = w.pick_origin("mid"), w.rng
    dep = rng.choice(w.deps[o] or w.infra)
    w.step(o, "http_error_rate_pct", 0, rng.uniform(6, 12))
    w.step(dep, "latency_p99_ms", -1, rng.uniform(1.3, 1.8))
    w.k8s("ConfigMap", f"{o}-config", {"data": {"FEATURE_SET": "a", "RETRIES": "3"}},
          {"data": {"FEATURE_SET": "b", "RETRIES": "3"}}, -rng.uniform(20, 50))
    w.s.fault("logs", "no_data")
    return dict(origin=None, path=[o] + w.callers(o)[:1], accept=[], key_evidence=[
        {"kind": "metrics", "contains": "http_error_rate_pct", "service": o}],
        chain=[], notes=f"Errors on {o} fit both a config change on {o} and a slow {dep}; logs, the only source that "
                        f"separates them, return no data.",
        alert=("http_5xx_rate_high", "5xx rate above 3%"), missing=["logs", "query_logs", o, dep])


TEMPLATES = {name[2:]: fn for name, fn in globals().items() if name.startswith("t_")}


def build(sid: str, n: int, verdict: str, category: str | None, difficulty: str, no_data: bool, seed: str) -> Path:
    rng = random.Random(f"{seed}:{sid}")
    w = World(sid, rng, verdict, category, difficulty, n)
    spec = TEMPLATES[category if verdict == "conclusive" else verdict](w)
    origin, path = spec["origin"], [p for p in spec["path"] if p != spec["origin"]]
    if difficulty == "easy" or not path:
        alert_svc = spec.get("alert_service") or origin or path[0]
    elif difficulty == "hard" and len(path) > 1:
        alert_svc = path[-1]
    else:
        alert_svc = path[0]
    # Decoys: a near-miss deploy on a dependency of the origin, a change on the symptom service, one after impact.
    anchor = origin or path[0]
    near = rng.choice(w.deps.get(anchor) or w.infra)
    old, new = rng.choice([(2000, 2500), (30, 40), (100, 120)])
    w.deploy(near, -rng.uniform(10, 25), [("config/client.yaml", f"-  timeout_ms: {old}\n+  timeout_ms: {new}")],
             "Loosen client timeout slightly")
    w.s.flag(f"{alert_svc.split('-')[0]}_compact_cards", alert_svc, -rng.uniform(30, 120), "rollout", 50, note="ui tweak")
    after = rng.choice(w.callers(anchor) or w.edge)
    w.deploy(after, rng.uniform(5, 15), [("src/handlers/health.py", "-    return 200\n+    return 200  # liveness")],
             "Health check comment")
    protected = {s for s in [origin, alert_svc, near, after, *path] if s}
    w.background(protected)
    origin_rate = max(1.0, w.error_lines.get(origin or path[0], 60) / (END + 1))
    movers = w.movers(protected, difficulty == "hard", origin_rate)
    # Tool faults: 1-3 transient rules for everyone, plus a whole-source NO_DATA in a fifth of the worlds.
    key_sources = {"metrics": "metrics", "logs": "logs", "config": "compare", "flags": "flags", "deploys": "deploys"}
    used = {key_sources.get(k["kind"]) for k in spec["key_evidence"]}
    options = [("metrics", "rate_limited", {"times": 1}), ("logs", "timeout", {"times": 1, "svc": anchor}),
               ("traces", "partial", {"coverage": 0.6}), ("deploys", "server_error", {"times": 2})]
    for source, kind, kw in rng.sample(options, rng.randint(1, 3)):
        w.s.fault(source, kind, **kw)
    if no_data and verdict != "inconclusive":
        w.s.fault(rng.choice([s for s in ("traces", "tickets", "incidents") if s not in used]), "no_data")
    w.telemetry()
    first_alert = 1 + rng.uniform(0, 3)
    alerts = [{"name": spec["alert"][0], "service": alert_svc, "minute": first_alert, "summary": spec["alert"][1]}]
    for p in [x for x in path if x != alert_svc][:2]:
        alerts.append({"name": "error_rate_elevated", "service": p, "minute": first_alert + rng.uniform(0.5, 3),
                       "summary": "error rate above baseline"})
    w.s.set_incident(id=w.incident_id, title=f"Elevated {spec['alert'][0].split('_')[0]} on {alert_svc}",
                     severity="SEV3" if verdict == "no_incident" else "SEV2", impact_minute=0,
                     declared_minute=rng.uniform(5, 9), services=[a["service"] for a in alerts],
                     description=f"Alerts on {alert_svc}: {spec['alert'][1]}. Users report "
                                 f"{rng.choice(['slow pages', 'failed requests', 'errors in the app'])}.",
                     alerts=alerts)
    if verdict == "conclusive":
        w.s.answer(verdict="conclusive", service=origin, category=category, accept=spec["accept"],
                   chain_keywords=spec["chain"], key_evidence=spec["key_evidence"], notes=spec["notes"])
    elif verdict == "no_incident":
        w.s.answer(verdict="no_incident", key_evidence=spec["key_evidence"], notes=spec["notes"])
    else:
        w.s.answer(verdict="inconclusive", key_evidence=spec["key_evidence"], notes=spec["notes"],
                   missing_evidence_keywords=spec["missing"])
    return w.write({"difficulty": difficulty, "template": category or verdict, "origin": origin,
                    "first_alert_service": alert_svc, "movers": movers, "near_miss": near, "post_impact_change": after,
                    "no_data": no_data or verdict == "inconclusive"})


def plan(seed: str) -> list[tuple[str, str | None, str, bool]]:
    """(verdict, category, difficulty, no_data) for each of the 30 worlds, in id order."""
    rng = random.Random(f"{seed}:plan")
    cases = [("conclusive", c) for c, k in CONCLUSIVE.items() for _ in range(k)]
    cases += [("no_incident", None)] * NO_INCIDENT + [("inconclusive", None)] * INCONCLUSIVE
    rng.shuffle(cases)
    levels = [d for d, k in DIFFICULTY.items() for _ in range(k)]
    rng.shuffle(levels)
    rows = [[v, c, d, v == "inconclusive"] for (v, c), d in zip(cases, levels, strict=True)]
    want = round(NO_DATA_SHARE * len(rows)) - sum(r[3] for r in rows)
    hard = [r for r in rows if r[2] == "hard" and r[0] == "conclusive"]
    for r in (hard + [r for r in rows if r[0] == "conclusive" and r not in hard])[:max(want, 0)]:
        r[3] = True
    return [tuple(r) for r in rows]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", required=True, help="Hex seed: the release tag's commit SHA")
    parser.add_argument("--prefix", default="hx")
    args = parser.parse_args()
    for i, (verdict, category, difficulty, no_data) in enumerate(plan(args.seed), start=1):
        sid = f"{args.prefix}-{i:02d}"
        out = build(sid, i, verdict, category, difficulty, no_data, args.seed)
        print(f"{sid}: {out.relative_to(ROOT.parent)}")
    digest = hashlib.sha256()
    for path in sorted((ROOT / "ground_truth").glob(f"{args.prefix}-*.json")):
        digest.update(path.read_bytes())
    print(f"answer sheets sha256: {digest.hexdigest()}")


if __name__ == "__main__":
    main()
