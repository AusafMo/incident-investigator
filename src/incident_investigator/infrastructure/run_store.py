"""Run logs on disk: runs/<run_id>/{events.jsonl, report.json, report.md, state.json, feedback.json}."""

import json
from pathlib import Path
from typing import Any

from incident_investigator.domain.events import Event


class RunStore:
    def __init__(self, root: Path, run_id: str) -> None:
        self.dir = root / run_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self._events = (self.dir / "events.jsonl").open("a", encoding="utf-8", buffering=1)

    def write_event(self, event: Event) -> None:
        self._events.write(event.model_dump_json() + "\n")

    def write_json(self, name: str, data: Any) -> Path:
        path = self.dir / name
        path.write_text(json.dumps(data, indent=2, default=str))
        return path

    def write_text(self, name: str, text: str) -> Path:
        path = self.dir / name
        path.write_text(text)
        return path

    def save_checkpoint(self, checkpoint: dict[str, Any]) -> Path:
        """Atomic write, so a crash mid-save never leaves a torn checkpoint."""
        tmp = self.dir / "checkpoint.json.tmp"
        tmp.write_text(json.dumps(checkpoint, default=str))
        tmp.replace(self.dir / "checkpoint.json")
        return self.dir / "checkpoint.json"

    def load_checkpoint(self) -> dict[str, Any] | None:
        path = self.dir / "checkpoint.json"
        return json.loads(path.read_text()) if path.exists() else None

    def event_count(self) -> int:
        path = self.dir / "events.jsonl"
        return sum(1 for line in path.read_text().splitlines() if line.strip()) if path.exists() else 0

    def close(self) -> None:
        self._events.close()


def read_events(run_dir: Path) -> list[Event]:
    path = run_dir / "events.jsonl"
    if not path.exists():
        return []
    return [Event.model_validate_json(line) for line in path.read_text().splitlines() if line.strip()]


def list_runs(root: Path) -> list[dict[str, Any]]:
    runs = []
    for d in sorted((p for p in root.iterdir() if p.is_dir() and (p / "events.jsonl").exists()),
                    key=lambda p: p.stat().st_mtime, reverse=True):
        meta = json.loads((d / "meta.json").read_text()) if (d / "meta.json").exists() else {}
        runs.append({"run_id": d.name, **meta})
    return runs


FEEDBACK = "feedback.json"


def read_feedback(run_dir: Path) -> dict[str, Any] | None:
    path = run_dir / FEEDBACK
    return json.loads(path.read_text()) if path.exists() else None


def write_feedback(run_dir: Path, feedback: dict[str, Any]) -> Path:
    """Stored next to the run's report. Atomic, so a reader never sees half a file."""
    tmp = run_dir / f"{FEEDBACK}.tmp"
    tmp.write_text(json.dumps(feedback, indent=2, default=str))
    tmp.replace(run_dir / FEEDBACK)
    return run_dir / FEEDBACK
