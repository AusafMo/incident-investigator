"""Domain operations on the knowledge store: three collections, a sync step, and the run write-back.

    services        catalogue: owner, tier, repo, dependencies, baselines, SLO, runbook
    investigations  past incidents and finished runs: symptoms, root cause, key facts, actions, status
    lessons         short reusable notes per service, written by the reporter after a run

`sync_from_world` stands in for the knowledge-sync integration (catalogue, CODEOWNERS, runbook repos) that a
production deployment would run continuously. Here it upserts the scenario's system context and history.
"""

from datetime import UTC, datetime
from typing import Any

from incident_investigator.infrastructure.knowledge.store import KnowledgeStore

SERVICES, INVESTIGATIONS, LESSONS = "services", "investigations", "lessons"
SEARCH_FIELDS = ["title", "symptom", "summary", "root_cause.text", "key_facts", "services"]


class KnowledgeBase:
    def __init__(self, store: KnowledgeStore) -> None:
        self.store = store

    # --- sync (knowledge-sync stub) --------------------------------------------------------------
    async def sync_from_world(self, world) -> None:
        ctx = world.context
        for s in ctx.services:
            await self.store.update_one(SERVICES, {"_id": s.name}, {"$set": {
                "name": s.name, "owner": s.owner, "tier": s.tier, "repo": s.repo, "depends_on": list(s.depends_on),
                "baselines": ctx.baselines.get(s.name, {}), "slo": ctx.slos.get(s.name),
                "runbook": ctx.runbooks.get(s.name), "synced_at": _now(), "source": "system-context snapshot"}},
                upsert=True)
        for inc in world.incidents:
            await self.store.update_one(INVESTIGATIONS, {"_id": inc.id}, {"$set": {
                "incident_id": inc.id, "title": inc.title, "date": inc.date.isoformat(), "services": inc.services,
                "symptom": inc.summary, "summary": inc.summary,
                "root_cause": {"text": inc.root_cause, "service": None, "category": None},
                "key_facts": [], "actions": [], "status": "historical", "source": "postmortem archive"}}, upsert=True)

    # --- reads -----------------------------------------------------------------------------------
    async def service(self, name: str) -> dict | None:
        return await self.store.find_one(SERVICES, {"_id": name})

    async def topology(self, service: str, depth: int = 1) -> list[dict]:
        all_services = await self.store.find(SERVICES, limit=10_000)
        names, frontier = {service}, {service}
        for _ in range(max(1, depth)):
            nxt = set()
            for s in all_services:
                if s["name"] in frontier:
                    nxt |= set(s.get("depends_on", []))
                if frontier & set(s.get("depends_on", [])):
                    nxt.add(s["name"])
            frontier, names = nxt - names, names | nxt
        return [s for s in all_services if s["name"] in names]

    async def similar(self, query: str, service: str | None = None, limit: int = 5) -> list[dict]:
        found = await self.store.search(INVESTIGATIONS, query, fields=SEARCH_FIELDS, limit=limit * 2)
        if service:  # same-service incidents first, then the rest by relevance
            found.sort(key=lambda d: (service not in d.get("services", []), -d.get("_score", 0)))
        return found[:limit]

    async def lessons(self, service: str, limit: int = 5) -> list[dict]:
        return await self.store.find(LESSONS, {"service": service}, limit=limit)

    # --- write-back ------------------------------------------------------------------------------
    async def record_run(self, report, *, run_id: str, system: str, critic_approved: bool,
                         services: list[str], title: str) -> None:
        rc = report.root_cause
        known = report.verdict == "conclusive" and critic_approved and rc is not None
        await self.store.update_one(INVESTIGATIONS, {"_id": report.incident_id}, {"$set": {
            "incident_id": report.incident_id, "title": title, "date": _now(), "services": services,
            "symptom": title, "summary": report.summary, "verdict": str(report.verdict),
            "root_cause": ({"text": " -> ".join(rc.causal_chain), "service": rc.service, "category": str(rc.category)}
                           if rc else {"text": "", "service": None, "category": None}),
            "key_facts": [f.claim for f in report.facts[:8]], "actions": [a.action for a in report.actions],
            "status": "known_cause" if known else "open", "run_id": run_id, "system": system,
            "source": "investigation"}}, upsert=True)
        for lesson in report.lessons:
            await self.store.insert_one(LESSONS, {"service": lesson.service, "lesson": lesson.lesson, "run_id": run_id,
                                                  "incident_id": report.incident_id, "created_at": _now()})


def _now() -> str:
    return datetime.now(UTC).isoformat()


def describe_investigation(doc: dict[str, Any]) -> str:
    rc = doc.get("root_cause") or {}
    cause = rc.get("text") or "unknown"
    tag = {"known_cause": "confirmed", "open": "unresolved", "historical": "postmortem"}.get(doc.get("status"), "")
    return (f"{doc.get('incident_id')} ({str(doc.get('date', ''))[:10]}, {', '.join(doc.get('services', []))}, {tag}) "
            f"{doc.get('title')}: root cause: {cause}")
