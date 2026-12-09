"""The pre-registered default-change rule (docs/EVAL_PROTOCOL_R3.md §1) in scripts/analyze_final.py."""

import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("analyze_final", Path(__file__).parents[2] / "scripts" / "analyze_final.py")
af = importlib.util.module_from_spec(spec)
spec.loader.exec_module(af)
C, V = af.C, af.V


def results(est=0.08, lo=0.01, conclusive=0.0, itb=0.0, tokens=1.0):
    fresh = {"metrics": {"score_strict": {f"{C} - {V}": {"estimate": est, "ci95": [lo, 0.2]}}},
             "subsets": {f"conclusive truths: {C} - {V}": {"estimate": conclusive}},
             "cost_vs_default": {C: {"tokens": [tokens, 0.9, 1.1]}}}
    return fresh, {"subsets": {f"new ITBench scenarios: {C} - {V}": {"estimate": itb}}}


def test_all_conditions_met_changes_the_default():
    assert af.default_rule(*results())[0]


def test_each_condition_alone_keeps_single_verified():
    for kw in ({"est": 0.04}, {"lo": 0.0}, {"conclusive": -0.06}, {"itb": -0.06}, {"tokens": 1.16}):
        assert not af.default_rule(*results(**kw))[0], kw


def test_missing_input_keeps_single_verified():
    fresh, itb = results()
    del itb["subsets"][f"new ITBench scenarios: {C} - {V}"]
    ok, lines = af.default_rule(fresh, itb)
    assert not ok and "keep single-verified" in lines[-1]


def round4(est=0.08, lo=0.01, conclusive=0.0, itb=0.0, tokens=1.0):
    T = af.T
    fresh = {"metrics": {"score_strict": {f"{T} - {V}": {"estimate": est, "ci95": [lo, 0.2]}}},
             "subsets": {f"conclusive truths: {T} - {V}": {"estimate": conclusive}},
             "cost_vs_default": {T: {"tokens": [tokens, 0.9, 1.1]}}}
    return fresh, {"subsets": {f"new ITBench scenarios: {T} - {V}": {"estimate": itb}}}


def test_round4_rule_considers_the_forked_team():
    ok, lines = af.default_rule(*round4(), round_=4)
    assert ok and "change the default to team-fork" in lines[-1] and "R4" in lines[0]
    for kw in ({"est": 0.04}, {"lo": 0.0}, {"conclusive": -0.06}, {"itb": -0.06}):
        ok, lines = af.default_rule(*round4(**kw), round_=4)
        assert not ok and lines[-1] == "**Decision: keep single-verified.**", kw


def test_round4_better_but_costlier_is_offered_not_made_default():
    ok, lines = af.default_rule(*round4(tokens=2.4), round_=4)
    assert not ok and "offer team-fork as an opt-in" in lines[-1]
