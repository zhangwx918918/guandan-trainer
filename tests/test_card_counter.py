from types import SimpleNamespace

from backend.models import Card, Rank, Suit
from backend.card_counter import build_card_count


def _c(card_id):
    prefix, _, n = card_id.partition("-")
    suit = Suit(prefix[0])
    rank = Rank(int(prefix[1:]))
    return Card(suit, rank, card_id)


def _game(level_rank, mine_ids, played_ids):
    hands = {
        "User": [_c(x) for x in mine_ids],
        "RightBot": [],
        "PartnerBot": [],
        "LeftBot": [],
    }
    history = [{"action": "PLAY", "player": "RightBot", "cards": played_ids}] if played_ids else []
    return SimpleNamespace(hands=hands, history=history, level_rank=Rank(level_rank))


def test_card_count_separates_wild_and_level_card():
    game = _game(15, ["H15-0", "S15-1", "S3-0"], ["H15-1", "C15-2", "S14-0"])
    data = build_card_count(game)
    rows = {r["label"]: r for r in data["rows"]}
    assert "红配" in rows and "级牌2" in rows
    assert rows["红配"]["total"] == 2
    assert rows["红配"]["mine"] == 1
    assert rows["红配"]["played"] == 1
    assert rows["红配"]["outside"] == 0
    assert rows["级牌2"]["total"] == 6
    assert rows["级牌2"]["mine"] == 1
    assert rows["级牌2"]["played"] == 1
    assert rows["级牌2"]["outside"] == 4
    assert rows["A"]["outside"] == 7
    assert data["remaining_outside_total"] == 108 - 3 - 3


def test_card_count_follows_dynamic_level_five():
    game = _game(5, ["H5-0", "S5-1", "C3-0"], ["H5-1", "D5-2", "S15-0"])
    data = build_card_count(game)
    rows = {r["label"]: r for r in data["rows"]}
    assert "红配" in rows and "级牌5" in rows
    assert rows["红配"]["total"] == 2
    assert rows["红配"]["mine"] == 1
    assert rows["红配"]["played"] == 1
    assert rows["红配"]["outside"] == 0
    assert rows["级牌5"]["total"] == 6
    assert rows["级牌5"]["mine"] == 1
    assert rows["级牌5"]["played"] == 1
    assert rows["级牌5"]["outside"] == 4
    # 非级牌 2 是普通点数，仍按 8 张记
    assert rows["2"]["total"] == 8
    assert rows["2"]["played"] == 1
    assert rows["2"]["outside"] == 7
