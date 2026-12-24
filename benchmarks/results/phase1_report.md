# 第一阶段：本地策略基线（修正版）

## 重要修正

基准脚本最初的 `make_deck()` 把大小王追加在花色循环内部，生成了 **120 张牌堆**（大小王各 4 张/副），而 `GuandanGame.start_game()` 实际是 108 张（大小王各 1 张/副）。这会让固定牌局出现额外王牌，早期结果作废。

已修正 `benchmarks/phase1_local_baseline.py`，现在牌堆为 108 张，与游戏引擎一致。`backend/local_strategy_v2.py` 的牌堆构建也同步修正。

## 基准配置

- 50 个 seed（0–49）；
- 每副牌 4 次座位轮换；
- 每副牌 2 次阵营对调（候选依次坐 Team A / Team B）；
- 每个 matchup 400 局，共 800 局；
- 对局结束不写 history/ 和 game_history.json。

运行：

```bash
python benchmarks/phase1_local_baseline.py \
  --seeds 50 --rotations 4 --orientations 2 \
  --out benchmarks/results/phase1_after_teammate_fix.json
```

## 修复内容

`backend/ai_client.py` 中 5 处 `teammate` 表达式统一改为 `teammate_of(role)`：

- User → PartnerBot
- PartnerBot → User
- RightBot → LeftBot
- LeftBot → RightBot

回归测试：`tests/test_local_fallback_teammate.py`。

## 修正后的基线结果

结果文件：`benchmarks/results/phase1_after_teammate_fix.json`

| 对手 | 局数 | 候选胜率 | 候选最终分均值 | 候选基础分均值 | 候选升级均值 | 候选剩余手数均值 | 候选决策耗时 | 非法 | 异常 | 未完成 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `random` | 400 | 96.00% | 327.75 | 261.75 | 2.618 | 0.19 | 1.77 ms | 0 | 0 | 0 |
| `legacy_no_hand_opt` | 400 | 58.00% | 50.75 | 44.50 | 0.445 | 2.397 | 0.87 ms | 0 | 0 | 0 |

阵营/旋转：

- 对 `legacy_no_hand_opt`：Team A 57.0%、Team B 59.0%；旋转 0–3：60%、58%、55%、59%；
- 对 `random`：Team A 96.0%、Team B 96.0%；旋转 0–3：94%、99%、97%、94%。

结论：修复 `User` 队友映射后，阵营差消失；108 张牌堆下 v1 对 `legacy_no_hand_opt` 的胜率为 58.0%，对 `random` 为 96.0%。

## 调参后的默认 local-script（v1.1）

在固定基准上筛选了 `tactics_data.json` 的 local_fallback 配置，最终保留两项：

- `following.yield_to_teammate = true`，但新增 `yield_teammate_max_count = 9`：只在队友剩余 ≤9 张时让牌；
- `intercept.avoid_same_count_when_leading = false`：首发不再刻意避开与下家对手剩余张数相同的牌。

结果文件：`benchmarks/results/phase1_tuned_v1.json`（50 seeds × 4 旋转 × 2 阵营对调，每个 matchup 400 局）

| 对手 | 局数 | 调参前胜率 | 调参后胜率 | 调参后基础分均值 | 调参后剩余手数均值 | 非法 | 异常 | 未完成 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `random` | 400 | 96.00% | 92.50% | 239.75 | 0.352 | 0 | 0 | 0 |
| `legacy_no_hand_opt` | 400 | 58.00% | **62.75%** | 72.75 | 1.805 | 0 | 0 | 0 |

阵营/旋转：对 `legacy_no_hand_opt`，Team A 62.5%、Team B 63.0%；旋转 0–3 为 65%、64%、60%、62%。对 `random`，旋转 0–3 为 92%、95%、94%、89%。

取舍：对 `legacy_no_hand_opt` +4.75 个百分点，对 `random` -3.5 个百分点；不是全面压制，但主基准（同源策略）明显提升，且阵营对称。当前 `tactics_data.json` 已采用该配置，默认 local-script 即 v1.1。

## 继续调参（v1.2，当前默认）

在 v1.1 基础上继续筛选阈值，最终保留：

- `leader.opp_low_threshold = 4`；
- `intercept.opp_hand_low_threshold = 4`；
- `following.yield_teammate_max_count = 9`；
- `intercept.avoid_same_count_when_leading = false`。

结果文件：`benchmarks/results/phase1_tuned_v12.json`（400 局/对手）

| 对手 | 局数 | v1（原始） | v1.1 | v1.2 | 基础分均值 | 剩余手数均值 | 非法 | 异常 | 未完成 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `random` | 400 | 96.00% | 92.50% | 92.25% | 237.25 | 0.357 | 0 | 0 | 0 |
| `legacy_no_hand_opt` | 400 | 58.00% | 62.75% | **65.25%** | 81.50 | 1.940 | 0 | 0 | 0 |

对 `legacy_no_hand_opt`：Team A 65.5%、Team B 65.0%；旋转 0–3 为 68%、68%、62%、63%。对 `random`：Team A 91.0%、Team B 93.5%。当前默认配置为 v1.2。

## 阈值继续上调（v1.3，当前默认）

在 v1.2 基础上继续筛 `opp_low` 阈值，最终定为：

- `leader.opp_low_threshold = 5`；
- `intercept.opp_hand_low_threshold = 5`；
- `following.yield_teammate_max_count = 9`；
- `intercept.avoid_same_count_when_leading = false`。

结果文件：`benchmarks/results/phase1_tuned_v13.json`（400 局/对手）

| 对手 | 局数 | v1（原始） | v1.1 | v1.2 | v1.3 | 基础分均值 | 剩余手数均值 | 非法 | 异常 | 未完成 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `random` | 400 | 96.00% | 92.50% | 92.25% | 92.00% | 232.75 | 0.385 | 0 | 0 | 0 |
| `legacy_no_hand_opt` | 400 | 58.00% | 62.75% | 65.25% | **67.50%** | 83.00 | 2.147 | 0 | 0 | 0 |

对 `legacy_no_hand_opt`：Team A 67.5%、Team B 67.5%；旋转 0–3 为 69%、69%、66%、66%。对 `random`：Team A 90.5%、Team B 93.5%。当前默认配置为 v1.3。

相对原始 v1：`legacy_no_hand_opt` **58.0% → 67.5%（+9.5）**；`random` 96.0% → 92.0%（-4.0）。

## 残局控权扩展（v1.4 / v1.5，当前默认）

新增 `leader.control_single_any = true`：当任意对手剩余 ≤ `opp_low_threshold` 时，只要手里有单张可首发，就出最大单张控权；不再要求「手里全是单张」。

- v1.4：阈值 5，`legacy_no_hand_opt` 77.25%、`random` 92.75%（400 局/对手，`phase1_tuned_v14.json`）。
- v1.5：阈值 9，`legacy_no_hand_opt` **81.75%**、`random` **91.25%**（400 局/对手，`phase1_tuned_v15.json`）。

结果文件：`benchmarks/results/phase1_tuned_v15.json`（400 局/对手）

| 对手 | 局数 | v1（原始） | v1.3 | v1.4 | v1.5 | 基础分均值 | 剩余手数均值 | 非法 | 异常 | 未完成 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `random` | 400 | 96.00% | 92.00% | 92.75% | 91.25% | 228.00 | 0.422 | 0 | 0 | 0 |
| `legacy_no_hand_opt` | 400 | 58.00% | 67.50% | 77.25% | **81.75%** | 198.50 | 0.357 | 0 | 0 | 0 |

对 `legacy_no_hand_opt`：Team A 82.0%、Team B 81.5%；旋转 0–3 为 83%、84%、82%、78%。对 `random`：Team A 91.0%、Team B 91.5%。当前默认配置为 v1.5。

相对原始 v1：`legacy_no_hand_opt` **58.0% → 81.75%（+23.75）**；`random` 96.0% → 91.25%（-4.75）。
