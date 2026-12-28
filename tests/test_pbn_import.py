import pytest

from backend.game_engine import GuandanGame
from backend.ai_client import local_fallback_move
from backend.pbn_export import to_pbn
from backend.pbn_import import import_pbn


def _short_data():
    g = GuandanGame("pbn-import-test")
    g.start_game()
    for _ in range(6):
        if g.state == "finished":
            break
        p = g.players[g.current_turn_index]
        moves = g.get_legal_moves_for_current_player()
        rem = {q: len(g.hands[q]) for q in g.players}
        mid = local_fallback_move(p, moves, g.last_move, rem, [c.id for c in g.hands[p]],
                                  g.history, g.finished_players, level_rank=int(g.level_rank))
        idx = next(i for i, m in enumerate(moves) if int(m["id"]) == int(mid))
        g.execute_move(p, idx, moves)
    return {
        "game_id": g.game_id,
        "players": list(g.players),
        "initial_hands": {p: list(v) for p, v in g.initial_hands.items()},
        "history": list(g.history),
        "result": g.final_result or {},
        "winner_order": list(g.finished_players),
        "level_rank": int(g.level_rank),
    }


def test_pbn_roundtrip_initial_hands_and_history():
    data = _short_data()
    text = to_pbn(data)
    imported = import_pbn(text)
    assert imported["game_id"] == data["game_id"]
    assert {p: set(v) for p, v in imported["initial_hands"].items()} == {
        p: set(v) for p, v in data["initial_hands"].items()
    }
    assert imported["level_rank"] == data["level_rank"]
    assert len(imported["history"]) == len(data["history"])


def test_pbn_import_rejects_missing_deal():
    with pytest.raises(ValueError):
        import_pbn('[Event "x"]\n[Play "S:D3-1"]\n')
