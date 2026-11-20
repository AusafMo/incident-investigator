"""Agent observability: MAF's built-in OpenTelemetry instrumentation, exported to a local JSONL file.

Spans follow the OTel GenAI semantic conventions (`invoke_agent`, `chat`, `execute_tool`). The file
exporter is the SDK's own `ConsoleSpanExporter` writing one JSON span per line. LangWatch is a stub:
its OTLP endpoint can be added as a second exporter later without touching the agents.
"""

import json
import logging
from pathlib import Path
from typing import TextIO

from agent_framework.observability import configure_otel_providers
from opentelemetry.sdk.trace.export import ConsoleSpanExporter

log = logging.getLogger(__name__)

_configured: Path | None = None
_sink: TextIO | None = None


def _one_line(span) -> str:
    return json.dumps(json.loads(span.to_json()), separators=(",", ":")) + "\n"


def setup_tracing(trace_file: Path, *, service_name: str = "incident-investigator",
                  langwatch_endpoint: str | None = None) -> Path:
    """Configure tracing once per process. Later calls return the file already in use."""
    global _configured, _sink
    if _configured is not None:
        return _configured
    trace_file.parent.mkdir(parents=True, exist_ok=True)
    _sink = trace_file.open("a", encoding="utf-8", buffering=1)
    configure_otel_providers(
        service_name=service_name,
        enable_sensitive_data=False,
        exporters=[ConsoleSpanExporter(out=_sink, formatter=_one_line)],
    )
    if langwatch_endpoint:
        log.warning("LangWatch export is a stub and is not wired yet; spans stay in %s", trace_file)
    _configured = trace_file
    return trace_file


def read_spans(trace_file: Path) -> list[dict]:
    if not trace_file.exists():
        return []
    return [json.loads(line) for line in trace_file.read_text().splitlines() if line.strip()]
