"""Where scenario worlds are found: a path, the repository's `data/scenarios`, then the demo worlds shipped inside
the package (`dev-01..03`), so a `pip install` can run a simulated investigation without the repository."""

from importlib.resources import files
from pathlib import Path

REPO = Path("data/scenarios")
BUNDLED = Path(str(files("incident_investigator.simulation") / "demo"))


def roots() -> list[Path]:
    return [root for root in (REPO, BUNDLED) if root.is_dir()]


def find(name: str) -> Path | None:
    """A scenario directory by path or by name; the repository's copy wins over the bundled one."""
    path = Path(name)
    if (path / "incident.json").exists():
        return path
    for root in roots():
        if (root / name / "incident.json").exists():
            return root / name
    return None


def available(prefixes: tuple[str, ...] = ("",)) -> list[Path]:
    """Every scenario whose name starts with one of `prefixes`, one per name (the repository's copy first)."""
    found: dict[str, Path] = {}
    for root in roots():
        for d in sorted(root.iterdir()):
            if d.name.startswith(prefixes) and (d / "incident.json").exists():
                found.setdefault(d.name, d)
    return [found[name] for name in sorted(found)]
