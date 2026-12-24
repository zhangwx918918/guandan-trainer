"""Regression: every seat must recognize its real teammate.

The old mapping for User resolved to LeftBot (an opponent), so User did not
yield to PartnerBot. These tests exercise all four seats through the public
local_fallback_move rule path.
"""
import pytest

from backend.ai_client import local_fallback_move, teammate_of


@pytest.mark.parametrize(
    "role,teammate",
    [
        ("User", "PartnerBot"),
        ("PartnerBot", "User"),
        ("RightBot", "LeftBot"),
        ("LeftBot", "RightBot"),
    ],
)
def test_teammate_mapping(role, teammate):
    assert teammate_of(role) == teammate


@pytest.mark.parametrize(
    "role,teammate",
    [
        ("User", "PartnerBot"),
        ("PartnerBot", "User"),
        ("RightBot", "LeftBot"),
        ("LeftBot", "RightBot"),
    ],
)
def test_yields_when_teammate_is_current_leader(role, teammate):
    moves = [
        {"id": 0, "type": 0, "rank": 0, "desc": "PASS", "card_ids": []},
        {"id": 1, "type": 1, "rank": 5, "desc": "单张5", "card_ids": ["C5-0"]},
    ]
    last_move = {
        "player": teammate,
        "type": 1,
        "rank": 3,
        "desc": "单张3",
        "card_ids": ["S3-0"],
    }
    remaining = {"User": 11, "RightBot": 11, "PartnerBot": 11, "LeftBot": 11}
    remaining[role] = 8
    remaining[teammate] = 8

    selected = local_fallback_move(role, moves, last_move, remaining, None)
    assert selected == 0, f"{role} should PASS to teammate {teammate}"


def test_user_does_not_yield_to_opponent_by_default():
    moves = [
        {"id": 0, "type": 0, "rank": 0, "desc": "PASS", "card_ids": []},
        {"id": 1, "type": 1, "rank": 5, "desc": "单张5", "card_ids": ["C5-0"]},
    ]
    last_move = {
        "player": "RightBot",
        "type": 1,
        "rank": 3,
        "desc": "单张3",
        "card_ids": ["S3-0"],
    }
    remaining = {"User": 10, "RightBot": 10, "PartnerBot": 10, "LeftBot": 10}

    selected = local_fallback_move("User", moves, last_move, remaining, None)
    assert selected == 1, "User should not treat RightBot as teammate"
