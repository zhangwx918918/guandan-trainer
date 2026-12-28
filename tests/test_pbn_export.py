from backend.pbn_export import to_pbn


def test_pbn_export_has_bridge_style_tags_and_guandan_fields():
    data = {
        "game_id": "test-pbn-1",
        "players": ["User", "RightBot", "PartnerBot", "LeftBot"],
        "initial_hands": {
            "User": ["D3-1", "H3-1"],
            "RightBot": ["S4-0"],
            "PartnerBot": ["C5-0"],
            "LeftBot": ["S6-1"],
        },
        "level_rank": 15,
        "history": [
            {"player": "User", "action": "PLAY", "cards": ["D3-1"], "desc": "一张3"},
            {"player": "RightBot", "action": "PASS"},
            {"player": "PartnerBot", "action": "PASS"},
            {"player": "LeftBot", "action": "PASS"},
            {"action": "ROUND_END", "winner": "User", "finished": []},
        ],
        "result": {
            "scores": {"User": 300, "PartnerBot": 300, "RightBot": -300, "LeftBot": -300},
            "rank_order": ["User", "PartnerBot"],
            "info": {"type": "双游"},
        },
        "winner_order": ["User", "PartnerBot"],
    }
    text = to_pbn(data, saved_at=1767225600)
    assert "[Event \"Guandan Trainer\"]" in text
    assert "[North \"PartnerBot\"]" in text
    assert "[South \"User\"]" in text
    assert "[Deal \"" in text and "S: H3-1 D3-1" in text
    assert "[GuandanLevel \"2\"]" in text
    assert "[GuandanLevelRank \"15\"]" in text
    assert "[Play \"" in text and "S:D3-1" in text and "E:PASS" in text
    assert "ROUND_END(S)" in text
    assert "[Result \"NS +600 : EW -600 (双游)\"]" in text
