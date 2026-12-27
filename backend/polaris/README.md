# 北辰 Polaris · 掼蛋 Bot

北辰使用本机 CPU，每个座位独立决策。已配好 Windows x64 的原生库和训练权重，打牌时无需网络模型、GPU、训练数据或对手程序。规则基座为 [guandan-trainer，提交 464eda29](https://github.com/zhangwx918918/guandan-trainer/tree/464eda292c5d373caa0b0ec85dcc861b906d8b45)。

## 在这台电脑上用

| 入口 | 功能 |
|---|---|
| 双击 **Start.cmd** | 北辰接管右手和左手的本地脚本席位。你与原项目搭档一起对战北辰。 |
| 双击 **Partner.cmd** | 北辰担任搭档，左右两席仍由基座原有设置控制。 |
| 双击 **Duel.cmd** | 北辰两席对本机 Gemini 两席，双方使用 max 档。独立发 13 副，每副换边，结果保存在本目录的 results 下。26 局只够快速试跑。 |

前两个入口启动独立的本地服务。服务就绪后手动打开 [http://127.0.0.1:8016/](http://127.0.0.1:8016/)，将相应座位设置为本地脚本，开一局即可。在启动窗口按 Ctrl+C 结束。切换入口前先关闭上一次服务。若 8016 已由其他程序使用，可在命令行用下文的 `--port` 另选端口。

启动脚本会寻找本次工作区里已准备的基座和 Python 环境。只复制这个文件夹到别处时，请按下节指定基座。原项目和对手代码无需覆盖。牌桌仍使用基座自己的自动出完、强制过牌等处理。严格评测时双方直接从同一套合法列表选牌，跳过界面层对脚本的个性修正。

## 在其他电脑上接入

仅用 Python 的选牌接口时，装好 64 位 Python 3.10 或更新版即可。Windows 预编译库要求 x86-64-v3 指令集。其他平台或较早的 CPU 参见后文构建步骤。要打开牌桌，还需要独立的上游项目及其依赖。本机用 Python 3.12、Node 22 和 Zig 0.13 验证过。

从这个目录在 PowerShell 中运行下列命令。已有对应版本时，直接设置两个环境变量即可。示例把基座安装在与北辰并列的目录中。

```powershell
git clone https://github.com/zhangwx918918/guandan-trainer.git ..\guandan-trainer
git -C ..\guandan-trainer checkout --detach 464eda292c5d373caa0b0ec85dcc861b906d8b45
$env:GUANDAN_TRAINER = (Resolve-Path ..\guandan-trainer).Path
python -m venv "$env:GUANDAN_TRAINER\.venv"
$env:GUANDAN_PYTHON = "$env:GUANDAN_TRAINER\.venv\Scripts\python.exe"
& $env:GUANDAN_PYTHON -m pip install -r "$env:GUANDAN_TRAINER\requirements.txt"
npm.cmd --prefix "$env:GUANDAN_TRAINER\ui" ci
npm.cmd --prefix "$env:GUANDAN_TRAINER\ui" run build
& $env:GUANDAN_PYTHON serve.py --base "$env:GUANDAN_TRAINER" --roles RightBot LeftBot --strength max --port 8016
```

上游已开服务时，也可让北辰通过原有 HTTP 接口新开一局并代打 User 席位。一次只替你操作自己新建的本地牌局。以下命令从 2 打到一队过 A，删除最后的参数可只打一局。

```powershell
python play.py --url http://127.0.0.1:8002 --strength max --full-match
```

## 直接调用

把本目录放入 Python 导入路径。调用方提供当前座位所有物理牌 ID、合法动作和公开信息。返回值是传入列表中选项的原始整数 ID。下面的代码可放在上游 GuandanGame 的出牌循环中。

```python
from polaris import choose_move

def turn(game):
    seat = game.players[game.current_turn_index]
    legal = game.get_legal_moves_for_current_player()
    move_id = choose_move(
        role=seat,
        valid_moves=legal,
        last_move=game.last_move,
        remaining_counts={p: len(h) for p, h in game.hands.items()},
        hand_cards=[c.id for c in game.hands[seat]],
        history=game.history,
        finished_players=game.finished_players,
        level_rank=int(game.level_rank),
        strength="max",
    )
    return game.execute_move(seat, move_id, legal)
```

- `max` 在组合策略和搜索上增加余牌约束与最近两次决策回看，是启动脚本的默认档。`strong` 是 Python 默认档，使用相同的组合策略与搜索预算，省去回看和硬约束。`fast` 只走策略网络，适合快测。
- 务必传 `level_rank`。基座中 2 的枚举值为 15，3 至 A 为 3 至 14。也接受 2 表示打 2。仅凭跟牌选项有时不能唯一还原级牌。
- 保留原始牌序和 ID，如 H15-0、D3-1。合法选项必须包含 id、type、rank、card_ids。上一手应含 player、type、rank、card_ids，轮到首发时传 None。
- 历史包含 PLAY、PASS、ROUND_END。若剩余张数与已知牌无法对齐，将跳过需要完整余牌池的搜索。`play.py` 用公开事件编号拼接 HTTP 状态接口截断的记录。
- 将同样字段作为 JSON 从标准输入传给 `python one_move.py --details` 可获得动作、模拟次数和残局诊断。演示请求见 `example.json`。

## 验证和对战

以下示例在有上游依赖的 Python 环境中使用。Gemini 的原文件必须在同一目录中，包括 guandan_master_bot.py 和 guandan_engine.dll。可用 `GUANDAN_GEMINI` 改变 Duel.cmd 默认查找的目录。

```powershell
& $env:GUANDAN_PYTHON test_bot.py $env:GUANDAN_TRAINER --strength max
& $env:GUANDAN_PYTHON arena.py --base $env:GUANDAN_TRAINER --gem $env:GUANDAN_GEMINI --strength max --against max --pairs 130 --jobs 3 --out series.jsonl
& $env:GUANDAN_PYTHON match.py --base $env:GUANDAN_TRAINER --gem $env:GUANDAN_GEMINI --strength max --against max --pairs 10 --jobs 2 --out ladder.jsonl
```

输出文件名必须空闲。若在完整行之间中断，可按原参数添加 `--resume`，程序先核对版本指纹。独立牌局用系统随机源，每次重新发牌都会不同。用 `--deals 旧记录.jsonl` 或 .jsonl.gz 复用一组单局底牌。

只做规则和结算复核时，无需安装 Gemini，也无需加载北辰原生库。在有上游依赖的环境里，将路径换成随附验收包解压后的文件。

```powershell
& $env:GUANDAN_PYTHON arena.py --base $env:GUANDAN_TRAINER --verify --out ..\验收记录\max.jsonl.gz
& $env:GUANDAN_PYTHON arena.py --base $env:GUANDAN_TRAINER --verify --out ..\验收记录\strong.jsonl.gz
& $env:GUANDAN_PYTHON match.py --base $env:GUANDAN_TRAINER --verify --out ..\验收记录\ladder.jsonl.gz
python audit.py ..\验收记录\max.jsonl.gz ..\验收记录\strong.jsonl.gz ..\验收记录\ladder.jsonl.gz --output .\recount
```

重放逐手使用已记录的动作编号，检查合法性、名次、倍数、净分和换边。重新运行 AI 对战则应使用相同程序版本和牌副。不同编译器、硬件和浮点运算可能令个别决策改变。

## 编译和重训

构建原生库需要 C++17。示例命令为 `python build.py --compiler zig`，旧式 Windows x64 可增加 `--portable`。Linux 和 macOS 上可使用 `python build.py --compiler c++`。跨平台构建脚本随附，实测平台为 Windows x64。不要在服务运行时替换它已加载的 DLL。

如需重训，请先安装 NumPy，并把另附的训练用对局.zip 放到本文件夹上一级。重训会占用多个 CPU 核心和数 GB 临时空间，使用新的工作目录。默认跳过已经完成的阶段。

```powershell
python -m pip install numpy
python retrain.py --inputs ..\训练用对局.zip --scratch .\scratch --compiler zig --jobs 5 --smoke
python retrain.py --inputs ..\训练用对局.zip --scratch .\scratch --compiler zig --jobs 5
```

第一条训练命令只跑短样本，适合检查环境。正式训练结果另存到 scratch 下，原程序权重保持不变。`training.json` 记录每步参数、来源文件和参照指纹，`src/` 与 `lab/` 提供 C++ 与 Python 代码。对局采集使用了对手公开决策接口，训练还使用自对弈及替代出法模拟。运行包不含 Gemini 代码、DLL 或权重。

上游项目保留原作者的许可声明，见 [LICENSE.trainer](LICENSE.trainer)。请按原项目的个人非商业使用条件使用。
