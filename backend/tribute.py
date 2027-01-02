"""掼蛋进贡 / 还贡 / 抗贡规则。

规则版本：固定级牌 2（红桃 2 为逢人配），两副牌 108 张。
- 单下：头游 + 三游同队；末游向头游进贡最大牌（逢人配除外），头游还一张 <=10（逢人配除外），末游先出。
- 内贡（一四游）：头游 + 末游同队；由末游（下游）向头游（上游）进贡一张最大牌，头游还一张 <=10，末游先出。
- 双下：头游 + 二游同队；三游、末游各进贡最大牌；大牌给头游、小牌给二游；两人各还一张 <=10；
  给头游进贡者先出。
- 抗贡：进贡方合计持有两张大王（双下可合计），本局不进贡，由上一局头游先出。
"""
from __future__ import annotations

from typing import Any

from .models import Card, Rank, Suit
from .rules import rank_power

PLAYERS = ["User", "RightBot", "PartnerBot", "LeftBot"]
LEVEL_RANK = int(Rank.R2)  # 当前版本固定级牌 2
RANK_LABELS = {
    3: "3", 4: "4", 5: "5", 6: "6", 7: "7", 8: "8", 9: "9", 10: "10",
    11: "J", 12: "Q", 13: "K", 14: "A", 15: "2", 20: "小王", 21: "大王",
}
SUIT_SYMBOLS = {Suit.HEARTS: "♥", Suit.DIAMONDS: "♦", Suit.CLUBS: "♣", Suit.SPADES: "♠", Suit.JOKER: ""}


def team_of(role: str) -> int:
    return PLAYERS.index(role) % 2


def next_player(role: str) -> str:
    return PLAYERS[(PLAYERS.index(role) + 1) % 4]


def is_wild(card: Card, level_rank: int = LEVEL_RANK) -> bool:
    return card.suit == Suit.HEARTS and int(card.rank) == int(level_rank)


def card_label(card: Card) -> str:
    return f"{SUIT_SYMBOLS.get(card.suit, '')}{RANK_LABELS.get(int(card.rank), str(int(card.rank)))}"


def choose_tribute_card(cards: list[Card], level_rank: int = LEVEL_RANK) -> Card | None:
    """进贡：除红桃级牌（逢人配）外最大的一张牌；级牌按 15 点算。"""
    eligible = [c for c in cards if not is_wild(c, level_rank)]
    if not eligible:
        eligible = list(cards)
    if not eligible:
        return None
    lvl = Rank(int(level_rank))
    return max(eligible, key=lambda c: (rank_power(c.rank, lvl), int(c.rank), c.id))


def return_candidates(
    cards: list[Card],
    level_rank: int = LEVEL_RANK,
    exclude_ids: set[str] | None = None,
) -> list[Card]:
    """还贡候选：手牌全部显示，由玩家自己选择；不再只限 3~10。"""
    exclude_ids = exclude_ids or set()
    pool = [c for c in cards if c.id not in exclude_ids]
    return sorted(pool, key=lambda c: (int(c.rank), c.id))


def choose_return_card(
    cards: list[Card],
    level_rank: int = LEVEL_RANK,
    exclude_ids: set[str] | None = None,
) -> Card | None:
    """自动还贡：选最小可选牌。"""
    cands = return_candidates(cards, level_rank, exclude_ids)
    return cands[0] if cands else None


def build_tribute_summary(info: dict[str, Any]) -> str:
    parts = []
    for t in info.get("tributes") or []:
        parts.append(f"{t['from']}→{t['to']} 进贡 {t['label']}")
    for r in info.get("returns") or []:
        parts.append(f"{r['from']}→{r['to']} 还贡 {r['label']}")
    for p in info.get("pending_returns") or []:
        parts.append(f"等待 {p['from']} 选择还贡牌")
    first_player = info.get("first_player")
    if info.get("mode") == "double":
        parts.append(f"双下进贡；{first_player} 先出")
    elif info.get("one_four"):
        parts.append(f"内贡（一四游）：末游向头游进贡；{first_player} 先出")
    elif info.get("mode") == "single":
        parts.append(f"单下进贡；{first_player} 先出")
    return "；".join(parts)


def is_anti_tribute(giver_cards: list[Card]) -> bool:
    return sum(1 for c in giver_cards if int(c.rank) == int(Rank.R_BIG)) >= 2


def _empty_info(first_player: str | None = None, reason: str = "") -> dict[str, Any]:
    return {
        "mode": "none",
        "anti": False,
        "tributes": [],
        "returns": [],
        "pending_returns": [],
        "first_player": first_player,
        "summary": reason,
        "level_rank": LEVEL_RANK,
        "one_four": False,
    }


def resolve_tribute(
    hands: dict[str, list[Card]],
    previous_result: dict | None,
    level_rank: int = LEVEL_RANK,
    defer_user_return: bool = False,
) -> dict[str, Any]:
    """在发牌后、出牌前执行进贡/还贡，原地修改 hands 并返回信息。

    defer_user_return=True 时，User 作为收贡者的还贡不自动选，
    返回 pending_returns 供前端让玩家自己选牌。
    """
    if not previous_result:
        return _empty_info(None, "")

    order = previous_result.get("rank_order") or previous_result.get("winner_order") or []
    order = [str(p) for p in order if str(p) in PLAYERS]
    if len(order) < 4:
        return _empty_info(None, "")

    first, second, third, fourth = order[:4]
    one_four = False
    if team_of(first) == team_of(second):
        mode = "double"
        givers = [third, fourth]
        receivers = [first, second]
    elif team_of(first) == team_of(third):
        mode = "single"
        givers = [fourth]
        receivers = [first]
    else:
        # 一四游：头游与末游同队；按本规则同样由末游进贡给头游
        mode = "single"
        one_four = True
        givers = [fourth]
        receivers = [first]

    if is_anti_tribute([c for p in givers for c in hands.get(p, [])]):
        holders = []
        for giver in givers:
            count = sum(1 for c in hands.get(giver, []) if int(c.rank) == int(Rank.R_BIG))
            if count:
                holders.append({"player": giver, "count": count})
        holder_text = "、".join(f"{h['player']} 持有 {h['count']} 张大王" for h in holders)
        return {
            "mode": mode,
            "anti": True,
            "big_joker_holders": holders,
            "tributes": [],
            "returns": [],
            "pending_returns": [],
            "first_player": first,
            "summary": f"抗贡：{holder_text}（合计 {sum(h['count'] for h in holders)} 张大王），本局不进贡；上游（头游）{first} 先出。",
            "level_rank": level_rank,
            "one_four": one_four,
        }

    entries: list[dict[str, Any]] = []
    for giver in givers:
        card = choose_tribute_card(hands.get(giver, []), level_rank)
        if card is None:
            continue
        entries.append({"from": giver, "card": card})

    if mode == "double":
        # 大牌给头游，小牌给二游；同点数时头游下家优先给头游。
        priority = next_player(first)
        lvl = Rank(int(level_rank))
        entries.sort(key=lambda e: (-rank_power(e["card"].rank, lvl), 0 if e["from"] == priority else 1, PLAYERS.index(e["from"])))
        pairs = list(zip(receivers, entries))
    else:
        pairs = [(receivers[0], entries[0])] if entries else []

    tributes_out: list[dict[str, Any]] = []
    returns_out: list[dict[str, Any]] = []
    pending_returns: list[dict[str, Any]] = []
    first_player = first

    for receiver, entry in pairs:
        giver = entry["from"]
        card = entry["card"]
        # 进贡牌从进贡者手牌交给收贡者
        try:
            hands[giver].remove(card)
        except ValueError:
            pass
        hands[receiver].append(card)
        hands[receiver].sort(key=lambda c: int(c.rank))
        tributes_out.append({
            "from": giver,
            "to": receiver,
            "card": card.id,
            "label": card_label(card),
            "rank": int(card.rank),
        })

        if defer_user_return and receiver == "User":
            # 还贡时显示玩家全部手牌（不再只限 3~10），由玩家自己选。
            cands = return_candidates(hands[receiver], level_rank)
            if cands:
                pending_returns.append({
                    "from": receiver,
                    "to": giver,
                    "tribute_card": card.id,
                    "candidates": [c.id for c in cands],
                })
            else:
                # 无牌可还时仍按自动兜底处理，避免卡死
                ret = choose_return_card(hands[receiver], level_rank, exclude_ids={card.id})
                if ret is not None:
                    try:
                        hands[receiver].remove(ret)
                    except ValueError:
                        pass
                    hands[giver].append(ret)
                    hands[giver].sort(key=lambda c: int(c.rank))
                    returns_out.append({
                        "from": receiver,
                        "to": giver,
                        "card": ret.id,
                        "label": card_label(ret),
                        "rank": int(ret.rank),
                    })
        else:
            ret = choose_return_card(hands[receiver], level_rank, exclude_ids={card.id})
            if ret is not None:
                try:
                    hands[receiver].remove(ret)
                except ValueError:
                    pass
                hands[giver].append(ret)
                hands[giver].sort(key=lambda c: int(c.rank))
                returns_out.append({
                    "from": receiver,
                    "to": giver,
                    "card": ret.id,
                    "label": card_label(ret),
                    "rank": int(ret.rank),
                })
        # 双下时给头游进贡者先出；单下时末游先出
        if receiver == first:
            first_player = giver

    hands[first] = sorted(hands.get(first, []), key=lambda c: int(c.rank))
    hands[first_player] = sorted(hands.get(first_player, []), key=lambda c: int(c.rank))

    info = {
        "mode": mode,
        "anti": False,
        "tributes": tributes_out,
        "returns": returns_out,
        "pending_returns": pending_returns,
        "first_player": first_player,
        "level_rank": level_rank,
        "one_four": one_four,
    }
    info["summary"] = build_tribute_summary(info)
    return info
