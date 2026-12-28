"""导入掼蛋版 PBN 文本（由 pbn_export 生成，或同结构的文件）。"""
from __future__ import annotations

import logging
import re

from backend.game_engine import GuandanGame
from backend.models import Card, Rank, Suit

POS_TO_PLAYER = {
    "N": "PartnerBot",
    "E": "RightBot",
    "S": "User",
    "W": "LeftBot",
}
PLAYER_TO_POS = {v: k for k, v in POS_TO_PLAYER.items()}


class _ImportGame(GuandanGame):
    def save_history(self):
        pass


def _unescape(value: str) -> str:
    return value.replace('\\"', '"')


def parse_tags(text: str) -> dict:
    tags = {}
    for m in re.finditer(r'^\[([A-Za-z0-9_]+)\s+"((?:\\.|[^"])*)"\]\s*$', text, re.M):
        tags[m.group(1)] = _unescape(m.group(2))
    return tags


def _parse_deal(deal: str) -> dict:
    parts = {}
    for m in re.finditer(r'([NESW]):\s*(.*?)(?=\s+[NESW]:|$)', deal, re.S):
        pos, raw = m.group(1), m.group(2).strip()
        cards = [x for x in raw.split() if x and x != "-"]
        parts[POS_TO_PLAYER[pos]] = cards
    if set(parts) != {"User", "RightBot", "PartnerBot", "LeftBot"}:
        raise ValueError("PBN Deal 缺少四家手牌")
    if any(len(v) > 27 for v in parts.values()):
        raise ValueError("PBN Deal 手牌数超过 27")
    return parts


def _parse_play(play: str):
    return [tok for tok in play.split() if tok]


def _rank(cid: str) -> Rank:
    suit = Suit(cid[0])
    rank = int(cid[1:].split("-")[0])
    return Card(suit, Rank(rank), id=cid)


def import_pbn(text: str) -> dict:
    tags = parse_tags(text)
    if "Deal" not in tags or "Play" not in tags:
        raise ValueError("PBN 缺少 Deal 或 Play")
    initial_hands = _parse_deal(tags["Deal"])
    game_id = tags.get("Board") or "imported"
    level = int(tags.get("GuandanLevelRank") or 15)
    if level == 2:
        level = 15

    game = _ImportGame(game_id)
    game.players = ["User", "RightBot", "PartnerBot", "LeftBot"]
    game.hands = {p: [_rank(cid) for cid in initial_hands.get(p, [])] for p in game.players}
    game.initial_hands = {p: list(v) for p, v in initial_hands.items()}
    game.level_rank = Rank(level)
    game.state = "playing"
    game.history = []
    game.last_move = None
    game.last_move_player_idx = -1
    game.pass_count = 0
    game.finished_players = []
    game.score_manager = type(game.score_manager)()

    tokens = _parse_play(tags["Play"])
    first_player = None
    for tok in tokens:
        m = re.match(r'^([NESW]):(.+)$', tok)
        if m:
            first_player = POS_TO_PLAYER[m.group(1)]
            break
    game.current_turn_index = game.players.index(first_player) if first_player else 0

    old_level = logging.getLogger("guandan.game_engine").level
    logging.getLogger("guandan.game_engine").setLevel(logging.WARNING)
    try:
        for tok in tokens:
            if tok.startswith("ROUND_END"):
                continue
            m = re.match(r'^([NESW]):(.+)$', tok)
            if not m:
                continue
            pos, body = m.group(1), m.group(2)
            role = POS_TO_PLAYER[pos]
            if role != game.players[game.current_turn_index]:
                raise ValueError(f"Play 顺序不符：{tok}")
            moves = game.get_legal_moves_for_current_player()
            if body == "PASS":
                idx = next((i for i, mv in enumerate(moves) if int(mv.get("type") or 0) == 0), None)
            else:
                cards = set(body.split("+"))
                idx = next((i for i, mv in enumerate(moves) if set(mv.get("card_ids") or []) == cards), None)
            if idx is None:
                raise ValueError(f"无法在合法出牌中找到：{tok}")
            res = game.execute_move(role, idx, moves)
            if isinstance(res, dict) and res.get("error"):
                raise ValueError(f"PBN 出牌非法：{tok}")
    finally:
        logging.getLogger("guandan.game_engine").setLevel(old_level)

    result = {}
    scores = {}
    for part in (tags.get("GuandanScores") or "").split():
        if ":" in part:
            p, v = part.split(":", 1)
            try:
                scores[p] = int(v)
            except ValueError:
                pass
    rank_order = [p for p in (tags.get("GuandanRankOrder") or "").split() if p]
    info_type = ""
    final_paren = re.search(r'\(([^()]*)\)\s*$', tags.get("Result") or "")
    if final_paren:
        info_type = final_paren.group(1)
    if scores or rank_order:
        result = {"scores": scores, "rank_order": rank_order, "info": {"type": info_type}}
    elif game.final_result:
        result = game.final_result

    return {
        "game_id": game_id,
        "players": list(game.players),
        "initial_hands": initial_hands,
        "winner_order": rank_order,
        "history": list(game.history),
        "result": result,
        "level_rank": int(game.level_rank),
        "level_state": game.level_state,
        "imported": True,
    }
