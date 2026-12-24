# Master 战术条目审计（对照合并整理稿）

来源：`D:\Obsidian\LLMwiki\wiki\掼蛋实战技巧与概率合并整理.md`
Master：`backend/guandan_master_bot.py`（v3 默认，`strong`）

图例：✅ 已覆盖 | ◐ 部分覆盖/需场景测试 | ✗ 缺口 | — 当前训练器不适用

| # | 条目 | Master 现有逻辑 | 状态 | 缺口/动作 |
|---:|---|---|---|---|
| 1 | 开局定主攻/助攻 | `_assign_team_role` + `_tactical_decide` 的 `RUNNER/SUPPORT/SOLO_*` | ✅ | 加角色/座位专项测试 |
| 2 | 理牌减少轮次 | `decompose_hand` 的 `HandPartition.total_turns/score` | ✅ | 加“拆牌是否减少轮次”测试 |
| 3 | 不拆炸弹/完整三连对 | `decompose_hand` 权重、`_score_lead_combo` 结构差 | ✅ | 加拆牌回归测试 |
| 4 | 逢人配优先同花顺/炸弹 | `decompose_hand` 的 wild 处理；`wild_penalty` | ✅ | 加 wild 优先级测试 |
| 5 | 情况不明对子先行 | `_score_lead_combo` 的 `PAIR` 加分 | ◐ | 没有“情况不明”的显式特征；做开局测试 |
| 6 | 有王可单张/无王三带二 | `_score_lead_combo` 单张/三张分值 | ◐ | 加王牌/无王开局场景测试 |
| 7 | 记王、级牌、A/K、断张 | `GameTracker.unseen_by_rank/unseen_suit_rank` | ✅ | 已支持精确计牌 |
| 8 | 5/10 控制顺子 | `count_higher_non_bomb` 的 straight 计数会看未见牌 | ◐ | 增加 `straight_key_remaining` 特征/专项测试 |
| 9 | 断张推炸弹 | `max_possible_opp_bomb` 只做“可能/不可能”；新增 `opponent_bomb_risk` 概率 | ◐ | 概率特征已加；`bomb_prob_weight` 默认 0，待验证 |
| 10 | 已出炸弹数/倍数 | `bombs_played_total`、`mult_so_far`、`bomb_multiplier` | ✅ | 已有 |
| 11 | 各家接不住的牌型 | `passed_on`、`estimate_beat_prob` 的 pass_discount | ✅ | 已有 |
| 12 | 炸弹三用途 | `_score_lead_combo` 炸弹惩罚、跟牌 `bomb` 分支、`_pimc_search` | ✅ | 加“该不该炸”专项测试 |
| 13 | 小炸抢权/大炸留残局 | 炸弹分值、`opp_min` 分段、`is_soft_boss` | ✅ | 已有，需残局验证 |
| 14 | 对手剩 4/5 张 | 领牌 `opp_min<=5`、`next_oc<=5`；跟牌拦截 | ◐ | 4/5 张具体处理需测试 |
| 15 | 对手剩 6/7/8/9/10 张 | 仅 `opp_min<=6/9` 的散点、PIMC `min_opp<=6` | ✗ | 缺显式梯度；先做残局专项测试，再决定是否加 `_TUNE` 权重 |
| 16 | 同花顺保留 | `_score_follow_candidates` 对 `STRAIGHT_FLUSH` 的小牌惩罚 | ✅ | 已有 |
| 17 | 不压队友/接风 | `_score_follow_candidates` 的 `last_is_mate`/`is_jiefeng_from_mate` | ✅ | 加接风/送牌测试 |
| 18 | 传牌必接/送队友牌型 | `SUPPORT` 的 teammate feed、`mate_c==1/2` 分支 | ◐ | 需要“队友剩单/对”专项测试 |
| 19 | 顶下家/吊下家 | `next_oc` 拦截、领牌 `next_oc==1` 加分 | ✅ | 已有，加测试 |
| 20 | 顶住上家 | 跟牌 `last_is_prev_opp` / PASS 评分 | ◐ | 上家可能是队友；当前是按牌权/角色，不是按方位一律顶 |
| 21 | 1v1 残局 | `_solve_1v1`（总剩牌<=24） | ✅ | 已有 |
| 22 | 残局留退路 | `_is_unstoppable_clear` + 领牌 `part_after.total_turns` | ◐ | 需“冲失败有没有后手”测试 |
| 23 | 三不带卡人 | `_score_lead_combo` 的 `TRIPLET` 加分 | ✅ | 已有 |
| 24 | 钢板大小留大 | `CONSECUTIVE_TRIPLETS` 的 rank 递减评分 | ◐ | 加钢板专项测试 |
| 25 | 还贡/进贡 | 无 | — | 当前训练器无进贡流程 |
| 26 | 心理战/表情/拖延 | 无 | — | 不可在固定自对弈中验证 |
| 27 | 炸奇不炸偶（9/10、7/8、5/4） | 没有显式奇偶规则 | ✗ | 不做硬规则；做残局测试后再定 |
| 28 | 王牌先小后大 | 单张分值/控制牌保留存在，但没有“队友/对手出单”的显式双王顺序 | ◐ | 两副牌有两王，需按局面测试 |
| 29 | 理牌是控局不是整牌 | `_score_combos` 有轮次成本、控制数、结构分 | ◐ | 需要“主攻/辅助、控权 vs 少轮次”专项测试 |
| 30 | 同花顺敢造敢弃 | `_combo_strength_value` 给同花顺 22+ 分；`decompose_hand` 比较结构差 | ◐ | 需要“有控制牌/无回收”的造弃场景测试 |
| 31 | 炸弹数量比大小重要 | `_score_combos` 同时计算炸弹数和轮次成本；新增 `_TUNE["bomb_count_weight"]`（默认 0） | ◐ | 专项测试已记录当前行为；权重待自对弈验证 |
| 32 | 拆顺看后续出路 | `_score_combos` / `_score_lead_combo` 看剩余结构和控制 | ◐ | 需要“拆后有回收/无回收”测试 |
| 33 | 王/级牌/逢人配单独管控 | `_combo_strength_value` + `decompose_hand` 的 wild 处理 | ✅ | 加专项测试 |

## 本轮已补的缺口

1. 新增 `backend/guandan_probabilities.py`：
   - `hypergeom_at_least`：超几何概率；
   - `bomb_probability_for_rank` / `any_opp_bomb_probability`：从当前未见牌估算对手成炸风险；
   - `straight_key_remaining`：5/10 未见张数。
2. `GameTracker.opponent_bomb_risk()`：把当前未见牌概率接入 Master。
3. `_TUNE["bomb_prob_weight"]`：默认 `0.0`（不改变默认行为），可交给自对弈进化调参。
4. 新增 `tests/test_guandan_probabilities.py` 验证概率计算边界，`tests/test_master_bomb_risk.py` 验证断张时 `opponent_bomb_risk` 确实升高。
5. 新增 `tests/test_master_tactics_scenarios.py`：同花顺成牌/保留、8 张同点合成大炸的当前行为、SUPPORT/RUNNER 角色判定。

## 已补专项测试

- `tests/test_master_tactics_scenarios.py`：同花顺成牌/保留、8 张同点合成大炸、SUPPORT/RUNNER、必胜清牌控制数；
- `tests/test_master_endgame_scenarios.py`：对手 4/5/6–10 张跟牌、队友剩 1/2 张送牌、队友领出被拦/让牌、王牌保留；
- `tests/test_master_bomb_risk.py`、`tests/test_guandan_probabilities.py`：断张成炸概率；

## 剩余待补（需要更大样本或新特征）

- 对手 7/8/9/10 张的显式梯度：目前只有 4/5 有专项测试，6–10 仍主要依赖通用 `opp_min`；
- 接风后“不压队友/直接接风”的完整场景；
- 拆顺后“有回收/无回收”的对比场景；
- 王牌先小后大在队友/对手两种语境下的完整场景；
- `bomb_prob_weight`、`bomb_count_weight` 的自对弈验证。

原则：先写测试锁定现状，再决定是否改 `_TUNE` 权重；没有验证的缺口不直接变成硬规则。
