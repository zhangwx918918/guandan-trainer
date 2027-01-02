# 掼蛋本地陪练（Guandan Trainer）

一个可在本机运行的掼蛋训练器：前端 React + Vite，后端 Python FastAPI。默认使用本地策略 `local-script`，**不配置大模型 API key 也能直接开局**；也可以接入 OpenAI 兼容模型作为陪练或教练。

![掼蛋牌桌](docs/screenshots/screenshot-table-20261230.png)

## ✨ 功能

- **本地策略**：默认 `local-script` 以 CodexBot（`backend/codex_bot.py` + `backend/search.dll`）为底座（v4，`strong` 档）；旧 v3 Master / v1.5 保留为回退与基准对照（`GUANDAN_LOCAL_ENGINE=v3|v15`）。v4 `fast` 400 局：对 `legacy_no_hand_opt` 100%、对 `random` 100%，约 0.31 ms/步；v4 `strong` 对 Master `strong` 200 副（400 局）胜率 **57.5%**（95% 区间 53.46–61.54%）。
- **记牌/算牌**：`backend/local_memory.py` 从历史出牌和自己手牌推算对手未见牌；默认策略会接收历史。
- **自对弈调参**：`benchmarks/selfplay_learn.py` 用固定牌局比较候选配置并记录经验；默认只输出，不自动覆盖 `tactics_data.json`。
- **CodexBot 自对弈进化**：`backend/evolve.py`（配套 `backend/selfplay.py`、`backend/arena.py`）对 50 个 CodexBot 权重做自对弈训练、联赛筛选和独立种子验证；只有验证胜率 95% 区间下限 > 50% 且场均净分为正，才写 `backend/codex_runs/champion.json`；`backend/local_strategy_v4.py` 自动加载该 champion，未通过则保留内置 `TRAINED`。运行：`python backend/evolve.py --repo .`。
- **自对弈进化闭环**：`benchmarks/selfplay_evolve.py` 读取 `backend/local_policy_params.json`，生成战术/搜索参数变异，候选与当前冠军对弈，独立种子验证通过才写回；失败自动保留原参数。参数最终由 `backend/local_strategy_v3.py` 应用到 `strong` 档。
- **教学面板**：右侧实时教学区，支持独立收起/展开、独立缩放，拖动中间分隔条调整宽度；默认在 ≥600px 宽度展开，记牌推算把“红配”和“级牌 X”分开统计，并实时显示三家剩牌、牌力评分、教练推荐与教学日志。
- **实时教练**：轮到 User 时优先用 Polaris max（本地、带 `level_rank`）算推荐牌，再用模板生成简短理由；Polaris 不可用时回退 COACH 大模型，再回退启发式。COACH 模型仍用于赛后复盘。
- **历史复盘**：每局结束写入 `history/{ts}_{game_id}.json`（含 `initial_hands`、`history`、`level_rank`、`level_state`、`result`）和同名的 PBN 风格 `.pbn` 文件；开始页/复盘栏「📂 历史复盘」调用 `/api/replays` 列出已存盘牌局，点击即可用 `/api/replays/{game_id}` 调出逐手复盘，或点「⬇ PBN」下载；支持「⬆ 导入 PBN」上传 `.pbn`，解析后保存到 history/ 并直接进入复盘。
- **角色个性（可配置档案）**：`backend/personality_profiles.json` 配置主风格与能力维度（control 控场 / calculation 计算 / big_picture 大局观 / cooperation 配合）。右家“冲 + 控场”，左家“稳 + 计算”，对家“配合 + 大局观”；只修正合法出牌，不产生非法动作。
- **角色等级（跨引擎路由）**：模型设置里脚本机器人可选「初级 / 中级 / 高级」；初级 = CodexBot strong，中级 = Guandan Master v4 strong（默认），高级 = Polaris max。每个角色可分别选择并持久化；`level_rank` 会传入高级/中级引擎。
- **对家/左右家牌背**：三家的真实剩余张数用牌背显示，可点牌背标记“确定/可能有”的牌，方便记牌；对家牌背在窄窗口下仍保持在可视区。
- **手牌滑条**：手牌过宽时显示固定在底部的自定义横向滑条，支持拖动和 `◀ / ▶`，不依赖系统原生 overlay 滚动条。
- **继续存盘 / 重新开始**：开始页提供「▶ 继续存盘」和「🔄 重新开始」两个入口；进行中的牌局每步自动写入 `active_game.json`，退出、关页面或重启服务后都能恢复手牌、当前回合、级牌和进贡/还贡状态；一局结束后自动清除存盘。
- **手牌列式理牌**：发牌后自动按点数从大到小排列；每个点数一竖列，同点数牌纵向叠放（顺子/同花顺每列最多 5 张、炸弹每列最多 8 张）；选中的牌组可用「◀ 理到左边」「理到右边 ▶」固定到两侧，多个牌组并排成列；支持桌面端框选多张牌、再框选取消，以及选中单张后直接拖回调整位置。
- **理牌**：点选多张牌后，可「◀ 理到左边」或「理到右边 ▶」，把同花顺、炸弹等牌组整体放到手牌边上；原来的单张拖拽排序仍可用。
- **进贡体系（按当前级牌）**：下一局开局自动按上一局名次执行进贡/还贡/抗贡；单下末游进贡，内贡（一四游：头游+末游同队）也由末游（下游）向头游（上游）进贡，双下三游+末游各进贡；大牌给头游、小牌给二游，还贡 ≤10，进贡方两张大王可抗贡；进贡信息在牌桌中央展示进贡/还贡牌面；还贡弹窗顶部明确显示当前打几、红桃几是级牌。
- **晋级与动态级牌（2 → A）**：跨局保存双方等级；双上 +3、头游+三游 +2、头游+末游 +1；打 A 时头游且队友不是末游即过 A 结束整场。级牌随晋级动态变化：级牌点数高于 A、非级牌 2 最小，红桃级牌为逢人配，进贡/还贡也按当前级牌判定。
- **当前圈显示**：同一圈内每家打过的牌全部保留；某家 PASS 时追加一条「过」，不覆盖之前打出的牌；三家 PASS 后收牌清桌，下一手开始新一圈。
- **复盘与语音**：支持对局历史复盘、逐手回放、记牌/语音播报与音效。
- **模型可选**：本地策略、OpenAI 兼容接口（DeepSeek、通义、本地 llama.cpp 等）均可配置。

## 🚀 快速开始

### Windows（推荐）

双击项目根目录的 `start.bat`：

- 自动构建前端 `ui/dist`
- 启动后端 `http://127.0.0.1:8002`
- 打开浏览器进入牌桌

### 手动启动

要求：Python 3.10+、Node.js 18+。

```bash
# 后端依赖
python -m venv venv
# Windows: venv\Scripts\activate
# macOS/Linux: source venv/bin/activate
pip install -r requirements.txt

# 前端依赖与构建
cd ui
npm install
npm run build
cd ..

# 可选：配置模型（只用 local-script 可以不配）
cp .env.example .env

# 启动后端（同时托管 ui/dist）
python -m uvicorn main:app --host 127.0.0.1 --port 8002
```

打开 <http://127.0.0.1:8002>。

开发模式前端：

```bash
cd ui
npm run dev -- --port 3012
```

### Linux / macOS

```bash
./start_dev.sh
```

## ⚙️ 配置

- `.env` 从 `.env.example` 复制，已在 `.gitignore` 中，**不要提交**。
- 默认角色模型为 `local-script`；在界面「模型设置」里可以切换模型/填写 OpenAI 兼容端点。
- 相关环境变量与 Docker 部署说明见 `DEPLOY.md`、`docker-compose.yml`。

## 🧪 测试

```bash
# 后端（247 个用例）
pytest --disable-warnings -q

# 前端（159 个用例）
cd ui
npx vitest run
npm run build
```

## 📊 本地策略基准

```bash
python benchmarks/phase1_local_baseline.py \
  --seeds 50 --rotations 4 --orientations 2 \
  --out benchmarks/results/phase1_tuned_v15.json
```

当前 v1.5 结果（400 局/对手）：

| 对手 | 胜率 |
|---|---:|
| `legacy_no_hand_opt` | 81.75% |
| `random` | 91.25% |

默认 v4 CodexBot 结果：

| 对手 / 档位 | 局数 | 胜率 | 备注 |
|---|---:|---:|---|
| `legacy_no_hand_opt`（fast） | 400 | 100% | 约 0.31 ms/步 |
| `random`（fast） | 400 | 100% | 约 0.31 ms/步 |
| Master `strong`（strong） | 400 | 57.50% | 95% 区间 53.46–61.54%，场均净分 +56.75 |

详细报告见 `benchmarks/results/phase1_report.md`、`phase2_v2_report.md`、`master_bot_report.md`、`codexbot_report.md`。

## 🀄 完整规则对战（2 → A）

完整规则模式按正式流程打：双方从 2 开始，每手结束升级，下一手携带上一手结果进贡/还贡/抗贡，当前级牌决定逢人配和点数大小；某队过 A 才算赢一局。

```bash
python backend/arena_full.py \
  --repo . --vs gemini --gemini backend/guandan_master_bot.py \
  --strength strong --level strong --matches 10 --workers 5 \
  --out benchmarks/results/codexbot_vs_master_full_10.json
```

当前 10 局一轮结果（CodexBot strong vs Master strong）：

| 项目 | 结果 |
|---|---:|
| 完整对局 | 10 局 |
| 胜 / 负 | 5 / 5 |
| 胜率 | 50.00% |
| 平均每局手数 | 12.7 手 |
| 平均每局步数 | 1103.9 步 |

结果文件：`benchmarks/results/codexbot_vs_master_full_10.json`。

30 轮（每轮 10 局，共 300 局）结果：

| 项目 | 结果 |
|---|---:|
| 完整对局 | 300 局 |
| 胜 / 负 | 155 / 145 |
| 胜率 | 51.67% |
| 95% 区间（按种子） | 46.07–57.26% |
| 每轮平均胜局 | 5.17 / 10 |
| 每轮胜局范围 | 2–9 |
| 平均每局手数 | 12.76 手 |

结果文件：`benchmarks/results/codexbot_vs_master_full_300.json`。

### 组合队形 30 轮（每项 300 局）

| 队形 | 结果 |
|---|---|
| 混合成队：每队 CodexBot strong + Master strong | A 队 142/300（47.33%），B 队 158/300（52.67%） |
| 3 CodexBot strong + 1 Master strong | 2C 队 143/300（47.67%），C+M 队 157/300（52.33%）；95% 区间 42.31–53.02% |
| 1 CodexBot strong + 3 Master strong | C+M 队 143/300（47.67%），2M 队 157/300（52.33%）；95% 区间 42.08–53.25% |

结果文件：

- `benchmarks/results/codexbot_master_mixed_full_300.json`
- `benchmarks/results/codexbot_master_three_c_full_300.json`
- `benchmarks/results/codexbot_master_one_c_full_300.json`

### 跨引擎等级测试（完整规则）

| 对阵 | 结果 | 样本 |
|---|---:|---:|
| 初级 CodexBot strong vs 中级 Guandan Master v4 strong | CodexBot 1/100（1.00%），Master v4 99.00% | 100 局 |
| 中级 Guandan Master v4 strong vs 高级 Polaris max | Master v4 6/20（30.00%），Polaris 70.00%（95% 区间 54.00–86.00） | 20 局（10 对） |
| 初级 CodexBot strong vs 高级 Polaris max | CodexBot 0/20（0.00%），Polaris 100.00% | 20 局（10 对） |

结果文件：

- `benchmarks/results/newv4_vs_codex_strong_100.json`
- `benchmarks/results/polaris_max_vs_masterv4_strong_10pairs.stats.json`
- `benchmarks/results/polaris_max_vs_codex_strong_10pairs.stats.json`
- `benchmarks/results/polaris_max_vs_masterv4_max_20pairs.stats.json`
- `benchmarks/results/polaris_strong_vs_masterv4_strong_10pairs.stats.json`

## 🏗️ 项目结构

```text
guandan-trainer/
├─ main.py                  # FastAPI 入口与静态资源托管
├─ backend/
│  ├─ ai_client.py          # AI 调用与 local-script 本地兜底策略
│  ├─ local_strategy_v2.py  # 末局抽样搜索实验策略
│  ├─ game_engine.py        # 对局引擎（动态级牌、进贡、先手）
│  ├─ rules.py              # 掼蛋规则、动态级牌与牌型识别
│  ├─ tribute.py            # 进贡/还贡/抗贡
│  ├─ upgrade.py            # 2→A 晋级与当前级牌
│  ├─ card_counter.py       # 记牌推算（红配/级牌分开）
│  ├─ codex_bot.py          # CodexBot v4
│  ├─ local_strategy_v3.py  # Master v3 回退
│  ├─ local_strategy_v4.py  # CodexBot 默认策略
│  ├─ arena.py              # 单副快测对战
│  ├─ arena_full.py         # 完整规则 2→A 多手对战
│  ├─ selfplay.py           # CodexBot 自对弈训练
│  ├─ evolve.py             # 自对弈进化与验证
│  ├─ local_memory.py       # 记牌/未见牌
│  ├─ tactics.py            # 战术/手牌优化
│  ├─ coach.py              # 教练
│  └─ tactics_data.json     # 本地策略参数
├─ benchmarks/              # 本地策略基准与结果
├─ tests/                   # 后端测试
├─ ui/                      # React + Vite 前端
│  └─ src/
│     ├─ App.jsx            # 牌桌与教学面板
│     ├─ components/        # 牌桌、手牌、出牌气泡、理牌按钮等
│     └─ lib/               # 手牌排序、圈显示、播报等纯函数
├─ start.bat                # Windows 一键启动
├─ requirements.txt
└─ .env.example
```

## 🙏 来源与许可

本项目基于 [vincentlilee2/ai-guandan](https://github.com/vincentlilee2/ai-guandan) 的本地修改版，保留原项目版权声明与许可条款。

本项目采用原仓库的**自定义受限许可**（非标准 OSI 开源协议）：允许个人学习/娱乐/本地运行、fork、镜像、自行部署与修改；禁止商业用途、闭源分发及移除版权署名。完整条款见 [LICENSE](LICENSE)。

**附加限制：禁止与开源精神背道而驰的美国公司使用。**

**附加限制：使用本软件的存盘/复盘文件格式（JSON、PBN 及其字段、标签与结构）需获得版权人书面授权。**
