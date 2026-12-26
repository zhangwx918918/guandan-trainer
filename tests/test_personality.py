from backend.personality import apply_personality


def _m(mid, mtype, rank, card_ids=None):
    return {"id": mid, "type": mtype, "rank": rank, "card_ids": card_ids or [str(mid)], "desc": ""}


def test_aggressive_rightbot_bombs_when_opponent_low():
    moves = [
        _m(0, 0, 0, []),
        _m(1, 1, 9),
        _m(2, 20, 6, ["1", "2", "3", "4"]),
    ]
    last = {"type": 1, "rank": 8, "player": "User"}
    remaining = {"User": 4, "PartnerBot": 15, "RightBot": 20, "LeftBot": 20}
    assert apply_personality("RightBot", 0, moves, last, remaining) == 2


def test_conservative_leftbot_saves_bomb_early():
    moves = [
        _m(0, 0, 0, []),
        _m(1, 1, 8),
        _m(2, 20, 6, ["1", "2", "3", "4"]),
    ]
    last = {"type": 1, "rank": 7, "player": "User"}
    remaining = {"User": 18, "PartnerBot": 18, "RightBot": 18, "LeftBot": 20}
    assert apply_personality("LeftBot", 2, moves, last, remaining) == 1


def test_cooperative_partner_passes_after_user():
    moves = [
        _m(0, 0, 0, []),
        _m(1, 1, 10),
    ]
    last = {"type": 1, "rank": 9, "player": "User"}
    remaining = {"User": 12, "PartnerBot": 20, "RightBot": 15, "LeftBot": 15}
    assert apply_personality("PartnerBot", 1, moves, last, remaining) == 0


def test_conservative_leads_small_instead_of_high():
    moves = [
        _m(1, 1, 7),
        _m(2, 1, 14),
    ]
    remaining = {"User": 18, "PartnerBot": 18, "RightBot": 18, "LeftBot": 20}
    assert apply_personality("LeftBot", 2, moves, None, remaining) == 1


def test_control_rightbot_leads_high_when_next_opponent_low():
    moves = [
        _m(1, 1, 5),
        _m(2, 1, 14),
    ]
    remaining = {"User": 18, "PartnerBot": 4, "RightBot": 20, "LeftBot": 20}
    assert apply_personality("RightBot", 1, moves, None, remaining) == 2


def test_calculation_leftbot_avoids_rank_with_more_unseen():
    moves = [
        _m(1, 1, 7),
        _m(2, 1, 9),
    ]
    remaining = {"User": 18, "PartnerBot": 18, "RightBot": 18, "LeftBot": 20}
    history = [{"action": "PLAY", "cards": ["S9-0", "S9-1", "S9-2", "S9-3"]}]
    hand = ["S7-0", "S9-4"]
    assert apply_personality("LeftBot", 1, moves, None, remaining,
                             history=history, hand_cards=hand) == 2


def test_big_picture_partner_feeds_when_teammate_has_one_card():
    moves = [
        _m(1, 1, 5),
        _m(2, 1, 14),
    ]
    remaining = {"User": 1, "PartnerBot": 20, "RightBot": 15, "LeftBot": 15}
    assert apply_personality("PartnerBot", 2, moves, None, remaining) == 1


def test_beginner_mistake_never_picks_bomb_and_keeps_winning_move():
    from backend.personality import apply_beginner_mistake
    class R:
        def random(self):
            return 0.0
    moves = [
        _m(1, 1, 5),
        _m(2, 20, 6, ["1", "2", "3", "4"]),
        _m(3, 1, 8),
    ]
    assert apply_beginner_mistake("RightBot", 1, moves, rng=R()) == 1
    # 能一手走完时不犯低级错误
    assert apply_beginner_mistake("RightBot", 1, moves, hand_cards=["a", "b"], rng=R()) == 1
