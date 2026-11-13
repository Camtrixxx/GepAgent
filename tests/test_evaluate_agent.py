"""Acceptance runs must isolate user writes without losing installed assets."""

import os

import pytest

from scripts.evaluate_agent import ROOT, configure_case, isolate_environment


def test_latency_override_sets_active_preset_without_changing_model():
    config = {"agents": {"defaults": {"modelPreset": "main", "model": "original-model"}},
              "modelPresets": {"main": {"model": "selected-model", "reasoningEffort": None},
                               "other": {"model": "other-model", "reasoningEffort": "high"}}}
    configure_case(config, {"reasoning_effort": "low"})
    assert config["agents"]["defaults"]["reasoningEffort"] == "low"
    assert config["modelPresets"]["main"] == {"model": "selected-model", "reasoningEffort": "low"}
    assert config["agents"]["defaults"]["model"] == "original-model"
    assert config["modelPresets"]["other"]["reasoningEffort"] == "high"


@pytest.mark.parametrize("data_override,asset_override", [
    (None, None), ("production-data", None), ("production-data", "separate-assets"),
])
def test_isolation_keeps_reference_assets(tmp_path, monkeypatch, data_override, asset_override):
    monkeypatch.delenv("GEP_DATA", raising=False)
    monkeypatch.delenv("GEP_XUANNV_ROOT", raising=False)
    monkeypatch.delenv("GEP_CONFIG", raising=False)
    if data_override:
        monkeypatch.setenv("GEP_DATA", str(tmp_path / data_override))
    if asset_override:
        monkeypatch.setenv("GEP_XUANNV_ROOT", str(tmp_path / asset_override))
    source_data = tmp_path / data_override if data_override else ROOT / "data"
    expected_assets = tmp_path / asset_override if asset_override else source_data / "external/xuannv_haidian_gep"
    case = tmp_path / "case"
    config = case / "instance/config.json"

    isolate_environment(case, config)

    assert os.environ["GEP_XUANNV_ROOT"] == str(expected_assets.resolve())
    assert os.environ["GEP_DATA"] == str(case / "data")
    assert os.environ["GEP_CONFIG"] == str(config)
