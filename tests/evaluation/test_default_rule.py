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
