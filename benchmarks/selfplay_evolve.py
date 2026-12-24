#!/usr/bin/env python3
"""参数级自对弈自学习闭环。

流程：
1. 读取 backend/local_policy_params.json 中的当前冠军参数；
2. 每代生成若干变异候选；
3. 候选与冠军在固定牌局上对弈（双阵营）；
4. 只有胜率达到门槛且平均分差为正，才把候选写回冠军参数；
5. 记录每代经验到 benchmarks/results/selfplay_evolution.jsonl。

这是可运行的自对弈闭环的第一层（参数/搜索档位进化），不会改动战术代码本身。
"""
from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.local_evolution import effective_params, load_state, save_state  # noqa: E402
from backend.local_learning import record as record_experience  # noqa: E402
from benchmarks.phase1_local_baseline import (  # noqa: E402
    PLAYERS, TEAM_A, TEAM_B, fixed_hands, prepare_game,
)

MASTER_PATH = ROOT / "backend" / "guandan_master_bot.py"

RANGES = {
    "samples": (16, 32),
    "roots": (4, 6),
    "budget_ms": (25.0, 55.0),
    "ab_nodes": (4000, 10000),
    "search_total": (30, 46),
    "search_min_opp": (4, 8),
    "search_gap_total": (56, 72),
    "search_gap": (5.0, 12.0),
    "pimc_min_mean": (120.0, 240.0),
    "pimc_min_mean_small": (180.0, 300.0),
    "pimc_stderr": (1.1, 1.7),
    "lead_partition_bonus": (5.0, 15.0),
    "lead_structure_weight": (0.3, 1.0),
    "lead_wild_penalty": (3.0, 10.0),
    "lead_soft_boss_penalty": (3.0, 12.0),
    "lead_single_bonus": (8.0, 16.0),
    "lead_pair_bonus": (8.0, 16.0),
    "lead_bomb_penalty": (90.0, 150.0),
    "pass_offset": (-10.0, 10.0),
    "bomb_prob_weight": (0.0, 0.8),
    "bomb_count_weight": (-2.0, 8.0),
}


def load_master(name: str):
    spec = importlib.util.spec_from_file_location(name, str(MASTER_PATH))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def apply_params(mod, params: dict) -> None:
    base = copy.deepcopy(mod._STRENGTH_PRESETS["strong"])
    for key, value in params.items():
        if key in base:
            base[key] = value
        elif key in mod._TUNE:
            mod._TUNE[key] = float(value)
    mod._STRENGTH_PRESETS["strong"] = base


def mutate_params(base: dict, rng: random.Random) -> dict:
    out = dict(base)
    n = rng.randint(1, 3)
    for key in rng.sample(list(RANGES), n):
        lo, hi = RANGES[key]
        if isinstance(lo, int):
            out[key] = rng.randint(lo, hi)
        else:
            out[key] = round(rng.uniform(lo, hi), 2)
    return out


def play_game(seed: int, ori: int, cand_mod, champ_mod, strength: str = "strong"):
    game = prepare_game(f"evolve-{seed}-{ori}", fixed_hands(seed, 0))
    cand_team = TEAM_A if ori == 0 else TEAM_B
    opp_team = TEAM_B if ori == 0 else TEAM_A
    steps = 0
    try:
        while game.state == "playing" and steps < 2000:
            role = PLAYERS[game.current_turn_index]
            moves = game.get_legal_moves_for_current_player()
            if not moves:
                return False, 0.0, 0.0
            rem = {p: len(game.hands[p]) for p in PLAYERS}
            mod = cand_mod if role in cand_team else champ_mod
            sel = mod.choose_move(
                role, moves,
                last_move=game.last_move,
                remaining_counts=rem,
                hand_cards=[c.id for c in game.hands[role]],
                history=game.history,
                finished_players=game.finished_players,
                strength=strength,
            )
            game.execute_move(role, sel, moves)
            steps += 1
    except Exception:
        return False, 0.0, 0.0
    final = game.final_result or {}
    scores = final.get("scores") or {}
    cs = float(scores.get(cand_team[0], 0) or 0)
    os_ = float(scores.get(opp_team[0], 0) or 0)
    return cs > 0, cs, os_


def evaluate(cand_mod, champ_mod, seeds: int, seed_start: int, orientations: int,
             strength: str = "strong"):
    wins = games = 0
    cand_total = opp_total = 0.0
    errors = 0
    for seed in range(seed_start, seed_start + seeds):
        for ori in range(orientations):
            win, cs, os_ = play_game(seed, ori, cand_mod, champ_mod, strength=strength)
            wins += int(win); games += 1
            cand_total += cs; opp_total += os_
            if cs == 0.0 and os_ == 0.0:
                errors += 1
    return {
        "games": games,
        "wins": wins,
        "win_rate": wins / games if games else 0.0,
        "mean_diff": (cand_total - opp_total) / games if games else 0.0,
        "errors": errors,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--generations", type=int, default=2)
    ap.add_argument("--candidates", type=int, default=3)
    ap.add_argument("--seeds", type=int, default=4)
    ap.add_argument("--seed-start", type=int, default=0)
    ap.add_argument("--validate-seeds", type=int, default=4)
    ap.add_argument("--validate-seed-start", type=int, default=100)
    ap.add_argument("--orientations", type=int, default=2)
    ap.add_argument("--screen-strength", default="strong", choices=("fast", "strong", "max"))
    ap.add_argument("--validate-strength", default="strong", choices=("fast", "strong", "max"))
    ap.add_argument("--min-win", type=float, default=0.60)
    ap.add_argument("--policy", default="backend/local_policy_params.json")
    ap.add_argument("--history", default="benchmarks/results/selfplay_evolution.jsonl")
    args = ap.parse_args()

    policy_path = Path(args.policy)
    if not policy_path.is_absolute():
        policy_path = ROOT / policy_path
    state = load_state(policy_path)
    state.setdefault("history", [])
    champion_params = effective_params(state)
    champion_mod = load_master("evolve_champion")
    apply_params(champion_mod, champion_params)
    rng = random.Random(20261221)

    for gen in range(int(state.get("generation", 0)) + 1, int(state.get("generation", 0)) + args.generations + 1):
        best = None
        for i in range(args.candidates):
            params = mutate_params(champion_params, rng)
            cand_mod = load_master(f"evolve_cand_{gen}_{i}")
            apply_params(cand_mod, params)
            r = evaluate(cand_mod, champion_mod, args.seeds, args.seed_start, args.orientations,
                         strength=args.screen_strength)
            print(f"gen={gen} cand={i} win={r['win_rate']:.3f} diff={r['mean_diff']:.1f} params={params}", flush=True)
            row = {
                "generation": gen, "candidate": i, "params": params, **r,
                "accepted": False, "ts": time.time(),
            }
            state["history"].append(row)
            record_experience({
                "profile": f"evolve_{gen}_{i}", "opponent": "champion",
                "games": r["games"], "win": r["win_rate"] > 0.5,
                "win_rate": r["win_rate"], "mean_diff": r["mean_diff"],
                "params": params,
            })
            if best is None or (r["win_rate"], r["mean_diff"]) > (best[0]["win_rate"], best[0]["mean_diff"]):
                best = (r, params, cand_mod, row)
        if best and best[0]["win_rate"] >= args.min_win and best[0]["mean_diff"] > 0 and best[0]["errors"] == 0:
            r, params, cand_mod, best_row = best
            # 独立种子校验，避免小样本噪声直接写回
            v = evaluate(cand_mod, champion_mod, args.validate_seeds, args.validate_seed_start,
                         args.orientations, strength=args.validate_strength)
            best_row["validation"] = v
            if v["win_rate"] >= args.min_win and v["mean_diff"] > 0 and v["errors"] == 0:
                state["params"] = params
                state["generation"] = gen
                best_row["accepted"] = True
                champion_params = params
                champion_mod = cand_mod
                apply_params(champion_mod, champion_params)
                print(f"ACCEPT gen={gen} screen={r['win_rate']:.3f} val={v['win_rate']:.3f} diff={v['mean_diff']:.1f}", flush=True)
            else:
                state["generation"] = gen
                print(f"KEEP gen={gen} validation failed: screen={r['win_rate']:.3f} val={v['win_rate']:.3f}", flush=True)
        else:
            state["generation"] = gen
            print(f"KEEP gen={gen} (no candidate >= {args.min_win:.2f})", flush=True)

        save_state(state, policy_path)
        history_path = ROOT / args.history
        history_path.parent.mkdir(parents=True, exist_ok=True)
        history_path.write_text(
            "\n".join(json.dumps(x, ensure_ascii=False) for x in state["history"]) + "\n",
            encoding="utf-8",
        )

    print(f"done generation={state.get('generation')} params={state.get('params')}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
