"""The 14 scored scenarios. Each world has one planted cause and an adversarial twist.

Run: uv run python scripts/scenarios/scored.py
Titles and incident text describe symptoms only; answers live in data/ground_truth/.
"""

from datetime import UTC, datetime

from kit import Scenario, noisy, step


def flat(v):
    return lambda m: v


def sc_01() -> Scenario:
    """Bad deploy with a code bug (control: clean signal)."""
    s = Scenario("sc-01", datetime(2026, 10, 6, 14, 0, tzinfo=UTC))
    s.service("storefront", owner="web", tier=1, depends_on=["orders-api"], baselines={"http_error_rate_pct": 0.2})
    s.service("orders-api", owner="commerce", tier=1, depends_on=["orders-db", "promotions-svc"],
              baselines={"http_error_rate_pct": 0.3, "latency_p99_ms": 240, "request_rate_rps": 90})
    s.service("orders-db", owner="data", tier=1, baselines={"query_latency_p99_ms": 6})
    s.service("promotions-svc", owner="growth", tier=2, baselines={"latency_p99_ms": 40})
    s.set_incident(id="INC-5101", title="Orders failing with server errors", severity="SEV2", impact_minute=6,
                   declared_minute=10, services=["storefront", "orders-api"],
                   description="Customers cannot place some orders; storefront shows 'Something went wrong'.",
                   alerts=[{"name": "orders_5xx_high", "service": "orders-api", "minute": 7, "summary": "5xx rate above 4%"}],
                   error_signature="java.lang.NullPointerException: Cannot invoke \"Coupon.getRate()\" because "
                                   "\"coupon\" is null at DiscountCalculator.apply(DiscountCalculator.java:57)")
    s.series("orders-api", "http_error_rate_pct", noisy(step(6, 0.3, 7.5), 0.2))
    s.series("orders-api", "latency_p99_ms", noisy(flat(240), 15))
    s.series("orders-api", "request_rate_rps", noisy(flat(90), 4))
    s.series("orders-db", "query_latency_p99_ms", noisy(flat(6), 0.5))
    s.series("promotions-svc", "latency_p99_ms", noisy(flat(40), 3))
    s.series("storefront", "http_error_rate_pct", noisy(step(6, 0.2, 6.9), 0.2))
    s.logs_numbered("orders-api", "ERROR", "java.lang.NullPointerException: Cannot invoke \"Coupon.getRate()\" because "
                    "\"coupon\" is null at DiscountCalculator.apply(DiscountCalculator.java:57) order={n}",
                    [6 + i * 0.3 for i in range(80)])
    s.log("orders-api", "INFO", "order placed", [m for m in range(-30, 30, 2)])
    s.deployment(4200, "orders-api", "v4.2.0", created=3, statuses=[("in_progress", 4), ("success", 6)])
    s.deployment(4190, "orders-api", "v4.1.9", created=-4300, statuses=[("in_progress", -4299), ("success", -4297)])
    s.comparison("orders-api", "v4.1.9", "v4.2.0", [
        ("src/main/java/orders/DiscountCalculator.java",
         "@@ -50,9 +50,8 @@ public Money apply(Order order) {\n-        Coupon coupon = order.getCoupon();\n-        if (coupon == null) return order.total();\n+        Coupon coupon = couponRepo.findActive(order.getCouponCode());\n         BigDecimal rate = coupon.getRate();")],
        commits=["Look up coupons from the repository instead of the order payload"])
    s.ticket("SUP-7001", "Can't check out with no coupon", "Checkout fails when no coupon code is entered.", 9, ["orders"])
    s.past_incident("INC-4630", "Orders slow during flash sale", 90, ["orders-api", "orders-db"],
                    "Order latency rose during a sale.", "orders-db connection limit reached.")
    s.answer(verdict="conclusive", service="orders-api", category="bad_deploy", accept=[("orders-api", "code_defect")],
             chain_keywords=["v4.2.0", "null", "coupon"],
             key_evidence=[{"kind": "config", "contains": "coupon"}, {"kind": "logs", "contains": "nullpointer"}],
             distractors=["orders-db connection limit (INC-4630)"])
    return s


def sc_02() -> Scenario:
    """Config push; a harmless deploy lands five minutes earlier as a decoy."""
    s = Scenario("sc-02", datetime(2026, 10, 9, 8, 30, tzinfo=UTC))
    s.service("catalog-api", owner="catalog", tier=1, depends_on=["inventory-svc"],
              baselines={"latency_p99_ms": 180, "http_error_rate_pct": 0.2})
    s.service("inventory-svc", owner="supply", tier=1, depends_on=["inventory-db", "inventory-cache"],
              baselines={"latency_p99_ms": 90, "cache_hit_ratio": 0.94})
    s.service("inventory-db", owner="data", tier=1, baselines={"cpu_pct": 35, "query_latency_p99_ms": 12})
    s.service("inventory-cache", owner="platform", tier=1)
    s.service("search-ui", owner="web", tier=2, depends_on=["catalog-api"])
    s.set_incident(id="INC-5102", title="Product pages slow to load", severity="SEV2", impact_minute=12,
                   declared_minute=20, services=["catalog-api"],
                   description="Product pages take several seconds to load; some time out.",
                   alerts=[{"name": "catalog_latency_high", "service": "catalog-api", "minute": 13, "summary": "p99 > 2s"}])
    s.series("catalog-api", "latency_p99_ms", noisy(step(12, 180, 2600), 60))
    s.series("catalog-api", "http_error_rate_pct", noisy(step(14, 0.2, 2.1), 0.1))
    s.series("inventory-svc", "latency_p99_ms", noisy(step(12, 90, 2400), 50))
    s.series("inventory-svc", "cache_hit_ratio", noisy(step(11, 0.94, 0.08), 0.01))
    s.series("inventory-db", "cpu_pct", noisy(step(12, 35, 97), 2))
    s.series("inventory-db", "query_latency_p99_ms", noisy(step(12, 12, 1900), 30))
    s.log("inventory-svc", "WARN", "cache miss for sku stock lookup, falling back to database", [11 + i * 0.1 for i in range(200)])
    s.log("inventory-db", "WARN", "high CPU: 412 active queries", [13, 18, 24, 30])
    s.log("catalog-api", "ERROR", "inventory lookup timed out after 2000ms", [14 + i * 0.5 for i in range(40)])
    s.deployment(77, "search-ui", "v12.4.0", created=5, statuses=[("in_progress", 6), ("success", 8)],
                 description="search box placeholder copy")
    s.comparison("search-ui", "v12.3.9", "v12.4.0", [("src/i18n/en.json", '@@ -3 +3 @@\n-  "placeholder": "Search"\n+  "placeholder": "Search products"')])
    s.deployment(76, "search-ui", "v12.3.9", created=-3000, statuses=[("in_progress", -2999), ("success", -2997)])
    s.deployment(9118, "inventory-svc", "config-118", created=10, statuses=[("in_progress", 10.5), ("success", 11)],
                 description="config rollout", creator="config-bot")
    s.deployment(9117, "inventory-svc", "config-117", created=-9000, statuses=[("in_progress", -8999), ("success", -8998)],
                 creator="config-bot")
    s.comparison("inventory-svc", "config-117", "config-118", [
        ("env/production.env", "@@ -8,4 +8,4 @@\n-STOCK_CACHE_TTL_SECONDS=300\n+STOCK_CACHE_TTL_SECONDS=3\n LOG_LEVEL=info")],
        commits=["Shorter stock cache TTL so availability shows sooner"])
    s.ticket("SUP-7020", "Search placeholder changed and pages are slow", "Since the search box text changed, product "
             "pages are slow.", 16, ["web"])
    s.fault("traces", "partial", coverage=0.5)
    s.fault("metrics", "timeout", times=1)
    s.answer(verdict="conclusive", service="inventory-svc", category="config_change",
             chain_keywords=["ttl", "cache", "database"],
             key_evidence=[{"kind": "config", "contains": "ttl"}, {"kind": "metrics", "contains": "cache_hit"}],
             distractors=["search-ui v12.4.0 deploy five minutes earlier", "ticket blaming the search box change"])
    return s


def sc_03() -> Scenario:
    """Feature flag flip with no deploy at all."""
    s = Scenario("sc-03", datetime(2026, 10, 12, 17, 0, tzinfo=UTC))
    s.service("checkout-api", owner="commerce", tier=1, depends_on=["tax-svc", "payments-gw"],
              baselines={"http_error_rate_pct": 0.4})
    s.service("tax-svc", owner="finance-eng", tier=1, baselines={"http_error_rate_pct": 0.1, "latency_p99_ms": 70})
    s.service("payments-gw", owner="payments", tier=1, baselines={"http_error_rate_pct": 0.2})
    s.set_incident(id="INC-5103", title="Checkout rejects some orders", severity="SEV2", impact_minute=20,
                   declared_minute=26, services=["checkout-api"],
                   description="Some customers get 'We could not calculate tax for your order'.",
                   alerts=[{"name": "checkout_4xx_high", "service": "checkout-api", "minute": 21, "summary": "422 rate above 3%"}],
                   error_signature="TaxEngineV2Error: unsupported jurisdiction code 'GB-NIR'")
    s.series("checkout-api", "http_4xx_rate_pct", noisy(step(20, 0.6, 4.2), 0.2))
    s.series("checkout-api", "http_error_rate_pct", noisy(flat(0.4), 0.1))
    s.series("tax-svc", "http_error_rate_pct", noisy(step(20, 0.1, 4.0), 0.1))
    s.series("tax-svc", "latency_p99_ms", noisy(flat(70), 5))
    s.series("payments-gw", "http_error_rate_pct", noisy(flat(0.2), 0.05))
    s.logs_numbered("tax-svc", "ERROR", "TaxEngineV2Error: unsupported jurisdiction code 'GB-NIR' (request {n})",
                    [20 + i * 0.4 for i in range(50)])
    s.log("checkout-api", "WARN", "tax calculation failed, returning 422", [20 + i * 0.4 for i in range(50)])
    s.deployment(310, "tax-svc", "v3.0.4", created=-6000, statuses=[("in_progress", -5999), ("success", -5997)])
    s.deployment(880, "checkout-api", "v8.8.0", created=-2500, statuses=[("in_progress", -2499), ("success", -2497)])
    s.flag("tax_engine_v2", "tax-svc", -20160, "created", 0, "new tax engine behind a flag")
    s.flag("tax_engine_v2", "tax-svc", -1440, "rollout", 5, "canary")
    s.flag("tax_engine_v2", "tax-svc", 19, "rollout", 100, "full rollout")
    s.past_incident("INC-4880", "Checkout 422s after a payments change", 70, ["checkout-api", "payments-gw"],
                    "Card payments rejected with 422.", "payments-gw rejected a new card network.")
    s.answer(verdict="conclusive", service="tax-svc", category="feature_flag",
             chain_keywords=["tax_engine_v2", "100", "jurisdiction"],
             key_evidence=[{"kind": "flags", "contains": "tax_engine_v2"}, {"kind": "logs", "contains": "taxenginev2error"}],
             distractors=["checkout-api v8.8.0 deploy (two days earlier)", "payments-gw (INC-4880)"])
    return s


def sc_04() -> Scenario:
    """Dependency outage: errors surface in the caller; the loudest signal is downstream."""
    s = Scenario("sc-04", datetime(2026, 10, 15, 11, 0, tzinfo=UTC))
    s.service("signup-web", owner="growth", tier=1, depends_on=["accounts-api"], baselines={"http_error_rate_pct": 0.3})
    s.service("accounts-api", owner="identity", tier=1, depends_on=["accounts-db", "mail-relay"],
              baselines={"http_error_rate_pct": 0.2, "latency_p99_ms": 300})
    s.service("accounts-db", owner="data", tier=1, baselines={"query_latency_p99_ms": 5})
    s.service("mail-relay", owner="platform", tier=2, baselines={"smtp_send_success_ratio": 0.999, "latency_p99_ms": 400})
    s.set_incident(id="INC-5104", title="New sign-ups failing", severity="SEV2", impact_minute=15, declared_minute=25,
                   services=["signup-web", "accounts-api"],
                   description="New users cannot finish sign-up; the form spins and then errors.",
                   alerts=[{"name": "signup_errors_high", "service": "accounts-api", "minute": 16,
                            "summary": "POST /signup error rate 35%"}])
    s.series("accounts-api", "http_error_rate_pct", noisy(step(15, 0.2, 34), 1))
    s.series("accounts-api", "latency_p99_ms", noisy(step(15, 300, 30200), 100))
    s.series("signup-web", "http_error_rate_pct", noisy(step(15, 0.3, 31), 1))
    s.series("accounts-db", "query_latency_p99_ms", noisy(flat(5), 0.4))
    s.series("mail-relay", "smtp_send_success_ratio", noisy(step(14, 0.999, 0.02), 0.005))
    s.series("mail-relay", "latency_p99_ms", noisy(step(14, 400, 30000), 50))
    s.logs_numbered("accounts-api", "ERROR", "signup {n} failed: timed out sending verification email after 30s",
                    [15 + i * 0.3 for i in range(90)])
    s.log("mail-relay", "ERROR", "upstream SMTP provider: 421 4.7.0 Service not available, closing transmission channel",
          [14 + i * 0.5 for i in range(60)])
    s.log("accounts-api", "INFO", "login ok", [m for m in range(-20, 40, 2)])
    s.deployment(1550, "accounts-api", "v15.5.0", created=-1300, statuses=[("in_progress", -1299), ("success", -1290)],
                 description="password strength meter")
    s.comparison("accounts-api", "v15.4.2", "v15.5.0", [("src/signup/password.py", "@@ -1,3 +1,9 @@\n+def strength(pw):\n+    return min(4, len(set(pw)) // 3)")])
    s.deployment(1542, "accounts-api", "v15.4.2", created=-9000, statuses=[("in_progress", -8999), ("success", -8990)])
    s.ticket("SUP-7040", "Sign-up broken since password change", "The new password meter broke sign-up?", 22, ["signup"])
    s.fault("logs", "rate_limited", times=2)
    s.answer(verdict="conclusive", service="mail-relay", category="dependency_outage",
             chain_keywords=["mail", "smtp", "verification"],
             key_evidence=[{"kind": "logs", "contains": "421"}, {"kind": "metrics", "contains": "smtp"}],
             distractors=["accounts-api v15.5.0 (deployed the day before)", "ticket blaming the password meter"])
    return s


def sc_05() -> Scenario:
    """Memory exhaustion; a noisy-neighbour CPU spike on the same node competes."""
    s = Scenario("sc-05", datetime(2026, 10, 18, 2, 0, tzinfo=UTC))
    s.service("media-api", owner="media", tier=2, depends_on=["image-resizer"], baselines={"http_error_rate_pct": 0.2})
    s.service("image-resizer", owner="media", tier=2,
              baselines={"memory_used_pct": 55, "restarts_per_10m": 0, "request_size_p99_mb": 4})
    s.service("batch-reports", owner="finance-eng", tier=3)
    s.set_incident(id="INC-5105", title="Image uploads failing intermittently", severity="SEV3", impact_minute=20,
                   declared_minute=35, services=["media-api"],
                   description="Users report profile picture uploads failing about a third of the time.",
                   alerts=[{"name": "resizer_restarts", "service": "image-resizer", "minute": 22, "summary": "container restarts"}])
    s.series("image-resizer", "memory_used_pct", lambda m: 55 if m < 18 else min(100, 55 + (m - 18) * 9 % 50))
    s.series("image-resizer", "restarts_per_10m", step(20, 0, 6))
    s.series("image-resizer", "request_size_p99_mb", step(17, 4, 46))
    s.series("image-resizer", "cpu_pct", noisy(flat(40), 5))
    s.series("media-api", "http_error_rate_pct", noisy(step(20, 0.2, 31), 2))
    s.series("batch-reports", "cpu_pct", lambda m: 95 if 15 <= m <= 30 else 10)
    s.series("batch-reports", "node_cpu_pct", lambda m: 88 if 15 <= m <= 30 else 35, labels={"node": "node-7"})
    s.log("image-resizer", "ERROR", "Container killed: OOMKilled (memory limit 2Gi)", [20, 23, 26, 29, 32, 35])
    s.log("image-resizer", "INFO", "resizing upload size=46MB format=png", [17 + i * 0.5 for i in range(40)])
    s.log("batch-reports", "INFO", "monthly ledger export started on node-7", [15])
    s.log("media-api", "ERROR", "upstream image-resizer reset connection", [20 + i * 0.4 for i in range(40)])
    s.deployment(91, "image-resizer", "v9.1.0", created=-20000, statuses=[("in_progress", -19999), ("success", -19990)])
    s.ticket("SUP-7055", "Big photos won't upload", "A photographer's 40+ MB PNG uploads keep failing.", 30, ["media"])
    s.past_incident("INC-4410", "Uploads failing at night", 40, ["image-resizer"], "Uploads failed during batch jobs.",
                    "batch-reports saturated CPU on a shared node.")
    s.fault("metrics", "timeout", times=2)
    s.answer(verdict="conclusive", service="image-resizer", category="resource_exhaustion",
             chain_keywords=["memory", "oom", "large"],
             key_evidence=[{"kind": "logs", "contains": "oomkilled"}, {"kind": "metrics", "contains": "memory"}],
             distractors=["batch-reports CPU on node-7 (INC-4410)"])
    return s


def sc_06() -> Scenario:
    """Quota limit; a ticket blames last week's release."""
    s = Scenario("sc-06", datetime(2026, 10, 21, 9, 0, tzinfo=UTC))
    s.service("report-builder", owner="analytics", tier=2, depends_on=["blob-gateway"],
              baselines={"jobs_failed_per_10m": 0})
    s.service("blob-gateway", owner="platform", tier=1,
              baselines={"write_requests_per_s": 180, "write_quota_per_s": 400})
    s.set_incident(id="INC-5106", title="Scheduled reports not delivered", severity="SEV3", impact_minute=10,
                   declared_minute=40, services=["report-builder"],
                   description="Customers did not receive their 09:00 scheduled reports.",
                   reports=["Support: three enterprise customers say the 09:00 report never arrived."])
    s.series("report-builder", "jobs_failed_per_10m", step(10, 0, 140), step=5)
    s.series("blob-gateway", "write_requests_per_s", lambda m: 180 if m < 8 else 520, step=5)
    s.series("blob-gateway", "write_quota_per_s", flat(400), step=5)
    s.series("blob-gateway", "throttled_requests_per_s", lambda m: 0 if m < 8 else 120, step=5)
    s.logs_numbered("report-builder", "ERROR", "upload report-{n}.pdf failed: 429 Too Many Requests (SlowDown) "
                    "from blob-gateway", [10 + i * 0.25 for i in range(100)])
    s.log("blob-gateway", "WARN", "write rate 520/s exceeds project quota 400/s; throttling", [8, 12, 16, 20, 24])
    s.log("report-builder", "INFO", "scheduled batch started: 4 812 reports (new: per-region split enabled)", [8])
    s.deployment(23, "report-builder", "v2.3.0", created=-10080, statuses=[("in_progress", -10079), ("success", -10070)],
                 description="per-region report split")
    s.comparison("report-builder", "v2.2.1", "v2.3.0", [("config/schedule.yaml", "@@ -2,3 +2,4 @@\n   batch_at: '09:00'\n+  split_by_region: false")])
    s.deployment(22, "report-builder", "v2.2.1", created=-30000, statuses=[("in_progress", -29999), ("success", -29990)])
    s.flag("report_region_split", "report-builder", -60, "enabled", 100, "turn on per-region reports")
    s.ticket("SUP-7070", "Reports missing since v2.3 release", "Reports stopped after last week's release.", 35, ["reports"])
    s.fault("deploys", "server_error", times=1)
    s.answer(verdict="conclusive", service="blob-gateway", category="quota_limit",
             accept=[("report-builder", "quota_limit")], partial=[("report-builder", "feature_flag")],
             chain_keywords=["quota", "429", "write"],
             key_evidence=[{"kind": "logs", "contains": "429"}, {"kind": "metrics", "contains": "quota"}],
             distractors=["report-builder v2.3.0 release (a week earlier)"],
             notes="The region-split flag tripled writes, but the failure mechanism is the write quota.")
    return s


def sc_07() -> Scenario:
    """Certificate expiry; the error text reads like a permissions problem."""
    s = Scenario("sc-07", datetime(2026, 10, 24, 0, 0, tzinfo=UTC))
    s.service("payouts-api", owner="payments", tier=1, depends_on=["bank-connector"],
              baselines={"http_error_rate_pct": 0.1})
    s.service("bank-connector", owner="payments", tier=1, baselines={"tls_handshake_failures_per_min": 0})
    s.service("iam", owner="security", tier=1)
    s.set_incident(id="INC-5107", title="Payouts rejected by partner bank", severity="SEV1", impact_minute=0,
                   declared_minute=12, services=["payouts-api"],
                   description="All payouts to the partner bank fail since midnight.",
                   alerts=[{"name": "payouts_failing", "service": "payouts-api", "minute": 1, "summary": "100% of payouts failing"}],
                   error_signature="403 Forbidden: client certificate rejected by peer (remote error: tls: bad certificate)")
    s.series("payouts-api", "http_error_rate_pct", step(0, 0.1, 100))
    s.series("bank-connector", "tls_handshake_failures_per_min", step(0, 0, 45))
    s.logs_numbered("bank-connector", "ERROR", "403 Forbidden: client certificate rejected by peer (remote error: tls: "
                    "bad certificate) payout={n}", [i * 0.3 for i in range(80)])
    s.log("bank-connector", "WARN", "client certificate CN=payouts.example expires in 1 day (notAfter 2026-10-24T00:00:00Z)",
          [-1440])
    s.log("bank-connector", "INFO", "loaded client certificate CN=payouts.example notAfter=2026-10-24T00:00:00Z", [-4320])
    s.log("iam", "INFO", "policy update: rotated read-only roles for analytics", [-30])
    s.deployment(410, "iam", "policy-410", created=-30, statuses=[("in_progress", -29), ("success", -28)], creator="iam-bot")
    s.comparison("iam", "policy-409", "policy-410", [("policies/analytics.yaml", "@@ -4 +4 @@\n-  role: analytics-ro-v1\n+  role: analytics-ro-v2")])
    s.deployment(409, "iam", "policy-409", created=-50000, statuses=[("in_progress", -49999), ("success", -49998)], creator="iam-bot")
    s.ticket("SUP-7090", "Did someone change bank permissions?", "Payouts say 403 Forbidden; was IAM changed?", 8, ["payments"])
    s.answer(verdict="conclusive", service="bank-connector", category="certificate_expiry",
             chain_keywords=["certificate", "expired", "tls"],
             key_evidence=[{"kind": "logs", "contains": "notafter"}, {"kind": "logs", "contains": "bad certificate"}],
             distractors=["iam policy-410 change 30 minutes earlier", "the word 'Forbidden'"])
    return s


def sc_08() -> Scenario:
    """DNS failure; the metrics backend times out throughout, so logs and changes must carry the case."""
    s = Scenario("sc-08", datetime(2026, 10, 27, 13, 0, tzinfo=UTC))
    s.service("payments-core", owner="payments", tier=1, depends_on=["fraud-check", "internal-dns"],
              baselines={"http_error_rate_pct": 0.2})
    s.service("fraud-check", owner="risk", tier=1, baselines={"latency_p99_ms": 80})
    s.service("internal-dns", owner="platform", tier=0)
    s.set_incident(id="INC-5108", title="Card payments declined", severity="SEV1", impact_minute=5, declared_minute=9,
                   services=["payments-core"],
                   description="A large share of card payments are declined with a generic error.",
                   alerts=[{"name": "payment_declines_high", "service": "payments-core", "minute": 6, "summary": "declines 60%"}],
                   error_signature="dial tcp: lookup fraud-check.svc.internal on 10.0.0.2:53: no such host")
    s.series("payments-core", "http_error_rate_pct", step(5, 0.2, 61))
    s.series("fraud-check", "latency_p99_ms", noisy(flat(80), 5))
    s.fault("metrics", "timeout")
    s.logs_numbered("payments-core", "ERROR", "fraud check failed for payment {n}: dial tcp: lookup "
                    "fraud-check.svc.internal on 10.0.0.2:53: no such host", [5 + i * 0.2 for i in range(120)])
    s.log("fraud-check", "INFO", "score computed", [m for m in range(-20, 30, 1)])
    s.log("internal-dns", "INFO", "zone svc.internal reloaded: 212 records (was 213)", [4])
    s.deployment(5501, "internal-dns", "zone-5501", created=3, statuses=[("in_progress", 3.5), ("success", 4)],
                 creator="dns-bot", description="zone cleanup")
    s.comparison("internal-dns", "zone-5500", "zone-5501", [("zones/svc.internal.zone",
                 "@@ -88,4 +88,3 @@\n fraud-api.svc.internal.     300 IN CNAME fraud-check-lb.internal.\n-fraud-check.svc.internal.   300 IN CNAME fraud-check-lb.internal.\n ledger.svc.internal.        300 IN A 10.0.4.12")],
                 commits=["Remove duplicate fraud-check alias (use fraud-api)"])
    s.deployment(5500, "internal-dns", "zone-5500", created=-40000, statuses=[("in_progress", -39999), ("success", -39998)], creator="dns-bot")
    s.deployment(330, "fraud-check", "v3.3.0", created=-200, statuses=[("in_progress", -199), ("success", -190)])
    s.answer(verdict="conclusive", service="internal-dns", category="dns_failure",
             accept=[("internal-dns", "config_change")], partial=[("fraud-check", "dns_failure")],
             chain_keywords=["dns", "fraud-check", "record"],
             key_evidence=[{"kind": "config", "contains": "fraud-check.svc.internal"},
                           {"kind": "logs", "contains": "no such host"}],
             distractors=["fraud-check v3.3.0 deploy", "metrics unavailable"])
    return s


def sc_09() -> Scenario:
    """Retry storm: the trigger was rolled back but the load persists."""
    s = Scenario("sc-09", datetime(2026, 10, 30, 16, 0, tzinfo=UTC))
    s.service("api-gateway", owner="platform", tier=0, depends_on=["auth-svc"],
              baselines={"upstream_requests_per_s": 2000, "retries_per_s": 15})
    s.service("auth-svc", owner="identity", tier=0, baselines={"request_rate_rps": 2000, "cpu_pct": 45})
    s.set_incident(id="INC-5109", title="Logins slow and failing after rollback", severity="SEV1", impact_minute=10,
                   declared_minute=14, services=["auth-svc", "api-gateway"],
                   description="Logins failed after an auth release; the release was rolled back at 16:18 but "
                               "logins are still failing.",
                   alerts=[{"name": "auth_errors", "service": "auth-svc", "minute": 10, "summary": "auth 5xx above 20%"}])
    s.series("auth-svc", "request_rate_rps", lambda m: 2000 if m < 10 else 9800)
    s.series("auth-svc", "cpu_pct", lambda m: 45 if m < 10 else 99)
    s.series("auth-svc", "http_error_rate_pct", lambda m: 0.1 if m < 10 else (45 if m < 18 else 38))
    s.series("api-gateway", "retries_per_s", lambda m: 15 if m < 10 else 7800)
    s.series("api-gateway", "upstream_requests_per_s", lambda m: 2000 if m < 10 else 9800)
    s.log("api-gateway", "WARN", "retrying auth-svc request (attempt 5 of 5, backoff 0ms)", [10 + i * 0.1 for i in range(300)])
    s.log("auth-svc", "ERROR", "request queue full, rejecting", [11 + i * 0.2 for i in range(150)])
    s.log("auth-svc", "INFO", "rollback to v7.0.3 complete", [18])
    s.deployment(711, "auth-svc", "v7.1.0", created=8, statuses=[("in_progress", 9), ("success", 10), ("inactive", 18)],
                 description="token cache rework (rolled back)")
    s.deployment(712, "auth-svc", "v7.0.3", created=17, statuses=[("in_progress", 17.5), ("success", 18)], description="rollback")
    s.deployment(703, "auth-svc", "v7.0.3-orig", created=-15000, statuses=[("in_progress", -14999), ("success", -14990)])
    s.comparison("auth-svc", "v7.0.3-orig", "v7.1.0", [("src/token/cache.go", "@@ -40,3 +40,6 @@\n+// warm cache lazily\n+cache.Warm(false)")])
    s.deployment(201, "api-gateway", "gw-201", created=-2880, statuses=[("in_progress", -2879), ("success", -2878)],
                 description="retry policy update", creator="platform-bot")
    s.comparison("api-gateway", "gw-200", "gw-201", [("routes/auth.yaml",
                 "@@ -6,4 +6,4 @@\n   retries:\n-    attempts: 2\n-    backoff_ms: 200\n+    attempts: 5\n+    backoff_ms: 0")],
                 commits=["Retry auth more aggressively for resilience"])
    s.deployment(200, "api-gateway", "gw-200", created=-30000, statuses=[("in_progress", -29999), ("success", -29998)], creator="platform-bot")
    s.fault("logs", "partial", coverage=0.4)
    s.answer(verdict="conclusive", service="api-gateway", category="retry_storm",
             accept=[("api-gateway", "config_change")], partial=[("auth-svc", "bad_deploy")],
             chain_keywords=["retr", "backoff", "load"],
             key_evidence=[{"kind": "config", "contains": "attempts"}, {"kind": "metrics", "contains": "retries"}],
             distractors=["auth-svc v7.1.0 (already rolled back)"],
             notes="The release triggered a brief failure; 5 retries with no backoff keep auth-svc saturated.")
    return s


def sc_10() -> Scenario:
    """Clock skew: one node's timestamps are ahead, so logs appear to precede the change that caused them."""
    s = Scenario("sc-10", datetime(2026, 11, 2, 7, 0, tzinfo=UTC))
    s.service("session-svc", owner="identity", tier=1, depends_on=["session-store"],
              baselines={"token_rejections_per_min": 2})
    s.service("session-store", owner="platform", tier=1)
    s.service("ntp", owner="platform", tier=0)
    s.set_incident(id="INC-5110", title="Users logged out unexpectedly", severity="SEV2", impact_minute=12,
                   declared_minute=22, services=["session-svc"],
                   description="Some users are logged out right after signing in.",
                   alerts=[{"name": "token_rejections_high", "service": "session-svc", "minute": 13, "summary": "token rejections spike"}])
    s.series("session-svc", "token_rejections_per_min", step(12, 2, 340))
    s.series("session-svc", "clock_offset_ms", lambda m: 0 if m < 9 else 241000, labels={"node": "node-b"})
    s.series("session-svc", "clock_offset_ms", flat(3), labels={"node": "node-a"})
    s.log("session-svc", "ERROR", "token rejected: iat is in the future (issued_at > now + leeway 30s)",
          [8 + i * 0.3 for i in range(60)], node="node-b")
    s.log("ntp", "WARN", "node-b: chrony lost all time sources; free-running", [9])
    s.log("session-svc", "INFO", "token issued", [m for m in range(0, 30)], node="node-a")
    s.deployment(9, "session-svc", "config-9", created=10, statuses=[("in_progress", 10.5), ("success", 11)], creator="config-bot")
    s.comparison("session-svc", "config-8", "config-9", [("env/production.env", "@@ -2 +2 @@\n-TOKEN_LEEWAY_SECONDS=60\n+TOKEN_LEEWAY_SECONDS=30")],
                 commits=["Tighten token leeway"])
    s.deployment(8, "session-svc", "config-8", created=-20000, statuses=[("in_progress", -19999), ("success", -19998)], creator="config-bot")
    s.answer(verdict="conclusive", service="session-svc", category="clock_skew", accept=[("ntp", "clock_skew")],
             partial=[("session-svc", "config_change")], chain_keywords=["clock", "node-b", "future"],
             key_evidence=[{"kind": "metrics", "contains": "clock_offset"}, {"kind": "logs", "contains": "free-running"}],
             distractors=["token leeway config change"],
             notes="node-b's clock is four minutes ahead; its log lines appear before the config change. The leeway "
                   "change made a latent skew visible but does not explain a four-minute offset.")
    return s


def sc_11() -> Scenario:
    """Silent data-pipeline failure: no alerts, only a ticket and a business metric."""
    s = Scenario("sc-11", datetime(2026, 11, 5, 10, 0, tzinfo=UTC))
    s.service("catalog-admin", owner="catalog", tier=2, depends_on=["product-events"])
    s.service("product-events", owner="platform", tier=1)
    s.service("search-indexer", owner="search", tier=2, depends_on=["product-events", "search-cluster"],
              baselines={"consumer_lag_messages": 20, "documents_indexed_per_min": 300})
    s.service("search-cluster", owner="search", tier=1, baselines={"query_latency_p99_ms": 120})
    s.service("search-api", owner="search", tier=1, depends_on=["search-cluster"], baselines={"http_error_rate_pct": 0.1})
    s.set_incident(id="INC-5111", title="New products missing from search", severity="SEV3", impact_minute=-240,
                   declared_minute=0, services=["search-api"],
                   description="Merchandisers say products published this morning do not appear in search.",
                   reports=["Merchandising: products added since about 06:00 cannot be found in search."])
    s.series("search-indexer", "consumer_lag_messages", lambda m: 20 if m < -240 else 20 + (m + 240) * 31, start=-480, end=10, step=10)
    s.series("search-indexer", "documents_indexed_per_min", lambda m: 300 if m < -240 else 0, start=-480, end=10, step=10)
    s.series("search-api", "http_error_rate_pct", noisy(flat(0.1), 0.03), start=-480, end=10, step=10)
    s.series("search-cluster", "query_latency_p99_ms", noisy(flat(120), 8), start=-480, end=10, step=10)
    s.log("search-indexer", "ERROR", "failed to deserialize ProductUpdated at offset 88123401: unknown enum value "
          "'PREORDER' for field availability; consumer paused (no dead-letter configured)", [-240])
    s.log("search-indexer", "INFO", "consumer paused, waiting for operator", [-230, -170, -110, -50])
    s.log("search-api", "INFO", "query ok", [m for m in range(-60, 10, 5)])
    s.deployment(612, "catalog-admin", "v6.12.0", created=-250, statuses=[("in_progress", -249), ("success", -245)],
                 description="pre-order support")
    s.comparison("catalog-admin", "v6.11.3", "v6.12.0", [("src/models/availability.ts",
                 "@@ -1,4 +1,5 @@\n export enum Availability {\n   IN_STOCK = 'IN_STOCK',\n   OUT_OF_STOCK = 'OUT_OF_STOCK',\n+  PREORDER = 'PREORDER',\n }")])
    s.deployment(611, "catalog-admin", "v6.11.3", created=-12000, statuses=[("in_progress", -11999), ("success", -11990)])
    s.deployment(77, "search-cluster", "es-8.15.2", created=-1500, statuses=[("in_progress", -1499), ("success", -1400)],
                 description="minor version upgrade")
    s.ticket("CAT-301", "New products not searchable", "Products published after 06:00 are missing from search.", -20, ["search"])
    s.fault("tickets", "timeout", times=1)
    s.fault("incidents", "server_error")
    s.answer(verdict="conclusive", service="search-indexer", category="data_pipeline_failure",
             accept=[("catalog-admin", "schema_change")], chain_keywords=["preorder", "consumer", "paused"],
             key_evidence=[{"kind": "logs", "contains": "deserialize"}, {"kind": "metrics", "contains": "consumer_lag"}],
             distractors=["search-cluster upgrade the day before", "search-api is healthy"])
    return s


def sc_12() -> Scenario:
    """Silent telemetry gap: the error-rate graph is flat at zero because the metrics stopped arriving."""
    s = Scenario("sc-12", datetime(2026, 11, 8, 15, 0, tzinfo=UTC))
    s.service("billing-api", owner="billing", tier=1, depends_on=["billing-db"], baselines={"http_error_rate_pct": 0.3})
    s.service("billing-db", owner="data", tier=1)
    s.service("metrics-agent", owner="platform", tier=1)
    s.set_incident(id="INC-5112", title="Billing error dashboard flat and invoices failing", severity="SEV2",
                   impact_minute=-60, declared_minute=0, services=["billing-api"],
                   description="The billing error-rate dashboard shows exactly zero for the last two hours, yet "
                               "finance says invoice generation is failing.",
                   reports=["Finance: invoice runs since 13:00 end with errors; dashboard says 0% errors."])
    s.series("billing-api", "http_error_rate_pct", lambda m: 0.3, start=-180, end=-120)
    s.series("billing-api", "http_error_rate_pct", flat(0.0), start=-119, end=5, labels={"source": "recording-rule"})
    s.series("metrics-agent", "scrape_success_ratio", lambda m: 1.0 if m < -120 else 0.0, start=-180, end=5,
             labels={"target": "billing-api"})
    s.log("metrics-agent", "ERROR", "scrape billing-api:9102 failed: connection refused (exporter not listening)",
          [-120 + i * 5 for i in range(25)])
    s.log("billing-api", "ERROR", "invoice generation failed: deadlock detected on table invoices",
          [-60 + i * 2 for i in range(30)])
    s.log("billing-api", "INFO", "metrics exporter disabled by config (METRICS_PORT unset)", [-121])
    s.deployment(55, "billing-api", "v5.5.0", created=-123, statuses=[("in_progress", -122), ("success", -121)])
    s.comparison("billing-api", "v5.4.9", "v5.5.0", [("deploy/values.yaml", "@@ -12,4 +12,3 @@\n env:\n-  METRICS_PORT: \"9102\"\n   LOG_LEVEL: info"),
                                                      ("src/invoices/batch.py", "@@ -30,3 +30,4 @@\n+    with lock_table('invoices'):")],
                 commits=["Clean up env", "Serialise invoice batches"])
    s.deployment(54, "billing-api", "v5.4.9", created=-14000, statuses=[("in_progress", -13999), ("success", -13990)])
    s.answer(verdict="conclusive", service="billing-api", category="telemetry_gap",
             accept=[("billing-api", "bad_deploy"), ("billing-api", "code_defect")],
             partial=[("metrics-agent", "telemetry_gap")], chain_keywords=["metrics", "v5.5.0", "invoice"],
             key_evidence=[{"kind": "metrics", "contains": "scrape"}, {"kind": "logs", "contains": "deadlock"}],
             distractors=["the dashboard's zero error rate"],
             notes="v5.5.0 both disabled the exporter (hiding errors) and introduced the invoice deadlock.")
    return s


def sc_13() -> Scenario:
    """False alarm: expected month-end load, documented in the runbook."""
    s = Scenario("sc-13", datetime(2026, 11, 1, 0, 0, tzinfo=UTC))
    s.service("ledger-api", owner="finance-eng", tier=2, depends_on=["ledger-db"],
              baselines={"latency_p99_ms": 400, "http_error_rate_pct": 0.1})
    s.service("ledger-db", owner="data", tier=2)
    s.service("month-end-close", owner="finance-eng", tier=3, depends_on=["ledger-api"])
    s.context["runbooks"]["ledger-api"] = ("Month-end close runs at 00:00 UTC on the 1st for about 45 minutes; "
                                          "p99 latency up to 3.5s is expected and needs no action if errors stay below 0.5%.")
    s.set_incident(id="INC-5113", title="Ledger latency alert at midnight", severity="SEV3", impact_minute=2,
                   declared_minute=10, services=["ledger-api"], description="Latency alert fired on ledger-api.",
                   alerts=[{"name": "ledger_latency_high", "service": "ledger-api", "minute": 2, "summary": "p99 > 2s"}])
    s.series("ledger-api", "latency_p99_ms", lambda m: 3100 if 0 <= m <= 45 else 400)
    s.series("ledger-api", "http_error_rate_pct", noisy(flat(0.1), 0.03))
    s.series("ledger-api", "request_rate_rps", lambda m: 900 if 0 <= m <= 45 else 120)
    s.log("month-end-close", "INFO", "month-end close started for 2026-10", [0])
    s.log("ledger-api", "INFO", "posting batch committed", [m for m in range(0, 30)])
    s.past_incident("INC-4801", "Ledger latency alert", 31, ["ledger-api"], "Latency alert at 00:02 on the 1st.",
                    "Expected month-end close load; no action.")
    s.answer(verdict="no_incident", notes="Documented, expected month-end load with normal error rates.")
    return s


def sc_14() -> Scenario:
    """Inconclusive: two plausible causes, and the telemetry that would decide is unavailable."""
    s = Scenario("sc-14", datetime(2026, 11, 11, 19, 0, tzinfo=UTC))
    s.service("cart-api", owner="commerce", tier=1, depends_on=["cart-cache"], baselines={"http_502_per_min": 0})
    s.service("cart-cache", owner="platform", tier=1)
    s.service("edge-lb", owner="platform", tier=0, depends_on=["cart-api"])
    s.set_incident(id="INC-5114", title="Brief burst of 502s on cart", severity="SEV3", impact_minute=10,
                   declared_minute=30, services=["cart-api", "edge-lb"],
                   description="For about six minutes customers saw 502 errors adding to cart; it recovered on its own.",
                   alerts=[{"name": "cart_502", "service": "edge-lb", "minute": 10, "resolved_minute": 16,
                            "summary": "502s on /cart"}])
    s.series("edge-lb", "http_502_per_min", lambda m: 140 if 10 <= m <= 16 else 0)
    s.fault("traces", "no_data")
    s.fault("logs", "no_data", app="edge-lb")
    s.log("cart-api", "WARN", "slow cart-cache response 900ms", [9, 12])
    s.log("cart-api", "INFO", "pod cart-api-7f9c restarted (reason: unknown)", [11])
    s.log("edge-lb", "INFO", "health check config reloaded", [9])
    s.past_incident("INC-4702", "cart 502 burst", 50, ["edge-lb"], "502s for 4 minutes.", "LB health checks flapped.")
    s.past_incident("INC-4555", "cart errors", 120, ["cart-api"], "Errors for 5 minutes.", "A pod restart dropped in-flight requests.")
    s.answer(verdict="inconclusive", partial=[("edge-lb", "config_change"), ("cart-api", "resource_exhaustion")],
             missing_evidence_keywords=["load balancer", "lb", "health", "pod", "restart", "kubernetes", "event"],
             notes="A health-check reload and a pod restart both fit; LB logs and traces are unavailable.")
    return s


if __name__ == "__main__":
    for build in (sc_01, sc_02, sc_03, sc_04, sc_05, sc_06, sc_07, sc_08, sc_09, sc_10, sc_11, sc_12, sc_13, sc_14):
        print("wrote", build().write())
