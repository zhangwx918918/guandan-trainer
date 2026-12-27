import pytest

from backend.game_engine import GuandanGame
from backend.polaris import polaris


def test_polaris_full_open_uses_known_hands():
    game = GuandanGame("polaris-full-open-test")
    game.start_game()
    role = game.players[game.current_turn_index]
    moves = game.get_legal_moves_for_current_player()
    known = {p: [c.id for c in game.hands[p]] for p in game.players}
    explain = {}
    move_id = polaris.choose_move(
        role,
        moves,
        last_move=game.last_move,
        remaining_counts={p: len(game.hands[p]) for p in game.players},
        hand_cards=[c.id for c in game.hands[role]],
        history=game.history,
        finished_players=game.finished_players,
        strength="strong",
        level_rank=int(game.level_rank),
        known_hands=known,
        full_open=True,
        explain=explain,
    )
    assert any(int(m["id"]) == int(move_id) for m in moves)
    assert explain.get("full_open") is True
    assert explain.get("complete") is True


def test_polaris_full_open_rejects_wrong_known_hand_size():
    game = GuandanGame("polaris-full-open-bad-test")
    game.start_game()
    role = game.players[game.current_turn_index]
    moves = game.get_legal_moves_for_current_player()
    known = {p: [c.id for c in game.hands[p]] for p in game.players}
    other = next(p for p in game.players if p != role)
    known[other] = known[other][:-1]
    with pytest.raises(ValueError):
        polaris.choose_move(
            role, moves, remaining_counts={p: len(game.hands[p]) for p in game.players},
            hand_cards=[c.id for c in game.hands[role]], history=game.history,
            finished_players=game.finished_players, strength="fast",
            level_rank=int(game.level_rank), known_hands=known, full_open=True,
        )
