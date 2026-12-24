# 记牌推算（本地陪练版）：根据"两副牌总数 − 我手上的 − 全场已出的"精确算出
# 每个点数在【外面三家】合计还剩几张；级牌与红配（红桃级牌/逢人配）分开记录。
#
# 口径：
# - 每点合计剩余张数是【精确数】（硬算，不是估）。
# - 具体在哪家手上【不可知】——预警只提示"外面可能成炸/大牌未出"。
# - 当前为动态级牌：级牌点数占 6 张（两副牌、三种非红桃花色），红桃级牌（红配）占 2 张；
#   其他点数各 8 张，大小王各 2 张，共 108。级牌行不含红配，红配单独一行。
from collections import Counter

from .models import Rank
from .rules import is_wild_card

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


def _is_wild_id(cid: str, level_rank: int) -> bool:
    """红桃级牌 ID，如 H15-0 / H5-1。"""
    return cid.startswith("H") and _rank_of(cid) == int(level_rank)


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

    rows：
      - 普通点数：total=8（王=2），mine/played/outside 为该点数合计。
      - 级牌行：label='级牌X'，total=6（不含红桃级牌），只统计非红配的级牌。
      - 红配行：label='红配'，is_wild=True，total=2，只统计红桃级牌。
    """
    level_rank = int(getattr(game, "level_rank", Rank.R2))
    mine = Counter(_rank_of(c.id) for c in game.hands["User"])
    played = _played_all(game)

    mine_wild = sum(1 for c in game.hands["User"] if is_wild_card(c, Rank(level_rank)))
    mine_level_nonwild = int(mine.get(level_rank, 0)) - mine_wild
    played_wild = 0
    for h in game.history:
        if h.get("action") == "PLAY":
            played_wild += sum(1 for cid in (h.get("cards") or []) if _is_wild_id(cid, level_rank))
    played_level_nonwild = int(played.get(level_rank, 0)) - played_wild

    # 展示顺序：大小王、红配、级牌，再按大→小排其余点数。
    order = [21, 20]
    order.append(("wild", 0))
    order.append(level_rank)
    order.extend(r for r in DISPLAY_ORDER if r not in (21, 20, level_rank))

    rows = []
    alerts = []
    for entry in order:
        if isinstance(entry, tuple) and entry[0] == "wild":
            total = 2
            m, p = mine_wild, played_wild
            row = {
                "rank": 0,
                "label": "红配",
                "total": total,
                "mine": m,
                "played": p,
                "outside": total - m - p,
                "is_wild": True,
                "kind": "wild",
            }
            rows.append(row)
            if row["outside"] > 0:
                alerts.append(f"红配（红桃{RANK_LABEL[level_rank]}逢人配）：外面还有 {row['outside']} 张，对手可能配炸/配同花顺")
            continue

        r = int(entry)
        total = 6 if r == level_rank else TOTAL_PER_RANK[r]
        if r == level_rank:
            m, p = mine_level_nonwild, played_level_nonwild
            label = f"级牌{RANK_LABEL[r]}"
        else:
            m, p = int(mine.get(r, 0)), int(played.get(r, 0))
            label = RANK_LABEL[r]
        row = {
            "rank": r,
            "label": label,
            "total": total,
            "mine": m,
            "played": p,
            "outside": total - m - p,
            "is_wild": False,
            "kind": "level" if r == level_rank else "rank",
        }
        rows.append(row)

    def row_of(r: int):
        return next(x for x in rows if x["rank"] == r and not x.get("is_wild"))

    # ---- 预警（全部基于上面的精确数）----
    # 1) 王与当前级牌：最大控制牌，逐张盯
    for r in (21, 20, level_rank):
        row = row_of(r)
        o = row["outside"]
        if o > 0:
            alerts.append(f"{row['label']}：外面还有 {o} 张（我 {row['mine']}，已出 {row['played']}）")
    # 2) A/K 可能成炸：外面 >=4 张且我手上不足 4 张压不住时提示
    for r in (14, 13):
        if r == level_rank:
            continue
        row = row_of(r)
        if row["outside"] >= 4:
            alerts.append(f"警惕：外面 {row['label']} 还剩 {row['outside']} 张，可能有人握炸")
    # 3) 天王炸风险：大小王外面合计 4 张才可能有人集齐
    kings_outside = row_of(21)["outside"] + row_of(20)["outside"]
    if kings_outside == 4:
        alerts.append("大小王一张未出：存在四大天王炸的可能，出牌留一手")

    return {
        "rows": rows,
        "alerts": alerts,
        "played_total": sum(played.values()),
        "remaining_outside_total": sum(x["outside"] for x in rows),
        "level_rank": level_rank,
        "wild_label": "红配",
    }
