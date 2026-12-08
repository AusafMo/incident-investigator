"""Every system, scripted end to end, sends the same model requests and produces the same outputs as it did before
the core/experiments split (tests/fixtures/parity.json, recorded on the tree before the split).

A request fingerprint covers the replay key (model, messages, tools, keyed options) and a digest of everything else
sent: instructions, every option and message author names. Outputs are compared after dropping timestamps.
"""

import json

import pytest

from tests.application.parity import FIXTURE, RUNS, run

EXPECTED = json.loads(FIXTURE.read_text())


@pytest.mark.parametrize(("system", "variant"), RUNS, ids=[f"{s}-{v}" for s, v in RUNS])
async def test_requests_and_outputs_are_unchanged(tmp_path, system, variant):
    expected = EXPECTED[f"{system}/{variant}"]
    got = await run(system, variant, tmp_path)
    assert got["verdict"] == expected["verdict"]
    assert len(got["requests"]) == len(expected["requests"])
    for i, (g, e) in enumerate(zip(got["requests"], expected["requests"], strict=True)):
        assert g == e, f"model request {i} ({e[0]}) differs"
    assert got["outputs"] == expected["outputs"]
