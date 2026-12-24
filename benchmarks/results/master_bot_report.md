# Master Bot 对抗评估（用户提供脚本）

来源：`C:\Users\zhangwx\Desktop\guandan_master_bot_package.zip` → 解压/复制为 `backend/guandan_master_bot.py`。
接入：`benchmarks/phase1_local_baseline.py` 新增 `master_bot` 对手；`backend/local_strategy_v3.py` 为薄封装候选。

## 实测（固定 108 张牌、4 旋转、2 阵营互换）

| 对阵 | 局数 | 结果 | 单步耗时 | 非法/异常/未完成 |
|---|---:|---:|---:|---:|
| Master `strong` 作候选 vs 本地 v1.5 | 40 | **97.50%** | 41.17 ms | 0/0/0 |
| 本地 v1.5 作候选 vs Master `strong` | 80 | **3.75%**（Master 96.25%） | 1.13 ms | 0/0/0 |
| 本地 v1.5 作候选 vs Master `fast` | 80 | Master **96.25%** | 本地 9.15 ms | 0/0/0 |

结论：Master 明显强于当前 v1.5；差距不是小修参数能补的，主要来自完整的记牌/信念追踪、最优拆牌、团队角色战术、1v1 精确残局和 PIMC 搜索。

## 可吸收的组件

1. `GameTracker`：108 张精确记牌（点数/花色/逢人配/最大潜在炸弹/绝对压制），以及 PASS/领牌记录。
2. `HandDecomposer`：缓存化最优拆牌，支持同花顺、钢板、连对、顺子、逢人配。
3. `TacticalPolicy`：RUNNER/SUPPORT/DUEL 等角色分工、队友接风/喂牌、下家拦截、PASS 代价。
4. `_solve_1v1`：1v1 明牌残局 Alpha-Beta（≤24 张）。
5. `_pimc_search`：信念加权采样 + CRN + 标准误门控。

## 强度档位筛选（小样本自对弈）

- `max` vs `strong`：8 局，max 3/8；更多搜索不一定更好，保留 `strong`。
- `strong_lite`（16 采样/25ms）vs `strong`：8 局 4/8；`strong_plus`（32 采样/55ms）vs `strong`：8 局 4/8；没有稳定收益，保留 `strong`。
- 搜索门控扩展 `strong_wide`（更早搜索）vs `strong`：8 局 5/8；`strong_narrow`（更晚搜索）vs `strong`：两次共 12/24（50%），但耗时更低；没有稳定胜率收益，保留 `strong` 原门控。
- 结论：默认 `strong` 暂不改成 `max`/自定档；小样本仅作筛选，不当作最终结论。

## 自对弈进化长跑结果

- 已跑到第 10 代、共 76 个候选（screen 使用 `fast`，通过后独立 `strong` 种子验证）。
- 多个候选 screen 达到 0.625/0.600，但验证阶段分别为 0.500 / 0.250 / 0.375 / 0.438，全部被 KEEP 拒绝。
- 当前 `backend/local_policy_params.json`：`generation=10`，`params={}`，默认参数未被改写；历史记录在 `benchmarks/results/selfplay_evolution.jsonl`。
- 结论：在现有参数邻域没有找到经独立验证的稳定提升；继续加代数前应先改搜索/学习算法，不是继续随机变异。

## 自对弈进化闭环

- `benchmarks/selfplay_evolve.py`：每代变异战术/搜索参数，与当前冠军在固定牌局对弈；有独立种子验证（默认 ≥0.60 且分差为正）才接受并写 `backend/local_policy_params.json`，否则保留原参数。
- 已验证：小样本候选可被独立验证否决（screen 0.625 → validation 0.500 被 KEEP）；目前默认参数未被噪声改写。
- 这是参数级自对弈进化，不是神经网络 self-play RL。

## 当前状态

- 默认 `local-script` 已切到 v3（`backend/local_strategy_v3.py` → `backend/guandan_master_bot.py`），`tactics_data.json` 配置 `engine="v3"`、`v3_strength="strong"`。
- 旧 v1.5 保留为回退与基准对照；可用 `GUANDAN_LOCAL_ENGINE=v15` 切回，`MASTER_BOT_STRENGTH=fast` 切 fast 档。
- v3 `fast` 400 局：对 `legacy_no_hand_opt` 98.5%、对 `random` 100%，0 非法/异常/未完成，约 8–11 ms/步。
- v3 `strong` 对 v1.5 的 80 局反向测试中，v1.5 仅 3.75% 胜率（v3 96.25%），0 错误。
