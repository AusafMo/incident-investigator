"""The investigation systems that can be run and compared, by name."""

from typing import Literal

SystemName = Literal["multi-agent", "single-agent", "single-verified", "hybrid"]
SYSTEMS: tuple[str, ...] = ("multi-agent", "single-agent", "single-verified", "hybrid")


def runner_for(system: str):
    """The runner for a system name (imported lazily: the systems import the service and each other)."""
    if system == "single-agent":
        from incident_investigator.application.baseline import run_single_agent
        return run_single_agent
    if system == "hybrid":
        from incident_investigator.application.hybrid import run_hybrid
        return run_hybrid
    if system == "single-verified":
        from incident_investigator.application.hybrid import run_single_verified
        return run_single_verified
    if system == "multi-agent":
        from incident_investigator.application.service import run_multi_agent
        return run_multi_agent
    raise ValueError(f"unknown system {system!r}; choose one of {', '.join(SYSTEMS)}")
