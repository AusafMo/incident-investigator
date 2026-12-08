"""Domain operations on the knowledge store: three collections, a sync step, and the run write-back.

    services        catalogue: owner, tier, repo, dependencies, baselines, SLO, runbook
    investigations  past incidents and finished runs: symptoms, root cause, key facts, actions, status
    lessons         short reusable notes per service, written by the reporter after a run

Human feedback (`record_feedback`) adds its own `investigations` documents, tagged so agents can tell a cause a
person confirmed or corrected from one a run only proposed.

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

    async def sync_from_catalog(self, catalog) -> None:
        """Upsert the service catalogue (services.yaml) into the services collection."""
        for s in catalog.services:
            await self.store.update_one(SERVICES, {"_id": s.name}, {"$set": {
                "name": s.name, "owner": s.owner, "tier": s.tier, "repo": s.repo, "depends_on": list(s.depends_on),
                "baselines": dict(s.baselines), "slo": s.slo, "runbook": s.runbook, "synced_at": _now(),
                "source": "service catalogue"}}, upsert=True)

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

    # --- human feedback --------------------------------------------------------------------------
    async def record_feedback(self, *, run_id: str, incident: dict[str, Any], report: dict[str, Any],
                              verdict: str, actual_cause: dict[str, Any] | None, by: str | None) -> str:
        """Write what a human confirmed or corrected; returns the action taken.

        One document per run (`feedback:<run_id>`), apart from the run's own write-back, so a later run on the same
        incident never overwrites a human's answer. Feedback that names no cause (a "wrong" or "partly" with no actual
        cause, or "correct" on a run that named none) teaches nothing new: it only marks this run's earlier entries as
        disputed, so a stale confirmation cannot keep steering later runs.
        """
        doc_id = f"feedback:{run_id}"
        rc = report.get("root_cause")
        if verdict in ("wrong", "partly") and actual_cause:
            status, action = "human_corrected", "corrected"
            category, note = str(actual_cause["category"]), actual_cause.get("note") or ""
            cause = {"text": f"{category} in {actual_cause['service']}" + (f": {note}" if note else ""),
                     "service": actual_cause["service"], "category": category}
        elif verdict == "correct" and report.get("verdict") == "conclusive" and rc:
            status, action = "human_confirmed", "confirmed"
            cause = {"text": " -> ".join(rc.get("causal_chain", [])), "service": rc["service"], "category": rc["category"]}
        else:
            # Nothing to learn. An earlier human answer for this run is withdrawn, and a "wrong" run's own entry
            # is marked, so neither keeps steering later runs.
            disputed = await self.store.update_one(INVESTIGATIONS, {"_id": doc_id}, {"$set": {"status": "disputed"}})
            if verdict != "correct":
                disputed += await self.store.update_one(INVESTIGATIONS, {"run_id": run_id, "source": "investigation"},
                                                        {"$set": {"status": "disputed"}})
            return "disputed" if disputed else "none"
        services = list(dict.fromkeys([*incident.get("affected_services", []), cause["service"]]))
        if action == "corrected":  # the run's own summary and facts argued for the wrong cause; keep only the verdict
            said = f"{rc['category']} in {rc['service']}" if rc else "no cause"
            summary, facts = f"Corrected by a human: the investigation said {said}; the actual cause was {cause['text']}.", []
        else:
            summary, facts = report.get("summary", ""), [f["claim"] for f in report.get("facts", [])[:8]]
        await self.store.update_one(INVESTIGATIONS, {"_id": doc_id}, {"$set": {
            "incident_id": incident.get("id") or report.get("incident_id"), "title": incident.get("title", ""),
            "date": _now(), "services": services, "symptom": incident.get("title", ""), "summary": summary,
            "root_cause": cause, "status": status, "run_id": run_id, "source": "human feedback",
            "feedback_verdict": verdict, "confirmed_by": by or "unknown",
            "model_root_cause": ({"service": rc["service"], "category": rc["category"]} if rc else None),
            "key_facts": facts}}, upsert=True)
        if action == "corrected":  # the run's own entry named the wrong cause
            await self.store.update_one(INVESTIGATIONS, {"run_id": run_id, "source": "investigation"},
                                        {"$set": {"status": "disputed"}})
        return action


def _now() -> str:
    return datetime.now(UTC).isoformat()


def describe_investigation(doc: dict[str, Any]) -> str:
    rc = doc.get("root_cause") or {}
    cause = rc.get("text") or "unknown"
    tag = {"known_cause": "concluded by an earlier run, not checked by a human", "open": "unresolved", "historical": "postmortem",
           "human_confirmed": "confirmed by a human", "human_corrected": "corrected by a human",
           "disputed": "marked wrong by a human"}.get(doc.get("status"), "")
    return (f"{doc.get('incident_id')} ({str(doc.get('date', ''))[:10]}, {', '.join(doc.get('services', []))}, {tag}) "
            f"{doc.get('title')}: root cause: {cause}")
