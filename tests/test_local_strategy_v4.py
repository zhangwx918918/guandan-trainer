import json

import backend.local_strategy_v4 as v4


def test_champion_weights_loader_reads_weights(tmp_path, monkeypatch):
    path = tmp_path / "champion.json"
    weights = [0.01 * i for i in range(50)]
    path.write_text(json.dumps({"weights": weights}), encoding="utf-8")
    monkeypatch.setattr(v4, "CHAMPION_PATH", path)
    monkeypatch.setattr(v4, "_cached_mtime", None)
    monkeypatch.setattr(v4, "_cached_weights", None)
    loaded = v4._load_champion_weights()
    assert loaded == tuple(weights)


def test_champion_weights_loader_missing_returns_none(tmp_path, monkeypatch):
    monkeypatch.setattr(v4, "CHAMPION_PATH", tmp_path / "missing.json")
    monkeypatch.setattr(v4, "_cached_mtime", None)
    monkeypatch.setattr(v4, "_cached_weights", None)
    assert v4._load_champion_weights() is None
