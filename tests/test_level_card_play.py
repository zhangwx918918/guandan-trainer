from backend.models import Card, Rank, Suit
from backend.rules import Comparator
from backend.tribute import choose_tribute_card
from main import _derive_exact_move_from_selection


def test_level_card_is_rank_15_when_deriving_user_move():
    five = Card(Suit.CLUBS, Rank.R5, id="C5-0")
    ten = Card(Suit.CLUBS, Rank.R10, id="C10-0")
    move5 = _derive_exact_move_from_selection([five], Rank.R5)
    move10 = _derive_exact_move_from_selection([ten], Rank.R5)
    assert move5["rank"] == 15
    assert move10["rank"] == 10
    assert not Comparator.can_beat(move5, move10)


def test_tribute_picks_level_card_as_biggest():
    five = Card(Suit.CLUBS, Rank.R5, id="C5-0")
    ace = Card(Suit.SPADES, Rank.RA, id="SA-0")
    assert choose_tribute_card([ace, five], level_rank=5).id == "C5-0"
