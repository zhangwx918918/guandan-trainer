"""全明手复盘：用 Polaris full_open 对每个决策点给出参考牌，和实际出牌对照。

注意：这是“Polaris 全明手参考线”，不是数学上的全局最优；偏离不等于一定错。
"""
from __future__ import annotations

import logging
import os

from backend.game_engine import GuandanGame
from backend.models import Card, Rank, Suit
from backend.polaris import polaris

log = logging.getLogger(__name__)
CRITICAL_GAP = float(os.getenv("FULL_OPEN_CRITICAL_GAP", "1.0"))
STRENGTH = os.getenv("FULL_OPEN_STRENGTH", "max")


class _ReplayGame(GuandanGame):
    def save_history(self):  # 复盘重放不写 history 文件
        pass


def _card_from_id(cid: str) -> Card:
    suit = cid[0]
    rank = int(cid[1:].split("-")[0])
    return Card(Suit(suit), Rank(rank), id=cid)


def _find_move(moves, action, cards):
    if action == "PASS":
        return next((i for i, m in enumerate(moves) if int(m.get("type") or 0) == 0), None)
    wanted = set(cards or [])
    return next((i for i, m in enumerate(moves) if set(m.get("card_ids") or []) == wanted), None)


def _score(explain, idx):
    try:
        return float(explain["choices"][idx][0])
    except (KeyError, IndexError, TypeError, ValueError):
        return 0.0


def _init_replay_game(data):
    game = _ReplayGame(str(data.get("game_id") or "replay"))
    game.players = list(data.get("players") or ["User", "RightBot", "PartnerBot", "LeftBot"])
    game.hands = {
        p: [_card_from_id(cid) for cid in data["initial_hands"].get(p, [])]
        for p in game.players
    }
    game.initial_hands = {p: list(v) for p, v in data.get("initial_hands", {}).items()}
    level = int(data.get("level_rank") or 15)
    game.level_rank = Rank(2 if level == 2 else level)
    game.state = "playing"
    game.history = []
    game.last_move = None
    game.last_move_player_idx = -1
    game.pass_count = 0
    game.finished_players = []
    game.score_manager = type(game.score_manager)()
    first = next((e for e in data.get("history", []) if e.get("player")), None)
    game.current_turn_index = game.players.index(first["player"]) if first else 0
    return game


def build_full_open_review(data: dict, strength: str | None = None) -> dict:
    strength = strength or STRENGTH
    history = list(data.get("history") or [])
    game = _init_replay_game(data)
    players = game.players
    per = {p: {"decisions": 0, "deviations": 0, "critical": 0, "score_loss": 0.0} for p in players}
    decisions = []
    skipped = 0
    old_level = logging.getLogger("guandan.game_engine").level
    logging.getLogger("guandan.game_engine").setLevel(logging.WARNING)
    try:
        i = 0
        while i < len(history):
            ev = history[i]
            action = ev.get("action")
            if action == "ROUND_END":
                i += 1
                continue
            role = ev.get("player")
            if role != game.players[game.current_turn_index]:
                skipped += 1
                break
            moves = game.get_legal_moves_for_current_player()
            actual_idx = _find_move(moves, action, ev.get("cards"))
            if actual_idx is None:
                skipped += 1
                break
            if len(moves) > 1:
                known = {p: [c.id for c in game.hands[p]] for p in players}
                explain = {}
                try:
                    rec_id = polaris.choose_move(
                        role,
                        moves,
                        last_move=game.last_move,
                        remaining_counts={p: len(game.hands[p]) for p in players},
                        hand_cards=[c.id for c in game.hands[role]],
                        history=game.history,
                        finished_players=game.finished_players,
                        strength=strength,
                        level_rank=int(game.level_rank),
                        known_hands=known,
                        full_open=True,
                        explain=explain,
                    )
                    rec_idx = next((j for j, m in enumerate(moves) if int(m["id"]) == int(rec_id)), None)
                    if rec_idx is not None:
                        same = rec_idx == actual_idx
                        gap = 0.0 if same else max(0.0, _score(explain, rec_idx) - _score(explain, actual_idx))
                        critical = (not same) and gap >= CRITICAL_GAP
                        p = per[role]
                        p["decisions"] += 1
                        if not same:
                            p["deviations"] += 1
                            p["score_loss"] += gap
                        if critical:
                            p["critical"] += 1
                        actual_mv = moves[actual_idx]
                        rec_mv = moves[rec_idx]
                        decisions.append({
                            "event_index": i,
                            "player": role,
                            "action": action,
                            "actual_desc": actual_mv.get("desc") or ev.get("desc") or "",
                            "actual_cards": list(actual_mv.get("card_ids") or []),
                            "recommended_desc": rec_mv.get("desc") or "",
                            "recommended_cards": list(rec_mv.get("card_ids") or []),
                            "same": same,
                            "score_gap": round(gap, 3),
                            "critical": critical,
                            "level_rank": int(game.level_rank),
                            "hand_counts": {q: len(game.hands[q]) for q in players},
                        })
                except Exception as exc:  # noqa: BLE001
                    log.warning("[FullOpenReview] 决策 %s 评估失败: %s", i, exc)
                    skipped += 1
            res = game.execute_move(role, actual_idx, moves)
            if isinstance(res, dict) and res.get("error"):
                skipped += 1
                break
            i += 1
            if (i < len(history) and history[i].get("action") == "ROUND_END"
                    and game.history and game.history[-1].get("action") == "ROUND_END"):
                i += 1
    finally:
        logging.getLogger("guandan.game_engine").setLevel(old_level)

    ranking = sorted(
        [p for p in players if per[p]["decisions"] > 0],
        key=lambda p: (-per[p]["critical"], -per[p]["deviations"], -per[p]["score_loss"], players.index(p)),
    )
    return {
        "game_id": data.get("game_id"),
        "level_rank": int(game.level_rank),
        "strength": strength,
        "total_events": len(history),
        "evaluated": len(decisions),
        "skipped": skipped,
        "note": "参考线由 Polaris 全明手生成；与参考牌不同不一定是错，优先看 critical / score_gap。",
        "players": per,
        "ranking": ranking,
        "worst_player": ranking[0] if ranking else None,
        "decisions": decisions,
        "final_finished": list(game.finished_players),
    }
