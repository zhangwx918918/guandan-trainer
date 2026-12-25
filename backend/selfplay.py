"""Self-play, continuation training and round-robin checkpoint selection.

No external game objects, models, online services or opponent scripts are used.
The native simulator runs the same static policy as choose_move(strength="fast").
See arena.py for validation with the real trainer and search enabled.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import ctypes as ct
from itertools import combinations
import json
import math
from pathlib import Path
import random
import statistics

import codex_bot as bot

# Hand-set starting changes before the first evolutionary generation.
WARM = (-.06,-.15,0,.24,.31,-.15,-.22,-.35,-.24,0.,-.25,-.25,-.25,
        .08,.32,.19,.14,-.09,-.19,.11,-.32,.0,-.05,-.54,-.08,-.06,-.8,-.16,.28,
        -.05,-.10,-.17,.1,-.1,-.20,-.18,-.21,-.02,.0,.10,.1,.14,.0,.05,-.2,-.3,-.10,.15,0.,-.15)


def get(source):
    return WARM if source == "warm" else bot.weights(source)


def match(job):
    a, b, deals, seed = job
    stats = (ct.c_double*5)()
    fitness = bot.LIB.gd_compete(bot.Weights(*a), bot.Weights(*b), deals, seed, stats)
    if fitness < -10:
        raise RuntimeError("自对弈未能完成，已停止更新。")
    wins, _, chips, both, neither = stats
    split = deals - both - neither
    games = deals*2
    rate = wins/games
    # The two seat assignments in a pair are dependent. Cluster on deals.
    se = math.sqrt((both*(1-rate)**2+split*(.5-rate)**2+neither*rate**2)/(deals*(deals-1)))
    return dict(fitness=fitness, wins=int(wins), games=games, mean_score=chips/games,
                both=int(both), split=int(split), neither=int(neither),
                approx_95_pct=[round(100*max(0, rate-1.96*se), 2),
                               round(100*min(1, rate+1.96*se), 2)])


def save(path, obj):
    path = Path(path)
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_suffix(".writing")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def league(names, deals, seed, pool):
    names = list(dict.fromkeys(names))
    if len(names) < 2:
        raise ValueError("循环赛至少需要两个不同的策略。")
    policies = {name: get(name) for name in names}
    tags = {name: Path(name).stem for name in names}
    if len(set(tags.values())) != len(names):
        raise ValueError("请为每个策略提供不同的文件名。")
    totals = {tags[name]: dict(wins=0, games=0, points=0, fitness=0.) for name in names}
    pairs = list(combinations(names, 2))
    jobs = [(policies[a], policies[b], deals, seed) for a, b in pairs]
    results = []
    for (a, b), r in zip(pairs, pool.map(match, jobs)):
        x, y = tags[a], tags[b]
        results.append(dict(first=x, second=y, **r))
        print(f"{x} vs {y}  {r['wins']}/{r['games']}  {100*r['wins']/r['games']:.2f}%  "
              f"{r['mean_score']:+.2f}", flush=True)
        for tag, sign in ((x, 1), (y, -1)):
            p = totals[tag]
            p["wins"] += r["wins"] if sign == 1 else r["games"]-r["wins"]
            p["games"] += r["games"]
            p["points"] += round(sign*r["games"]*r["mean_score"])
            p["fitness"] += sign*r["fitness"]
    for row in totals.values():
        row["win_pct"] = round(100*row["wins"]/row["games"], 3)
        row["mean_score"] = round(row["points"]/row["games"], 3)
        row["fitness"] /= len(names)-1
    best = max(totals, key=lambda x: totals[x]["fitness"])
    print("Selected", best, totals[best])
    return dict(seed=seed, deals_per_pair=deals, mode="native-fast", pairs=results, totals=totals,
                selected=best, weights=next(policies[name] for name in names if tags[name] == best))


def train(a, pool):
    folder = a.out
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.glob("g*.json")):
        raise ValueError("输出目录已有训练记录，请用 --out 指定一个新目录。")
    parent = list(get(a.parent))
    rng = random.Random(a.seed)
    records = []
    for i in range(a.epochs):
        sigma = .30 if i < 10 else .23 if i < 22 else .16
        if a.parent != "warm":
            sigma *= .6
        sigma *= float(getattr(a, "sigma_scale", 1.0))
        seed = rng.getrandbits(64) or 1
        # Two generations against the current parent, one against a frozen anchor.
        anchor = (i % 3 == 0)
        reference = get(a.anchor) if anchor else parent
        candidates = [[v+rng.gauss(0, sigma) for v in parent] for _ in range(a.population)]
        jobs = [(x, reference, a.deals, seed) for x in candidates]
        scored = list(pool.map(match, jobs))
        order = sorted(range(a.population), key=lambda k:
                       (scored[k]["fitness"], scored[k]["wins"], candidates[k]), reverse=True)
        elite = order[:a.population//4]
        new = [.42*old+.58*statistics.mean(candidates[k][j] for k in elite)
               for j, old in enumerate(parent)]
        parent = [min(1.6, max(-1.6, v)) for v in new]
        parent[37], parent[38] = min(.55, parent[37]), min(.65, parent[38])
        row = dict(generation=i+1, seed=seed, sigma=sigma, reference=str(a.anchor) if anchor else "parent",
                   best_fitness=scored[order[0]]["fitness"], weights=parent)
        if i % 3 == 2:
            checks = [(parent, get(a.anchor), a.deals*3, rng.getrandbits(64) or 1) for _ in range(4)]
            results = list(pool.map(match, checks))
            row["monitor_win_pct"] = 100*statistics.mean(q["wins"]/q["games"] for q in results)
        save(folder / f"g{i+1:03d}.json", row)
        records.append(row)
        save(folder / "training.json", dict(params={k:str(v) for k,v in vars(a).items()},
                                            generations=records))
        print(f"第 {i+1} 轮  {2*a.deals*a.population*(i+1)} 局候选对战  "
              f"观察胜率 {row.get('monitor_win_pct','-')}", flush=True)
    # Selection is run separately. Never silently deploy the latest candidate.
    print("已保存各代参数。用 league 筛选，再用 arena.py 验证。")


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_subparsers(dest="task", required=True)
    t = action.add_parser("train", help="自我迭代，每轮保留本代参数")
    t.add_argument("--epochs", type=int, default=6)
    t.add_argument("--population", type=int, default=16)
    t.add_argument("--parent", default="trained", help="trained、base、warm 或某代权重文件")
    t.add_argument("--anchor", default="trained")
    t.add_argument("--out", type=Path, required=True)
    l = action.add_parser("league", help="同牌换边循环赛，按平均适应度选择")
    l.add_argument("players", nargs="+", help="base、warm、trained 或某代权重文件")
    l.add_argument("--out", type=Path, required=True)
    for sub in (t, l):
        sub.add_argument("--workers", type=int, default=3)
        sub.add_argument("--seed", type=int, default=5281031 if sub is t else 918277)
        sub.add_argument("--deals", type=int, default=280 if sub is t else 1000)
    a = parser.parse_args()
    if not bot.LIB:
        parser.error("需要与本机系统匹配的 search 动态库。")
    if a.deals < 2 or a.workers < 1 or not 0 < a.seed < 2**64:
        parser.error("至少 2 副牌、1 个工作线程，随机种子应是 64 位正整数。")
    # ctypes.CDLL releases the GIL. Per-match state lives in the native call.
    with cf.ThreadPoolExecutor(max_workers=a.workers) as pool:
        if a.task == "train":
            if a.population < 4 or a.population % 4 or a.epochs < 1:
                parser.error("候选数是 4 的正倍数，轮数至少为 1。")
            train(a, pool)
        else:
            save(a.out, league(a.players, a.deals, a.seed, pool))


if __name__ == "__main__":
    cli()
