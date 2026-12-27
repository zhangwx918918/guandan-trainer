#!/usr/bin/env python3
"""Master-strength pure-Python Guandan AI bot for zhangwx918918/guandan-trainer.

Zero external dependencies (Python 3.10+ standard library only).

Supports 4 integration modes:
1. Drop-in Policy API:
   - choose_move(role, valid_moves, last_move=None, remaining_counts=None,
                 hand_cards=None, history=None, finished_players=None,
                 *, strength="strong") -> int
   - choose_local_move_v2(...) alias
   - local_fallback_move(role, valid_moves, last_move=None,
                         remaining_counts=None, hand_cards=None) -> int
2. Live HTTP Auto-Player:
   python guandan_master_bot.py play --url http://127.0.0.1:8002 --games 5 --strength strong
3. OpenAI-Compatible Local Bot Server:
   python guandan_master_bot.py serve-llm --host 127.0.0.1 --port 8010 --strength strong
4. Local Arena Benchmark:
   python guandan_master_bot.py bench --repo <path-to-guandan-trainer> --seeds 50 --matchups local_script
"""
from __future__ import annotations

import argparse
import ctypes as ct
import hashlib
import json
import math
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, OrderedDict, defaultdict
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional

# =============================================================================
# Section 1: Exact Rules Mirror & Card Utilities
# =============================================================================

PLAYERS: tuple[str, ...] = ("User", "RightBot", "PartnerBot", "LeftBot")
PLAYER_IDX: dict[str, int] = {p: i for i, p in enumerate(PLAYERS)}
TEAM_A: frozenset[str] = frozenset(("User", "PartnerBot"))
TEAM_B: frozenset[str] = frozenset(("RightBot", "LeftBot"))

SUITS: tuple[str, ...] = ("H", "D", "C", "S")
SUIT_IDX: dict[str, int] = {"H": 0, "D": 1, "C": 2, "S": 3}
NON_JOKER_RANKS: tuple[int, ...] = tuple(range(3, 16))  # 3..14 (3..A), 15 (2)
ALL_RANKS: tuple[int, ...] = tuple(range(3, 16)) + (20, 21)
RANK_IDX: dict[int, int] = {r: i for i, r in enumerate(ALL_RANKS)}  # 0..14
TOTAL_BY_RANK: dict[int, int] = {r: (2 if r in (20, 21) else 8) for r in ALL_RANKS}

# Canonical 54-card slot encoding for fast simulator:
#   suit_idx * 13 + (rank - 3) for natural non-joker cards (0..51)
#   52 = Small Joker (20), 53 = Big Joker (21), 54 = Wildcard (H15)
WILD_SLOT = 54
SJ_SLOT = 52
BJ_SLOT = 53
NUM_SLOTS = 55

# Straight sequences (exact rules.py order: 3-7..10-A, plus A-5 and 2-6)
STRAIGHT_DEFS: tuple[tuple[tuple[int, ...], int, str], ...] = tuple(
    (tuple(range(s, s + 5)), s + 4, f"{s}-{s + 4}") for s in range(3, 11)
) + (
    ((14, 15, 3, 4, 5), 5, "A-5"),
    ((15, 3, 4, 5, 6), 6, "2-6"),
)

# Precompute rank index sets for straight/pair/triplet runs
CONSEC_PAIR_DEFS: tuple[tuple[tuple[int, ...], int], ...] = tuple(
    ((s, s + 1, s + 2), s + 2) for s in range(3, 13)  # 3..Q start
)
CONSEC_TRIP_DEFS: tuple[tuple[tuple[int, ...], int], ...] = tuple(
    ((s, s + 1), s + 1) for s in range(3, 14)  # 3..K start
)

RANK_LABEL: dict[int, str] = {
    3: "3", 4: "4", 5: "5", 6: "6", 7: "7", 8: "8", 9: "9", 10: "10",
    11: "J", 12: "Q", 13: "K", 14: "A", 15: "2", 20: "小王", 21: "大王",
}
LABEL_TO_RANK: dict[str, int] = {v: k for k, v in RANK_LABEL.items()}
LABEL_TO_RANK.update({"j": 11, "q": 12, "k": 13, "a": 14, "15": 15, "20": 20, "21": 21})

TYPE_NAME_ZH: dict[int, str] = {
    0: "PASS", 1: "单张", 2: "对子", 3: "三张", 4: "三带二",
    5: "顺子", 6: "连对", 7: "钢板",
    20: "炸弹", 21: "炸弹", 30: "炸弹",
    40: "炸弹", 41: "炸弹", 42: "炸弹", 43: "炸弹", 44: "炸弹",
    100: "炸弹",
}


class CardType:
    INVALID = 0
    PASS = 0
    SINGLE = 1
    PAIR = 2
    TRIPLET = 3
    TRIPLET_PAIR = 4
    STRAIGHT = 5
    CONSECUTIVE_PAIRS = 6
    CONSECUTIVE_TRIPLETS = 7
    BOMB_4 = 20
    BOMB_5 = 21
    STRAIGHT_FLUSH = 30
    BOMB_6 = 40
    BOMB_7 = 41
    BOMB_8 = 42
    BOMB_9 = 43
    BOMB_10 = 44
    KING_BOMB = 100


def teammate_of(role: str) -> str:
    if role == "User":
        return "PartnerBot"
    if role == "PartnerBot":
        return "User"
    if role == "RightBot":
        return "LeftBot"
    if role == "LeftBot":
        return "RightBot"
    return "PartnerBot"


def team_id(role: str) -> int:
    return 0 if role in TEAM_A else 1


def opponents_of(role: str) -> tuple[str, str]:
    return ("RightBot", "LeftBot") if role in TEAM_A else ("User", "PartnerBot")


def next_player(role: str) -> str:
    return PLAYERS[(PLAYER_IDX[role] + 1) % 4]


def prev_player(role: str) -> str:
    return PLAYERS[(PLAYER_IDX[role] - 1) % 4]


def next_opp_of(role: str) -> str:
    nxt = next_player(role)
    mate = teammate_of(role)
    return nxt if nxt != mate else next_player(nxt)


def format_rank_label(rank: int) -> str:
    return RANK_LABEL.get(int(rank), str(rank))


def parse_card_id(card_id: str) -> tuple[str, int]:
    """Parse any card string used by guandan-trainer into (suit, rank).

    Supports: H15-0, H-15, H2, ♥2, ♥15, J20-0, J21-1, JK小王, 小王, 大王, etc.
    """
    s = str(card_id).strip()
    if not s:
        return ("X", 0)
    if "大王" in s or s.upper().startswith("J21") or s.upper().startswith("J-21") or s.upper().startswith("B-"):
        return ("J", 21)
    if "小王" in s or s.upper().startswith("J20") or s.upper().startswith("J-20") or s.upper().startswith("S-"):
        return ("J", 20)
    if s.startswith("♥"):
        suit, rest = "H", s[1:]
    elif s.startswith("♠"):
        suit, rest = "S", s[1:]
    elif s.startswith("♣"):
        suit, rest = "C", s[1:]
    elif s.startswith("♦"):
        suit, rest = "D", s[1:]
    elif s[0].upper() in ("H", "D", "C", "S", "J"):
        suit = s[0].upper()
        rest = s[1:]
        if rest.startswith("-"):
            rest = rest[1:]
    else:
        return ("X", 0)

    # Strip deck suffix like "-0", "-1"
    if "-" in rest:
        rest = rest.split("-", 1)[0]
    rest = rest.strip()
    if not rest:
        return (suit, 0)
    if rest in LABEL_TO_RANK:
        return (suit, LABEL_TO_RANK[rest])
    if rest.upper() in LABEL_TO_RANK:
        return (suit, LABEL_TO_RANK[rest.upper()])
    try:
        val = int(rest)
        if val == 2:
            val = 15
        return (suit, val)
    except ValueError:
        return (suit, 0)


_LEVEL_CACHE: OrderedDict[tuple, int] = OrderedDict()


def level_face_from_rank(level_rank: int) -> int:
    """Convert guandan-trainer level_rank (2/15, 3..14) to C++ levelFace (0..11=3..A, 12=2)."""
    lr = int(level_rank)
    if lr in (2, 15):
        return 12
    return max(0, min(11, lr - 3))


def power_rank_for(nat_rank: int, level_rank: int = 15) -> int:
    """Exact mirror of backend/rules.py::rank_power."""
    r = int(nat_rank)
    lr = 15 if int(level_rank) == 2 else int(level_rank)
    if r >= 20:
        return r
    if r == lr:
        return 15
    if r == 15:
        return 2
    return r


def pow_idx_from_power_rank(power_rk: int, level_rank: int = 15) -> int:
    """Convert rules.py power rank (2, 3..15, 20, 21) to C++ power index (0..14)."""
    pr = int(power_rk)
    if pr == 20:
        return 13
    if pr == 21:
        return 14
    if pr == 15:
        return 12
    lf = level_face_from_rank(level_rank)
    if lf == 12:
        return max(0, min(12, pr - 3))
    if pr == 2:
        return 0
    face = pr - 3
    if face < 0:
        return 0
    if face > 11:
        return 11
    return face + 1 if face < lf else face


def _wild_rank_from_desc(desc: str) -> Optional[int]:
    m = re.search(r"红桃(10|[2-9JQKA])", desc or "")
    if not m:
        return None
    tok = m.group(1)
    if tok == "2":
        return 15
    return LABEL_TO_RANK.get(tok)


def _extract_level_from_move(move: dict) -> Optional[int]:
    if not isinstance(move, dict):
        return None
    mt = int(move.get("type") or 0)
    if mt == 0 or mt == 100:
        return None
    mr = int(move.get("rank") or 0)
    desc = str(move.get("desc") or "")
    cids = _native_card_ids(move)
    if not cids:
        return None
    parsed = [parse_card_id(c) for c in cids]

    if mt == 1:
        if mr == 15 and 3 <= parsed[0][1] <= 15:
            return parsed[0][1]
        return None

    if mt in (5, 6, 7, 30):
        if mt in (5, 30):
            req = {14, 15, 3, 4, 5} if mr == 5 else ({15, 3, 4, 5, 6} if mr == 6 else set(range(mr - 4, mr + 1)))
        elif mt == 6:
            req = {mr - 2, mr - 1, mr}
        else:
            req = {mr - 1, mr}
        for s, r in parsed:
            if s == "H" and r not in req and 3 <= r <= 15:
                return r
        if "赖子" in desc or "+红桃" in desc:
            return _wild_rank_from_desc(desc)
        return None

    # Non-run groups: PAIR, TRIPLET, TRIPLET_PAIR, BOMBS
    has_wild_hint = ("赖子" in desc or "+红桃" in desc or "红桃" in desc)
    if has_wild_hint:
        # Check explicit main label first
        m_main = re.match(r"^(?:对|三张|\d+张|三)(10|[2-9JQKA])", desc)
        if m_main:
            main_r = 15 if m_main.group(1) == "2" else LABEL_TO_RANK.get(m_main.group(1))
            if main_r is not None:
                if mr == 15 and 3 <= main_r <= 15:
                    return main_r
                if mt != 4:
                    for s, r in parsed:
                        if s == "H" and r != main_r and 3 <= r <= 15:
                            return r
        wr = _wild_rank_from_desc(desc)
        if wr is not None and 3 <= wr <= 15:
            return wr

    if mr == 15:
        if mt == 4:
            m_tp = re.match(r"^三(10|[2-9JQKA])带对", desc)
            if m_tp:
                return 15 if m_tp.group(1) == "2" else LABEL_TO_RANK.get(m_tp.group(1))
            cnt = Counter(r for _, r in parsed if 3 <= r <= 15)
            if cnt:
                return cnt.most_common(1)[0][0]
        else:
            cnt = Counter(r for _, r in parsed if 3 <= r <= 15)
            if len(cnt) == 1:
                return next(iter(cnt))
            if cnt:
                return cnt.most_common(1)[0][0]
    return None


def _extract_level_from_history_entry(entry: dict) -> Optional[int]:
    if not isinstance(entry, dict) or (entry.get("action") or "").upper() != "PLAY":
        return None
    desc = str(entry.get("desc") or "")
    if "赖子" in desc or "+红桃" in desc:
        wr = _wild_rank_from_desc(desc)
        if wr is not None and 3 <= wr <= 15:
            return wr
    cids = _native_card_ids(entry)
    if not cids:
        return None
    parsed = [parse_card_id(c) for c in cids]
    if "赖子" in desc:
        m_main = re.match(r"^(?:对|三张|\d+张)(10|[2-9JQKA])", desc)
        if m_main:
            main_r = 15 if m_main.group(1) == "2" else LABEL_TO_RANK.get(m_main.group(1))
            for s, r in parsed:
                if s == "H" and r != main_r and 3 <= r <= 15:
                    return r
    return None


def detect_level_rank(
    valid_moves: list[dict],
    last_move: Optional[dict] = None,
    history: Optional[list[dict]] = None,
    hand_cards: Optional[list[str]] = None,
) -> int:
    """Auto-detect dynamic level_rank (3..15, where 15=2) from public game state."""
    cache_key: Optional[tuple] = None
    if history:
        for e in history:
            if isinstance(e, dict) and (e.get("action") or "").upper() == "PLAY":
                cache_key = (str(e.get("player") or ""), tuple(_native_card_ids(e)))
                break
    if cache_key is not None and cache_key in _LEVEL_CACHE:
        val = _LEVEL_CACHE[cache_key]
        _LEVEL_CACHE.move_to_end(cache_key)
        return val

    def _remember(lr: int) -> int:
        if cache_key is not None:
            _LEVEL_CACHE[cache_key] = lr
            if len(_LEVEL_CACHE) > 64:
                _LEVEL_CACHE.popitem(last=False)
        return lr

    not_2 = False
    eliminated: set[int] = set()

    for m in (valid_moves or ()):
        det = _extract_level_from_move(m)
        if det is not None:
            return _remember(det)
        mt = int(m.get("type") or 0)
        mr = int(m.get("rank") or 0)
        if mt == 1:
            cids = _native_card_ids(m)
            if cids:
                _, r = parse_card_id(cids[0])
                if r == 15 and mr == 2:
                    not_2 = True
                elif 3 <= r <= 14 and mr != 15:
                    eliminated.add(r)

    if last_move:
        det = _extract_level_from_move(last_move)
        if det is not None:
            return _remember(det)
        mt = int(last_move.get("type") or 0)
        mr = int(last_move.get("rank") or 0)
        if mt == 1:
            cids = _native_card_ids(last_move)
            if cids:
                _, r = parse_card_id(cids[0])
                if r == 15 and mr == 2:
                    not_2 = True
                elif 3 <= r <= 14 and mr != 15:
                    eliminated.add(r)

    if history:
        for e in history:
            det = _extract_level_from_history_entry(e)
            if det is not None:
                return _remember(det)

    if not_2:
        hand_ranks = {parse_card_id(c)[1] for c in (hand_cards or ())}
        for r in range(3, 15):
            if r not in eliminated and r not in hand_ranks:
                return r
        for r in range(3, 15):
            if r not in eliminated:
                return r
        return 3

    return 15


def is_wild_id(card_id: str, level_rank: int = 15) -> bool:
    suit, rank = parse_card_id(card_id)
    lr = 15 if int(level_rank) == 2 else int(level_rank)
    return suit == "H" and rank == lr


def card_to_slot(card_id: str) -> int:
    suit, rank = parse_card_id(card_id)
    if rank == 20:
        return SJ_SLOT
    if rank == 21:
        return BJ_SLOT
    if suit == "H" and rank == 15:
        return WILD_SLOT
    sidx = SUIT_IDX.get(suit, -1)
    if sidx < 0 or rank < 3 or rank > 15:
        return -1
    return sidx * 13 + (rank - 3)


def slot_to_rank(slot: int) -> int:
    if slot == WILD_SLOT:
        return 15
    if slot == SJ_SLOT:
        return 20
    if slot == BJ_SLOT:
        return 21
    return (slot % 13) + 3


def slot_to_suit(slot: int) -> str:
    if slot == WILD_SLOT:
        return "H"
    if slot >= SJ_SLOT:
        return "J"
    return SUITS[slot // 13]


def bomb_type_for_len(length: int) -> int:
    if length <= 4:
        return CardType.BOMB_4
    if length == 5:
        return CardType.BOMB_5
    if length == 6:
        return CardType.BOMB_6
    if length == 7:
        return CardType.BOMB_7
    if length == 8:
        return CardType.BOMB_8
    if length == 9:
        return CardType.BOMB_9
    return CardType.BOMB_10


def is_bomb_type(mtype: int) -> bool:
    return int(mtype or 0) >= CardType.BOMB_4


def bomb_multiplier(mtype: int, length: int = 0) -> int:
    mt = int(mtype or 0)
    if mt == CardType.KING_BOMB:
        return 8
    if mt < CardType.BOMB_4 or mt == CardType.STRAIGHT_FLUSH:
        return 1
    n = length
    if n <= 0:
        if mt == CardType.BOMB_4:
            n = 4
        elif mt == CardType.BOMB_5:
            n = 5
        elif mt == CardType.BOMB_6:
            n = 6
        elif mt == CardType.BOMB_7:
            n = 7
        elif mt == CardType.BOMB_8:
            n = 8
        elif mt == CardType.BOMB_9:
            n = 9
        else:
            n = 10
    if n >= 6:
        return 1 << (n - 5)
    return 1


def type_weight(mtype: int, length: int = 0) -> int:
    mt = int(mtype or 0)
    if mt == CardType.KING_BOMB:
        return 999
    if mt == CardType.STRAIGHT_FLUSH:
        return 50
    if CardType.BOMB_4 <= mt <= CardType.BOMB_10:
        if length >= 8:
            return 80 + length
        if length == 7:
            return 70
        if length == 6:
            return 60
        if length == 5:
            return 40
        if length == 4:
            return 30
        if mt == CardType.BOMB_4:
            return 30
        if mt == CardType.BOMB_5:
            return 40
        if mt == CardType.BOMB_6:
            return 60
        if mt == CardType.BOMB_7:
            return 70
        return 80 + (mt - CardType.BOMB_8 + 8)
    return 1


def move_len(move: Optional[dict]) -> int:
    if not move:
        return 0
    cids = move.get("card_ids")
    if cids:
        return len(cids)
    cards = move.get("cards")
    if cards:
        return len(cards)
    return int(move.get("length") or 0)


def can_beat(last_move: Optional[dict], new_move: dict) -> bool:
    if not last_move or int(last_move.get("type") or 0) == 0:
        return int(new_move.get("type") or 0) != 0
    new_type = int(new_move.get("type") or 0)
    if new_type == 0:
        return False
    last_type = int(last_move.get("type") or 0)
    last_len = move_len(last_move)
    new_len = move_len(new_move)

    last_is_reg_bomb = last_type >= 20 and last_type not in (30, 100)
    new_is_reg_bomb = new_type >= 20 and new_type not in (30, 100)

    if new_type == 30 and last_is_reg_bomb:
        if last_len >= 6:
            return False
        if last_len in (4, 5):
            return True
    if last_type == 30 and new_is_reg_bomb:
        if new_len >= 6:
            return True
        if new_len in (4, 5):
            return False

    wl = type_weight(last_type, last_len)
    wn = type_weight(new_type, new_len)
    if wn > 1 and wl == 1:
        return True
    if wn > wl:
        return True
    if wn < wl:
        return False
    if wn == 1:
        if last_type != new_type or last_len != new_len:
            return False
    return int(new_move.get("rank") or 0) > int(last_move.get("rank") or 0)


def full_deck_ids() -> list[str]:
    deck: list[str] = []
    for deck_idx in range(2):
        for s in SUITS:
            for r in NON_JOKER_RANKS:
                deck.append(f"{s}{r}-{deck_idx}")
        deck.append(f"J20-{deck_idx}")
        deck.append(f"J21-{deck_idx}")
    return deck


def _make_full_slot_counts() -> list[int]:
    cnt = [0] * NUM_SLOTS
    for s in range(4):
        for r in range(3, 16):
            if s == 0 and r == 15:
                cnt[WILD_SLOT] = 2
            else:
                cnt[s * 13 + (r - 3)] = 2
    cnt[SJ_SLOT] = 2
    cnt[BJ_SLOT] = 2
    return cnt


FULL_SLOT_COUNTS: tuple[int, ...] = tuple(_make_full_slot_counts())


def classify_cards(card_ids: list[str], desc_hint: str = "", level_rank: int = 15) -> dict:
    """Reconstruct exact {type, rank, card_ids, desc, length} from card IDs."""
    cids = [str(c) for c in card_ids]
    n = len(cids)
    if n == 0:
        return {"type": 0, "rank": 0, "card_ids": [], "desc": "PASS", "length": 0}

    lr = 15 if int(level_rank) == 2 else int(level_rank)
    parsed = [parse_card_id(c) for c in cids]
    wilds = sum(1 for s, r in parsed if s == "H" and r == lr)
    naturals = [(s, r) for s, r in parsed if not (s == "H" and r == lr)]
    nat_ranks: Counter[int] = Counter(r for _, r in naturals)
    nat_suits: set[str] = {s for s, _ in naturals}

    def res(mt: int, rk: int, desc: str = "") -> dict:
        return {
            "type": int(mt),
            "rank": int(rk),
            "card_ids": cids,
            "desc": desc or desc_hint,
            "length": n,
        }

    # Single
    if n == 1:
        r = parsed[0][1]
        return res(CardType.SINGLE, power_rank_for(r, lr), desc_hint or f"一张{format_rank_label(r)}")

    # Pair
    if n == 2:
        if wilds == 2:
            return res(CardType.PAIR, 15, desc_hint or f"对{format_rank_label(lr)}")
        if wilds == 1 and len(nat_ranks) == 1:
            r = next(iter(nat_ranks))
            return res(CardType.PAIR, power_rank_for(r, lr), desc_hint or f"对{format_rank_label(r)}")
        if len(nat_ranks) == 1:
            r = next(iter(nat_ranks))
            return res(CardType.PAIR, power_rank_for(r, lr), desc_hint or f"对{format_rank_label(r)}")

    # Triplet
    if n == 3:
        if wilds == 3:
            return res(CardType.TRIPLET, 15)
        if len(nat_ranks) == 1:
            r = next(iter(nat_ranks))
            if r < 20 or wilds == 0:
                return res(CardType.TRIPLET, power_rank_for(r, lr), desc_hint or f"三张{format_rank_label(r)}")

    # King bomb
    if n == 4 and wilds == 0 and nat_ranks.get(20, 0) + nat_ranks.get(21, 0) == 4:
        return res(CardType.KING_BOMB, 999, desc_hint or "四大天王")

    # Regular Bomb (4+ of one non-joker rank, possibly with wilds)
    if n >= 4 and len(nat_ranks) == 1:
        r = next(iter(nat_ranks))
        if r < 20:
            return res(bomb_type_for_len(n), power_rank_for(r, lr), desc_hint or f"{n}张{format_rank_label(r)}")
    if n >= 4 and len(nat_ranks) == 0 and wilds == n:
        return res(bomb_type_for_len(n), 15, desc_hint or f"{n}张{format_rank_label(lr)}")

    # 5-card combos: SF, Straight, Triplet+Pair
    if n == 5:
        is_same_suit = len(nat_suits) <= 1 and all(r < 20 for r in nat_ranks)
        # Prefer higher rank match when wilds make multiple interpretations valid
        best_sf: Optional[tuple[int, str]] = None
        best_st: Optional[tuple[int, str]] = None
        if all(r < 20 for r in nat_ranks) and all(cnt <= 1 for cnt in nat_ranks.values()):
            nat_set = set(nat_ranks.keys())
            for target_ranks, end_r, name in STRAIGHT_DEFS:
                if nat_set.issubset(target_ranks):
                    needed = 5 - len(nat_set)
                    if needed <= wilds:
                        if is_same_suit:
                            if best_sf is None or end_r > best_sf[0]:
                                best_sf = (end_r, name)
                        if best_st is None or end_r > best_st[0]:
                            best_st = (end_r, name)
        if best_sf is not None:
            return res(CardType.STRAIGHT_FLUSH, best_sf[0], desc_hint or f"同花顺 {best_sf[1]}")
        # If desc_hint explicitly says 三带 / 带对, check Triplet+Pair before straight
        tp_rank = _match_triplet_pair_rank(nat_ranks, wilds)
        if best_st is not None and not ("带" in desc_hint and tp_rank is not None):
            return res(CardType.STRAIGHT, best_st[0], desc_hint or f"顺子 {best_st[1]}")
        if tp_rank is not None:
            return res(CardType.TRIPLET_PAIR, power_rank_for(tp_rank, lr), desc_hint or f"三{format_rank_label(tp_rank)}带对")
        if best_st is not None:
            return res(CardType.STRAIGHT, best_st[0], desc_hint or f"顺子 {best_st[1]}")

    # 6-card combos: Consecutive triplets (2x3) or Consecutive pairs (3x2)
    if n == 6 and all(r < 20 for r in nat_ranks):
        best_ct: Optional[int] = None
        for target_ranks, end_r in CONSEC_TRIP_DEFS:
            if set(nat_ranks.keys()).issubset(target_ranks):
                if all(cnt <= 3 for cnt in nat_ranks.values()):
                    needed = sum(3 - nat_ranks.get(tr, 0) for tr in target_ranks)
                    if needed == wilds:
                        if best_ct is None or end_r > best_ct:
                            best_ct = end_r
        if best_ct is not None and "连对" not in desc_hint:
            return res(CardType.CONSECUTIVE_TRIPLETS, best_ct, desc_hint or f"钢板 {best_ct-1}-{best_ct}")
        best_cp: Optional[int] = None
        for target_ranks, end_r in CONSEC_PAIR_DEFS:
            if set(nat_ranks.keys()).issubset(target_ranks):
                if all(cnt <= 2 for cnt in nat_ranks.values()):
                    needed = sum(2 - nat_ranks.get(tr, 0) for tr in target_ranks)
                    if needed == wilds:
                        if best_cp is None or end_r > best_cp:
                            best_cp = end_r
        if best_cp is not None:
            return res(CardType.CONSECUTIVE_PAIRS, best_cp, desc_hint or f"连对 {best_cp-2}-{best_cp}")
        if best_ct is not None:
            return res(CardType.CONSECUTIVE_TRIPLETS, best_ct, desc_hint or f"钢板 {best_ct-1}-{best_ct}")

    return res(CardType.INVALID, 0, desc_hint)


def _match_triplet_pair_rank(nat_ranks: Counter[int], wilds: int) -> Optional[int]:
    if any(r >= 20 for r in nat_ranks):
        return None
    if len(nat_ranks) != 2:
        return None
    r1, r2 = sorted(nat_ranks.keys(), reverse=True)
    c1, c2 = nat_ranks[r1], nat_ranks[r2]
    # Check whether r1 (higher) can be triplet and r2 pair (prefer highest triplet rank)
    for t_r, t_c, p_c in ((r1, c1, c2), (r2, c2, c1)):
        if t_c <= 3 and p_c <= 2:
            need_t = max(0, 3 - t_c)
            need_p = max(0, 2 - p_c)
            # Match rules.py: at most 1 wild total (rules.py uses wild_cards[:1] for both, rejecting reuse)
            if need_t <= 1 and need_p <= 1 and (need_t + need_p <= 1) and (need_t + need_p == wilds):
                return t_r
    return None


def _move_signature(m: dict) -> tuple[int, int, int, int]:
    """Canonical signature for comparing moves without card deck indices."""
    mt = int(m.get("type") or 0)
    rk = int(m.get("rank") or 0)
    ln = move_len(m)
    w = sum(1 for cid in (m.get("card_ids") or []) if is_wild_id(cid))
    return (mt, rk, ln, w)


# =============================================================================
# Section 2: Exact Card Counter & Belief Tracker
# =============================================================================

@dataclass
class PassedEvent:
    mtype: int
    rank: int
    length: int
    opp_low: bool
    against_teammate: bool


class GameTracker:
    """Exact card counter + player pass/lead belief tracker."""

    def __init__(
        self,
        role: str,
        hand_cards: Optional[list[str]],
        history: Optional[list[dict]],
        remaining_counts: Optional[dict[str, int]],
        finished_players: Optional[list[str]],
    ):
        self.role = role
        self.mate = teammate_of(role)
        self.opps = opponents_of(role)
        self.next_opp = next_opp_of(role)
        self.has_history = history is not None
        self.history = history or []
        self.finished = list(finished_players or [])
        self.finished_set = set(self.finished)

        self.hand_ids = [str(c) for c in (hand_cards or [])]
        self.remaining: dict[str, int] = {
            p: int((remaining_counts or {}).get(p, 0 if p in self.finished_set else (len(self.hand_ids) if p == role else 27)))
            for p in PLAYERS
        }
        if remaining_counts is None and hand_cards:
            self.remaining[role] = len(self.hand_ids)

        # Exact unseen card tracking
        self.unseen_slots = list(FULL_SLOT_COUNTS)
        self.played_ids: list[str] = []
        self.unseen_by_rank: dict[int, int] = dict(TOTAL_BY_RANK)
        self.unseen_nat_by_rank: dict[int, int] = dict(TOTAL_BY_RANK)
        self.unseen_nat_by_rank[15] = 6  # 6 non-heart 2s
        self.unseen_wilds = 2
        self.unseen_suit_rank: list[list[int]] = [[2] * 13 for _ in range(4)]
        self.unseen_suit_rank[0][12] = 0  # H15 are wilds, not natural

        self.played_by_player: dict[str, Counter[int]] = {p: Counter() for p in PLAYERS}
        self.passed_on: dict[str, list[PassedEvent]] = {p: [] for p in PLAYERS}
        self.led_types: dict[str, list[int]] = {p: [] for p in PLAYERS}
        self.current_round: list[dict] = []
        self.current_round_passed: set[str] = set()
        self.current_round_leader: Optional[str] = None
        self.bombs_played_total = 0
        self.mult_so_far = 1

        # Remove my hand from unseen
        for cid in self.hand_ids:
            self._remove_unseen(cid)

        # Walk history for exact counting and beliefs
        if self.has_history:
            round_last_move: Optional[dict] = None
            round_last_player: Optional[str] = None
            round_entries: list[dict] = []
            for entry in self.history:
                if not isinstance(entry, dict):
                    continue
                act = (entry.get("action") or "").upper()
                if act == "ROUND_END":
                    round_last_move = None
                    round_last_player = None
                    round_entries = []
                    continue
                player = entry.get("player")
                if not player or player not in PLAYER_IDX:
                    continue
                if act == "PLAY":
                    cids = [str(c) for c in (entry.get("cards") or [])]
                    desc = str(entry.get("desc") or "")
                    mv = classify_cards(cids, desc)
                    if not round_entries:
                        self.led_types[player].append(mv["type"])
                    for cid in cids:
                        self.played_ids.append(cid)
                        self._remove_unseen(cid)
                        _, rk = parse_card_id(cid)
                        if rk > 0:
                            self.played_by_player[player][rk] += 1
                    if is_bomb_type(mv["type"]):
                        self.bombs_played_total += 1
                        self.mult_so_far = min(2400, self.mult_so_far * bomb_multiplier(mv["type"], mv["length"]))
                    round_last_move = mv
                    round_last_player = player
                    round_entries.append(entry)
                elif act == "PASS":
                    if round_last_move is not None and round_last_player is not None:
                        opp_of_p = opponents_of(player)
                        against_mate = round_last_player == teammate_of(player)
                        self.passed_on[player].append(
                            PassedEvent(
                                mtype=round_last_move["type"],
                                rank=round_last_move["rank"],
                                length=round_last_move["length"],
                                opp_low=any(0 < self.remaining.get(o, 27) <= 6 for o in opp_of_p),
                                against_teammate=against_mate,
                            )
                        )
                    round_entries.append(entry)

            self.current_round = round_entries
            if round_entries:
                first_play = next((e for e in round_entries if (e.get("action") or "").upper() == "PLAY"), None)
                if first_play:
                    self.current_round_leader = first_play.get("player")
                # Mark players who already passed after the latest play in current round
                last_play_i = -1
                for i, e in enumerate(round_entries):
                    if (e.get("action") or "").upper() == "PLAY":
                        last_play_i = i
                for e in round_entries[last_play_i + 1:]:
                    if (e.get("action") or "").upper() == "PASS":
                        pl = e.get("player")
                        if pl:
                            self.current_round_passed.add(pl)

        # Derived opponent/teammate counts
        self.active_opps = [o for o in self.opps if o not in self.finished_set and self.remaining.get(o, 0) > 0]
        self.opp_counts = [self.remaining.get(o, 0) for o in self.active_opps]
        self.min_opp_cards = min(self.opp_counts) if self.opp_counts else 99
        self.max_opp_cards = max(self.opp_counts) if self.opp_counts else 0
        self.mate_active = self.mate not in self.finished_set and self.remaining.get(self.mate, 0) > 0
        self.mate_cards = self.remaining.get(self.mate, 0) if self.mate_active else 0
        self.next_opp_cards = (
            self.remaining.get(self.next_opp, 0)
            if self.next_opp not in self.finished_set
            else 99
        )
        self.my_cards = len(self.hand_ids) if self.hand_ids else self.remaining.get(role, 0)
        self.total_remaining = sum(max(0, self.remaining.get(p, 0)) for p in PLAYERS if p not in self.finished_set)
        self.total_unseen = sum(self.unseen_slots)

        # Verify unseen card total consistency against other players' remaining cards
        others_sum = sum(max(0, self.remaining.get(p, 0)) for p in PLAYERS if p != role and p not in self.finished_set)
        self.exact_unseen_ok = (
            self.has_history
            and len(self.hand_ids) > 0
            and self.total_unseen == others_sum
            and all(c >= 0 for c in self.unseen_slots)
        )

        # Cache max unseen ranks for boss evaluation
        self.top_single = self._top_unseen_rank_with_count(1, allow_wild=True)
        self.top_pair = self._top_unseen_rank_with_count(2, allow_wild=True)
        self.top_triple = self._top_unseen_rank_with_count(3, allow_wild=True)
        self.max_opp_bomb = self.max_possible_opp_bomb(self.max_opp_cards)

    def _remove_unseen(self, cid: str) -> None:
        slot = card_to_slot(cid)
        if slot < 0:
            return
        if self.unseen_slots[slot] > 0:
            self.unseen_slots[slot] -= 1
        suit, rank = parse_card_id(cid)
        if rank in self.unseen_by_rank and self.unseen_by_rank[rank] > 0:
            self.unseen_by_rank[rank] -= 1
        if suit == "H" and rank == 15:
            if self.unseen_wilds > 0:
                self.unseen_wilds -= 1
        else:
            if rank in self.unseen_nat_by_rank and self.unseen_nat_by_rank[rank] > 0:
                self.unseen_nat_by_rank[rank] -= 1
            sidx = SUIT_IDX.get(suit, -1)
            if 0 <= sidx < 4 and 3 <= rank <= 15:
                if self.unseen_suit_rank[sidx][rank - 3] > 0:
                    self.unseen_suit_rank[sidx][rank - 3] -= 1

    def _top_unseen_rank_with_count(self, need: int, allow_wild: bool = True) -> int:
        if not self.has_history or self.max_opp_cards < need:
            return 0 if self.max_opp_cards < need else (21 if need <= 2 else 15)
        w = self.unseen_wilds if allow_wild else 0
        for r in reversed(ALL_RANKS):
            if r >= 20:
                if self.unseen_nat_by_rank.get(r, 0) >= need:
                    return r
            else:
                if self.unseen_nat_by_rank.get(r, 0) + w >= need:
                    return r
        return 0

    def has_unseen_straight_flush(self, min_rank: int = 5) -> int:
        """Return highest possible unseen straight flush rank >= min_rank, or 0."""
        if not self.has_history or self.max_opp_cards < 5:
            return 0
        w = self.unseen_wilds
        best = 0
        for target_ranks, end_r, _ in STRAIGHT_DEFS:
            if end_r < min_rank:
                continue
            for sidx in range(4):
                miss = 0
                for tr in target_ranks:
                    if self.unseen_suit_rank[sidx][tr - 3] <= 0:
                        miss += 1
                if miss <= w:
                    if end_r > best:
                        best = end_r
        return best

    def max_possible_opp_bomb(self, max_opp_cards: int) -> tuple[int, int]:
        """Return (max_weight, max_rank) any single opponent could possibly hold."""
        if max_opp_cards < 4:
            return (0, 0)
        if not self.has_history:
            return (999, 999)
        if max_opp_cards >= 4 and self.unseen_nat_by_rank.get(20, 0) >= 2 and self.unseen_nat_by_rank.get(21, 0) >= 2:
            return (999, 999)

        best_w = 0
        best_r = 0
        w = self.unseen_wilds
        for r in NON_JOKER_RANKS:
            nat = self.unseen_nat_by_rank.get(r, 0)
            total = min(max_opp_cards, nat + w)
            if total >= 4:
                bt = bomb_type_for_len(total)
                wt = type_weight(bt, total)
                if (wt, r) > (best_w, best_r):
                    best_w, best_r = wt, r

        sf_r = self.has_unseen_straight_flush(5)
        if sf_r > 0 and (50, sf_r) > (best_w, best_r):
            best_w, best_r = 50, sf_r
        return (best_w, best_r)

    def count_higher_non_bomb(self, mtype: int, rank: int, length: int, max_opp_cards: Optional[int] = None) -> int:
        if max_opp_cards is None:
            max_opp_cards = self.max_opp_cards
        if max_opp_cards < length:
            return 0
        if not self.has_history:
            # Conservative estimate when no history
            if mtype == 1:
                return sum(TOTAL_BY_RANK[r] for r in ALL_RANKS if r > rank)
            if mtype == 2:
                return sum(1 for r in ALL_RANKS if r > rank)
            if mtype == 3:
                return sum(1 for r in NON_JOKER_RANKS if r > rank)
            return max(0, 14 - rank)

        w = self.unseen_wilds
        if mtype == CardType.SINGLE:
            return sum(self.unseen_by_rank.get(r, 0) for r in ALL_RANKS if r > rank)
        if mtype == CardType.PAIR:
            cnt = 0
            for r in ALL_RANKS:
                if r <= rank:
                    continue
                if r >= 20:
                    if self.unseen_nat_by_rank.get(r, 0) >= 2:
                        cnt += 1
                else:
                    if self.unseen_nat_by_rank.get(r, 0) + w >= 2:
                        cnt += 1
            return cnt
        if mtype in (CardType.TRIPLET, CardType.TRIPLET_PAIR):
            cnt = 0
            for r in NON_JOKER_RANKS:
                if r <= rank:
                    continue
                if self.unseen_nat_by_rank.get(r, 0) + min(1, w) >= 3:
                    # Also ensure some non-joker pair exists for triplet_pair
                    if mtype == CardType.TRIPLET:
                        cnt += 1
                    else:
                        rem_w = w - max(0, 3 - self.unseen_nat_by_rank.get(r, 0))
                        has_pair = any(
                            pr != r and self.unseen_nat_by_rank.get(pr, 0) + min(1, rem_w) >= 2
                            for pr in NON_JOKER_RANKS
                        )
                        if has_pair:
                            cnt += 1
            return cnt
        if mtype == CardType.STRAIGHT:
            cnt = 0
            for target_ranks, end_r, _ in STRAIGHT_DEFS:
                if end_r <= rank:
                    continue
                miss = sum(1 for tr in target_ranks if self.unseen_nat_by_rank.get(tr, 0) == 0)
                if miss <= w:
                    cnt += 1
            return cnt
        if mtype == CardType.CONSECUTIVE_PAIRS:
            cnt = 0
            for target_ranks, end_r in CONSEC_PAIR_DEFS:
                if end_r <= rank:
                    continue
                miss = sum(max(0, 2 - self.unseen_nat_by_rank.get(tr, 0)) for tr in target_ranks)
                if miss <= w:
                    cnt += 1
            return cnt
        if mtype == CardType.CONSECUTIVE_TRIPLETS:
            cnt = 0
            for target_ranks, end_r in CONSEC_TRIP_DEFS:
                if end_r <= rank:
                    continue
                miss = sum(max(0, 3 - self.unseen_nat_by_rank.get(tr, 0)) for tr in target_ranks)
                if miss <= w:
                    cnt += 1
            return cnt
        return 0

    def is_non_bomb_boss(self, mtype: int, rank: int, length: int) -> bool:
        if is_bomb_type(mtype):
            return False
        return self.count_higher_non_bomb(mtype, rank, length, self.max_opp_cards) == 0

    def is_bomb_boss(self, mtype: int, rank: int, length: int) -> bool:
        if not is_bomb_type(mtype):
            return False
        if mtype == CardType.KING_BOMB:
            return True
        if self.max_opp_cards < 4:
            return True
        wt = type_weight(mtype, length)
        ow, ork = self.max_opp_bomb
        if ow == 0:
            return True
        if wt > ow:
            return True
        if wt == ow and rank >= ork:
            return True
        return False

    def is_absolutely_unbeatable(self, move: dict) -> bool:
        mt = int(move.get("type") or 0)
        rk = int(move.get("rank") or 0)
        ln = move_len(move)
        if mt == 0:
            return False
        if is_bomb_type(mt):
            return self.is_bomb_boss(mt, rk, ln)
        if self.max_opp_cards >= 4 and self.max_opp_bomb[0] > 0:
            return False
        return self.count_higher_non_bomb(mt, rk, ln, self.max_opp_cards) == 0

    def is_soft_boss(self, move: dict) -> bool:
        """Non-bomb boss (only beatable by a bomb) or top bomb."""
        mt = int(move.get("type") or 0)
        rk = int(move.get("rank") or 0)
        ln = move_len(move)
        if is_bomb_type(mt):
            return self.is_bomb_boss(mt, rk, ln)
        return self.count_higher_non_bomb(mt, rk, ln, self.max_opp_cards) == 0

    def can_opp_possibly_beat(self, opp: str, move: dict) -> bool:
        oc = self.remaining.get(opp, 0)
        if opp in self.finished_set or oc <= 0:
            return False
        mt = int(move.get("type") or 0)
        rk = int(move.get("rank") or 0)
        ln = move_len(move)
        if is_bomb_type(mt):
            if oc < 4:
                return False
            ow, ork = self.max_possible_opp_bomb(oc)
            wt = type_weight(mt, ln)
            return (ow, ork) > (wt, rk)
        if oc >= ln and self.count_higher_non_bomb(mt, rk, ln, oc) > 0:
            return True
        if oc >= 4 and self.max_possible_opp_bomb(oc)[0] > 0:
            return True
        return False

    def estimate_beat_prob(self, opp: str, move: dict) -> float:
        """Heuristic probability that `opp` holds something beating `move`."""
        oc = self.remaining.get(opp, 0)
        if opp in self.finished_set or oc <= 0:
            return 0.0
        if not self.can_opp_possibly_beat(opp, move):
            return 0.0
        mt = int(move.get("type") or 0)
        rk = int(move.get("rank") or 0)
        ln = move_len(move)
        if self.total_unseen <= 0:
            return 0.0
        frac = min(1.0, oc / max(1, self.total_unseen))

        if is_bomb_type(mt):
            return min(0.35, 0.12 * frac * (1.0 if type_weight(mt, ln) <= 40 else 0.4))

        # Check past pass events: if opp passed same type & lower/equal rank recently
        # when opps were low, lower the probability.
        pass_discount = 1.0
        for ev in self.passed_on.get(opp, []):
            if ev.mtype == mt and ev.length == ln and ev.rank <= rk:
                pass_discount *= 0.65 if ev.opp_low else 0.85

        higher_non_bomb = self.count_higher_non_bomb(mt, rk, ln, oc)
        p_nb = 0.0
        if mt == CardType.SINGLE and oc >= 1:
            # Probability at least one of `oc` cards is in `higher_non_bomb` cards
            if higher_non_bomb >= self.total_unseen:
                p_nb = 1.0
            else:
                p_miss = 1.0
                for i in range(min(oc, 10)):
                    denom = self.total_unseen - i
                    if denom <= 0:
                        break
                    p_miss *= max(0.0, (denom - higher_non_bomb) / denom)
                if oc > 10:
                    p_miss *= max(0.0, 1.0 - higher_non_bomb / max(1, self.total_unseen)) ** (oc - 10)
                p_nb = 1.0 - p_miss
        elif mt == CardType.PAIR and oc >= 2:
            p_nb = 1.0 - (1.0 - min(0.95, 0.55 * frac * frac * 3.0)) ** max(1, higher_non_bomb)
            p_nb = min(0.95, p_nb)
        elif mt in (CardType.TRIPLET, CardType.TRIPLET_PAIR) and oc >= ln:
            p_nb = min(0.75, 0.18 * higher_non_bomb * frac * (1.5 if oc >= 6 else 0.8))
        elif mt in (CardType.STRAIGHT, CardType.CONSECUTIVE_PAIRS, CardType.CONSECUTIVE_TRIPLETS) and oc >= ln:
            p_nb = min(0.65, 0.12 * higher_non_bomb * frac * (1.6 if oc >= 8 else 0.7))

        p_bomb = 0.0
        if oc >= 4 and self.max_possible_opp_bomb(oc)[0] > 0:
            p_bomb = min(0.45, 0.06 + 0.35 * (frac ** 1.4))
            if oc <= 5:
                p_bomb *= 0.5
        p_total = 1.0 - (1.0 - p_nb * pass_discount) * (1.0 - p_bomb)
        return max(0.0, min(1.0, p_total))

    def boss_context(self) -> tuple[int, int, int, int]:
        """Compact hashable summary for hand decomposition cache."""
        return (self.top_single, self.top_pair, self.top_triple, 1 if self.max_opp_cards <= 5 else 0)

    def remaining_signature(self) -> str:
        return ",".join(f"{p}:{self.remaining.get(p, 0)}" for p in PLAYERS)


# =============================================================================
# Section 3: Exact Optimal Hand Partitioning Solver (HandDecomposer)
# =============================================================================

@dataclass(frozen=True)
class Combo:
    mtype: int
    rank: int
    length: int
    wild_used: int
    card_ids: tuple[str, ...] = ()

    @property
    def is_bomb(self) -> bool:
        return self.mtype >= 20


@dataclass
class HandPartition:
    combos: list[Combo]
    score: float
    total_turns: int
    non_bomb_turns: int
    bomb_count: int
    control_count: int
    weak_count: int


_DECOMPOSE_CACHE: OrderedDict[tuple, HandPartition] = OrderedDict()
_DECOMPOSE_CACHE_MAX = 40000


def _combo_strength_value(
    mtype: int,
    rank: int,
    length: int,
    boss_ctx: tuple[int, int, int, int],
) -> float:
    """Intrinsic value of a single disjoint combo in a partition (higher = better)."""
    top_s, top_p, top_t, opp_low_flag = boss_ctx
    opp_low = bool(opp_low_flag)

    if mtype == CardType.KING_BOMB:
        return 34.0
    if mtype == CardType.STRAIGHT_FLUSH:
        return 22.0 + 0.15 * rank
    if mtype >= CardType.BOMB_4:
        if length >= 8:
            return 28.0 + 2.0 * (length - 8) + 0.15 * rank
        if length == 7:
            return 26.0 + 0.15 * rank
        if length == 6:
            return 23.0 + 0.15 * rank
        if length == 5:
            return 17.5 + 0.18 * rank
        return 12.5 + 0.22 * rank  # 4-bomb

    if mtype == CardType.SINGLE:
        if rank == 21:
            return 6.8
        if rank == 20:
            return 4.6 if top_s <= 20 else 3.8
        if top_s > 0 and rank >= top_s:
            return 5.5
        if rank == 15:
            return 2.6 if top_s <= 15 else 2.0
        if rank == 14:
            return 0.9 if not opp_low else 1.4
        if rank == 13:
            return -0.2
        if rank <= 7:
            return -2.4 + 0.15 * (rank - 3)
        if rank <= 10:
            return -1.4 + 0.18 * (rank - 8)
        return -0.6 + 0.2 * (rank - 11)

    if mtype == CardType.PAIR:
        if rank == 21:
            return 8.5
        if rank == 20:
            return 6.2
        if top_p > 0 and rank >= top_p:
            return 6.5
        if rank == 15:
            return 3.8
        if rank == 14:
            return 2.2
        if rank == 13:
            return 1.2
        if rank <= 6:
            return -1.5 + 0.2 * (rank - 3)
        if rank <= 10:
            return -0.5 + 0.18 * (rank - 7)
        return 0.3 + 0.25 * (rank - 11)

    if mtype == CardType.TRIPLET:
        if top_t > 0 and rank >= top_t:
            return 4.8
        if rank >= 14:
            return 2.6
        if rank <= 7:
            return -1.8 + 0.2 * (rank - 3)
        return -0.4 + 0.18 * (rank - 8)

    if mtype == CardType.TRIPLET_PAIR:
        base = 2.6
        if top_t > 0 and rank >= top_t:
            base += 4.2
        elif rank >= 14:
            base += 2.6
        elif rank >= 12:
            base += 1.4
        elif rank <= 6:
            base -= 0.8
        else:
            base += 0.15 * (rank - 7)
        return base

    if mtype == CardType.STRAIGHT:
        return 1.8 + 0.22 * (rank - 5)

    if mtype == CardType.CONSECUTIVE_PAIRS:
        return 3.0 + 0.28 * (rank - 5)

    if mtype == CardType.CONSECUTIVE_TRIPLETS:
        return 4.2 + 0.35 * (rank - 4)

    return 0.0


def _score_combos(combos: list[Combo], total_cards: int, boss_ctx: tuple[int, int, int, int]) -> HandPartition:
    n_turns = len(combos)
    n_bombs = 0
    n_ctrl = 0
    n_weak = 0
    top_s, top_p, top_t, _ = boss_ctx
    val = 0.0

    # Turn cost scales slightly tighter as hand shrinks
    turn_cost = 10.0 if total_cards > 10 else 11.2
    val -= turn_cost * n_turns

    for c in combos:
        val += _combo_strength_value(c.mtype, c.rank, c.length, boss_ctx)
        if c.is_bomb:
            n_bombs += 1
            n_ctrl += 1
        elif (
            (c.mtype == CardType.SINGLE and (c.rank >= 20 or (top_s > 0 and c.rank >= top_s)))
            or (c.mtype == CardType.PAIR and (c.rank >= 15 or (top_p > 0 and c.rank >= top_p)))
            or (c.mtype in (CardType.TRIPLET, CardType.TRIPLET_PAIR) and (c.rank >= 14 or (top_t > 0 and c.rank >= top_t)))
        ):
            n_ctrl += 1
        elif c.mtype == CardType.SINGLE and c.rank <= 10:
            n_weak += 1
        elif c.mtype == CardType.PAIR and c.rank <= 8:
            n_weak += 1

    # Card-count shedding incentive (getting closer to 0 is better, especially near endgame)
    card_pen = 0.45 if total_cards > 10 else (0.95 if total_cards > 5 else 1.55)
    val -= card_pen * total_cards

    # Bonus if control cards cover most non-bomb turns (approaching unstoppable clear!)
    non_bomb_turns = n_turns - n_bombs
    if n_turns > 0 and n_ctrl >= n_turns - 1:
        val += 14.0
    elif n_turns <= 3 and n_bombs >= 1:
        val += 4.5

    # Avoid ending with too many tiny singletons
    singles_low = sum(1 for c in combos if c.mtype == CardType.SINGLE and c.rank <= 10)
    if singles_low >= 3:
        val -= 1.2 * (singles_low - 2)

    return HandPartition(
        combos=combos,
        score=val,
        total_turns=n_turns,
        non_bomb_turns=non_bomb_turns,
        bomb_count=n_bombs,
        control_count=n_ctrl,
        weak_count=n_weak,
    )


def _solve_same_rank(
    nat_counts: list[int],
    j_small: int,
    j_big: int,
    wilds: int,
    boss_ctx: tuple[int, int, int, int],
) -> tuple[float, list[Combo]]:
    """Exact optimal partitioning of same-rank counts + jokers + wildcards (0..2)."""
    # Fast memoized recursion over wildcard assignment options
    best_score = -1e18
    best_combos: list[Combo] = []

    def eval_no_wild(nc: list[int], js: int, jb: int, extra_combos: list[Combo], bonus: float) -> None:
        nonlocal best_score, best_combos
        combos: list[Combo] = list(extra_combos)
        triples: list[int] = []
        pairs: list[int] = []
        singles: list[int] = []

        # Jokers: compare KING_BOMB vs pairs/singles
        if js == 2 and jb == 2:
            combos.append(Combo(CardType.KING_BOMB, 999, 4, 0))
        else:
            if js == 2:
                combos.append(Combo(CardType.PAIR, 20, 2, 0))
            elif js == 1:
                combos.append(Combo(CardType.SINGLE, 20, 1, 0))
            if jb == 2:
                combos.append(Combo(CardType.PAIR, 21, 2, 0))
            elif jb == 1:
                combos.append(Combo(CardType.SINGLE, 21, 1, 0))

        for i in range(13):
            c = nc[i]
            if c <= 0:
                continue
            r = i + 3
            if c >= 4:
                combos.append(Combo(bomb_type_for_len(c), r, c, 0))
            elif c == 3:
                triples.append(r)
            elif c == 2:
                pairs.append(r)
            else:
                singles.append(r)

        # Match highest/all triplets with smallest non-joker pairs to minimize turns!
        # Sort pairs ascending and match low pairs with low/mid triplets (keep AA/22 pairs if possible)
        triples.sort()
        pairs.sort()
        used_pair_idx = 0
        # Keep pairs >= 14 (AA, 22) unmatched if we have more pairs than triples, or even if
        # keeping a pair of 2s leaves stronger control than shedding it in a small triplet.
        available_pairs = len(pairs)
        for tr in triples:
            if used_pair_idx < available_pairs:
                pr = pairs[used_pair_idx]
                if pr <= 14 or tr >= 13 or available_pairs - used_pair_idx >= 2:
                    combos.append(Combo(CardType.TRIPLET_PAIR, tr, 5, 0))
                    used_pair_idx += 1
                    continue
            combos.append(Combo(CardType.TRIPLET, tr, 3, 0))
        for pr in pairs[used_pair_idx:]:
            combos.append(Combo(CardType.PAIR, pr, 2, 0))
        for sr in singles:
            combos.append(Combo(CardType.SINGLE, sr, 1, 0))

        tot_cards = sum(c.length for c in combos)
        part = _score_combos(combos, tot_cards, boss_ctx)
        sc = part.score + bonus
        if sc > best_score:
            best_score = sc
            best_combos = combos

    if wilds == 0:
        eval_no_wild(nat_counts, j_small, j_big, [], 0.0)
        return (best_score, best_combos)

    # Generate sensible single-step wildcard placements
    # Option A: keep remaining wilds as natural 2s (added into index 12 = Rank 15)
    def assign_wild(nc: list[int], w_left: int, extra: list[Combo], bonus: float, min_idx: int) -> None:
        if w_left == 0:
            eval_no_wild(nc, j_small, j_big, extra, bonus)
            return

        # 1) Keep all remaining wilds as 2s (either as single 2, pair 2, or boosting natural 2s)
        nc2 = list(nc)
        nc2[12] += w_left
        # Small flexibility bonus for preserving a wildcard (when hand is not tiny)
        total_rem = sum(nc) + j_small + j_big + w_left
        flex = 1.6 * w_left if total_rem >= 10 else (0.7 * w_left if total_rem >= 5 else 0.0)
        eval_no_wild(nc2, j_small, j_big, extra, bonus + flex)

        # 2) Use 1 wild (or 2 wilds) on a specific rank i >= min_idx
        for i in range(min_idx, 13):
            c = nc[i]
            if c == 0:
                continue
            r = i + 3
            # Upgrade 3 -> 4 bomb, 4 -> 5 bomb, 5 -> 6 bomb, etc.
            if c >= 3:
                nc_next = list(nc)
                nc_next[i] = 0
                extra.append(Combo(bomb_type_for_len(c + 1), r, c + 1, 1))
                assign_wild(nc_next, w_left - 1, extra, bonus, i + 1)
                extra.pop()
                # Also try putting 2 wilds onto the same rank if w_left >= 2 (e.g. 3+2=5 bomb or 4+2=6 bomb)
                if w_left >= 2:
                    extra.append(Combo(bomb_type_for_len(c + 2), r, c + 2, 2))
                    assign_wild(nc_next, w_left - 2, extra, bonus, i + 1)
                    extra.pop()
            elif c == 2:
                # Upgrade pair -> triplet (if we might pair it)
                nc_next = list(nc)
                nc_next[i] = 3
                assign_wild(nc_next, w_left - 1, extra, bonus, i)
                # Or pair + 2 wilds -> 4-bomb
                if w_left >= 2:
                    nc_next2 = list(nc)
                    nc_next2[i] = 0
                    extra.append(Combo(CardType.BOMB_4, r, 4, 2))
                    assign_wild(nc_next2, w_left - 2, extra, bonus, i + 1)
                    extra.pop()
            elif c == 1 and w_left == 1 and r <= 14:
                # Upgrade a low/mid single to a pair ONLY if helpful (saves a turn if feeding/matching a triplet)
                if any(nc[j] == 3 for j in range(13)) or r >= 13:
                    nc_next = list(nc)
                    nc_next[i] = 2
                    assign_wild(nc_next, 0, extra, bonus - 0.3, i + 1)

    assign_wild(nat_counts, wilds, [], 0.0, 0)
    return (best_score, best_combos)


def decompose_hand(
    hand_cards: list[str],
    boss_ctx: tuple[int, int, int, int] = (21, 21, 15, 0),
) -> HandPartition:
    """Optimal disjoint decomposition of a hand (up to 27 cards) with LRU cache."""
    if not hand_cards:
        return HandPartition([], 0.0, 0, 0, 0, 0, 0)

    # Build slot counts for exact suit/wild/rank representation
    sr = [[0] * 13 for _ in range(4)]
    nat_counts = [0] * 13
    j_small = 0
    j_big = 0
    wilds = 0
    for cid in hand_cards:
        slot = card_to_slot(cid)
        if slot == WILD_SLOT:
            wilds += 1
        elif slot == SJ_SLOT:
            j_small += 1
        elif slot == BJ_SLOT:
            j_big += 1
        elif 0 <= slot < 52:
            sidx = slot // 13
            ridx = slot % 13
            sr[sidx][ridx] += 1
            nat_counts[ridx] += 1

    # Build compact cache key (only keep suit matrix when a SF is potentially reachable)
    sf_possible = False
    for target_ranks, _, _ in STRAIGHT_DEFS:
        for sidx in range(4):
            if sum(1 for tr in target_ranks if sr[sidx][tr - 3] == 0) <= wilds:
                sf_possible = True
                break
        if sf_possible:
            break

    key = (
        tuple(nat_counts),
        j_small,
        j_big,
        wilds,
        tuple(tuple(row) for row in sr) if sf_possible else None,
        boss_ctx,
    )
    cached = _DECOMPOSE_CACHE.get(key)
    if cached is not None:
        _DECOMPOSE_CACHE.move_to_end(key)
        return cached

    # Enumerate candidate sequence combos (SF, consecutive triplets, consecutive pairs, straights)
    best_total = -1e18
    best_part: Optional[HandPartition] = None
    max_nodes = 140
    nodes = 0

    def _take_suits(cur_sr: list[list[int]], cur_nc: list[int], rank_idx: int, need: int) -> list[int]:
        """Prefer taking from suits with count==2 first or non-SF suits."""
        taken: list[int] = []
        # Prefer taking from the most abundant suit at this rank
        suit_order = sorted((0, 1, 2, 3), key=lambda s: cur_sr[s][rank_idx], reverse=True)
        for s in suit_order:
            while cur_sr[s][rank_idx] > 0 and len(taken) < need:
                cur_sr[s][rank_idx] -= 1
                cur_nc[rank_idx] -= 1
                taken.append(s)
            if len(taken) == need:
                break
        return taken

    def _restore_suits(cur_sr: list[list[int]], cur_nc: list[int], rank_idx: int, taken: list[int]) -> None:
        for s in taken:
            cur_sr[s][rank_idx] += 1
            cur_nc[rank_idx] += 1

    def dfs_clean(
        cur_sr: list[list[int]],
        cur_nc: list[int],
        cur_w: int,
        chosen: list[Combo],
        stage: int,
    ) -> None:
        nonlocal best_total, best_part, nodes
        nodes += 1

        rem_score, rem_combos = _solve_same_rank(cur_nc, j_small, j_big, cur_w, boss_ctx)
        all_c = (chosen + rem_combos) if chosen else rem_combos
        tot_cards = sum(c.length for c in all_c)
        part = _score_combos(all_c, tot_cards, boss_ctx)
        # Preserve small wild-flexibility bonus from _solve_same_rank
        rem_cards = sum(c.length for c in rem_combos)
        raw_rem_score = _score_combos(rem_combos, rem_cards, boss_ctx).score
        sc = part.score + (rem_score - raw_rem_score)

        if sc > best_total:
            best_total = sc
            best_part = part

        if nodes >= max_nodes or sum(cur_nc) + cur_w < 5:
            return

        # Stage 0: Straight Flushes
        if stage <= 0 and sf_possible:
            sf_cands = []
            for target_ranks, end_r, _ in STRAIGHT_DEFS:
                for sidx in range(4):
                    miss = 0
                    breaks_big = False
                    breaks_b = 0
                    for tr in target_ranks:
                        ri = tr - 3
                        if cur_sr[sidx][ri] == 0:
                            miss += 1
                        elif cur_nc[ri] >= 6:
                            breaks_big = True
                        elif cur_nc[ri] >= 4:
                            breaks_b += 1
                    if breaks_big or miss > cur_w or miss > 2:
                        continue
                    sf_cands.append((miss, breaks_b, -end_r, sidx, target_ranks, end_r))
            sf_cands.sort()
            for miss, _, _, sidx, target_ranks, end_r in sf_cands[:4]:
                if nodes >= max_nodes:
                    return
                used_ranks: list[int] = []
                for tr in target_ranks:
                    ri = tr - 3
                    if cur_sr[sidx][ri] > 0:
                        cur_sr[sidx][ri] -= 1
                        cur_nc[ri] -= 1
                        used_ranks.append(ri)
                chosen.append(Combo(CardType.STRAIGHT_FLUSH, end_r, 5, miss))
                dfs_clean(cur_sr, cur_nc, cur_w - miss, chosen, 0)
                chosen.pop()
                for ri in used_ranks:
                    cur_sr[sidx][ri] += 1
                    cur_nc[ri] += 1

        # Stage 1: Consecutive Triplets (钢板)
        if stage <= 1 and sum(cur_nc) + cur_w >= 6:
            ct_cands = []
            for target_ranks, end_r in CONSEC_TRIP_DEFS:
                if any(cur_nc[tr - 3] >= 4 for tr in target_ranks):
                    continue
                miss = sum(max(0, 3 - cur_nc[tr - 3]) for tr in target_ranks)
                if miss <= cur_w and miss <= 1:
                    # Only build consecutive triplets using non-2 ranks (already excluded)
                    ct_cands.append((miss, -end_r, target_ranks, end_r))
            ct_cands.sort()
            for miss, _, target_ranks, end_r in ct_cands[:3]:
                if nodes >= max_nodes:
                    return
                taken_map: list[tuple[int, list[int]]] = []
                for tr in target_ranks:
                    ri = tr - 3
                    take_n = min(3, cur_nc[ri])
                    taken_map.append((ri, _take_suits(cur_sr, cur_nc, ri, take_n)))
                chosen.append(Combo(CardType.CONSECUTIVE_TRIPLETS, end_r, 6, miss))
                dfs_clean(cur_sr, cur_nc, cur_w - miss, chosen, 1)
                chosen.pop()
                for ri, tlist in taken_map:
                    _restore_suits(cur_sr, cur_nc, ri, tlist)

        # Stage 2: Consecutive Pairs (连对)
        if stage <= 2 and sum(cur_nc) + cur_w >= 6:
            cp_cands = []
            for target_ranks, end_r in CONSEC_PAIR_DEFS:
                if any(cur_nc[tr - 3] >= 4 for tr in target_ranks):
                    continue
                miss = sum(max(0, 2 - cur_nc[tr - 3]) for tr in target_ranks)
                if miss <= cur_w and miss <= 1:
                    break_trip = sum(1 for tr in target_ranks if cur_nc[tr - 3] == 3)
                    # Don't waste wild or break multiple trips for low consecutive pairs
                    if break_trip <= 1:
                        cp_cands.append((miss, break_trip, end_r, target_ranks))
            cp_cands.sort()
            for miss, _, end_r, target_ranks in cp_cands[:4]:
                if nodes >= max_nodes:
                    return
                taken_map = []
                for tr in target_ranks:
                    ri = tr - 3
                    take_n = min(2, cur_nc[ri])
                    taken_map.append((ri, _take_suits(cur_sr, cur_nc, ri, take_n)))
                chosen.append(Combo(CardType.CONSECUTIVE_PAIRS, end_r, 6, miss))
                dfs_clean(cur_sr, cur_nc, cur_w - miss, chosen, 2)
                chosen.pop()
                for ri, tlist in taken_map:
                    _restore_suits(cur_sr, cur_nc, ri, tlist)

        # Stage 3: Plain Straights (5 cards, never break natural 4+ bombs)
        if stage <= 3 and sum(cur_nc) + cur_w >= 5:
            st_cands = []
            for target_ranks, end_r, _ in STRAIGHT_DEFS:
                if any(cur_nc[tr - 3] >= 4 for tr in target_ranks):
                    continue
                miss = sum(1 for tr in target_ranks if cur_nc[tr - 3] == 0)
                if miss > cur_w or miss > 1:
                    continue
                # Prefer straights that consume singletons instead of breaking pairs/triplets/2s
                cost_break = 0
                for tr in target_ranks:
                    c = cur_nc[tr - 3]
                    if c == 1:
                        cost_break -= 2  # consumes a singleton!
                    elif c == 2:
                        cost_break += 2
                    elif c == 3:
                        cost_break += 4
                    if tr == 15:
                        cost_break += 3  # discourage wasting a 2 in A-5/2-6 unless super clean
                st_cands.append((miss, cost_break, end_r, target_ranks))
            st_cands.sort()
            for miss, _, end_r, target_ranks in st_cands[:6]:
                if nodes >= max_nodes:
                    return
                taken_map = []
                for tr in target_ranks:
                    ri = tr - 3
                    if cur_nc[ri] > 0:
                        taken_map.append((ri, _take_suits(cur_sr, cur_nc, ri, 1)))
                chosen.append(Combo(CardType.STRAIGHT, end_r, 5, miss))
                dfs_clean(cur_sr, cur_nc, cur_w - miss, chosen, 3)
                chosen.pop()
                for ri, tlist in taken_map:
                    _restore_suits(cur_sr, cur_nc, ri, tlist)

    dfs_clean(sr, nat_counts, wilds, [], 0)
    assert best_part is not None

    if len(_DECOMPOSE_CACHE) >= _DECOMPOSE_CACHE_MAX:
        _DECOMPOSE_CACHE.popitem(last=False)
    _DECOMPOSE_CACHE[key] = best_part
    return best_part


def _hand_after_move(hand_cards: list[str], move: dict) -> list[str]:
    used = Counter(str(c) for c in (move.get("card_ids") or []))
    rem: list[str] = []
    for cid in hand_cards:
        if used.get(cid, 0) > 0:
            used[cid] -= 1
        else:
            rem.append(cid)
    return rem


# =============================================================================
# Section 4: Unstoppable Clear Solver & Tactical Policy
# =============================================================================

def _assign_team_role(tracker: GameTracker) -> str:
    """Determine strategic role for our seat."""
    if len(tracker.finished) == 2:
        return "DUEL"
    if tracker.mate in tracker.finished_set:
        return "SOLO_WINNING"
    if len(tracker.finished) == 1:
        return "SOLO_DEFENDING"
    my_c = tracker.my_cards
    mt_c = tracker.mate_cards
    if mt_c <= 5 and my_c >= mt_c + 3:
        return "SUPPORT"
    if my_c <= 6 and mt_c >= my_c + 2:
        return "RUNNER"
    if my_c + 5 <= mt_c and my_c <= 11:
        return "RUNNER"
    if mt_c + 5 <= my_c and mt_c <= 11:
        return "SUPPORT"
    return "BALANCED"


def _combo_is_hard_win(combo: Combo, tracker: GameTracker) -> bool:
    """True if this combo is guaranteed to take/hold control against opponents."""
    fake_mv = {"type": combo.mtype, "rank": combo.rank, "length": combo.length}
    return tracker.is_absolutely_unbeatable(fake_mv)


def _is_unstoppable_clear(part: HandPartition, tracker: GameTracker) -> bool:
    """True if winning the lead lets us guarantee emptying our hand (<= 1 non-boss combo)."""
    if not part.combos:
        return True
    if len(part.combos) == 1:
        return True
    hard_wins = sum(1 for c in part.combos if _combo_is_hard_win(c, tracker))
    return hard_wins >= len(part.combos) - 1


def _find_matching_move(combo: Combo, legal_moves: list[dict]) -> Optional[dict]:
    """Find legal move matching a planned Combo (preferring non-wild/minimal wild)."""
    matches = [
        m for m in legal_moves
        if int(m.get("type") or 0) == combo.mtype
        and int(m.get("rank") or 0) == combo.rank
        and move_len(m) == combo.length
    ]
    if not matches:
        return None
    matches.sort(key=lambda m: sum(1 for c in (m.get("card_ids") or []) if is_wild_id(c)))
    return matches[0]


def _pick_finishing_move(
    finishing_moves: list[dict],
    tracker: GameTracker,
) -> dict:
    """Pick optimal finishing move considering guandan-trainer's scoring multipliers."""
    opp_already_first = (
        len(tracker.finished) >= 1
        and team_id(tracker.finished[0]) != team_id(tracker.role)
    )

    def key_fn(m: dict) -> tuple[int, int, int, int]:
        mt = int(m.get("type") or 0)
        ln = move_len(m)
        mult = bomb_multiplier(mt, ln)
        rk = int(m.get("rank") or 0)
        if opp_already_first:
            # Minimize losing multiplier!
            return (-mult, -int(is_bomb_type(mt)), rk, int(m.get("id") or 0))
        return (mult, ln if is_bomb_type(mt) else 0, rk, int(m.get("id") or 0))

    return max(finishing_moves, key=key_fn)


def _score_lead_combo(
    combo: Combo,
    move: dict,
    part_before: HandPartition,
    part_after: HandPartition,
    tracker: GameTracker,
    team_role: str,
) -> float:
    mt = combo.mtype
    rk = combo.rank
    ln = combo.length
    is_bomb = combo.is_bomb
    is_hard = _combo_is_hard_win(combo, tracker)
    is_soft = tracker.is_soft_boss({"type": mt, "rank": rk, "length": ln})
    wild_used = sum(1 for c in (move.get("card_ids") or []) if is_wild_id(c))
    opp_min = tracker.min_opp_cards
    next_oc = tracker.next_opp_cards
    mate_c = tracker.mate_cards
    my_c = tracker.my_cards
    non_bomb_combos = [c for c in part_before.combos if not c.is_bomb]

    # 1) Unstoppable clear execution: lead hard wins BEFORE the weak combo!
    if _is_unstoppable_clear(part_before, tracker):
        hard_list = [c for c in part_before.combos if _combo_is_hard_win(c, tracker)]
        if len(hard_list) == len(part_before.combos):
            # All combos are hard wins! Lead biggest multi-card / weaker bomb first,
            # save biggest non-bomb boss for very last (or huge bomb for multiplier if winning).
            opp_first = len(tracker.finished) >= 1 and team_id(tracker.finished[0]) != team_id(tracker.role)
            if is_bomb:
                return 200.0 + (0.0 if opp_first else 5.0 * bomb_multiplier(mt, ln)) - rk * 0.05
            return 210.0 + ln * 1.5 - rk * 0.05
        if is_hard:
            # Play hard win to clear path to the final weak combo
            return 220.0 + (12.0 if not is_bomb else 0.0) + ln * 0.8 - rk * 0.05
        return 100.0

    # 2) Never lead a bomb in normal play unless only bombs remain or opp about to finish
    if is_bomb:
        if not non_bomb_combos:
            # Only bombs left: play smallest bomb first (or save biggest)
            return -50.0 - type_weight(mt, ln) * 0.3 - rk * 0.1
        score = -120.0 - type_weight(mt, ln) * 0.8 - rk * 0.2
        if opp_min <= 4 and mt in (CardType.BOMB_4, CardType.BOMB_5):
            # Only slightly less bad if desperate
            score += 12.0
        # Avoid inflating multiplier when opponent already won 1st!
        if len(tracker.finished) >= 1 and team_id(tracker.finished[0]) != team_id(tracker.role):
            if bomb_multiplier(mt, ln) > 1:
                score -= 60.0
        return score

    # 3) Standard non-bomb lead scoring
    score = 0.0
    # Prefer keeping our optimal partition intact
    in_partition = any(
        c.mtype == mt and c.rank == rk and c.length == ln
        for c in part_before.combos
    )
    if in_partition:
        score += 10.0
    else:
        # Evaluate structural penalty for deviating from partition
        score += (part_after.score - part_before.score) * 0.65

    # Strongly discourage wasting wildcards on normal leads
    score -= wild_used * 6.5

    # Base tempo order by combo type (shed multi-card weak combos early!)
    if mt == CardType.STRAIGHT:
        if rk in (5, 6):
            # A-2-3-4-5 / 2-3-4-5-6 spend high control cards (2, and A for A-5) as low fodder
            score += 9.5 if my_c <= 8 else 6.0
        else:
            score += 16.0 - (rk - 7) * 0.9
    elif mt == CardType.CONSECUTIVE_PAIRS:
        score += 15.5 - (rk - 5) * 1.0
    elif mt == CardType.CONSECUTIVE_TRIPLETS:
        score += 15.0 - (rk - 4) * 1.0
    elif mt == CardType.TRIPLET_PAIR:
        score += 14.2 - (rk - 3) * 0.95
        if rk >= 14:
            score -= 6.0  # save strong AAA/222 full houses for later
    elif mt == CardType.TRIPLET:
        score += 11.0 - (rk - 3) * 0.9
        if rk >= 14:
            score -= 5.0
    elif mt == CardType.PAIR:
        if rk <= 10:
            score += 12.5 - (rk - 3) * 0.75
        elif rk <= 13:
            score += 9.5 - (rk - 11) * 1.0
        elif rk == 14:
            score += 5.0
        elif rk == 15:
            score += 1.0
        else:
            score -= 8.0  # don't lead joker pair early!
    elif mt == CardType.SINGLE:
        if rk <= 10:
            score += 11.8 - (rk - 3) * 0.7
        elif rk <= 12:
            score += 9.0 - (rk - 11) * 0.9
        elif rk == 13:
            score += 6.2
        elif rk == 14:
            score += 3.2
        elif rk == 15:
            score -= 2.5
        elif rk == 20:
            score -= 8.5
        else:
            score -= 11.5

    # Control retention: avoid burning sole soft boss early unless near endgame
    if is_soft and len(non_bomb_combos) >= 3:
        score -= 7.5
    if is_hard and len(non_bomb_combos) >= 3:
        score -= 4.0

    # Endgame / runner adjustment: when only 2 non-bomb combos remain, lead the stronger
    # one first if it can force the win!
    if len(non_bomb_combos) == 2:
        other = next((c for c in non_bomb_combos if not (c.mtype == mt and c.rank == rk and c.length == ln)), None)
        if other is not None and is_soft and not tracker.is_soft_boss({"type": other.mtype, "rank": other.rank, "length": other.length}):
            score += 18.0
        elif other is not None and other.mtype == mt and rk > other.rank:
            # Lead high single/pair first when opponent is low to grab/retain tempo
            if opp_min <= 4:
                score += 10.0

    # Anti-opponent low-card defense
    if opp_min <= 5:
        if next_oc <= 5 and ln == next_oc and rk <= 13:
            # Strongly avoid handing the low-card next opponent an exact finishing window
            score -= 18.0 if next_oc <= 2 else 10.0
        # If only singles remain (or we must lead a single when opp has 1 card), lead high!
        if next_oc == 1 and mt == CardType.SINGLE:
            score += rk * 1.4
        elif opp_min == 1 and mt == CardType.SINGLE and ln == 1:
            score += rk * 0.8
        # Prefer multi-card plays over singles when opp is down to 1-2 cards
        if opp_min <= 2 and ln >= 2:
            score += 14.0
        elif opp_min <= 3 and ln >= 4:
            score += 8.0

    # Teammate feeding (SUPPORT role!)
    if tracker.mate_active and team_role == "SUPPORT" and mate_c <= 6:
        if ln == mate_c and rk <= 13 and next_oc != mate_c:
            # Feed teammate's exact finishing count!
            score += 22.0 + (12 - min(12, rk)) * 0.6
        elif mate_c == 1 and mt == CardType.SINGLE and rk <= 11 and next_oc != 1:
            score += 18.0
        elif mate_c == 2 and mt == CardType.PAIR and rk <= 11 and next_oc != 2:
            score += 18.0
        elif tracker.led_types.get(tracker.mate):
            last_led = tracker.led_types[tracker.mate][-1]
            if mt == last_led and rk <= 11 and next_oc != ln:
                score += 6.0

    # Slight extra bonus for shedding burden combos when hand is large
    if my_c >= 12 and ln >= 5:
        score += 3.5

    # Small bonus if leading a combo leaves a very clean single-turn/2-turn endgame
    if part_after.total_turns <= 1:
        score += 25.0
    elif part_after.total_turns == 2 and part_after.control_count >= 1:
        score += 10.0

    # Tie-breaker: prefer fewer remaining weak combos and higher remaining partition score
    score += 0.25 * (part_after.score - part_before.score)
    return score


def _score_follow_candidates(
    valid_moves: list[dict],
    last_move: dict,
    tracker: GameTracker,
    part_before: HandPartition,
    team_role: str,
) -> tuple[list[tuple[float, dict]], bool]:
    """Score every legal move (including PASS) when following.

    Returns (sorted [(score, move), ...], has_proven_clear).
    """
    last_player = str(last_move.get("player") or "")
    lm_type = int(last_move.get("type") or 0)
    lm_rank = int(last_move.get("rank") or 0)
    lm_len = move_len(last_move)
    lm_is_bomb = is_bomb_type(lm_type)
    last_is_mate = (last_player == tracker.mate)
    mate_finished = tracker.mate in tracker.finished_set
    is_jiefeng_from_mate = last_is_mate and mate_finished

    opp_min = tracker.min_opp_cards
    next_oc = tracker.next_opp_cards
    mate_c = tracker.mate_cards
    my_c = tracker.my_cards
    opp_already_first = (
        len(tracker.finished) >= 1
        and team_id(tracker.finished[0]) != team_id(tracker.role)
    )
    mate_already_first = (
        len(tracker.finished) >= 1
        and team_id(tracker.finished[0]) == team_id(tracker.role)
        and tracker.finished[0] == tracker.mate
    )

    last_is_next_opp = (last_player == tracker.next_opp)
    last_is_prev_opp = (not last_is_mate and not last_is_next_opp and last_player != "")
    mate_still_to_act = (
        tracker.mate_active
        and tracker.mate not in tracker.current_round_passed
        and last_is_prev_opp
    )

    pass_move = next((m for m in valid_moves if int(m.get("type") or 0) == 0), None)
    non_pass = [m for m in valid_moves if int(m.get("type") or 0) != 0]

    # --- Compute tactical PASS score ---
    pass_score = 0.0
    if pass_move is not None:
        if is_jiefeng_from_mate:
            # 接风场景：队友刚走完！如果下家对手大概率管不上，必须 PASS 接风拿免费首发！
            p_next_beats = tracker.estimate_beat_prob(tracker.next_opp, last_move)
            if next_oc > 5:
                if lm_is_bomb or lm_rank >= 14 or lm_type in (CardType.CONSECUTIVE_TRIPLETS, CardType.CONSECUTIVE_PAIRS):
                    pass_score = 26.0
                elif p_next_beats < 0.45:
                    pass_score = 18.0
                else:
                    pass_score = 6.0 - 14.0 * p_next_beats
            else:
                # Next opp low! Only pass to jiefeng if opponent probably can't beat it
                if p_next_beats < 0.15:
                    pass_score = 16.0
                elif lm_len > next_oc and not (next_oc >= 4 and tracker.max_possible_opp_bomb(next_oc)[0] > 0):
                    pass_score = 22.0
                else:
                    pass_score = -14.0 - 12.0 * p_next_beats
        elif last_is_mate:
            # Active teammate currently winning the trick
            p_next_beats = tracker.estimate_beat_prob(tracker.next_opp, last_move)
            if next_oc <= 3 and lm_rank <= 13 and (next_oc == lm_len or next_oc >= 4):
                # Opp may finish on this very trick! Contest aggressively.
                pass_score = -22.0
            elif next_oc <= 5 and lm_rank <= 11 and p_next_beats >= 0.45:
                pass_score = -8.0
            elif lm_is_bomb or lm_rank >= 14 or (mate_c <= 8 and opp_min > 5):
                # Strong mate play or mate close to finishing -> yield!
                pass_score = 22.0
            elif lm_type in (CardType.STRAIGHT, CardType.CONSECUTIVE_PAIRS, CardType.CONSECUTIVE_TRIPLETS, CardType.TRIPLET_PAIR) and lm_rank >= 10:
                pass_score = 14.0
            elif team_role == "SUPPORT" and opp_min > 5:
                pass_score = 18.0
            elif team_role == "RUNNER" and my_c <= 6 and opp_min > 4 and lm_rank <= 11:
                # Runner can smoothly overtake weak mate lead to rush out
                pass_score = 2.0
            else:
                # Default: yield moderately to teammate when opp is safe
                pass_score = 10.5 if opp_min > 5 else 4.0
        else:
            # Opponent currently winning the trick
            if last_is_next_opp:
                # Passing hands the lead directly to next_opp!
                pass_score = -6.0
            elif last_is_prev_opp:
                # Teammate may still act after us in normal seat order (wait: in seat order
                # User -> RightBot -> PartnerBot -> LeftBot: if LeftBot(prev_opp) led,
                # WE act immediately, then RightBot(next_opp), then PartnerBot(mate)!)
                pass_score = -2.5 if mate_still_to_act else -5.5
            else:
                pass_score = -4.0

            # Urgency when opponents are low
            if opp_min <= 2:
                pass_score -= 22.0
            elif opp_min <= 4:
                pass_score -= 13.0
            elif opp_min <= 6:
                pass_score -= 7.0
            elif opp_min <= 9:
                pass_score -= 3.0

            # Especially dangerous if opponent who holds the trick is the low-card one
            last_p_cards = tracker.remaining.get(last_player, 27)
            if last_p_cards <= 3:
                pass_score -= 18.0
            elif last_p_cards <= 6:
                pass_score -= 8.0

            # Opponent played a big combo or bomb early/mid: passing isn't terrible unless opp is low
            if lm_is_bomb and opp_min >= 8:
                pass_score += 7.0
            elif lm_rank >= 15 and opp_min >= 10:
                pass_score += 4.0

            # In 1v2 (mate finished 1st) or 2v1 (opp finished 1st) adjust aggressiveness
            if opp_already_first:
                # Need to avoid 4th place (last) if possible, or play solid
                pass_score -= 2.0
            elif mate_already_first:
                pass_score += 2.0

            # If we have a weak hand in early game (no danger), letting teammate/passing saves control
            if part_before.total_turns >= 7 and opp_min >= 12 and lm_rank >= 14:
                pass_score += 4.5

    results: list[tuple[float, dict]] = []
    if pass_move is not None:
        results.append((pass_score, pass_move))

    has_proven_clear = False
    boss_ctx = tracker.boss_context()
    non_bomb_responses = [m for m in non_pass if not is_bomb_type(int(m.get("type") or 0))]
    has_non_bomb = bool(non_bomb_responses)

    for mv in non_pass:
        mt = int(mv.get("type") or 0)
        rk = int(mv.get("rank") or 0)
        ln = move_len(mv)
        bomb_used = is_bomb_type(mt)
        wild_used = sum(1 for c in (mv.get("card_ids") or []) if is_wild_id(c))
        rem_cards = _hand_after_move(tracker.hand_ids, mv)

        # Finish-in-1 (already handled at top level, keep huge score as safeguard)
        if not rem_cards:
            results.append((1000.0, mv))
            has_proven_clear = True
            continue

        part_after = decompose_hand(rem_cards, boss_ctx)
        delta_struct = part_after.score - part_before.score

        # Core value: exact change in hand quality!
        score = delta_struct * 1.15

        # Slight base bonus for shedding cards / seizing tempo
        score += 1.2 * ln

        # Avoid wasting wildcards on small non-bomb beats
        if wild_used > 0 and not bomb_used:
            score -= 2.2 * wild_used

        # Unstoppable clear check!
        unstop = _is_unstoppable_clear(part_after, tracker)
        if unstop:
            # Verify whether taking the trick actually gains the lead (usually beating
            # with a boss or taking when opp low gives us control, otherwise still great!)
            if tracker.is_absolutely_unbeatable(mv) or opp_min <= 6:
                score += 78.0
                has_proven_clear = True
            else:
                score += 36.0
        elif part_after.total_turns == 1:
            score += 24.0

        # Teammate interaction
        if last_is_mate:
            if is_jiefeng_from_mate:
                # Only beat mate's winning card if it's cheap / necessary to block next_opp
                if bomb_used:
                    score -= 18.0
                else:
                    score -= 3.5
                    # Prefer winning with a decent card so next_opp can't easily reclaim
                    if tracker.is_soft_boss(mv):
                        score += 5.0
            else:
                # Don't steal active teammate's trick unless blocking low opp or rushing out!
                if next_oc <= 4 and lm_rank <= 13 and not bomb_used:
                    # Blocking next_opp: prefer high/boss non-bomb!
                    score += 0.55 * rk
                    if tracker.is_soft_boss(mv):
                        score += 6.0
                elif team_role == "RUNNER" and my_c <= 5 and not bomb_used and part_after.total_turns <= 2:
                    score += 5.0
                elif bomb_used:
                    score -= 26.0
                else:
                    score -= 8.0

        # Interception priority (matches and exceeds v1.3's proven intercept rule!)
        if not last_is_mate:
            if next_oc <= 5 and lm_len == next_oc and lm_rank <= 13:
                if not bomb_used:
                    # Prefer strong non-bomb control to slam the door shut
                    score += 13.0 + 0.55 * rk
                    if tracker.is_soft_boss(mv):
                        score += 5.0
                elif not has_non_bomb:
                    score += 10.0 + 0.15 * rk
            elif opp_min <= 4:
                if not bomb_used:
                    score += 8.0 + 0.25 * rk
                else:
                    # Bombing to stop an imminent finish!
                    score += 14.0
            elif opp_min <= 6:
                if not bomb_used:
                    score += 3.5 + 0.1 * rk

        # Bomb discipline & scoring multiplier awareness
        if bomb_used:
            wt = type_weight(mt, ln)
            mult = bomb_multiplier(mt, ln)
            # Base penalty for consuming a bomb (part_after delta already accounts for losing
            # the bomb value, so keep this moderate to avoid double-counting!)
            if opp_min >= 14:
                score -= 9.5 + 0.08 * wt
            elif opp_min >= 9:
                score -= 5.0 + 0.06 * wt
            elif opp_min >= 6:
                score -= 2.0 + 0.04 * wt
            else:
                score += 2.5

            # Prefer smaller bomb when multiple bombs can beat (unless finishing/winning mult)
            if not mate_already_first:
                score -= 0.06 * wt + 0.12 * rk

            # Multiplier strategy!
            if mate_already_first and mult > 1:
                score += 9.0 * mult  # Winning side wants extra multiplier if safe
            elif opp_already_first and mult > 1:
                score -= 14.0 * mult  # Losing side avoids inflating loss!

            # If opponent just played a regular bomb and we have a non-bomb? (Impossible)
            # If we can counter-bomb a low opp's bomb, strong bonus!
            if lm_is_bomb and opp_min <= 8:
                score += 6.0

            # Avoid burning a Straight Flush on a trivial non-bomb trick when opp is safe
            if mt == CardType.STRAIGHT_FLUSH and not lm_is_bomb and opp_min >= 10 and not unstop:
                score -= 10.0

        # Early/mid-game control conservation: don't burn 2/小王/大王 (or pair of 2/jokers)
        # to answer a tiny single/pair while opponents still hold plenty of cards.
        if not bomb_used and not unstop and opp_min >= 10 and part_after.total_turns >= 3:
            last_p_cards = tracker.remaining.get(last_player, 27)
            if last_p_cards >= 10:
                if mt == CardType.SINGLE and lm_rank <= 10:
                    if rk == 21:
                        score -= 9.5
                    elif rk == 20:
                        score -= 7.5
                    elif rk == 15:
                        score -= 4.2
                elif mt == CardType.PAIR and lm_rank <= 9:
                    if rk >= 20:
                        score -= 9.0
                    elif rk == 15:
                        score -= 4.5

        # Penalty for breaking strong structures needlessly is already inside delta_struct!
        # Add subtle preference for lower-rank natural follow when delta is close (save A/2/jokers)
        if not bomb_used and opp_min > 5:
            if rk >= 20:
                score -= 1.8
            elif rk == 15:
                score -= 1.0
            elif rk == 14:
                score -= 0.35

        # Tie-breaker: slightly prefer lower rank for normal beats
        if not bomb_used and opp_min > 4:
            score -= rk * 0.03

        results.append((score, mv))

    results.sort(key=lambda pair: pair[0], reverse=True)
    return (results, has_proven_clear)


def _tactical_decide(
    role: str,
    valid_moves: list[dict],
    last_move: Optional[dict],
    tracker: GameTracker,
) -> tuple[int, list[tuple[float, dict]], bool]:
    """Run tactical policy. Returns (best_move_id, ranked_candidates, is_locked)."""
    if len(valid_moves) == 1:
        return (int(valid_moves[0]["id"]), [(1000.0, valid_moves[0])], True)

    is_leader = (last_move is None or int(last_move.get("type") or 0) == 0)
    my_count = tracker.my_cards

    # 1. Immediate finish-in-1 check
    finishing = [
        m for m in valid_moves
        if int(m.get("type") or 0) != 0 and move_len(m) == my_count
    ]
    if finishing:
        win_mv = _pick_finishing_move(finishing, tracker)
        return (int(win_mv["id"]), [(10000.0, win_mv)], True)

    team_role = _assign_team_role(tracker)
    boss_ctx = tracker.boss_context()
    part_before = decompose_hand(tracker.hand_ids, boss_ctx)

    # 2. Leading
    if is_leader:
        real_moves = [m for m in valid_moves if int(m.get("type") or 0) != 0]
        if not real_moves:
            return (int(valid_moves[0]["id"]), [(0.0, valid_moves[0])], True)

        # Deduplicate moves with identical (type, rank, length, wild_used) keeping least-damaging suit
        grouped: dict[tuple[int, int, int, int], list[dict]] = defaultdict(list)
        for m in real_moves:
            grouped[_move_signature(m)].append(m)

        candidates: list[dict] = []
        for sig, grp in grouped.items():
            if len(grp) == 1:
                candidates.append(grp[0])
            else:
                # Choose suit copy that preserves the best remaining hand (e.g. don't break a SF!)
                best_m = grp[0]
                best_sc = -1e18
                for m in grp:
                    rem = _hand_after_move(tracker.hand_ids, m)
                    sc = decompose_hand(rem, boss_ctx).score
                    if sc > best_sc:
                        best_sc = sc
                        best_m = m
                candidates.append(best_m)

        unstop = _is_unstoppable_clear(part_before, tracker)
        scored: list[tuple[float, dict]] = []
        for m in candidates:
            mt = int(m.get("type") or 0)
            rk = int(m.get("rank") or 0)
            ln = move_len(m)
            wu = sum(1 for c in (m.get("card_ids") or []) if is_wild_id(c))
            combo = Combo(mt, rk, ln, wu)
            rem = _hand_after_move(tracker.hand_ids, m)
            part_after = decompose_hand(rem, boss_ctx)
            sc = _score_lead_combo(combo, m, part_before, part_after, tracker, team_role)
            scored.append((sc, m))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        return (int(scored[0][1]["id"]), scored, unstop)

    # 3. Following
    # Deduplicate suit copies before scoring
    pass_moves = [m for m in valid_moves if int(m.get("type") or 0) == 0]
    real_moves = [m for m in valid_moves if int(m.get("type") or 0) != 0]
    grouped_f: dict[tuple[int, int, int, int], list[dict]] = defaultdict(list)
    for m in real_moves:
        grouped_f[_move_signature(m)].append(m)

    dedup_moves: list[dict] = list(pass_moves[:1])
    for sig, grp in grouped_f.items():
        if len(grp) == 1:
            dedup_moves.append(grp[0])
        else:
            best_m = grp[0]
            best_sc = -1e18
            for m in grp:
                rem = _hand_after_move(tracker.hand_ids, m)
                sc = decompose_hand(rem, boss_ctx).score
                if sc > best_sc:
                    best_sc = sc
                    best_m = m
            dedup_moves.append(best_m)

    scored_f, has_clear = _score_follow_candidates(dedup_moves, last_move, tracker, part_before, team_role)
    return (int(scored_f[0][1]["id"]), scored_f, has_clear)


# =============================================================================
# Section 5: Fast Integer Simulator, Exact 1v1 Solver & Belief-Weighted PIMC
# =============================================================================

def _slots_from_ids(card_ids: list[str]) -> list[int]:
    cnt = [0] * NUM_SLOTS
    for cid in card_ids:
        s = card_to_slot(cid)
        if s >= 0:
            cnt[s] += 1
    return cnt


def _rank_counts_from_slots(slots: list[int]) -> tuple[list[int], int, int, int]:
    """Return (nat_13_counts, j_small, j_big, wilds)."""
    nc = [0] * 13
    for s in range(4):
        base = s * 13
        for ri in range(13):
            nc[ri] += slots[base + ri]
    return (nc, slots[SJ_SLOT], slots[BJ_SLOT], slots[WILD_SLOT])


# Fast move representation: (mtype, rank, length, wild_used, slot_deltas_tuple)
# slot_deltas_tuple is tuple of (slot_idx, count) pairs.
FastMove = tuple[int, int, int, int, tuple[tuple[int, int], ...]]
PASS_FAST_MOVE: FastMove = (0, 0, 0, 0, ())


def _take_slots_for_rank(slots: list[int], rank_idx: int, need: int) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    rem = need
    # Prefer suits with count == 2 (or non-SF suits) to avoid splitting straight flushes casually
    for s in (1, 2, 3, 0):
        slot = s * 13 + rank_idx
        c = slots[slot]
        if c > 0:
            take = c if c < rem else rem
            out.append((slot, take))
            rem -= take
            if rem == 0:
                break
    return out


def _fast_gen_all_moves(slots: list[int]) -> list[FastMove]:
    """Generate canonical legal moves mirroring guandan-trainer's rules.py 100%."""
    moves: list[FastMove] = []
    nc, js, jb, wilds = _rank_counts_from_slots(slots)

    # A. King bomb
    if js == 2 and jb == 2:
        moves.append((CardType.KING_BOMB, 999, 4, 0, ((SJ_SLOT, 2), (BJ_SLOT, 2))))

    # B. Bombs (4+ of one non-joker rank, choosing 0..wilds wilds)
    for ri in range(13):
        c = nc[ri]
        if c == 0:
            continue
        r = ri + 3
        for w in range(wilds + 1):
            total = c + w
            if total < 4:
                continue
            deltas = _take_slots_for_rank(slots, ri, c)
            if w > 0:
                deltas.append((WILD_SLOT, w))
            moves.append((bomb_type_for_len(total), r, total, w, tuple(deltas)))

    # C. Straight flushes and plain straights (5 cards, incl. A-5 and 2-6)
    for target_ranks, end_r, _ in STRAIGHT_DEFS:
        emitted_all_wild_sf = False
        for s in range(4):
            base = s * 13
            need_w = 0
            nat_deltas: list[tuple[int, int]] = []
            for tr in target_ranks:
                slot = base + (tr - 3)
                if slots[slot] > 0:
                    nat_deltas.append((slot, 1))
                else:
                    need_w += 1
            if need_w <= wilds:
                if not nat_deltas:
                    if emitted_all_wild_sf:
                        continue
                    emitted_all_wild_sf = True
                if need_w > 0:
                    nat_deltas.append((WILD_SLOT, need_w))
                moves.append((CardType.STRAIGHT_FLUSH, end_r, 5, need_w, tuple(nat_deltas)))

        need_w = 0
        nat_deltas = []
        for tr in target_ranks:
            ri = tr - 3
            if nc[ri] > 0:
                nat_deltas.extend(_take_slots_for_rank(slots, ri, 1))
            else:
                need_w += 1
        if need_w <= wilds:
            if need_w > 0:
                nat_deltas.append((WILD_SLOT, need_w))
            moves.append((CardType.STRAIGHT, end_r, 5, need_w, tuple(nat_deltas)))

    # D. Consecutive pairs (3 consecutive pairs, 3..Q start)
    for target_ranks, end_r in CONSEC_PAIR_DEFS:
        need_w = 0
        nat_deltas = []
        for tr in target_ranks:
            ri = tr - 3
            c = nc[ri]
            if c >= 2:
                nat_deltas.extend(_take_slots_for_rank(slots, ri, 2))
            elif c == 1:
                nat_deltas.extend(_take_slots_for_rank(slots, ri, 1))
                need_w += 1
            else:
                need_w += 2
        if need_w <= wilds:
            if need_w > 0:
                nat_deltas.append((WILD_SLOT, need_w))
            moves.append((CardType.CONSECUTIVE_PAIRS, end_r, 6, need_w, tuple(nat_deltas)))

    # E. Consecutive triplets (2 consecutive triplets, 3..K start)
    for target_ranks, end_r in CONSEC_TRIP_DEFS:
        need_w = 0
        nat_deltas = []
        for tr in target_ranks:
            ri = tr - 3
            c = nc[ri]
            if c >= 3:
                nat_deltas.extend(_take_slots_for_rank(slots, ri, 3))
            else:
                if c > 0:
                    nat_deltas.extend(_take_slots_for_rank(slots, ri, c))
                need_w += 3 - c
        if need_w <= wilds:
            if need_w > 0:
                nat_deltas.append((WILD_SLOT, need_w))
            moves.append((CardType.CONSECUTIVE_TRIPLETS, end_r, 6, need_w, tuple(nat_deltas)))

    # F. Triplets (natural >= 3 or 2 + 1 wild)
    triplets: list[tuple[int, int, list[tuple[int, int]]]] = []
    for ri in range(13):
        c = nc[ri]
        r = ri + 3
        if c >= 3:
            dl = _take_slots_for_rank(slots, ri, 3)
            moves.append((CardType.TRIPLET, r, 3, 0, tuple(dl)))
            triplets.append((r, 0, dl))
        elif c == 2 and wilds >= 1:
            dl = _take_slots_for_rank(slots, ri, 2)
            dl.append((WILD_SLOT, 1))
            moves.append((CardType.TRIPLET, r, 3, 1, tuple(dl)))
            triplets.append((r, 1, dl))

    # G. Pairs for Triplet+Pair (non-joker only; natural >= 2 or 1 + 1 wild)
    tp_pairs: list[tuple[int, int, list[tuple[int, int]]]] = []
    for ri in range(13):
        c = nc[ri]
        r = ri + 3
        if c >= 2:
            tp_pairs.append((r, 0, _take_slots_for_rank(slots, ri, 2)))
        elif c == 1 and wilds >= 1:
            dl = _take_slots_for_rank(slots, ri, 1)
            dl.append((WILD_SLOT, 1))
            tp_pairs.append((r, 1, dl))

    for tr, tw, tdl in triplets:
        for pr, pw, pdl in tp_pairs:
            if tr == pr:
                continue
            # Match guandan-trainer rules.py lines 505 & 516:
            # both triplets and pairs use wild_cards[:1], so ID dedup rejects tw==1 and pw==1.
            if tw and pw:
                continue
            if tw + pw > wilds:
                continue
            moves.append((CardType.TRIPLET_PAIR, tr, 5, tw + pw, tuple(tdl + pdl)))

    # H. Standalone pairs (incl. jokers natural only, wild cannot pair with jokers)
    for ri in range(13):
        c = nc[ri]
        r = ri + 3
        if c >= 2:
            moves.append((CardType.PAIR, r, 2, 0, tuple(_take_slots_for_rank(slots, ri, 2))))
        elif c == 1 and wilds >= 1:
            dl = _take_slots_for_rank(slots, ri, 1)
            dl.append((WILD_SLOT, 1))
            moves.append((CardType.PAIR, r, 2, 1, tuple(dl)))
    if js >= 2:
        moves.append((CardType.PAIR, 20, 2, 0, ((SJ_SLOT, 2),)))
    if jb >= 2:
        moves.append((CardType.PAIR, 21, 2, 0, ((BJ_SLOT, 2),)))

    # I. Singles
    for ri in range(13):
        if nc[ri] > 0:
            moves.append((CardType.SINGLE, ri + 3, 1, 0, tuple(_take_slots_for_rank(slots, ri, 1))))
    if js > 0:
        moves.append((CardType.SINGLE, 20, 1, 0, ((SJ_SLOT, 1),)))
    if jb > 0:
        moves.append((CardType.SINGLE, 21, 1, 0, ((BJ_SLOT, 1),)))
    if wilds > 0:
        moves.append((CardType.SINGLE, 15, 1, 1, ((WILD_SLOT, 1),)))

    return moves


def _fast_can_beat(last_type: int, last_rank: int, last_len: int, fm: FastMove) -> bool:
    if last_type == 0:
        return fm[0] != 0
    mt, rk, ln = fm[0], fm[1], fm[2]
    if mt == 0:
        return False
    last_reg_bomb = last_type >= 20 and last_type not in (30, 100)
    new_reg_bomb = mt >= 20 and mt not in (30, 100)
    if mt == 30 and last_reg_bomb:
        return last_len in (4, 5)
    if last_type == 30 and new_reg_bomb:
        return ln >= 6
    wl = type_weight(last_type, last_len)
    wn = type_weight(mt, ln)
    if wn > wl:
        return True
    if wn < wl:
        return False
    if wn == 1 and (last_type != mt or last_len != ln):
        return False
    return rk > last_rank


def _fast_legal_moves(slots: list[int], last_type: int, last_rank: int, last_len: int) -> list[FastMove]:
    all_m = _fast_gen_all_moves(slots)
    if last_type == 0:
        return all_m
    res = [PASS_FAST_MOVE]
    for m in all_m:
        if _fast_can_beat(last_type, last_rank, last_len, m):
            res.append(m)
    return res


def _fast_apply_delta(slots: list[int], deltas: tuple[tuple[int, int], ...]) -> None:
    for slot, cnt in deltas:
        slots[slot] -= cnt


def _fast_undo_delta(slots: list[int], deltas: tuple[tuple[int, int], ...]) -> None:
    for slot, cnt in deltas:
        slots[slot] += cnt


class FastState:
    __slots__ = (
        "hands", "counts", "turn", "last_type", "last_rank", "last_len",
        "last_player", "pass_count", "finished", "mult",
    )

    def __init__(
        self,
        hands: list[list[int]],
        turn: int,
        last_type: int,
        last_rank: int,
        last_len: int,
        last_player: int,
        pass_count: int,
        finished: list[int],
        mult: int = 1,
    ):
        self.hands = hands
        self.counts = [sum(h) for h in hands]
        self.turn = turn
        self.last_type = last_type
        self.last_rank = last_rank
        self.last_len = last_len
        self.last_player = last_player
        self.pass_count = pass_count
        self.finished = list(finished)
        self.mult = mult

    def clone(self) -> "FastState":
        return FastState(
            [list(h) for h in self.hands],
            self.turn,
            self.last_type,
            self.last_rank,
            self.last_len,
            self.last_player,
            self.pass_count,
            self.finished,
            self.mult,
        )

    def is_terminal(self) -> bool:
        nf = len(self.finished)
        if nf >= 3:
            return True
        if nf >= 2 and (self.finished[0] % 2 == self.finished[1] % 2):
            return True
        return False

    def next_active(self, after: int) -> int:
        for step in range(1, 5):
            idx = (after + step) % 4
            if idx not in self.finished:
                return idx
        return after

    def apply(self, fm: FastMove) -> None:
        p = self.turn
        if fm[0] == 0:
            self.pass_count += 1
            active = 4 - len(self.finished)
            last_fin = self.last_player in self.finished
            threshold = active if last_fin else max(1, active - 1)
            if self.pass_count >= threshold:
                winner = self.last_player
                self.last_type = 0
                self.last_rank = 0
                self.last_len = 0
                self.pass_count = 0
                if winner in self.finished:
                    partner = (winner + 2) % 4
                    self.turn = partner if partner not in self.finished else self.next_active(winner)
                else:
                    self.turn = winner
            else:
                self.turn = self.next_active(p)
            return

        mt, rk, ln, _, deltas = fm
        _fast_apply_delta(self.hands[p], deltas)
        self.counts[p] -= ln
        self.last_type = mt
        self.last_rank = rk
        self.last_len = ln
        self.last_player = p
        self.pass_count = 0
        if mt >= 20:
            self.mult = min(2400, self.mult * bomb_multiplier(mt, ln))
        if self.counts[p] == 0 and p not in self.finished:
            self.finished.append(p)
        if not self.is_terminal():
            self.turn = self.next_active(p)

    def utility(self, cand_team: int) -> float:
        order = list(self.finished)
        if len(order) < 4:
            rem = [i for i in range(4) if i not in order]
            rem.sort(key=lambda i: self.counts[i])
            order.extend(rem)
        t0, t1, t2 = order[0] % 2, order[1] % 2, order[2] % 2
        if t0 == t1:
            base = 300
        elif t0 == t2:
            base = 200
        else:
            base = 100
        won = (t0 == cand_team)
        signed_base = base if won else -base
        final = min(2400, base * self.mult)
        signed_final = final if won else -final
        # Primary: win rate (头游), secondary: upgrade margin (双游/一三游), tertiary: multiplier score
        return (1000.0 if won else -1000.0) + 1.5 * signed_base + 0.15 * signed_final


def _fast_hand_cost(slots: list[int]) -> float:
    """Ultra-fast structural estimate for rollout policy (lower = better)."""
    nc, js, jb, wilds = _rank_counts_from_slots(slots)
    turns = 0
    singles = 0
    pairs = 0
    triples = 0
    bombs = 0
    ctrl = 0
    longest = 0
    run = 0
    for ri in range(13):
        c = nc[ri]
        if c > 0:
            turns += 1
            if c == 1:
                singles += 1
            elif c == 2:
                pairs += 1
            elif c == 3:
                triples += 1
            else:
                bombs += 1
            if ri >= 11:  # A, 2
                ctrl += c
            if ri <= 11:
                run += 1
                if run > longest:
                    longest = run
        else:
            run = 0
    if js > 0:
        turns += 1
        ctrl += js
        if js == 1:
            singles += 1
    if jb > 0:
        turns += 1
        ctrl += jb
        if jb == 1:
            singles += 1
    turns -= min(triples, pairs)
    if longest >= 5:
        turns -= 2
    turns = max(0 if (turns == 0 and wilds == 0) else 1, turns - wilds)
    return 7.0 * turns + 1.8 * singles - 0.5 * ctrl - 1.6 * bombs


def _fast_rollout_choose(state: FastState) -> FastMove:
    p = state.turn
    slots = state.hands[p]
    moves = _fast_legal_moves(slots, state.last_type, state.last_rank, state.last_len)
    if len(moves) == 1:
        return moves[0]

    my_cnt = state.counts[p]
    # Finish immediately!
    for m in moves:
        if m[0] != 0 and m[2] == my_cnt:
            return m

    mate = (p + 2) % 4
    opp1 = (p + 1) % 4
    opp2 = (p + 3) % 4
    next_opp = opp1 if opp1 != mate else opp2
    opp_min = min(
        [state.counts[o] for o in (opp1, opp2) if o not in state.finished and state.counts[o] > 0],
        default=99,
    )
    next_oc = state.counts[next_opp] if next_opp not in state.finished else 99
    is_leader = (state.last_type == 0)
    last_is_mate = (state.last_player == mate)
    mate_fin = mate in state.finished

    if is_leader:
        # Pick best structural lead, avoiding bombs early
        best_m = moves[0]
        best_sc = -1e18
        mate_c = state.counts[mate] if not mate_fin else 0
        for m in moves:
            mt, rk, ln, wu, deltas = m
            is_b = mt >= 20
            if is_b:
                sc = -100.0 - type_weight(mt, ln) * 0.5
            else:
                _fast_apply_delta(slots, deltas)
                rem_cost = _fast_hand_cost(slots)
                _fast_undo_delta(slots, deltas)
                sc = -rem_cost + 1.4 * ln - 4.0 * wu
                if mt >= 4:
                    sc += 3.5
                if mt == CardType.STRAIGHT and rk in (5, 6):
                    sc -= 5.0
                if rk <= 10:
                    sc += (11 - rk) * 0.5
                elif rk >= 15:
                    sc -= 4.5
                # Feed mate
                if not mate_fin and 0 < mate_c <= 5 and ln == mate_c and rk <= 12 and next_oc != mate_c:
                    sc += 12.0
                # Block low next_opp
                if next_oc == 1 and mt == 1:
                    sc += rk * 0.8
                elif next_oc <= 5 and ln == next_oc and rk <= 12:
                    sc -= 8.0
            if sc > best_sc:
                best_sc = sc
                best_m = m
        return best_m

    # Following
    # Evaluate PASS threshold
    if last_is_mate:
        if mate_fin:
            pass_sc = 14.0 if (state.last_rank >= 14 or state.last_type >= 20 or next_oc > 4) else -4.0
        elif next_oc <= 3 and state.last_rank <= 13 and next_oc == state.last_len:
            pass_sc = -18.0
        elif state.last_rank >= 13 or state.last_type >= 20 or opp_min > 5:
            pass_sc = 14.0
        else:
            pass_sc = 5.0
    else:
        pass_sc = -2.0
        if opp_min <= 2:
            pass_sc -= 20.0
        elif opp_min <= 4:
            pass_sc -= 12.0
        elif opp_min <= 6:
            pass_sc -= 6.0
        if state.last_type >= 20 and opp_min >= 8:
            pass_sc += 8.0

    best_m = PASS_FAST_MOVE
    best_sc = pass_sc
    base_cost = _fast_hand_cost(slots)
    has_non_bomb = any(m[0] != 0 and m[0] < 20 for m in moves)

    for m in moves:
        mt, rk, ln, wu, deltas = m
        if mt == 0:
            continue
        is_b = mt >= 20
        _fast_apply_delta(slots, deltas)
        rem_cost = _fast_hand_cost(slots)
        _fast_undo_delta(slots, deltas)
        sc = (base_cost - rem_cost) * 1.1 + 1.0 * ln - 2.5 * wu

        if last_is_mate:
            if next_oc <= 3 and state.last_rank <= 13 and not is_b:
                sc += 0.5 * rk
            else:
                sc -= 20.0 if is_b else 6.0
        else:
            if next_oc <= 5 and state.last_len == next_oc and state.last_rank <= 13:
                if not is_b:
                    sc += 11.0 + 0.45 * rk
                elif not has_non_bomb:
                    sc += 9.0
            elif opp_min <= 4:
                sc += 9.0 if is_b else (6.0 + 0.2 * rk)
            if is_b:
                sc -= 8.0 + 0.05 * type_weight(mt, ln) if opp_min >= 9 else 3.0
                if mate_fin and state.finished[0] == mate and bomb_multiplier(mt, ln) > 1:
                    sc += 6.0
            if not is_b:
                sc -= max(0, rk - 13) * 0.45
                if opp_min >= 10:
                    if mt == 1 and state.last_rank <= 10 and rk >= 15:
                        sc -= 4.5 if rk == 15 else 7.5
                    elif mt == 2 and state.last_rank <= 9 and rk >= 15:
                        sc -= 4.5 if rk == 15 else 8.0
        if sc > best_sc:
            best_sc = sc
            best_m = m
    return best_m


def _fast_move_from_dict(slots: list[int], move: dict) -> Optional[FastMove]:
    mt = int(move.get("type") or 0)
    if mt == 0:
        return PASS_FAST_MOVE
    cids = [str(c) for c in (move.get("card_ids") or [])]
    dc: Counter[int] = Counter()
    for cid in cids:
        sl = card_to_slot(cid)
        if sl < 0 or slots[sl] <= dc[sl]:
            return None
        dc[sl] += 1
    wu = dc.get(WILD_SLOT, 0)
    return (mt, int(move.get("rank") or 0), len(cids), wu, tuple(sorted(dc.items())))


def _solve_1v1(
    role: str,
    valid_moves: list[dict],
    last_move: Optional[dict],
    tracker: GameTracker,
    node_cap: int = 4000,
) -> Optional[int]:
    """Exact alpha-beta solver for 1v1 endgame (zero hidden information!)."""
    if len(tracker.finished) != 2 or not tracker.exact_unseen_ok:
        return None
    if tracker.total_remaining > 24:
        return None
    opp = next((p for p in PLAYERS if p != role and p not in tracker.finished_set), None)
    if opp is None:
        return None

    my_slots = _slots_from_ids(tracker.hand_ids)
    opp_slots = list(tracker.unseen_slots)
    if sum(my_slots) == 0 or sum(opp_slots) == 0:
        return None

    my_idx = PLAYER_IDX[role]
    opp_idx = PLAYER_IDX[opp]
    hands = [[0] * NUM_SLOTS for _ in range(4)]
    hands[my_idx] = my_slots
    hands[opp_idx] = opp_slots

    if last_move and int(last_move.get("type") or 0) != 0:
        lt = int(last_move.get("type") or 0)
        lr = int(last_move.get("rank") or 0)
        ll = move_len(last_move)
        lp = PLAYER_IDX.get(str(last_move.get("player") or ""), opp_idx)
    else:
        lt, lr, ll, lp = 0, 0, 0, -1

    # Map root valid moves to FastMove
    root_pairs: list[tuple[int, FastMove]] = []
    seen_sig: set[tuple] = set()
    for m in valid_moves:
        fm = _fast_move_from_dict(my_slots, m)
        if fm is None:
            continue
        sig = (fm[0], fm[1], fm[2], fm[3], fm[4])
        if sig in seen_sig:
            continue
        seen_sig.add(sig)
        root_pairs.append((int(m["id"]), fm))

    if len(root_pairs) <= 1:
        return root_pairs[0][0] if root_pairs else None

    # Sort root moves: finishing first, then multi-card high leverage, non-bombs before bombs
    root_pairs.sort(key=lambda pair: (
        0 if (pair[1][0] != 0 and pair[1][2] == sum(my_slots)) else 1,
        1 if pair[1][0] >= 20 else 0,
        0 if pair[1][0] == 0 else -pair[1][2],
        pair[1][1],
    ))

    tt: dict[tuple, int] = {}
    nodes = 0
    aborted = False

    def negamax(
        cur_p: int,
        cur_lt: int,
        cur_lr: int,
        cur_ll: int,
        cur_lp: int,
        alpha: int,
        beta: int,
        depth: int,
    ) -> int:
        nonlocal nodes, aborted
        nodes += 1
        if nodes > node_cap:
            aborted = True
            return 0
        other_p = opp_idx if cur_p == my_idx else my_idx
        c_cur = sum(hands[cur_p])
        c_oth = sum(hands[other_p])
        if c_cur == 0:
            return 100 + depth
        if c_oth == 0:
            return -100 - depth
        if depth <= 0:
            return 0

        # Compact TT key
        key = (
            cur_p,
            tuple(hands[my_idx]),
            tuple(hands[opp_idx]),
            cur_lt,
            cur_lr,
            cur_ll,
            cur_lp,
        )
        if key in tt:
            return tt[key]

        moves = _fast_legal_moves(hands[cur_p], cur_lt, cur_lr, cur_ll)
        # Immediate win!
        for fm in moves:
            if fm[0] != 0 and fm[2] == c_cur:
                tt[key] = 100 + depth
                return 100 + depth

        # Move ordering: multi-card non-bombs, high singles, PASS last-ish or middle, bombs last
        moves.sort(key=lambda fm: (
            1 if fm[0] >= 20 else 0,
            2 if fm[0] == 0 else 0,
            -fm[2],
            -fm[1] if cur_lt != 0 else fm[1],
        ))
        # Deduplicate equivalent (type, rank, len, wilds) in 1v1 search for branching speed
        filtered: list[FastMove] = []
        seen_t: set[tuple[int, int, int, int]] = set()
        for fm in moves:
            tk = (fm[0], fm[1], fm[2], fm[3])
            if tk not in seen_t:
                seen_t.add(tk)
                filtered.append(fm)

        best_val = -1000
        for fm in filtered:
            if fm[0] == 0:
                # In 1v1, 1 pass immediately ends the round and gives lead to other_p!
                val = -negamax(other_p, 0, 0, 0, -1, -beta, -alpha, depth - 1)
            else:
                _fast_apply_delta(hands[cur_p], fm[4])
                val = -negamax(other_p, fm[0], fm[1], fm[2], cur_p, -beta, -alpha, depth - 1)
                _fast_undo_delta(hands[cur_p], fm[4])
            if aborted:
                return 0
            if val > best_val:
                best_val = val
            if val > alpha:
                alpha = val
            if alpha >= beta:
                break

        tt[key] = best_val
        return best_val

    best_mid = root_pairs[0][0]
    best_score = -1000
    my_cnt = sum(my_slots)
    for mid, fm in root_pairs:
        if fm[0] != 0 and fm[2] == my_cnt:
            return mid
        if fm[0] == 0:
            val = -negamax(opp_idx, 0, 0, 0, -1, -1000, 1000, 32)
        else:
            _fast_apply_delta(hands[my_idx], fm[4])
            val = -negamax(opp_idx, fm[0], fm[1], fm[2], my_idx, -1000, 1000, 32)
            _fast_undo_delta(hands[my_idx], fm[4])
        if aborted:
            return None
        if val > best_score:
            best_score = val
            best_mid = mid
            if best_score > 50:
                # Proven forced win!
                return best_mid
    return best_mid if best_score != 0 else None


def _sample_worlds(
    tracker: GameTracker,
    samples: int,
    seed_str: str,
) -> list[tuple[list[list[int]], float]]:
    """Sample belief-weighted determinized worlds consistent with card counting."""
    if not tracker.exact_unseen_ok:
        return []
    others = [p for p in PLAYERS if p != tracker.role and p not in tracker.finished_set and tracker.remaining.get(p, 0) > 0]
    pool_slots: list[int] = []
    for sl, cnt in enumerate(tracker.unseen_slots):
        if cnt > 0:
            pool_slots.extend([sl] * cnt)
    need = {p: tracker.remaining.get(p, 0) for p in others}
    if sum(need.values()) != len(pool_slots):
        return []

    digest = int(hashlib.blake2b(seed_str.encode("utf-8"), digest_size=8).hexdigest(), 16)
    rng = random.Random(digest)
    my_idx = PLAYER_IDX[tracker.role]
    my_slots = _slots_from_ids(tracker.hand_ids)

    worlds: list[tuple[list[list[int]], float]] = []
    # Collect simple negative constraints from passed_on events (for soft belief weighting)
    pass_constraints: list[tuple[int, int, int, int, bool]] = []
    for p in others:
        pi = PLAYER_IDX[p]
        for ev in tracker.passed_on.get(p, [])[-6:]:
            if ev.mtype in (CardType.SINGLE, CardType.PAIR) and ev.rank <= 15 and not ev.against_teammate:
                pass_constraints.append((pi, ev.mtype, ev.rank, ev.length, ev.opp_low))

    for _ in range(samples):
        rng.shuffle(pool_slots)
        hands = [[0] * NUM_SLOTS for _ in range(4)]
        hands[my_idx] = list(my_slots)
        offset = 0
        for p in others:
            n = need[p]
            pi = PLAYER_IDX[p]
            h = hands[pi]
            for sl in pool_slots[offset:offset + n]:
                h[sl] += 1
            offset += n

        # Soft belief weighting: downweight worlds that contradict strong urgent passes
        weight = 1.0
        for pi, mt, rk, _ln, opp_low in pass_constraints:
            h = hands[pi]
            if mt == CardType.SINGLE:
                # If player urgently passed a single when opp was low, unlikely to hold big jokers/2s
                # (they might still hold them if originally paired/bombed, so keep soft weight!)
                if opp_low and h[BJ_SLOT] > 0 and rk <= 15:
                    weight *= 0.65
                if opp_low and h[SJ_SLOT] > 0 and rk <= 14:
                    weight *= 0.72
            elif mt == CardType.PAIR and opp_low:
                if h[BJ_SLOT] == 2 and rk <= 20:
                    weight *= 0.6
                if h[SJ_SLOT] == 2 and rk <= 15:
                    weight *= 0.65

        worlds.append((hands, weight))
    return worlds


def _pimc_search(
    role: str,
    ranked_candidates: list[tuple[float, dict]],
    last_move: Optional[dict],
    tracker: GameTracker,
    *,
    num_samples: int = 16,
    max_roots: int = 5,
    time_budget_ms: float = 45.0,
) -> Optional[int]:
    """Belief-weighted PIMC with Common Random Numbers & 2-stage Sequential Halving."""
    if not tracker.exact_unseen_ok or len(ranked_candidates) < 2:
        return None
    start_t = time.perf_counter()

    my_idx = PLAYER_IDX[role]
    my_slots = _slots_from_ids(tracker.hand_ids)
    cand_team = team_id(role)

    # Select diverse top roots: top tactical picks + ensure PASS (if present) + best non-bomb + cheapest bomb
    selected: list[dict] = []
    seen_ids: set[int] = set()

    def add_root(m: Optional[dict]) -> None:
        if m is None or len(selected) >= max_roots:
            return
        mid = int(m["id"])
        if mid not in seen_ids:
            seen_ids.add(mid)
            selected.append(m)

    for _, m in ranked_candidates[:3]:
        add_root(m)
    # Ensure PASS is evaluated if ranked reasonably close
    pass_entry = next(((sc, m) for sc, m in ranked_candidates if int(m.get("type") or 0) == 0), None)
    if pass_entry is not None and ranked_candidates[0][0] - pass_entry[0] <= 24.0:
        add_root(pass_entry[1])
    # Ensure top non-bomb and cheapest bomb (if opponent <= 10) are evaluated
    nb_entry = next((m for _, m in ranked_candidates if 0 < int(m.get("type") or 0) < 20), None)
    add_root(nb_entry)
    if tracker.min_opp_cards <= 10:
        bombs = [m for _, m in ranked_candidates if int(m.get("type") or 0) >= 20]
        if bombs:
            bombs.sort(key=lambda m: (type_weight(int(m["type"]), move_len(m)), int(m.get("rank") or 0)))
            add_root(bombs[0])
    for _, m in ranked_candidates:
        if len(selected) >= max_roots:
            break
        add_root(m)

    if len(selected) < 2:
        return None

    root_fms: list[tuple[int, FastMove]] = []
    for m in selected:
        fm = _fast_move_from_dict(my_slots, m)
        if fm is not None:
            root_fms.append((int(m["id"]), fm))
    if len(root_fms) < 2:
        return None

    seed_str = f"{role}|{len(tracker.history)}|{','.join(sorted(tracker.hand_ids))}|{tracker.remaining_signature()}"
    worlds = _sample_worlds(tracker, num_samples, seed_str)
    if not worlds:
        return None

    if last_move and int(last_move.get("type") or 0) != 0:
        lt = int(last_move.get("type") or 0)
        lr = int(last_move.get("rank") or 0)
        ll = move_len(last_move)
        lp = PLAYER_IDX.get(str(last_move.get("player") or ""), (my_idx + 3) % 4)
    else:
        lt, lr, ll, lp = 0, 0, 0, -1

    fin_idxs = [PLAYER_IDX[p] for p in tracker.finished if p in PLAYER_IDX]
    totals: dict[int, float] = {mid: 0.0 for mid, _ in root_fms}
    weights_sum: dict[int, float] = {mid: 0.0 for mid, _ in root_fms}

    # Two-stage Sequential Halving with paired CRN differences against tactical_mid
    tactical_mid = int(ranked_candidates[0][1]["id"])
    half = max(6, len(worlds) // 2)
    active = list(root_fms)
    budget_s = time_budget_ms / 1000.0
    deadline = start_t + budget_s
    worlds_done = 0
    world_vals: list[tuple[float, dict[int, float]]] = []

    for wi, (hands, wt) in enumerate(worlds):
        if wi == half and len(active) > 3:
            ranked_act = sorted(
                active,
                key=lambda pair: totals[pair[0]] / max(1e-9, weights_sum[pair[0]]),
                reverse=True,
            )
            keep = ranked_act[:3]
            if tactical_mid not in {mid for mid, _ in keep}:
                tac_pair = next((pair for pair in active if pair[0] == tactical_mid), None)
                if tac_pair is not None:
                    keep = keep[:2] + [tac_pair]
            active = keep
        if wi >= 8 and time.perf_counter() >= deadline:
            break

        per_world: dict[int, float] = {}
        for mid, fm in active:
            st = FastState(
                [list(h) for h in hands],
                my_idx,
                lt,
                lr,
                ll,
                lp,
                len(tracker.current_round_passed),
                fin_idxs,
                tracker.mult_so_far,
            )
            st.apply(fm)
            steps = 0
            while not st.is_terminal() and steps < 120:
                rm = _fast_rollout_choose(st)
                st.apply(rm)
                steps += 1
            val = st.utility(cand_team)
            per_world[mid] = val
            totals[mid] += val * wt
            weights_sum[mid] += wt
        world_vals.append((wt, per_world))
        worlds_done += 1

    if worlds_done < 8:
        return None

    # Compare surviving candidates against tactical_mid using paired CRN stats
    best_mid, best_avg = max(
        ((mid, totals[mid] / max(1e-9, weights_sum[mid])) for mid, _ in active),
        key=lambda x: x[1],
    )
    if best_mid == tactical_mid or tactical_mid not in weights_sum or weights_sum[tactical_mid] <= 0:
        return tactical_mid

    diffs: list[float] = []
    for _wt, pw in world_vals:
        if best_mid in pw and tactical_mid in pw:
            diffs.append(pw[best_mid] - pw[tactical_mid])
    if len(diffs) < 8:
        return tactical_mid
    n = len(diffs)
    mean_d = sum(diffs) / n
    var_d = sum((d - mean_d) ** 2 for d in diffs) / max(1, n - 1)
    stderr_d = (var_d / n) ** 0.5
    # Require both practical margin AND statistical confidence over CRN noise
    min_mean = 180.0 if n >= 16 else 240.0
    if mean_d >= min_mean and mean_d >= 1.35 * stderr_d:
        return best_mid
    return tactical_mid


# =============================================================================
# Section 6: Native C++17 Engine Loader, Public API & 4 Integration Modes
# =============================================================================

_HERE = Path(__file__).resolve().parent
_NATIVE_PARAM_COUNT = 752
_NATIVE_LINEAR_PARAMS = 240
_NATIVE_SEARCH_CFG_LEN = 12
_NATIVE_PTR = ct.POINTER(ct.c_int)
_NATIVE_FLOAT_PTR = ct.POINTER(ct.c_float)
_NATIVE_WEIGHTS_ARR = ct.c_float * _NATIVE_PARAM_COUNT
_NATIVE_CFG_ARR = ct.c_float * _NATIVE_SEARCH_CFG_LEN
_NATIVE_LEVEL = {"fast": 0, "strong": 1, "max": 2}

# Exact C++ slot table (0..53, 2 copies each = 108 cards):
#   0..47: 3..A (slot = r * 4 + s; s: H=0,D=1,C=2,S=3)
#   48: H2 wildcard, 49..51: D2,C2,S2, 52: Small Joker, 53: Big Joker
_NATIVE_ALL_IDS: dict[str, int] = {}
for _ri, _rv in enumerate(ALL_RANKS):
    if _ri < 13:
        for _si, _sv in enumerate(SUITS):
            _slot = _ri * 4 + _si
            for _d in (0, 1):
                _NATIVE_ALL_IDS[f"{_sv}{_rv}-{_d}"] = _slot
    else:
        _slot = 52 if _rv == 20 else 53
        for _d in (0, 1):
            _NATIVE_ALL_IDS[f"J{_rv}-{_d}"] = _slot

# Self-play trained weights (v4_g045 champion: all-13-level dynamic + mixed-partner ES + Adam + HoF League).
# Cumulative ~9.7M pure self-play games; beat v4_g050 in 1200g strong H2H (51.25%, sc=+7.8, base=+5.8) and v3_g050 across all13/lvl2/mix.
# 752 params: [0..23] partitioner, [24..175] v3 core, [176..239] v4 dynamic/pass/race/partner linear, [240..751] optional MLP (zeroed after Gate 3).
BASE_WEIGHTS: tuple[float, ...] = (0.0,) * _NATIVE_PARAM_COUNT
_V4_LINEAR_WEIGHTS: tuple[float, ...] = (
    -0.1698,  0.1905, -0.3519, -0.2406,  0.1086, -0.0419,  0.4449, -0.5881,
    -1.3741, -0.1925, -0.4333, -0.5031, -0.2902, -0.1985,  0.6693,  0.2542,
     0.2090, -0.4817,  0.9047, -0.4004,  0.1831, -0.4593, -0.2301,  0.1593,
     0.2511,  0.2017,  0.2544, -0.5773,  0.0602,  0.0997,  0.3389, -0.7666,
    -0.2503, -0.3322,  0.7378, -0.4099, -0.3265, -0.0963,  0.5187,  0.3482,
    -0.3572,  0.2036,  0.6315, -0.0642,  0.0486, -0.1870,  0.5617,  0.0284,
     0.7146, -0.1094,  0.5689,  0.1973, -0.4289, -0.4785,  0.1253,  0.6827,
     0.2214,  0.0423, -0.2980, -0.3179,  0.4429, -0.0792, -0.5325,  1.0764,
     0.0483, -0.3021, -0.0985,  0.2774,  0.3639,  0.3422, -0.1505, -0.0660,
    -0.5787, -0.3308,  0.1326,  0.1963,  0.0955, -0.2906,  0.3027, -0.3810,
     0.5101,  0.1948, -0.2635, -0.2966, -0.5910,  0.1459, -0.4817,  0.3495,
    -0.6430, -0.5964,  0.5082, -0.0020,  0.8077, -0.0647,  0.9275,  0.3865,
    -0.5398,  0.2940, -0.5361, -0.2942,  0.3681, -0.0204, -0.6196,  0.3602,
    -0.3514, -0.6344, -0.5020, -0.1255, -0.0441,  0.3515,  0.1402,  0.0233,
     0.1040,  0.2801,  0.4314, -0.8685, -0.0975,  0.3551, -0.2536,  0.6080,
     0.1506,  0.0254,  0.1355,  0.1007,  0.2624,  0.1895, -0.2636,  0.1942,
     0.2338, -0.2190, -0.0785, -0.1104, -0.1545, -0.2148, -0.0159,  0.1208,
    -0.0311, -0.4171, -0.0105,  0.0362,  0.2981,  0.4868,  0.4028,  0.3399,
     0.1492, -0.2492,  0.2847, -0.2042, -0.2837, -0.2460, -0.2673,  0.2889,
     0.3121, -0.1423,  0.1168, -0.1182, -0.0301, -0.1598,  0.0982, -0.1800,
     0.7521,  0.4800, -0.1632,  0.0144,  0.2020,  0.3129,  0.1851, -0.0340,
    -0.4307,  0.1406,  0.1706, -0.1500,  0.1491,  0.1258, -0.1285,  0.1265,
     0.0607, -0.0534,  0.1551, -0.0214, -0.0203,  0.0353, -0.1016, -0.3089,
     0.0018, -0.1435,  0.1515, -0.1482,  0.0171, -0.1725,  0.0205, -0.0123,
     0.1236,  0.0430, -0.3735, -0.0227, -0.0205,  0.3237,  0.3788, -0.2761,
     0.0654, -0.0345, -0.0392,  0.0315, -0.0542,  0.1354, -0.1193,  0.0157,
    -0.0498,  0.0640, -0.2977,  0.0357,  0.0275,  0.1816,  0.1606, -0.3289,
    -0.1139,  0.0222, -0.1190, -0.1365, -0.0844,  0.3513,  0.0986, -0.0925,
     0.3517, -0.0549,  0.0764, -0.0314, -0.0703, -0.0993,  0.0222, -0.2006,
     0.0577, -0.0742,  0.0022, -0.2022, -0.1187,  0.2334,  0.2372, -0.0791,
)
TRAINED_WEIGHTS: tuple[float, ...] = _V4_LINEAR_WEIGHTS + (0.0,) * (_NATIVE_PARAM_COUNT - len(_V4_LINEAR_WEIGHTS))
SEARCH_CFG: Optional[tuple[float, ...]] = None  # Default C++ v4 Stage-1/Stage-2 search config


def _load_native_lib():
    if os.environ.get("GUANDAN_PURE") == "1":
        return None
    suffix = ".dll" if sys.platform == "win32" else (".dylib" if sys.platform == "darwin" else ".so")
    path = _HERE / f"guandan_engine{suffix}"
    if not path.is_file():
        return None
    try:
        lib = ct.CDLL(str(path))
        if lib.gd_version() != 4 or lib.gd_param_count() != _NATIVE_PARAM_COUNT:
            return None
        lib.gd_generate.argtypes = [_NATIVE_PTR, ct.c_int, ct.c_int, ct.c_int, ct.c_int, _NATIVE_PTR]
        lib.gd_generate.restype = ct.c_int
        lib.gd_pick.argtypes = [
            _NATIVE_PTR, _NATIVE_PTR, ct.c_int, _NATIVE_PTR,
            _NATIVE_PTR, _NATIVE_PTR, ct.c_uint64, ct.c_int,
            _NATIVE_FLOAT_PTR, _NATIVE_FLOAT_PTR, _NATIVE_FLOAT_PTR,
        ]
        lib.gd_pick.restype = ct.c_int
        lib.gd_eval_batch.argtypes = [
            _NATIVE_FLOAT_PTR, _NATIVE_FLOAT_PTR, ct.c_int, ct.c_uint64,
            ct.c_int, ct.c_int, _NATIVE_FLOAT_PTR, _NATIVE_FLOAT_PTR,
            ct.POINTER(ct.c_double),
        ]
        lib.gd_eval_batch.restype = ct.c_double
        lib.gd_eval_batch_ex.argtypes = [
            _NATIVE_FLOAT_PTR, _NATIVE_FLOAT_PTR, _NATIVE_FLOAT_PTR, _NATIVE_FLOAT_PTR,
            ct.c_int, ct.c_uint64, ct.c_int, ct.c_int, ct.c_int,
            _NATIVE_FLOAT_PTR, _NATIVE_FLOAT_PTR, ct.POINTER(ct.c_double),
        ]
        lib.gd_eval_batch_ex.restype = ct.c_double
        lib.gd_collect_distill.argtypes = [
            _NATIVE_FLOAT_PTR, _NATIVE_FLOAT_PTR, ct.c_int, ct.c_uint64,
            ct.c_int, ct.c_int, ct.c_int, ct.c_int, ct.c_char_p,
        ]
        lib.gd_collect_distill.restype = ct.c_int
        lib.gd_train_mlp.argtypes = [
            ct.c_char_p, _NATIVE_FLOAT_PTR, _NATIVE_FLOAT_PTR,
            ct.c_int, ct.c_float, ct.c_float, ct.c_uint64, _NATIVE_FLOAT_PTR,
        ]
        lib.gd_train_mlp.restype = ct.c_int
        return lib
    except (OSError, AttributeError):
        return None


NATIVE_LIB = _load_native_lib()


def backend_name() -> str:
    return "C++ search" if NATIVE_LIB is not None else "Python"


def load_weights(source: Optional[str] = None) -> tuple[float, ...]:
    if source is None or source == "trained":
        return TRAINED_WEIGHTS
    if source == "base":
        return BASE_WEIGHTS
    data = json.loads(Path(source).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data["weights"]
    vec = tuple(float(x) for x in data)
    if len(vec) in (120, 176, 240):
        vec = vec + (0.0,) * (_NATIVE_PARAM_COUNT - len(vec))
    if len(vec) != _NATIVE_PARAM_COUNT or not all(math.isfinite(x) and abs(x) <= 3.0 for x in vec):
        raise ValueError(f"Expected {_NATIVE_PARAM_COUNT} (or legacy 120/176/240) finite weights in [-3, 3]")
    return vec


def _native_rank_idx(move: dict, level_rank: int = 15) -> int:
    mt = int(move.get("type") or 0)
    if mt == 0:
        return 0
    if mt == 100:
        return 15
    rk = int(move.get("rank") or 0)
    if mt in (5, 6, 7, 30):
        return max(0, min(11, rk - 3))
    return pow_idx_from_power_rank(rk, level_rank)


def _native_card_ids(move: dict) -> list[str]:
    raw = move.get("card_ids") or move.get("cards") or ()
    return [str(getattr(c, "id", c)) for c in raw]


def _native_evidence(
    history: list[dict],
    rel_idx: dict[str, int],
    rel_size: list[int],
    level_rank: int = 15,
) -> tuple[set[str], list[int], list[int], int, int]:
    played: set[str] = set()
    pen = [0] * 128
    extra_pen = [0] * 8  # 4 seats * [bomb_absence_pen, low_pair_absence_pen]
    passes = 0
    scale = 1
    last_mv: Optional[dict] = None
    last_player: Optional[str] = None
    left = [27, 27, 27, 27]

    for entry in history:
        if not isinstance(entry, dict):
            continue
        act = (entry.get("action") or "").upper()
        if act == "ROUND_END":
            passes = 0
            last_mv = None
            last_player = None
            continue
        pl = entry.get("player")
        if pl not in rel_idx:
            continue
        p = rel_idx[pl]
        if act == "PLAY":
            cids = _native_card_ids(entry)
            played.update(cids)
            was_lead = (last_mv is None)
            mv = classify_cards(cids, str(entry.get("desc") or ""), level_rank=level_rank)
            # Leading a bare triplet with >= 5 cards left softly hints absence of low pairs
            if was_lead and mv["type"] == CardType.TRIPLET and left[p] >= 5 and p > 0:
                extra_pen[2 * p + 1] = min(140, extra_pen[2 * p + 1] + 35)
            left[p] -= len(cids)
            if mv["type"] >= 20:
                scale = min(32, scale * bomb_multiplier(mv["type"], mv["length"]))
            last_mv = mv
            last_player = pl
            passes = 0
        elif act == "PASS":
            passes += 1
            if last_mv is None or last_player is None or p == 0 or rel_size[p] <= 0:
                continue
            other = rel_idx[last_player]
            if (p ^ other) % 2 == 0:
                continue
            owner_left = left[other]
            # Urgent-pass bomb-absence evidence
            bomb_pen = 85 if owner_left <= 3 else (50 if owner_left <= 5 else 0)
            if bomb_pen > 0:
                extra_pen[2 * p] = min(220, extra_pen[2 * p] + bomb_pen)
            mt = last_mv["type"]
            if mt not in (1, 2):
                continue
            r_idx = _native_rank_idx(last_mv, level_rank=level_rank)
            sev = 98 if owner_left <= 3 else (45 if owner_left <= 7 else 17)
            for j in range(r_idx + 1, 16):
                if j == 15 and (mt == 2 or r_idx >= 12):
                    continue
                ix = 32 * p + 16 * (mt - 1) + j
                pen[ix] = min(245, pen[ix] + int(sev * (0.6 if j >= 12 else 1.0)))

    return (played, pen, extra_pen, min(3, passes), min(32, scale))


def _native_choose_move(
    role: str,
    valid_moves: list[dict],
    last_move: Optional[dict],
    remaining_counts: dict,
    hand: list[str],
    history: list[dict],
    finished_players: list[str],
    strength: str,
    policy: tuple[float, ...],
    search_cfg: Optional[tuple[float, ...]],
    level_rank: int = 15,
) -> int:
    offset = PLAYER_IDX[role]
    rel_idx = {p: (i - offset) % 4 for i, p in enumerate(PLAYERS)}
    rel_size = [int(remaining_counts.get(PLAYERS[(i + offset) % 4], 27)) for i in range(4)]
    rel_size[0] = len(hand)
    if not hand or len(hand) > 27 or not any(rel_size[1:]):
        raise ValueError("Invalid remaining counts")

    lf = level_face_from_rank(level_rank)
    played, pen, extra_pen, passes, scale = _native_evidence(history, rel_idx, rel_size, level_rank=level_rank)
    pool = [slot for cid, slot in _NATIVE_ALL_IDS.items() if cid not in played and cid not in hand]
    done = [rel_idx[p] for p in finished_players]
    top = last_move or {}
    if top and "type" not in top:
        top = classify_cards(_native_card_ids(top), str(top.get("desc") or ""), level_rank=level_rank)
        top["player"] = last_move.get("player")
    owner = rel_idx[top["player"]] if top and top.get("player") in rel_idx else -1

    complete = (
        len(pool) == sum(rel_size[1:])
        and not played.intersection(hand)
        and played.issubset(_NATIVE_ALL_IDS)
        and len(set(hand)) == len(hand)
        and len(done) == rel_size.count(0)
        and len(done) <= 2
        and all(rel_size[i] == 0 for i in done)
        and len(done) == len(set(done))
        and (len(done) < 2 or ((done[0] ^ done[1]) & 1) == 1)
    )
    level = _NATIVE_LEVEL[strength] if complete else 0
    if not complete:
        # Sentinel -1 tells C++ gd_pick history is incomplete -> use conservative full-deck counts!
        pool = [-1] * sum(rel_size[1:])

    gone = (done + [-1, -1])[:2]
    info = (
        rel_size
        + [
            int(top.get("type") or 0),
            _native_rank_idx(top, level_rank=level_rank) if top else 0,
            len(_native_card_ids(top)) if top else 0,
            owner,
            passes if top else 0,
        ]
        + gone
        + [scale, lf]
    )

    pos = {cid: (1 << i) for i, cid in enumerate(hand)}
    move_args: list[int] = []
    for m in valid_moves:
        cids = _native_card_ids(m)
        bits = 0
        for cid in cids:
            bits |= pos[cid]
        move_args.extend((bits, int(m.get("type") or 0), _native_rank_idx(m, level_rank=level_rank)))

    cards = [_NATIVE_ALL_IDS[cid] for cid in hand] + pool
    seed_bytes = (
        bytes(x & 0xFF for x in cards)
        + bytes(x & 0xFF for x in info)
        + bytes(x & 0xFF for x in pen)
        + bytes(x & 0xFF for x in extra_pen)
    )
    seed = int.from_bytes(hashlib.blake2b(seed_bytes, digest_size=8).digest(), "little")

    c_cards = (ct.c_int * len(cards))(*cards)
    c_moves = (ct.c_int * len(move_args))(*move_args)
    c_info = (ct.c_int * len(info))(*info)
    c_pen = (ct.c_int * len(pen))(*pen)
    c_extra = (ct.c_int * len(extra_pen))(*extra_pen)
    c_w = _NATIVE_WEIGHTS_ARR(*policy)
    c_cfg = _NATIVE_CFG_ARR(*search_cfg) if search_cfg is not None else None
    diag = (ct.c_float * (3 * len(valid_moves)))()

    ix = NATIVE_LIB.gd_pick(
        c_cards, c_moves, len(valid_moves), c_info, c_pen, c_extra,
        seed, level, c_w, c_cfg, diag,
    )
    if ix < 0 or ix >= len(valid_moves):
        raise ValueError(f"Native gd_pick returned invalid index {ix}")
    return int(valid_moves[ix]["id"])


_STRENGTH_PRESETS: dict[str, dict[str, Any]] = {
    "fast": {"pimc": False, "ab_nodes": 0, "samples": 0, "roots": 0, "budget_ms": 0.0},
    "strong": {"pimc": True, "ab_nodes": 6000, "samples": 24, "roots": 5, "budget_ms": 38.0},
    "max": {"pimc": True, "ab_nodes": 18000, "samples": 48, "roots": 7, "budget_ms": 150.0},
}
# Compatibility hook for upstream guandan-trainer/backend/local_strategy_v3.py
_TUNE: dict[str, float] = {}


def _reconstruct_hand_from_moves(valid_moves: list[dict]) -> list[str]:
    """Best-effort fallback if caller omitted hand_cards (extract singles from valid_moves)."""
    seen: list[str] = []
    s: set[str] = set()
    for m in valid_moves:
        for cid in (m.get("card_ids") or []):
            cid_s = str(cid)
            if cid_s not in s:
                s.add(cid_s)
                seen.append(cid_s)
    return seen


def choose_move(
    role: str,
    valid_moves: list[dict],
    last_move: Optional[dict] = None,
    remaining_counts: Optional[dict] = None,
    hand_cards: Optional[list[str]] = None,
    history: Optional[list[dict]] = None,
    finished_players: Optional[list[str]] = None,
    *,
    strength: str = "strong",
    policy: Optional[tuple[float, ...]] = None,
    search_cfg: Optional[tuple[float, ...]] = None,
    level_rank: Optional[int] = None,
) -> int:
    """Choose the best legal move ID from valid_moves.

    Automatically detects dynamic level_rank (2→A) when omitted, and uses the
    C++17 bitmask search engine (guandan_engine.dll/.so) when present.
    """
    if not valid_moves:
        return 0
    if len(valid_moves) == 1:
        return int(valid_moves[0]["id"])

    eff_strength = strength if strength in _STRENGTH_PRESETS else "strong"
    eff_hand = [str(getattr(c, "id", c)) for c in (hand_cards or [])]
    if not eff_hand:
        eff_hand = _reconstruct_hand_from_moves(valid_moves)
    eff_level = (
        (15 if int(level_rank) == 2 else int(level_rank))
        if level_rank is not None
        else detect_level_rank(valid_moves, last_move, history, eff_hand)
    )

    # Fast native C++17 path (when DLL loaded and cards match canonical IDs)
    if (
        NATIVE_LIB is not None
        and role in PLAYER_IDX
        and eff_hand
        and all(c in _NATIVE_ALL_IDS for c in eff_hand)
        and (not last_move or int(last_move.get("type") or 0) == 0 or last_move.get("player") in PLAYER_IDX)
        and all(all(c in _NATIVE_ALL_IDS for c in _native_card_ids(m)) for m in valid_moves)
    ):
        eff_policy = TRAINED_WEIGHTS if policy is None else policy
        eff_cfg = SEARCH_CFG if search_cfg is None else search_cfg
        return _native_choose_move(
            role=role,
            valid_moves=valid_moves,
            last_move=last_move if (last_move and int(last_move.get("type") or 0) != 0) else None,
            remaining_counts=remaining_counts or {},
            hand=eff_hand,
            history=history or [],
            finished_players=finished_players or [],
            strength=eff_strength,
            policy=eff_policy,
            search_cfg=eff_cfg,
            level_rank=eff_level,
        )

    preset = _STRENGTH_PRESETS[eff_strength]
    tracker = GameTracker(
        role=role,
        hand_cards=eff_hand,
        history=history,
        remaining_counts=remaining_counts,
        finished_players=finished_players,
    )

    best_id, ranked, is_locked = _tactical_decide(role, valid_moves, last_move, tracker)
    if not preset["pimc"] or eff_level != 15:
        return best_id

    # Finish-in-1 is strictly optimal — skip search.
    my_count = tracker.my_cards
    is_finish_in_1 = any(
        int(m.get("type") or 0) != 0 and move_len(m) == my_count and int(m["id"]) == best_id
        for m in valid_moves
    )
    if is_finish_in_1:
        return best_id

    # Exact 1v1 Alpha-Beta endgame solver (perfect information!)
    if len(tracker.finished) == 2 and tracker.total_remaining <= 24 and tracker.exact_unseen_ok:
        exact_id = _solve_1v1(role, valid_moves, last_move, tracker, node_cap=preset["ab_nodes"])
        if exact_id is not None:
            return exact_id

    if is_locked:
        return best_id

    # Belief-weighted PIMC search focused on high-signal endgame / tight tactical decisions
    score_gap = (ranked[0][0] - ranked[1][0]) if len(ranked) >= 2 else 999.0
    should_search = tracker.exact_unseen_ok and (
        tracker.total_remaining <= 38
        or tracker.min_opp_cards <= 6
        or (tracker.total_remaining <= 64 and score_gap <= 8.0)
    )
    if should_search and len(ranked) >= 2:
        searched_id = _pimc_search(
            role,
            ranked,
            last_move,
            tracker,
            num_samples=preset["samples"],
            max_roots=preset["roots"],
            time_budget_ms=preset["budget_ms"],
        )
        if searched_id is not None:
            return searched_id

    return best_id


def choose_local_move_v2(
    role: str,
    valid_moves: list[dict],
    last_move: Optional[dict] = None,
    remaining_counts: Optional[dict] = None,
    hand_cards: Optional[list[str]] = None,
    history: Optional[list[dict]] = None,
    finished_players: Optional[list[str]] = None,
    level_rank: Optional[int] = None,
) -> int:
    """Drop-in alias matching guandan-trainer's backend/local_strategy_v2.py."""
    return choose_move(
        role,
        valid_moves,
        last_move=last_move,
        remaining_counts=remaining_counts,
        hand_cards=hand_cards,
        history=history,
        finished_players=finished_players,
        strength="strong",
        level_rank=level_rank,
    )


def local_fallback_move(
    role: str,
    valid_moves: list[dict],
    last_move: Optional[dict] = None,
    remaining_counts: Optional[dict] = None,
    hand_cards: Optional[list[str]] = None,
) -> int:
    """Drop-in alias matching guandan-trainer's backend/ai_client.py."""
    return choose_move(
        role,
        valid_moves,
        last_move=last_move,
        remaining_counts=remaining_counts,
        hand_cards=hand_cards,
        history=None,
        finished_players=None,
        strength="fast",
    )


# =============================================================================
# Mode 2: Live HTTP Auto-Player (guandan-trainer FastAPI client)
# =============================================================================

class HTTPStateTracker:
    """Maintains complete history, last_move, and exact finished_players order across /state polls."""

    def __init__(self) -> None:
        self.history_by_hid: dict[int, dict] = {}
        self.finished_players: list[str] = []

    def merge(self, state: dict) -> list[dict]:
        for entry in (state.get("recent_history") or []):
            if not isinstance(entry, dict):
                continue
            hid = entry.get("_hid")
            if hid is not None:
                self.history_by_hid[int(hid)] = entry
        ordered = [self.history_by_hid[k] for k in sorted(self.history_by_hid)]

        # Reconstruct exact finish order by replaying card counts from 27
        counts = {p: 27 for p in PLAYERS}
        finished: list[str] = []
        for entry in ordered:
            if (entry.get("action") or "").upper() != "PLAY":
                continue
            p = entry.get("player")
            if p not in counts:
                continue
            cids = entry.get("cards") or []
            counts[p] -= len(cids)
            if counts[p] <= 0 and p not in finished:
                finished.append(p)

        # Cross-check with authoritative bot_cards_count + my_hand
        bot_counts = state.get("bot_cards_count") or {}
        for p, cnt in bot_counts.items():
            if int(cnt) == 0 and p in counts and p not in finished:
                finished.append(p)
        if state.get("my_hand") is not None and len(state["my_hand"]) == 0 and "User" not in finished:
            finished.append("User")

        self.finished_players = finished
        return ordered

    def reconstruct_last_move(self, full_history: list[dict], level_rank: int = 15) -> Optional[dict]:
        for entry in reversed(full_history):
            act = (entry.get("action") or "").upper()
            if act == "ROUND_END":
                return None
            if act == "PLAY":
                cids = [str(c) for c in (entry.get("cards") or [])]
                mv = classify_cards(cids, str(entry.get("desc") or ""), level_rank=level_rank)
                mv["player"] = str(entry.get("player") or "")
                return mv
        return None


def _http_json(
    method: str,
    url: str,
    body: Optional[dict] = None,
    timeout: float = 15.0,
) -> dict:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
    return json.loads(raw) if raw else {}


def _http_json_with_backoff(
    method: str,
    url: str,
    body: Optional[dict] = None,
    max_retries: int = 5,
    timeout: float = 15.0,
) -> dict:
    delay = 1.5
    for attempt in range(max_retries):
        try:
            return _http_json(method, url, body=body, timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < max_retries - 1:
                time.sleep(delay)
                delay = min(15.0, delay * 2.0)
                continue
            detail = e.read().decode("utf-8", errors="replace") if e.fp else str(e)
            raise RuntimeError(f"HTTP {e.code} on {method} {url}: {detail}") from e
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt < max_retries - 1:
                time.sleep(delay)
                delay = min(10.0, delay * 1.5)
                continue
            raise RuntimeError(f"Network error on {method} {url}: {e}") from e
    raise RuntimeError(f"Exceeded retries on {method} {url}")


def play_http_game(
    base_url: str,
    *,
    strength: str = "strong",
    game_id: Optional[str] = None,
    token: Optional[str] = None,
    prev_game_id: Optional[str] = None,
    prev_token: Optional[str] = None,
    poll_interval: float = 0.25,
    move_delay: float = 0.0,
    verbose: bool = False,
) -> dict:
    base = base_url.rstrip("/")
    cur_level_rank = 15
    if not game_id:
        start_body: dict[str, Any] = {}
        if prev_game_id and prev_token:
            start_body["prev_game_id"] = prev_game_id
            start_body["prev_token"] = prev_token
        start_resp = _http_json_with_backoff("POST", f"{base}/api/start", body=start_body)
        game_id = start_resp["game_id"]
        token = start_resp.get("token")
        if start_resp.get("level_rank") is not None:
            cur_level_rank = int(start_resp["level_rank"])
        if verbose:
            print(f"[Play] Started game {game_id} (level={cur_level_rank}), first turn={start_resp.get('current_turn')}", flush=True)

    q_tok = f"?token={urllib.parse.quote(token)}" if token else ""
    q_tok_amp = f"&token={urllib.parse.quote(token)}" if token else ""
    tracker_http = HTTPStateTracker()
    last_seq = -1
    last_seq_change = time.monotonic()
    last_retry_at = 0.0
    moves_played = 0
    decision_times: list[float] = []

    while True:
        state_url = (
            f"{base}/api/{game_id}/state{q_tok}"
            if last_seq < 0
            else f"{base}/api/{game_id}/state?last_seq={last_seq}{q_tok_amp}"
        )
        state = _http_json_with_backoff("GET", state_url)
        if state.get("unchanged"):
            now = time.monotonic()
            turn = state.get("turn")
            if state.get("state") == "playing" and turn != "User":
                if now - last_seq_change > 20.0 and now - last_retry_at > 15.0:
                    last_retry_at = now
                    try:
                        _http_json_with_backoff("POST", f"{base}/api/ai_retry", body={"game_id": game_id, "token": token, "force": True}, max_retries=2)
                        if verbose:
                            print(f"[Play] Triggered /api/ai_retry for stalled {turn}", flush=True)
                    except Exception as exc:
                        if verbose:
                            print(f"[Play] ai_retry warning: {exc}", flush=True)
            time.sleep(poll_interval)
            continue

        seq = int(state.get("seq", 0))
        if seq != last_seq:
            last_seq = seq
            last_seq_change = time.monotonic()

        full_history = tracker_http.merge(state)
        if state.get("level_rank") is not None:
            cur_level_rank = int(state["level_rank"])

        if state.get("state") == "finished":
            result = state.get("result") or {}
            scores = result.get("scores") or {}
            user_score = float(scores.get("User", 0) or 0)
            info = result.get("info") or {}
            if verbose:
                print(
                    f"[Play] Game {game_id} finished! User score={user_score:+.0f} "
                    f"({info.get('type', '?')}, mult x{info.get('mult', 1)}), "
                    f"order={result.get('rank_order')}",
                    flush=True,
                )
            return {
                "game_id": game_id,
                "token": token,
                "level_state": state.get("level_state"),
                "level_rank": cur_level_rank,
                "user_win": user_score > 0,
                "user_score": user_score,
                "info": info,
                "rank_order": result.get("rank_order"),
                "moves_played": moves_played,
                "avg_decision_ms": (sum(decision_times) / len(decision_times)) if decision_times else 0.0,
            }

        if state.get("turn") != "User":
            time.sleep(poll_interval)
            continue

        moves_resp = _http_json_with_backoff("GET", f"{base}/api/{game_id}/moves{q_tok}")
        valid_moves = moves_resp.get("moves") or []
        if not valid_moves:
            time.sleep(poll_interval)
            continue

        my_hand = [str(c) for c in (state.get("my_hand") or [])]
        bot_counts = state.get("bot_cards_count") or {}
        remaining_counts = {
            "User": len(my_hand),
            "RightBot": int(bot_counts.get("RightBot", 0)),
            "PartnerBot": int(bot_counts.get("PartnerBot", 0)),
            "LeftBot": int(bot_counts.get("LeftBot", 0)),
        }
        last_move = tracker_http.reconstruct_last_move(full_history, level_rank=cur_level_rank)

        t0 = time.perf_counter()
        move_id = choose_move(
            "User",
            valid_moves,
            last_move=last_move,
            remaining_counts=remaining_counts,
            hand_cards=my_hand,
            history=full_history,
            finished_players=tracker_http.finished_players,
            strength=strength,
            level_rank=cur_level_rank,
        )
        dt_ms = (time.perf_counter() - t0) * 1000.0
        decision_times.append(dt_ms)

        chosen = next((m for m in valid_moves if int(m["id"]) == move_id), valid_moves[0])
        if move_delay > 0:
            time.sleep(move_delay)

        req_id = f"{game_id}-{seq}-{moves_played}"
        play_body: dict[str, Any] = {
            "game_id": game_id,
            "move_id": int(chosen["id"]),
            "request_id": req_id,
        }
        if token:
            play_body["token"] = token
        play_resp = _http_json_with_backoff("POST", f"{base}/api/play", body=play_body)
        if isinstance(play_resp, dict) and play_resp.get("error"):
            raise RuntimeError(f"Server rejected move {chosen}: {play_resp['error']}")

        moves_played += 1
        if verbose:
            print(f"[Play] #{moves_played} seq={seq} ({dt_ms:.1f}ms) -> ID {chosen['id']}: {chosen.get('desc')}", flush=True)


# =============================================================================
# Mode 3: OpenAI-Compatible Local Bot Server (serve-llm)
# =============================================================================

_PROMPT_ROLE_RE = re.compile(r"我是(User|RightBot|PartnerBot|LeftBot)")
_PROMPT_FINISHED_RE = re.compile(r"已出完:\s*([^)）]+)")
_PROMPT_COUNT_RE = re.compile(r"(User|RightBot|PartnerBot|LeftBot)\s*:\s*(\d+)\s*张")
_PROMPT_HAND_RE = re.compile(r"手牌:\s*\[([^\]]*)\]")
_PROMPT_MOVE_RE = re.compile(r"^\s*ID\s+(\d+)\s*:\s*(.+?)\s*$")
_PROMPT_ROUND_LINE_RE = re.compile(r"^\s*(User|RightBot|PartnerBot|LeftBot)(?:\s*\([^)]*\))?\s*:\s*(.+?)\s*$")
_TRAILING_TAG_RE = re.compile(r"\s*(?:\[[^\]]*\]|\([^)]*\))\s*$")


def _strip_move_annotations(raw: str) -> str:
    s = raw.strip()
    while True:
        ns = _TRAILING_TAG_RE.sub("", s)
        if ns == s:
            break
        s = ns
    return s.strip()


def _parse_display_card_to_id(token: str, seen_counts: Counter[str]) -> str:
    tok = token.strip().strip("'\"")
    suit, rank = parse_card_id(tok)
    if rank <= 0:
        return tok
    if rank in (20, 21):
        base = f"J{rank}"
    else:
        if suit not in SUITS:
            suit = "S"
        base = f"{suit}{rank}"
    idx = seen_counts[base]
    seen_counts[base] += 1
    return f"{base}-{idx}"


def _parse_move_from_prompt(move_id: int, raw_desc: str, hand_ids: list[str]) -> dict:
    clean = _strip_move_annotations(raw_desc)
    upper = clean.upper()
    if upper == "PASS" or "放弃出牌" in raw_desc:
        return {"id": move_id, "type": 0, "rank": 0, "desc": "PASS", "card_ids": []}

    # Extract rank tokens from clean description (handle J,Q,K,A,2,小王,大王,3..10)
    def tok_to_rank(t: str) -> int:
        if t == "大王":
            return 21
        if t == "小王":
            return 20
        return LABEL_TO_RANK.get(t, 0)

    # Identify card type & rank from rules.py formatted desc
    if "四大天王" in clean:
        cids = [c for c in hand_ids if parse_card_id(c)[1] in (20, 21)][:4]
        return {"id": move_id, "type": CardType.KING_BOMB, "rank": 999, "desc": clean, "card_ids": cids}

    m_bomb = re.match(r"^(\d+)张(10|[3-9JQKA2]|小王|大王)", clean)
    if m_bomb:
        ln = int(m_bomb.group(1))
        rk = tok_to_rank(m_bomb.group(2))
        has_wild = "赖子" in clean or "占用" in raw_desc
        nat = [c for c in hand_ids if parse_card_id(c)[1] == rk and not is_wild_id(c)]
        wilds = [c for c in hand_ids if is_wild_id(c)]
        cids = nat[:ln]
        if len(cids) < ln and has_wild:
            cids.extend(wilds[: ln - len(cids)])
        elif len(cids) < ln:
            cids.extend(wilds[: ln - len(cids)])
        return {"id": move_id, "type": bomb_type_for_len(ln), "rank": rk, "desc": clean, "card_ids": cids}

    m_sf = re.match(r"^(同花顺|顺子)\s+(A-5|2-6|(?:10|[3-9JQKA2])-(?:10|[3-9JQKA2]))", clean)
    if m_sf:
        is_sf = (m_sf.group(1) == "同花顺")
        rng_s = m_sf.group(2)
        if rng_s == "A-5":
            target = (14, 15, 3, 4, 5)
            end_r = 5
        elif rng_s == "2-6":
            target = (15, 3, 4, 5, 6)
            end_r = 6
        else:
            p1, p2 = rng_s.split("-")
            s_r, end_r = tok_to_rank(p1), tok_to_rank(p2)
            target = tuple(range(s_r, end_r + 1))
        cids = _pick_seq_cards(hand_ids, target, 1, is_sf)
        return {
            "id": move_id,
            "type": CardType.STRAIGHT_FLUSH if is_sf else CardType.STRAIGHT,
            "rank": end_r,
            "desc": clean,
            "card_ids": cids,
        }

    m_cp = re.match(r"^连对\s+(10|[3-9JQKA2])-(10|[3-9JQKA2])", clean)
    if m_cp:
        s_r, end_r = tok_to_rank(m_cp.group(1)), tok_to_rank(m_cp.group(2))
        cids = _pick_seq_cards(hand_ids, tuple(range(s_r, end_r + 1)), 2, False)
        return {"id": move_id, "type": CardType.CONSECUTIVE_PAIRS, "rank": end_r, "desc": clean, "card_ids": cids}

    m_ct = re.match(r"^钢板\s+(10|[3-9JQKA2])-(10|[3-9JQKA2])", clean)
    if m_ct:
        s_r, end_r = tok_to_rank(m_ct.group(1)), tok_to_rank(m_ct.group(2))
        cids = _pick_seq_cards(hand_ids, tuple(range(s_r, end_r + 1)), 3, False)
        return {"id": move_id, "type": CardType.CONSECUTIVE_TRIPLETS, "rank": end_r, "desc": clean, "card_ids": cids}

    m_tp = re.match(r"^三(10|[3-9JQKA2])带对(10|[3-9JQKA2])", clean)
    if m_tp:
        tr, pr = tok_to_rank(m_tp.group(1)), tok_to_rank(m_tp.group(2))
        cids = _pick_tp_cards(hand_ids, tr, pr)
        return {"id": move_id, "type": CardType.TRIPLET_PAIR, "rank": tr, "desc": clean, "card_ids": cids}

    m_tr = re.match(r"^三张(10|[3-9JQKA2]|小王|大王)", clean)
    if m_tr:
        rk = tok_to_rank(m_tr.group(1))
        cids = _pick_same_cards(hand_ids, rk, 3, "赖子" in clean)
        return {"id": move_id, "type": CardType.TRIPLET, "rank": rk, "desc": clean, "card_ids": cids}

    m_pr = re.match(r"^对(10|[3-9JQKA2]|小王|大王)", clean)
    if m_pr:
        rk = tok_to_rank(m_pr.group(1))
        cids = _pick_same_cards(hand_ids, rk, 2, "赖子" in clean)
        return {"id": move_id, "type": CardType.PAIR, "rank": rk, "desc": clean, "card_ids": cids}

    m_sg = re.match(r"^一张(10|[3-9JQKA2]|小王|大王)", clean)
    if m_sg:
        rk = tok_to_rank(m_sg.group(1))
        use_wild = "占用" in raw_desc
        if use_wild:
            cids = [c for c in hand_ids if is_wild_id(c)][:1]
        else:
            cids = [c for c in hand_ids if parse_card_id(c)[1] == rk and not is_wild_id(c)][:1]
            if not cids:
                cids = [c for c in hand_ids if parse_card_id(c)[1] == rk][:1]
        return {"id": move_id, "type": CardType.SINGLE, "rank": rk, "desc": clean, "card_ids": cids}

    return {"id": move_id, "type": CardType.INVALID, "rank": 0, "desc": clean, "card_ids": []}


def _pick_same_cards(hand_ids: list[str], rank: int, need: int, allow_wild: bool) -> list[str]:
    nat = [c for c in hand_ids if parse_card_id(c)[1] == rank and not is_wild_id(c)]
    out = nat[:need]
    if len(out) < need and (allow_wild or rank < 20):
        wilds = [c for c in hand_ids if is_wild_id(c) and c not in out]
        out.extend(wilds[: need - len(out)])
    return out


def _pick_tp_cards(hand_ids: list[str], t_rank: int, p_rank: int) -> list[str]:
    used: list[str] = []
    t_nat = [c for c in hand_ids if parse_card_id(c)[1] == t_rank and not is_wild_id(c)]
    used.extend(t_nat[:3])
    p_nat = [c for c in hand_ids if parse_card_id(c)[1] == p_rank and not is_wild_id(c)]
    used.extend(p_nat[:2])
    wilds = [c for c in hand_ids if is_wild_id(c)]
    need_w = 5 - len(used)
    if need_w > 0:
        used.extend(wilds[:need_w])
    return used


def _pick_seq_cards(hand_ids: list[str], target_ranks: tuple[int, ...], per_rank: int, same_suit: bool) -> list[str]:
    wilds = [c for c in hand_ids if is_wild_id(c)]
    if same_suit:
        best: list[str] = []
        best_nat = -1
        for s in SUITS:
            chosen: list[str] = []
            nat_c = 0
            for tr in target_ranks:
                matches = [c for c in hand_ids if parse_card_id(c) == (s, tr)]
                if matches:
                    chosen.append(matches[0])
                    nat_c += 1
            miss = len(target_ranks) - nat_c
            if miss <= len(wilds) and nat_c > best_nat:
                best_nat = nat_c
                best = chosen + wilds[:miss]
        return best

    chosen = []
    need_w = 0
    for tr in target_ranks:
        matches = [c for c in hand_ids if parse_card_id(c)[1] == tr and not is_wild_id(c)]
        take = matches[:per_rank]
        chosen.extend(take)
        need_w += per_rank - len(take)
    if need_w > 0:
        chosen.extend(wilds[:need_w])
    return chosen


def parse_ai_client_prompt(prompt: str) -> dict:
    """Parse exact prompt format emitted by guandan-trainer/backend/ai_client.py."""
    m_role = _PROMPT_ROLE_RE.search(prompt)
    role = m_role.group(1) if m_role else "RightBot"

    finished_players: list[str] = []
    m_fin = _PROMPT_FINISHED_RE.search(prompt)
    if m_fin:
        finished_players = [p.strip() for p in m_fin.group(1).split(",") if p.strip() in PLAYER_IDX]

    remaining_counts: dict[str, int] = {p: 27 for p in PLAYERS}
    for m in _PROMPT_COUNT_RE.finditer(prompt):
        remaining_counts[m.group(1)] = int(m.group(2))
    for p in finished_players:
        remaining_counts[p] = 0

    hand_ids: list[str] = []
    m_hand = _PROMPT_HAND_RE.search(prompt)
    if m_hand:
        seen: Counter[str] = Counter()
        for tok in m_hand.group(1).split(","):
            if tok.strip():
                hand_ids.append(_parse_display_card_to_id(tok, seen))

    # Parse legal moves section
    valid_moves: list[dict] = []
    in_moves = False
    for line in prompt.splitlines():
        if "合法选项" in line:
            in_moves = True
            continue
        if in_moves and (line.startswith("3、") or line.startswith("三、")):
            in_moves = False
            continue
        if in_moves:
            mm = _PROMPT_MOVE_RE.match(line)
            if mm:
                mid = int(mm.group(1))
                raw_desc = mm.group(2)
                valid_moves.append(_parse_move_from_prompt(mid, raw_desc, hand_ids))

    # Parse current round details to infer last_move
    last_move: Optional[dict] = None
    in_round = False
    for line in prompt.splitlines():
        if "本轮出牌详情" in line:
            in_round = True
            continue
        if in_round and (line.startswith("4、") or line.startswith("二、")):
            in_round = False
            continue
        if in_round:
            mr = _PROMPT_ROUND_LINE_RE.match(line)
            if not mr:
                continue
            pl = mr.group(1)
            action_text = mr.group(2)
            if "轮到你出牌" in action_text or action_text.upper() == "PASS":
                continue
            parsed_mv = _parse_move_from_prompt(-1, action_text, [])
            if parsed_mv["type"] != 0:
                parsed_mv["player"] = pl
                # Approximate length for round comparison if cards unavailable
                if not parsed_mv.get("card_ids"):
                    mt = parsed_mv["type"]
                    if mt == 1:
                        parsed_mv["length"] = 1
                    elif mt == 2:
                        parsed_mv["length"] = 2
                    elif mt == 3:
                        parsed_mv["length"] = 3
                    elif mt in (4, 5, 30):
                        parsed_mv["length"] = 5
                    elif mt in (6, 7):
                        parsed_mv["length"] = 6
                    elif mt == 100:
                        parsed_mv["length"] = 4
                    else:
                        mb = re.match(r"^(\d+)张", parsed_mv["desc"])
                        parsed_mv["length"] = int(mb.group(1)) if mb else 4
                last_move = parsed_mv

    return {
        "role": role,
        "finished_players": finished_players,
        "remaining_counts": remaining_counts,
        "hand_cards": hand_ids,
        "valid_moves": valid_moves,
        "last_move": last_move,
    }


def _format_llm_desc(move: dict) -> str:
    """Return desc guaranteed to pass ai_client.py::_desc_matches_move on Attempt 1."""
    mt = int(move.get("type") or 0)
    raw = str(move.get("desc") or "").strip()
    if mt == 0:
        return "PASS"
    kw = TYPE_NAME_ZH.get(mt, "")
    if kw and kw not in raw:
        return f"{kw} {raw}".strip()
    return raw or kw or "出牌"


def make_llm_handler(strength: str, model_name: str):
    class GuandanLLMHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def _send_json(self, code: int, payload: dict) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path.rstrip("/").endswith("/models"):
                self._send_json(200, {
                    "object": "list",
                    "data": [{"id": model_name, "object": "model", "created": 0, "owned_by": "guandan-master-bot"}],
                })
                return
            self._send_json(200, {"ok": True, "service": "guandan-master-bot", "strength": strength})

        def do_POST(self) -> None:
            if not self.path.rstrip("/").endswith("/chat/completions"):
                self._send_json(404, {"error": {"message": f"Unknown endpoint {self.path}"}})
                return
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            try:
                req = json.loads(raw)
            except json.JSONDecodeError:
                self._send_json(400, {"error": {"message": "Invalid JSON"}})
                return

            messages = req.get("messages") or []
            user_text = "\n".join(
                str(m.get("content") or "") for m in messages if m.get("role") == "user"
            )
            parsed = parse_ai_client_prompt(user_text)
            valid_moves = parsed["valid_moves"]
            if not valid_moves:
                content = json.dumps({"thought": "no moves parsed", "id": 0, "desc": "PASS"}, ensure_ascii=False)
            else:
                t0 = time.perf_counter()
                chosen_id = choose_move(
                    parsed["role"],
                    valid_moves,
                    last_move=parsed["last_move"],
                    remaining_counts=parsed["remaining_counts"],
                    hand_cards=parsed["hand_cards"],
                    history=None,
                    finished_players=parsed["finished_players"],
                    strength="fast" if strength == "fast" else strength,
                )
                dt_ms = (time.perf_counter() - t0) * 1000.0
                chosen_mv = next((m for m in valid_moves if int(m["id"]) == chosen_id), valid_moves[0])
                safe_desc = _format_llm_desc(chosen_mv)
                thought = f"master bot {strength} chose {chosen_id} in {dt_ms:.1f}ms"
                content = json.dumps(
                    {"thought": thought, "id": int(chosen_mv["id"]), "desc": safe_desc},
                    ensure_ascii=False,
                )

            self._send_json(200, {
                "id": f"chatcmpl-{int(time.time() * 1000)}",
                "object": "chat.completion",
                "created": int(time.time()),
                "model": req.get("model") or model_name,
                "choices": [{
                    "index": 0,
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                }],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            })

    return GuandanLLMHandler


def run_serve_llm(host: str, port: int, strength: str, model_name: str) -> int:
    server = ThreadingHTTPServer((host, port), make_llm_handler(strength, model_name))
    print(f"[serve-llm] Listening on http://{host}:{port}/v1 (model={model_name}, strength={strength})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[serve-llm] Shutting down.", flush=True)
    finally:
        server.server_close()
    return 0


# =============================================================================
# Mode 4: Local Arena Benchmark against real guandan-trainer
# =============================================================================

def run_bench(
    repo_path: str,
    seeds: int,
    seed_start: int,
    rotations: int,
    orientations: int,
    matchups: list[str],
    strength: str,
    out_path: Optional[str] = None,
    max_steps: int = 2000,
    quiet: bool = False,
) -> int:
    repo = Path(repo_path).resolve()
    if not repo.exists():
        raise FileNotFoundError(f"guandan-trainer repo not found: {repo}")
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    os.environ.setdefault("GUANDAN_LOG_LEVEL", "ERROR")

    from backend.ai_client import local_fallback_move as repo_local_fallback
    from backend.game_engine import GuandanGame
    from backend.local_strategy_v2 import choose_local_move_v2 as repo_v2
    from backend.models import Card, Rank, Suit
    from backend.scoring import ScoreManager

    def make_deck() -> list[Card]:
        deck: list[Card] = []
        for deck_idx in range(2):
            for suit in [Suit.HEARTS, Suit.DIAMONDS, Suit.CLUBS, Suit.SPADES]:
                for rank in Rank:
                    if rank >= Rank.R_SMALL:
                        continue
                    deck.append(Card(suit, rank, f"{suit.value}{rank.value}-{deck_idx}"))
            deck.append(Card(Suit.JOKER, Rank.R_SMALL, f"J20-{deck_idx}"))
            deck.append(Card(Suit.JOKER, Rank.R_BIG, f"J21-{deck_idx}"))
        return deck

    def fixed_hands(seed: int, rotation: int) -> dict[str, list[Card]]:
        deck = make_deck()
        random.Random(seed).shuffle(deck)
        base = {
            PLAYERS[i]: sorted(deck[i * 27 : (i + 1) * 27], key=lambda c: c.rank)
            for i in range(4)
        }
        rotation %= 4
        if rotation == 0:
            return base
        return {PLAYERS[(i + rotation) % 4]: base[PLAYERS[i]] for i in range(4)}

    def prepare_game(gid: str, hands: dict[str, list[Card]]) -> GuandanGame:
        game = GuandanGame(gid)
        game.start_game()
        game.hands = {p: list(hands[p]) for p in PLAYERS}
        game.initial_hands = {p: [c.id for c in hands[p]] for p in PLAYERS}
        game.played_big_cards = {
            p: {"aces": 0, "twos": 0, "small_joker": 0, "big_joker": 0, "bombs": []}
            for p in PLAYERS
        }
        game.history = []
        game.last_move = None
        game.last_move_player_idx = -1
        game.pass_count = 0
        game.finished_players = []
        game.final_result = None
        game.score_applied = False
        game.score_manager = ScoreManager()
        game.state = "playing"
        game.current_turn_index = game._find_starter_idx()
        game._update_analysis_snapshot()
        game.save_history = lambda: None  # type: ignore[method-assign]
        return game

    def pick_action(policy: str, role: str, game: GuandanGame, moves: list[dict], rng: random.Random) -> int:
        rem = {p: len(game.hands[p]) for p in PLAYERS}
        h_ids = [c.id for c in game.hands[role]]
        if policy == "master_bot":
            return choose_move(
                role,
                moves,
                last_move=game.last_move,
                remaining_counts=rem,
                hand_cards=h_ids,
                history=game.history,
                finished_players=game.finished_players,
                strength=strength,
            )
        if policy == "local_script":
            return repo_local_fallback(role, moves, game.last_move, rem, h_ids)
        if policy == "legacy_no_hand_opt":
            return repo_local_fallback(role, moves, game.last_move, rem, None)
        if policy == "local_script_v2":
            return repo_v2(
                role, moves, game.last_move, rem, h_ids,
                history=game.history, finished_players=game.finished_players,
            )
        if policy == "random":
            return rng.randrange(len(moves))
        raise ValueError(f"Unknown policy: {policy}")

    summaries: dict[str, dict] = {}
    all_games: list[dict] = []
    t_start = time.perf_counter()

    for opp in matchups:
        records: list[dict] = []
        total = seeds * rotations * orientations
        done = 0
        for seed in range(seed_start, seed_start + seeds):
            for rot in range(rotations):
                for ori in range(orientations):
                    gid = f"bench-{seed}-{rot}-{ori}-{opp}"
                    game = prepare_game(gid, fixed_hands(seed, rot))
                    cand_team = ("User", "PartnerBot") if ori == 0 else ("RightBot", "LeftBot")
                    opp_team = ("RightBot", "LeftBot") if ori == 0 else ("User", "PartnerBot")
                    p_map = {p: "master_bot" for p in cand_team}
                    p_map.update({p: opp for p in opp_team})
                    rng = random.Random(f"{seed}|{rot}|{ori}|{opp}")
                    c_time = 0.0
                    c_dec = 0
                    c_inv = 0
                    c_exc = 0
                    steps = 0
                    errs: list[str] = []

                    while game.state == "playing" and steps < max_steps:
                        role = PLAYERS[game.current_turn_index]
                        moves = game.get_legal_moves_for_current_player()
                        pol = p_map[role]
                        t0 = time.perf_counter()
                        sel = None
                        try:
                            sel = pick_action(pol, role, game, moves, rng)
                        except Exception as exc:
                            if pol == "master_bot":
                                c_exc += 1
                            errs.append(f"{pol} exc: {type(exc).__name__}: {exc}")
                        dt = (time.perf_counter() - t0) * 1000.0
                        if pol == "master_bot":
                            c_time += dt
                            c_dec += 1
                        if not isinstance(sel, int) or sel < 0 or sel >= len(moves):
                            if pol == "master_bot":
                                c_inv += 1
                            errs.append(f"{pol} invalid: {sel!r}")
                            sel = 0
                        res = game.execute_move(role, sel, moves)
                        if isinstance(res, dict) and res.get("error"):
                            errs.append(f"engine err: {res['error']}")
                            break
                        steps += 1

                    final = game.final_result or {}
                    scores = final.get("scores") or {}
                    info = final.get("info") or {}
                    base = int(info.get("base") or 0)
                    c_score = float(scores.get(cand_team[0], 0) or 0)
                    c_win = c_score > 0
                    rec = {
                        "seed": seed,
                        "rotation": rot,
                        "orientation": ori,
                        "opponent": opp,
                        "win": c_win,
                        "score": c_score,
                        "signed_base": base if c_win else (-base if base else 0),
                        "unfinished": not (game.state == "finished" and game.final_result is not None),
                        "score_type": info.get("type"),
                        "mult": info.get("mult"),
                        "rank_order": final.get("rank_order"),
                        "remaining": sum(len(game.hands[p]) for p in cand_team),
                        "decisions": c_dec,
                        "time_ms": c_time,
                        "invalid": c_inv,
                        "exceptions": c_exc,
                        "errors": errs[:5],
                    }
                    records.append(rec)
                    all_games.append(rec)
                    done += 1
                    if not quiet and (done % max(1, total // 10) == 0 or done == total):
                        wr = sum(1 for r in records if r["win"]) / done
                        avg_ms = sum(r["time_ms"] for r in records) / max(1, sum(r["decisions"] for r in records))
                        print(f"[{opp}] {done}/{total}  win_rate={wr:.3f}  avg_ms={avg_ms:.2f}", flush=True)

        total_dec = sum(r["decisions"] for r in records)
        wins = sum(1 for r in records if r["win"])
        summary = {
            "games": len(records),
            "wins": wins,
            "win_rate": round(wins / len(records), 4) if records else 0.0,
            "score_mean": round(sum(r["score"] for r in records) / len(records), 2) if records else 0.0,
            "signed_base_mean": round(sum(r["signed_base"] for r in records) / len(records), 2) if records else 0.0,
            "remaining_mean": round(sum(r["remaining"] for r in records) / len(records), 3) if records else 0.0,
            "decision_ms_mean": round(sum(r["time_ms"] for r in records) / max(1, total_dec), 2),
            "invalid_total": sum(r["invalid"] for r in records),
            "exceptions_total": sum(r["exceptions"] for r in records),
            "unfinished_total": sum(1 for r in records if r["unfinished"]),
        }
        summaries[opp] = summary

    elapsed = round(time.perf_counter() - t_start, 2)
    print(f"\n=== Master Bot ({strength}) Benchmark Summary ({elapsed}s) ===")
    for opp, s in summaries.items():
        print(
            f"[{opp}] games={s['games']}  win_rate={s['win_rate']:.4f}  "
            f"score_mean={s['score_mean']}  signed_base={s['signed_base_mean']}  "
            f"rem={s['remaining_mean']}  ms={s['decision_ms_mean']}  "
            f"inv={s['invalid_total']}  exc={s['exceptions_total']}  unf={s['unfinished_total']}"
        )

    if out_path:
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            json.dumps({"strength": strength, "elapsed": elapsed, "summaries": summaries, "games": all_games}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Master-strength Guandan AI Bot for guandan-trainer")
    sub = parser.add_subparsers(dest="command", required=True)

    p_play = sub.add_parser("play", help="Auto-play against a running guandan-trainer HTTP server")
    p_play.add_argument("--url", default="http://127.0.0.1:8002", help="guandan-trainer server URL")
    p_play.add_argument("--games", type=int, default=1, help="Number of games to play")
    p_play.add_argument("--game-id", default=None, help="Join existing game_id instead of starting new")
    p_play.add_argument("--token", default=None, help="Access token for existing game_id")
    p_play.add_argument("--strength", choices=["fast", "strong", "max"], default="strong")
    p_play.add_argument("--poll-interval", type=float, default=0.25)
    p_play.add_argument("--delay", type=float, default=0.0, help="Optional delay between moves (seconds)")
    p_play.add_argument("--full-match", action="store_true", help="Chain hands with prev_game_id/prev_token from 2 to A")
    p_play.add_argument("--verbose", action="store_true")

    p_llm = sub.add_parser("serve-llm", help="Run OpenAI-compatible local bot server for guandan-trainer")
    p_llm.add_argument("--host", default="127.0.0.1")
    p_llm.add_argument("--port", type=int, default=8010)
    p_llm.add_argument("--strength", choices=["fast", "strong", "max"], default="strong")
    p_llm.add_argument("--model", default="guandan-master-bot")

    p_bench = sub.add_parser("bench", help="Benchmark against real guandan-trainer baselines")
    p_bench.add_argument("--repo", required=True, help="Path to local guandan-trainer checkout")
    p_bench.add_argument("--seeds", type=int, default=25)
    p_bench.add_argument("--seed-start", type=int, default=0)
    p_bench.add_argument("--rotations", type=int, default=4, choices=[1, 2, 4])
    p_bench.add_argument("--orientations", type=int, default=2, choices=[1, 2])
    p_bench.add_argument("--matchups", default="local_script,local_script_v2,legacy_no_hand_opt,random")
    p_bench.add_argument("--strength", choices=["fast", "strong", "max"], default="strong")
    p_bench.add_argument("--out", default=None)
    p_bench.add_argument("--max-steps", type=int, default=2000)
    p_bench.add_argument("--quiet", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "play":
        wins = 0
        scores: list[float] = []
        prev_gid: Optional[str] = None
        prev_tok: Optional[str] = None
        hand_i = 0
        max_hands = 100 if args.full_match else args.games
        while hand_i < max_hands:
            hand_i += 1
            res = play_http_game(
                args.url,
                strength=args.strength,
                game_id=args.game_id if hand_i == 1 else None,
                token=args.token if hand_i == 1 else None,
                prev_game_id=prev_gid if args.full_match else None,
                prev_token=prev_tok if args.full_match else None,
                poll_interval=args.poll_interval,
                move_delay=args.delay,
                verbose=args.verbose,
            )
            prev_gid = res.get("game_id")
            prev_tok = res.get("token")
            wins += 1 if res["user_win"] else 0
            scores.append(res["user_score"])
            ls = res.get("level_state") or {}
            lvl_tag = f" lvl={ls.get('current_label', '?')}({ls.get('labels', {})})" if args.full_match and ls else ""
            print(
                f"Game {hand_i}/{max_hands}: {'WIN' if res['user_win'] else 'LOSS'} "
                f"score={res['user_score']:+.0f} moves={res['moves_played']} "
                f"avg_ms={res['avg_decision_ms']:.1f} order={res['rank_order']}{lvl_tag}",
                flush=True,
            )
            if args.full_match and ls.get("match_over"):
                print(f"\n[Full Match Over] Winner={ls.get('match_winner')} after {hand_i} hands!", flush=True)
                break
        print(
            f"\nSummary: {wins}/{hand_i} wins ({wins/max(1,hand_i):.1%}), "
            f"mean_score={sum(scores)/max(1,len(scores)):+.1f}",
            flush=True,
        )
        return 0

    if args.command == "serve-llm":
        return run_serve_llm(args.host, args.port, args.strength, args.model)

    if args.command == "bench":
        matchups = [m.strip() for m in args.matchups.split(",") if m.strip()]
        return run_bench(
            repo_path=args.repo,
            seeds=args.seeds,
            seed_start=args.seed_start,
            rotations=args.rotations,
            orientations=args.orientations,
            matchups=matchups,
            strength=args.strength,
            out_path=args.out,
            max_steps=args.max_steps,
            quiet=args.quiet,
        )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
