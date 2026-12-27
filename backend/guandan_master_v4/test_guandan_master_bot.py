"""Unit & parity tests for guandan_master_bot.py against real guandan-trainer rules."""
from __future__ import annotations

import importlib.util
import os
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

def _find_guandan_trainer_repo() -> Path | None:
    """Locate a local guandan-trainer checkout for parity tests."""
    candidates: list[Path] = []
    env_repo = os.environ.get("GUANDAN_TRAINER_REPO")
    if env_repo:
        candidates.append(Path(env_repo))
    candidates.extend([
        ROOT,
        ROOT.parent,
        ROOT / "guandan-trainer",
        ROOT.parent / "guandan-trainer",
    ])
    for cand in candidates:
        if (cand / "backend" / "rules.py").exists():
            return cand.resolve()
    return None


REPO_DIR = _find_guandan_trainer_repo()
HAS_REPO = REPO_DIR is not None
if HAS_REPO and str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))


def _load_bot_module():
    mod = sys.modules.get("guandan_master_bot")
    if mod is not None and hasattr(mod, "choose_move"):
        return mod
    spec = importlib.util.spec_from_file_location("_guandan_master_bot_mod", ROOT / "guandan_master_bot.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


bot = _load_bot_module()


class TestCardParsingAndRules(unittest.TestCase):
    def test_parse_card_id_formats(self):
        self.assertEqual(bot.parse_card_id("H15-0"), ("H", 15))
        self.assertEqual(bot.parse_card_id("H-15"), ("H", 15))
        self.assertEqual(bot.parse_card_id("H2"), ("H", 15))
        self.assertEqual(bot.parse_card_id("♥2"), ("H", 15))
        self.assertTrue(bot.is_wild_id("H15-1"))
        self.assertTrue(bot.is_wild_id("♥2"))
        self.assertFalse(bot.is_wild_id("S15-0"))
        self.assertFalse(bot.is_wild_id("♠2"))
        self.assertEqual(bot.parse_card_id("S14-1"), ("S", 14))
        self.assertEqual(bot.parse_card_id("♦10"), ("D", 10))
        self.assertEqual(bot.parse_card_id("♣J"), ("C", 11))
        self.assertEqual(bot.parse_card_id("J20-0"), ("J", 20))
        self.assertEqual(bot.parse_card_id("J21-1"), ("J", 21))
        self.assertEqual(bot.parse_card_id("JK小王"), ("J", 20))
        self.assertEqual(bot.parse_card_id("JK大王"), ("J", 21))

    def test_straight_flush_hierarchy(self):
        b4 = {"type": bot.CardType.BOMB_4, "rank": 15, "card_ids": ["S15-0", "D15-0", "C15-0", "H15-0"]}
        b5 = {"type": bot.CardType.BOMB_5, "rank": 14, "card_ids": ["S14-0"] * 5}
        sf_low = {"type": bot.CardType.STRAIGHT_FLUSH, "rank": 5, "card_ids": ["S14-0", "S15-0", "S3-0", "S4-0", "S5-0"]}
        b6 = {"type": bot.CardType.BOMB_6, "rank": 3, "card_ids": ["S3-0"] * 6}
        king = {"type": bot.CardType.KING_BOMB, "rank": 999, "card_ids": ["J20-0", "J20-1", "J21-0", "J21-1"]}

        self.assertTrue(bot.can_beat(b4, sf_low))
        self.assertTrue(bot.can_beat(b5, sf_low))
        self.assertFalse(bot.can_beat(sf_low, b5))
        self.assertTrue(bot.can_beat(sf_low, b6))
        self.assertFalse(bot.can_beat(b6, sf_low))
        self.assertTrue(bot.can_beat(b6, king))
        self.assertFalse(bot.can_beat(king, b6))

    def test_classify_cards_special_cases(self):
        # A-2-3-4-5 straight flush with wildcard
        c1 = bot.classify_cards(["S14-0", "H15-0", "S3-0", "S4-0", "S5-0"])
        self.assertEqual(c1["type"], bot.CardType.STRAIGHT_FLUSH)
        self.assertEqual(c1["rank"], 5)

        # 2-3-4-5-6 plain straight
        c2 = bot.classify_cards(["S15-0", "D3-0", "C4-0", "H5-0", "S6-0"])
        self.assertEqual(c2["type"], bot.CardType.STRAIGHT)
        self.assertEqual(c2["rank"], 6)

        # Triplet + Pair (wild upgrading triplet)
        c3 = bot.classify_cards(["S15-0", "D15-0", "H15-0", "C3-0", "S3-0"])
        self.assertEqual(c3["type"], bot.CardType.TRIPLET_PAIR)
        self.assertEqual(c3["rank"], 15)

        # King bomb
        c4 = bot.classify_cards(["J20-0", "J20-1", "J21-0", "J21-1"])
        self.assertEqual(c4["type"], bot.CardType.KING_BOMB)

        # 6-bomb
        c5 = bot.classify_cards(["H9-0", "H9-1", "S9-0", "S9-1", "D9-0", "C9-0"])
        self.assertEqual(c5["type"], bot.CardType.BOMB_6)
        self.assertEqual(c5["rank"], 9)

        # Joker pair cannot be kicker in triplet-pair -> invalid
        c6 = bot.classify_cards(["H7-0", "S7-0", "D7-0", "J20-0", "J20-1"])
        self.assertEqual(c6["type"], bot.CardType.INVALID)


class TestHandDecomposerAndTactics(unittest.TestCase):
    def test_decomposer_detects_sf_and_preserves_it(self):
        # Hand has a 5-card Spade SF (3-4-5-6-7) plus extra off-suit 3, 4
        hand = ["S3-0", "S4-0", "S5-0", "S6-0", "S7-0", "D3-0", "C4-0", "H15-0"]
        part = bot.decompose_hand(hand)
        sf_combos = [c for c in part.combos if c.mtype == bot.CardType.STRAIGHT_FLUSH]
        self.assertTrue(sf_combos, f"Expected SF in partition: {part.combos}")

    def test_suit_aware_single_selection_does_not_break_sf(self):
        # Two 3s: S3 completes spade SF (S3-S7), D3 is spare!
        hand = ["S3-0", "S4-0", "S5-0", "S6-0", "S7-0", "D3-0", "H10-0"]
        valid_moves = [
            {"id": 0, "type": bot.CardType.SINGLE, "rank": 3, "card_ids": ["S3-0"], "desc": "一张3"},
            {"id": 1, "type": bot.CardType.SINGLE, "rank": 3, "card_ids": ["D3-0"], "desc": "一张3"},
            {"id": 2, "type": bot.CardType.SINGLE, "rank": 10, "card_ids": ["H10-0"], "desc": "一张10"},
        ]
        chosen = bot.choose_move(
            "User", valid_moves, last_move=None,
            remaining_counts={"User": len(hand), "RightBot": 10, "PartnerBot": 10, "LeftBot": 10},
            hand_cards=hand, history=[], finished_players=[], strength="fast",
        )
        # Must pick D3-0 (id=1), NOT S3-0 (id=0)
        self.assertEqual(chosen, 1)

    def test_no_joker_pair_in_triplet_pair_decomposition(self):
        hand = ["H8-0", "S8-0", "D8-0", "J20-0", "J20-1"]
        part = bot.decompose_hand(hand)
        self.assertFalse(any(c.mtype == bot.CardType.TRIPLET_PAIR for c in part.combos))

    def test_unstoppable_clear_plays_boss_first(self):
        # Leading with 1 big joker + 1 small 3 while all higher singles are gone
        played_other = [
            {"player": "RightBot", "action": "PLAY", "cards": ["J21-1"], "desc": "一张大王"},
        ]
        # Set up exact remaining counts matching full deck minus hand minus history
        # Use a clean 1v1 endgame scenario instead (see Test1v1Solver)
        hand = ["J21-0", "H3-0"]
        valid_moves = [
            {"id": 0, "type": bot.CardType.SINGLE, "rank": 3, "card_ids": ["H3-0"], "desc": "一张3"},
            {"id": 1, "type": bot.CardType.SINGLE, "rank": 21, "card_ids": ["J21-0"], "desc": "一张大王"},
        ]
        chosen = bot.choose_move(
            "User", valid_moves, last_move=None,
            remaining_counts={"User": 2, "RightBot": 2, "PartnerBot": 0, "LeftBot": 0},
            hand_cards=hand, history=played_other, finished_players=["PartnerBot", "LeftBot"],
            strength="fast",
        )
        # Big joker is unbeatable single, max_opp_cards=2 (<4 no bombs) -> play Big Joker first!
        self.assertEqual(chosen, 1)


class Test1v1ExactSolver(unittest.TestCase):
    def test_exact_1v1_forced_win(self):
        # Verified unique-win 1v1 endgame (zero hidden info):
        # User: [H7-0, S7-0, D9-0, C4-0]  vs  Opp: [H6-0, S6-0, C10-0, D5-0]
        # Only single 9 (id=2) forces a win; pair 7, single 4, single 7 all lose!
        my_hand = ["H7-0", "S7-0", "D9-0", "C4-0"]
        opp_hand = ["H6-0", "S6-0", "C10-0", "D5-0"]
        all_deck = set(bot.full_deck_ids())
        played = sorted(all_deck - set(my_hand) - set(opp_hand))
        history = [{"player": "LeftBot", "action": "PLAY", "cards": played, "desc": "mock"}]
        valid_moves = [
            {"id": 0, "type": bot.CardType.SINGLE, "rank": 4, "card_ids": ["C4-0"], "desc": "一张4"},
            {"id": 1, "type": bot.CardType.SINGLE, "rank": 7, "card_ids": ["H7-0"], "desc": "一张7"},
            {"id": 2, "type": bot.CardType.SINGLE, "rank": 9, "card_ids": ["D9-0"], "desc": "一张9"},
            {"id": 3, "type": bot.CardType.PAIR, "rank": 7, "card_ids": ["H7-0", "S7-0"], "desc": "对7"},
        ]
        chosen = bot.choose_move(
            "User", valid_moves, last_move=None,
            remaining_counts={"User": 4, "RightBot": 4, "PartnerBot": 0, "LeftBot": 0},
            hand_cards=my_hand, history=history, finished_players=["PartnerBot", "LeftBot"],
            strength="strong",
        )
        self.assertEqual(chosen, 2)


class TestHTTPStateAndPromptParser(unittest.TestCase):
    def test_http_state_merges_hid_and_tracks_finish_order(self):
        ht = bot.HTTPStateTracker()
        # First poll: PartnerBot plays 27 cards (finishes 1st!)
        h1 = [
            {"_hid": 0, "player": "PartnerBot", "action": "PLAY", "cards": [f"H3-0"] * 27, "desc": "mock"},
            {"_hid": 1, "player": "LeftBot", "action": "PASS"},
        ]
        full1 = ht.merge({"recent_history": h1, "bot_cards_count": {"PartnerBot": 0, "LeftBot": 27, "RightBot": 27}, "my_hand": ["S4-0"]})
        self.assertEqual(len(full1), 2)
        self.assertEqual(ht.finished_players, ["PartnerBot"])
        lm1 = ht.reconstruct_last_move(full1)
        self.assertIsNotNone(lm1)
        self.assertEqual(lm1["player"], "PartnerBot")

        # Second poll simulating >64 truncation (only _hid=65, 66 visible)
        h2 = [
            {"_hid": 65, "action": "ROUND_END", "winner": "PartnerBot", "finished": ["PartnerBot"]},
            {"_hid": 66, "player": "RightBot", "action": "PLAY", "cards": ["S9-0", "D9-0"], "desc": "对9"},
        ]
        full2 = ht.merge({"recent_history": h2, "bot_cards_count": {"PartnerBot": 0, "LeftBot": 10, "RightBot": 25}, "my_hand": ["S4-0"]})
        self.assertEqual(len(full2), 4)
        self.assertEqual(ht.finished_players, ["PartnerBot"])
        lm2 = ht.reconstruct_last_move(full2)
        self.assertEqual(lm2["type"], bot.CardType.PAIR)
        self.assertEqual(lm2["rank"], 9)
        self.assertEqual(lm2["player"], "RightBot")

    def test_serve_llm_prompt_parser_and_desc_compat(self):
        sample_prompt = """
一、 我是RightBot。我的队友是LeftBot。对手是User, PartnerBot。
1、座位顺序: User -> RightBot -> PartnerBot -> LeftBot -> User ...
2、局势状态：【2v1模式 (已出完: User)】 你的队友还在场上，请全力配合！ 各方目前剩余手牌（已扣除本轮已出的牌）：User:0张, RightBot:5张, PartnerBot:8张, LeftBot:12张。
3、本轮出牌详情 (从旧到新)：
PartnerBot: 对10（本轮首发）
LeftBot: PASS
RightBot (你): 轮到你出牌
4、玩家出牌分析：暂无
二、手牌情况：
1、手牌: [♥2, ♦J, ♣J, ♠Q, ♣Q, ♠A]。
2、合法选项：
ID 0: PASS [放弃出牌]
ID 1: 对J (孤张J)
ID 2: 对Q (孤张Q)
ID 3: 4张J (含赖子) [炸弹] [占用一张红桃2]
3、组牌最优策略：
"""
        parsed = bot.parse_ai_client_prompt(sample_prompt)
        self.assertEqual(parsed["role"], "RightBot")
        self.assertEqual(parsed["finished_players"], ["User"])
        self.assertEqual(parsed["remaining_counts"]["RightBot"], 5)
        self.assertEqual(parsed["remaining_counts"]["PartnerBot"], 8)
        self.assertEqual(parsed["last_move"]["type"], bot.CardType.PAIR)
        self.assertEqual(parsed["last_move"]["rank"], 10)
        self.assertEqual(parsed["last_move"]["player"], "PartnerBot")
        self.assertEqual(len(parsed["valid_moves"]), 4)
        self.assertEqual(parsed["valid_moves"][1]["type"], bot.CardType.PAIR)
        self.assertEqual(parsed["valid_moves"][1]["rank"], 11)
        self.assertEqual(parsed["valid_moves"][3]["type"], bot.CardType.BOMB_4)

        if HAS_REPO:
            from backend.ai_client import _desc_matches_move
            for mv in parsed["valid_moves"]:
                out_desc = bot._format_llm_desc(mv)
                self.assertTrue(
                    _desc_matches_move(out_desc, mv),
                    f"_desc_matches_move failed for {out_desc!r} vs {mv}",
                )


@unittest.skipUnless(HAS_REPO, "guandan-trainer repo not found; set GUANDAN_TRAINER_REPO=<path> to run parity tests")
class TestRuleParityWithGuandanTrainer(unittest.TestCase):
    def test_fast_gen_moves_100pct_parity_300_hands(self):
        from backend.models import Card, Rank, Suit
        from backend.rules import Comparator, PatternRecognizer

        def make_deck():
            deck = []
            for d in range(2):
                for s in [Suit.HEARTS, Suit.DIAMONDS, Suit.CLUBS, Suit.SPADES]:
                    for r in Rank:
                        if r >= Rank.R_SMALL:
                            continue
                        deck.append(Card(s, r, f"{s.value}{r.value}-{d}"))
                deck.append(Card(Suit.JOKER, Rank.R_SMALL, f"J20-{d}"))
                deck.append(Card(Suit.JOKER, Rank.R_BIG, f"J21-{d}"))
            return deck

        rng = random.Random(20261220)
        for trial in range(300):
            deck = make_deck()
            rng.shuffle(deck)
            hand_len = rng.choice([2, 5, 7, 10, 14, 20, 27])
            hand = deck[:hand_len]
            repo_moves = PatternRecognizer.get_legal_moves(hand)
            repo_sigs = {
                (int(m["type"]), int(m["rank"]), len(m["card_ids"]), sum(1 for cid in m["card_ids"] if bot.is_wild_id(cid)))
                for m in repo_moves
            }

            slots = bot._slots_from_ids([c.id for c in hand])
            fast_moves = bot._fast_gen_all_moves(slots)
            fast_sigs = {(fm[0], fm[1], fm[2], fm[3]) for fm in fast_moves}

            self.assertEqual(
                fast_sigs,
                repo_sigs,
                f"Trial {trial} mismatch!\nOnly fast: {fast_sigs - repo_sigs}\nOnly repo: {repo_sigs - fast_sigs}",
            )

            # Spot-check can_beat parity against Comparator.can_beat
            if repo_moves and fast_moves:
                sample_last = rng.choice(repo_moves)
                lt = int(sample_last["type"])
                lr = int(sample_last["rank"])
                ll = len(sample_last["card_ids"])
                for rm in repo_moves[:20]:
                    expected = Comparator.can_beat(sample_last, rm)
                    fm = (int(rm["type"]), int(rm["rank"]), len(rm["card_ids"]), 0, ())
                    actual = bot._fast_can_beat(lt, lr, ll, fm)
                    self.assertEqual(actual, expected, f"can_beat mismatch: last={sample_last} new={rm}")

    @unittest.skipUnless(bot.NATIVE_LIB is not None, "guandan_engine native library not loaded")
    def test_native_cpp_gd_generate_100pct_parity_1000_hands(self):
        import ctypes as ct
        from backend.models import Card, Rank, Suit
        from backend.rules import Comparator, PatternRecognizer

        def make_deck():
            deck = []
            for d in range(2):
                for s in [Suit.HEARTS, Suit.DIAMONDS, Suit.CLUBS, Suit.SPADES]:
                    for r in Rank:
                        if r >= Rank.R_SMALL:
                            continue
                        deck.append(Card(s, r, f"{s.value}{r.value}-{d}"))
                deck.append(Card(Suit.JOKER, Rank.R_SMALL, f"J20-{d}"))
                deck.append(Card(Suit.JOKER, Rank.R_BIG, f"J21-{d}"))
            return deck

        rng = random.Random(20261223)
        out_buf = (ct.c_int * (448 * 3))()
        for trial in range(1000):
            deck = make_deck()
            rng.shuffle(deck)
            hand_len = rng.choice([1, 2, 3, 4, 5, 6, 8, 12, 18, 27])
            hand = deck[:hand_len]
            # Test both leading (top=0) and random following move
            repo_all = PatternRecognizer.get_legal_moves(hand)
            if trial % 2 == 0 or not repo_all:
                top_t, top_r = 0, 0
                expected_sigs = {
                    (int(m["type"]), bot._native_rank_idx(m), len(m["card_ids"]))
                    for m in repo_all
                }
            else:
                sample_top = rng.choice(deck[hand_len:]) if False else rng.choice(PatternRecognizer.get_legal_moves(deck[hand_len:hand_len + 20]))
                top_t = int(sample_top["type"])
                top_r = bot._native_rank_idx(sample_top)
                expected_sigs = {(0, 0, 0)}
                for m in repo_all:
                    if Comparator.can_beat(sample_top, m):
                        expected_sigs.add((int(m["type"]), bot._native_rank_idx(m), len(m["card_ids"])))

            slots = [bot._NATIVE_ALL_IDS[c.id] for c in hand]
            c_slots = (ct.c_int * len(slots))(*slots)
            n = bot.NATIVE_LIB.gd_generate(c_slots, len(slots), top_t, top_r, 12, out_buf)
            self.assertGreaterEqual(n, 0, f"Trial {trial}: gd_generate failed")
            native_sigs = set()
            for i in range(n):
                bits = out_buf[3 * i]
                mt = out_buf[3 * i + 1]
                mr = out_buf[3 * i + 2]
                native_sigs.add((mt, mr, bits.bit_count()))

            self.assertEqual(
                native_sigs,
                expected_sigs,
                f"Trial {trial} top=({top_t},{top_r}) mismatch!\n"
                f"Only native: {native_sigs - expected_sigs}\n"
                f"Only repo:   {expected_sigs - native_sigs}",
            )

    @unittest.skipUnless(bot.NATIVE_LIB is not None, "guandan_engine native library not loaded")
    def test_guaranteed_exit_certificate_soundness_500_endgames(self):
        import ctypes as ct
        import logging
        from backend.models import Card, Rank, Suit
        from backend.rules import Comparator, PatternRecognizer
        from benchmarks.phase1_local_baseline import prepare_game
        logging.disable(logging.WARNING)
        self.addCleanup(logging.disable, logging.NOTSET)

        PLAYERS = ("User", "RightBot", "PartnerBot", "LeftBot")

        def make_deck():
            deck = []
            for d in range(2):
                for s in [Suit.HEARTS, Suit.DIAMONDS, Suit.CLUBS, Suit.SPADES]:
                    for r in Rank:
                        if r >= Rank.R_SMALL:
                            continue
                        deck.append(Card(s, r, f"{s.value}{r.value}-{d}"))
                deck.append(Card(Suit.JOKER, Rank.R_SMALL, f"J20-{d}"))
                deck.append(Card(Suit.JOKER, Rank.R_BIG, f"J21-{d}"))
            return deck

        def c_from_id(cid):
            if cid.startswith("J"):
                rk = int(cid[1:].split("-")[0])
                return Card(Suit.JOKER, Rank(rk), cid)
            s_ch = cid[0]
            rk = int(cid[1:].split("-")[0])
            s_map = {"H": Suit.HEARTS, "D": Suit.DIAMONDS, "C": Suit.CLUBS, "S": Suit.SPADES}
            return Card(s_map[s_ch], Rank(rk), cid)

        rng = random.Random(20261225)
        full_ids = [c.id for c in make_deck()]
        certs_tested = 0
        route_b_hit = False

        # Targeted Route B Jiefeng-lock check: User has [H3-0, H11-0, D11-0, C11-0, S11-0],
        # opps hold 2 low-ish cards each (<4, no bombs) -> MUST lead H3-0 to save 4xJ bomb for Jiefeng!
        hand_b = ["H3-0", "H11-0", "D11-0", "C11-0", "S11-0"]
        opp1_b = ["C4-0", "D5-0"]
        opp2_b = ["S6-0", "D7-0"]
        mate_b = ["H8-0"]
        played_b = sorted(set(full_ids) - set(hand_b) - set(opp1_b) - set(opp2_b) - set(mate_b))
        moves_b = PatternRecognizer.get_legal_moves([c_from_id(x) for x in hand_b])
        for i, m in enumerate(moves_b):
            m["id"] = i
        pick_b = bot.choose_move(
            "User", moves_b, last_move=None,
            remaining_counts={"User": 5, "RightBot": 2, "PartnerBot": 1, "LeftBot": 2},
            hand_cards=hand_b,
            history=[{"player": "LeftBot", "action": "PLAY", "cards": played_b, "desc": "mock"}],
            finished_players=[], strength="fast",
        )
        picked_m = next(m for m in moves_b if m["id"] == pick_b)
        self.assertEqual(picked_m["card_ids"], ["H3-0"], f"Expected Route B lead H3-0, got {picked_m}")

        # 500 random small endgames (total active <= 20, exact pool): fuzz certificate soundness
        w_arr = bot._NATIVE_WEIGHTS_ARR(*bot.TRAINED_WEIGHTS)
        for trial in range(500):
            deck = list(full_ids)
            rng.shuffle(deck)
            my_n = rng.randint(2, 7)
            opp1_n = rng.randint(1, 5)
            mate_n = rng.randint(1, 4)
            opp2_n = rng.randint(1, 5)
            if trial % 4 == 0:
                # Bias high cards/bombs into our hand to trigger many certificates
                high = [x for x in deck if x.startswith(("J", "H15-")) or int(x[1:].split("-")[0]) >= 12]
                rest = [x for x in deck if x not in high]
                my_hand = high[:min(my_n, 4)] + rest[:max(0, my_n - min(my_n, 4))]
                rem_pool = [x for x in deck if x not in my_hand]
                rng.shuffle(rem_pool)
            else:
                my_hand = deck[:my_n]
                rem_pool = deck[my_n:]
            unseen = rem_pool[:opp1_n + mate_n + opp2_n]
            played = rem_pool[opp1_n + mate_n + opp2_n:]
            lvl_enum = rng.choice(list(Rank)[:13])
            lvl_int = int(lvl_enum)
            lf = bot.level_face_from_rank(lvl_int)
            moves = PatternRecognizer.get_legal_moves([c_from_id(x) for x in my_hand], lvl_enum)
            for i, m in enumerate(moves):
                m["id"] = i
            if len(moves) <= 1:
                continue

            # Probe gd_pick diagnostics directly for certificate flag (diag[ix*3 + 2] == -2.0)
            cards = [bot._NATIVE_ALL_IDS[x] for x in my_hand] + [bot._NATIVE_ALL_IDS[x] for x in unseen]
            pos = {x: (1 << i) for i, x in enumerate(my_hand)}
            m_args = []
            for m in moves:
                bits = 0
                for cid in m["card_ids"]:
                    bits |= pos[cid]
                m_args.extend((bits, int(m["type"]), bot._native_rank_idx(m, level_rank=lvl_int)))
            info = [my_n, opp1_n, mate_n, opp2_n, 0, 0, 0, -1, 0, -1, -1, 1, lf]
            diag = (ct.c_float * (3 * len(moves)))()
            pen = (ct.c_int * 128)()
            ep = (ct.c_int * 8)()
            pk = bot.NATIVE_LIB.gd_pick(
                (ct.c_int * len(cards))(*cards), (ct.c_int * len(m_args))(*m_args),
                len(moves), (ct.c_int * 13)(*info), pen, ep, 1000 + trial, 0, w_arr, None, diag,
            )
            if pk < 0 or abs(diag[pk * 3 + 2] - (-2.0)) > 0.1:
                continue

            certs_tested += 1
            if int(moves[pk]["type"]) < 20 and diag[pk * 3 + 1] >= 199.0:
                route_b_hit = True

            # Verify against 20 random adversarial splits of unseen cards using real GameEngine
            for sp in range(20):
                u_shuf = list(unseen)
                rng.shuffle(u_shuf)
                hands_dict = {
                    "User": my_hand,
                    "RightBot": u_shuf[:opp1_n],
                    "PartnerBot": u_shuf[opp1_n:opp1_n + mate_n],
                    "LeftBot": u_shuf[opp1_n + mate_n:],
                }
                g = prepare_game(f"cert-{trial}-{sp}", {k: [c_from_id(c) for c in v] for k, v in hands_dict.items()})
                g.level_rank = lvl_enum
                g.current_turn_index = 0
                g.history = [{"player": "LeftBot", "action": "PLAY", "cards": list(played), "desc": "mock"}]
                g.last_move = None
                for _ in range(120):
                    if g.state == "finished":
                        break
                    p = PLAYERS[g.current_turn_index]
                    mvs = g.get_legal_moves_for_current_player()
                    if p == "User":
                        mid = bot.choose_move(
                            p, mvs, g.last_move,
                            {x: len(g.hands[x]) for x in PLAYERS},
                            [c.id for c in g.hands[p]],
                            g.history, list(g.finished_players), strength="fast",
                            level_rank=lvl_int,
                        )
                        idx = next(i for i, m in enumerate(mvs) if m["id"] == mid)
                    elif p == "PartnerBot":
                        # Worst-case passive partner: PASS if possible, else smallest card
                        idx = next((i for i, m in enumerate(mvs) if int(m["type"]) == 0), 0)
                    else:
                        # Adversarial opponent: finish in 1 if possible, else play highest bomb/move
                        fin = next((i for i, m in enumerate(mvs) if len(m["card_ids"]) == len(g.hands[p])), None)
                        if fin is not None:
                            idx = fin
                        else:
                            idx = max(range(len(mvs)), key=lambda i: (int(mvs[i]["type"]) >= 20, int(mvs[i]["type"]), int(mvs[i]["rank"])))
                    res = g.execute_move(p, idx, mvs)
                    self.assertFalse(res.get("error"), f"cert trial {trial} split {sp}: {res}")
                self.assertEqual(g.state, "finished")
                self.assertIn(
                    g.final_result["rank_order"][0], ("User", "PartnerBot"),
                    f"FALSE POSITIVE certificate! trial={trial} split={sp} my_hand={my_hand} "
                    f"first_move={moves[pk]} opp1={hands_dict['RightBot']} opp2={hands_dict['LeftBot']} "
                    f"rank_order={g.final_result['rank_order']}",
                )

        self.assertGreater(certs_tested, 5, f"Too few certificates triggered ({certs_tested})")

    @unittest.skipUnless(bot.NATIVE_LIB is not None, "guandan_engine native library not loaded")
    def test_partner_lead_protection_in_exit_cert(self):
        import ctypes as ct
        from backend.models import Card, Rank, Suit
        from backend.rules import Comparator, PatternRecognizer

        def make_deck():
            deck = []
            for d in range(2):
                for s in [Suit.HEARTS, Suit.DIAMONDS, Suit.CLUBS, Suit.SPADES]:
                    for r in Rank:
                        if r >= Rank.R_SMALL:
                            continue
                        deck.append(Card(s, r, f"{s.value}{r.value}-{d}"))
                deck.append(Card(Suit.JOKER, Rank.R_SMALL, f"J20-{d}"))
                deck.append(Card(Suit.JOKER, Rank.R_BIG, f"J21-{d}"))
            return [c.id for c in deck]

        def c_from_id(cid):
            if cid.startswith("J"):
                return Card(Suit.JOKER, Rank(int(cid[1:].split("-")[0])), cid)
            s_map = {"H": Suit.HEARTS, "D": Suit.DIAMONDS, "C": Suit.CLUBS, "S": Suit.SPADES}
            return Card(s_map[cid[0]], Rank(int(cid[1:].split("-")[0])), cid)

        # Partner owns lead with 4x9 bomb and 1 card left! We hold 4xA bomb + single 3.
        # Exit cert MUST stand down (no -2.0 flag) so PIMC can choose PASS and let partner win.
        my_hand = ["H14-0", "D14-0", "C14-0", "S14-0", "H3-0"]
        partner_played = ["H9-0", "D9-0", "C9-0", "S9-0"]
        opp1 = ["C4-0", "D5-0"]
        opp2 = ["S6-0", "D7-0"]
        mate = ["H8-0"]
        full_ids = make_deck()
        unseen = opp1 + opp2 + mate
        last_top = {"type": bot.CardType.BOMB_4, "rank": 9, "card_ids": partner_played, "player": "PartnerBot"}
        all_moves = PatternRecognizer.get_legal_moves([c_from_id(x) for x in my_hand])
        moves = [{"type": 0, "rank": 0, "card_ids": [], "desc": "PASS"}] + [
            m for m in all_moves if Comparator.can_beat(last_top, m)
        ]
        for i, m in enumerate(moves):
            m["id"] = i
        cards = [bot._NATIVE_ALL_IDS[x] for x in my_hand] + [bot._NATIVE_ALL_IDS[x] for x in unseen]
        pos = {x: (1 << i) for i, x in enumerate(my_hand)}
        m_args = []
        for m in moves:
            bits = 0
            for cid in m["card_ids"]:
                bits |= pos[cid]
            m_args.extend((bits, int(m["type"]), bot._native_rank_idx(m)))
        # top=(20, rankIdx(9)=6, len=4), owner=2 (partner), passes=0, level_face=12
        info = [len(my_hand), len(opp1), len(mate), len(opp2), 20, 6, 4, 2, 0, -1, -1, 1, 12]
        diag = (ct.c_float * (3 * len(moves)))()
        pen = (ct.c_int * 128)()
        ep = (ct.c_int * 8)()
        w_arr = bot._NATIVE_WEIGHTS_ARR(*bot.TRAINED_WEIGHTS)
        pk = bot.NATIVE_LIB.gd_pick(
            (ct.c_int * len(cards))(*cards), (ct.c_int * len(m_args))(*m_args),
            len(moves), (ct.c_int * 13)(*info), pen, ep, 4242, 0, w_arr, None, diag,
        )
        self.assertGreaterEqual(pk, 0)
        self.assertNotAlmostEqual(diag[pk * 3 + 2], -2.0, places=2,
                                  msg="Exit cert must NOT override close partner's winning lead")

    @unittest.skipUnless(bot.NATIVE_LIB is not None, "guandan_engine native library not loaded")
    def test_losing_second_place_zero_mult_cert(self):
        import ctypes as ct
        from backend.models import Card, Rank, Suit
        from backend.rules import PatternRecognizer

        def c_from_id(cid):
            if cid.startswith("J"):
                return Card(Suit.JOKER, Rank(int(cid[1:].split("-")[0])), cid)
            s_map = {"H": Suit.HEARTS, "D": Suit.DIAMONDS, "C": Suit.CLUBS, "S": Suit.SPADES}
            return Card(s_map[cid[0]], Rank(int(cid[1:].split("-")[0])), cid)

        w_arr = bot._NATIVE_WEIGHTS_ARR(*bot.TRAINED_WEIGHTS)

        def probe(my_hand, opp1, mate, opp2, first_out=1):
            moves = PatternRecognizer.get_legal_moves([c_from_id(x) for x in my_hand])
            for i, m in enumerate(moves):
                m["id"] = i
            cards = [bot._NATIVE_ALL_IDS[x] for x in my_hand] + [bot._NATIVE_ALL_IDS[x] for x in (opp1 + mate + opp2)]
            pos = {x: (1 << i) for i, x in enumerate(my_hand)}
            m_args = []
            for m in moves:
                bits = 0
                for cid in m["card_ids"]:
                    bits |= pos[cid]
                m_args.extend((bits, int(m["type"]), bot._native_rank_idx(m)))
            info = [len(my_hand), len(opp1), len(mate), len(opp2), 0, 0, 0, -1, 0, first_out, -1, 1, 12]
            diag = (ct.c_float * (3 * len(moves)))()
            pen = (ct.c_int * 128)()
            ep = (ct.c_int * 8)()
            pk = bot.NATIVE_LIB.gd_pick(
                (ct.c_int * len(cards))(*cards), (ct.c_int * len(m_args))(*m_args),
                len(moves), (ct.c_int * 13)(*info), pen, ep, 9999, 0, w_arr, None, diag,
            )
            return moves[pk], diag[pk * 3 + 2]

        # Case 1: Losing (first_out=1), zero-mult unbeatable 4xA bomb -> single H3 -> MUST certify!
        m1, fl1 = probe(["H14-0", "D14-0", "C14-0", "S14-0", "H3-0"], [], ["H8-0"], ["C4-0", "D5-0"], first_out=1)
        self.assertAlmostEqual(fl1, -2.0, places=2)
        self.assertEqual(m1["type"], bot.CardType.BOMB_4)

        # Case 2: Losing (first_out=1), multiplying 6-bomb -> single H3 -> MUST NOT certify!
        _, fl2 = probe(
            ["H14-0", "H14-1", "D14-0", "D14-1", "C14-0", "S14-0", "H3-0"],
            [], ["H8-0"], ["C4-0", "D5-0"], first_out=1,
        )
        self.assertNotAlmostEqual(fl2, -2.0, places=2,
                                  msg="Losing exit cert must refuse multiplying 6-bomb")

    @unittest.skipUnless(bot.NATIVE_LIB is not None, "guandan_engine native library not loaded")
    def test_exact_suit_rank_sf_tracking(self):
        import ctypes as ct
        from backend.models import Card, Rank, Suit
        from backend.rules import PatternRecognizer

        def c_from_id(cid):
            if cid.startswith("J"):
                return Card(Suit.JOKER, Rank(int(cid[1:].split("-")[0])), cid)
            s_map = {"H": Suit.HEARTS, "D": Suit.DIAMONDS, "C": Suit.CLUBS, "S": Suit.SPADES}
            return Card(s_map[cid[0]], Rank(int(cid[1:].split("-")[0])), cid)

        # We hold 5-bomb of K (beats all 4/5 bombs, ONLY loses to SF/6+/King) + both copies of H9 + single 3.
        # Unseen has H7, H8, H10, H11, H12 (missing H9!). With exact per-seat unplayed_sr[52],
        # opp CANNOT form any Heart SF (7..11 or 8..12) because both H9s are in our hand,
        # so our 5xK bomb is STRICTLY UNBEATABLE -> MUST trigger Route A exit cert!
        my_hand = ["H13-0", "H13-1", "D13-0", "C13-0", "S13-0", "H9-0", "H9-1", "H3-0"]
        opp1 = ["H7-0", "H8-0", "H10-0", "H11-0", "H12-0"]
        mate = ["D4-0"]
        opp2 = ["C5-0", "S6-0"]
        moves = PatternRecognizer.get_legal_moves([c_from_id(x) for x in my_hand])
        for i, m in enumerate(moves):
            m["id"] = i
        cards = [bot._NATIVE_ALL_IDS[x] for x in my_hand] + [bot._NATIVE_ALL_IDS[x] for x in (opp1 + mate + opp2)]
        pos = {x: (1 << i) for i, x in enumerate(my_hand)}
        m_args = []
        for m in moves:
            bits = 0
            for cid in m["card_ids"]:
                bits |= pos[cid]
            m_args.extend((bits, int(m["type"]), bot._native_rank_idx(m)))
        # Wait: my_hand has H9-0 & H9-1 too, so 3-move unbeatable route isn't needed if 5xK + H3? Wait rem1 has H9-0,H9-1,H3-0 (2 moves).
        # Instead put H9-0,H9-1 as a PAIR finishing move with 5xK -> 5xK (unbeatable) -> pair 9s (finish-in-1)!
        my_hand2 = ["H13-0", "H13-1", "D13-0", "C13-0", "S13-0", "H9-0", "H9-1"]
        moves2 = PatternRecognizer.get_legal_moves([c_from_id(x) for x in my_hand2])
        for i, m in enumerate(moves2):
            m["id"] = i
        cards2 = [bot._NATIVE_ALL_IDS[x] for x in my_hand2] + [bot._NATIVE_ALL_IDS[x] for x in (opp1 + mate + opp2)]
        pos2 = {x: (1 << i) for i, x in enumerate(my_hand2)}
        m_args2 = []
        for m in moves2:
            bits = 0
            for cid in m["card_ids"]:
                bits |= pos2[cid]
            m_args2.extend((bits, int(m["type"]), bot._native_rank_idx(m)))
        info2 = [len(my_hand2), len(opp1), len(mate), len(opp2), 0, 0, 0, -1, 0, -1, -1, 1, 12]
        diag = (ct.c_float * (3 * len(moves2)))()
        pen = (ct.c_int * 128)()
        ep = (ct.c_int * 8)()
        w_arr = bot._NATIVE_WEIGHTS_ARR(*bot.TRAINED_WEIGHTS)
        pk = bot.NATIVE_LIB.gd_pick(
            (ct.c_int * len(cards2))(*cards2), (ct.c_int * len(m_args2))(*m_args2),
            len(moves2), (ct.c_int * 13)(*info2), pen, ep, 7777, 0, w_arr, None, diag,
        )
        self.assertGreaterEqual(pk, 0)
        self.assertAlmostEqual(diag[pk * 3 + 2], -2.0, places=2,
                               msg="Exact unplayed_sr must prove H9-blocked opp cannot make Heart SF")
        self.assertEqual(moves2[pk]["type"], bot.CardType.PAIR)  # Route B Jiefeng lock saving unbeatable 5xK bomb!

    @unittest.skipUnless(bot.NATIVE_LIB is not None, "guandan_engine native library not loaded")
    def test_native_cpp_gd_generate_100pct_parity_all_13_levels(self):
        import ctypes as ct
        from backend.models import Card, Rank, Suit
        from backend.rules import Comparator, PatternRecognizer

        def make_deck():
            deck = []
            for d in range(2):
                for s in [Suit.HEARTS, Suit.DIAMONDS, Suit.CLUBS, Suit.SPADES]:
                    for r in Rank:
                        if r >= Rank.R_SMALL:
                            continue
                        deck.append(Card(s, r, f"{s.value}{r.value}-{d}"))
                deck.append(Card(Suit.JOKER, Rank.R_SMALL, f"J20-{d}"))
                deck.append(Card(Suit.JOKER, Rank.R_BIG, f"J21-{d}"))
            return deck

        all_levels = [r for r in Rank if r < Rank.R_SMALL]
        self.assertEqual(len(all_levels), 13)
        rng = random.Random(20261226)
        out_buf = (ct.c_int * (448 * 3))()

        for lvl in all_levels:
            lvl_int = int(lvl)
            lf = bot.level_face_from_rank(lvl_int)
            for trial in range(100):
                deck = make_deck()
                rng.shuffle(deck)
                hand_len = rng.choice([2, 4, 5, 6, 8, 12, 18, 27])
                hand = deck[:hand_len]
                repo_all = PatternRecognizer.get_legal_moves(hand, lvl)
                if trial % 2 == 0 or not repo_all:
                    top_t, top_r = 0, 0
                    expected_sigs = {
                        (int(m["type"]), bot._native_rank_idx(m, level_rank=lvl_int), len(m["card_ids"]))
                        for m in repo_all
                    }
                else:
                    opp_mvs = PatternRecognizer.get_legal_moves(deck[hand_len:hand_len + 20], lvl)
                    sample_top = rng.choice(opp_mvs)
                    top_t = int(sample_top["type"])
                    top_r = bot._native_rank_idx(sample_top, level_rank=lvl_int)
                    expected_sigs = {(0, 0, 0)}
                    for m in repo_all:
                        if Comparator.can_beat(sample_top, m):
                            expected_sigs.add((int(m["type"]), bot._native_rank_idx(m, level_rank=lvl_int), len(m["card_ids"])))

                slots = [bot._NATIVE_ALL_IDS[c.id] for c in hand]
                c_slots = (ct.c_int * len(slots))(*slots)
                n = bot.NATIVE_LIB.gd_generate(c_slots, len(slots), top_t, top_r, lf, out_buf)
                self.assertGreaterEqual(n, 0, f"level={lvl_int} trial={trial}: gd_generate failed")
                native_sigs = {
                    (out_buf[3 * i + 1], out_buf[3 * i + 2], out_buf[3 * i].bit_count())
                    for i in range(n)
                }
                self.assertEqual(
                    native_sigs,
                    expected_sigs,
                    f"level={lvl_int} (lf={lf}) trial={trial} top=({top_t},{top_r}) mismatch!\n"
                    f"Only native: {native_sigs - expected_sigs}\n"
                    f"Only repo:   {expected_sigs - native_sigs}",
                )

    def test_detect_level_rank_all_13_levels(self):
        from backend.models import Card, Rank, Suit
        from backend.rules import PatternRecognizer

        all_levels = [r for r in Rank if r < Rank.R_SMALL]
        for lvl in all_levels:
            lvl_int = int(lvl)
            # Case 1: Single level card in valid_moves
            hand1 = [Card(Suit.SPADES, lvl, f"S{lvl_int}-0"), Card(Suit.CLUBS, Rank.R3 if lvl != Rank.R3 else Rank.R4, "C99-0")]
            if lvl == Rank.R3:
                hand1[1] = Card(Suit.CLUBS, Rank.R4, "C4-0")
            else:
                hand1[1] = Card(Suit.CLUBS, Rank.R3, "C3-0")
            mvs1 = PatternRecognizer.get_legal_moves(hand1, lvl)
            self.assertEqual(bot.detect_level_rank(mvs1, None, None, [c.id for c in hand1]), lvl_int)

            # Case 2: Wild card pairing with Ace (or K when level is A)
            target = Rank.RK if lvl == Rank.RA else Rank.RA
            hand2 = [Card(Suit.HEARTS, lvl, f"H{lvl_int}-0"), Card(Suit.SPADES, target, f"S{int(target)}-0")]
            mvs2 = PatternRecognizer.get_legal_moves(hand2, lvl)
            self.assertEqual(bot.detect_level_rank(mvs2, None, None, [c.id for c in hand2]), lvl_int)

            # Case 3: Classify_cards dynamic level_rank power
            c_lvl = bot.classify_cards([f"S{lvl_int}-0"], level_rank=lvl_int)
            self.assertEqual(c_lvl["rank"], 15)
            if lvl_int != 15:
                c_two = bot.classify_cards(["S15-0"], level_rank=lvl_int)
                self.assertEqual(c_two["rank"], 2)


if __name__ == "__main__":
    unittest.main()
