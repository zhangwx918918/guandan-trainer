"""把一局掼蛋导出为 PBN 风格的文本文件（.pbn）。

参考 Bridge PBN 的 tag 结构：
- Event / Site / Date / Board / North / East / South / West / Deal / Result / Play
- Guandan 不是桥牌：没有叫牌和庄家，Deal 使用两副牌的物理牌 ID；
- Play 使用 N/E/S/W:牌 的形式，PASS / ROUND_END 为掼蛋扩展；
- 额外加入 GuandanLevel / GuandanTeams 等标签，方便程序读取。
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

POSITION = {
    "PartnerBot": "N",
    "RightBot": "E",
    "User": "S",
    "LeftBot": "W",
}
POS_ORDER = ("N", "E", "S", "W")
PLAYER_BY_POS = {v: k for k, v in POSITION.items()}
SUIT_ORDER = {"S": 0, "H": 1, "D": 2, "C": 3, "J": 4}


def _esc(value) -> str:
    return str(value if value is not None else "").replace('"', '\\"').replace("\n", " ")


def _sorted_cards(cards) -> list[str]:
    def key(cid):
        s = str(cid)
        suit = SUIT_ORDER.get(s[0], 9)
        try:
            rank = int(s[1:].split("-")[0])
        except (ValueError, IndexError):
            rank = 0
        return (suit, rank, s)
    return sorted([str(c) for c in (cards or [])], key=key)


def _deal_value(initial_hands: dict) -> str:
    parts = []
    for pos in POS_ORDER:
        player = PLAYER_BY_POS[pos]
        cards = _sorted_cards((initial_hands or {}).get(player) or [])
        parts.append(f"{pos}: {' '.join(cards) if cards else '-'}")
    return "  ".join(parts)


def _play_value(history) -> str:
    tokens = []
    for ev in history or []:
        action = ev.get("action")
        player = ev.get("player")
        pos = POSITION.get(player, "?")
        if action == "PLAY":
            cards = "+".join(str(c) for c in (ev.get("cards") or []))
            tokens.append(f"{pos}:{cards}")
        elif action == "PASS":
            tokens.append(f"{pos}:PASS")
        elif action == "ROUND_END":
            winner = ev.get("winner")
            wpos = POSITION.get(winner, "-") if winner else "-"
            tokens.append(f"ROUND_END({wpos})")
    return " ".join(tokens)


def to_pbn(data: dict, saved_at: float | None = None) -> str:
    game_id = str(data.get("game_id") or "unknown")
    result = data.get("result") or {}
    info = result.get("info") or {}
    scores = result.get("scores") or {}
    rank_order = data.get("winner_order") or result.get("rank_order") or []
    ts = saved_at
    if ts is None:
        try:
            ts = float(data.get("saved_at"))
        except (TypeError, ValueError):
            ts = None
    dt = datetime.fromtimestamp(ts) if ts else datetime.now()
    date = dt.strftime("%Y.%m.%d")
    time_s = dt.strftime("%H:%M:%S")
    level = int(data.get("level_rank") or 15)
    level_label = "2" if level == 15 else str(level)
    ns = scores.get("User", 0) + scores.get("PartnerBot", 0)
    ew = scores.get("RightBot", 0) + scores.get("LeftBot", 0)
    result_text = f"NS {ns:+d} : EW {ew:+d}"
    if info.get("type"):
        result_text += f" ({info['type']})"
    lines = [
        "% Guandan PBN-style export",
        "% Deal uses physical card IDs (two decks). Play tokens: N/E/S/W:cards, PASS, ROUND_END.",
        f'[Event "Guandan Trainer"]',
        f'[Site "Local"]',
        f'[Date "{date}"]',
        f'[Time "{time_s}"]',
        f'[Board "{_esc(game_id)}"]',
        f'[Application "guandan-trainer"]',
        f'[North "PartnerBot"]',
        f'[East "RightBot"]',
        f'[South "User"]',
        f'[West "LeftBot"]',
        f'[Deal "{_esc(_deal_value(data.get("initial_hands") or {}))}"]',
        f'[GuandanLevel "{_esc(level_label)}"]',
        f'[GuandanLevelRank "{level}"]',
        f'[GuandanTeams "NS: User+PartnerBot vs EW: RightBot+LeftBot"]',
        f'[Scoring "Guandan"]',
        f'[Result "{_esc(result_text)}"]',
        f'[GuandanRankOrder "{_esc(" ".join(rank_order))}"]',
        f'[GuandanScores "{_esc(" ".join(f"{p}:{v}" for p, v in scores.items()))}"]',
        f'[Play "{_esc(_play_value(data.get("history") or []))}"]',
        "",
    ]
    return "\n".join(lines)


def pbn_path_for(history_dir: Path, game_id: str, ts: str | None = None) -> Path:
    if ts:
        return history_dir / f"{ts}_{game_id}.pbn"
    return history_dir / f"{game_id}.pbn"
