from backend import ai_client, llm_config


def test_script_models_map_to_three_levels(monkeypatch):
    monkeypatch.setattr(llm_config, "_model_overrides", {
        "RightBot": "local-script-beginner",
        "LeftBot": "local-script",
        "PartnerBot": "local-script-advanced",
    })
    assert llm_config.is_script_bot("RightBot") is True
    assert llm_config.get_script_level("RightBot") == "beginner"
    assert llm_config.get_script_level("LeftBot") == "intermediate"
    assert llm_config.get_script_level("PartnerBot") == "advanced"


def test_local_fallback_uses_level_strength(monkeypatch):
    seen = {}
    def fake_core(role, valid_moves, last_move=None, remaining_counts=None,
                  hand_cards=None, history=None, finished_players=None, strength=None):
        seen[role] = strength
        return 0
    monkeypatch.setattr(ai_client, "_local_fallback_move_core", fake_core)
    monkeypatch.setattr(llm_config, "_model_overrides", {
        "RightBot": "local-script-beginner",
        "LeftBot": "local-script",
        "PartnerBot": "local-script-advanced",
    })
    for role in ("RightBot", "LeftBot", "PartnerBot"):
        ai_client.local_fallback_move(role, [{"id": 0, "type": 0}], hand_cards=[], history=[])
    assert seen == {"RightBot": "fast", "LeftBot": "strong", "PartnerBot": "max"}
