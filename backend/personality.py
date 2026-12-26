"""角色个性层：在本地策略选出候选后，按座位做温和的风格修正。

- RightBot（右家/下家）：冲 —— 对手危险时更愿意抢牌权、用炸弹；领先时偏高压制。
- LeftBot（左家/上家）：稳 —— 早期不轻易交炸弹，能低管不高管，领出偏小。
- PartnerBot（对家/队友）：配合 —— 队友刚出牌时尽量不压，队友剩牌少时优先送小牌。

个性只修正“已有合法出牌”的选择，不产生非法动作；如果条件不明确，保持原策略选择。
"""
from __future__ import annotations

PERSONALITIES = {
    "RightBot": {"key": "aggressive", "label": "冲", "description": "对手危险时更愿意抢牌权、用炸弹，领先时偏高压制"},
    "LeftBot": {"key": "conservative", "label": "稳", "description": "早期不轻易交炸弹，能低管不高管，领出偏小"},
    "PartnerBot": {"key": "cooperative", "label": "配合", "description": "尽量不压队友，队友剩牌少时优先送小牌"},
}

TEAMMATE = {
    "User": "PartnerBot",
    "PartnerBot": "User",
    "RightBot": "LeftBot",
    "LeftBot": "RightBot",
}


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
    return [p for p in ("User", "RightBot", "PartnerBot", "LeftBot") if p != role and p != mate]


def _min_opp(role, remaining_counts, finished_players):
    counts = remaining_counts or {}
    finished = set(finished_players or [])
    values = [counts[p] for p in _opponents(role) if p not in finished and counts.get(p, 0) > 0]
    return min(values) if values else 99


def apply_personality(role, selected_id, valid_moves, last_move=None,
                      remaining_counts=None, history=None, finished_players=None):
    """对本地策略的选择做角色个性修正；无法判断时返回原选择。"""
    if role not in PERSONALITIES or not valid_moves:
        return selected_id
    selected = next((m for m in valid_moves if m.get("id") == selected_id), None)
    if selected is None:
        return selected_id
    profile = PERSONALITIES[role]["key"]
    nonpass = [m for m in valid_moves if not _is_pass(m)]
    if not nonpass:
        return selected_id
    last_player = (last_move or {}).get("player")
    min_opp = _min_opp(role, remaining_counts, finished_players)
    mate = TEAMMATE.get(role)
    mate_count = (remaining_counts or {}).get(mate, 99)

    if profile == "aggressive":
        # 对手快走完：不要轻易 PASS；优先用最小炸弹，没炸弹就用最小可管牌。
        if _is_pass(selected) and last_move and min_opp <= 6:
            bombs = [m for m in nonpass if _is_bomb(m)]
            if bombs:
                return min(bombs, key=lambda m: (_rank(m), m.get("id", 0)))["id"]
            return min(nonpass, key=lambda m: (_rank(m), m.get("id", 0)))["id"]
        # 对手只剩少量牌时，已有普通管牌也愿意升级成炸弹抢权。
        if last_move and last_player != mate and min_opp <= 5 and not _is_bomb(selected):
            bombs = [m for m in nonpass if _is_bomb(m)]
            if bombs:
                return min(bombs, key=lambda m: (_rank(m), m.get("id", 0)))["id"]
        # 领出时偏高压制：有同牌型的大牌时，不用小牌开局。
        if not last_move and not _is_bomb(selected) and int(selected.get("type", 0)) in (1, 2):
            same_type = [m for m in nonpass
                         if int(m.get("type", 0)) == int(selected.get("type", 0))
                         and _rank(m) > _rank(selected) and _rank(m) >= 12]
            if same_type:
                return max(same_type, key=_rank)["id"]
        return selected_id

    if profile == "conservative":
        # 中前期不交炸弹：有普通管牌就普通管，没有就 PASS。
        if _is_bomb(selected) and last_move and min_opp > 6:
            nonbombs = [m for m in nonpass if not _is_bomb(m)]
            if nonbombs:
                return min(nonbombs, key=lambda m: (_rank(m), m.get("id", 0)))["id"]
            p = _pass_move(valid_moves)
            if p is not None:
                return p["id"]
        # 能低管不高管：已有高牌时，改选更低的普通牌。
        if last_move and not _is_bomb(selected) and _rank(selected) >= 13 and min_opp > 6:
            lower = [m for m in nonpass if not _is_bomb(m) and _rank(m) < _rank(selected)]
            if lower:
                return min(lower, key=lambda m: (_rank(m), m.get("id", 0)))["id"]
        # 领出偏小：不拿 A/K/2 当试探牌。
        if not last_move and not _is_bomb(selected) and int(selected.get("type", 0)) in (1, 2) and _rank(selected) >= 12:
            lower = [m for m in nonpass
                     if int(m.get("type", 0)) == int(selected.get("type", 0))
                     and _rank(m) <= 8]
            if lower:
                return min(lower, key=lambda m: (_rank(m), m.get("id", 0)))["id"]
        return selected_id

    # cooperative：队友刚出牌时不压队友；队友快走完时领出小牌送一程。
    if last_player == mate and not _is_pass(selected):
        p = _pass_move(valid_moves)
        if p is not None:
            return p["id"]
    if not last_move and mate_count <= 2 and not _is_bomb(selected):
        low_send = [m for m in nonpass if not _is_bomb(m) and int(m.get("type", 0)) in (1, 2)]
        if low_send:
            return min(low_send, key=lambda m: (_rank(m), m.get("id", 0)))["id"]
    return selected_id
