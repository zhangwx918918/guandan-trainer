from backend.guandan_master_bot import CardType, choose_move
from backend.models import Card, Rank, Suit
from backend.rules import PatternRecognizer


def _hand(*ranks):
    return [Card(Suit.SPADES, r, f"S{int(r)}-0") for r in ranks]


def _lead_moves(hand):
    moves = PatternRecognizer.get_legal_moves(hand)
    for i, m in enumerate(moves):
        m["id"] = i
    return moves


def _single_moves(hand):
    moves = [{"id": 0, "type": 0, "rank": 0, "cards": [], "card_ids": [], "desc": "PASS"}]
    for i, c in enumerate(hand, 1):
        moves.append({
            "id": i, "type": int(CardType.SINGLE), "rank": int(c.rank),
            "cards": [c], "card_ids": [c.id], "desc": f"一张{int(c.rank)}",
        })
    return moves


def _choose(role, hand, moves, remaining, last=None, finished=None):
    return choose_move(
        role, moves,
        last_move=last,
        remaining_counts=remaining,
        hand_cards=[c.id for c in hand],
        history=[],
        finished_players=finished or [],
        strength="fast",
    )


def test_following_four_cards_opponent_uses_control_card():
    hand = _hand(Rank.R4, Rank.R6, Rank.R8, Rank.R10)
    moves = _single_moves(hand)
    last = {"type": 1, "rank": 3, "length": 1, "player": "RightBot"}
    sel = _choose("User", hand, moves, {"User": 4, "RightBot": 4, "PartnerBot": 10, "LeftBot": 10}, last)
    chosen = moves[sel]
    assert chosen["type"] == int(CardType.SINGLE)
    assert chosen["rank"] >= 6


def test_following_six_to_ten_cards_opponent_keeps_lowest_single():
    hand = _hand(Rank.R4, Rank.R6, Rank.R8, Rank.R10)
    moves = _single_moves(hand)
    last = {"type": 1, "rank": 3, "length": 1, "player": "RightBot"}
    for n in (6, 7, 8, 9, 10):
        sel = _choose("User", hand, moves, {"User": 4, "RightBot": n, "PartnerBot": 10, "LeftBot": 10}, last)
        assert moves[sel]["type"] == int(CardType.SINGLE)


def test_support_feeds_pair_when_mate_has_two_cards():
    hand = [
        Card(Suit.SPADES, Rank.R4, "S4-0"), Card(Suit.HEARTS, Rank.R4, "H4-0"),
        Card(Suit.SPADES, Rank.R6, "S6-0"), Card(Suit.HEARTS, Rank.R6, "H6-0"),
    ]
    moves = _lead_moves(hand)
    sel = _choose("User", hand, moves, {"User": 4, "RightBot": 10, "PartnerBot": 2, "LeftBot": 10})
    assert moves[sel]["type"] == int(CardType.PAIR)


def test_support_feeds_single_when_mate_has_one_card():
    hand = _hand(Rank.R3, Rank.R4, Rank.R5, Rank.R6, Rank.R7, Rank.R8)
    moves = _lead_moves(hand)
    sel = _choose("User", hand, moves, {"User": 6, "RightBot": 10, "PartnerBot": 1, "LeftBot": 10})
    assert moves[sel]["type"] == int(CardType.SINGLE)


def test_jokers_are_kept_for_later_when_small_single_can_beat():
    hand = [
        Card(Suit.JOKER, Rank.R_SMALL, "J20-0"),
        Card(Suit.JOKER, Rank.R_BIG, "J21-0"),
        Card(Suit.SPADES, Rank.R4, "S4-0"),
        Card(Suit.SPADES, Rank.R5, "S5-0"),
    ]
    moves = _single_moves(hand)
    last = {"type": 1, "rank": 3, "length": 1, "player": "RightBot"}
    sel = _choose("User", hand, moves, {"User": 4, "RightBot": 10, "PartnerBot": 10, "LeftBot": 10}, last)
    assert moves[sel]["type"] == int(CardType.SINGLE)
    assert moves[sel]["rank"] <= 5


def test_teammate_lead_is_blocked_when_next_opponent_low():
    hand = _hand(Rank.R6, Rank.R8, Rank.R10)
    moves = _single_moves(hand)
    last = {"type": 1, "rank": 5, "length": 1, "player": "PartnerBot"}
    sel = _choose("User", hand, moves, {"User": 3, "RightBot": 5, "PartnerBot": 2, "LeftBot": 10}, last)
    assert moves[sel]["type"] != 0


def test_teammate_lead_can_yield_when_opponents_safe_and_mate_low():
    hand = _hand(Rank.R6, Rank.R8, Rank.R10)
    moves = _single_moves(hand)
    last = {"type": 1, "rank": 5, "length": 1, "player": "PartnerBot"}
    sel = _choose("User", hand, moves, {"User": 3, "RightBot": 10, "PartnerBot": 2, "LeftBot": 10}, last)
    assert moves[sel]["type"] == 0
