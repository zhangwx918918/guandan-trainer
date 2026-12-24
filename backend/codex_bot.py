"""CodexBot for zhangwx918918/guandan-trainer. Python 3.10+, standard library.

choose_move receives only public state, our cards and the server's legal choices.
The optional search library adds sampled play-outs and a two-seat endgame solver.
"""
from __future__ import annotations

import argparse
import ctypes as ct
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from functools import lru_cache

SEATS = ("User", "RightBot", "PartnerBot", "LeftBot")
RANKS = (*range(3, 16), 20, 21)
LABEL = tuple(map(str, range(3, 11))) + ("J", "Q", "K", "A", "2", "小王", "大王")
ALL = {f"{s}{r}-{d}": i*4+j for i, r in enumerate(RANKS)
       for j, s in enumerate("HDCS" if i < 13 else "J") for d in (0, 1)}
LEVEL = {"fast": 0, "strong": 1, "max": 2}
HERE = Path(__file__).resolve().parent
PTR = ct.POINTER(ct.c_int)
Weights = ct.c_float * 50
BASE = (0.,)*50
# Checkpoint selected with self-play only. The portable fallback uses its own evaluation.
TRAINED = (
    .42, .469, .184, -.783, .251, .214, .175, -.916, -.642, -.398,
    -.417, .287, -.612, .263, .644, -.109, -.084, .833, .417, .596,
    -.47, -.758, -.086, .415, .151, 1.104, -.173, .561, .383, .231,
    -.246, -.493, -.044, .041, -.375, -.362, -.608, -.297, -.249, -.131,
    .654, .168, .471, -.457, -.622, .509, .2, .15, -.38, .428,
)


def weights(source=None):
    """Load a static policy or a selfplay.py checkpoint without executing any code."""
    if source is None or source == "trained":
        return TRAINED
    if source == "base":
        return BASE
    data = json.loads(Path(source).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data["weights"]
    v = tuple(float(x) for x in data)
    if len(v) != len(BASE) or not all(math.isfinite(x) and abs(x) <= 2 for x in v):
        raise ValueError("权重必须为 50 个绝对值不超过 2 的有限数值")
    return v


def _load():
    suffix = ".dll" if sys.platform == "win32" else ".dylib" if sys.platform == "darwin" else ".so"
    dll = HERE / ("search" + suffix)
    if os.getenv("GUANDAN_PURE") == "1" or not dll.exists():
        return None
    try:
        f = ct.CDLL(str(dll))
        if f.gd_version() != 5:
            raise OSError("search 版本不兼容")
        f.gd_pick.argtypes = [PTR, PTR, ct.c_int, PTR, PTR, ct.c_uint64, ct.c_int,
                              ct.POINTER(ct.c_float), ct.POINTER(ct.c_float)]
        f.gd_pick.restype = ct.c_int
        f.gd_generate.argtypes = [PTR, ct.c_int, ct.c_int, ct.c_int, PTR]
        f.gd_generate.restype = ct.c_int
        f.gd_compete.argtypes = [ct.POINTER(ct.c_float), ct.POINTER(ct.c_float), ct.c_int,
                                 ct.c_uint64, ct.POINTER(ct.c_double)]
        f.gd_compete.restype = ct.c_double
        return f
    except (OSError, AttributeError) as e:
        print(f"搜索模块不可用，使用 Python 策略。{e}", file=sys.stderr)
        return None


LIB = _load()


def backend_name():
    return "CPU search" if LIB else "Python"


def _ints(v):
    return (ct.c_int * len(v))(*v)


def _ids(obj):
    return [str(getattr(c, "id", c)) for c in (obj.get("card_ids") or obj.get("cards") or ())]


def _rank(m):
    t = int(m.get("type", 0))
    if not t:
        return 0
    if t == 100:
        return 15
    r = int(m["rank"])
    # 动态级牌下，非级牌 2 的比较点数为 2；原生搜索没有该槽位，映射到最低档。
    if r == 2:
        return 0
    return RANKS.index(r)


def _label(text):
    return LABEL.index(text)


def decode(record):
    """Reconstruct the type and rank of a PLAY from the trainer's public description."""
    if "type" in record and "rank" in record:
        return record
    d = record.get("desc", "").split(" ")[0]
    ids = _ids(record)
    if d == "四大天王":
        t, r = 100, 999
    elif d in ("同花顺", "顺子", "钢板", "连对"):
        t = {"同花顺": 30, "顺子": 5, "钢板": 7, "连对": 6}[d]
        r = int(record["desc"].split()[1].split("-")[-1])
    elif re.match(r"^\d+张", d):
        t = len(ids) + (16 if len(ids) < 6 else 34)
        r = RANKS[_label(d.split("张")[-1])]
    else:
        if d.startswith("一张"):
            t, lab = 1, d[2:]
        elif d.startswith("对"):
            t, lab = 2, d[1:]
        elif d.startswith("三张"):
            t, lab = 3, d[2:]
        elif "带对" in d:
            t, lab = 4, d[1:].split("带对")[0]
        else:
            raise ValueError(f"无法识别出牌记录 {d}")
        r = RANKS[_label(lab)]
    return dict(record, card_ids=ids, rank=r, type=t)


def _evidence(history, index, size):
    """A pass can be tactical. Discount, never rule out, the skipped ranks."""
    held = set()
    pen = [0]*128
    passes = 0
    scale = 1
    last = None
    left = [27]*4
    for e in history:
        action = e.get("action")
        if action == "ROUND_END":
            passes = 0
            last = None
        elif action == "PLAY":
            passes = 0
            ids = _ids(e)
            held.update(ids)
            p = index[e["player"]]
            left[p] -= len(ids)
            if len(ids) >= 6 and e.get("desc", "")[:1].isdigit():
                scale *= 1 << (len(ids)-5)
            elif e.get("desc") == "四大天王":
                scale *= 8
            last = e
        elif action == "PASS":
            passes += 1
            if not last:
                continue
            p, other = index[e["player"]], index[last["player"]]
            if not p or not size[p] or (p ^ other) % 2 == 0:
                continue
            if len(_ids(last)) not in (1, 2):
                continue
            try:
                m = decode(last)
                r, t = _rank(m), m["type"]
            except (ValueError, IndexError, KeyError):
                continue
            if t not in (1, 2):
                continue
            severity = 98 if left[other] <= 3 else 45 if left[other] <= 7 else 17
            for j in range(r+1, 16):
                if j == 15 and (t == 2 or r >= 12):
                    continue
                ix = 32*p+16*(t-1)+j
                pen[ix] = min(245, pen[ix] + int(severity * (.6 if j >= 12 else 1)))
    return held, pen, min(3, passes), min(scale, 32)


def _native(role, moves, top, remaining, hand, history, finished, strength, explain, policy):
    offset = SEATS.index(role)
    index = {seat: (i-offset) % 4 for i, seat in enumerate(SEATS)}
    size = [int(remaining.get(SEATS[(i+offset) % 4], 27)) for i in range(4)]
    size[0] = len(hand)
    if len(hand) > 27 or not hand or not any(size[1:]):
        raise ValueError("非法剩余张数")
    played, pen, passes, scale = _evidence(history, index, size)
    pool = [v for k, v in ALL.items() if k not in played and k not in hand]
    done = [index[p] for p in finished]
    owner = index[top["player"]] if top else -1
    if top and owner < 0:
        raise ValueError("缺少领牌者")
    complete = (len(pool) == sum(size[1:]) and not played.intersection(hand)
                and played.issubset(ALL) and len(set(hand)) == len(hand)
                and len(done) == size.count(0) and len(done) <= 2 and
                all(size[i] == 0 for i in done) and len(done) == len(set(done))
                and (len(done) < 2 or (done[0] ^ done[1]) % 2))
    level = LEVEL[strength] if complete else 0
    if not level:
        pool = [0]*sum(size[1:])  # not read by the static evaluator
    gone = (done+[-1, -1])[:2]
    info = size+[int(top.get("type", 0)), _rank(top), len(_ids(top)), owner, passes if top else 0]+gone+[scale]
    pos = {c: 1 << i for i, c in enumerate(hand)}
    args = []
    for m in moves:
        args.extend((sum(pos[c] for c in _ids(m)), int(m["type"]), _rank(m)))
    cards = [ALL[c] for c in hand]+pool
    seed = hashlib.blake2b(bytes(cards)+bytes(x % 256 for x in info+pen),
                           digest_size=8).digest()
    diag = (ct.c_float * (3*len(moves)))()
    ix = LIB.gd_pick(_ints(cards), _ints(args), len(moves), _ints(info), _ints(pen),
                     int.from_bytes(seed, "little"), level, diag, Weights(*policy))
    if ix < 0 or ix >= len(moves):
        raise ValueError("不兼容的牌局输入")
    if explain is not None:
        explain.update(engine=backend_name(), complete=bool(complete), samples=int(diag[ix*3+2]),
                       value=round(diag[ix*3+1], 3), prior=round(diag[ix*3], 3))
    return int(moves[ix]["id"])


def choose_move(role, valid_moves, last_move=None, remaining_counts=None, hand_cards=None,
                history=None, finished_players=None, *, strength="strong", explain=None, policy=None):
    """Return the actual legal move ID. No seed, game instance or hidden hands required."""
    if not valid_moves:
        raise ValueError("合法出牌列表为空")
    if strength not in LEVEL:
        raise ValueError("strength 应为 fast、strong 或 max")
    if len(valid_moves) == 1:
        return int(valid_moves[0]["id"])
    hand = [str(getattr(c, "id", c)) for c in (hand_cards or [])]
    if not hand:
        # With no hand provided, a following list can omit unplayable cards.
        # Avoid drawing a false conclusion that our visible cards can go out.
        hand = list(dict.fromkeys(c for m in valid_moves for c in _ids(m)))
        if last_move and len(hand) != (remaining_counts or {}).get(role):
            passing = next((m for m in valid_moves if not m["type"]), None)
            if passing is not None and last_move.get("player") == SEATS[(SEATS.index(role)+2) % 4]:
                return int(passing["id"])
            plays = [m for m in valid_moves if m["type"]]
            simple = [m for m in plays if m["type"] < 20]
            if simple:
                return int(min(simple, key=_rank)["id"])
            return int((passing or plays[0])["id"])
    top = last_move or {}
    if top and "type" not in top:
        top = decode(top)
    remaining = remaining_counts or {}
    if LIB and all(c in ALL for c in hand) and (not top or top.get("player") in SEATS):
        return _native(role, valid_moves, top, remaining, hand, history or [],
                       finished_players or [], strength, explain, TRAINED if policy is None else policy)
    if explain is not None:
        explain.update(engine="Python", samples=0)
    return _portable(role, valid_moves, top, remaining, hand, finished_players or [])


def local_fallback_move(role, valid_moves, last_move=None, remaining_counts=None, hand_cards=None):
    return choose_move(role, valid_moves, last_move, remaining_counts, hand_cards, strength="fast")


choose_local_move_v2 = choose_move


# Portable Python policy for a standalone copy of this file.
# It scores every residual hand, including the exact suits of duplicate ranks.
def _portable(role, moves, top, counts, hand, finished):
    here = SEATS.index(role)
    partner, nxt, prev = (SEATS[(here+i) % 4] for i in (2, 1, 3))
    mate = counts.get(partner, 27)
    rivals = (counts.get(nxt, 27), counts.get(prev, 27))
    danger = min((x for x in rivals if x), default=27)
    team = top.get("player") == partner
    owner = counts.get(top.get("player"), 27)
    pos = {card: 1 << i for i, card in enumerate(hand)}
    full = (1 << len(hand))-1
    ranks = [0]*16
    suits = [0]*4
    for card, bit in pos.items():
        slot = ALL[card]
        ranks[15 if slot == 48 else slot//4] |= bit
        if slot < 52 and slot != 48:
            suits[slot % 4] |= bit
    runs = []
    for k, length, ends in ((1, 5, range(2, 12)), (2, 3, range(2, 12)), (3, 2, range(1, 12))):
        for end in ends:
            for suit in ([full]+suits if k == 1 else [full]):
                groups = tuple(ranks[(end-j) % 13] & suit for j in range(length))
                if sum(max(0, k-m.bit_count()) for m in groups) <= ranks[15].bit_count():
                    price = (-.43 if suit != full else 1.19-.026*end-.16*(k-1))
                    runs.append((k, groups, price))

    @lru_cache(maxsize=12000)
    def price(bits):
        if not bits:
            return 0.
        w = bits & ranks[15]
        num = [(bits & r).bit_count() for r in ranks[:15]]
        score = .22*w.bit_count()
        pairs = []
        trips = 0
        for r, n in enumerate(num):
            if n >= 4:
                score -= .18+.013*r+.09*(n-4)
            elif n == 3:
                trips += 1
                score += 1.21-.052*r
            elif n == 2:
                value = 1.47-.069*r-.15*max(r-10, 0)
                score += value
                if r < 13:
                    pairs.append(value)
            elif n == 1:
                score += 1.62-.067*r-.16*max(r-10, 0)
        score -= sum(pairs[:trips])
        if w:
            score -= .99*min(w.bit_count(), trips)
            if len(pairs) > trips+1 and not trips:
                score -= .69
        if bits.bit_count() >= 5:
            for k, groups, cost in runs:
                use = 0
                avail = w
                for group in groups:
                    x = group & bits
                    if x.bit_count() >= 4 and cost > 0 and bits.bit_count() > 10:
                        break
                    for _ in range(k):
                        if x:
                            use |= x & -x
                            x &= x-1
                        elif avail:
                            use |= avail & -avail
                            avail &= avail-1
                        else:
                            break
                    else:
                        continue
                    break
                else:
                    score = min(score, cost+price(bits ^ use))
        return score

    def utility(move):
        t = int(move["type"])
        if not t:
            return 0.
        used = sum(pos[c] for c in _ids(move))
        r = _rank(move)
        if used == full:
            lead = 1 if not finished or finished[0] in (role, partner) else -1
            return 100 + lead*(t == 100 or t >= 40) + .001*t
        n = used.bit_count()
        power = t >= 20
        gain = price(full) - price(full ^ used)
        if not top:
            gain += (.44 if 4 <= t <= 7 else 0) + .03*n
            if n == mate and mate <= 2 and r < 10:
                gain += 2.1-.1*r
            if n in rivals and not power:
                gain -= (2.9 if n <= 2 else .67)*(1-min(r, 14)/15)
            if len(hand)-n <= 2 and power:
                gain += 2.35
        elif team:
            gain -= (4 if mate <= 5 or _rank(top) >= 11 else 1.6)
            if rivals[0] == len(_ids(top)) <= 2 and _rank(top) < 10:
                gain += .09*r
        else:
            if power:
                gain -= .65+.01*r
                if len(hand)-n <= 2:
                    gain += 2.6
                if owner <= 5 or danger <= 2:
                    gain += 1.8
            else:
                gain -= .26
                if owner <= 4 or danger <= 2:
                    gain += .10*r
        return gain

    choice = max(moves, key=utility)
    price.cache_clear()
    return int(choice["id"])


class StateLog:
    """Merge the server's 64-entry windows. Gaps disable hidden-hand simulations."""
    def __init__(self):
        self.events = {}

    def read(self, state):
        for e in state["recent_history"]:
            self.events[int(e["_hid"])] = e
        history = [self.events[k] for k in sorted(self.events)]
        counts = dict(state["bot_cards_count"], User=len(state["my_hand"]))
        left = {seat: 27 for seat in SEATS}
        done = []
        last = None
        for e in history:
            if e["action"] == "ROUND_END":
                last = None
                done = e.get("finished", done).copy()
            elif e["action"] == "PLAY":
                last = e
                p = e["player"]
                left[p] -= len(_ids(e))
                if not left[p] and p not in done:
                    done.append(p)
        if state["last_player"]:
            if not last or last["player"] != state["last_player"]:
                raise RuntimeError("最后一手尚未同步，请刷新牌局。")
            last = decode(last)
        else:
            last = None
        return last, counts, history, done


def play_http(url, game_id=None, token=None, strength="strong", delay=0.0, verbose=False):
    """Own the User seat of a new or explicitly selected game through documented HTTP calls."""
    url = url.rstrip("/")
    # Keep game tokens within the specified host, including on redirect responses.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    opener = urllib.request.build_opener(NoRedirect)
    def request(path, data=None):
        body = json.dumps(data).encode() if data is not None else None
        req = urllib.request.Request(url+"/api/"+path, data=body, headers={"Content-Type": "application/json"})
        with opener.open(req, timeout=15) as r:
            value = json.load(r)
        if value.get("error"):
            raise RuntimeError(value["error"])
        return value

    if not game_id:
        initial = request("start", {})
        game_id, token = initial["game_id"], initial["token"]
    if not token:
        raise ValueError("已有牌局需要传入 token")
    key = urllib.parse.quote(game_id, safe="") + "/"
    query = "?" + urllib.parse.urlencode({"token": token})
    log = StateLog()
    step = None
    changed = time.monotonic()
    while True:
        state = request(key+"state"+query)
        if state["state"] == "finished":
            return state["result"]
        if step != state["seq"]:
            step, changed = state["seq"], time.monotonic()
        elif time.monotonic()-changed > 75:
            raise TimeoutError("75 秒内牌局没有推进，请检查本地服务日志。")
        last, counts, history, done = log.read(state)
        if state["turn"] != "User":
            time.sleep(.08)
            continue
        moves = request(key+"moves"+query)["moves"]
        if not moves:
            time.sleep(.1)
            continue
        info = {}
        choice = choose_move("User", moves, last, counts, state["my_hand"], history, done,
                             strength=strength, explain=info)
        if verbose:
            move = next(m for m in moves if m["id"] == choice)
            print(step, counts["User"], move["desc"], info, flush=True)
        if delay:
            time.sleep(delay)
        request("play", {"game_id": game_id, "move_id": choice, "token": token,
                         "request_id": uuid.uuid4().hex})


def cli():
    parser = argparse.ArgumentParser(description="由 Codex 接管 guandan-trainer 的 User 座位。")
    parser.add_argument("mode", choices=["play"])
    parser.add_argument("--url", default="http://127.0.0.1:8002")
    parser.add_argument("--game-id")
    parser.add_argument("--strength", choices=LEVEL, default="strong")
    parser.add_argument("--delay", type=float, default=0)
    parser.add_argument("--games", type=int, default=1)
    parser.add_argument("--verbose", action="store_true")
    a = parser.parse_args()
    if a.games < 1 or (a.game_id and a.games != 1) or a.delay < 0:
        parser.error("局数至少为 1，已有牌局限 1 局，延迟不能为负数。")
    token = None
    if a.game_id:
        import getpass
        token = os.environ.get("GUANDAN_TOKEN") or getpass.getpass("牌局 token（输入隐藏） ")
    print(backend_name(), a.strength, flush=True)
    wins = total = 0
    for i in range(a.games):
        res = play_http(a.url, a.game_id, token, a.strength, a.delay, a.verbose)
        score = res["scores"]["User"]
        total += score
        wins += score > 0
        print(f"第 {i+1} 局 {score:+}，{' → '.join(res['rank_order'])}", flush=True)
    print(f"胜 {wins}/{a.games}，累计 {total:+} 分。")


if __name__ == "__main__":
    cli()
