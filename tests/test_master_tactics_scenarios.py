from types import SimpleNamespace

from backend.guandan_master_bot import (
    CardType,
    _assign_team_role,
    _is_unstoppable_clear,
    choose_move,
    decompose_hand,
)
from backend.models import Card, Rank, Suit
from backend.rules import PatternRecognizer


def _partition(ids):
    return decompose_hand(ids, (21, 21, 15, 0))


def test_straight_flush_partition_is_used_when_it_saves_turns():
    # 五张黑桃34567 + 另外三张3：成同花顺只多一组三张，明显优于拆散。
    ids = ["S3-0", "S4-0", "S5-0", "S6-0", "S7-0", "H3-0", "D3-0", "C3-0"]
    p = _partition(ids)
    assert p.total_turns == 2
    assert any(c.mtype == CardType.STRAIGHT_FLUSH for c in p.combos)


def test_partition_keeps_eight_of_a_kind_as_one_bomb_current_behavior():
    # 记录当前 Master 的选择：8 张同点会合成一手 8 头炸（1 轮）。
    # “两个小炸比一个大炸更好”的说法目前没有被 HandDecomposer 直接采用；
    # 这是审计里的待验证假设，不直接改默认。
    ids = ["S3-0", "S3-1", "H3-0", "H3-1", "D3-0", "D3-1", "C3-0", "C3-1"]
    p = _partition(ids)
    assert p.total_turns == 1
    assert p.bomb_count == 1
    assert p.combos[0].length == 8


def test_partition_builds_straight_flush_even_when_it_breaks_two_bombs():
    # 当前 Master 会为同花顺拆两个四头炸；这是“同花顺敢造”的行为记录，
    # 是否应该因“拆炸过多”而拒绝，需要单独的场景权重测试。
    ids = [
        "S3-0", "H3-0", "D3-0", "C3-0",
        "S4-0", "H4-0", "D4-0", "C4-0",
        "S5-0", "S6-0", "S7-0",
    ]
    p = _partition(ids)
    assert any(c.mtype == CardType.STRAIGHT_FLUSH for c in p.combos)


def test_master_keeps_straight_flush_when_plain_straight_is_available():
    # 手里同时有同花顺和普通顺子时，当前策略先出普通顺子，保留同花顺。
    hand = [
        Card(Suit.SPADES, getattr(Rank, f"R{r}"), f"S{r}-{i}")
        for r in (3, 4, 5, 6, 7)
        for i in (0, 1)
    ]
    moves = PatternRecognizer.get_legal_moves(hand)
    for i, m in enumerate(moves):
        m["id"] = i
    sel = choose_move(
        "User", moves,
        last_move=None,
        remaining_counts={"User": 10, "RightBot": 10, "PartnerBot": 10, "LeftBot": 10},
        hand_cards=[c.id for c in hand],
        history=[],
        finished_players=[],
        strength="fast",
    )
    assert moves[sel]["type"] != CardType.STRAIGHT_FLUSH


def test_unstoppable_clear_needs_enough_control_combos():
    def combo(rank):
        return SimpleNamespace(mtype=CardType.SINGLE, rank=rank, length=1)

    def tracker(hard_ranks):
        return SimpleNamespace(
            is_absolutely_unbeatable=lambda m: m["rank"] in hard_ranks
        )

    combos = [combo(3), combo(4), combo(5)]
    part = SimpleNamespace(combos=combos)
    # 只有一张硬控，剩余两手仍可能被压 -> 不是必胜清牌
    assert _is_unstoppable_clear(part, tracker({5})) is False
    # 三手里有两手硬控 -> 可按清牌执行
    assert _is_unstoppable_clear(part, tracker({4, 5})) is True


def test_team_role_support_when_mate_has_fewer_cards():
    tracker = SimpleNamespace(
        finished=[], finished_set=set(), mate="PartnerBot",
        mate_cards=4, my_cards=10,
    )
    assert _assign_team_role(tracker) == "SUPPORT"


def test_team_role_runner_when_i_have_fewer_cards():
    tracker = SimpleNamespace(
        finished=[], finished_set=set(), mate="PartnerBot",
        mate_cards=10, my_cards=4,
    )
    assert _assign_team_role(tracker) == "RUNNER"
