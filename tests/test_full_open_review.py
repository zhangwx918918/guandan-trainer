from backend.ai_client import local_fallback_move
from backend.full_open_review import build_full_open_review
from backend.game_engine import GuandanGame


def _short_replay():
    g = GuandanGame("full-open-review-test")
    g.start_game()
    for _ in range(8):
        if g.state == "finished":
            break
        p = g.players[g.current_turn_index]
        moves = g.get_legal_moves_for_current_player()
        rem = {q: len(g.hands[q]) for q in g.players}
        mid = local_fallback_move(
            p, moves, g.last_move, rem, [c.id for c in g.hands[p]],
            g.history, g.finished_players, level_rank=int(g.level_rank),
        )
        idx = next(i for i, m in enumerate(moves) if int(m["id"]) == int(mid))
        res = g.execute_move(p, idx, moves)
        assert not res.get("error")
    return {
        "game_id": g.game_id,
        "players": list(g.players),
        "initial_hands": {p: list(v) for p, v in g.initial_hands.items()},
        "history": list(g.history),
        "level_rank": int(g.level_rank),
    }


def test_full_open_review_returns_per_player_summary():
    data = _short_replay()
    out = build_full_open_review(data, strength="fast")
    assert out["game_id"] == data["game_id"]
    assert out["total_events"] == len(data["history"])
    assert set(out["players"]) == set(data["players"])
    assert out["evaluated"] > 0
    assert out["decisions"]
    d = out["decisions"][0]
    assert "actual_desc" in d and "recommended_desc" in d
    assert "score_gap" in d and "critical" in d
