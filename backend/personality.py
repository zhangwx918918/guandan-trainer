"""角色个性层：主风格 + 能力维度，从合法出牌里做温和修正。

配置在 personality_profiles.json：
- style: aggressive / conservative / balanced
- control: 控场/引导（领出时压节奏，顶住下家）
- calculation: 记牌/算牌（用未见牌风险选择领出牌）
- big_picture: 大局观（主攻/助攻、队友快走完时让路或送牌）
- cooperation: 配合（不压队友、喂牌）

个性只修正“已有合法出牌”的选择，不产生非法动作；条件不明确时保持原策略选择。
"""
from __future__ import annotations

import json
import random
from pathlib import Path

from .local_memory import unseen_counts

PROFILE_PATH = Path(__file__).with_name("personality_profiles.json")
DEFAULT_PROFILES = {
    "RightBot": {"label": "冲", "style": "aggressive", "description": "对手危险时抢权、用炸弹，领出偏高压制",
                 "control": 0.85, "calculation": 0.45, "big_picture": 0.45, "cooperation": 0.30},
    "LeftBot": {"label": "稳", "style": "conservative", "description": "中前期不轻易交炸弹，能低管不高管，领出偏小",
                "control": 0.35, "calculation": 0.85, "big_picture": 0.55, "cooperation": 0.35},
    "PartnerBot": {"label": "配合", "style": "balanced", "description": "尽量不压队友，队友剩牌少时优先送小牌",
                   "control": 0.35, "calculation": 0.45, "big_picture": 0.90, "cooperation": 0.95},
}


def _load_profiles():
    try:
        data = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, ValueError, TypeError):
        pass
    return DEFAULT_PROFILES


PERSONALITIES = _load_profiles()
TEAMMATE = {
    "User": "PartnerBot",
    "PartnerBot": "User",
    "RightBot": "LeftBot",
    "LeftBot": "RightBot",
}
PLAYERS = ("User", "RightBot", "PartnerBot", "LeftBot")


def _is_pass(m):
    return int(m.get("type", 0) or 0) == 0


def _is_bomb(m):
    return int(m.get("type", 0) or 0) >= 20


def _rank(m):
    return int(m.get("rank", 0) or 0)


def _pass_move(moves):
    return next((m for m in moves if _is_pass(m)), None)


def _opponents(role):
    mate = TEAMMATE.get(role)
    return [p for p in PLAYERS if p != role and p != mate]


def _next_player(role):
    return PLAYERS[(PLAYERS.index(role) + 1) % 4]


def _min_opp(role, remaining_counts, finished_players):
    counts = remaining_counts or {}
    finished = set(finished_players or [])
    values = [counts[p] for p in _opponents(role) if p not in finished and counts.get(p, 0) > 0]
    return min(values) if values else 99


def _lowest(moves):
    return min(moves, key=lambda m: (_rank(m), m.get("id", 0)))["id"]


def _apply_style(profile, role, selected, moves, last_move, min_opp, mate):
    style = profile.get("style", "balanced")
    nonpass = [m for m in moves if not _is_pass(m)]
    if style == "aggressive":
        # 对手快走完：不要轻易 PASS；优先用最小炸弹，没炸弹就用最小可管牌。
        if _is_pass(selected) and last_move and min_opp <= 6:
            bombs = [m for m in nonpass if _is_bomb(m)]
            if bombs:
                return _lowest(bombs)
            return _lowest(nonpass)
        # 对手只剩少量牌时，已有普通管牌也愿意升级成炸弹抢权。
        if last_move and (last_move.get("player") != mate) and min_opp <= 5 and not _is_bomb(selected):
            bombs = [m for m in nonpass if _is_bomb(m)]
            if bombs:
                return _lowest(bombs)
        # 领出时偏高压制：有同牌型的大牌时，不用小牌开局。
        if not last_move and not _is_bomb(selected) and int(selected.get("type", 0)) in (1, 2):
            same_type = [m for m in nonpass
                         if int(m.get("type", 0)) == int(selected.get("type", 0))
                         and _rank(m) > _rank(selected) and _rank(m) >= 12]
            if same_type:
                return max(same_type, key=_rank)["id"]
    elif style == "conservative":
        # 中前期不交炸弹：有普通管牌就普通管，没有就 PASS。
        if _is_bomb(selected) and last_move and min_opp > 6:
            nonbombs = [m for m in nonpass if not _is_bomb(m)]
            if nonbombs:
                return _lowest(nonbombs)
            p = _pass_move(moves)
            if p is not None:
                return p["id"]
        # 能低管不高管。
        if last_move and not _is_bomb(selected) and _rank(selected) >= 13 and min_opp > 6:
            lower = [m for m in nonpass if not _is_bomb(m) and _rank(m) < _rank(selected)]
            if lower:
                return _lowest(lower)
        # 领出偏小。
        if not last_move and not _is_bomb(selected) and int(selected.get("type", 0)) in (1, 2) and _rank(selected) >= 12:
            lower = [m for m in nonpass
                     if int(m.get("type", 0)) == int(selected.get("type", 0)) and _rank(m) <= 8]
            if lower:
                return _lowest(lower)
    return selected["id"]


def _apply_cooperation(profile, role, selected, moves, last_move, mate, mate_count):
    if profile.get("cooperation", 0) < 0.5:
        return selected["id"]
    if last_move and last_move.get("player") == mate and not _is_pass(selected):
        p = _pass_move(moves)
        if p is not None:
            return p["id"]
    if not last_move and mate_count <= 2 and not _is_bomb(selected):
        low_send = [m for m in moves if not _is_pass(m) and not _is_bomb(m) and int(m.get("type", 0)) in (1, 2)]
        if low_send:
            return _lowest(low_send)
    return selected["id"]


def _apply_big_picture(profile, role, selected, moves, last_move, mate, mate_count,
                       remaining_counts, min_opp):
    if profile.get("big_picture", 0) < 0.7:
        return selected["id"]
    # 队友比对手更接近走完：不要抢队友牌权，也不要为抢权浪费炸弹。
    if mate_count <= min_opp and not _is_pass(selected):
        if last_move and last_move.get("player") == mate:
            p = _pass_move(moves)
            if p is not None:
                return p["id"]
        if _is_bomb(selected):
            p = _pass_move(moves)
            if p is not None:
                return p["id"]
    # 队友快走完且自己领出：优先送小单/小对。
    if not last_move and mate_count <= 2 and not _is_bomb(selected):
        low_send = [m for m in moves if not _is_pass(m) and not _is_bomb(m) and int(m.get("type", 0)) in (1, 2)]
        if low_send:
            return _lowest(low_send)
    return selected["id"]


def _apply_control(profile, role, selected, moves, last_move, min_opp, next_count):
    if profile.get("control", 0) < 0.7:
        return selected["id"]
    # 控场：自己领出且下家对手快走完时，用同牌型最大牌顶住，不送小牌。
    if not last_move and not _is_bomb(selected) and int(selected.get("type", 0)) in (1, 2):
        if next_count <= 6:
            same_type = [m for m in moves
                         if not _is_pass(m) and not _is_bomb(m)
                         and int(m.get("type", 0)) == int(selected.get("type", 0))]
            if same_type:
                return max(same_type, key=_rank)["id"]
    return selected["id"]


def _apply_calculation(profile, role, selected, moves, last_move, hand_cards, history):
    if profile.get("calculation", 0) < 0.7 or not hand_cards or not history:
        return selected["id"]
    if last_move or _is_bomb(selected) or int(selected.get("type", 0)) not in (1, 2):
        return selected["id"]
    # 记牌：领出同牌型时，避开外面剩余张数最多、最可能成炸的点数。
    try:
        unseen = unseen_counts(hand_cards, history)
    except Exception:
        return selected["id"]
    same_type = [m for m in moves
                 if not _is_pass(m) and not _is_bomb(m)
                 and int(m.get("type", 0)) == int(selected.get("type", 0))]
    if len(same_type) < 2:
        return selected["id"]
    selected_risk = int(unseen.get(_rank(selected), 0))
    best = min(same_type, key=lambda m: (int(unseen.get(_rank(m), 0)), _rank(m), m.get("id", 0)))
    best_risk = int(unseen.get(_rank(best), 0))
    if best_risk + 2 <= selected_risk:
        return best["id"]
    return selected["id"]


def apply_personality(role, selected_id, valid_moves, last_move=None,
                      remaining_counts=None, history=None, finished_players=None,
                      hand_cards=None, level=None):
    """对本地策略的选择做角色个性修正；无法判断时返回原选择。"""
    if role not in PERSONALITIES or not valid_moves:
        return selected_id
    selected = next((m for m in valid_moves if m.get("id") == selected_id), None)
    if selected is None:
        return selected_id
    profile = dict(PERSONALITIES[role])
    if level == "beginner":
        # 初级只保留基础风格/配合，不启用计算、控场、大局观。
        profile["calculation"] = 0
        profile["control"] = 0
        profile["big_picture"] = 0
    if not any(not _is_pass(m) for m in valid_moves):
        return selected_id

    mate = TEAMMATE.get(role)
    mate_count = (remaining_counts or {}).get(mate, 99)
    min_opp = _min_opp(role, remaining_counts, finished_players)
    next_count = (remaining_counts or {}).get(_next_player(role), 99)

    move_id = selected["id"]
    move_id = _apply_cooperation(profile, role, selected, valid_moves, last_move, mate, mate_count)
    selected = next((m for m in valid_moves if m.get("id") == move_id), selected)
    move_id = _apply_big_picture(profile, role, selected, valid_moves, last_move, mate, mate_count,
                                 remaining_counts, min_opp)
    selected = next((m for m in valid_moves if m.get("id") == move_id), selected)
    move_id = _apply_control(profile, role, selected, valid_moves, last_move, min_opp, next_count)
    selected = next((m for m in valid_moves if m.get("id") == move_id), selected)
    move_id = _apply_calculation(profile, role, selected, valid_moves, last_move, hand_cards, history)
    selected = next((m for m in valid_moves if m.get("id") == move_id), selected)
    move_id = _apply_style(profile, role, selected, valid_moves, last_move, min_opp, mate)
    return move_id


def apply_beginner_mistake(role, selected_id, valid_moves, hand_cards=None, rng=None):
    """初级偶尔凭直觉：从非炸弹、非 PASS 的合法牌里随机选一手；不改变合法性、必胜手。"""
    if not valid_moves or len(valid_moves) <= 2:
        return selected_id
    selected = next((m for m in valid_moves if m.get("id") == selected_id), None)
    if selected is None:
        return selected_id
    if hand_cards and selected.get("card_ids") and len(selected.get("card_ids") or []) >= len(hand_cards):
        return selected_id  # 能直接走完时不犯低级错误
    r = rng or random
    if r.random() >= 0.06:
        return selected_id
    candidates = [m for m in valid_moves if not _is_bomb(m) and not _is_pass(m)]
    if len(candidates) <= 1:
        return selected_id
    return candidates[int(r.random() * len(candidates))]["id"]
