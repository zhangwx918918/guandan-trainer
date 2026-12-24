from backend.models import Card, Rank, Suit
from backend.rules import PatternRecognizer, Comparator, CardType
from backend.game_engine import GuandanGame


def _c(suit, rank, n=0):
    return Card(suit, rank, f"{suit.value}{int(rank)}-{n}")


def _moves(hand, level):
    return PatternRecognizer.get_legal_moves(hand, level)


def _single(moves, card_id):
    return next(m for m in moves if m["type"] == CardType.SINGLE and m["card_ids"] == [card_id])


def test_level_five_single_beats_ace():
    hand = [_c(Suit.SPADES, Rank.R5), _c(Suit.SPADES, Rank.RA), _c(Suit.CLUBS, Rank.R2)]
    ms = _moves(hand, Rank.R5)
    five = _single(ms, "S5-0")
    ace = _single(ms, "S14-0")
    two = _single(ms, "C15-0")
    assert five["rank"] == 15
    assert ace["rank"] == 14
    assert two["rank"] == 2
    assert Comparator.can_beat(ace, five)
    assert Comparator.can_beat(two, five) is True
    assert Comparator.can_beat(five, two) is False
    assert Comparator.can_beat(two, ace) is True
    assert Comparator.can_beat(ace, two) is False


def test_level_five_heart_five_is_wild_single():
    hand = [_c(Suit.HEARTS, Rank.R5), _c(Suit.SPADES, Rank.R5)]
    ms = _moves(hand, Rank.R5)
    wild_single = _single(ms, "H5-0")
    assert wild_single["rank"] == 15
    # 红桃5不再作为普通5出现在自然牌单张里；普通黑桃5仍在
    assert _single(ms, "S5-0")["rank"] == 15


def test_level_five_pair_beats_pair_ace():
    hand = [_c(Suit.SPADES, Rank.R5), _c(Suit.CLUBS, Rank.R5),
            _c(Suit.SPADES, Rank.RA), _c(Suit.CLUBS, Rank.RA)]
    ms = _moves(hand, Rank.R5)
    pair5 = next(m for m in ms if m["type"] == CardType.PAIR and m["card_ids"] == ["S5-0", "C5-0"])
    pairA = next(m for m in ms if m["type"] == CardType.PAIR and m["card_ids"] == ["S14-0", "C14-0"])
    assert Comparator.can_beat(pairA, pair5)
    assert Comparator.can_beat(pair5, pairA) is False


def test_level_five_wild_can_form_pair_with_ace():
    hand = [_c(Suit.HEARTS, Rank.R5), _c(Suit.SPADES, Rank.RA)]
    ms = _moves(hand, Rank.R5)
    pair = next(m for m in ms if m["type"] == CardType.PAIR)
    assert set(pair["card_ids"]) == {"H5-0", "S14-0"}
    assert pair["rank"] == 14


def test_level_five_bomb_rank_beats_ace_bomb():
    hand = [_c(Suit.SPADES, Rank.R5, 0), _c(Suit.CLUBS, Rank.R5, 1), _c(Suit.DIAMONDS, Rank.R5, 2), _c(Suit.HEARTS, Rank.R5, 3),
            _c(Suit.SPADES, Rank.RA, 4), _c(Suit.CLUBS, Rank.RA, 5), _c(Suit.DIAMONDS, Rank.RA, 6), _c(Suit.HEARTS, Rank.RA, 7)]
    ms = _moves(hand, Rank.R5)
    bomb5 = next(m for m in ms if m["type"] == CardType.BOMB_4 and m["rank"] == 15)
    bombA = next(m for m in ms if m["type"] == CardType.BOMB_4 and m["rank"] == 14)
    assert Comparator.can_beat(bombA, bomb5)
    assert Comparator.can_beat(bomb5, bombA) is False


def test_level_seven_straights_use_natural_cards():
    hand = [_c(Suit.SPADES, r) for r in (Rank.R3, Rank.R4, Rank.R5, Rank.R6, Rank.R7)]
    ms = _moves(hand, Rank.R7)
    straight = next(m for m in ms if m["type"] == CardType.STRAIGHT and m["rank"] == 7)
    assert len(straight["card_ids"]) == 5


def test_engine_uses_dynamic_level_rank():
    game = GuandanGame("dynamic-level-test")
    game.start_game(previous_level_state={
        "levels": {"A": 3, "B": 0},
        "labels": {"A": "5", "B": "2"},
        "current_level": 3,
        "current_label": "5",
    })
    assert game.level_rank == Rank.R5
    moves = game.get_legal_moves_for_current_player()
    assert moves
    assert game.level_state["current_label"] == "5"
