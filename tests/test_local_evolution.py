from backend.local_evolution import effective_params, load_state, save_state


def test_effective_params_uses_defaults_and_overrides():
    params = effective_params({})
    assert params["samples"] == 24
    assert params["pass_offset"] == 0.0
    params = effective_params({"params": {"samples": 30, "pass_offset": -5.0}})
    assert params["samples"] == 30
    assert params["pass_offset"] == -5.0


def test_save_load_roundtrip(tmp_path):
    path = tmp_path / "policy.json"
    state = {"generation": 2, "params": {"samples": 28}, "history": [{"generation": 1}]}
    save_state(state, path)
    loaded = load_state(path)
    assert loaded["generation"] == 2
    assert loaded["params"]["samples"] == 28
    assert loaded["history"][0]["generation"] == 1
