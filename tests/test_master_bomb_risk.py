from backend.local_memory import card_rank
from backend.guandan_master_bot import GameTracker, PLAYERS
from benchmarks.phase1_local_baseline import make_deck


def _tracker(hand):
    return GameTracker(
        role="User",
        hand_cards=hand,
        history=[],
        remaining_counts={p: 27 for p in PLAYERS},
        finished_players=[],
    )


def test_opponent_bomb_risk_higher_when_own_hand_has_no_fives():
    all_ids = [c.id for c in make_deck()]
    no5 = [cid for cid in all_ids if card_rank(cid) != 5][:27]
    fives = [cid for cid in all_ids if card_rank(cid) == 5][:4]
    with5 = no5[:23] + fives
    t_no5 = _tracker(no5)
    t_with5 = _tracker(with5)
    assert t_no5.exact_unseen_ok and t_with5.exact_unseen_ok
    assert t_no5.opponent_bomb_risk("RightBot") > t_with5.opponent_bomb_risk("RightBot") > 0


def test_opponent_bomb_risk_is_bounded():
    all_ids = [c.id for c in make_deck()]
    hand = all_ids[:27]
    risk = _tracker(hand).opponent_bomb_risk("RightBot")
    assert 0.0 <= risk <= 1.0
