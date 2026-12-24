#!/usr/bin/env python3
"""自对弈参数学习器（参数级，离线）。

用固定牌局 + 固定种子比较候选配置，记录到 benchmarks/results/selfplay_experience.jsonl，
并输出当前最好的候选配置。默认不自动写回 tactics_data.json；需要有人确认提升后再应用。
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import backend.ai_client as aicl  # noqa: E402
from backend.local_learning import record  # noqa: E402
from benchmarks.phase1_local_baseline import play_one, summarize  # noqa: E402


def _mutate(base: dict, key: str, value) -> dict:
    c = copy.deepcopy(base)
    if key.startswith("following."):
        section, field = key.split(".", 1)
        c[section][field] = value
    elif key.startswith("intercept."):
        section, field = key.split(".", 1)
        c[section][field] = value
    else:
        c[key] = value
    return c


def evaluate(cfg: dict, seeds: int = 25, rotations: int = 2, orientations: int = 2,
             strength: str | None = None) -> dict:
    saved = copy.deepcopy(aicl._LOCAL_FALLBACK_CFG)
    old_strength = os.environ.get("MASTER_BOT_STRENGTH")
    if strength is not None:
        os.environ["MASTER_BOT_STRENGTH"] = strength
    aicl._LOCAL_FALLBACK_CFG.clear()
    aicl._LOCAL_FALLBACK_CFG.update(cfg)
    out = {}
    for opp in ("legacy_no_hand_opt", "random"):
        rec = []
        for seed in range(seeds):
            for rot in range(rotations):
                for ori in range(orientations):
                    rec.append(play_one(seed, rot, ori, opp, 2000, "local_script"))
        out[opp] = summarize(rec, "local_script")
    aicl._LOCAL_FALLBACK_CFG.clear()
    aicl._LOCAL_FALLBACK_CFG.update(saved)
    if old_strength is None:
        os.environ.pop("MASTER_BOT_STRENGTH", None)
    else:
        os.environ["MASTER_BOT_STRENGTH"] = old_strength
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seeds", type=int, default=25)
    parser.add_argument("--rotations", type=int, default=2)
    parser.add_argument("--orientations", type=int, default=2)
    parser.add_argument("--out", default="benchmarks/results/selfplay_learned.json")
    args = parser.parse_args()

    base = copy.deepcopy(aicl._LOCAL_FALLBACK_CFG)
    engine = str(base.get("engine") or "v15")
    if engine in ("v3", "master"):
        candidates = [
            ("v3_fast", base, "fast"),
            ("v3_strong", base, "strong"),
            ("v3_max", base, "max"),
        ]
    else:
        candidates = [("v15", base, None)]
        # 围绕已知有效方向做小范围搜索；不引入未验证的控制-优先分支。
        for value in (10, 11):
            candidates.append((f"opp_low_{value}", _mutate(base, "leader.opp_low_threshold", value), None))
        for value in (8, 10, 11):
            candidates.append((f"yield_max_{value}", _mutate(base, "following.yield_teammate_max_count", value), None))
        candidates.append(("no_yield_when_opp_low_false", _mutate(base, "leader.no_yield_when_opp_low", False), None))
        candidates.append(("avoid_same_count_leading_false", _mutate(base, "leader.avoid_same_count_when_leading", False), None))

    results = []
    for name, cfg, strength in candidates:
        s = evaluate(cfg, args.seeds, args.rotations, args.orientations, strength=strength)
        legacy = s["legacy_no_hand_opt"]["candidate_win_rate"]
        random_ = s["random"]["candidate_win_rate"]
        results.append((name, cfg, legacy, random_))
        print(f"{name:35s} legacy={legacy:.3%} random={random_:.3%}", flush=True)
        record({
            "profile": name,
            "opponent": "legacy_no_hand_opt|random",
            "games": 2 * (args.seeds * args.rotations * args.orientations),
            "win": legacy > 0.8175,
            "legacy_win_rate": legacy,
            "random_win_rate": random_,
            "config": cfg,
        })

    # 目标：legacy 提升；random 不能低于 90%。
    feasible = [(l, r, name, cfg) for name, cfg, l, r in results if r >= 0.90]
    if not feasible:
        feasible = [(l, r, name, cfg) for name, cfg, l, r in results]
    l, r, name, cfg = max(feasible, key=lambda x: (x[0], x[1]))
    print(f"BEST {name} legacy={l:.3%} random={r:.3%}")
    out = Path(ROOT / args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"best_profile": name, "legacy_win_rate": l, "random_win_rate": r, "config": cfg}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
