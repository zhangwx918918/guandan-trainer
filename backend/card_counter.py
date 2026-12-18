# 记牌推算（本地陪练版新增，2026-12-08）：
# 根据"两副牌总数 − 我手上的 − 全场已出的"精确算出每个点数在【外面三家】合计还剩几张。
#
# 口径（面板向学员标明）：
# - 每点合计剩余张数是【精确数】（硬算，不是估）。
# - 具体在哪家手上【不可知】——预警只提示"外面可能成炸/大牌未出"，不假装知道谁拿着。
# - 本项目为固定级牌 2 版（红桃2=逢人配），无升级换级，总牌数恒定：
#   点数 3..2 各 8 张，小王/大王各 2 张，共 108。
from collections import Counter

# rank 内部编码与 backend/models.py::Rank 一致
RANK_LABEL = {
    3: "3", 4: "4", 5: "5", 6: "6", 7: "7", 8: "8", 9: "9", 10: "10",
    11: "J", 12: "Q", 13: "K", 14: "A", 15: "2", 20: "小王", 21: "大王",
}
TOTAL_PER_RANK = {r: (2 if r in (20, 21) else 8) for r in RANK_LABEL}
# 展示顺序：大 → 小（记牌先记大牌）
DISPLAY_ORDER = [21, 20, 15, 14, 13, 12, 11, 10, 9, 8, 7, 6, 5, 4, 3]


def _rank_of(cid: str) -> int:
    try:
        return int(cid.split("-")[0][1:])
    except (ValueError, IndexError):
        return 0


def _played_all(game) -> Counter:
    """全场（含我）已出的牌，按点数计数。history 里 PLAY 记录带 cards 字段。"""
    cnt = Counter()
    for h in game.history:
        if h.get("action") == "PLAY":
            for cid in h.get("cards") or []:
                r = _rank_of(cid)
                if r:
                    cnt[r] += 1
    return cnt


def build_card_count(game) -> dict:
    """返回 {rows, alerts, played_total, remaining_outside_total}。
    rows: 每点 {rank, label, total, mine, played, outside, wild_outside(仅2)}
    alerts: 预警列表（字符串），只基于精确数说话。
    """
    mine = Counter(_rank_of(c.id) for c in game.hands["User"])
    played = _played_all(game)
    rows = []
    alerts = []
    for r in DISPLAY_ORDER:
        total = TOTAL_PER_RANK[r]
        m = int(mine.get(r, 0))
        p = int(played.get(r, 0))
        outside = total - m - p
        rows.append({
            "rank": r,
            "label": RANK_LABEL[r],
            "total": total,
            "mine": m,
            "played": p,
            "outside": outside,
        })

    # ---- 预警（全部基于上面的精确数）----
    # 1) 王与2：最大控制牌，逐张盯
    for r in (21, 20, 15):
        row = next(x for x in rows if x["rank"] == r)
        o = row["outside"]
        if o > 0:
            alerts.append(f"{row['label']}：外面还有 {o} 张（我 {row['mine']}，已出 {row['played']}）")
    # 2) A/K 可能成炸：外面 >=4 张且我手上不足 4 张压不住时提示
    for r in (14, 13):
        row = next(x for x in rows if x["rank"] == r)
        if row["outside"] >= 4:
            alerts.append(f"警惕：外面 {row['label']} 还剩 {row['outside']} 张，可能有人握炸")
    # 3) 红桃2（逢人配）单独盯：id 前缀 H15
    wild_total = 2
    wild_mine = sum(1 for c in game.hands["User"] if c.id.startswith("H15-"))
    wild_played = 0
    for h in game.history:
        if h.get("action") == "PLAY":
            wild_played += sum(1 for cid in (h.get("cards") or []) if cid.startswith("H15-"))
    wild_outside = wild_total - wild_mine - wild_played
    if wild_outside > 0:
        alerts.append(f"红桃2(逢人配)：外面还有 {wild_outside} 张，对手可能配炸/配同花顺")
    # 4) 天王炸风险：大小王外面合计 4 张才可能有人集齐
    kings_outside = next(x for x in rows if x["rank"] == 21)["outside"] + next(x for x in rows if x["rank"] == 20)["outside"]
    if kings_outside == 4:
        alerts.append("大小王一张未出：存在四大天王炸的可能，出牌留一手")

    return {
        "rows": rows,
        "alerts": alerts,
        "played_total": sum(played.values()),
        "remaining_outside_total": sum(x["outside"] for x in rows),
    }