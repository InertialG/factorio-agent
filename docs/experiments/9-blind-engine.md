# 9-blind-engine：盲测配方 `engine-unit` 0.5/s（plan-phase9 任务 D，第一个配方）

执行者：claude-opus-5.5（子会话），2026-11-05。分支 `phase9/blind-engine`，基于 `phase9/seed-engine-unit`（`36cd1c4`，见缺陷 E1）。
做到一半主会话把盲测配方改成 `advanced-circuit`（理由：engine-unit 不在种子里、D 不许改代码）。收到改令时 engine 的链与站点都已经
规划完、站点实测正在跑，所以把它做完并记录在这里；advanced-circuit 的盲测在 `phase9/blind-advanced-circuit`，记录
`docs/experiments/9-blind-advanced-circuit.md`，缺陷清单的第 1 条就是 E1。

## 1. 事实与判断（动手前）

事实文件：`docs/experiments/9-blind-engine/engine-unit-0.5.json`（AM1，默认）与 `engine-unit-0.5-am2.json`
（`--params '{"machine":"assembling-machine-2"}'`），各 16 个类型、0 个排除、无吞吐问题；`fgen ask chain` 各 25 s（带静态否定）。

- 带输入由事实决定：铁板 2/s、钢板 0.5/s（钢板只有熔炉能做，所以是带输入），齿轮与管道在周期里做（`lanes=iron-gear-wheel+pipe`）。
  **`belt_inputs` 不写**。
- lane 型的爪臂下界是 2（够距 1 在 16×32 内被静态否定），直插型是 1。三级都没被否定。
- AM1 下机器最少的是 `1:1:10 x1`（12 台）；AM2 下是 `1:1:7 x1`（9 台、0.525/s）。

限制成员（每条一句理由，见 `config/variants/engine-chain.json` 的 `note`）：

| 成员 | 限制 | 理由 | 事后 |
| --- | --- | --- | --- |
| `am1-split2-reach` | `1:1:5 x2 reach` | 每周期 7 台，与已解过的绿瓶周期同量级；reach 首解快 | 对：2.6 s 首解，AM1 的最好行 |
| `am1-single-reach` | `1:1:10 x1 reach` | 机器最少；风险成员 | 时间盒无解（14.6 s），与"12 台单周期难解"的旧经验一致 |
| `am1-direct5-reach` | `1:1:2 x5 direct reach` | 模型最小的保底 | **错**：时间盒无解（17.7 s） |
| `am2-single-reach` | AM2 `1:1:7 x1 reach` | 9 台单周期，与绿瓶 0.5 同规模 | 对：2.4 s 首解，表的第 1 名 |
| `am2-direct2-reach` | AM2 `1:1:4 x2 direct reach` | 直插保底 | **错**：时间盒无解（17.8 s） |
| `am1-open-fewest` / `am2-open-fewest` | 放开：全类型 × 三级，`type_rank: fewest` | 对照 | 与对应的限制成员同解（同 sha），墙钟 59.4 s / 29.6 s |

排除了什么：富余 > 0 的类型（如 `1:2:11 x1`、`1:1:6 x2`）不单独开，由放开成员覆盖；`no-underground` / `full` 级不单独开
（放开成员覆盖）。错排除：0（放开成员没有给出比限制成员更好的解）。两个"直插保底"是错的判断：直插型三段在 reach 级的盒里都无解。

## 2. 链：`compare/engine-chain`（7 成员，172 s 墙钟，`--procs 1`，`FGEN_PORTFOLIO_CORES=8`）

| rank (fewest) | 成员 | 首解 s | 周期 | 单元面积 | 台 | 成本 | 预测 / 实测 | sha |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **1** | am2-single-reach | 2.4 | 27×8 ×1 | 216 | 9 | 426.5 | 0.525 / **0.5** | `a0e7cab061a00ec3` |
| 2 | am2-open-fewest | 2.8 | 同上 | 216 | 9 | 426.5 | 0.525 / 0.5 | `a0e7cab061a00ec3` |
| 3 | am1-split2-reach | 2.6 | 21×8 ×2 | 336 | 14 | 310 | 0.5 / 0.5 | `b258c0918ea73fa3` |
| 4 | am1-open-fewest | 3.5 | 同上 | 336 | 14 | 310 | 0.5 / — | `b258c0918ea73fa3` |

决赛实测 `--resume --measure 3`（平地测试图）：三行都 0.5/s。AM2 预测 0.525 而实测 0.5，见观察 O2。

**选择**：`am2-single-reach`（`a0e7cab061a00ec3`），`--choose` 写回 `config/variants/engine-chain.json`。按 `cheap` 看 AM1 的
`1:1:5 x2` 更便宜（310 对 426.5）——机器种类是任务层的选择，这里按 `fewest`（机器数、面积）取。

## 3. 站点：`compare/engine-site`（4 成员，131 s 墙钟 + 实测）

问题文件：`fgen ask site --product engine-unit --rate 0.5 --snapshot-out config/terrain/engine-r300.json.gz --out
docs/experiments/9-blind-engine/site-engine-unit-0.5.json`（1 分 44 秒，起了一次矿图服务器）。**问题文件的需求是错的**（缺陷 E2）：
写的是铜 0.5/s、铁 1.0/s（红瓶 0.5/s 的需求），按配方算（`decide.ore_demand`）应是铁 4.5/s、无铜。答案按改正后的需求写。

答案文件 `config/decisions/opus-engine.json`：铁选 `iron-ore@(101,192)`（220 万储量、674 格、边缘无混矿、周围无水无不可建格；
发动机站只要铁，"离铜矿近"不值钱），权重不改。

变体 `config/variants/engine-site.json`：答案 {默认, opus-engine} × 链 {am2-single-reach, am1-split2-reach}，`resources: ["iron-ore"]`。
站点家族认得这条配方树：钢板由冶炼列（熔炉的 `steel-plate` 配方）供、铁板一个冶炼列经分离器分给链与钢列，共 9 个单元、12 条路由、
23 台熔炉、9 台钻机，煤是夹具。

| rank (compact) | 成员 | 面积 | 台 | 实测 | sha |
| --- | --- | --- | --- | --- | --- |
| **1** | chains=am2-single-reach;decisions=opus-engine | 1560 | 32 | **0.525/s**（真实地图流程，`same` 单元） | `8230825615c5e0c5` |
| 2 | chains=am2-single-reach;decisions=default | 4020 | 32 | — | `718c6bdf34c8f440` |
| 3 | chains=am1-split2-reach;decisions=opus-engine | 4050 | 37 | — | `4e4aaf6b9fbb599c` |
| 4 | chains=am1-split2-reach;decisions=default | 5025 | 37 | — | `a0f2db520be9f89f` |

**选择**：`chains=am2-single-reach;decisions=opus-engine`（`8230825615c5e0c5`），`--choose` 写回 `config/variants/engine-site.json`。

## 4. 验收

| 项 | 结果 |
| --- | --- |
| 链级实测 ≥ 0.5/s | 0.5/s（`a0e7cab061a00ec3`，engine-chain 第 1 行） |
| 站点级规划并实测 | 规划 4/4 成员 ok；第 1 名真实地图实测 0.525/s（`8230825615c5e0c5`） |
| 每条选择指向表的行 | 两张表的 `chosen` 各一条（变体名 + `blueprint_sha`） |
| 规则 | 没写坐标、没改生成器 / 求解器；种子补原型在另一分支（E1） |

## 5. 缺陷清单

| # | 缺陷 | 复现 | 影响 / 怎么过去的 |
| --- | --- | --- | --- |
| E1 | **候选配方不在种子里**，D 流程无法开始 | `uv run --extra solver fgen ask chain --recipe engine-unit --rate 0.5 --out q.json` → `error: unknown recipe 'engine-unit'`（`a13287c` 上） | 按 CLAUDE.md 在 `scripts/extract_seed.py` 的 `ADD` 表加 `engine-unit` 并从 2.1.23 dump 重新生成，单独分支 `phase9/seed-engine-unit`（`36cd1c4`，非 headless 460 过）。这是代码 / 数据改动，本任务分支只能基于它 |
| E2 | **`fgen ask site` 的需求只对红 / 绿瓶对**：`cmd_ask` 按产品名选规划器（不是绿瓶就用 `red_science_plan`），矿区写死 `("iron-ore", "copper-ore")`，于是 engine 的问题文件给了红瓶 0.5/s 的需求（铜 0.5、铁 1.0），`mining_at_demand` 也按错的需求算，还白解了一条红瓶链（约 8 分钟 CPU） | `uv run --extra solver fgen ask site --product engine-unit --rate 0.5 --out q.json` → `copper-ore x2, iron-ore x4`，`patches.iron-ore.demand = 1.0`；对照 `uv run python -c "from fgen.data.loader import load_seed; from fgen.site import decide; print(decide.ore_demand(load_seed(),'engine-unit',0.5,('iron-ore','copper-ore')))"` → `{'iron-ore': 4.5}` | 答案按改正后的需求人工判断；修法是 `cmd_ask` 改用 `station_plan`（站点家族已经通用）并按 `ore_demand` 选资源 |
| E3 | `fgen ask site` 不收链参数（没有 `--chains` / `--params`），出题时的规划用默认链（AM1、全调色板），与随后站点变体用的链不同 | 同上，`fgen ask --help` | 需求按配方线性，所以本题无害；一旦链的富余影响契约就不对 |
| E4 | `fgen ask chain` 只对一种机器出事实；机器是任务层选择但 `selection` 里没有它，要换机器只能 `--params` 再问一遍 | `fgen ask chain --recipe engine-unit --rate 0.5 --params '{"machine":"assembling-machine-2"}' --out q2.json` | 两份事实文件、两组成员；可以接受，但应在问题文件里列出可用机器 |
| E5 | `--choose` 在站点表写回的 `chosen.key` 含 `Infinity`（非标准 JSON；站点行没有成本项），`compare/*-site.jsonl` 的 `key` 也是 | `uv run fgen compare config/variants/engine-site.json --choose 'chains=am2-single-reach;decisions=opus-engine' ...` 后看 `chosen.key`；`compare/green-site.jsonl` 早已如此 | Python 与 jq 都读得了，严格解析器会拒 |

观察（不算缺陷）：

- O1：两个"直插保底"（AM1 `1:1:2 x5`、AM2 `1:1:4 x2`）在 reach 级盒里无解，而事实说它们爪臂下界 1、三级都不被否定——事实是下界，不说难度；
  错的限制照记（E2 的"每条理由事后对不对"）。
- O2：AM2 链预测 0.525、平地实测 0.5；站点里同一条链实测 0.525。推测是平地测试图按契约的 `requires`（铁 2/s、钢 0.5/s）供料、产率被输入封顶（未核对），
  不是链的问题。
- O3：放开成员与限制成员同解，放开成员的墙钟是限制成员的 1.8–3.7 倍（29.6 / 16.8，59.4 / 15.9）。

## 6. 墙钟

开始 18:47，站点实测与选择完成 19:37（约 50 分钟），其中：种子分支的全量测试 8 分 47 秒；`ask chain` 2 × 25 s；链表 172 s + 实测；
`ask site` 104 s；站点表 131 s + 实测约 10 分钟。

凭记忆写下的游戏数值：无（机器速度、配方、矿耗都来自种子与命令输出），`docs/VERIFY.md` 未加条目。

> 合并时（主会话，2026-11-05）：`config/terrain/engine-r300.json.gz` 与 `ore-map-r300.json.gz` 逐字节相同（A9），已删除，变体文件改指 `ore-map-r300.json.gz`；已生成的站点表里 `inputs.terrain` 仍记旧路径，下次重跑会显示为输入变化。
