"""The fix-PR gate (docs/FIX_PROTOCOL.md): each step refuses on its own, and the tiers come from the diff alone."""

from datetime import UTC, datetime

from incident_investigator.application.fix.gate import FixPlan, NoFix, invert_patch, plan_fix
from incident_investigator.domain.report import Report

IMPACT = datetime(2027, 1, 21, 21, 0, tzinfo=UTC)
PATCH = "-HTTP_CLIENT_TIMEOUT_MS=3000\n+HTTP_CLIENT_TIMEOUT_MS=150"


def report(**over) -> Report:
    base = dict(incident_id="INC-1", system="single-verified", verdict="conclusive",
                summary="s", root_cause={"service": "stock-gw", "category": "config_change", "causal_chain": ["x"]},
                hypotheses=[], unexplained_probability=0.0,
                facts=[{"id": "F-1", "claim": "c", "evidence_ids": ["ev:cfg-1"]}],
                termination_reason="agent finished", termination_checks={"critic_approved": True})
    return Report.model_validate({**base, **over})


def diff(eid="ev:cfg-1", head="v3.39.6", base="v3.39.5", commits=1, files=(("env/production.env", PATCH),)):
    return {"id": eid, "kind": "config", "source": "change/config", "connector": "github-compare",
            "query": {"service": "stock-gw", "base": base, "head": head},
            "summary": f"{base}...{head}: {commits} commits, {len(files)} files changed",
            "records": [{"filename": f, "status": "modified", "patch": p} for f, p in files]}


def deploys(*refs_at):
    return {"id": "ev:dep-1", "kind": "deploys", "source": "change/deploys", "connector": "github-deployments",
            "query": {"service": "stock-gw", "start": "a", "end": "b"}, "summary": "d",
            "records": [{"ref": r, "created_at": at} for r, at in refs_at]}


def test_invert_patch_swaps_lines_and_hunk_sides():
    assert invert_patch(PATCH) == "-HTTP_CLIENT_TIMEOUT_MS=150\n+HTTP_CLIENT_TIMEOUT_MS=3000"
    assert invert_patch("@@ -4,7 +4,6 @@ db:\n ctx\n-a\n+b\n tail") == "@@ -4,6 +4,7 @@ db:\n ctx\n-b\n+a\n tail"
    assert invert_patch(invert_patch("@@ -1 +1 @@\n-a\n+b")) == "@@ -1 +1 @@\n-a\n+b"


def test_single_commit_release_is_a_revert():
    plan = plan_fix(report(), {"a": diff()}, IMPACT, critic_verdict="approve")
    assert isinstance(plan, FixPlan) and plan.tier == 1 and plan.head == "v3.39.6"
    assert plan.files == ["env/production.env"] and plan.patch["env/production.env"] == invert_patch(PATCH)


def test_each_step_refuses():
    assert plan_fix(report(verdict="inconclusive"), {"a": diff()}, IMPACT, critic_verdict="approve").step == 1
    assert plan_fix(report(termination_checks={"critic_approved": False}), {"a": diff()}, IMPACT, critic_verdict="approve").step == 2
    assert plan_fix(report(), {"a": diff()}, IMPACT, critic_verdict=None).step == 2         # no critic (single agent)
    assert plan_fix(report(), {"a": diff()}, IMPACT, critic_verdict="challenge").step == 2
    rc = {"service": "stock-gw", "category": "feature_flag", "causal_chain": ["x"]}
    assert plan_fix(report(root_cause=rc), {"a": diff()}, IMPACT, critic_verdict="approve").step == 3
    assert plan_fix(report(), {}, IMPACT, critic_verdict="approve").step == 4
    two = {"a": diff(), "b": diff("ev:cfg-2", head="v3.39.4", base="v3.39.3")}
    assert isinstance(plan_fix(report(), two, IMPACT, critic_verdict="approve"), FixPlan)            # the cited one is kept
    assert plan_fix(report(facts=[]), two, IMPACT, critic_verdict="approve").step == 5                # neither cited: ambiguous
    later = deploys(("v3.39.6", "2027-01-21T20:52:00Z"), ("v3.39.7", "2027-01-21T20:58:00Z"))
    refused = plan_fix(report(), {"a": diff(), "d": later}, IMPACT, critic_verdict="approve")
    assert isinstance(refused, NoFix) and refused.step == 6 and "v3.39.7" in refused.reason
    after = deploys(("v3.39.6", "2027-01-21T20:52:00Z"), ("v3.39.7", "2027-01-21T21:30:00Z"))
    assert isinstance(plan_fix(report(), {"a": diff(), "d": after}, IMPACT, critic_verdict="approve"), FixPlan)  # a release after impact is not it


def test_tiers_from_the_diff():
    mig = diff(files=(("migrations/0412_rename.sql", "+ALTER TABLE t RENAME COLUMN a TO a_v2;"),))
    assert plan_fix(report(), {"a": mig}, IMPACT, critic_verdict="approve").tier == 3
    mixed = diff(commits=2, files=(("config/database.yaml", "-  pool_size: 50\n+  pool_size: 10"),
                                   ("src/refunds.py", "+    raise ValueError()")))
    plan = plan_fix(report(), {"a": mixed}, IMPACT, critic_verdict="approve")
    assert plan.tier == 2 and plan.files == ["config/database.yaml"] and list(plan.patch) == ["config/database.yaml"]
    code = diff(commits=2, files=(("src/a.py", "-x\n+y"),))
    assert plan_fix(report(), {"a": code}, IMPACT, critic_verdict="approve").tier == 3


def test_files_that_do_not_invert_go_to_tier_3():
    added = diff(files=(("src/new.py", "+x"),))
    added["records"][0]["status"] = "added"
    assert plan_fix(report(), {"a": added}, IMPACT, critic_verdict="approve").tier == 3
    nopatch = diff()
    nopatch["records"][0]["patch"] = ""
    assert plan_fix(report(), {"a": nopatch}, IMPACT, critic_verdict="approve").tier == 3
