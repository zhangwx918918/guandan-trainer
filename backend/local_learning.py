"""本地策略经验记录（离线自对弈/调参用）。

设计目标：
- 每局记录配置、对手、胜负、基础分、剩余手数等，供后续学习器筛选参数；
- 不修改策略默认值，不参与线上对局决策；
- 文件追加写入 benchmarks/results/selfplay_experience.jsonl，可随时删除重建。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "benchmarks" / "results" / "selfplay_experience.jsonl"


def record(record: dict, path: Path | None = None) -> None:
    """追加一条经验记录。"""
    p = Path(path) if path else DEFAULT_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(record)
    payload.setdefault("ts", time.time())
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(payload, ensure_ascii=False) + "\n")


def load(limit: int | None = None, path: Path | None = None) -> list[dict]:
    """读取经验记录；文件不存在返回空列表。"""
    p = Path(path) if path else DEFAULT_PATH
    if not p.exists():
        return []
    rows = []
    with p.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    if limit is not None:
        rows = rows[-int(limit):]
    return rows


def summarize(rows: list[dict]) -> dict:
    """按 profile/opponent 汇总胜率。"""
    out: dict[str, dict] = {}
    for r in rows:
        key = f"{r.get('profile', '?')}|{r.get('opponent', '?')}"
        item = out.setdefault(key, {"games": 0, "wins": 0, "score": 0.0})
        item["games"] += 1
        item["wins"] += 1 if r.get("win") else 0
        item["score"] += float(r.get("signed_base") or 0.0)
    for item in out.values():
        item["win_rate"] = item["wins"] / item["games"] if item["games"] else 0.0
        item["mean_score"] = item["score"] / item["games"] if item["games"] else 0.0
    return out
