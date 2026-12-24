"""本地策略自对弈进化的状态/参数读写。"""
from __future__ import annotations

import json
from pathlib import Path

POLICY_PATH = Path(__file__).resolve().with_name("local_policy_params.json")

DEFAULT_STRONG = {
    "samples": 24,
    "roots": 5,
    "budget_ms": 38.0,
    "ab_nodes": 6000,
    "search_total": 38,
    "search_min_opp": 6,
    "search_gap_total": 64,
    "search_gap": 8.0,
    "pimc_min_mean": 180.0,
    "pimc_min_mean_small": 240.0,
    "pimc_stderr": 1.35,
    "lead_partition_bonus": 10.0,
    "lead_structure_weight": 0.65,
    "lead_wild_penalty": 6.5,
    "lead_soft_boss_penalty": 7.5,
    "lead_single_bonus": 11.8,
    "lead_pair_bonus": 12.5,
    "lead_bomb_penalty": 120.0,
    "pass_offset": 0.0,
    "bomb_prob_weight": 0.0,
    "bomb_count_weight": 0.0,
}


def load_state(path: Path | None = None) -> dict:
    p = Path(path) if path else POLICY_PATH
    if not p.exists():
        return {"generation": 0, "params": {}, "history": []}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("params", {})
            data.setdefault("history", [])
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return {"generation": 0, "params": {}, "history": []}


def save_state(state: dict, path: Path | None = None) -> None:
    p = Path(path) if path else POLICY_PATH
    p.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def effective_params(state: dict) -> dict:
    out = dict(DEFAULT_STRONG)
    out.update({k: v for k, v in (state.get("params") or {}).items() if k in out})
    return out
