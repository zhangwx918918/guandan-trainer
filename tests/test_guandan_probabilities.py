from backend.guandan_probabilities import (
    any_opp_bomb_probability,
    bomb_probability_for_rank,
    hypergeom_at_least,
    straight_key_remaining,
)


def test_hypergeom_basic():
    assert hypergeom_at_least(8, 8, 8, 4) == 1.0
    assert hypergeom_at_least(8, 0, 8, 4) == 0.0
    assert hypergeom_at_least(81, 8, 27, 4) > 0.2
    assert hypergeom_at_least(81, 8, 27, 4) < 0.35


def test_bomb_risk_increases_when_rank_is_absent():
    empty_hand_unseen = {5: 8, 6: 8, 7: 8}
    some_hand_unseen = {5: 5, 6: 8, 7: 8}
    empty = bomb_probability_for_rank(empty_hand_unseen, 81, 27, 5, wilds=0)
    some = bomb_probability_for_rank(some_hand_unseen, 81, 27, 5, wilds=0)
    assert empty > some > 0


def test_any_opp_bomb_probability_bounds():
    unseen = {3: 8, 4: 8, 5: 8, 6: 8, 7: 8, 8: 8, 9: 8, 10: 8, 11: 8, 12: 8, 13: 8, 14: 8, 15: 8}
    p = any_opp_bomb_probability(unseen, 81, 27, wilds=0)
    assert 0.0 <= p <= 1.0
    assert p > 0.0


def test_straight_key_remaining():
    assert straight_key_remaining({5: 2, 10: 6}) == {"5": 2, "10": 6}
    assert straight_key_remaining({}) == {"5": 0, "10": 0}
