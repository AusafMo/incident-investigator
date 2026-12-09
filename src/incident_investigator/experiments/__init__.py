"""Experimental investigation systems, kept for comparison with the default (single-verified).

    multi-agent   an orchestrated team of role agents, each a real A2A 1.0 server (orchestrator, runtime, a2a_host)
    hybrid        the single investigator plus A2A workers it can delegate to, and the verifier (hybrid)
    fork          the single investigator plus the verifier, forking once into parallel copies (fork)

They need the `experiments` extra (`pip install "incident-investigator[experiments]"`), which adds MAF's A2A
integration. The core package never imports this one; `application.systems.runner_for` loads it on demand.
"""



class ExperimentsNotInstalled(ModuleNotFoundError):
    """An experimental system was requested without the `experiments` extra."""


try:
    import agent_framework_a2a  # noqa: F401
except ModuleNotFoundError as exc:
    raise ExperimentsNotInstalled(
        "The multi-agent, team-fork, hybrid and fork systems are experiments and need the experiments extra: "
        "pip install 'incident-investigator[experiments]' (or uv sync --extra experiments).",
        name="agent_framework_a2a") from exc
