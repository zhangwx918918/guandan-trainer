"""掼蛋晋级体系（2 → A）。

当前版本牌局规则仍固定级牌 2；本模块先实现跨局等级/晋级状态：
- 头游+二游（双上）：升 3 级
- 头游+三游：升 2 级
- 头游+末游：升 1 级
- 最多升到 A；打 A 时头游且队友不是末游即过 A，整场结束。

等级状态会通过 /api/start 的 prev_game_id/prev_token 延续到下一局。
"""
from __future__ import annotations

import copy

from .models import Rank

LEVEL_LABELS = ["2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A"]
# 内部真实点数：2 用 Rank.R2(15)，其余 3..A 为 3..14
LEVEL_RANKS = [
    Rank.R2, Rank.R3, Rank.R4, Rank.R5, Rank.R6, Rank.R7, Rank.R8, Rank.R9,
    Rank.R10, Rank.RJ, Rank.RQ, Rank.RK, Rank.RA,
]
TEAM_NAMES = {"A": "你/PartnerBot", "B": "RightBot/LeftBot"}
PLAYERS = ["User", "RightBot", "PartnerBot", "LeftBot"]


def level_rank_for_index(index: int) -> Rank:
    return LEVEL_RANKS[max(0, min(len(LEVEL_RANKS) - 1, int(index)))]


def team_key(role: str) -> str:
    return "A" if PLAYERS.index(role) % 2 == 0 else "B"


def level_label(index: int) -> str:
    return LEVEL_LABELS[max(0, min(len(LEVEL_LABELS) - 1, int(index)))]


def default_level_state() -> dict:
    return {
        "levels": {"A": 0, "B": 0},
        "labels": {"A": "2", "B": "2"},
        "current_level": 0,
        "current_label": "2",
        "current_rank": int(Rank.R2),
        "last_promotion": 0,
        "last_winner": None,
        "match_over": False,
        "match_winner": None,
        "summary": "初始级牌 2（双方均从 2 开始）",
    }


def _describe(state: dict, winner: str | None, promotion: int, old_label: str) -> str:
    if state.get("match_over"):
        return f"{TEAM_NAMES[winner]} 过 A，整场结束！"
    if winner is None:
        return "无上一局名次，等级不变。"
    new_label = level_label(state["levels"][winner])
    return (
        f"{TEAM_NAMES[winner]} 升 {promotion} 级：{old_label} → {new_label}；"
        f"下一局级牌 {state['current_label']}。"
    )


def compute_upgrade(previous_result: dict | None, previous_state: dict | None = None) -> dict:
    state = default_level_state()
    if previous_state:
        for k in ("levels", "labels", "current_level", "current_label", "match_over", "match_winner"):
            if k in previous_state:
                state[k] = copy.deepcopy(previous_state[k])
    state.setdefault("levels", {"A": 0, "B": 0})
    state["levels"].setdefault("A", 0)
    state["levels"].setdefault("B", 0)
    state["current_rank"] = int(level_rank_for_index(state.get("current_level", 0)))
    if state.get("match_over"):
        state["summary"] = "整场已结束"
        return state

    if not previous_result:
        state["summary"] = (
            f"当前级牌 {state.get('current_label', '2')}（双方等级不变）"
            if previous_state else "初始级牌 2（双方均从 2 开始）"
        )
        return state

    order = previous_result.get("rank_order") or previous_result.get("winner_order") or []
    order = [str(p) for p in order if str(p) in PLAYERS]
    if len(order) < 4:
        state["summary"] = "上一局名次不完整，等级不变"
        return state

    first = order[0]
    winner = team_key(first)
    teammate = next((p for p in PLAYERS if team_key(p) == winner and p != first), None)
    mate_pos = order.index(teammate) if teammate in order else 3
    promotion = {1: 3, 2: 2, 3: 1}.get(mate_pos, 1)

    old_idx = int(state["levels"].get(winner, 0))
    old_label = level_label(old_idx)
    new_idx = min(len(LEVEL_LABELS) - 1, old_idx + promotion)
    state["levels"][winner] = new_idx
    state["labels"] = {k: level_label(v) for k, v in state["levels"].items()}
    state["last_promotion"] = promotion
    state["last_winner"] = winner

    if old_idx == len(LEVEL_LABELS) - 1 and promotion >= 2:
        state["match_over"] = True
        state["match_winner"] = winner
        state["current_level"] = new_idx
        state["current_label"] = level_label(new_idx)
    else:
        state["current_level"] = new_idx
        state["current_label"] = level_label(new_idx)

    state["current_rank"] = int(level_rank_for_index(state["current_level"]))
    state["summary"] = _describe(state, winner, promotion, old_label)
    return state
