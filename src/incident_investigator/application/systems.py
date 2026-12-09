"""The investigation systems that can be run and compared, by name.

single-verified (the default) and single-agent are core. multi-agent, team-fork, hybrid and fork are experiments
(incident_investigator.experiments) and need the `experiments` extra.
"""

from typing import Literal

SystemName = Literal["multi-agent", "single-agent", "single-verified", "hybrid", "fork", "fork-checkpoint", "team-fork"]
SYSTEMS: tuple[str, ...] = ("multi-agent", "single-agent", "single-verified", "hybrid", "fork", "fork-checkpoint", "team-fork")


def runner_for(system: str):
    """The runner for a system name (imported lazily: the systems import the service and each other)."""
    if system == "single-agent":
        from incident_investigator.application.baseline import run_single_agent
        return run_single_agent
    if system == "hybrid":
        from incident_investigator.experiments.hybrid import run_hybrid
        return run_hybrid
    if system == "single-verified":
        from incident_investigator.application.verification import run_single_verified
        return run_single_verified
    if system == "fork":
        from incident_investigator.experiments.fork import run_fork
        return run_fork
    if system == "fork-checkpoint":
        from incident_investigator.experiments.fork import run_fork_checkpoint
        return run_fork_checkpoint
    if system == "team-fork":
        from incident_investigator.experiments.team_fork import run_team_fork
        return run_team_fork
    if system == "multi-agent":
        from incident_investigator.experiments.orchestrator import run_multi_agent
        return run_multi_agent
    raise ValueError(f"unknown system {system!r}; choose one of {', '.join(SYSTEMS)}")


DEFAULT_SYSTEM = "single-verified"
