"""本地掼蛋对战。每副牌交换阵营，规则和结算均交给 guandan-trainer。"""
from __future__ import annotations

import argparse
from functools import partial
import hashlib
import importlib.util
import json
import logging
import math
import os
from pathlib import Path
import statistics
import sys
from time import perf_counter

HERE = Path(__file__).resolve().parent
PLAYERS = ("User", "RightBot", "PartnerBot", "LeftBot")


def repo_path(arg=None):
    if arg:
        options = [Path(arg)]
    else:
        options = [Path.cwd(), HERE, HERE.parent, HERE.parent / "guandan-trainer",
                   HERE.parent.parent / "work" / "trainer"]
    for p in options:
        if (p / "backend" / "game_engine.py").is_file():
            return p.resolve()
    raise SystemExit("请用 --repo 指定 guandan-trainer 项目目录。")


def rival_path(arg=None):
    if arg:
        options = [Path(arg)]
    else:
        options = [(p / "guandan_master_bot.py") for p in
                   (HERE, HERE.parent, Path.cwd(), Path.home() / "Desktop" / "掼蛋")]
    for p in options:
        if p.is_file():
            return p.resolve()
    raise SystemExit("找不到 Gemini 脚本，请用 --gemini 指定 guandan_master_bot.py 的路径。")


def load_rival(path):
    spec = importlib.util.spec_from_file_location("guandan_master_bot", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod.choose_move


def public_input(game, role, moves):
    # 过滤引擎对象、复盘提示词和其他座位的私有信息。双方共用这条入口。
    def visible(m):
        return {k: m[k] for k in ("id", "type", "rank", "card_ids", "player", "desc") if k in m}
    history = [{k: e[k] for k in ("action", "player", "cards", "desc", "winner", "finished")
                if k in e} for e in game.history]
    return (role, [visible(m) for m in moves], visible(game.last_move) if game.last_move else None,
            {p: len(game.hands[p]) for p in PLAYERS}, [c.id for c in game.hands[role]],
            history, list(game.finished_players))


def init_worker(repo, rival, strength, level, policy, other):
    global make, deal, bots, mode, levels
    os.environ["GUANDAN_LOG_LEVEL"] = "ERROR"
    sys.path.insert(0, str(repo))
    from benchmarks.phase1_local_baseline import prepare_game, fixed_hands
    from backend.ai_client import local_fallback_move
    import codex_bot
    logging.disable(logging.WARNING)
    make, deal = prepare_game, fixed_hands
    mode = "Gemini" if rival else ("self" if other is not None else "local-script")
    levels = {True: strength, False: level}
    bots = {True: partial(codex_bot.choose_move, policy=policy),
            False: load_rival(rival) if rival else local_fallback_move}
    if other is not None:
        bots[False] = partial(codex_bot.choose_move, policy=other)


def one(task):
    seed, rotation, side, trace = task
    g = make(f"arena-{seed}-{rotation}-{side}", deal(seed, rotation))
    times = {True: [], False: []}
    actions = []
    for step in range(600):
        if g.state == "finished":
            break
        p = PLAYERS[g.current_turn_index]
        ours = g.current_turn_index % 2 == side
        moves = g.get_legal_moves_for_current_player()
        args = public_input(g, p, moves)
        start = perf_counter()
        if not ours and mode == "local-script":
            move_id = bots[ours](*args[:5])
        else:
            move_id = bots[ours](*args, strength=levels[ours])
        times[ours].append((perf_counter() - start) * 1000)
        idx = next((i for i, m in enumerate(moves) if m["id"] == move_id), None)
        if idx is None:
            raise ValueError(f"{task} {step} {p} 非法动作 {move_id}")
        if trace:
            actions.append([p, len(g.hands[p]), moves[idx]["desc"], moves[idx]["card_ids"]])
        res = g.execute_move(p, idx, moves)
        if res.get("error"):
            raise ValueError(res)
    if g.state != "finished" or not g.final_result:
        raise RuntimeError(f"未结束 {task}")
    result = g.final_result
    score = result["scores"][PLAYERS[side]]
    row = dict(seed=seed, rotation=rotation, side=side, score=score, steps=step,
               finished=g.state == "finished",
               base=result["info"]["base"] * (1 if score > 0 else -1),
               mult=result["info"]["mult"], order=result["rank_order"])
    for us, name in [(True, "bot"), (False, "rival")]:
        row[name + "_steps"] = len(times[us])
        row[name + "_ms"] = round(sum(times[us]), 3)
    if trace:
        row.update(actions=actions, hands=g.initial_hands)
    return row


def summarize(rows):
    n = len(rows)
    wins = sum(r["score"] > 0 for r in rows)
    by_deal = {}
    for r in rows:
        by_deal.setdefault(r["seed"], []).append(int(r["score"] > 0))
    rates = [statistics.mean(a) for a in by_deal.values()]
    # 以不同洗牌为独立单元，避免将交换座位算作独立抽样。
    margin = 1.96 * statistics.stdev(rates) / math.sqrt(len(rates)) if len(rates) > 1 else None
    summary = dict(games=n, deals=len(rates), wins=wins, losses=n-wins, win_pct=round(100*wins/n, 2),
                   mean_score=round(statistics.mean(r["score"] for r in rows), 3),
                   mean_base=round(statistics.mean(r["base"] for r in rows), 3),
                   double_wins=sum(r["base"] == 300 for r in rows),
                   double_losses=sum(r["base"] == -300 for r in rows),
                   unfinished=sum(not r["finished"] for r in rows))
    if margin is not None:
        summary["approx_95_pct_by_deal"] = [round(100 * max(0, wins/n-margin), 2),
                                            round(100 * min(1, wins/n+margin), 2)]
    for name in ("bot", "rival"):
        summary[name + "_ms_per_turn"] = round(sum(r[name+"_ms"] for r in rows) /
                                               sum(r[name+"_steps"] for r in rows), 3)
    return summary


def run():
    import concurrent.futures as cf
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo")
    ap.add_argument("--gemini")
    ap.add_argument("--vs", choices=["self", "gemini", "local"], default="self")
    ap.add_argument("--weights", default="trained", help="当前策略的权重文件，也可选 trained 或 base")
    ap.add_argument("--other", default="base", help="自对弈对手的权重文件，也可选 trained 或 base")
    ap.add_argument("--level", choices=["fast", "strong", "max"], default="strong")
    ap.add_argument("--strength", choices=["fast", "strong", "max"], default="strong")
    ap.add_argument("--start", type=int, default=1000)
    ap.add_argument("--deals", type=int, default=10)
    ap.add_argument("--rotations", type=int, choices=[1, 2, 4], default=1)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--trace", action="store_true", help="逐手记录，仅供赛后分析")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    if a.deals < 1 or a.workers < 1:
        ap.error("--deals 和 --workers 必须是正整数")
    src = repo_path(a.repo)
    rival = rival_path(a.gemini) if a.vs == "gemini" else None
    import codex_bot
    if not codex_bot.LIB and (a.vs == "self" or a.weights != "trained"):
        ap.error("对比训练参数需要先加载 search 动态库")
    policy = codex_bot.weights(a.weights)
    other = codex_bot.weights(a.other) if a.vs == "self" else None
    inputs = (src, rival, a.strength, a.level, policy, other)
    jobs = [(s, rot, side, a.trace) for s in range(a.start, a.start+a.deals)
            for rot in range(a.rotations) for side in (0, 1)]
    meta = dict(start=a.start, deals=a.deals, rotations=a.rotations, strength=a.strength,
                vs=a.vs, opponent_level=a.level if a.vs != "local" else None,
                weights=policy, other_weights=other,
                weight_name=Path(a.weights).stem,
                opponent=Path(a.other).stem if a.vs == "self" else a.vs,
                on_invalid_or_exception="abort",
                backend=codex_bot.backend_name(), workers=a.workers,
                python=sys.version.split()[0])
    files = [src / "backend" / file for file in ("game_engine.py", "rules.py", "scoring.py")]
    files += [HERE / "codex_bot.py", Path(__file__)]
    if rival:
        files.append(rival)
    files.extend(p for p in HERE.glob("search.*") if p.suffix in (".cpp", ".so", ".dll"))
    meta["sha256"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    print(meta["backend"], a.strength, "vs", a.vs, meta["opponent_level"], len(jobs), flush=True)
    rows = []
    start = perf_counter()

    def collect(iterator):
        for i, row in enumerate(iterator, 1):
            rows.append(row)
            if i % 10 == 0 or i == len(jobs):
                print(f"{i}/{len(jobs)}  {summarize(rows)['wins']} wins  {perf_counter()-start:.1f}s", flush=True)
    if a.workers == 1:
        init_worker(*inputs)
        collect(map(one, jobs))
    else:
        with cf.ProcessPoolExecutor(max_workers=a.workers, initializer=init_worker, initargs=inputs) as pool:
            collect(pool.map(one, jobs))
    data = dict(config=meta, summary=summarize(rows), games=rows)
    print(json.dumps(data["summary"], ensure_ascii=False))
    if a.out:
        a.out.parent.mkdir(exist_ok=True, parents=True)
        a.out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    run()
