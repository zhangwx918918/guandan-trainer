import asyncio

from backend import live_coach


class _Card:
    def __init__(self, cid):
        self.id = cid


class _FakeGame:
    def __init__(self):
        self.game_id = "fake-polaris-coach"
        self.seq = 7
        self.players = ("User", "RightBot", "PartnerBot", "LeftBot")
        self.hands = {
            "User": [_Card("H3-0"), _Card("H3-1")],
            "RightBot": [_Card("S4-0")],
            "PartnerBot": [_Card("S5-0")],
            "LeftBot": [_Card("S6-0")],
        }
        self.last_move = {"player": "RightBot", "type": 1, "rank": 3, "desc": "一张3"}
        self.level_rank = 15
        self.history = []
        self.finished_players = []

    def get_legal_moves_for_current_player(self):
        return [
            {"id": 0, "type": 0, "rank": 0, "card_ids": [], "desc": "不出"},
            {"id": 1, "type": 1, "rank": 15, "card_ids": ["H3-0"], "desc": "一张3"},
        ]


def test_polaris_reason_pass_and_bomb():
    game = _FakeGame()
    assert "忍一手" in live_coach._polaris_reason({"type": 0, "desc": "不出"}, game)
    game.last_move = {"player": "PartnerBot", "type": 1, "rank": 3, "desc": "一张3"}
    assert "PASS" in live_coach._polaris_reason({"type": 0, "desc": "不出"}, game)
    game.hands["User"] = [_Card(f"S{i}-0") for i in range(6)]
    assert "炸弹" in live_coach._polaris_reason({"type": 20, "desc": "炸弹", "card_ids": ["a"] * 4}, game)
    game.hands["User"] = [_Card("H3-0"), _Card("H3-1")]
    assert "走完" in live_coach._polaris_reason({"type": 1, "desc": "两张3", "card_ids": ["H3-0", "H3-1"]}, game)


def test_live_advice_prefers_polaris(monkeypatch):
    game = _FakeGame()
    live_coach._live_cache.clear()
    monkeypatch.setattr(live_coach, "_polaris_advice", lambda g, moves: {"id": 1, "reason": "Polaris 推荐"})
    out = asyncio.run(live_coach.build_live_advice(game))
    assert out["source"] == "polaris"
    assert out["move_id"] == 1
    assert out["reason"] == "Polaris 推荐"
