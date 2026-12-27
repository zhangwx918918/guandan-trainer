# Guandan Master Bot v4（适配新版 `guandan-trainer` `2→A` 动态级牌的 C++17 加速 + 纯自对弈掼蛋 AI）

专为新版 [zhangwx918918/guandan-trainer](https://github.com/zhangwx918918/guandan-trainer)（commit `464eda29+`，支持完整 `2 → A` 动态级牌、进贡/还贡/抗贡、晋级/过A）编写的高强度掼蛋 AI。

默认通过零依赖 **C++17 位掩码搜索引擎 v4**（`guandan_engine.dll`，`ENGINE_VERSION=4`）加载 **累计约 975 万局纯自对弈训练的 240 维有效策略权重**（`v4_g045` 冠军，752 槽 ABI），支持 **13 级动态级牌自动识别** 与 **无偏两阶段抗赢家诅咒 PIMC 搜索**，并在缺少动态库或设置 `GUANDAN_PURE=1` 时自动无缝回退到纯 Python 3.10+ 引擎。

完整对齐新版原项目全部规则：全 13 级动态级牌 `2→A`（级牌最大仅次于王、红桃级牌为逢人配、非级牌 `2` 最小）、`A-2-3-4-5`/`2-3-4-5-6` 顺子与同花顺、同花顺 > 5 张炸且 < 6 张炸、6+ 炸弹/四大天王翻倍、接风，以及 `TRIPLET_PAIR` 中 `tw + pw <= 1` 与不可用王对等限制。

## 核心文件

- [`guandan_master_bot.py`](./guandan_master_bot.py)：Python 入口、13 级动态级牌自动检测（`detect_level_rank`）、C++ 动态库自动加载器、内置 `v4_g045` 权重、纯 Python 兜底引擎与 CLI（4 种接入模式，含 `--full-match` 2→A 连打）
- [`guandan_engine.dll`](./guandan_engine.dll)：预编译 Windows x64 C++17 位掩码引擎 v4（零第三方依赖，仅依赖操作系统线程 API）
- [`guandan_engine.cpp`](./guandan_engine.cpp)：C++17 引擎完整源码（0 `-Wall -Wextra` 警告，Linux / macOS 可一键编译 `.so` / `.dylib`）
- [`test_guandan_master_bot.py`](./test_guandan_master_bot.py)：18 项测试（单测 + Python 300 手 / C++ 1,000 手 + **全 13 级 1,300 手规则 100% 一致性** + 500 残局全 13 级必胜证书 fuzz 校验）
- [`AI_USAGE_GUIDE.md`](./AI_USAGE_GUIDE.md)：面向 AI 编程助手的接入指南（精确 API 契约、4 种接入配方、踩坑提示与自检命令）
- `README.md`：本说明文档

> **如果你把本包发给朋友**：直接把压缩包发给他即可，让他的 AI 编程助手（Claude Code / Cursor / Codex / Antigravity 等）先阅读 [`AI_USAGE_GUIDE.md`](./AI_USAGE_GUIDE.md)。

## 跨平台运行与兜底

- **Windows x64**：开箱即用，自动加载同目录 `guandan_engine.dll`。
- **Linux / macOS 一键编译原生库**：
  ```bash
  # Linux
  c++ -std=c++17 -O3 -DNDEBUG -fno-exceptions -fno-rtti -shared -fPIC -pthread guandan_engine.cpp -o guandan_engine.so
  # macOS
  c++ -std=c++17 -O3 -DNDEBUG -fno-exceptions -fno-rtti -shared -fPIC guandan_engine.cpp -o guandan_engine.dylib
  ```
- **纯 Python 兜底**：若无原生动态库、平台不匹配或设置 `GUANDAN_PURE=1`，自动回退到纯 Python 引擎（仍含拆牌、记牌、1v1 精确求解与 PIMC 搜索）。

## v4 核心架构升级

1. **原生 13 级动态级牌位掩码引擎（`guandan_engine.cpp`，`ENGINE_VERSION=4`）**：
   - 内建全 13 级 `levelFace ∈ 0..12` 精确双射（`powOfFace` / `wildSlotForLevel` / `faceMask[13]`），与新版 `guandan-trainer/backend/rules.py` 在 **全部 13 个级牌 × 100 手随机局（1,300 手首发+跟牌）逐招 100% 完全一致**。
   - 无需修改旧调用方签名：`choose_move()` 内置 `detect_level_rank()` 从合法招式与手牌自动推断当前级牌（带 64 项缓存），同时也支持显式传入 `level_rank` 参数。
   - **精确花色-点数记牌（`unplayed_sr[52]`）** 与预计算 `liveRuns`/`liveFlush`/`hasAnyFlush`，准确判定对手是否可能凑出同花顺。
2. **抗赢家诅咒（Anti-Winner's-Curse）两阶段无偏搜索**：
   - **平静开局门控（`quiet_max_total=50`）**：跳过早期高方差无信息 PIMC 覆盖，彻底消除早期噪声并大幅降延；在 `strong` 与 `max` 档均生效。
   - **牌型多样性根筛选**：同一 `(type, rank)` 最多保留 2 个候选，防止带牌变体挤占搜索名额，并强制保底 `PASS`、双炸弹、喂牌与不同牌型。
   - **Stage-1 / Stage-2 独立世界样本分割验证**：Stage-1 筛选出的挑战者必须在 **全新独立 CRN 世界集合** 的 Stage-2 上再次通过检验才能覆盖策略首推，消除传统 PIMC 的选优偏差；同时关闭多玩家全知 `two_ply`/`exact_multi` 策略融合退化，专注强化 **1v1 残局精确求解（扩至 ≤ 32 张，花色同构加速 + 20 万 / 45 万节点）**。
   - **`max` 档 4 线程并行 + 免页故障工作线程**：实测单手仅 **4.17 ms**（较 v3 `max` 快 2.22 倍）。
3. **240 维全级牌 + 混合搭档纯自对弈策略（`v4_g045`）**：
   - 在 v3 的 176 维基础上新增 **64 维动态/节奏/协作特征**（`w[176..239]`）：多控拆牌与三张控牌、12 维细粒度 PASS 场景、竞速轮次差 `turns - powers`、接风留炸、搭档强弱自适应与炸弹张数精准匹配。
   - 全程 **100% 纯自对弈训练**（v4 阶段新增约 **255 万局** 全 13 级随机级牌 + 25% 混合搭档自对弈，累计约 **975 万局**；严格未接触任何外部 AI 代码或权重）；752 槽 ABI 预留 512 维残差 MLP 位（经 Gate 3 严格实盘验收未过门控已置零，运行时零额外开销）。
4. **增强型必胜清牌与护接风证书（`findGuaranteedExitStatic`）**：
   - 新增 **队友残牌控牌保护**（队友占桌且剩 1–5 张时不盲目截断/强炸）与 **落败保二游零翻倍锁**（对手已头游时仅在零翻倍风险下锁二游），经 500 个随机小残局 × 全 13 级 × 20 组对抗分牌 fuzz 验证 **0 假阳性**。

## 强度档位（`--strength`）

| 档位 | 搜索策略（C++ v4 引擎） | 实测单手耗时 | 适用场景 |
|---|---|---:|---|
| `fast` | 240 维训练策略 + 全 13 级公开记牌 + 必胜证书 | **~0.4–1.3 ms**（单线程） | 极速批量评测 / 兜底 |
| `strong`（默认） | + 增强必胜证书 + 1v1 精确求解（≤32 张）+ 两阶段无偏 CRN PIMC | **~5.2 ms**（单线程独享）<br>~8.6–10.8 ms（多进程高负载） | 日常对战 / 实战推荐 |
| `max` | + 4 线程并行 2.5× CRN 采样 + 12 路多样性根 + 45 万节点 1v1 精确求解 | **~4.2 ms**（4 线程并行） | 极限强度 |

## 四种接入模式

### 1. 自动连服务打牌（`play` CLI，零依赖，支持 `2→A` 整场连打）

```bash
# 完整 2→A 晋级+进贡连打一整场（新版 guandan-trainer）
python guandan_master_bot.py play --url http://127.0.0.1:8002 --full-match --strength strong --verbose

# 连续单局打 5 局
python guandan_master_bot.py play --url http://127.0.0.1:8002 --games 5 --strength strong --verbose

# 加入已有对局
python guandan_master_bot.py play --url http://127.0.0.1:8002 --game-id <GAME_ID> --token <TOKEN> --strength max --delay 0.5
```

### 2. 作为 OpenAI 兼容本地模型挂进 Bot 座位（`serve-llm` CLI）

```bash
python guandan_master_bot.py serve-llm --host 127.0.0.1 --port 8010 --strength strong
```

在 `guandan-trainer` 的 `.env` 中配置对应角色（并在界面「模型设置」中把该角色从 `local-script` 切到 `guandan-master-bot`）：

```env
RIGHTBOT_LLM_BASE_URL=http://127.0.0.1:8010/v1
RIGHTBOT_LLM_API_KEY=local-dummy-key
RIGHTBOT_LLM_MODEL=guandan-master-bot
```

### 3. Python 直接嵌入（Drop-in API，零改动兼容新版 `backend/local_strategy_v3.py`）

```python
from guandan_master_bot import choose_move, choose_local_move_v2, local_fallback_move, backend_name

print("Active backend:", backend_name())  # "C++ search" or "Python"
move_id = choose_move(
    role,
    valid_moves,
    last_move=game.last_move,
    remaining_counts=remaining_counts,
    hand_cards=hand_card_ids,
    history=game.history,
    finished_players=game.finished_players,
    strength="strong",
    # level_rank=int(game.level_rank),  # 可选：省略时自动从合法招式检测当前 2→A 级牌
)
```

> **新版 `guandan-trainer` 一键替换**：直接将 `guandan_master_bot.py` 与 `guandan_engine.dll` 复制到 `guandan-trainer/backend/`，设置 `GUANDAN_LOCAL_ENGINE=v3`（或修改 `backend/tactics_data.json` 中 `"engine": "v3"`）即可零代码切换全桌默认本地 Bot 为 v4！

### 4. 本地基准评测（`bench` CLI）

```bash
python guandan_master_bot.py bench --repo <guandan-trainer目录> --seeds 50 --rotations 4 --orientations 2 --matchups local_script --strength strong
```

## 实测基准成绩（全新未见对称种子，零泄漏公开信息）

### 1. 新版 `guandan-trainer` 完整 `2 → A` 晋级+进贡+过A 整场对战（未传 `level_rank`，全自动级牌检测）

| 对阵 | 档位 | 整场数 | 我方胜场（95% CI） | 平均每场手数 | 耗时（我方 vs 对方） | 说明 |
|---|---|---:|---:|---:|---:|---|
| **`v4` vs 原仓库最新 `codex_bot`** | `strong` | **100 场** | **100/100 (100.00%)** `[100.0%, 100.0%]` | 9.14 局 | **8.78 ms** vs 15.17 ms | 1.73× 更快，碾压级完胜 |
| **`v4` vs 原仓库最新 `codex_bot`** | `max` | **40 场** | **40/40 (100.00%)** `[100.0%, 100.0%]` | 9.30 局 | 42.98 ms vs 50.11 ms* | *优化前实测；最终 `max` 已提速至 ~4.2 ms |
| **`v4` vs 冻结基线 `v3_g050`** | `strong` | **60 场** | **59/60 (98.33%)** `[95.07%, 100.0%]` | 9.90 局 | **9.97 ms** vs 19.35 ms | 1.94× 更快 |
| `v4` vs `CodexV251` | `strong` | — | 对方崩溃无法完赛 | — | — | `CodexV251` 遇到非级牌 `2` 时抛 `ValueError` |

### 2. 单局固定打 2 对称发牌盲测（所有基准均使用独立未见种子）

| 对阵 | 档位 / 模式 | 局数 | 我方胜率（95% CI） | 平均最终分 | 平均基础分 | 双上 / 双下 | 耗时（我方 vs 对方） |
|---|---|---:|---:|---:|---:|---:|---:|
| **`v4` vs 冻结基线 `v3_g050`** | `strong` | **600** | **52.67%** (316/600) `[49.95%, 55.39%]` | **+22.50** | **+12.83** | **163 / 135** | **9.57 ms** vs 17.62 ms（独享 **5.20 ms**） |
| **`v4` vs 冻结基线 `v3_g050`** | `max` | **200** | **50.50%** (101/200) `[45.58%, 55.42%]` | **+0.50** | **+7.00** | **47 / 45** | **4.17 ms** vs 9.26 ms（**2.22× 更快**） |
| **`v4` vs 冻结基线 `v3_g050`** | `fast` | **600** | **50.17%** (301/600) `[47.33%, 53.00%]` | **+3.50** | **+0.83** | 153 / 156 | 1.31 ms vs 1.08 ms |
| **`v4` vs 冻结基线 `v3_g050`** | `mixed-local`（配弱搭档） | **200** | **50.50%** (101/200) `[45.58%, 55.42%]` | -0.50 | -2.50 | 23 / 26 | **9.82 ms** vs 20.72 ms |
| **`v4` vs `CodexTeam`** | `strong` | **400** | **56.00%** (224/400) `[52.22%, 59.78%]` | **+41.25** | **+33.00** | **121 / 74** | **8.62 ms** vs 20.33 ms（**2.36× 更快**） |
| **`v4` vs `CodexV251`** | `strong` | **400** | **50.75%** (203/400) `[47.04%, 54.46%]` | **+0.50** | -1.00 | 95 / 96 | **10.85 ms** vs 22.84 ms（**2.10× 更快**） |
| **`v4` vs `CodexV251`** | `mixed-local`（配弱搭档） | **200** | **51.00%** (102/200) `[46.38%, 55.62%]` | -10.00 | -8.50 | 22 / 31 | **8.41 ms** vs 22.80 ms（v3 曾仅 41.67%，**+9.33 pp 翻盘**） |
| **`v4` vs `local_script`（v1.3）** | `strong` | **200** | **98.00%** (196/200) `[96.07%, 99.93%]` | **+329.0** | **+283.5** | **185 / 0** | 10.45 ms vs 2.29 ms |

### 3. 端到端联调与测试验证（基于新版 `guandan-trainer` `464eda29`）

- **C++ 模式完整测试**：**18/18 OK**（5.25s；含 Python 300 手、C++ 1,000 手、**全 13 级 1,300 手规则一致性**、级牌自动检测与 500 残局全 13 级 × 20 组对抗分牌必胜证书 fuzz 校验，**0 假阳性**）。
- **纯 Python 兜底模式（`GUANDAN_PURE=1`）**：**12 passed, 6 skipped（OK）**。
- **实盘 HTTP `--full-match`（`2 → A` 整场连打，搭档/对手均为新版默认本地 Bot）**：**12 局 0 报错双上过 A 夺冠（10/12 胜 = 83.3%，`mean_score=+158.3`，单手 `0.7–9.7 ms`）**，完整经历动态级牌 `2→5→7→8→J→K→A`、进贡/还贡与打 A 末游规则。
- **实盘 HTTP `--games 3`**：**3/3 完赛、0 报错，2/3 胜（66.7%，`mean_score=+100.0`，单手 `0.5–4.8 ms`）**。
- **实盘 `serve-llm`（通过真实 `backend.ai_client.get_ai_decision` + OpenAI SDK）**：**5/5 首轮 HTTP 200 OK，0 重试、0 警告、0 兜底**。
