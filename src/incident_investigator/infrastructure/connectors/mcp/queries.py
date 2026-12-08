"""The exact PromQL, LogQL and TraceQL shapes the MCP-backed connectors send.

Kept in one place so the in-process fake server (simulation/mcp_fake.py) can accept exactly these shapes and
reject anything else, the way the simulated HTTP upstreams do. Every value that comes from a model (service
names, search text) is quoted with `quote`, so it cannot change the query structure.
"""

import re
from datetime import datetime, timedelta

# Label added by label_replace so the metric name survives avg_over_time (functions drop __name__).
METRIC_LABEL = "_metric_name"
# Levels that count as errors in fleet log scans, matched case-insensitively (Loki often stores lower case).
ERROR_LEVELS = "(?i)(error|warn|warning)"


def quote(value: str) -> str:
    """A double-quoted PromQL/LogQL/TraceQL string literal."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def rfc3339(ts: datetime) -> str:
    return ts.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


# --- Prometheus --------------------------------------------------------------------------------------------
def metric_selector(metric: str, service_label: str, service: str) -> str:
    return f"{metric}{{{service_label}={quote(service)}}}"


def series_match(service_label: str, service: str) -> str:
    return f"{{{service_label}={quote(service)}}}"


def window_mean(service_label: str, seconds: int, step: int = 60) -> str:
    """Mean of every service-labelled series over the `seconds` before the evaluation time, one value per series."""
    inner = f'label_replace({{{service_label}=~".+"}}, "{METRIC_LABEL}", "$1", "__name__", "(.+)")'
    return f"avg_over_time({inner}[{seconds}s:{step}s])"


WINDOW_MEAN = re.compile(r'^avg_over_time\(label_replace\(\{(\w+)=~"\.\+"\}, "' + METRIC_LABEL +
                         r'", "\$1", "__name__", "\(\.\+\)"\)\[(\d+)s:(\d+)s\]\)$')


def scan_windows(start: str, end: str, pivot: str) -> tuple[tuple[datetime, int], tuple[datetime, int]]:
    """(evaluation time, range seconds) for the before and after sides of a pivot. Ranges are left-open, so the
    before side covers [start, pivot) and the after side [pivot, end]."""
    t0, t1, p = parse_ts(start), parse_ts(end), parse_ts(pivot)
    before_at = p - timedelta(seconds=1)
    return (before_at, max(1, int((p - t0).total_seconds()))), (t1, max(1, int((t1 - p).total_seconds()) + 1))


# --- Loki --------------------------------------------------------------------------------------------------
def log_selector(service_label: str, service: str, level_label: str, level: str | None,
                 contains: str | None) -> str:
    selector = f"{service_label}={quote(service)}"
    if level:
        selector += f', {level_label}=~{quote("(?i)" + re.escape(level))}'
    return "{" + selector + "}" + (f" |= {quote(contains)}" if contains else "")


def error_counts(service_label: str, level_label: str, seconds: int) -> str:
    return (f"sum by ({service_label}) (count_over_time({{{level_label}=~{quote(ERROR_LEVELS)}}}[{seconds}s]))")


ERROR_COUNTS = re.compile(r'^sum by \((\w+)\) \(count_over_time\(\{(\w+)=~"(.+)"\}\[(\d+)s\]\)\)$')


def error_sample(service_label: str, service: str, level_label: str) -> str:
    return f"{{{service_label}={quote(service)}, {level_label}=~{quote(ERROR_LEVELS)}}}"


# --- Tempo -------------------------------------------------------------------------------------------------
def trace_search(service_attribute: str, service: str, status: str | None, operation: str | None) -> str:
    conditions = [f"{service_attribute}={quote(service)}"]
    if status:
        conditions.append(f"span:status={'error' if status == 'error' else 'ok'}")
    if operation:
        conditions.append(f"span:name={quote(operation)}")
    return "{" + " && ".join(conditions) + "} | select(span:name, span:status)"


TRACE_SEARCH = re.compile(r'^\{([\w.:]+)="((?:[^"\\]|\\.)*)"( && span:status=(error|ok))?'
                          r'( && span:name="((?:[^"\\]|\\.)*)")?\} \| select\(span:name, span:status\)$')


def unquote(value: str) -> str:
    return re.sub(r"\\(.)", lambda m: {"n": "\n"}.get(m.group(1), m.group(1)), value)
