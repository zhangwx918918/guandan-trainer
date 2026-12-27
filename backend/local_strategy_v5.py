"""本地策略 v5：按角色等级路由到不同引擎。

- 初级 beginner  -> CodexBot strong（不叠加随机失误）
- 中级 intermediate -> Guandan Master Bot v4 strong
- 高级 advanced -> Polaris max

保留 v4/v3/v15 作为回退；本模块只负责选牌，不修改规则。
"""
from __future__ import annotations

import importlib.util
import logging
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

_BASE = Path(__file__).resolve().parent
_MASTER_V4_PATH = _BASE / "guandan_master_v4" / "guandan_master_bot.py"
_POLARIS_PATH = _BASE / "polaris" / "polaris.py"
_master_v4_mod = None
_polaris_mod = None


def _load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载 {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _master_v4():
    global _master_v4_mod
    if _master_v4_mod is None:
        _master_v4_mod = _load_module(_MASTER_V4_PATH, "guandan_master_v4_engine")
    return _master_v4_mod


def _polaris():
    global _polaris_mod
    if _polaris_mod is None:
        _polaris_mod = _load_module(_POLARIS_PATH, "polaris_engine")
    return _polaris_mod


def _rank_arg(level_rank):
    return int(level_rank) if level_rank is not None else None


def choose_local_move_v5(
    role,
    valid_moves,
    last_move=None,
    remaining_counts=None,
    hand_cards=None,
    history=None,
    finished_players=None,
    *,
    level: str = "intermediate",
    level_rank=None,
    strength: str | None = None,
):
    level = level or "intermediate"
    if level == "beginner":
        from backend.local_strategy_v4 import choose_local_move_v4
        return choose_local_move_v4(
            role,
            valid_moves,
            last_move=last_move,
            remaining_counts=remaining_counts,
            hand_cards=hand_cards,
            history=history,
            finished_players=finished_players,
            strength="strong",
        )

    if level == "advanced":
        try:
            return _polaris().choose_move(
                role,
                valid_moves,
                last_move=last_move,
                remaining_counts=remaining_counts,
                hand_cards=hand_cards,
                history=history,
                finished_players=finished_players,
                strength="max",
                level_rank=_rank_arg(level_rank),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Polaris 失败，回退 Master v4: %s", exc)

    try:
        return _master_v4().choose_move(
            role,
            valid_moves,
            last_move=last_move,
            remaining_counts=remaining_counts,
            hand_cards=hand_cards,
            history=history,
            finished_players=finished_players,
            strength="strong",
            level_rank=_rank_arg(level_rank),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Master v4 失败，回退 CodexBot: %s", exc)
        from backend.local_strategy_v4 import choose_local_move_v4
        return choose_local_move_v4(
            role,
            valid_moves,
            last_move=last_move,
            remaining_counts=remaining_counts,
            hand_cards=hand_cards,
            history=history,
            finished_players=finished_players,
            strength="strong",
        )
