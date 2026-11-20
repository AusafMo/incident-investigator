"""Fault categories and hypothesis families.

The report names a root cause as (service, fault category); the grader compares against the same
list. Each category belongs to a family, and the family sets the hypothesis prior (see confidence.py).
"""

from enum import StrEnum


class Family(StrEnum):
    CHANGE = "change"
    DATA_PIPELINE = "data_pipeline"
    DEPENDENCY = "dependency"
    SATURATION = "saturation"
    RUNTIME_TRANSIENT = "runtime_transient"
    DEMAND_EXTERNAL = "demand_external"
    CODE_DEFECT = "code_defect"


class FaultCategory(StrEnum):
    BAD_DEPLOY = "bad_deploy"
    CONFIG_CHANGE = "config_change"
    FEATURE_FLAG = "feature_flag"
    SCHEMA_CHANGE = "schema_change"
    DEPENDENCY_OUTAGE = "dependency_outage"
    CERTIFICATE_EXPIRY = "certificate_expiry"
    DNS_FAILURE = "dns_failure"
    CLOCK_SKEW = "clock_skew"
    RESOURCE_EXHAUSTION = "resource_exhaustion"
    QUOTA_LIMIT = "quota_limit"
    RETRY_STORM = "retry_storm"
    DATA_PIPELINE_FAILURE = "data_pipeline_failure"
    TELEMETRY_GAP = "telemetry_gap"
    GC_PAUSE = "gc_pause"
    NOISY_NEIGHBOUR = "noisy_neighbour"
    DEMAND_CHANGE = "demand_change"
    CODE_DEFECT = "code_defect"


FAMILY_OF: dict[FaultCategory, Family] = {
    FaultCategory.BAD_DEPLOY: Family.CHANGE,
    FaultCategory.CONFIG_CHANGE: Family.CHANGE,
    FaultCategory.FEATURE_FLAG: Family.CHANGE,
    FaultCategory.SCHEMA_CHANGE: Family.CHANGE,
    FaultCategory.DEPENDENCY_OUTAGE: Family.DEPENDENCY,
    FaultCategory.CERTIFICATE_EXPIRY: Family.DEPENDENCY,
    FaultCategory.DNS_FAILURE: Family.DEPENDENCY,
    FaultCategory.CLOCK_SKEW: Family.DEPENDENCY,
    FaultCategory.RESOURCE_EXHAUSTION: Family.SATURATION,
    FaultCategory.QUOTA_LIMIT: Family.SATURATION,
    FaultCategory.RETRY_STORM: Family.SATURATION,
    FaultCategory.DATA_PIPELINE_FAILURE: Family.DATA_PIPELINE,
    FaultCategory.TELEMETRY_GAP: Family.DATA_PIPELINE,
    FaultCategory.GC_PAUSE: Family.RUNTIME_TRANSIENT,
    FaultCategory.NOISY_NEIGHBOUR: Family.RUNTIME_TRANSIENT,
    FaultCategory.DEMAND_CHANGE: Family.DEMAND_EXTERNAL,
    FaultCategory.CODE_DEFECT: Family.CODE_DEFECT,
}


class Verdict(StrEnum):
    CONCLUSIVE = "conclusive"
    INCONCLUSIVE = "inconclusive"
    NO_INCIDENT = "no_incident"
