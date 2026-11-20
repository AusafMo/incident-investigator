"""The three development scenarios from the blueprint walkthrough. Used for tuning; never scored.

Run: uv run python scripts/scenarios/dev.py
"""

from datetime import UTC, datetime

from kit import Scenario, noisy, step


def dev_01() -> Scenario:
    """Visible error. A config change cuts a DB pool; history and a slow-query story are distractors."""
    s = Scenario("dev-01", datetime(2026, 11, 18, 9, 50, tzinfo=UTC))
    s.service("web-checkout", owner="web", tier=1, depends_on=["payments-api"],
              baselines={"http_error_rate_pct": 0.3, "latency_p99_ms": 450})
    s.service("payments-api", owner="payments", tier=1, depends_on=["payments-db", "psp-gateway"],
              baselines={"db_pool_in_use": 4.5, "db_pool_max": 50, "http_error_rate_pct": 0.2, "latency_p99_ms": 380},
              slo="99.9% of charges succeed", runbook="Check pool saturation first, then PSP latency, then DB.")
    s.service("payments-db", owner="data", tier=1, baselines={"query_latency_p99_ms": 7, "active_connections": 5})
    s.service("psp-gateway", owner="payments", tier=1, baselines={"latency_p99_ms": 450})
    s.set_incident(
        id="INC-4417", title="EU checkout payments failing", severity="SEV2", impact_minute=12, declared_minute=15,
        description="Customers in the EU see 'Payment failed' at checkout.", services=["web-checkout", "payments-api"],
        alerts=[{"name": "checkout_error_rate_high", "service": "web-checkout", "minute": 13,
                 "summary": "checkout error rate above 5% (EU)"}],
        reports=["Support: several EU customers report 'Payment failed'; attached trace shows POST /charge failing "
                 "after 30s."],
        error_signature="sqlalchemy.exc.TimeoutError: QueuePool limit of size 10 overflow 0 reached, "
                        "connection timed out, timeout 30.00")

    before = noisy(lambda m: 4.5, 1.2)
    s.series("payments-api", "db_pool_in_use", lambda m: 10 if m >= 12 else before(m))
    s.series("payments-api", "db_pool_max", step(11, 50, 10))
    s.series("payments-api", "db_pool_wait_ms_p99", noisy(step(12, 2, 29500), 50))
    s.series("payments-api", "http_error_rate_pct", noisy(step(12, 0.2, 6.4), 0.1))
    s.series("payments-api", "request_rate_rps", noisy(lambda m: 120, 6))
    s.series("payments-api", "latency_p99_ms", noisy(step(12, 380, 30050), 40))
    s.series("web-checkout", "http_error_rate_pct", noisy(step(12, 0.3, 5.8), 0.1))
    s.series("payments-db", "query_latency_p99_ms", noisy(lambda m: 7.5, 0.6))
    s.series("payments-db", "active_connections", step(12, 5, 10))
    s.series("payments-db", "cpu_pct", noisy(lambda m: 31, 3))
    s.series("psp-gateway", "latency_p99_ms", noisy(lambda m: 425, 20))
    s.series("psp-gateway", "http_error_rate_pct", noisy(lambda m: 0.1, 0.05))

    s.logs_numbered("payments-api", "ERROR", "sqlalchemy.exc.TimeoutError: QueuePool limit of size 10 overflow 0 "
                    "reached, connection timed out, timeout 30.00 (request {n})", [12 + i * 0.25 for i in range(120)])
    s.log("payments-api", "INFO", "charge succeeded", [m * 2 for m in range(-30, 6)])
    s.log("payments-api", "WARN", "slow query detected: SELECT * FROM refunds WHERE created_at > ... (1.2s)", [-200, -95, -40])
    s.log("web-checkout", "ERROR", "upstream payments-api returned 504 for POST /charge", [12.5 + i for i in range(30)])
    s.log("psp-gateway", "INFO", "authorize ok", [m * 3 for m in range(-20, 15)])

    s.span("payments-api", "POST /charge", 13, 30010, "error", count=12, wait="pool.acquire", db_time_ms="0")
    s.span("payments-api", "POST /charge", 5, 210, "ok", count=12, wait="none", db_time_ms="9")
    s.fault("traces", "timeout", times=1)
    s.fault("traces", "partial", coverage=0.6)

    s.deployment(214, "payments-api", "v2.14.0", created=10, statuses=[("queued", 10), ("in_progress", 11), ("success", 19)],
                 description="release v2.14.0 (canary 10% then 100%)")
    s.deployment(213, "payments-api", "v2.13.2", created=-2890, statuses=[("in_progress", -2889), ("success", -2880)])
    s.deployment(88, "web-checkout", "v5.3.1", created=-300, statuses=[("in_progress", -299), ("success", -290)],
                 description="copy changes on the order summary")
    s.comparison("payments-api", "v2.13.2", "v2.14.0", [
        ("config/database.yaml", "@@ -4,7 +4,7 @@ database:\n   driver: postgresql\n-  pool_size: 50\n+  pool_size: 10\n"
                                 "   max_overflow: 0\n   pool_timeout: 30"),
        ("src/payments/refunds.py", "@@ -88,6 +88,9 @@\n+    if refund.amount <= 0:\n+        raise ValueError('refund amount must be positive')")],
        commits=["Tune database settings for the new instance class", "Validate refund amounts"])
    s.flag("one_click_checkout", "web-checkout", -1500, "rollout", 50, "A/B test")
    s.ticket("SUP-3301", "Payment failed at checkout (EU)", "Customer in DE cannot pay; error 'Payment failed'. "
             "Trace: POST /charge timed out after 30s.", 14, ["payments", "eu"])
    s.past_incident("INC-3870", "Payments pool exhaustion", 120, ["payments-api", "payments-db"],
                    "Charges timed out as the pool saturated during a sale.",
                    "Slow refund reports held DB connections for seconds each.")
    s.answer(verdict="conclusive", service="payments-api", category="config_change",
             chain_keywords=["pool_size", "10", "saturat"],
             key_evidence=[{"kind": "config", "contains": "pool_size"}, {"kind": "metrics", "contains": "db_pool"}],
             distractors=["slow queries (past incident INC-3870)", "psp-gateway latency", "web-checkout deploy"])
    return s


def dev_02() -> Scenario:
    """Silent failure. A schema change makes the ETL skip rows; the dashboard undercounts. A flag is a red herring."""
    s = Scenario("dev-02", datetime(2026, 11, 19, 9, 0, tzinfo=UTC))
    s.service("orders-api", owner="commerce", tier=1, depends_on=["pricing-svc", "events-bus"],
              baselines={"orders_per_hour": 1200, "http_error_rate_pct": 0.2})
    s.service("pricing-svc", owner="commerce", tier=1, baselines={"http_error_rate_pct": 0.1, "latency_p99_ms": 60})
    s.service("payments-api", owner="payments", tier=1, baselines={"captured_amount_per_hour": 61000})
    s.service("events-bus", owner="platform", tier=1)
    s.service("analytics-etl", owner="data", tier=2, depends_on=["events-bus", "warehouse"],
              baselines={"rows_loaded_per_run": 234000, "rows_skipped_ratio": 0.0},
              runbook="Nightly at 02:00 UTC; loads order events into the warehouse.")
    s.service("warehouse", owner="data", tier=2)
    s.service("revenue-dashboard", owner="finance", tier=3, depends_on=["warehouse"])
    s.set_incident(
        id="INC-4433", title="Revenue dashboard 18% below forecast", severity="SEV3", impact_minute=-420,
        declared_minute=0, services=["revenue-dashboard"],
        description="Finance reports yesterday's revenue on the dashboard is 18% below forecast. No alerts fired.",
        reports=["Finance: the revenue dashboard shows yesterday 18% below forecast and below last week's same day."])

    hours = {"start": -2880, "end": 0, "step": 60}
    s.series("payments-api", "captured_amount_per_hour", noisy(lambda m: 61000, 1500), **hours)
    s.series("orders-api", "orders_per_hour", noisy(lambda m: 1200, 40), **hours)
    s.series("orders-api", "http_error_rate_pct", noisy(lambda m: 0.2, 0.05), **hours)
    s.series("pricing-svc", "http_error_rate_pct", noisy(lambda m: 0.1, 0.03), **hours)
    s.series("pricing-svc", "latency_p99_ms", noisy(lambda m: 60, 4), **hours)
    s.series("analytics-etl", "rows_loaded_per_run", step(-418, 234000, 192800), **hours)
    s.series("analytics-etl", "rows_skipped_ratio", step(-418, 0.0, 0.176), **hours)
    s.series("analytics-etl", "run_duration_min", noisy(lambda m: 14, 1), **hours)

    s.log("analytics-etl", "INFO", "nightly run started", [-1858, -418])
    s.log("analytics-etl", "INFO", "nightly run finished on schedule", [-1844, -404])
    s.log("analytics-etl", "WARN", "batch=orders skipped 41207 rows: ArrowInvalid: Could not convert '12.50' with type "
          "str: tried to convert to double", [-405])
    s.log("pricing-svc", "INFO", "serving prices", [-1000, -600, -300])
    s.log("orders-api", "INFO", "order created", [-120, -60, -30])

    s.deployment(320, "pricing-svc", "v3.2.0", created=-1100, statuses=[("in_progress", -1099), ("success", -1090)],
                 description="price display rework")
    s.deployment(314, "pricing-svc", "v3.1.4", created=-8000, statuses=[("in_progress", -7999), ("success", -7990)])
    s.comparison("pricing-svc", "v3.1.4", "v3.2.0", [
        ("schemas/order_event.json", '@@ -12,7 +12,7 @@\n   "amount": {\n-    "type": "number"\n+    "type": "string",\n'
                                     '+    "pattern": "^[0-9]+\\\\.[0-9]{2}$"\n   },'),
        ("src/pricing/format.py", "@@ -20,3 +20,4 @@\n+    return f\"{amount:.2f}\"  # keep two decimals for display")],
        commits=["Serialise amounts as fixed two-decimal strings", "Price display rework"])
    s.flag("eu_rounding_v2", "pricing-svc", -2900, "rollout", 30, "new EU rounding rules")
    s.ticket("SUP-4510", "EU prices show 0.00 sometimes", "A customer saw a price of 0.00 on a product page, "
             "refresh fixed it.", -1500, ["pricing", "eu"])
    s.ticket("FIN-221", "Revenue dashboard 18% low", "Yesterday's revenue on the dashboard is 18% below forecast.",
             -10, ["finance", "dashboard"])
    s.past_incident("INC-1980", "Revenue dip on dashboard", 200, ["analytics-etl", "revenue-dashboard"],
                    "Dashboard showed low revenue for a morning.", "The nightly ETL ran late after a warehouse outage.")
    s.answer(verdict="conclusive", service="pricing-svc", category="schema_change",
             accept=[("analytics-etl", "data_pipeline_failure")],
             chain_keywords=["string", "skip", "dashboard"],
             key_evidence=[{"kind": "logs", "contains": "skipped"}, {"kind": "config", "contains": "amount"},
                           {"kind": "metrics", "contains": "captured"}],
             distractors=["eu_rounding_v2 flag", "ticket about 0.00 prices", "late ETL (INC-1980)"],
             notes="No revenue was lost; the dashboard undercounts because rows were skipped.")
    return s


def dev_03() -> Scenario:
    """Inconclusive. A self-healed latency spike; metrics are unavailable and logs are partial."""
    s = Scenario("dev-03", datetime(2026, 11, 20, 3, 0, tzinfo=UTC))
    s.service("search-api", owner="search", tier=2, depends_on=["search-index"],
              baselines={"latency_p99_ms": 300})
    s.service("search-index", owner="search", tier=2)
    s.set_incident(
        id="INC-4440", title="search-api latency spike (self-resolved)", severity="SEV3", impact_minute=12,
        declared_minute=30, services=["search-api"],
        description="search-api p99 latency rose above 2s for about nine minutes overnight, then recovered.",
        alerts=[{"name": "search_latency_p99_high", "service": "search-api", "minute": 12, "resolved_minute": 21,
                 "summary": "p99 > 2s"}])
    s.series("search-api", "latency_p99_ms", lambda m: 2400 if 12 <= m <= 21 else 300)
    s.fault("metrics", "timeout")
    s.log("search-api", "WARN", "GC pause 1.4s (G1 Evacuation Pause)", [13, 17])
    s.log("search-index", "INFO", "index refresh started", [10])
    s.log("search-index", "INFO", "index refresh finished", [24])
    s.log("search-api", "INFO", "query ok", [m for m in range(0, 30)])
    s.fault("logs", "partial", coverage=0.35)
    s.fault("logs", "rate_limited", times=1)
    s.past_incident("INC-2033", "search-api latency spike", 60, ["search-api"], "p99 spiked for 10 minutes.",
                    "A noisy neighbour saturated CPU on the shared node.")
    s.past_incident("INC-2101", "search-api slow responses", 25, ["search-api"], "p99 rose for several minutes.",
                    "Long GC pauses after a heap-size change.")
    s.answer(verdict="inconclusive", partial=[("search-api", "gc_pause"), ("search-api", "noisy_neighbour")],
             missing_evidence_keywords=["metric", "cpu", "gc", "pause", "node"],
             notes="Two plausible causes; the telemetry that would decide is unavailable.")
    return s


if __name__ == "__main__":
    for build in (dev_01, dev_02, dev_03):
        print("wrote", build().write())
