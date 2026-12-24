#!/usr/bin/env python3
"""Phase 1 benchmark: current local-script vs random / legacy baselines.

Scope:
- Fixed, reproducible deals (seeded shuffle) — no SystemRandom.
- Rotate the four hands across the four seats.
- Swap which team (Team A = User+PartnerBot, Team B = RightBot+LeftBot)
  plays the candidate policy, so each deal is scored on both sides.
- Only calls the existing policies; does not modify strategy, coach, or UI.
- No history files are written (game.save_history is disabled for benchmark).

Policies:
- local_script: current `local_fallback_move(..., hand_cards=<ids>)`.
- legacy_no_hand_opt: current `local_fallback_move(..., hand_cards=None)`
  (isolates the hand-optimization lead path; rest of the rules unchanged).
- random: uniform choice from all legal moves (including PASS when following).

Metrics:
- candidate win rate; signed final score; signed base score / upgrade levels
  (base 300=双游, 200=一三游, 100=单游; upgrade levels = base/100);
- candidate team remaining cards at game end;
- per-decision time (ms) for candidate and opponent;
- invalid selections, policy exceptions, unfinished games;
- breakdown by hand rotation and team orientation.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

os.environ.setdefault("GUANDAN_LOG_LEVEL", "ERROR")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.ai_client import local_fallback_move  # noqa: E402
from backend.game_engine import GuandanGame  # noqa: E402
from backend.models import Card, Rank, Suit  # noqa: E402
from backend.scoring import ScoreManager  # noqa: E402

PLAYERS = ["User", "RightBot", "PartnerBot", "LeftBot"]
TEAM_A = ("User", "PartnerBot")
TEAM_B = ("RightBot", "LeftBot")
CANDIDATE = "local_script"
CANDIDATE_POLICIES = {"local_script", "local_script_v2", "local_script_v3"}
_MASTER_BOT_MODULE = None


def _load_master_bot():
    """按需加载外部的 guandan_master_bot.py，作为额外对手。"""
    global _MASTER_BOT_MODULE
    if _MASTER_BOT_MODULE is not None:
        return _MASTER_BOT_MODULE
    import importlib.util

    candidates = []
    env_path = os.environ.get("GUANDAN_MASTER_BOT_PATH")
    if env_path:
        candidates.append(Path(env_path))
    candidates.extend([
        ROOT / "benchmarks" / "opponents" / "guandan_master_bot.py",
        ROOT.parent / "guandan_master_bot_package" / "guandan_master_bot" / "guandan_master_bot.py",
    ])
    path = next((p for p in candidates if p.exists()), None)
    if path is None:
        raise FileNotFoundError("guandan_master_bot.py not found; set GUANDAN_MASTER_BOT_PATH")
    spec = importlib.util.spec_from_file_location("guandan_master_bot_external", str(path))
    module = importlib.util.module_from_spec(spec)
    sys.modules["guandan_master_bot_external"] = module
    spec.loader.exec_module(module)
    _MASTER_BOT_MODULE = module
    return module


def make_deck() -> list[Card]:
    """Build the same two-deck set as GuandanGame.start_game()."""
    deck: list[Card] = []
    for deck_idx in range(2):
        for suit in [Suit.HEARTS, Suit.DIAMONDS, Suit.CLUBS, Suit.SPADES]:
            for rank in Rank:
                if rank >= Rank.R_SMALL:
                    continue
                deck.append(Card(suit, rank, f"{suit.value}{rank.value}-{deck_idx}"))
        deck.append(Card(Suit.JOKER, Rank.R_SMALL, f"J20-{deck_idx}"))
        deck.append(Card(Suit.JOKER, Rank.R_BIG, f"J21-{deck_idx}"))
    return deck


def fixed_hands(seed: int, rotation: int) -> dict[str, list[Card]]:
    """Shuffle with a seed and rotate the four hands across the four seats."""
    deck = make_deck()
    random.Random(seed).shuffle(deck)
    base = {
        PLAYERS[i]: sorted(deck[i * 27 : (i + 1) * 27], key=lambda c: c.rank)
        for i in range(4)
    }
    rotation %= 4
    if rotation == 0:
        return base
    return {
        PLAYERS[(i + rotation) % 4]: base[PLAYERS[i]]
        for i in range(4)
    }


def prepare_game(game_id: str, hands: dict[str, list[Card]]) -> GuandanGame:
    """Create a game and install the fixed deal, bypassing start_game's shuffle."""
    game = GuandanGame(game_id)
    game.start_game()  # initializes fields / clears AI contexts
    game.hands = {p: list(hands[p]) for p in PLAYERS}
    game.initial_hands = {p: [c.id for c in hands[p]] for p in PLAYERS}
    game.played_big_cards = {
        p: {"aces": 0, "twos": 0, "small_joker": 0, "big_joker": 0, "bombs": []}
        for p in PLAYERS
    }
    game.history = []
    game.last_move = None
    game.last_move_player_idx = -1
    game.pass_count = 0
    game.finished_players = []
    game.final_result = None
    game.score_applied = False
    game.score_manager = ScoreManager()
    game.state = "playing"
    game.current_turn_index = game._find_starter_idx()
    game._update_analysis_snapshot()
    # The engine normally writes history/ on finish; keep benchmark side-effect free.
    game.save_history = lambda: None  # type: ignore[method-assign]
    return game


def choose_move(
    policy: str,
    role: str,
    game: GuandanGame,
    moves: list[dict],
    rng: random.Random,
) -> int:
    if policy == CANDIDATE:
        remaining = {p: len(game.hands[p]) for p in PLAYERS}
        return local_fallback_move(
            role,
            moves,
            game.last_move,
            remaining,
            [c.id for c in game.hands[role]],
            game.history,
            game.finished_players,
        )
    if policy == "legacy_no_hand_opt":
        remaining = {p: len(game.hands[p]) for p in PLAYERS}
        return local_fallback_move(role, moves, game.last_move, remaining, None)
    if policy == "random":
        return rng.randrange(len(moves))
    if policy == "local_script_v2":
        from backend.local_strategy_v2 import choose_local_move_v2

        remaining = {p: len(game.hands[p]) for p in PLAYERS}
        return choose_local_move_v2(
            role,
            moves,
            game.last_move,
            remaining,
            [c.id for c in game.hands[role]],
            history=game.history,
            finished_players=game.finished_players,
        )
    if policy == "local_script_v3":
        from backend.local_strategy_v3 import choose_local_move_v3

        remaining = {p: len(game.hands[p]) for p in PLAYERS}
        return choose_local_move_v3(
            role,
            moves,
            game.last_move,
            remaining,
            [c.id for c in game.hands[role]],
            history=game.history,
            finished_players=game.finished_players,
        )
    if policy == "master_bot":
        remaining = {p: len(game.hands[p]) for p in PLAYERS}
        strength = os.environ.get("MASTER_BOT_STRENGTH", "strong")
        return _load_master_bot().choose_move(
            role,
            moves,
            last_move=game.last_move,
            remaining_counts=remaining,
            hand_cards=[c.id for c in game.hands[role]],
            history=game.history,
            finished_players=game.finished_players,
            strength=strength,
        )
    raise ValueError(f"unknown policy: {policy}")


def play_one(
    seed: int,
    rotation: int,
    orientation: int,
    opponent: str,
    max_steps: int = 2000,
    candidate: str = CANDIDATE,
) -> dict:
    """Play one fixed deal. orientation 0: candidate is Team A; 1: candidate is Team B."""
    game_id = f"phase1-{seed}-{rotation}-{orientation}-{opponent}-{candidate}"
    hands = fixed_hands(seed, rotation)
    game = prepare_game(game_id, hands)

    candidate_team = TEAM_A if orientation == 0 else TEAM_B
    opponent_team = TEAM_B if orientation == 0 else TEAM_A
    policy_by_player = {p: candidate for p in candidate_team}
    policy_by_player.update({p: opponent for p in opponent_team})

    rng = random.Random(f"{seed}|{rotation}|{orientation}|{opponent}|{candidate}")
    policy_stats = {
        candidate: _new_policy_stats(),
        opponent: _new_policy_stats(),
    }
    errors: list[str] = []
    steps = 0
    started = time.perf_counter()

    while game.state == "playing" and steps < max_steps:
        role = PLAYERS[game.current_turn_index]
        moves = game.get_legal_moves_for_current_player()
        if not moves:
            errors.append(f"no legal moves for {role} at step {steps}")
            break
        policy = policy_by_player[role]
        stat = policy_stats[policy]
        stat["decisions"] += 1

        t0 = time.perf_counter()
        selected = None
        try:
            selected = choose_move(policy, role, game, moves, rng)
        except Exception as exc:  # benchmark must finish; count and use first legal move
            stat["exceptions"] += 1
            errors.append(f"{policy} exception at step {steps}: {type(exc).__name__}: {exc}")
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        stat["time_ms"] += elapsed_ms

        if not isinstance(selected, int) or selected < 0 or selected >= len(moves):
            stat["invalid"] += 1
            errors.append(f"{policy} invalid move id {selected!r} at step {steps}")
            selected = 0  # first legal move (PASS when following; a play when leading)

        move = moves[selected]
        if move.get("type") == 0:
            stat["passes"] += 1
        else:
            stat["plays"] += 1
            if int(move.get("type") or 0) >= 20:
                stat["bombs"] += 1

        result = game.execute_move(role, selected, moves)
        if isinstance(result, dict) and result.get("error"):
            errors.append(f"engine error at step {steps}: {result['error']}")
            break
        steps += 1

    elapsed_game_ms = (time.perf_counter() - started) * 1000.0
    final = game.final_result or {}
    scores = final.get("scores") or {}
    info = final.get("info") or {}
    base = int(info.get("base") or 0)
    candidate_score = float(scores.get(candidate_team[0], 0) or 0)
    candidate_win = candidate_score > 0
    signed_base = base if candidate_win else (-base if candidate_score < 0 or base else 0)
    signed_upgrade = (base // 100) if candidate_win else (-(base // 100) if base else 0)
    rank_order = final.get("rank_order") or game.finished_players
    winner_order = final.get("winner_order") or game.finished_players
    candidate_remaining = sum(len(game.hands[p]) for p in candidate_team)

    return {
        "seed": seed,
        "rotation": rotation,
        "orientation": orientation,
        "opponent": opponent,
        "candidate": candidate,
        "candidate_team": list(candidate_team),
        "opponent_team": list(opponent_team),
        "finished": game.state == "finished" and game.final_result is not None,
        "unfinished": not (game.state == "finished" and game.final_result is not None),
        "candidate_win": bool(candidate_win),
        "candidate_score": candidate_score,
        "base": base,
        "signed_base": signed_base,
        "signed_upgrade": signed_upgrade,
        "mult": info.get("mult"),
        "score_type": info.get("type"),
        "rank_order": list(rank_order),
        "candidate_remaining_cards": candidate_remaining,
        "steps": steps,
        "game_time_ms": elapsed_game_ms,
        "policy_stats": policy_stats,
        "errors": errors[:20],
    }


def _new_policy_stats() -> dict:
    return {
        "decisions": 0,
        "time_ms": 0.0,
        "plays": 0,
        "passes": 0,
        "bombs": 0,
        "invalid": 0,
        "exceptions": 0,
    }


def _mean(values: list[float]) -> float | None:
    return (sum(values) / len(values)) if values else None


def _round(value: float | None, digits: int = 3) -> float | None:
    return None if value is None else round(value, digits)


def summarize(records: list[dict], candidate: str = CANDIDATE) -> dict:
    games = len(records)
    wins = sum(1 for r in records if r["candidate_win"])
    candidate_stats = [r["policy_stats"][candidate] for r in records]
    opponent_names = sorted({r["opponent"] for r in records})
    opponent_stats = {
        name: [r["policy_stats"][name] for r in records if r["opponent"] == name]
        for name in opponent_names
    }

    def decision_ms(stats: list[dict]) -> float | None:
        decisions = sum(s["decisions"] for s in stats)
        return (sum(s["time_ms"] for s in stats) / decisions) if decisions else None

    by_rotation = {}
    for rot in sorted({r["rotation"] for r in records}):
        rows = [r for r in records if r["rotation"] == rot]
        by_rotation[str(rot)] = {
            "games": len(rows),
            "candidate_win_rate": _round(sum(r["candidate_win"] for r in rows) / len(rows), 4) if rows else None,
            "candidate_score_mean": _round(_mean([r["candidate_score"] for r in rows])),
        }
    by_orientation = {}
    for ori in sorted({r["orientation"] for r in records}):
        rows = [r for r in records if r["orientation"] == ori]
        by_orientation[str(ori)] = {
            "games": len(rows),
            "candidate_win_rate": _round(sum(r["candidate_win"] for r in rows) / len(rows), 4) if rows else None,
            "candidate_score_mean": _round(_mean([r["candidate_score"] for r in rows])),
        }

    return {
        "games": games,
        "candidate_wins": wins,
        "candidate_win_rate": _round(wins / games, 4) if games else None,
        "candidate_score_mean": _round(_mean([r["candidate_score"] for r in records])),
        "candidate_signed_base_mean": _round(_mean([r["signed_base"] for r in records])),
        "candidate_signed_upgrade_mean": _round(_mean([r["signed_upgrade"] for r in records])),
        "candidate_remaining_cards_mean": _round(_mean([r["candidate_remaining_cards"] for r in records])),
        "candidate_decision_ms_mean": _round(decision_ms(candidate_stats)),
        "candidate_plays_mean": _round(_mean([s["plays"] for s in candidate_stats])),
        "candidate_passes_mean": _round(_mean([s["passes"] for s in candidate_stats])),
        "candidate_bombs_mean": _round(_mean([s["bombs"] for s in candidate_stats])),
        "candidate_invalid_total": sum(s["invalid"] for s in candidate_stats),
        "candidate_exceptions_total": sum(s["exceptions"] for s in candidate_stats),
        "unfinished_total": sum(1 for r in records if r["unfinished"]),
        "opponent_decision_ms_mean": {
            name: _round(decision_ms(stats)) for name, stats in opponent_stats.items()
        },
        "opponent_invalid_total": {
            name: sum(s["invalid"] for s in stats) for name, stats in opponent_stats.items()
        },
        "opponent_exceptions_total": {
            name: sum(s["exceptions"] for s in stats) for name, stats in opponent_stats.items()
        },
        "by_rotation": by_rotation,
        "by_orientation": by_orientation,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, default=25, help="number of fixed deals per batch")
    parser.add_argument("--seed-start", type=int, default=0, help="first seed (use 25 to run a disjoint second batch)")
    parser.add_argument("--rotations", type=int, default=4, choices=[1, 2, 4], help="hand rotations per deal")
    parser.add_argument("--orientations", type=int, default=2, choices=[1, 2], help="team swaps per rotation (2 = both sides)")
    parser.add_argument("--matchups", default="random,legacy_no_hand_opt", help="comma-separated baselines")
    parser.add_argument("--candidate", default=CANDIDATE, choices=sorted(CANDIDATE_POLICIES), help="candidate policy")
    parser.add_argument("--out", default="benchmarks/results/phase1_local_baseline.json")
    parser.add_argument("--max-steps", type=int, default=2000)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    matchups = [m.strip() for m in args.matchups.split(",") if m.strip()]
    allowed = {"random", "legacy_no_hand_opt", "local_script", "master_bot"}
    bad = [m for m in matchups if m not in allowed]
    if bad:
        parser.error(f"unknown matchup(s): {bad}; allowed={sorted(allowed)}")
    if args.candidate in matchups:
        parser.error(f"candidate {args.candidate} cannot also be an opponent")

    started = time.perf_counter()
    all_records: list[dict] = []
    summaries: dict[str, dict] = {}

    for opponent in matchups:
        records: list[dict] = []
        total = args.seeds * args.rotations * args.orientations
        done = 0
        for seed in range(args.seed_start, args.seed_start + args.seeds):
            for rotation in range(args.rotations):
                for orientation in range(args.orientations):
                    rec = play_one(seed, rotation, orientation, opponent, args.max_steps, args.candidate)
                    records.append(rec)
                    all_records.append(rec)
                    done += 1
                    if not args.quiet and (done % max(1, total // 10) == 0 or done == total):
                        print(f"[{opponent}] {done}/{total} games  candidate_win_rate="
                              f"{sum(r['candidate_win'] for r in records)/done:.3f}", flush=True)
        summaries[opponent] = summarize(records, args.candidate)

    total_seconds = time.perf_counter() - started
    out_path = Path(args.out)
    if not out_path.is_absolute():
        out_path = ROOT / out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "phase": 1,
        "description": "local_script vs random / legacy_no_hand_opt; fixed deals, hand rotations, team swaps",
        "config": {
            "seeds": args.seeds,
            "seed_start": args.seed_start,
            "seed_end": args.seed_start + args.seeds - 1,
            "rotations": args.rotations,
            "orientations": args.orientations,
            "matchups": matchups,
            "max_steps": args.max_steps,
            "policy": args.candidate,
            "candidate": args.candidate,
        },
        "elapsed_seconds": round(total_seconds, 2),
        "summaries": summaries,
        "games": all_records,
    }
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n=== Phase 1 summary ===")
    print(f"games: {len(all_records)}  elapsed: {total_seconds:.1f}s  out: {out_path}")
    for name, summary in summaries.items():
        print(
            f"\n[{name}] games={summary['games']}  "
            f"candidate_win_rate={summary['candidate_win_rate']:.4f}  "
            f"candidate_score_mean={summary['candidate_score_mean']}  "
            f"signed_base={summary['candidate_signed_base_mean']}  "
            f"signed_upgrade={summary['candidate_signed_upgrade_mean']}  "
            f"remaining={summary['candidate_remaining_cards_mean']}  "
            f"decision_ms={summary['candidate_decision_ms_mean']}  "
            f"invalid={summary['candidate_invalid_total']}  "
            f"exceptions={summary['candidate_exceptions_total']}  "
            f"unfinished={summary['unfinished_total']}"
        )
        print(f"  by_rotation={summary['by_rotation']}")
        print(f"  by_orientation={summary['by_orientation']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
