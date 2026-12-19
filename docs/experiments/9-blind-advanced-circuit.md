# 9-blind-advanced-circuit：盲测配方 `advanced-circuit` 0.5/s（plan-phase9 任务 D）

执行者：claude-opus-5.5（子会话），2026-11-05。分支 `phase9/blind-advanced-circuit`，基于主线 `a13287c`（不含任何代码改动）。

盲测配方原定 `engine-unit`；它不在种子里（缺陷 A1）。主会话随后改令换成 `advanced-circuit`。改令到达前 engine 已在另一分支
（`phase9/seed-engine-unit` 补种子 → `phase9/blind-engine`）走完链与站点并实测，记录在那条分支的 `docs/experiments/9-blind-engine.md`，
结论摘在 §6。

## 1. 事实与判断（动手前）

事实文件（都是 `--no-static`，见缺陷 A5）：

- `docs/experiments/9-blind-advanced-circuit/advanced-circuit-0.5.json`（主会话生成，AM1）：16 个类型，0 个排除，无吞吐问题。
  带输入铜板 2.5/s、铁板 1/s、塑料 1/s；电路板与铜线在周期里做（道上型或直插型）。铜线 5/s 是最大的中间物流。
- `advanced-circuit-0.5-am2.json`（`--params '{"machine":"assembling-machine-2"}'`）：机器最少的是 `1:2:4 x1`（7 台，直插与道上两种）。
- `advanced-circuit-0.5-ecbelt.json`（`--params '{"belt_inputs":["electronic-circuit"]}'`）：电路板上带时 `1:6 x1 lanes=copper-cable` 7 台。

**`belt_inputs` 默认不写**：事实说三种带输入都是原料（板）或夹具（塑料），电路板与铜线能在周期里做；电路板上带的事实只开一个参考成员，
因为它的单元不含电路板的机器，在链表里不可比（要到站点层比）。

| 成员 | 限制 | 理由 | 事后 |
| --- | --- | --- | --- |
| `am1-single-lanes-reach` | `1:3:6 x1 reach` | AM1 机器最少（10 台）；担心 3 种带输入 + 2 种道上中间物 = 5 道 | 理由的担心**错**：9.2 s 首解（用了 4 条带） |
| `am1-split2-lanes-reach` | `1:2:3 x2 lanes=… reach` | 每周期 6 台、首解应快 | 部分错：有解但首解 18.0 s，比单周期慢；12 台 / 576 格 |
| `am1-split2-direct-reach` | `1:2:3 x2 direct reach` | 铜线直插不占道 | **错**：时间盒无解（22.3 s） |
| `am2-single-direct-reach` | AM2 `1:2:4 x1 direct reach` | 7 台、铜线直插 | **错**：时间盒无解（22.7 s） |
| `am2-single-lanes-reach` | AM2 `1:2:4 x1 lanes=… reach` | 7 台单周期 | 对：3.1 s 首解，自足成员里最好 |
| `ecbelt-am1-single-reach` | 电路板上带，`1:6 x1 reach` | 参考：拆开后周期是否好解 | 2.4 s 首解，7 台 / 168 格（不含电路板机器） |
| `am1-open-fewest` / `am2-open-fewest` | 放开：全类型 × 三级 | 对照 | 分别与 `am1-single-lanes` / `am2-single-lanes` 同解；墙钟 37.8 s / 69.0 s |

排除了什么：富余 > 0 的类型、`no-underground` / `full` 级不单独开（放开成员覆盖）。错排除 0（放开成员没有更好的解）。
直插型在 reach 级三段配方上全部时间盒无解——engine 上也一样（4 个直插成员 4 个无解），这条"直插 = 模型小 = 保底"的直觉两次都错。

## 2. 链：`compare/advanced-circuit-chain`（8 成员，255 s 墙钟，`--procs 1`，`FGEN_PORTFOLIO_CORES=8`）

| rank (fewest) | 成员 | 首解 s | 周期 | 单元面积 | 台 | 成本 | 实测（平地） | sha |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | ecbelt-am1-single-reach（不可比） | 2.4 | 21×8 ×1 | 168 | 7 | 327.5 | 0.55 | `e954d4f4be3ae34d` |
| **2** | am2-single-lanes-reach | 3.1 | 21×9 ×1 | 189 | 7 | 388 | **0.5** | `e7d00bdc162e607b` |
| 3 | am2-open-fewest | 5.0 | 同上 | 189 | 7 | 388 | 0.5 | `e7d00bdc162e607b` |
| 4 | am1-single-lanes-reach | 9.2 | 32×9 ×1 | 288 | 10 | 509 | 0.5 | `4df9a700a4f3e732` |
| 5 | am1-open-fewest | 3.6 | 同上 | 288 | 10 | 509 | — | `4df9a700a4f3e732` |
| 6 | am1-split2-lanes-reach | 18.0 | 32×9 ×2 | 576 | 12 | 389.5 | — | `ab47e60afdb2a30a` |

决赛 `--resume --measure 4`：四行都 ≥ 0.5/s。

**选择**：`am2-single-lanes-reach`（`e7d00bdc162e607b`，表的第 2 名），`--choose` 写回 `config/variants/advanced-circuit-chain.json`。
不取第 1 名的理由：它要站点另供电路板 1/s，单元键没把那部分机器算进去（缺陷 A6）；站点层把两者并排比过（§3），自足的那条更小。

## 3. 站点：`compare/advanced-circuit-site`（4 成员，184 s 墙钟 + 实测）

问题文件 `fgen ask site --product advanced-circuit --rate 0.5 --snapshot-out config/terrain/advanced-circuit-r300.json.gz --out
docs/experiments/9-blind-advanced-circuit/site-advanced-circuit-0.5.json`（1 分 43 秒）。**需求又是红瓶的**（铜 0.5、铁 1.0；按配方应是
铜 2.5、铁 1.0，缺陷 A2）。快照与已有的 `ore-map-r300.json.gz` 解压后逐字节相同（同一张图）。

答案文件 `config/decisions/opus-advanced-circuit.json`：两种矿都取最近、彼此相距 36 格的那对（铜按 2.5/s 约 41 小时，铁按 1/s 约 43 小时），
`resource` 权重 4（铁矿边缘混矿、铜矿旁有水）。

站点家族认得电路板与铜线（直插链），铜板、铁板（冶炼列）；**塑料不认**：`supplier_family` 只看冶炼列的熔炉与直插链的组装机，化工厂的
`plastic-bar` 配方两边都不能做，于是塑料成了夹具（无限箱），站点规划、路由、实测都"成功"，但不是一个完整的站点（缺陷 A3）。

| rank (compact) | 成员 | 面积 | 台 | 实测（真实地图） | sha |
| --- | --- | --- | --- | --- | --- |
| **1** | chains=am2-single-lanes-reach;decisions=default | 2738 | 19 | **0.5/s**（`same` 单元） | `755c8e714da1e28b` |
| 2 | chains=am2-single-lanes-reach;decisions=opus-advanced-circuit | 2738 | 19 | — | `755c8e714da1e28b`（同一个站点） |
| 3 | chains=ecbelt-am1-single-reach;decisions=default | 2812 | 22 | — | `9bb2618ef48ac0ca` |
| 4 | chains=ecbelt-am1-single-reach;decisions=opus-advanced-circuit | 2812 | 22 | — | `9bb2618ef48ac0ca` |

站点层的结论：电路板上带的那条（链表第 1）在站点里要多一条电路板链，22 台 / 2812 格，比自足的 19 台 / 2738 格差——链表的 `fewest`
排序在这里给了错误的第 1，站点表纠正了它。`resource` 权重 4 没有改变任何放置（同 sha）。

**选择**：`chains=am2-single-lanes-reach;decisions=default`（`755c8e714da1e28b`），`--choose` 写回 `config/variants/advanced-circuit-site.json`。

## 4. 验收

| 项 | 结果 |
| --- | --- |
| 链级实测 ≥ 0.5/s | 0.5/s（`e7d00bdc162e607b`） |
| 站点级规划并实测 | 4/4 成员规划 ok；第 1 名真实地图实测 0.5/s（`755c8e714da1e28b`）——**塑料来自夹具**，所以只算"部分站点" |
| 每条选择指向表的行 | 两张表的 `chosen` 各一条（变体名 + `blueprint_sha`） |
| 规则 | 没写坐标、没改代码；本分支只有文档、变体、答案、`compare/`、`blueprints/`、`config/terrain/` 快照 |

## 5. 缺陷清单（主要产物）

| # | 缺陷 | 复现 | 影响 / 怎么过去的 |
| --- | --- | --- | --- |
| A1 | **候选配方不在种子里，D 流程无法开始**（任务书 §6 的候选 `engine-unit`、`military-science-pack` 都没有；`advanced-circuit` 因 4c 的成本推导才在） | `uv run --extra solver fgen ask chain --recipe engine-unit --rate 0.5 --out q.json` → `error: unknown recipe 'engine-unit'` | 补原型要改 `scripts/extract_seed.py` 的 `ADD` 表并重新生成种子（代码 / 数据），D 不许。已在 `phase9/seed-engine-unit`（`36cd1c4`）另开分支补上（非 headless 460 过），engine 盲测在它上面走完（`phase9/blind-engine`）；本分支不含它 |
| A2 | **`fgen ask site` 只对红 / 绿瓶给对需求**：`cmd_ask` 按产品名选规划器（不是绿瓶就 `red_science_plan`）、矿区写死 iron + copper；别的产品的问题文件给的是红瓶同产率的需求，`mining_at_demand` 也按它算，还白解一条红瓶链（约 8 分钟 CPU） | `uv run --extra solver fgen ask site --product advanced-circuit --rate 0.5 --out q.json` → `copper-ore.demand = 0.5`；对照 `uv run python -c "from fgen.data.loader import load_seed; from fgen.site import decide; print(decide.ore_demand(load_seed(),'advanced-circuit',0.5,('iron-ore','copper-ore')))"` → 铜 2.5、铁 1.0。engine-unit 同（问题文件铜 0.5 / 铁 1.0，应为铁 4.5、无铜） | 静默错误，最危险的一条：回答者若信问题文件就按 1/5 的铜需求判断矿区。本次按 `ore_demand` 改正后人工判断。修法：`cmd_ask` 用通用的 `station_plan`（站点家族已经用它），资源按 `ore_demand` 的键 |
| A3 | **站点家族不认化工厂产品**：`supplier_family` 只试熔炉与组装机，`plastic-bar` 落到夹具（无限箱）；规划、路由、实测都报成功，表里看不出站点不完整。`ore_demand` 同样不计塑料的煤与石油 | `uv run --extra solver fgen compare config/variants/advanced-circuit-site.json --procs 1`，看 `compare/advanced-circuit-site.jsonl` 的 `site.ports` 里 `science.plastic-bar`（`role: input`，无生产单元）与 3 个 `infinity-container` | 站点级实测 0.5/s 只代表"塑料无限供给下"。需要：油链单元（`fgen sweep fluid` 有塑料的直插链，但站点没有流体源 / 油井的家族）或者至少在行里标出"夹具供的非原料" |
| A4 | `fgen ask site` 不收链参数（无 `--chains` / `--params`），出题规划用默认链 | `uv run fgen ask --help` | 本次需求按配方线性、无害；但出题时会为默认链白解一次 |
| A5 | `fgen ask chain` 带静态否定时在绿瓶上 30 分钟未结束（主会话报告）；本次 advanced-circuit 的事实只能用 `--no-static`，所以 `reach` 下界与级别否定全是空的 | `uv run --extra solver fgen ask chain --recipe logistic-science-pack --rate 0.5 --params '{"belt_inputs":["electronic-circuit"]}' --out q.json`（主会话，未在本任务里重跑） | 对比：engine-unit 带静态 25 s；E1 记录绿瓶 93 s——同一命令量级差 20 倍以上，值得查是不是并发负载下的退化 |
| A6 | 链表的单元键不计外供中间物：`belt_inputs` 不同的成员在同一张表里按 `fewest` 比，`ecbelt` 成员（电路板上带）因为少算了电路板机器排第 1 | `compare/advanced-circuit-chain.md` 的第 1 行 | 本次靠读表的人排除、到站点层并排比纠正（站点表里它 22 台对 19 台）。可选修法：表里标出"外供的非原料输入"，或排序时提示不可比 |
| A7 | `fgen ask chain` 只对一种机器出事实，`selection` 里没有机器这一维 | `--params '{"machine":"assembling-machine-2"}'` 再问一次 | 两份事实文件、两组成员，可接受 |
| A8 | 站点表的 `key` 与 `--choose` 写回的 `chosen.key` 含 `Infinity`（非标准 JSON；站点行无成本项）；`compare/green-site.jsonl` 早已如此 | 看 `config/variants/advanced-circuit-site.json` 的 `chosen.key` | Python / jq 能读，严格解析器会拒 |
| A9 | `--snapshot-out` 每次都写一份新快照，即使与已有快照逐字节相同（同一张矿图种子） | `zcat config/terrain/advanced-circuit-r300.json.gz \| md5sum` 与 `ore-map-r300.json.gz` 相同 | 仓库里多一份 83 KB 的重复文件；可以直接指向 `ore-map-r300.json.gz` |

观察（不算缺陷）：

- O1：直插型三段配方在 reach 级盒里 4/4 无解（两个配方各两个），事实里爪臂下界 1、三级不被否定——事实是下界，不说难度。
- O2：放开成员与最好的限制成员同解，墙钟 1.1–3.5 倍（37.8 / 33.2；69.0 / 19.9）。
- O3：答案文件的 `resource` 权重 4 在这张图上不改放置（同 sha），说明这一对矿的站点放置不被压矿代价约束。

## 6. engine-unit 的结果（`phase9/blind-engine`，摘要）

链 `compare/engine-chain`：选 `am2-single-reach`（`a0e7cab061a00ec3`，AM2 `1:1:7 x1`，9 台 / 216 格），平地实测 0.5/s。
站点 `compare/engine-site`：钢板由冶炼列的第二道配方供、铁板经分离器分给链与钢列，站点家族全部认得；选
`chains=am2-single-reach;decisions=opus-engine`（`8230825615c5e0c5`，1560 格），真实地图实测 0.525/s。缺陷与本表 A1、A2、A4、A7、A8 相同。

## 7. 墙钟

整个任务 18:47–20:10（约 83 分钟）：engine 50 分钟（含种子分支全量测试 8 分 47 秒）；advanced-circuit 约 32 分钟：链表 255 s +
实测约 5 分钟，`ask site` 103 s，站点表 184 s + 实测约 9 分钟。

凭记忆写下的游戏数值：无（速度、配方、矿耗来自种子与命令输出），`docs/VERIFY.md` 未加条目。

> 合并时（主会话，2026-11-05）：`config/terrain/advanced-circuit-r300.json.gz` 与 `ore-map-r300.json.gz` 逐字节相同（A9），已删除，变体文件改指 `ore-map-r300.json.gz`；已生成的站点表里 `inputs.terrain` 仍记旧路径，下次重跑会显示为输入变化。
