from backend.upgrade import compute_upgrade, default_level_state


def test_default_levels():
    st = default_level_state()
    assert st["labels"] == {"A": "2", "B": "2"}
    assert st["current_label"] == "2"


def test_double_win_adds_three_levels():
    st = compute_upgrade({"rank_order": ["User", "PartnerBot", "RightBot", "LeftBot"]})
    assert st["last_winner"] == "A"
    assert st["last_promotion"] == 3
    assert st["labels"]["A"] == "5"
    assert st["current_label"] == "5"


def test_single_win_adds_two_and_one_four_adds_one():
    st = compute_upgrade({"rank_order": ["User", "RightBot", "PartnerBot", "LeftBot"]})
    assert st["last_promotion"] == 2
    assert st["labels"]["A"] == "4"

    st = compute_upgrade({"rank_order": ["User", "RightBot", "LeftBot", "PartnerBot"]})
    assert st["last_promotion"] == 1
    assert st["labels"]["A"] == "3"


def test_pass_a_requires_not_last_teammate():
    prev = default_level_state()
    prev["levels"] = {"A": 12, "B": 5}
    st = compute_upgrade({"rank_order": ["User", "RightBot", "LeftBot", "PartnerBot"]}, prev)
    assert st["labels"]["A"] == "A"
    assert st["match_over"] is False

    st = compute_upgrade({"rank_order": ["User", "PartnerBot", "RightBot", "LeftBot"]}, prev)
    assert st["match_over"] is True
    assert st["match_winner"] == "A"


def test_level_state_is_inherited():
    st = default_level_state()
    st["levels"] = {"A": 6, "B": 2}
    st["labels"] = {"A": "8", "B": "4"}
    st["current_level"] = 6
    st["current_label"] = "8"
    nxt = compute_upgrade({"rank_order": ["RightBot", "User", "LeftBot", "PartnerBot"]}, st)
    assert nxt["labels"]["B"] == "6"
    assert nxt["labels"]["A"] == "8"
    assert nxt["current_label"] == "6"
