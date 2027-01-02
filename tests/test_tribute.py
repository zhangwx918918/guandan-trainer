from backend.models import Card, Rank, Suit
from backend.tribute import choose_tribute_card, resolve_tribute


def _card(suit, rank, suffix="0"):
    return Card(suit, rank, f"{suit.value}{int(rank)}-{suffix}")


def _hand_single():
    return {
        "User": [_card(Suit.SPADES, Rank.R3), _card(Suit.SPADES, Rank.R4), _card(Suit.SPADES, Rank.R5)],
        "RightBot": [_card(Suit.SPADES, Rank.R7)],
        "PartnerBot": [_card(Suit.SPADES, Rank.R8), _card(Suit.SPADES, Rank.R9)],
        "LeftBot": [_card(Suit.SPADES, Rank.R6)],
    }


def test_single_down_tribute_and_return():
    hands = _hand_single()
    # 头游 User + 三游 PartnerBot 同队 -> 单下，末游 RightBot 向 User 进贡
    prev = {"rank_order": ["User", "LeftBot", "PartnerBot", "RightBot"]}
    info = resolve_tribute(hands, prev)
    assert info["mode"] == "single"
    assert info["anti"] is False
    assert info["tributes"][0]["from"] == "RightBot"
    assert info["tributes"][0]["to"] == "User"
    assert info["tributes"][0]["rank"] == int(Rank.R7)
    assert info["returns"][0]["from"] == "User"
    assert info["returns"][0]["rank"] <= 10
    assert info["first_player"] == "RightBot"


def test_double_down_big_tribute_goes_to_first():
    hands = {
        "User": [_card(Suit.SPADES, Rank.R3), _card(Suit.SPADES, Rank.R4)],
        "PartnerBot": [_card(Suit.SPADES, Rank.R5), _card(Suit.SPADES, Rank.R6)],
        "RightBot": [_card(Suit.SPADES, Rank.RA)],
        "LeftBot": [_card(Suit.SPADES, Rank.RK)],
    }
    prev = {"rank_order": ["User", "PartnerBot", "RightBot", "LeftBot"]}
    info = resolve_tribute(hands, prev)
    assert info["mode"] == "double"
    assert len(info["tributes"]) == 2
    assert info["tributes"][0]["to"] == "User"
    assert info["tributes"][0]["rank"] == int(Rank.RA)
    assert info["tributes"][1]["to"] == "PartnerBot"
    assert info["tributes"][1]["rank"] == int(Rank.RK)


def test_anti_tribute_with_two_big_jokers():
    hands = {
        "User": [_card(Suit.SPADES, Rank.R3)],
        "RightBot": [_card(Suit.JOKER, Rank.R_BIG), _card(Suit.SPADES, Rank.R7)],
        "PartnerBot": [_card(Suit.SPADES, Rank.R8)],
        "LeftBot": [_card(Suit.JOKER, Rank.R_BIG), _card(Suit.SPADES, Rank.R9)],
    }
    prev = {"rank_order": ["User", "PartnerBot", "RightBot", "LeftBot"]}
    info = resolve_tribute(hands, prev)
    assert info["mode"] == "double"
    assert info["anti"] is True
    assert info["tributes"] == []
    assert info["first_player"] == "User"
    assert "RightBot 持有 1 张大王" in info["summary"]
    assert "LeftBot 持有 1 张大王" in info["summary"]
    assert "上游（头游）" in info["summary"] and "User 先出" in info["summary"]


def test_anti_tribute_single_giver_with_two_big_jokers():
    hands = {
        "User": [_card(Suit.SPADES, Rank.R3)],
        "RightBot": [_card(Suit.JOKER, Rank.R_BIG), _card(Suit.JOKER, Rank.R_BIG)],
        "PartnerBot": [_card(Suit.SPADES, Rank.R8)],
        "LeftBot": [_card(Suit.SPADES, Rank.R6)],
    }
    # 双下，末游 RightBot 自己有两张大王
    prev = {"rank_order": ["User", "PartnerBot", "LeftBot", "RightBot"]}
    info = resolve_tribute(hands, prev)
    assert info["anti"] is True
    assert "RightBot 持有 2 张大王" in info["summary"]
    assert "LeftBot" not in info["summary"]


def test_one_four_inner_tribute_last_to_first():
    hands = _hand_single()
    prev = {"rank_order": ["User", "RightBot", "LeftBot", "PartnerBot"]}
    info = resolve_tribute(hands, prev)
    # 头游 User + 末游 PartnerBot 同队（一四游）：内贡，由末游 PartnerBot 向头游 User 进贡
    assert info["mode"] == "single"
    assert info["tributes"][0]["from"] == "PartnerBot"
    assert info["tributes"][0]["to"] == "User"
    assert info["first_player"] == "PartnerBot"


def test_return_candidates_show_full_hand():
    from backend.tribute import return_candidates
    cards = [
        _card(Suit.SPADES, Rank.RA),
        _card(Suit.SPADES, Rank.R2),
        _card(Suit.CLUBS, Rank.RK),
        _card(Suit.HEARTS, Rank.R5),
        _card(Suit.DIAMONDS, Rank.R3),
    ]
    ids = {c.id for c in return_candidates(cards, Rank.R5)}
    assert ids == {c.id for c in cards}
    assert any(int(c.rank) == int(Rank.RA) for c in return_candidates(cards, Rank.R5))
    assert any(int(c.rank) == int(Rank.R2) for c in return_candidates(cards, Rank.R5))


def test_user_return_is_deferred_for_manual_choice():
    hands = _hand_single()
    # 双下：User + PartnerBot 获胜；User 收到进贡，应由玩家自己选还贡牌
    prev = {"rank_order": ["User", "PartnerBot", "LeftBot", "RightBot"]}
    info = resolve_tribute(hands, prev, defer_user_return=True)
    assert info["mode"] == "double"
    pending = [p for p in info["pending_returns"] if p["from"] == "User"]
    assert pending
    assert pending[0]["candidates"]
    assert "等待 User 选择还贡牌" in info["summary"]
    assert all(r["from"] != "User" for r in info["returns"])


def test_wild_card_is_not_tributed():
    hand = [_card(Suit.HEARTS, Rank.R2), _card(Suit.SPADES, Rank.RA)]
    card = choose_tribute_card(hand)
    assert int(card.rank) == int(Rank.RA)


def test_wild_card_follows_level_rank_in_tribute():
    from backend.tribute import resolve_tribute
    hands = {
        "User": [_card(Suit.SPADES, Rank.R3), _card(Suit.SPADES, Rank.R4)],
        "RightBot": [_card(Suit.HEARTS, Rank.R5), _card(Suit.SPADES, Rank.RA)],
        "PartnerBot": [_card(Suit.SPADES, Rank.R8)],
        "LeftBot": [_card(Suit.SPADES, Rank.R6)],
    }
    prev = {"rank_order": ["User", "LeftBot", "PartnerBot", "RightBot"]}
    info = resolve_tribute(hands, prev, level_rank=Rank.R5)
    assert info["tributes"][0]["rank"] == int(Rank.RA)
