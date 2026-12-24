"""本地策略记牌/算牌辅助。

从历史出牌（history）和当前手牌推算对手仍可能持有的牌。
只使用公开信息：自己手牌 + 已打出的牌；不偷看对手手牌。
"""
from __future__ import annotations

import re
from collections import Counter

# 两副牌：3~2 每个点数 8 张，小王/大王各 2 张
RANK_TOTALS = {r: 8 for r in range(3, 16)}
RANK_TOTALS[20] = 2
RANK_TOTALS[21] = 2


def card_rank(card_id: str) -> int | None:
    """从 'S3-1' / 'H15-0' / 'J20-0' 解析点数；失败返回 None。"""
    if not isinstance(card_id, str):
        return None
    m = re.match(r"^[A-Za-z]+(\d+)", card_id.strip())
    if not m:
        return None
    r = int(m.group(1))
    return r if r in RANK_TOTALS else None


def rank_counts(card_ids) -> Counter:
    out = Counter()
    for cid in card_ids or []:
        r = card_rank(cid)
        if r is not None:
            out[r] += 1
    return out


def played_counts(history) -> Counter:
    """统计历史中所有已打出的牌（PLAY 的 cards）。"""
    out = Counter()
    for ev in history or []:
        if not isinstance(ev, dict):
            continue
        if str(ev.get("action") or "").upper() != "PLAY":
            continue
        for cid in ev.get("cards") or []:
            r = card_rank(cid)
            if r is not None:
                out[r] += 1
    return out


def unseen_counts(hand_cards, history) -> dict[int, int]:
    """对手仍可能持有的各点数张数 = 两副牌总数 - 自己手牌 - 已打出牌。"""
    unseen = dict(RANK_TOTALS)
    for r, n in rank_counts(hand_cards).items():
        unseen[r] = max(0, unseen.get(r, 0) - n)
    for r, n in played_counts(history).items():
        unseen[r] = max(0, unseen.get(r, 0) - n)
    return unseen


def unseen_higher(unseen: dict[int, int], rank: int) -> int:
    return sum(n for r, n in unseen.items() if r > rank)


def is_top_single(rank: int, hand_cards, history) -> bool:
    """这张单张是否已经没有任何对手能压（按已见牌推算）。"""
    return unseen_higher(unseen_counts(hand_cards, history), int(rank or 0)) == 0


def top_single_ranks(hand_cards, history) -> set[int]:
    """当前手牌中所有「按已见牌推算无人能压」的单张点数。"""
    unseen = unseen_counts(hand_cards, history)
    counts = rank_counts(hand_cards)
    return {r for r in counts if unseen_higher(unseen, r) == 0}
