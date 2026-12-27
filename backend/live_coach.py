# 实时教练（本地陪练版新增，2026-12-08）：
# 轮到 User 出牌时，从引擎枚举的合法出牌中选一手推荐，并给一句大白话理由。
# 与 coach.py（赛后复盘）互补：本模块管"打的时候教你怎么出"。
#
# 设计要点：
# - 合法候选由引擎枚举（与 /moves 同源），LLM 只做选择题，杜绝幻觉非法牌。
# - 候选过多时按启发式裁剪到 <=40 个（保留 PASS、全部炸弹、每牌型最小/最大若干）。
# - LLM 失败/超时 → 启发式兜底推荐（先走小牌、留炸收尾、队友领先不压），永不空手。
# - 按 (game_id, seq) 缓存：同一回合重复请求不重复调用 LLM。
import asyncio
import json
import os
import re
import time
from typing import Optional

from backend.llm_config import LLMConfigManager
from backend.logger import get_logger
from backend.coach import (
    _card_label,
    _card_rank,
    _count_ranks,
    _hand_summary,
    _legible_hand,
    _wild_count,
)

log = get_logger(__name__)

COACH_TIMEOUT = float(os.getenv("COACH_LLM_TIMEOUT_SECONDS", "60"))
MAX_CANDIDATES = 40

# 进程内缓存：game_id -> {"seq": int, "advice": dict}
_live_cache: dict = {}
# 每局最近若干条教学日志（供前端"复盘日志"面板实时展示）
_coach_log: dict = {}
COACH_LOG_MAX = 60

TEAMMATE = "PartnerBot"
OPPONENTS = ("LeftBot", "RightBot")

TEACHING_PRINCIPLES = (
    "教学原则（按优先级）：\n"
    "1. 先走小牌：开局和中局优先清掉手里的小单张、小对子，把大牌留作控制。\n"
    "2. 留炸收尾、少动炸弹：炸弹是战略资源，除非能直接走完、对手只剩1-2张要跑、"
    "或必须夺回出牌权，否则不轻易动炸弹，更不要拆炸弹当散牌出。\n"
    "3. 队友领先不压：桌面上最大的一手是队友(PartnerBot)出的且没人压得住时，通常 PASS 让路，"
    "除非自己能一手走完。\n"
    "4. 对手剩牌少才动炸弹：对手剩 1-2 张时，用大牌/炸弹封死，不放小牌。\n"
    "5. 红桃2是万能牌（逢人配），优先留着配炸弹/同花顺，不当普通牌浪费。\n"
    "6. 三带二别带大对子：对A/对2 当踢脚是浪费。\n"
    "7. 能一手走完就直接走完。"
)


def _moves_brief(moves: list) -> list:
    """把引擎合法出牌转成给 LLM 看的紧凑列表。"""
    out = []
    for m in moves:
        out.append({
            "id": int(m["id"]),
            "desc": m.get("desc") or "",
            "n": len(m.get("card_ids") or []),
        })
    return out


def _prune_candidates(moves: list) -> list:
    """候选过多时裁剪：PASS + 全部炸弹 + 每种牌型保留最小2个/最大1个 + 一手走完的牌。"""
    if len(moves) <= MAX_CANDIDATES:
        return moves
    keep = {}
    by_type = {}
    for m in moves:
        t = int(m.get("type") or 0)
        if t == 0 or t >= 20:  # PASS 与炸弹/同花顺/天王全保留
            keep[int(m["id"])] = m
            continue
        by_type.setdefault(t, []).append(m)
    for t, ms in by_type.items():
        ms_sorted = sorted(ms, key=lambda m: (int(m.get("rank") or 0), len(m.get("card_ids") or [])))
        for m in ms_sorted[:2]:
            keep[int(m["id"])] = m
        if len(ms_sorted) > 2:
            keep[int(ms_sorted[-1]["id"])] = ms_sorted[-1]
    return sorted(keep.values(), key=lambda m: int(m["id"]))


def _polaris_reason(mv: dict, game) -> str:
    """Polaris 选牌后的简短教学理由（不调用大模型）。"""
    t = int(mv.get("type") or 0)
    desc = mv.get("desc") or "不出"
    if t == 0:
        last_player = (game.last_move or {}).get("player")
        if last_player == TEAMMATE:
            return "Polaris 建议让队友继续控场，这一手 PASS，不压自己人。"
        return "Polaris 建议先忍一手，保留实力，等更好的出牌机会。"
    hand_len = len(game.hands.get("User", []))
    if len(mv.get("card_ids") or []) >= hand_len:
        return f"Polaris 找到一手走完：{desc}。"
    if t >= 20:
        return f"Polaris 建议用「{desc}」夺回出牌权。"
    if (game.last_move or {}).get("player") == TEAMMATE:
        return f"Polaris 推荐出「{desc}」，在配合队友的同时保持牌型效率。"
    return f"Polaris 推荐出「{desc}」，结合当前级牌、剩余牌和牌型效率更稳。"


def _polaris_advice(game, moves: list):
    """用 Polaris 为 User 算一手推荐；失败返回 None，交给原 LLM/启发式兜底。"""
    try:
        from backend.local_strategy_v5 import _polaris
        hand_ids = [c.id for c in game.hands["User"]]
        remaining = {p: len(game.hands[p]) for p in game.players}
        strength = os.getenv("POLARIS_COACH_STRENGTH", "max")
        explain = {}
        move_id = _polaris().choose_move(
            "User",
            moves,
            last_move=game.last_move,
            remaining_counts=remaining,
            hand_cards=hand_ids,
            history=game.history,
            finished_players=game.finished_players,
            strength=strength,
            level_rank=int(game.level_rank),
            explain=explain,
        )
        mv = next((m for m in moves if int(m["id"]) == int(move_id)), None)
        if mv is None:
            return None
        return {"id": int(move_id), "reason": _polaris_reason(mv, game)}
    except Exception as exc:  # noqa: BLE001
        log.warning(f"[LiveCoach] Polaris 推荐失败，回退原教练: {exc}")
        return None


def _heuristic_pick(moves: list, last_move: Optional[dict], remaining: dict) -> dict:
    """启发式兜底：返回 {id, reason}。原则与教学原则一致。"""
    hand_len_user = int(remaining.get("User", 27))
    plays = [m for m in moves if int(m.get("type") or 0) != 0]
    passes = [m for m in moves if int(m.get("type") or 0) == 0]

    # 一手走完
    for m in plays:
        if len(m.get("card_ids") or []) == hand_len_user:
            return {"id": int(m["id"]), "reason": "这一手能把牌全部出完，直接走完，别犹豫。"}

    last_player = (last_move or {}).get("player")
    opp_min = min(int(remaining.get(p, 27)) for p in OPPONENTS)

    if last_player == TEAMMATE and passes:
        # 队友领先：除非能走完（上面已判），否则让路
        return {"id": int(passes[0]["id"]), "reason": "桌上最大的是队友的牌，让他继续控场，你 PASS 让路，别压自己人。"}

    normals = [m for m in plays if int(m.get("type") or 0) < 20]
    bombs = [m for m in plays if int(m.get("type") or 0) >= 20]

    if normals:
        # 先走小牌：普通牌型里挑 rank 最小的
        pick = min(normals, key=lambda m: (int(m.get("rank") or 0), len(m.get("card_ids") or [])))
        return {"id": int(pick["id"]), "reason": f"先走小牌（{pick.get('desc')}），把手里的小牌清掉，大牌和炸弹留着控场收尾。"}

    if bombs and opp_min <= 2:
        pick = min(bombs, key=lambda m: (int(m.get("rank") or 0), len(m.get("card_ids") or [])))
        return {"id": int(pick["id"]), "reason": f"对手只剩{opp_min}张要跑了，用{pick.get('desc')}封住，不放他走。"}

    if passes:
        return {"id": int(passes[0]["id"]), "reason": "现在没有合适的小牌可出，动炸弹不划算，先 PASS 忍一手，等机会。"}
    # 理论上不会到这里（moves 至少含 PASS 或首发全量）
    pick = plays[0] if plays else moves[0]
    return {"id": int(pick["id"]), "reason": f"出{pick.get('desc')}。"}


def _direction_hint(mv: dict, last_move: Optional[dict]) -> str:
    """中高级方向提示：只说打法方向，不给具体点数/张数（由引擎牌型字段确定性生成）。"""
    t = int(mv.get("type") or 0)
    if t == 0:
        last_player = (last_move or {}).get("player")
        if last_player == TEAMMATE:
            return "方向：让路。桌上最大的是队友的牌，这一手不压自己人。"
        return "方向：忍一手。现在硬压不划算，保留实力等机会。"
    if t == 100:
        return "方向：终极控制。动用最大威慑夺回出牌权。"
    if t >= 20:
        return "方向：夺回出牌权。用强力牌型压住场面（要不要动炸弹，你自己权衡）。"
    if t == 1:
        return "方向：走小单张。把手里最小的散牌清掉，大牌留着控场。"
    if t == 2:
        return "方向：走小对子。清掉小对子，别拆大对子。"
    if t in (3, 4):
        return "方向：走三张组合。三带二别带大对子当踢脚。"
    if t in (5, 6, 7):
        return "方向：走连牌组合。顺子/连对/钢板整段清牌，效率高。"
    return "方向：主动出牌。"


def _build_prompt(game, moves: list) -> str:
    hand_ids = [c.id for c in game.hands["User"]]
    remaining = {p: len(game.hands[p]) for p in game.players}
    last = game.last_move
    if last:
        table_line = f"桌面当前最大：{last.get('player')} 出的「{last.get('desc')}」"
        if last.get("player") == TEAMMATE:
            table_line += "（这是你的队友）"
        elif last.get("player") == "User":
            table_line += "（你自己出的，其他人都没压上，现在你继续自由出牌）"
    else:
        table_line = "桌面为空，你首发，可以自由出任意牌型"
    recent = [
        {"player": h.get("player"), "action": h.get("action"), "desc": h.get("desc") or ""}
        for h in game.history[-10:]
        if h.get("player")
    ]
    brief = _moves_brief(moves)
    lines = [
        "你是掼蛋陪练教练。学员(User)和对家(PartnerBot)一队，左家(LeftBot)、右家(RightBot)是对手。",
        TEACHING_PRINCIPLES,
        "",
        f"学员手牌（{len(hand_ids)}张）: {_legible_hand(hand_ids)}",
        f"手牌结构: {_hand_summary(hand_ids)}",
        f"各家剩余张数: User={remaining['User']} 队友PartnerBot={remaining['PartnerBot']} 左家LeftBot={remaining['LeftBot']} 右家RightBot={remaining['RightBot']}",
        table_line,
        f"最近几手: {json.dumps(recent, ensure_ascii=False)}",
        "",
        "学员现在的合法出牌选项（只能从中选一个 id）：",
        json.dumps(brief, ensure_ascii=False),
        "",
        '请选出最符合教学原则的一手，只输出一个 JSON 对象：{"move_id": 整数, "reason": "一句大白话理由，告诉学员为什么这样出，50字以内"}',
        "禁止 markdown 代码块，禁止 JSON 以外的文字。",
    ]
    return "\n".join(lines)


def _parse_advice(content: str, valid_ids: set) -> Optional[dict]:
    if not content:
        return None
    text = content.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if m:
        text = m.group(1).strip()
    s, e = text.find("{"), text.rfind("}")
    if s == -1 or e <= s:
        return None
    try:
        data = json.loads(text[s:e + 1], strict=False)
    except json.JSONDecodeError:
        return None
    try:
        mid = int(data.get("move_id"))
    except (TypeError, ValueError):
        return None
    if mid not in valid_ids:
        return None
    reason = str(data.get("reason") or "").strip()
    if not reason:
        reason = "按教学原则选这一手。"
    return {"id": mid, "reason": reason[:200]}


async def build_live_advice(game) -> dict:
    """主入口：轮到 User 时给推荐。返回 {seq, move_id, card_ids, desc, reason, source}。"""
    gid = game.game_id
    seq = game.seq
    cached = _live_cache.get(gid)
    if cached and cached.get("seq") == seq:
        return cached["advice"]

    moves = game.get_legal_moves_for_current_player()
    if not moves:
        return {"seq": seq, "move_id": None, "card_ids": [], "desc": "", "reason": "当前无合法出牌。", "source": "none"}

    remaining = {p: len(game.hands[p]) for p in game.players}
    candidates = _prune_candidates(moves)
    by_id = {int(m["id"]): m for m in moves}
    valid_ids = set(by_id.keys())

    advice = _polaris_advice(game, moves)
    source = "polaris"
    if advice is None:
        source = "llm"
        client = LLMConfigManager.get_async_client("COACH")
        if client is not None:
            prompt = _build_prompt(game, candidates)
            args = {
                "model": LLMConfigManager.get_model_name("COACH"),
                "messages": [
                    {"role": "system", "content": "你是掼蛋陪练教练，用大白话教学员出牌。只输出 JSON。"},
                    {"role": "user", "content": prompt},
                ],
                "timeout": COACH_TIMEOUT,
            }
            temp = LLMConfigManager.get_temperature("COACH")
            if temp is not None:
                args["temperature"] = temp
            # 思考型模型关思考提速（NIM 实测 50s→3s；百炼千问实测 19s→1s，判断不降）；
            # 其他端点不认识该参数时自动去掉重试。
            from backend.llm_config import thinking_extra_body
            _think = thinking_extra_body("COACH")
            if _think:
                args["extra_body"] = dict(_think)
            try:
                resp = await asyncio.wait_for(client.chat.completions.create(**args), timeout=COACH_TIMEOUT + 5)
                advice = _parse_advice(resp.choices[0].message.content or "", valid_ids)
            except Exception as e:  # noqa: BLE001
                if "extra_body" in args and ("chat_template_kwargs" in str(e) or "extra_body" in str(e) or "400" in str(e)):
                    # 端点不支持关思考参数：去掉后重试一次
                    args.pop("extra_body", None)
                    try:
                        resp = await asyncio.wait_for(client.chat.completions.create(**args), timeout=COACH_TIMEOUT + 5)
                        advice = _parse_advice(resp.choices[0].message.content or "", valid_ids)
                    except Exception as e2:  # noqa: BLE001
                        log.warning(f"[LiveCoach] LLM 重试仍失败，启发式兜底: {e2}")
                else:
                    log.warning(f"[LiveCoach] LLM 调用失败，启发式兜底: {e}")
    if advice is None:
        advice = _heuristic_pick(moves, game.last_move, remaining)
        source = "heuristic"

    mv = by_id.get(int(advice["id"])) or {}
    result = {
        "seq": seq,
        "move_id": int(advice["id"]),
        "card_ids": list(mv.get("card_ids") or []),
        "desc": mv.get("desc") or "",
        "reason": advice["reason"],
        "source": source,
        # 中高级用的方向提示：只给牌型类别与攻守方向，不含具体点数/张数，
        # 由引擎字段确定性生成（不经 LLM），保证不泄露答案。
        "direction": _direction_hint(mv, game.last_move),
    }
    _live_cache[gid] = {"seq": seq, "advice": result}
    return result


def record_user_move(game, move_desc: str, played_ids: list):
    """用户出牌后调用：对比刚才的推荐，写一条教学日志。"""
    gid = game.game_id
    cached = _live_cache.get(gid)
    if not cached:
        return
    rec = cached["advice"]
    rec_ids = set(rec.get("card_ids") or [])
    played = set(played_ids or [])
    if rec.get("move_id") is None:
        return
    if rec_ids and played == rec_ids:
        verdict = "✔ 与建议一致"
        note = rec.get("reason") or ""
    elif not played and not rec_ids:
        # 双方都 PASS：教练建议不出、学员也不出（2026-12-09 观战实测修复，
        # 此前空集==空集落入 else 被误判"✘ 与建议不同"）
        verdict = "✔ 与建议一致"
        note = rec.get("reason") or ""
    elif not played and rec_ids:
        verdict = "你选了不出"
        note = f"教练建议出「{rec.get('desc')}」：{rec.get('reason')}"
    elif played and not rec_ids:
        verdict = "你出了牌（教练建议不出）"
        note = rec.get("reason") or ""
    else:
        verdict = "✘ 与建议不同"
        note = f"教练建议「{rec.get('desc')}」：{rec.get('reason')}"
    entry = {
        "ts": time.strftime("%H:%M:%S"),
        "seq": cached["seq"],
        "played": move_desc or "不出",
        "verdict": verdict,
        "note": note,
    }
    logs = _coach_log.setdefault(gid, [])
    logs.append(entry)
    if len(logs) > COACH_LOG_MAX:
        del logs[:len(logs) - COACH_LOG_MAX]


def get_coach_log(game_id: str) -> list:
    return list(_coach_log.get(game_id) or [])


def hand_strength(game) -> dict:
    """我的牌力评分（0-100，启发式）：控制牌 + 炸弹 + 结构整齐度 + 剩余张数。"""
    hand = [c.id for c in game.hands["User"]]
    n = len(hand)
    if n == 0:
        return {"score": 100, "parts": {"控制牌": 0, "炸弹": 0, "结构": 0, "进度": 100}, "summary": "已完牌"}
    cnt = _count_ranks(hand)
    wilds = _wild_count(hand)
    # 控制牌：2/王/级牌A 每张 4 分，封顶 24
    control = sum(c for r, c in cnt.items() if r >= 14) * 4 + wilds * 4
    control = min(24, control)
    # 炸弹：每个 12 分，封顶 24（含红桃2补炸的三张）
    bombs = 0
    for r, c in cnt.items():
        if r in (20, 21):
            continue
        if c >= 4:
            bombs += 1
        elif c == 3 and wilds >= 1:
            bombs += 1
    bomb_score = min(24, bombs * 12)
    # 结构：对子/三张占比越高越整齐，封顶 22
    paired = sum(c for r, c in cnt.items() if c >= 2)
    structure = min(22, round(paired / max(1, n) * 22))
    # 进度：出的牌越多分越高，封顶 30
    progress = min(30, round((27 - n) / 27 * 30))
    score = min(100, control + bomb_score + structure + progress)
    return {
        "score": score,
        "parts": {"控制牌": control, "炸弹": bomb_score, "结构": structure, "进度": progress},
        "summary": _hand_summary(hand),
    }
