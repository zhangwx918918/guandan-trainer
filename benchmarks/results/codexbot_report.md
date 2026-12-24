# CodexBot 对抗评估（用户提供包）

来源：`C:\Users\zhangwx\Desktop\CodexBot.zip`，解压于 `00_inbox/codexbot_package/CodexBot`。
使用其自带 `arena.py`，对手为当前默认本地策略 `backend/guandan_master_bot.py`（Master `strong`）。

## 验证

- `python -m unittest -v test_bot`：10/10 通过。
- `check_rules.py --rounds 200`：200 副手牌、600 次领牌/跟牌集合对照通过。
- `arena.py`：0 未完成、0 非法/异常（异常会中止）。

## 实测（对称换边，双方 strong 对 Master strong）

| CodexBot 档位 | 局数 | 胜率 | 95% 区间（按副） | 场均净分 | 场均基础分 | CodexBot ms/手 | Master ms/手 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `strong` | 160 | 60.62%（97/160） | 53.94–67.31% | +56.25 | +42.5 | 10.87 | 48.54 |
| `strong`（200 副 / 400 局） | 400 | **57.50%**（230/400） | 53.46–61.54% | +56.75 | +37.25 | 10.52 | 43.61 |
| `fast` | 80 | **62.50%**（50/80） | 52.12–72.88% | +87.5 | +55.0 | 0.356 | 45.00 |

## 当前状态

- 默认 `local-script` 已切到 v4（`backend/local_strategy_v4.py` → `backend/codex_bot.py` + `backend/search.dll`）；`tactics_data.json` 配置 `engine="v4"`、`v4_strength="strong"`。
- v3 Master 与 v1.5 保留为回退：`GUANDAN_LOCAL_ENGINE=v3|v15`；CodexBot 档位可用 `CODEX_BOT_STRENGTH=fast|strong|max` 切换。
- v4 `fast` 400 局：对 `legacy_no_hand_opt` 100%、对 `random` 100%，0 非法/异常/未完成，约 0.31 ms/步（`phase1_v4_fast_baseline.json`）。
- v4 `strong` 对 Master `strong`：160 局 60.62%，约 10.87 ms/步；对 legacy 4 局 smoke 全胜、约 7.4 ms/步。
