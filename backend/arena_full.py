"""完整规则对战：从 2 打到 A，过 A 才算一局；一局内跨手牌继承级牌、进贡和动态红配。

与 arena.py 的“单副牌快测”不同，这里每一局是一个完整比赛：
- 双方从 2 开始；
- 每手结束按名次升级；
- 下一手携带上一手结果执行进贡/还贡/抗贡；
- 当前级牌决定逢人配和点数大小；
- 某队过 A 后该局结束，记 1 局。

--setup 支持：
  side      一队 CodexBot strong，另一队 Master strong（换边）
  mixed     每队各一名 CodexBot strong + 一名 Master strong
  three-c   3 个 CodexBot strong + 1 个 Master strong（换边）
  one-c     1 个 CodexBot strong + 3 个 Master strong（换边）
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import partial
import json
import logging
import math
import os
from pathlib import Path
import random
import statistics
import sys
from time import perf_counter

HERE = Path(__file__).resolve().parent
PLAYERS = ("User", "RightBot", "PartnerBot", "LeftBot")
TEAM_A = ("User", "PartnerBot")
TEAM_B = ("RightBot", "LeftBot")
TEAM_OF_SIDE = {0: "A", 1: "B"}

# seat -> "C" (CodexBot strong) / "M" (Master strong)
SEAT_PLANS = {
    "side": [
        {"User": "C", "PartnerBot": "C", "RightBot": "M", "LeftBot": "M"},
        {"User": "M", "PartnerBot": "M", "RightBot": "C", "LeftBot": "C"},
    ],
    "mixed": [
        {"User": "C", "PartnerBot": "M", "RightBot": "M", "LeftBot": "C"},
        {"User": "M", "PartnerBot": "C", "RightBot": "C", "LeftBot": "M"},
    ],
    "three-c": [
        {"User": "C", "PartnerBot": "C", "RightBot": "M", "LeftBot": "C"},
        {"User": "M", "PartnerBot": "C", "RightBot": "C", "LeftBot": "C"},
    ],
    "one-c": [
        {"User": "C", "PartnerBot": "M", "RightBot": "M", "LeftBot": "M"},
        {"User": "M", "PartnerBot": "M", "RightBot": "C", "LeftBot": "M"},
    ],
}


def repo_path(arg=None):
    if arg:
        options = [Path(arg)]
    else:
        options = [Path.cwd(), HERE, HERE.parent, HERE.parent / "guandan-trainer"]
    for p in options:
        if (p / "backend" / "game_engine.py").is_file():
            return p.resolve()
    raise SystemExit("请用 --repo 指定 guandan-trainer 项目目录。")


def rival_path(arg=None):
    if arg:
        options = [Path(arg)]
    else:
        options = [p / "guandan_master_bot.py" for p in (HERE, HERE.parent, Path.cwd())]
    for p in options:
        if p.is_file():
            return p.resolve()
    raise SystemExit("找不到 Master 脚本，请用 --gemini 指定 guandan_master_bot.py。")


def load_rival(path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("guandan_master_bot", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod.choose_move


def public_input(game, role, moves):
    def visible(m):
        return {k: m[k] for k in ("id", "type", "rank", "card_ids", "player", "desc") if k in m}
    history = [{k: e[k] for k in ("action", "player", "cards", "desc", "winner", "finished")
                if k in e} for e in game.history]
    return (role, [visible(m) for m in moves], visible(game.last_move) if game.last_move else None,
            {p: len(game.hands[p]) for p in PLAYERS}, [c.id for c in game.hands[role]],
            history, list(game.finished_players))


def init_worker(repo, rival, strength, level, policy, other, beginner_c=False, personality_c=False):
    global bots, GuandanGame, strength_c, strength_m, mode, beginner_flag, personality_flag
    os.environ["GUANDAN_LOG_LEVEL"] = "ERROR"
    sys.path.insert(0, str(repo))
    from backend.game_engine import GuandanGame as GG
    import codex_bot
    from backend.ai_client import local_fallback_move
    logging.disable(logging.WARNING)
    GuandanGame = GG
    strength_c, strength_m = strength, level
    beginner_flag = beginner_c
    personality_flag = personality_c
    mode = "Gemini" if rival else ("self" if other is not None else "local-script")
    c_bot = partial(codex_bot.choose_move, policy=policy)
    m_bot = load_rival(rival) if rival else local_fallback_move
    if other is not None:
        m_bot = partial(codex_bot.choose_move, policy=other)
    bots = {"C": c_bot, "M": m_bot}


def c_team_for(plan):
    ca = sum(1 for p in TEAM_A if plan[p] == "C")
    cb = sum(1 for p in TEAM_B if plan[p] == "C")
    if ca == cb:
        return None
    return "A" if ca > cb else "B"


def one_match(task):
    seed, plan = task
    random.seed(seed)
    game = GuandanGame(f"full-{seed}")
    previous_result = None
    previous_level = None
    hands = 0
    steps = 0
    last_level = None
    for hand in range(200):
        if hand == 0:
            game.start_game()
        else:
            game.start_game(previous_result=previous_result, previous_level_state=previous_level)
        hands = hand + 1
        for step in range(2000):
            if game.state == "finished":
                break
            p = PLAYERS[game.current_turn_index]
            kind = plan[p]
            moves = game.get_legal_moves_for_current_player()
            args = public_input(game, p, moves)
            if kind == "C" or mode != "local-script":
                move_id = bots[kind](*args, strength=(strength_c if kind == "C" else strength_m))
            else:
                move_id = bots[kind](*args[:5])
            if kind == "C" and personality_flag:
                from backend.personality import apply_personality
                move_id = apply_personality(
                    p, move_id, moves, args[2], args[3], args[5], args[6],
                    hand_cards=args[4], level=("beginner" if beginner_flag else None),
                )
            if kind == "C" and beginner_flag:
                from backend.personality import apply_beginner_mistake
                move_id = apply_beginner_mistake(p, move_id, moves, hand_cards=args[4])
            idx = next((i for i, m in enumerate(moves) if m["id"] == move_id), None)
            if idx is None:
                raise ValueError(f"{task} hand {hand} step {step} {p} 非法动作 {move_id}")
            res = game.execute_move(p, idx, moves)
            if res.get("error"):
                raise ValueError(res)
            steps += 1
        if game.state != "finished" or not game.final_result:
            raise RuntimeError(f"未结束 {task} hand {hand}")
        previous_result = game.final_result
        previous_level = game.level_state
        last_level = previous_level
        if last_level.get("match_over"):
            break
    else:
        raise RuntimeError(f"超过 200 手仍未过 A {task} levels={last_level}")

    winner = last_level.get("match_winner")
    c_team = c_team_for(plan)
    return {
        "seed": seed,
        "plan": plan,
        "winner": winner,
        "team_a_win": winner == "A",
        "c_team": c_team,
        "c_team_win": (winner == c_team) if c_team else None,
        "hands": hands,
        "steps": steps,
        "levels": last_level.get("labels"),
        "level_state": last_level,
    }


def summarize(rows):
    n = len(rows)
    wins = sum(1 for r in rows if r["team_a_win"])
    by_seed = {}
    for r in rows:
        by_seed.setdefault(r["seed"], []).append(int(r["c_team_win"] if r["c_team_win"] is not None else r["team_a_win"]))
    rates = [statistics.mean(v) for v in by_seed.values()]
    margin = 1.96 * statistics.stdev(rates) / math.sqrt(len(rates)) if len(rates) > 1 else None
    c_rows = [r for r in rows if r["c_team_win"] is not None]
    summary = {
        "matches": n,
        "team_a_wins": wins,
        "team_a_pct": round(100 * wins / n, 2),
        "mean_hands": round(statistics.mean(r["hands"] for r in rows), 2),
        "mean_steps": round(statistics.mean(r["steps"] for r in rows), 1),
        "seeds": len(by_seed),
    }
    primary_wins = wins
    primary_n = n
    if c_rows:
        cw = sum(1 for r in c_rows if r["c_team_win"])
        summary["c_team_games"] = len(c_rows)
        summary["c_team_wins"] = cw
        summary["c_team_pct"] = round(100 * cw / len(c_rows), 2)
        primary_wins, primary_n = cw, len(c_rows)
    if margin is not None:
        summary["approx_95_pct_by_seed"] = [
            round(100 * max(0, primary_wins / primary_n - margin), 2),
            round(100 * min(1, primary_wins / primary_n + margin), 2),
        ]
    return summary


def run():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo")
    ap.add_argument("--gemini")
    ap.add_argument("--setup", choices=list(SEAT_PLANS), default="side")
    ap.add_argument("--vs", choices=["self", "gemini", "local"], default="gemini")
    ap.add_argument("--weights", default="trained")
    ap.add_argument("--other", default="trained")
    ap.add_argument("--level", choices=["fast", "strong", "max"], default="strong")
    ap.add_argument("--strength", choices=["fast", "strong", "max"], default="strong")
    ap.add_argument("--matches", type=int, default=10, help="完整 2→A 的局数；默认 10")
    ap.add_argument("--beginner", action="store_true", help="C 队（CodexBot）叠加初级随机失误层")
    ap.add_argument("--personality", action="store_true", help="C 队按座位叠加角色个性")
    ap.add_argument("--start", type=int, default=1000)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--resume", action="store_true", help="从 <out>.partial.json 继续未完成的局")
    a = ap.parse_args()
    if a.matches < 1 or a.workers < 1:
        ap.error("--matches 和 --workers 必须是正整数")
    src = repo_path(a.repo)
    rival = rival_path(a.gemini) if a.vs == "gemini" else None
    import codex_bot
    if not codex_bot.LIB and (a.vs == "self" or a.weights != "trained"):
        ap.error("需要先加载 search 动态库。")
    policy = codex_bot.weights(a.weights)
    other = codex_bot.weights(a.other) if a.vs == "self" else None
    plans = SEAT_PLANS[a.setup]
    jobs = [(a.start + i // 2, plans[i % 2]) for i in range(a.matches)]
    inputs = (src, rival, a.strength, a.level, policy, other, a.beginner, a.personality)
    partial = a.out.with_suffix(".partial.json") if a.out else None
    rows = []
    if a.resume and partial and partial.exists():
        try:
            rows = json.loads(partial.read_text(encoding="utf-8")).get("matches", [])
        except (OSError, ValueError, TypeError):
            rows = []
        if len(rows) > len(jobs):
            raise SystemExit(f"partial 记录 {len(rows)} 局，超过本次 --matches {len(jobs)}")
    pending = jobs[len(rows):]
    print(f"full-rule setup={a.setup} {a.strength} vs {a.vs} {a.level}  "
          f"已完成 {len(rows)} / {len(jobs)}，待跑 {len(pending)} 局", flush=True)
    start = perf_counter()

    def save_partial():
        if partial:
            partial.parent.mkdir(exist_ok=True, parents=True)
            tmp = partial.with_suffix(".writing")
            tmp.write_text(json.dumps({"matches": rows}, ensure_ascii=False), encoding="utf-8")
            tmp.replace(partial)

    if pending:
        with ProcessPoolExecutor(max_workers=a.workers, initializer=init_worker, initargs=inputs) as pool:
            for i, row in enumerate(pool.map(one_match, pending), len(rows) + 1):
                rows.append(row)
                save_partial()
                print(f"{i}/{len(jobs)}  {row['winner']}  {row['hands']}手  {row['steps']}步  "
                      f"{perf_counter()-start:.1f}s", flush=True)
    data = {
        "config": {
            "mode": "full-rules-2-to-A",
            "setup": a.setup,
            "matches": a.matches,
            "strength": a.strength,
            "vs": a.vs,
            "opponent_level": a.level,
            "beginner": a.beginner,
            "personality": a.personality,
            "start": a.start,
            "workers": a.workers,
            "weights": policy,
            "other_weights": other,
            "backend": codex_bot.backend_name(),
        },
        "summary": summarize(rows),
        "matches": rows,
    }
    print(json.dumps(data["summary"], ensure_ascii=False))
    if a.out:
        a.out.parent.mkdir(exist_ok=True, parents=True)
        a.out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        if partial and partial.exists():
            partial.unlink()


if __name__ == "__main__":
    run()
