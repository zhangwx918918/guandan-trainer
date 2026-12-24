"""掼蛋概率先验：从当前未见牌计算对手成炸等风险。

注意：这是基于未见牌池的超几何近似；对手手牌不是独立抽样，
但比“只看可能/不可能”的确定性判断更有层次。默认只作为可调特征，
不直接改变 Master 的既有决策。
"""
from __future__ import annotations

from math import comb


def hypergeom_at_least(population: int, successes: int, draws: int, need: int) -> float:
    """从 population 中抽 draws 张，至少抽到 need 张 successes 的概率。"""
    population = int(population)
    successes = max(0, min(int(successes), population))
    draws = max(0, min(int(draws), population))
    need = max(0, int(need))
    if need <= 0:
        return 1.0
    if draws < need or successes < need:
        return 0.0
    denom = comb(population, draws)
    if denom == 0:
        return 0.0
    lo = max(need, draws - (population - successes))
    hi = min(successes, draws)
    total = 0
    for i in range(lo, hi + 1):
        total += comb(successes, i) * comb(population - successes, draws - i)
    return total / denom


def bomb_probability_for_rank(
    unseen_by_rank: dict[int, int],
    unseen_total: int,
    opponent_cards: int,
    rank: int,
    wilds: int = 0,
    need: int = 4,
) -> float:
    """某一对手手牌中，某个点数至少 need 张（可含逢人配）的概率。"""
    copies = int(unseen_by_rank.get(rank, 0))
    # 逢人配可补任意点数；这是简化上界，不把两张逢人配当成独立牌。
    if rank != 15:
        copies = min(int(unseen_total), copies + max(0, int(wilds)))
    return hypergeom_at_least(int(unseen_total), copies, int(opponent_cards), int(need))


def any_opp_bomb_probability(
    unseen_by_rank: dict[int, int],
    unseen_total: int,
    opponent_cards: int,
    wilds: int = 0,
    need: int = 4,
) -> float:
    """一个对手至少有一个点数达到 need 张的概率（各点数近似独立并集）。"""
    if opponent_cards < need or unseen_total < need:
        return 0.0
    miss = 1.0
    for rank in range(3, 16):
        p = bomb_probability_for_rank(unseen_by_rank, unseen_total, opponent_cards, rank, wilds, need)
        miss *= (1.0 - p)
    return max(0.0, min(1.0, 1.0 - miss))


def straight_key_remaining(unseen_by_rank: dict[int, int]) -> dict[str, int]:
    """返回 5 和 10 的未见张数，供顺子压力特征使用。"""
    return {"5": int(unseen_by_rank.get(5, 0)), "10": int(unseen_by_rank.get(10, 0))}
