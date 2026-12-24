"""Local strategy v2 (incremental, testable).

This first cut keeps the existing v1 lead logic and improves *following*:
- evaluate every legal non-PASS move by how it changes the remaining hand
  structure (estimated turns, singles, bombs, control cards, wildcards);
- penalize breaking bombs, spending wildcards, and using bombs when a cheaper
  response exists;
- respect the real teammate (via teammate_of) and yield PASS to a teammate
  when opponents are not close to finishing;
- prefer non-bomb responses when an opponent is close to finishing.

It is deliberately deterministic and dependency-free; card counting / endgame
search can be layered on top after this baseline is measured.
"""
from __future__ import annotations

from collections import Counter
from functools import lru_cache
import os
import random
import re

from backend.models import Card, Rank, Suit
from backend.rules import Comparator, PatternRecognizer
from backend.tactics import calculate_hand_optimization

PLAYERS_ORDER = ["User", "RightBot", "PartnerBot", "LeftBot"]
BOMB_TYPE_THRESHOLD = 20
NATURAL_RANKS = tuple(range(3, 15))  # 3..A; 2 is treated as high/level card


def _parse_card(card_id: str) -> tuple[str, int]:
    """Return (suit, rank) from the backend card id (H3-0, S11-1, J20-0, ...)."""
    s = str(card_id)
    if "大王" in s or s.startswith("J21") or s.startswith("B-"):
        return "J", 21
    if "小王" in s or s.startswith("J20") or s.startswith("S-"):
        return "J", 20
    prefix = s.split("-", 1)[0]
    if prefix.startswith("♥"):
        suit, rest = "H", prefix[1:]
    elif prefix.startswith("♠"):
        suit, rest = "S", prefix[1:]
    elif prefix.startswith("♣"):
        suit, rest = "C", prefix[1:]
    elif prefix.startswith("♦"):
        suit, rest = "D", prefix[1:]
    elif prefix and prefix[0] in "HDCS":
        suit, rest = prefix[0], prefix[1:]
    else:
        suit, rest = "X", prefix
    if rest in ("J", "j"):
        rank = 11
    elif rest in ("Q", "q"):
        rank = 12
    elif rest in ("K", "k"):
        rank = 13
    elif rest in ("A", "a"):
        rank = 14
    elif rest in ("2", "15"):
        rank = 15
    else:
        try:
            rank = int(rest)
        except ValueError:
            rank = 0
    return suit, rank


@lru_cache(maxsize=50000)
def hand_features(card_ids: tuple[str, ...]) -> dict:
    """Fast structure estimate for a hand (copied in spirit from guandan-ai-lab).

    Lower cost is better: turns matter most, then singles; bombs/control cards
    and wildcards reduce the cost.
    """
    counts: Counter[int] = Counter()
    wild = 0
    for cid in card_ids:
        suit, rank = _parse_card(cid)
        if rank <= 0:
            continue
        counts[rank] += 1
        if suit == "H" and rank == 15:
            wild += 1

    singles = sum(1 for n in counts.values() if n == 1)
    pairs = sum(1 for n in counts.values() if n == 2)
    triples = sum(1 for n in counts.values() if n == 3)
    bombs = sum(1 for n in counts.values() if n >= 4)
    control = sum(1 for r, n in counts.items() if r >= 14 for _ in range(n))
    turns = len(counts) - min(triples, pairs)
    longest_run = run = 0
    for r in NATURAL_RANKS:
        run = run + 1 if counts.get(r) else 0
        longest_run = max(longest_run, run)
    if longest_run >= 5:
        turns -= 2
    turns = max(0 if not counts else 1, turns - min(wild, 1))
    cost = 7.0 * turns + 1.7 * singles - 0.35 * control - 0.8 * bombs
    return {
        "cards": sum(counts.values()),
        "estimated_turns": turns,
        "singletons": singles,
        "pairs": pairs,
        "triples": triples,
        "bombs": bombs,
        "control_cards": control,
        "wild_cards": wild,
        "longest_natural_run": longest_run,
        "cost": cost,
    }


def _card_ids(move: dict) -> tuple[str, ...]:
    return tuple(str(c) for c in (move.get("card_ids") or []))


TOTAL_BY_RANK = {r: 8 for r in range(3, 16)}
TOTAL_BY_RANK.update({20: 2, 21: 2})


def hidden_counts(history: list[dict] | None, hand_cards: list[str] | None) -> dict[int, int]:
    """Cards not in my hand and not yet publicly played (opponents + teammate)."""
    hidden = Counter(TOTAL_BY_RANK)
    for cid in hand_cards or []:
        _suit, rank = _parse_card(cid)
        if rank in hidden:
            hidden[rank] -= 1
    for entry in history or []:
        if (entry or {}).get("action") != "PLAY":
            continue
        for cid in entry.get("cards") or []:
            _suit, rank = _parse_card(cid)
            if rank in hidden:
                hidden[rank] -= 1
    return {rank: count for rank, count in hidden.items() if count > 0}


def _bomb_is_top(move: dict, hidden: dict[int, int]) -> bool:
    size = len(_card_ids(move))
    rank = int(move.get("rank") or 0)
    if int(move.get("type") or 0) == 100:
        return True
    if any(count > size for count in hidden.values()):
        return False
    if any(count == size and r > rank for r, count in hidden.items()):
        return False
    if hidden.get(21, 0) >= 2 and hidden.get(20, 0) >= 2:
        return False
    return True


def would_win(move: dict, hidden: dict[int, int] | None) -> bool | None:
    """Can this move be beaten by any still-hidden card? None = unmodelled type."""
    if not hidden:
        return None
    mtype = int(move.get("type") or 0)
    if mtype in (1, 2, 3):
        need = mtype
        rank = int(move.get("rank") or 0)
        return not any(r > rank and count >= need for r, count in hidden.items())
    if mtype >= 20 and mtype != 30:
        return _bomb_is_top(move, hidden)
    return None


def _is_wild(card_id: str) -> bool:
    suit, rank = _parse_card(card_id)
    return suit == "H" and rank == 15


def _move_is_bomb(move: dict) -> bool:
    return int(move.get("type") or 0) >= BOMB_TYPE_THRESHOLD


def _pass_move(valid_moves: list[dict]) -> dict | None:
    for m in valid_moves:
        if int(m.get("type") or 0) == 0:
            return m
    return None


def _score_follow_move(
    move: dict,
    base: dict,
    residual: dict,
    *,
    wild_used: int,
    bomb_used: bool,
    finish: bool,
    leading_mate: bool,
    threat: bool,
    teammate_low: bool,
    unbeatable: bool | None,
) -> float:
    """Score a non-PASS move, aligned with guandan-ai-lab's TeamPolicy."""
    if finish:
        return 10000.0
    cards_played = len(_card_ids(move))
    improvement = base["cost"] - residual["cost"]
    score = 1.0 * cards_played + 1.1 * improvement
    if leading_mate:
        score -= 18.0
    strength = int(move.get("rank") or 0)
    score -= max(0, strength - 11) * 0.6
    score -= 1.2 * wild_used
    if bomb_used:
        score -= 9.0
    if threat and not leading_mate:
        score += 12.0 + strength * 0.15
    if teammate_low and not leading_mate:
        score += 2.0
    # Card-counting: only pay for a guaranteed control play when an opponent
    # is about to finish; otherwise it encourages burning high cards early.
    if unbeatable and threat:
        score += 2.0
    return score


_RANK_ALIAS = {
    "3": 3, "4": 4, "5": 5, "6": 6, "7": 7, "8": 8, "9": 9,
    "10": 10, "J": 11, "Q": 12, "K": 13, "A": 14, "2": 15,
    "小王": 20, "大王": 21,
}


def _label_rank(label: str) -> int | None:
    base = label.split("+", 1)[0]
    if base == "红桃2":
        return 15
    if base in _RANK_ALIAS:
        return _RANK_ALIAS[base]
    if base and base[0] in _RANK_ALIAS:
        return _RANK_ALIAS[base[0]]
    return None


def _parse_combo_details(details: str) -> list[tuple[int, set[int]]]:
    order = [(1, "散牌"), (2, "对子"), (3, "三张"), (4, "三带"),
             (5, "顺子"), (6, "连对"), (7, "钢板"), (20, "炸弹")]
    segs = re.findall(r"(散牌|对子|三张|三带|顺子|连对|钢板|炸弹)\s*:\s*\[([^\]]*)\]", details or "")
    by_name: dict[str, set[int]] = {}
    for name, body in segs:
        items = [x.strip() for x in body.split(",") if x.strip()]
        ranks: set[int] = set()
        if name in ("散牌", "对子", "三张"):
            for it in items:
                r = _label_rank(it)
                if r is not None:
                    ranks.add(r)
        elif name in ("三带", "炸弹"):
            for it in items:
                r = _label_rank(it.split("+", 1)[0])
                if r is not None:
                    ranks.add(r)
        elif name in ("顺子", "连对", "钢板"):
            for it in items:
                run = it.split("+", 1)[0]
                for tok in re.findall(r"10|[3-9JQKA2]", run):
                    r = _label_rank(tok)
                    if r is not None:
                        ranks.add(r)
        by_name[name] = ranks
    return [(t, by_name.get(n, set())) for t, n in order]


def _plan_follow_move(valid_moves: list[dict], hand_cards: list[str]) -> int | None:
    try:
        _analysis, _rec, extra = calculate_hand_optimization(hand_cards, return_all=True)
        best = (extra or {}).get("best") or {}
        details = best.get("details") or ""
    except Exception:
        return None
    for mtype, ranks in _parse_combo_details(details):
        if not ranks:
            continue
        cand = [m for m in valid_moves
                if int(m.get("type") or 0) == mtype and int(m.get("rank") or 0) in ranks]
        if cand:
            cand.sort(key=lambda m: (int(m.get("rank") or 0), int(m.get("type") or 0)))
            return int(cand[0]["id"])
    return None


def choose_local_move_v2(
    role: str,
    valid_moves: list[dict],
    last_move: dict | None = None,
    remaining_counts: dict | None = None,
    hand_cards: list[str] | None = None,
    history: list[dict] | None = None,
    finished_players: list[str] | None = None,
) -> int:
    """Choose a local move. `history`/`finished_players` are reserved for the
    next step (card counting/search) and are accepted already so callers do not
    need another signature change."""
    if not valid_moves:
        return 0
    # Leading: keep the proven v1 hand-optimization lead path for this first cut.
    if not last_move:
        from backend.ai_client import local_fallback_move

        return local_fallback_move(role, valid_moves, last_move, remaining_counts, hand_cards)

    pass_move = _pass_move(valid_moves)
    if pass_move is None:
        pass_move = valid_moves[0]

    if not hand_cards:
        from backend.ai_client import local_fallback_move

        return local_fallback_move(role, valid_moves, last_move, remaining_counts, hand_cards)

    from backend.ai_client import local_fallback_move, teammate_of

    if len(valid_moves) == 1:
        return valid_moves[0]["id"]

    v1_id = local_fallback_move(role, valid_moves, last_move, remaining_counts, hand_cards)
    if os.environ.get("LOCAL_V2_PLAN", "0") == "1":
        planned = _plan_follow_move(valid_moves, list(hand_cards))
        if planned is not None:
            return planned
    total_remaining = sum(int(v) for v in (remaining_counts or {}).values())
    max_remaining = int(os.environ.get("LOCAL_V2_MAX_REMAINING", "20") or 20)
    if total_remaining > max_remaining or not history or os.environ.get("LOCAL_V2_SEARCH", "1") == "0":
        return v1_id
    if os.environ.get("LOCAL_V2_SEARCH_ONLY_LEAD", "0") == "1" and last_move:
        return v1_id

    teammate = teammate_of(role)
    opponents = [p for p in PLAYERS_ORDER if p not in (role, teammate)]
    opp_counts = [
        int(remaining_counts.get(p, 99))
        for p in opponents
        if int(remaining_counts.get(p, 99)) > 0
    ] if remaining_counts else []
    opp_min = min(opp_counts) if opp_counts else 99
    last_player = (last_move or {}).get("player") or ""
    leading_mate = last_player == teammate
    threat = opp_min <= 2
    teammate_count = int(remaining_counts.get(teammate, 99)) if remaining_counts else 99
    teammate_low = teammate_count <= 2

    hand_ids = tuple(sorted(str(c) for c in hand_cards))
    base = hand_features(hand_ids)
    hidden = hidden_counts(history, list(hand_ids))
    non_pass = [m for m in valid_moves if int(m.get("type") or 0) != 0]
    if not non_pass:
        return pass_move["id"]

    # v1's proven interception rule: if the next opponent is about to finish
    # and the table move has the same card count, take control with the
    # highest non-bomb response (or a bomb if no non-bomb can beat it).
    next_opp = None
    try:
        nidx = (PLAYERS_ORDER.index(role) + 1) % len(PLAYERS_ORDER)
        nxt = PLAYERS_ORDER[nidx]
        next_opp = nxt if nxt != teammate else PLAYERS_ORDER[(nidx + 1) % len(PLAYERS_ORDER)]
    except ValueError:
        next_opp = None
    next_opp_count = int(remaining_counts.get(next_opp, 99)) if (remaining_counts and next_opp) else 99
    last_count = len((last_move or {}).get("card_ids") or [])
    last_rank = int((last_move or {}).get("rank") or 0)
    if next_opp_count <= 3 and last_count == next_opp_count and last_rank <= 13:
        non_bomb = [m for m in non_pass if not _move_is_bomb(m)]
        if non_bomb:
            non_bomb.sort(key=lambda m: int(m.get("rank") or 0), reverse=True)
            return non_bomb[0]["id"]
        bombs = sorted(non_pass, key=lambda m: int(m.get("rank") or 0), reverse=True)
        return bombs[0]["id"]

    # PASS value: only yield to a teammate when opponents are not in the
    # danger zone; otherwise always contest (v1's pass_when_following=False).
    if leading_mate and opp_min > 3:
        pass_score = 18.0
    else:
        pass_score = -10000.0
    if threat and not leading_mate:
        pass_score -= 9.0

    scored: list[tuple[float, int, dict]] = [(pass_score, 999, pass_move)]
    for move in non_pass:
        used = _card_ids(move)
        used_set = set(used)
        residual_ids = tuple(sorted(cid for cid in hand_ids if cid not in used_set))
        residual = hand_features(residual_ids)
        wild_used = sum(1 for cid in used if _is_wild(cid))
        bomb_used = _move_is_bomb(move)
        score = _score_follow_move(
            move,
            base,
            residual,
            wild_used=wild_used,
            bomb_used=bomb_used,
            finish=not residual_ids,
            leading_mate=leading_mate,
            threat=threat,
            teammate_low=teammate_low,
            unbeatable=would_win(move, hidden),
        )
        scored.append((score, minus_rank(move), move))

    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    best_id = v1_id
    if len(scored) > 1:
        # v1-like alternative roots: keep v1's own choice and add the
        # cheapest non-bomb structural options (not the weakly-calibrated
        # v2 static top 3).
        roots = []
        v1_move = next((m for m in valid_moves if m["id"] == v1_id), None)
        if v1_move is not None:
            roots.append(v1_move)
        alternatives = [
            m for m in valid_moves
            if int(m.get("type") or 0) != 0 and m["id"] != v1_id
        ]
        alternatives.sort(key=lambda m: (int(m.get("type") or 0) >= BOMB_TYPE_THRESHOLD,
                                         int(m.get("type") or 0),
                                         int(m.get("rank") or 0)))
        for m in alternatives:
            if len(roots) >= 4:
                break
            roots.append(m)
        if not roots:
            return best_id
        searched = endgame_search_choice(
            role,
            valid_moves,
            last_move,
            remaining_counts,
            hand_cards,
            history,
            finished_players,
            roots,
            samples=4,
            max_depth=100,
            max_remaining=max_remaining,
            baseline_id=v1_id,
            margin=float(os.environ.get("LOCAL_V2_MARGIN", "5.0") or 5.0),
        )
        if searched is not None:
            return searched
    return best_id


def minus_rank(move: dict) -> int:
    """Sort helper: lower rank is preferred when scores tie."""
    return -(int(move.get("rank") or 0))


# ---------------------------------------------------------------------------
# Endgame sampled search (small remaining-card states)
# ---------------------------------------------------------------------------

def _sim_team(p: str) -> str:
    return "A" if p in ("User", "PartnerBot") else "B"


def _sim_teammate(p: str) -> str:
    if p == "User":
        return "PartnerBot"
    if p == "PartnerBot":
        return "User"
    if p == "RightBot":
        return "LeftBot"
    return "RightBot"


class _SimState:
    __slots__ = ("hands", "turn", "last_move", "pass_count", "finished")

    def __init__(self, hands, turn, last_move, finished):
        self.hands = hands
        self.turn = turn
        self.last_move = last_move
        self.pass_count = 0
        self.finished = list(finished or [])


def _build_deck() -> list[Card]:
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


def _sample_sim_hands(
    role: str,
    hand_cards: list[str],
    remaining_counts: dict,
    history: list[dict],
    samples: int,
) -> list[dict[str, list[Card]]]:
    deck = _build_deck()
    by_id = {c.id: c for c in deck}
    own_ids = [str(c) for c in hand_cards]
    if any(cid not in by_id for cid in own_ids):
        return []
    played: set[str] = set()
    for entry in history or []:
        if (entry or {}).get("action") == "PLAY":
            played.update(str(c) for c in (entry.get("cards") or []))
    own_set = set(own_ids)
    hidden = [c for c in deck if c.id not in own_set and c.id not in played]
    others = [p for p in PLAYERS_ORDER if p != role]
    need = {p: int((remaining_counts or {}).get(p, 0)) for p in others}
    if sum(need.values()) != len(hidden):
        return []
    rng = random.Random(f"{role}|{len(history or [])}|{'|'.join(sorted(own_ids))}|{samples}")
    allocations = []
    for _ in range(max(1, samples)):
        pool = list(hidden)
        rng.shuffle(pool)
        hands = {role: [by_id[cid] for cid in own_ids]}
        offset = 0
        for p in others:
            n = need[p]
            hands[p] = pool[offset:offset + n]
            offset += n
        allocations.append(hands)
    return allocations


def _sim_legal_moves(state: _SimState, role: str) -> list[dict]:
    hand = state.hands.get(role) or []
    if not hand:
        return []
    moves = PatternRecognizer.get_legal_moves(hand)
    if state.last_move:
        moves = [m for m in moves if Comparator.can_beat(state.last_move, m)]
        moves.append({"type": 0, "rank": 0, "desc": "PASS", "card_ids": [], "cards": []})
    return moves


def _sim_next_active(state: _SimState, after: str) -> str | None:
    idx = PLAYERS_ORDER.index(after)
    for step in range(1, 5):
        p = PLAYERS_ORDER[(idx + step) % 4]
        if p not in state.finished:
            return p
    return None


def _sim_terminal(state: _SimState) -> bool:
    if len(state.finished) >= 3:
        return True
    for team in (("User", "PartnerBot"), ("RightBot", "LeftBot")):
        if all(p in state.finished for p in team):
            return True
    return False


def _sim_apply(state: _SimState, role: str, move: dict) -> None:
    if int(move.get("type") or 0) == 0:
        state.pass_count += 1
        active = 4 - len(state.finished)
        last_player = (state.last_move or {}).get("player")
        last_finished = last_player in state.finished
        threshold = active if last_finished else max(1, active - 1)
        if state.pass_count >= threshold:
            winner = last_player
            state.last_move = None
            state.pass_count = 0
            if winner in state.finished:
                partner = _sim_teammate(winner)
                state.turn = partner if partner not in state.finished else _sim_next_active(state, winner)
            else:
                state.turn = winner
        else:
            state.turn = _sim_next_active(state, role)
        return

    ids = {str(c) for c in (move.get("card_ids") or [])}
    state.hands[role] = [c for c in state.hands[role] if c.id not in ids]
    state.pass_count = 0
    new_last = dict(move)
    new_last["player"] = role
    state.last_move = new_last
    if not state.hands[role] and role not in state.finished:
        state.finished.append(role)
    if _sim_terminal(state):
        state.turn = None
        return
    state.turn = _sim_next_active(state, role)


def _sim_choose(state: _SimState, role: str) -> dict | None:
    moves = _sim_legal_moves(state, role)
    if not moves:
        return None
    for idx, m in enumerate(moves):
        m["id"] = idx
    # v2.1: use the proven v1 policy as the rollout policy.
    try:
        from backend.ai_client import local_fallback_move

        remaining = {p: len(state.hands.get(p) or []) for p in PLAYERS_ORDER}
        hand_cards = [c.id for c in (state.hands.get(role) or [])]
        selected = local_fallback_move(role, moves, state.last_move, remaining, hand_cards)
        if isinstance(selected, int) and 0 <= selected < len(moves):
            return moves[selected]
    except Exception:
        pass
    pass_move = next((m for m in moves if int(m.get("type") or 0) == 0), None)
    non_pass = [m for m in moves if int(m.get("type") or 0) != 0]
    if not non_pass:
        return pass_move

    hand = state.hands.get(role) or []
    hand_ids = tuple(sorted(c.id for c in hand))
    base = hand_features(hand_ids)
    mate = _sim_teammate(role)
    opponents = [p for p in PLAYERS_ORDER if p not in (role, mate)]
    opp_counts = [len(state.hands.get(p) or []) for p in opponents if p not in state.finished]
    opp_min = min([n for n in opp_counts if n > 0], default=99)
    last_player = (state.last_move or {}).get("player") or ""
    leading_mate = last_player == mate
    threat = opp_min <= 2
    teammate_count = len(state.hands.get(mate) or [])
    teammate_low = teammate_count <= 2

    if leading_mate and opp_min > 3:
        pass_score = 18.0
    else:
        pass_score = -10000.0
    if threat and not leading_mate:
        pass_score -= 9.0

    scored: list[tuple[float, int, dict]] = []
    if pass_move is not None:
        scored.append((pass_score, 999, pass_move))
    for move in non_pass:
        used = set(str(c) for c in (move.get("card_ids") or []))
        residual_ids = tuple(sorted(cid for cid in hand_ids if cid not in used))
        residual = hand_features(residual_ids)
        score = _score_follow_move(
            move,
            base,
            residual,
            wild_used=sum(1 for cid in used if _is_wild(cid)),
            bomb_used=_move_is_bomb(move),
            finish=not residual_ids,
            leading_mate=leading_mate,
            threat=threat,
            teammate_low=teammate_low,
            unbeatable=None,
        )
        scored.append((score, minus_rank(move), move))
    if not scored:
        return None
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return scored[0][2]


def _sim_value(state: _SimState, candidate_team: str) -> float:
    if _sim_terminal(state):
        order = list(state.finished)
        remaining = [p for p in PLAYERS_ORDER if p not in order]
        remaining.sort(key=lambda p: len(state.hands.get(p) or []))
        order += remaining
        if len(order) >= 3:
            first, second, third = order[0], order[1], order[2]
            if _sim_team(first) == _sim_team(second):
                base = 300
            elif _sim_team(first) == _sim_team(third):
                base = 200
            else:
                base = 100
            return float(base if _sim_team(first) == candidate_team else -base)
        return 0.0
    own = {"User", "PartnerBot"} if candidate_team == "A" else {"RightBot", "LeftBot"}
    opp = {p for p in PLAYERS_ORDER if p not in own}
    costs = {
        p: hand_features(tuple(sorted(c.id for c in state.hands.get(p) or [])))["cost"]
        for p in PLAYERS_ORDER
    }
    cards_left = {p: len(state.hands.get(p) or []) for p in PLAYERS_ORDER}
    finished_own = sum(1 for p in own if p in state.finished)
    finished_opp = sum(1 for p in opp if p in state.finished)
    return (
        (sum(costs[p] for p in opp) - sum(costs[p] for p in own))
        + 0.5 * (sum(cards_left[p] for p in opp) - sum(cards_left[p] for p in own))
        + 15.0 * (finished_own - finished_opp)
    )


def _sim_playout(state: _SimState, turn: str | None, candidate_team: str, depth: int) -> float:
    if turn is None or _sim_terminal(state) or depth <= 0:
        return _sim_value(state, candidate_team)
    move = _sim_choose(state, turn)
    if move is None:
        return _sim_value(state, candidate_team)
    _sim_apply(state, turn, move)
    return _sim_playout(state, state.turn, candidate_team, depth - 1)


def endgame_search_choice(
    role: str,
    valid_moves: list[dict],
    last_move: dict | None,
    remaining_counts: dict | None,
    hand_cards: list[str] | None,
    history: list[dict] | None,
    finished_players: list[str] | None,
    root_moves: list[dict],
    *,
    samples: int = 4,
    max_depth: int = 5,
    max_remaining: int = 20,
    baseline_id: int | None = None,
    margin: float = 5.0,
) -> int | None:
    """Sample hidden hands and play out root candidates; return a move id or None."""
    if not history or not hand_cards or not remaining_counts or not root_moves:
        return None
    total_remaining = sum(int(v) for v in remaining_counts.values())
    if total_remaining <= 0 or total_remaining > max_remaining:
        return None
    allocations = _sample_sim_hands(role, hand_cards, remaining_counts, history, samples)
    if not allocations:
        return None
    candidate_team = _sim_team(role)
    totals: dict[int, float] = {int(m["id"]): 0.0 for m in root_moves}
    for hands in allocations:
        for root in root_moves:
            state = _SimState(
                {p: list(hands.get(p) or []) for p in PLAYERS_ORDER},
                role,
                dict(last_move) if last_move else None,
                finished_players or [],
            )
            _sim_apply(state, role, root)
            totals[int(root["id"])] += _sim_playout(state, state.turn, candidate_team, max_depth)
    best = max(totals, key=lambda mid: totals[mid]) if totals else None
    if best is None:
        return None
    if baseline_id is not None and baseline_id in totals and best != baseline_id:
        if totals[best] - totals[baseline_id] < margin:
            return None
    return best
