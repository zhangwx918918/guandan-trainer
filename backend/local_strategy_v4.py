"""本地策略 v4：以 CodexBot（codex_bot.py + search.dll）为底座的默认策略。

自对弈进化产生的 champion 写在 `backend/codex_runs/champion.json`；
存在且更新时自动加载，否则使用 codex_bot 内置的 TRAINED 权重。
环境变量 CODEX_BOT_STRENGTH=fast|strong|max 可切档；GUANDAN_LOCAL_ENGINE=v3|v15 可回退。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from backend.codex_bot import choose_move as _codex_choose

CHAMPION_PATH = Path(__file__).resolve().parent / "codex_runs" / "champion.json"
_cached_mtime: float | None = None
_cached_weights: tuple | None = None


def _load_champion_weights():
    global _cached_mtime, _cached_weights
    if not CHAMPION_PATH.exists():
        return None
    try:
        mtime = CHAMPION_PATH.stat().st_mtime
    except OSError:
        return _cached_weights
    if _cached_mtime == mtime:
        return _cached_weights
    try:
        data = json.loads(CHAMPION_PATH.read_text(encoding="utf-8"))
        raw = data.get("weights", data) if isinstance(data, dict) else data
        weights = tuple(float(x) for x in raw)
        if len(weights) != 50:
            return None
        _cached_weights = weights
        _cached_mtime = mtime
        return weights
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return None


def choose_local_move_v4(
    role,
    valid_moves,
    last_move=None,
    remaining_counts=None,
    hand_cards=None,
    history=None,
    finished_players=None,
    strength: str | None = None,
):
    return _codex_choose(
        role,
        valid_moves,
        last_move=last_move,
        remaining_counts=remaining_counts,
        hand_cards=hand_cards,
        history=history,
        finished_players=finished_players,
        strength=strength or os.environ.get("CODEX_BOT_STRENGTH", "strong"),
        policy=_load_champion_weights(),
    )
