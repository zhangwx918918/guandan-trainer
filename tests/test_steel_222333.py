from backend.models import Card, Rank, Suit
from backend.rules import CardType, PatternRecognizer
from main import _derive_exact_move_from_selection


def _card(suit, rank, suffix="0"):
    return Card(suit, rank, f"{suit.value}{int(rank)}-{suffix}")


def test_steel_222333_is_legal_when_level_is_five():
    hand = [
        _card(Suit.DIAMONDS, Rank.R2, "0"),
        _card(Suit.CLUBS, Rank.R2, "1"),
        _card(Suit.DIAMONDS, Rank.R2, "1"),
        _card(Suit.DIAMONDS, Rank.R3, "0"),
        _card(Suit.SPADES, Rank.R3, "1"),
        _card(Suit.HEARTS, Rank.R3, "0"),
    ]
    moves = PatternRecognizer.get_legal_moves(hand, Rank.R5)
    steel = [m for m in moves if m["type"] == CardType.CONSECUTIVE_TRIPLETS]
    assert steel
    assert any(set(m["card_ids"]) == {c.id for c in hand} for m in steel)
    raw = _derive_exact_move_from_selection(hand, Rank.R5)
    assert raw and raw["type"] == CardType.CONSECUTIVE_TRIPLETS
