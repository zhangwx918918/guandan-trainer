from backend.local_memory import is_top_single, played_counts, unseen_counts


def test_unseen_counts_excludes_hand_and_played():
    hand = ["S3-0", "S15-1"]
    history = [{"action": "PLAY", "cards": ["S4-0", "D4-0"]}]
    unseen = unseen_counts(hand, history)
    assert unseen[3] == 7
    assert unseen[4] == 6
    assert unseen[15] == 7
    assert unseen[20] == 2


def test_played_counts_ignores_pass_and_unknown_cards():
    history = [
        {"action": "PASS"},
        {"action": "PLAY", "cards": ["S3-0", "not-a-card"]},
    ]
    assert played_counts(history) == {3: 1}


def test_top_single_uses_unseen_higher_cards():
    hand = ["S3-0", "S4-0", "S5-0", "S6-0", "S7-0"]
    assert is_top_single(7, hand, []) is False
    # 大王/小王被自己或已打出后，7 才能称为顶单（在 2 副牌假设下）
    history = [
        {"action": "PLAY", "cards": ["J20-0", "J21-0"]},
    ]
    assert is_top_single(15, hand, history) is False  # 15 仍有 8 张未见
