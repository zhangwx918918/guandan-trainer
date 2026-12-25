"""Continue self-play. A challenger must beat the incumbent on unseen trainer deals."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from pathlib import Path
import random
import subprocess
import sys

from arena import repo_path
import codex_bot
from selfplay import league, save, train


def run():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo")
    ap.add_argument("--runs", type=Path, default=Path(__file__).resolve().parent/"codex_runs")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--epochs", type=int, default=6)
    ap.add_argument("--population", type=int, default=12)
    ap.add_argument("--deals", type=int, default=160)
    ap.add_argument("--selection", type=int, default=500)
    ap.add_argument("--test-deals", type=int, default=120)
    ap.add_argument("--seed", type=int)
    ap.add_argument("--sigma-scale", type=float, default=1.0,
                    help="权重变异强度倍率；默认 1.0，调大可跳出局部最优")
    a = ap.parse_args()
    if not codex_bot.LIB:
        ap.error("没有加载搜索模块。")
    if a.workers < 1 or a.population < 4 or a.population % 4 or a.epochs < 1:
        ap.error("工作线程数和轮数必须为正，候选数应为 4 的正倍数。")
    if min(a.deals, a.selection, a.test_deals) < 2:
        ap.error("各阶段至少要有两副牌。")
    repo = repo_path(a.repo)
    a.runs = a.runs.resolve()
    folder = a.runs/datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    folder.mkdir(parents=True)
    current = a.runs/"champion.json"
    parent = folder/"incumbent.json"
    save(parent, {"weights": codex_bot.weights(current if current.exists() else "trained")})
    if a.seed is None:
        a.seed = random.SystemRandom().randrange(1, 2**63)
    rng = random.Random(a.seed ^ 0x946ABF12)
    a.parent = str(parent)
    a.anchor = str(parent)
    a.out = folder/"candidates"
    print("本轮记录", folder, flush=True)
    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        train(a, pool)
        gens = sorted({max(1, a.epochs//2), max(1, a.epochs-1), a.epochs})
        candidates = [str(a.out / f"g{i:03d}.json") for i in gens]
        ranking = league([a.parent]+candidates, a.selection, rng.randrange(1, 2**63), pool)
        save(folder/"league.json", ranking)
    # Validate the best non-incumbent even if the incumbent won the league.
    totals = ranking["totals"]
    best = max(candidates, key=lambda name: totals[Path(name).stem]["fitness"])
    test = folder/"validation.json"
    subprocess.run([sys.executable, str(Path(__file__).with_name("arena.py")), "--repo", str(repo),
                    "--vs", "self", "--strength", "strong", "--level", "strong",
                    "--weights", best, "--other", str(parent), "--workers", str(a.workers),
                    "--deals", str(a.test_deals), "--start", str(rng.randrange(10**9, 10**12)),
                    "--out", str(test)], check=True)
    summary = json.loads(test.read_text(encoding="utf-8"))["summary"]
    promote = (summary["approx_95_pct_by_deal"][0] > 50 and summary["mean_score"] > 0
               and ranking["selected"] == Path(best).stem)
    decision = dict(promoted=promote, candidate=Path(best).stem, seed=a.seed, summary=summary,
                    weights=codex_bot.weights(best if promote else parent))
    save(folder/"decision.json", decision)
    if promote:
        save(current, decision)
        print("新版本通过验证，下次用启动脚本开桌时生效。")
    else:
        print("新版本尚未通过晋级条件，继续使用原有版本。")
    print("结果", folder/"decision.json")


if __name__ == "__main__":
    run()
