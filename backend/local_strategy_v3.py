"""本地策略 v3：以 guandan_master_bot 为底座的默认本地策略。

通过环境变量 GUANDAN_LOCAL_ENGINE=v15 可回退到旧 v1.5；v1.5 保留为回退与基准对照。
`backend/local_policy_params.json` 若存在，会把自对弈进化出的参数合并到 strong 档。
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

import backend.guandan_master_bot as _gmb
from backend.guandan_master_bot import choose_move as _master_choose

_POLICY_PATH = Path(__file__).resolve().with_name("local_policy_params.json")
_cached_mtime: float | None = None


def _apply_tuned_params() -> None:
    global _cached_mtime
    if not _POLICY_PATH.exists():
        return
    try:
        mtime = _POLICY_PATH.stat().st_mtime
    except OSError:
        return
    if _cached_mtime == mtime:
        return
    try:
        data = json.loads(_POLICY_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    params = data.get("params", data) if isinstance(data, dict) else {}
    if not isinstance(params, dict):
        return
    base = copy.deepcopy(_gmb._STRENGTH_PRESETS["strong"])
    for key, value in params.items():
        if key in base and isinstance(value, (int, float)):
            base[key] = value
        elif key in _gmb._TUNE and isinstance(value, (int, float)):
            _gmb._TUNE[key] = float(value)
    _gmb._STRENGTH_PRESETS["strong"] = base
    _cached_mtime = mtime


def choose_local_move_v3(
    role,
    valid_moves,
    last_move=None,
    remaining_counts=None,
    hand_cards=None,
    history=None,
    finished_players=None,
    strength: str | None = None,
):
    _apply_tuned_params()
    return _master_choose(
        role,
        valid_moves,
        last_move=last_move,
        remaining_counts=remaining_counts,
        hand_cards=hand_cards,
        history=history,
        finished_players=finished_players,
        strength=strength or os.environ.get("MASTER_BOT_STRENGTH", "strong"),
    )
