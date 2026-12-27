# AI 接入指南（给新版 `guandan-trainer` 仓库中的 AI 编程助手）

> 这份文档专为 Claude Code / Cursor / Codex / Antigravity 等 AI 编程助手编写。把整个 `guandan_master_bot/` 目录放进 `zhangwx918918/guandan-trainer`（含新版 `2→A` 动态级牌/进贡/晋级底座 `464eda29+`）根目录或任意位置后，按本指南即可零踩坑接入、评测与验证。

## 1. 包清单与运行约束

```text
guandan_master_bot/
├─ guandan_master_bot.py       # 核心 Python 入口、13 级自动检测、纯 Python 兜底引擎与 CLI
├─ guandan_engine.dll          # 预编译 Windows x64 C++17 位掩码搜索引擎（v4, ENGINE_VERSION=4）
├─ guandan_engine.cpp          # C++17 引擎完整源码（Linux / macOS 可一键编译 .so / .dylib）
├─ test_guandan_master_bot.py  # 18 项测试：单测 + 全 13 级 1,300 手一致性 + 500 残局必胜证书 fuzz
├─ README.md                   # 人类向说明与实测基准成绩
└─ AI_USAGE_GUIDE.md           # 本文档（AI 助手向接入规范）
```

- **依赖**：零第三方运行时依赖。`guandan_master_bot.py` 仅使用 Python 3.10+ 标准库；`guandan_engine.dll` 仅依赖 C 标准头文件与操作系统线程 API（无需 `pip install` 任何包，也无需 VC++ 运行库）。
- **自动后端选择与兜底**：
  - 启动时自动探测同目录的 `guandan_engine.dll`（Windows）/ `guandan_engine.so`（Linux）/ `guandan_engine.dylib`（macOS），校验 `gd_version() == 4` 与 `gd_param_count() == 752`。
  - 可用 `backend_name()` 检查当前后端（返回 `"C++ search"` 或 `"Python"`）。
  - **Linux / macOS 一键编译**（如需要原生加速）：
    ```bash
    # Linux
    c++ -std=c++17 -O3 -DNDEBUG -fno-exceptions -fno-rtti -shared -fPIC -pthread guandan_engine.cpp -o guandan_engine.so
    # macOS
    c++ -std=c++17 -O3 -DNDEBUG -fno-exceptions -fno-rtti -shared -fPIC guandan_engine.cpp -o guandan_engine.dylib
    ```
  - **纯 Python 兜底**：若缺失动态库、架构不匹配，或设置环境变量 `GUANDAN_PURE=1`，脚本会无缝回退到纯 Python 引擎（仍支持拆牌、记牌、1v1 精确求解与 PIMC 搜索）。
- **规则支持（全 13 级 `2 → A` 动态级牌原生对齐）**：
  - 完整对齐新版 `guandan-trainer` 规则：动态 `level_rank`（`2..A`，即内部 `3..15`；支持传入 `2` 或 `15` 表示打 2），当前红桃级牌 `H{level_rank}` 为逢人配，级牌大小仅次于小王/大王，非级牌 `2` 最小（低于 `3`）；`A-2-3-4-5`/`2-3-4-5-6` 顺子与同花顺，同花顺 > 5 张炸且 < 6 张炸，6+ 炸弹与四大天王翻倍，接风，以及 `rules.py` 中 `TRIPLET_PAIR` 的 `tw + pw <= 1` 限制。
  - **零侵入自动级牌检测**：即便旧版调用方未传 `level_rank`，`choose_move()` 也会通过 `detect_level_rank()` 从 `valid_moves` / `last_move` / `hand_cards` 自动精确推断当前级牌（经全 13 级单测验证 100% 准确）。若调用方手头已有 `game.level_rank`，显式传入 `level_rank=int(game.level_rank)` 可进一步省去检测开销。
- **角色与队伍**：`PLAYERS = ("User", "RightBot", "PartnerBot", "LeftBot")`；Team A = `("User", "PartnerBot")`，Team B = `("RightBot", "LeftBot")`。

## 2. Python API 精确契约

核心入口在 `guandan_master_bot.py`：

```python
choose_move(
    role: str,                                        # "User" | "RightBot" | "PartnerBot" | "LeftBot"
    valid_moves: list[dict],                          # game.get_legal_moves_for_current_player() 返回值
    last_move: dict | None = None,                    # game.last_move（含 "player" 字段；首发传 None）
    remaining_counts: dict[str, int] | None = None,   # {player: len(hand)}
    hand_cards: list[str] | None = None,              # 当前玩家手牌 ID 列表，如 ["H3-0", "H15-0", "J20-0"]
    history: list[dict] | None = None,                # game.history 完整流水（含 PLAY/PASS/ROUND_END）
    finished_players: list[str] | None = None,        # game.finished_players 完牌顺序列表
    *,
    strength: str = "strong",                         # "fast" | "strong" | "max"
    policy: tuple[float, ...] | None = None,          # 可选 752 维权重（默认内置 v4_g045；自动零填充 120/176/240 维）
    search_cfg: tuple[float, ...] | None = None,      # 可选 12 维 C++ v4 搜索配置（默认 None）
    level_rank: int | None = None,                    # 可选当前级牌（3..15，或传 2 自动映射为 15；省略时自动检测）
) -> int                                              # 返回所选 move 的 move["id"]（按 id 匹配，非下标）
```

兼容别名（签名与原项目完全一致）：

```python
choose_local_move_v2(role, valid_moves, last_move=None, remaining_counts=None,
                     hand_cards=None, history=None, finished_players=None,
                     level_rank=None) -> int  # strength="strong"

local_fallback_move(role, valid_moves, last_move=None, remaining_counts=None,
                    hand_cards=None) -> int  # strength="fast"
```

辅助工具函数与兼容符号：

- `backend_name() -> str`：返回 `"C++ search"` 或 `"Python"`。
- `detect_level_rank(valid_moves, last_move=None, history=None, hand_cards=None) -> int`：自动推断当前级牌（返回 `3..15`，其中 `15` 表示级牌 `2`）。
- `load_weights(source=None) -> tuple[float, ...]`：`"trained"` / `None` 返回内置 752 维 `TRAINED_WEIGHTS`（前 240 维为 `v4_g045`，后 512 维预留 MLP 置零），`"base"` 返回全零基线，也可传 JSON 文件路径（自动零填充 120/176/240 维权重到 752 维）。
- `_TUNE: dict[str, float]`：内置兼容字典，直接兼容新版 `guandan-trainer/backend/local_strategy_v3.py` 的参数加载钩子。

### 字段格式要求

- `valid_moves[i]`：`{"id": int, "type": int, "rank": int, "card_ids": list[str], "desc": str}`（也兼容含 `"cards"` 的原版引擎 dict）。
- `last_move`：`None` 表示首发；跟牌时需含 `"type"`, `"rank"`, `"card_ids"`（或 `"cards"`）及 `"player"`（用于判断队友/接风/下家对手）。
- `hand_cards`：引擎原始 ID（如 `"H15-0"` 表示红桃 2，`"H5-0"` 在打 5 时为红桃 5 逢人配，`"J20-0"` 小王，`"J21-1"` 大王）；也兼容 `"H-15"`, `"H2"`, `"♥2"`, `"JK小王"` 等显示格式（非标准 ID 时自动走纯 Python 引擎）。
- `history`：每条为 `{"player": ..., "action": "PLAY", "cards": [card_ids...], "desc": ...}`、`{"player": ..., "action": "PASS"}` 或 `{"action": "ROUND_END", ...}`。

### 关键强弱区别

- **传了完整 `history` + `finished_players`（推荐）**：启用 108 张精确公开记牌（含精确花色-点数同花顺记牌 `unplayed_sr[52]`）、**增强型 2/3 手确定性必胜清牌 + 护接风 + 队友残牌保护 + 落败零翻倍保二游证书**、**1v1 残局精确求解（≤ 32 张，花色同构加速）**、以及 **平静开局门控 + 牌型多样性根 + Stage-1/Stage-2 无偏样本分割 CRN PIMC**。
- **未传 `history`（或历史不完整）**：C++ 引擎自动禁用必胜证书并使用保守全牌堆上界计数，仅运行 240 维训练策略打分，避免误判低牌为绝对大牌。

## 3. 四种接入方案（按改动量从小到大）

### 模式 1：直接跑对战评测（零改动仓库，最推荐先跑）

在 `guandan-trainer` 根目录（或传 `--repo <仓库路径>`）：

```bash
python guandan_master_bot/guandan_master_bot.py bench \
  --repo . \
  --seeds 50 --rotations 4 --orientations 2 \
  --matchups local_script \
  --strength strong
```

- `--matchups` 支持逗号分隔：`local_script,local_script_v2,legacy_no_hand_opt,random`。
- 如需写入 JSON 报告，加 `--out bench_master.json`。

### 模式 2：HTTP 自动接管 `User` 座位对打（零改动仓库，支持新版 `--full-match` 2→A 连打）

假设朋友的 FastAPI 后端已启动在 `http://127.0.0.1:8002`：

```bash
# 新版 2→A 完整晋级+进贡+过A 整场连打（自动通过 prev_game_id/prev_token 串联）
python guandan_master_bot/guandan_master_bot.py play \
  --url http://127.0.0.1:8002 \
  --full-match --strength strong --verbose

# 新开 5 局独立单局自动打牌
python guandan_master_bot/guandan_master_bot.py play \
  --url http://127.0.0.1:8002 \
  --games 5 --strength strong --verbose

# 加入前端/他人已开好的对局（必须带 token）
python guandan_master_bot/guandan_master_bot.py play \
  --url http://127.0.0.1:8002 \
  --game-id <GAME_ID> --token <TOKEN> \
  --strength max --delay 0.5
```

注意踩坑：
- `/api/start` 在原项目限流为 **20 次 / 60 秒**；脚本已内置 HTTP 429 指数退避重试。
- 原项目 `/api/{game_id}/state` 对局中只返回最近 64 条 `recent_history`；脚本已通过 `_hid` 增量合并出完整历史，并自动读取 `state["level_rank"]` 重建 `last_move` 与 `finished_players`。
- 进贡/还贡/抗贡由新版 `guandan-trainer` 服务端在 `POST /api/start` 收到 `prev_game_id` + `prev_token` 时自动结算，`--full-match` 会自动串联直到一方过 A 决出整场胜者。
- 若 Bot 卡死，脚本会在 `turn != "User"` 且 `seq` 超过 20 秒不动时自动调 `/api/ai_retry`（需本机/受信任代理 IP）。

### 模式 3：作为 OpenAI 兼容本地模型挂进任意 Bot 座位（零改动仓库）

无需改任何后端代码，把 `RightBot` / `LeftBot` / `PartnerBot` 任意座位切换成本脚本：

```bash
# 1) 启动本地 OpenAI 兼容服务（默认监听 127.0.0.1:8010）
python guandan_master_bot/guandan_master_bot.py serve-llm \
  --host 127.0.0.1 --port 8010 --strength strong
```

2) 在 `guandan-trainer/.env` 中配置要接管的角色（例如 `RightBot`；值**不要加引号**）：

```env
RIGHTBOT_LLM_BASE_URL=http://127.0.0.1:8010/v1
RIGHTBOT_LLM_API_KEY=local-dummy-key
RIGHTBOT_LLM_MODEL=guandan-master-bot
```

3) **关键踩坑（必看）**：`backend/llm_config.py` 中 `model_selection.json`（运行时覆盖）**优先级高于 `.env`**，且仓库默认把三个陪玩都设成了 `"local-script"`。因此**必须**把对应角色从 `"local-script"` 切为 `"guandan-master-bot"`（二选一）：
   - 在前端「模型设置」里把对应角色改成 `guandan-master-bot`；或
   - 调用 `POST /api/models`（或编辑 `model_selection.json`）：
     ```json
     {
       "PartnerBot": "local-script",
       "LeftBot": "local-script",
       "RightBot": "guandan-master-bot",
       "COACH": "Xing4.1-Preview"
     }
     ```
   - 该模式走 `ai_client.py` 文本 prompt 解析，无完整 `history` ID 列表（仅策略打分、不启 PIMC），返回 `{"thought": ..., "id": ..., "desc": ...}` 实测首轮 100% 通过 `_desc_matches_move` 校验（0 重试、0 兜底）。

### 模式 4：深度嵌入 `guandan-trainer` 后端作为内置满血策略（推荐长期使用）

把 `guandan_master_bot.py` 与 `guandan_engine.dll`（或 Linux/macOS 下编译的 `.so`/`.dylib`）一起复制到 `guandan-trainer/backend/`：

#### 方案 A（新版 `464eda29+` 仓库零代码一键替换，最推荐）

新版 `guandan-trainer` 已内置 `backend/local_strategy_v3.py` 包装器并路由到 `backend/guandan_master_bot.py`：
1. 直接覆盖复制本包的 `guandan_master_bot.py` 与 `guandan_engine.dll`（或 `.so`/`.dylib`）到 `guandan-trainer/backend/`；
2. 设置环境变量 `GUANDAN_LOCAL_ENGINE=v3`（或修改 `backend/tactics_data.json` 中 `"local_fallback"."engine"` 为 `"v3"`），并可选设置 `MASTER_BOT_STRENGTH=strong`（或 `max`）；
3. 重启服务即可让全桌 `local-script` Bot 自动运行满血 v4（含完整 `history`、`finished_players` 与自动 `2→A` 动态级牌检测）。

#### 方案 B（自定义 / 旧版仓库直接挂钩）

若目标仓库没有 `local_strategy_v3.py`，可在 `backend/game_engine.py` 的同步版 `trigger_ai_turn` 与异步版 `trigger_ai_turn_async` 的 `if _is_script:` 分支直接调用：

```python
from .guandan_master_bot import choose_move as _master_choose_move
selected_id = _master_choose_move(
    current_player,
    moves,
    last_move=self.last_move,
    remaining_counts=remaining_counts,
    hand_cards=hand_card_ids,
    history=self.history,
    finished_players=self.finished_players,
    strength="strong",  # 可改 "fast" 或 "max"
    level_rank=int(getattr(self, "level_rank", 15)),
)
```

> **可选优化**：`game_engine.py` 在调用策略前有一段 `should_defer_to_teammate` 硬编码让路守卫。若希望完全由 `guandan_master_bot` 自己做接风与队友让牌决策，可在 `is_script_bot(current_player)` 为 `True` 时跳过该守卫。

## 4. 强度档位建议（C++ v4 引擎实测）

| `strength` | 行为 | 实测单手耗时 | 适用场景 |
|---|---|---:|---|
| `"fast"` | 240 维训练策略 + 全 13 级公开记牌 + 必胜证书 | **~0.4–1.3 ms**（单线程） | 高频批量评测 / 极速兜底 |
| `"strong"`（默认） | + 增强必胜证书 + 1v1 精确求解（≤32 张）+ 两阶段无偏 CRN PIMC | **~5.2 ms**（单线程独享）<br>~8.6–10.8 ms（多进程高负载） | 实战对战 / 默认推荐 |
| `"max"` | + 4 线程并行 2.5× CRN 采样 + 12 路多样性根 + 45 万节点 1v1 精确求解 | **~4.2 ms**（4 线程并行） | 极限强度 |

> 纯 Python 兜底模式（`GUANDAN_PURE=1`）：`fast` ~5.7 ms，`strong` ~32–37 ms，对 `local_script` 胜率同样 ≥ 94.5%。

## 5. AI 助手完成接入后的自检清单

在 `guandan-trainer` 根目录依次执行（Windows PowerShell 需用 `;` 分隔命令，并设置 `$env:PYTHONUTF8 = "1"`）：

```bash
# 1) 确认 C++ v4 后端正常加载（Windows 应输出 "C++ search 4 752"）
python -c "import sys; sys.path.insert(0, 'guandan_master_bot'); import guandan_master_bot as b; print(b.backend_name(), b.NATIVE_LIB.gd_version() if b.NATIVE_LIB else 0, len(b.TRAINED_WEIGHTS))"

# 2) 独立单元测试（无需仓库）
python -m unittest guandan_master_bot/test_guandan_master_bot.py -v

# 3) 完整测试（全 13 级 1,300 手规则一致性 + 500 残局必胜证书 fuzz，应为 18/18 OK）
GUANDAN_TRAINER_REPO=. python -m unittest guandan_master_bot/test_guandan_master_bot.py -v

# 4) 纯 Python 兜底自检（应为 Ran 18 tests ... OK (skipped=6)）
GUANDAN_PURE=1 GUANDAN_TRAINER_REPO=. python -m unittest guandan_master_bot/test_guandan_master_bot.py -v

# 5) 16 局快速冒烟评测（确认 0 非法 / 0 异常 / 0 未完成）
python guandan_master_bot/guandan_master_bot.py bench \
  --repo . --seeds 2 --rotations 4 --orientations 2 \
  --matchups local_script --strength strong
```

若使用模式 4 改动了 `guandan-trainer` 源码或配置，还需额外运行原项目测试 `pytest --disable-warnings -q`。

## 6. 给用户的参考指令（可直接复制给你的 AI 助手）

> 请先阅读 `guandan_master_bot/AI_USAGE_GUIDE.md`，然后帮我以【模式 1 先跑 16 局冒烟评测 / 模式 2 `--full-match` 自动打一整场 2→A / 模式 3 serve-llm 挂到 RightBot / 模式 4 方案 A 零代码替换 `backend/` 默认策略为 v4】的方式接入到当前 `guandan-trainer` 项目，并按指南第 5 节跑完自检汇报结果。
