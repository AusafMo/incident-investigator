"""The daily review: what the investigator did over a recent window, from the run logs alone.

    investigator review --since 24h [--post]

Counts by verdict, inconclusive runs, runs a human marked wrong or partly right, data sources that kept failing or
kept returning nothing, and cost. Scheduling is the operator's (cron, a Kubernetes CronJob, compose); see
docs/FEEDBACK.md.
"""

import asyncio
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from incident_investigator.config import Settings
from incident_investigator.infrastructure.connectors.notify.slack import SlackNotifier
from incident_investigator.infrastructure.delivery import review_route
from incident_investigator.infrastructure.run_store import read_events, read_feedback

# A source is flagged when it failed this often in the window, or returned nothing on at least this many calls
# and on at least this share of them. Some empty answers are normal (a quiet log stream is evidence too).
FAILURES_TO_FLAG = 2
NO_DATA_CALLS_TO_FLAG, NO_DATA_SHARE_TO_FLAG = 3, 0.6


def parse_since(text: str) -> timedelta:
    m = re.fullmatch(r"\s*(\d+)\s*([mhdw])\s*", text)
    if not m:
        raise ValueError(f"not a duration: {text!r} (use e.g. 90m, 24h, 7d, 2w)")
    n, unit = int(m.group(1)), m.group(2)
    return timedelta(**{{"m": "minutes", "h": "hours", "d": "days", "w": "weeks"}[unit]: n})


@dataclass
class SourceHealth:
    calls: int = 0
    no_data: int = 0
    errors: int = 0
    retries: int = 0
    circuit_opens: int = 0
    runs: set[str] = field(default_factory=set)

    @property
    def failures(self) -> int:
        return self.errors + self.circuit_opens

    @property
    def flagged(self) -> bool:
        return self.failures >= FAILURES_TO_FLAG or (
            self.no_data >= NO_DATA_CALLS_TO_FLAG and self.no_data / max(1, self.calls) >= NO_DATA_SHARE_TO_FLAG)


@dataclass
class Review:
    since: timedelta
    until: datetime
    runs: list[dict[str, Any]] = field(default_factory=list)
    sources: dict[str, SourceHealth] = field(default_factory=dict)
    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    tool_calls: int = 0
    wall_seconds: float = 0.0
    evaluation_runs: int = 0  # batch runs (eval, ITBench) in the window, left out: they are tests, not incidents


def _started(meta: dict) -> datetime | None:
    try:
        at = datetime.fromisoformat(meta["started_at"])
    except (KeyError, TypeError, ValueError):
        return None
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def collect(runs_dir: Path, since: timedelta, *, now: datetime | None = None) -> Review:
    now = now or datetime.now(UTC)
    review = Review(since=since, until=now)
    if not runs_dir.exists():
        return review
    for run_dir in sorted(p for p in runs_dir.iterdir() if (p / "meta.json").exists() and (p / "events.jsonl").exists()):
        meta = json.loads((run_dir / "meta.json").read_text())
        started = _started(meta)
        if started is None or started < now - since:
            continue
        if meta.get("batch"):
            review.evaluation_runs += 1
            continue
        report = json.loads((run_dir / "report.json").read_text()) if (run_dir / "report.json").exists() else None
        run = {"run_id": run_dir.name, "title": meta.get("title", ""), "system": meta.get("system", ""),
               "started_at": started, "finished": report is not None, "verdict": (report or {}).get("verdict"),
               "root_cause": (report or {}).get("root_cause"), "feedback": read_feedback(run_dir),
               "report_mode": meta.get("report_mode", "on_call")}
        review.runs.append(run)
        connector_of: dict[str, str] = {}
        for e in read_events(run_dir):
            p = e.payload
            if e.type == "tool_called":
                connector_of[p.get("tool", "")] = p.get("connector", "")
            elif e.type == "tool_result" and p.get("connector") not in (None, "", "intake"):
                h = review.sources.setdefault(p["connector"], SourceHealth())
                h.calls += 1
                h.runs.add(run_dir.name)
                h.no_data += p.get("status") == "NO_DATA"
                h.errors += p.get("status") == "ERROR"
            elif e.type in ("tool_retry", "circuit_opened"):
                name = connector_of.get(p.get("tool", "")) or p.get("source") or p.get("tool", "unknown")
                h = review.sources.setdefault(name, SourceHealth())
                h.retries += e.type == "tool_retry"
                h.circuit_opens += e.type == "circuit_opened"
            elif e.type == "llm_usage":
                review.model_calls += 1
                review.input_tokens += int(p.get("input_tokens") or 0)
                review.output_tokens += int(p.get("output_tokens") or 0)
            elif e.type == "run_terminated":
                usage = p.get("usage") or {}
                review.tool_calls += int(usage.get("tool_calls") or 0)
                review.wall_seconds += float(usage.get("wall_seconds") or 0.0)
    return review


def _span(td: timedelta) -> str:
    hours = td.total_seconds() / 3600
    return f"{hours / 24:g} days" if hours >= 48 and hours % 24 == 0 else f"{hours:g} hours"


def _cause(rc: dict | None) -> str:
    return f"{str(rc['category']).replace('_', ' ')} in {rc['service']}" if rc else "no cause named"


def to_markdown(review: Review) -> str:
    runs = review.runs
    finished = [r for r in runs if r["finished"]]
    verdicts = Counter(r["verdict"] for r in finished)
    feedback = Counter((r["feedback"] or {}).get("verdict", "none") for r in finished)
    shadow = sum(r["report_mode"] == "shadow" for r in runs)
    lines = [f"**Investigator review: last {_span(review.since)}** (to {review.until:%Y-%m-%d %H:%M} UTC)", ""]
    skipped = (f"{review.evaluation_runs} evaluation batch runs in this window are not included." if review.evaluation_runs
               else "")
    if not runs:
        return "\n".join(lines + ["No runs in this window.", *([skipped] if skipped else [])]) + "\n"
    lines += [f"**Runs:** {len(runs)} ({len(finished)} finished, {len(runs) - len(finished)} unfinished"
              f"{f', {shadow} in shadow mode' if shadow else ''})",
              "**Verdicts:** " + ", ".join(f"{k} {verdicts.get(k, 0)}" for k in ("conclusive", "inconclusive", "no_incident")),
              "**Human feedback:** " + ", ".join(f"{k} {feedback.get(k, 0)}" for k in ("correct", "partly", "wrong", "none")),
              *([skipped] if skipped else []), ""]
    disputed = [r for r in finished if (r["feedback"] or {}).get("verdict") in ("wrong", "partly")]
    lines.append(f"**Marked wrong or partly right ({len(disputed)})**")
    for r in disputed:
        fb, actual = r["feedback"], r["feedback"].get("actual_cause")
        lines.append(f"- `{r['run_id']}` {r['title']}: said {_cause(r['root_cause'])}; {fb['verdict']}"
                     + (f", actually {_cause(actual)}" + (f" ({actual['note']})" if actual.get("note") else "") if actual else ""))
    if not disputed:
        lines.append("- none")
    inconclusive = [r for r in finished if r["verdict"] == "inconclusive"]
    lines += ["", f"**Inconclusive ({len(inconclusive)})**"]
    lines += [f"- `{r['run_id']}` {r['title']}" for r in inconclusive] or ["- none"]
    unfinished = [r for r in runs if not r["finished"]]
    if unfinished:
        lines += ["", f"**Unfinished ({len(unfinished)})**"] + [f"- `{r['run_id']}` {r['title']}" for r in unfinished]
    flagged = {k: h for k, h in sorted(review.sources.items()) if h.flagged}
    lines += ["", f"**Sources that kept failing or returning nothing ({len(flagged)})**"]
    for name, h in flagged.items():
        lines.append(f"- {name}: {h.calls} calls in {len(h.runs)} runs, {h.errors} errors, {h.circuit_opens} circuit "
                     f"opens, {h.retries} retries, {h.no_data} with no data ({h.no_data / max(1, h.calls):.0%})")
    if not flagged:
        lines.append("- none")
    lines += ["", "**Cost**",
              f"- {review.tool_calls} data queries, {review.model_calls} model calls",
              f"- {review.input_tokens + review.output_tokens:,} tokens ({review.input_tokens:,} in, "
              f"{review.output_tokens:,} out); {review.wall_seconds / 60:.1f} minutes of investigation",
              f"- per finished run: {review.model_calls / max(1, len(finished)):.1f} model calls, "
              f"{(review.input_tokens + review.output_tokens) / max(1, len(finished)):,.0f} tokens"]
    return "\n".join(lines) + "\n"


def to_slack_mrkdwn(text: str) -> str:
    """Slack marks bold with one asterisk."""
    return text.replace("**", "*")


async def post_review(text: str, settings: Settings, *, base_url: str | None = None) -> str:
    """Post to the review channel (or on-call when there is none). Returns a line saying where it went, or why not."""
    route = review_route(settings)
    if route is None:
        return "Not posted: set SLACK_BOT_TOKEN and SLACK_SHADOW_CHANNEL_ID (or SLACK_CHANNEL_ID)."
    notifier = SlackNotifier(token=route.token, channel=route.channel, base_url=base_url)
    await notifier.post(to_slack_mrkdwn(text))
    return f"Posted to {'the review channel' if route.shadow else 'the on-call channel'} ({route.channel})."


def run_review(settings: Settings, since: str, *, post: bool = False) -> tuple[str, str | None]:
    """The review as markdown, and (with post) a line saying where it was posted or why it was not."""
    text = to_markdown(collect(settings.runs_dir, parse_since(since)))
    return text, asyncio.run(post_review(text, settings)) if post else None
