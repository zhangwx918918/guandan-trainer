"""Unit tests for local strategy v2's follow-phase scoring."""
from backend.local_strategy_v2 import (
    choose_local_move_v2,
    hand_features,
    hidden_counts,
    would_win,
)


def _pass():
    return {"id": 0, "type": 0, "rank": 0, "desc": "PASS", "card_ids": []}


def _single(cid="C5-0", rank=5, mid=1):
    return {"id": mid, "type": 1, "rank": rank, "desc": f"单张{rank}", "card_ids": [cid]}


def _last(player="LeftBot", rank=4, cid="S4-0"):
    return {"player": player, "type": 1, "rank": rank, "desc": f"单张{rank}", "card_ids": [cid]}


def test_hand_features_basic_structure():
    f = hand_features(("H3-0", "D3-1", "S4-0", "C5-0", "H15-0"))
    assert f["cards"] == 5
    assert f["wild_cards"] == 1
    assert f["pairs"] == 1
    assert f["singletons"] == 3


def test_yields_to_real_teammate_without_danger():
    moves = [_pass(), _single()]
    remaining = {"User": 10, "RightBot": 10, "PartnerBot": 8, "LeftBot": 10}
    sel = choose_local_move_v2(
        "User", moves, _last(player="PartnerBot"), remaining, ["C5-0", "C6-0"]
    )
    assert sel == 0


def test_takes_finish_over_pass():
    moves = [_pass(), _single()]
    remaining = {"User": 10, "RightBot": 10, "PartnerBot": 10, "LeftBot": 10}
    sel = choose_local_move_v2(
        "User", moves, _last(player="LeftBot"), remaining, ["C5-0"]
    )
    assert sel == 1


def test_card_counting_excludes_own_and_played_cards():
    hidden = hidden_counts(
        [{"action": "PLAY", "cards": ["D3-0"]}],
        ["H3-0"],
    )
    assert hidden[3] == 6  # 8 copies - own 1 - played 1


def test_would_win_single_and_bomb():
    assert would_win(
        {"type": 1, "rank": 14, "card_ids": ["HA-0"]},
        {15: 1},
    ) is False
    assert would_win(
        {"type": 1, "rank": 14, "card_ids": ["HA-0"]},
        {13: 1},
    ) is True
    assert would_win(
        {"type": 20, "rank": 9, "card_ids": ["C9-0", "D9-0", "H9-0", "S9-0"]},
        {10: 4},
    ) is False
    assert would_win(
        {"type": 20, "rank": 9, "card_ids": ["C9-0", "D9-0", "H9-0", "S9-0"]},
        {10: 3},
    ) is True


def test_prefers_single_over_breaking_bomb():
    bomb = {
        "id": 2,
        "type": 20,
        "rank": 9,
        "desc": "4张9炸",
        "card_ids": ["C9-0", "D9-0", "H9-0", "S9-0"],
    }
    moves = [_pass(), _single(), bomb]
    remaining = {"User": 10, "RightBot": 10, "PartnerBot": 10, "LeftBot": 10}
    sel = choose_local_move_v2(
        "User", moves, _last(player="LeftBot"), remaining,
        ["C5-0", "C9-0", "D9-0", "H9-0", "S9-0"],
    )
    assert sel == 1
