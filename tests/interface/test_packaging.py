"""What a `pip install` gets: the demo worlds inside the package, found from any directory, and the CLI commands the
README documents."""

import filecmp
import os
from pathlib import Path

from incident_investigator.interface.cli import build_parser, scenario_path
from incident_investigator.simulation import scenarios

REPO = Path(__file__).parents[2]


def test_bundled_demo_worlds_match_the_repository_copies():
    for name in ("dev-01", "dev-02", "dev-03"):
        cmp = filecmp.dircmp(scenarios.BUNDLED / name, REPO / "data" / "scenarios" / name)
        stack = [cmp]
        while stack:
            c = stack.pop()
            assert not (c.left_only or c.right_only or c.diff_files), (name, c.left_only, c.right_only, c.diff_files)
            stack += c.subdirs.values()


def test_demo_worlds_are_found_outside_the_repository(tmp_path):
    here = os.getcwd()
    os.chdir(tmp_path)
    try:
        assert scenario_path("dev-01") == scenarios.BUNDLED / "dev-01"
        assert [p.name for p in scenarios.available(("dev-",))] == ["dev-01", "dev-02", "dev-03"]
        try:
            scenario_path("sc-01")
        except SystemExit as exc:
            assert "dev-01" in str(exc) and "--live" in str(exc)
        else:
            raise AssertionError("sc-01 is repository data and must not be found here")
    finally:
        os.chdir(here)


def test_readme_commands_parse():
    parser = build_parser()
    for argv in (["investigate", "dev-01"], ["enqueue", "dev-01", "dev-02"], ["worker"], ["console"], ["up"],
                 ["eval", "--batch", "mine", "--repeats", "1"], ["review"]):
        parser.parse_args(argv)
    args = parser.parse_args(["eval", "--batch", "x"])
    assert args.systems == "single-verified,single-agent"  # core systems only: no extra needed by default
