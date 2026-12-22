"""Tests for tools/simulate_pacing.py (Monte Carlo seed pacing simulator)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "tools"))

import simulate_pacing as sim  # noqa: E402


@pytest.fixture(scope="module")
def raw_data():
    return sim.load_apworld_data()


def test_load_apworld_data(raw_data):
    assert "Cascade Kingdom" in raw_data.regions
    assert len(raw_data.locations) > 400
    assert len(raw_data.items) > 40


@pytest.mark.parametrize("preset_name", [
    "default",
    "capturesanity",
    "festival",
    "festival_caps",
    "lean",
    "min_moons",
    "talkatoo",
    "difficult",
    "dark_side",
    "moon_hunt",
    "open_forks",
    "passes",
    "shops",
])
def test_presets_fill_and_beat(raw_data, preset_name):
    report = sim.run_monte_carlo(
        raw_data,
        sim.PRESETS[preset_name],
        seeds=5,
        rng_seed=123,
        label=preset_name,
    )
    assert report["locations"] > 0
    assert report["progression_items"] > 0
    assert report["fill_success_pct"] == 100.0
    assert report["beatable_pct"] == 100.0
    assert report["spheres_to_goal"]["mean"] >= 1.0
    assert 0.0 < report["check_utilization_pct"]["mean"] <= 100.0
    assert "Cascade Kingdom" in report["kingdom_unlock_spheres"]


def test_festival_drops_post_metro_regions_and_items(raw_data):
    w_full = sim.build_compiled_world(raw_data, sim.PRESETS["capturesanity"])
    w_fest = sim.build_compiled_world(raw_data, sim.PRESETS["festival_caps"])
    assert len(w_fest.locations) < len(w_full.locations)
    assert "Moon Kingdom" not in w_fest.active_kingdoms
    assert "Pokio" not in w_fest.progression_set
    assert w_fest.victory_region == "Metro Kingdom"


def test_reproducible_with_same_rng_seed(raw_data):
    r1 = sim.run_monte_carlo(raw_data, sim.PRESETS["capturesanity"], seeds=5, rng_seed=99, label="a")
    r2 = sim.run_monte_carlo(raw_data, sim.PRESETS["capturesanity"], seeds=5, rng_seed=99, label="a")
    assert r1 == r2


def test_cli_json_output(capsys):
    rc = sim.main(["--preset", "festival,festival_caps", "--seeds", "3", "--rng-seed", "7", "--json"])
    assert rc == 0
    out = capsys.readouterr().out
    parsed = json.loads(out)
    assert len(parsed) == 2
    assert parsed[0]["label"] == "festival"
    assert parsed[1]["label"] == "festival_caps"
    assert parsed[0]["fill_success_pct"] == 100.0
