# 实验 10D：多产品站点与分配（plan-phase10 任务 10D）

执行者：Fable 5.1（子代理），worktree `agent-a15fc9bd2b3f2a884`，分支 `phase10/multi`，起点 `b2c0743`（主线 `fgen`）。
开始 2026-11-06。规则：`docs/plan-phase10.md` §3（10D 判据）、§4（机器与并行约定）、§6 的 10D 任务书、6a 规则 1（动手前先写纸上方案与排除）。
主会话同机在跑串行验收实测：收到"机器空闲"的消息之前只读、写纸上方案、实现、跑非 headless 单元测试，不跑 `fgen compare`、不起服务器。

## 0. 调研核实（只读，离线）

| 任务书的说法 | 核实（种子 `vanilla-2.0.json`，2.1.23） |
| --- | --- |
| 化学包 24 s 出 2 个，配料 2 引擎 + 3 高级电路 + 1 硫 | 是（`crafting`）。0.5 包/s = 0.25 次/s → 引擎 0.5/s、高级电路 0.75/s、硫 0.25/s |
| "引擎要 `advanced-crafting`，默认组装机做不了" | **不对**：`assembling-machine-1` 的 `crafting_categories` = `crafting, advanced-crafting`，一级组装机能做引擎（9-blind-engine 的 AM1 行就是证据）；机器是链参数的选择，不是数据的限制 |
| "高级电路 0.75/s（塑料 0.75/s，石油气 7.5/s）" | **不对**：高级电路 6 s 吃 2 电路板 + **2 塑料** + 4 铜线 → 塑料 1.5/s；塑料配方 1 s 吃 20 气 + 1 煤出 **2** 块 → 0.75 次/s → 石油气 **15/s**、煤 0.75/s |
| 硫：石油气 3.75/s + 水 3.75/s | 是：硫 1 s 吃 30 水 + 30 气出 2 → 0.125 次/s |
| "石油气合计 11.25/s，两台炼油厂" | **18.75/s**（15 + 3.75），基础炼油一台 45 气 / 5 s = 9/s → **3 台**（27/s），原油 18.75 × 100/45 = 41.67/s（`decide.ore_demand` 同值） |
| 矿需求（`decide.ore_demand`，四种资源） | 铁 6.0、铜 3.75、煤 1.632（冶炼列燃料 + 塑料）、原油 41.67 /s；电厂按配方的下界 5.78 MW（`power_estimate`，AM1 口径） |
| 一条石炉冶炼列的上限 | 矿一道（`fuel_lane`）、成品一侧一道：黄带一道 7.5/s → 一列 ≤ 7.5/s（`smelting_row._plan` 的三条检查）。铁 6/s 一列够；1/s 档铁 12/s 要两列 |
| 快照 `config/terrain/ore-map-r600.json.gz` | 有油田、铁铜煤、水：原油候选 5 个（默认 `crude-oil@(336,429)` 6 口井）；铁 8、铜 5、煤 5 个候选。**油田离一切都远**：最近的铁 `iron-ore@(277,234)` 质心距油田 208 格，铜 `copper-ore@(127,370)` 211，煤 `coal@(232,170)` 281；出生点那组（铁 `(-66,35)`、铜 `(-2,61)`、煤 `(-35,28)`，互距 ≤ 60）离油田 550 格。油田旁 52 格有岸（`(303,468)`）。不需要新快照 |
| `pipeline_extent`（种子常数） | 320：一段管网外包长边 ≥ 320 不流（VERIFY §13）。原油 / 石油气 / 水不能跨 550 格，只有物品（塑料、硫、煤）能 |
| 海水泵抽什么液体 | 原型里 `fluid_box.filter` 为空：抽的是**地块**的 `fluid`。dump 里 `water`、`deepwater`、`water-green`、`deepwater-green`、`water-shallow`、`water-mud` 六种地块 `collision_mask` 都有 `water_tile`、`fluid` 都是 `water`；种子里没有地块原型 |
| 现有分配 | `station_plan`：一种物料多个消费者 → 一个供给者按 `MinRate` 之和定规模 + 串联 1→2 分离器；液体多消费者 → `Infeasible`（10B 留下的） |
| 路由对液体 | 每条液体链路一条管，从生产口外一格到消费口外一格；`search(goals=)`（10B）能把一条管接到已有管网旁任何一格；外来液体口不贴（`foreign_port_facing` 不看液体种类） |

## 1. 纸上方案（规则 1）

### 1.1 站点的单元（按供料规则从数据推出，不写名字）

```
油田(锚) -原油管-> 炼油厂链(3 台) -石油气管网-+-> 塑料链(化工厂) -塑料带-> 高级电路链 -带-> 化学包链 -> 汇
                                           +-> 硫链(化工厂)  -硫带---------------------^
海水泵(锚, 新) -水管-> 硫链                      引擎链 -带-> 化学包链
铁矿(锚)->铁列 -分离器-> 引擎链 / 高级电路链 / 钢列 -钢带-> 引擎链
铜矿(锚)->铜列 -> 高级电路链        煤矿(锚) -分离器链-> 电厂(锚, 优先侧) / 铁列 / 铜列 / 钢列 / 塑料链
```

化学包链的 `belt_inputs` 写引擎与高级电路（不写就会把它们当链内中间物，周期大到解不出）；硫是液体配方，本来就不是中间物。
链参数（机器、周期类型）是变体文件的判断，不是代码。

### 1.2 第 1 条：液体分流（一种液体多个消费者）

| 族 | 做法 | 取舍 |
| --- | --- | --- |
| **A. 路由器里并网（选）** | 同一个液体输出口可以有多条 `Link`；第一条照旧从生产口布管，其余每条从**消费口**外一格出发，用 `pipe.search(goals=)` 接到这张网已有直管旁的任一格（10B 油田内部汇流的同一做法：同液体的口互相贴着无妨，`own` = 该液体全部口）。管网的段长检查按整张网（网内全部管子的外包 + 各端单元的 `segment_extent` 之和，保守）；`MinRate` 检查按整张网：生产口固定产率 ≥ 网上全部消费者 `MinRate` 之和 | 物理上就是这样：管道没有方向、没有分流器件，并网就是分流。契约与段长都在网的层级上判，和游戏一致 |
| B. "液体分离器"单元 | 一个十字管单元：一进二出，链路仍是一对一 | 排除：这个单元只是几根管，"各侧份额"是虚构的（管网不按份额分）；段长检查要把它两侧的链路拼起来才对，一对一的检查看不到整张网，会放过超长的网；还多一个要放置的单元 |
| C. 每个消费者一台自己的炼油厂 | 不分流 | 排除：3 台炼油厂变成塑料 2 + 硫 1，原油也要分流——问题只是往上挪了一层 |

预测：液体口的多条链路按管网共享——生产口的产能按消费者的取量注水分配（`allocate`，与分离器同一函数；契约保证不欠供时就是各取所需），每个消费者口的"可得"= 口的产能减去网上其余消费者的取量；`predict` 里同一口多链路时口的值是各链路之和（以前只有一条，逐个不变）。`ports()` 同一端点只列一次。

放置：液体链路的估算照旧是曼哈顿距离，另加一条**无损过滤**：候选位置让某条液体链路两端的外包长边 + 两端 `segment_extent` ≥ `pipeline_extent` 时直接不要（路由必然失败，过滤不改其余候选的次序）。没有它，产物两头远的单元（塑料链：气在油田、煤在 550 格外）会按"两头距离之和相等"被放到中点，管子过长。

炼油厂台数：按需求定（`direct_chain` 按 18.75/s 取 3 台，一个口出气），不另做"k 份"。

### 1.3 第 2 条：水源

| 族 | 做法 | 取舍 |
| --- | --- | --- |
| **A. 海水泵独立锚定单元（选）** | 新家族 `anchor/water`（`gen/water.py`）：一台海水泵、一个液体输出口（产率 `pumping_speed × ticks_per_second`）；岸线锚定用 10C 的代码——把 `power.anchor` 里与电厂无关的部分抽成 `power.shore_anchor`（泵的规则区全是水、其余足迹可建不压矿、不碰已锚定单元与它们口前的格、口前的格可建），电厂与水泵都调它，不复制 | 水源离用水者近；与电厂解耦（电厂锚在离煤近的岸，硫链在油田旁，相距 280–550 格，超过管段上限） |
| B. 电厂给第二个水口 | 最后一台锅炉南水口外露成液体输出口 | 排除：电厂按煤矿选岸，水要走到硫链，本图上必然超过 320 格；把两件无关的事绑在一个单元里 |
| C. 水还是液体夹具 | — | 排除：任务要求只剩成品汇一个夹具 |

供料规则（`supplier_family`）：在资源规则之后、配方规则之前加一条——**地块能抽出的液体**（种子新增地块原型：`collision_mask` 有 `water_tile` 的地块的 `fluid`）且站点开了水源（`StationSpec.water = "pump"`，默认 `"fixture"` = 旧行为）→ `WATER`。地块原型加进 `extract_seed.py` 的 `ADD`（`tile`：上表六种）与 `loader.py` 字段表（`name`、`fluid`、`collision_mask.layers`），按 ADD 表重生成种子。

锚在哪：电厂锚在燃料矿区旁（10C 规则不变）；水泵锚在**用水者上游的锚定单元**的质心最近、放得下的岸格（硫链 ← 炼油厂 ← 油田 ⇒ 油田旁）。上游从站点的链路往回走得出（不写名字），算法写成 `site_sweep.water_near(...)`，`real_map_prepare` 用同一个函数（按配方树找用水配方其余原料背后的资源）把那片岸并进清障区。水泵和电厂都在 `station_plan` 最后锚定（电厂先，旧站点逐个不变），互不重叠（已锚定单元进 `blocked`）。

判定：硫链的水口、水泵的出口照常进 `ports`。力统计按液体计：消耗的水 = 硫链 + **电厂锅炉**，生产的水 = 水泵 + **电厂自己的泵**。所以 `judge` 的水那一组要加上电厂按预测负载推出的水（锅炉吃水 = 出汽 = 负载 × 蒸汽机每秒汽量 / 蒸汽机功率，从种子算）——锅炉与海水泵进不进液体统计**凭记忆**，登记 VERIFY，实测核对。

### 1.4 第 3 条：多产品共用冶炼

铁板三个消费者（引擎链、高级电路链、钢列——钢列是"行的输入来自另一行"，`supplier_family` 已认），煤五个（三条列的燃料口、塑料链、电厂）。

| 族 | 做法 | 取舍 |
| --- | --- | --- |
| **A. 站点流程里：精确装箱定列数（选）** | 一种冶炼产物的全部消费者（`MinRate` d_i）装进容量 C 的列（C = 冶炼列的上限，由 `smelting_row` 自己的检查逐台试出，不写数）：列数 k 从 ⌈Σd/C⌉ 起逐个试，枚举每个消费者归哪一列（n ≤ 8，kⁿ 很小），取 k 最小、其次最大负载最小、其次字典序最小的分法；每列按自己那一箱的和定规模，一列多个消费者照旧串 1→2 分离器。消费者不拆（一个口一条带）；单个消费者 > C → `Infeasible`（写明）。新列的矿与燃料口让上游的消费者计数加 k−1 | n、m 都很小，枚举是精确的；每个消费者恰好一个来源，契约逐个可检查（分离器每侧的固定产率 = 该消费者的需要）；k = 1 时与现行行为逐个相同（红 / 绿 / 塑料站的旧行不动） |
| B. n→m 分离器 / 平衡器 | k 列并成一条总线再均分给 m 个消费者 | 排除：平衡器按带均分，不按契约的不等份额；要么超供要么欠供，只能靠回压——"不欠供"无从检查；平衡器的几何（多级分离器 + 交叉）是新的路由词汇，而 A 已经覆盖所有消费者 ≤ 一列的情形 |
| C. 进求解器（CP-SAT 定分配） | 把分配写成整数规划 | 排除：求解器是周期排布的模型，分配是站点层的小组合题（本站 3 个消费者）；枚举精确、零依赖；不碰 10A 的驱动段 |

蓝瓶 0.5/s：铁 6 ≤ 7.5 → 一列（分法与现行相同）；1/s 档铁 12：{钢列 5}、{引擎 4 + 高级电路 3} 两列（纸上，不实测）。

**按契约不欠供**：路由器的 `MinRate` 检查只看分离器侧的"计划份额"。另加站点层的分配检查 `site_sweep.starved(site, gd)`：无科技力态下按 `flows` 的预测，每个有 `MinRate` 的链路消费口"可得" ≥ `MinRate`，否则 `ContractUnmet`。行里记 `allocation`（只在有共用供给者——分离器或一口多链路——的站点上写，旧的单一供给站点行不变）。

### 1.5 第 4 条：电力

整站 `power="steam"`，台数由 10C 的不动点定（含抽油机、炼油厂、化工厂）。`site_measure.green_science_rows` 切到 `power="steam"` + 资源加煤（与红瓶同），`sweep site` 的绿瓶行会换解（多了煤矿、电厂、煤分离器），由主会话重测——这是预期的变化。`station_plan` 的 `power` 默认仍是 `fixture`，红 / 绿 / 塑料三张站点表（`compare/*-site`）的旧行不变。

### 1.6 第 5 条：变体、表、问题 / 答案

- `fgen ask site --product chemical-science-pack --rate 0.5 --radius 600`（`flock`）出问题文件到 `docs/experiments/10-multi/`。
- 答案文件 `config/decisions/<name>-blue.json`：选矿是判断题——默认（出生点那组 + 550 格外的油田：三条长物品带）对"油田旁一组"（铁 `(277,234)`、铜 `(127,370)`、煤 `(232,170)`：互距 80–230，离油田约 210–280）。两者都进变体的 `decisions` 网格，按面积与路由实测比。
- `config/variants/blue-site.json`：`power: steam`、`water: pump`、资源四种；链参数（化学包链 `belt_inputs`、引擎链用 engine-chain 选中行 `am2-single-reach a0e7cab061a00ec3` 的类型、高级电路 0.75/s 的类型由 `fgen ask chain` 的事实定）。表 `compare/blue-site.*`，决赛 `--measure 1`。
- `SiteParams.water`（默认 `fixture`，进 `SITE_DEFAULTS`：旧表的参数键不变）。

### 1.7 风险

- 链求解：化学包链（3 种带输入、8 台 AM2 或 12 台 AM1）、高级电路 0.75/s 的周期规模；先用 `fgen ask chain` 的事实挑类型。
- 路由：约 20 个单元、几条 200–550 格的长带；放置窗口是链路端点的外包，长链路时候选很多（慢，但可算）。
- 预热：长带的填充时间（`fill_time`），实测窗口跟着变长。

### 1.8 不做

高级炼油 / 裂化 / 润滑油（基础炼油够蓝瓶）；平衡器；单个消费者超过一列的供给（两列合一条带）；岸线选择进判断题（10C 的待办，照旧）。

## 2. 迭代记录

### 迭代 1：实现（离线，等机器空闲期间）

- 种子：`ADD` 加六种水地块（`tile`），`loader.py` 字段表加 `tile: name, fluid, collision_mask.layers`，`GameData.tiles`；重生成只多了 `tile` 一节（120 原型）。
- `route/pipe.py`：同一液体口的后续链路 `merge` 进网；段长 = 整张网的外包 + 生产口与网上各消费口的 `segment_extent`；`MinRate` 对整张网之和。单链路的检查文本逐字不变。
- `site/place.py`：`fluid_too_long`（无损过滤）；`PlaceCosts.pipe`（液体链路每格权重，默认 1 = 旧放置）。
- `gen/water.py`（`anchor/water`）、`power.shore_anchor`（电厂的 `anchor` 改为调它，`test_power` 16 个不变）。
- `site_sweep`：`WATER`、`StationSpec.water`、`feed` / `rows`（`pack_rows` + `smelting_row.max_rate`）、水泵最后锚定（`water_near`：沿链路往上游找锚定单元）、`flows` 同口多链路的"可得"、`predict` 同口取和、`ports()` 一口一行、`allocation()` + `ContractUnmet`、`plant_fluids`（判定里电厂自己的水）、`pump_resources`（清障区）。
- `tests/test_multi.py`（16 个，手写地形 + 假链）：泵、岸线、并网与段长 / 契约、放置过滤与管道权重、装箱、两列铁、整站（假链）只剩汇一个夹具。

### 迭代 2：链（机器空闲后，`--procs 1`、`FGEN_PORTFOLIO_CORES=4`）

- `fgen ask chain --recipe chemical-science-pack --rate 0.5 --params '{"machine":"assembling-machine-2","belt_inputs":["engine-unit","advanced-circuit"]}'` 第一次报 "nothing to chain"：直插链对**没有中间物的物品配方**一律拒绝（只有液体配方允许一段链）。改：显式写了 `belt_inputs` 的一段链允许（`direct_chain.plans` 的守卫；不写 `belt_inputs` 时照旧拒绝，旧表不受影响）。事实：4 x2 / 2 x4 / 1 x8 / 3 x3，够距 1 静态否定。
- `compare/blue-chain`：`4x2-reach` 4.0 s 证明（12×8 ×2，192 格，8 台）`9fa297deda56d8af`，取它。
- `fgen ask chain --recipe advanced-circuit --rate 0.75`（AM2）：16 类型无否定；`compare/blue-advanced-circuit-chain`：`single-lanes-reach`（1:3:6 x1 lanes，10 台，30×9，首解 3.3 s）`c512fd865a0dacd3`，取它；拆分两种也都有解（12 台）。
- 引擎：engine-chain 已选的 `am2-single-reach a0e7cab061a00ec3`（1:1:7 x1，AM2，正好 0.5/s）。塑料、硫、炼油厂链用默认参数（机器由数据定）。

### 迭代 3：问题文件与答案

- `flock … fgen ask site --product chemical-science-pack --rate 0.5 --radius 600 --out docs/experiments/10-multi/site-chemical-science-pack-0.5.json`：需求铁 6.0、铜 3.75、煤 1.632 + 电厂下界 1.445、原油 41.67。事实里默认铁矿 `iron-ore@(-66,35)` 在需求下只放得下 9 台钻（4.5/s < 6）。
- 答案 `config/decisions/fable-blue.json`：油田旁的一组（铁 `(277,234)` 12 台钻 6.0/s、铜 `(127,370)`、煤 `(232,170)`），管道权重见下。

### 迭代 4：站点（`compare/blue-site`）

- 第一轮（`pipe` = 2）：默认答案 `route` 失败（1706 s：`iron-plate>steel-row` 无路；默认铁矿本来也不够）；fable-blue `route` 失败：`petroleum-gas>sulfur` 网段 342 格 > 320。原因（scratchpad 调试脚本，缓存链单元后只重放置）：塑料链放在离炼油厂 301 格处——它的煤来自北边的分离器，分离器出口朝北，放置估算对"目标在出口背后"按回头路（`detour × 超出格数`）计价，往南放的煤链路估价 ~1000，比 2 × 301 格管道还贵。这是 phase 7 的估算口径（不改：会动旧站点的放置）；答案文件把 `pipe` 提到 4，塑料链贴着炼油厂（管 3 格），首次路由即通（100 s，零回退）。
- 第二轮（`pipe` = 4）：默认答案同样 `route` 失败；fable-blue `ok`（692 s）：22 个单元、40 条链路、72 台机器（32 组装机 / 化工厂 / 炼油厂、40 炉）、9 锅炉 18 蒸汽机、2 台海水泵（电厂 1 + 水源 1）、带 2778 格、管 150 + 地下管 14，外包 115824 格；预测 0.5/s，填充估计 11936 s（长带）。`blueprint_sha` `dc9d610b2adc5b31`。

### 迭代 5：决赛实测（`flock … fgen compare config/variants/blue-site.json --procs 1 --resume --measure 1`，再 `--measure 2`）

真实地图流程（清障 → 快照 → 规划 → 路由 → 部署 → 黑启动 → 预热 → 6 × 60 s 采样），`same_render = false`（实测时按预热窗口重新规划，同 8A 以来）。两个成员的填充估计都超过上限（11936 s / 15616 s，最慢的链路是长带上的引擎 / 高级电路），预热按 `WARMUP_CAP_S` 截在 7200 s 并标 `capped`。

实测中发现一条游戏规则（迭代 5 之后改代码）：水的力统计里电厂份额只有蒸汽量的 1/10。种子里水的 `heat_capacity` 2 kJ、蒸汽 0.2 kJ：锅炉按热容 × 量守恒换汽，1 水 → 10 汽。`power.numbers` 加 `water_per_steam`（两者热容之比），`water_per_s` 乘它；10C 的"锅炉吃同量水"作废（VERIFY §16 / §17）。0.5/s 成员的表行是改之前判定的（水 −88%）；按新模型重算：预测 3.83 + 0.1 × 234.5 = 27.3/s，实测 28.05/s，+2.7%。0.55/s 成员是改之后判定的。

## 3. 验收（plan-phase10 §3 的 10D 行）

| 判据 | 结果 |
| --- | --- |
| 蓝瓶 0.5/s 整站真实地图实测 ≥ 0.5/s，只有成品汇一个夹具 | **用 0.55/s 成员达到**：`rate=0.55;decisions=fable-blue`（`2ee2b6f60f423c0b`）实测 **0.5611 包/s**（预测 0.5625，−0.25%），只有 `science.chemical-science-pack` 一个夹具。按 0.5/s 规划的 `decisions=fable-blue`（`dc9d610b2adc5b31`）实测 **0.4944/s**（−1.1%）。原因与判断见下 |
| 共用冶炼列按契约不欠供 | **达到**：两站都过了 `allocation()`（不过就是 `ContractUnmet`、行是 `contract`）；实测铁板一列 6.106 / 6.869/s 分给引擎链、高级电路链、钢列三个消费者，合并消耗 6.075 / 6.872/s（+1.3% / +1.8%），没有一个消费者缺料（引擎链出 0.525 / 0.600/s，高于化学包链吃的量） |

逐口（tick 窗口 0.5/s：433402..455002；0.55/s：434404..456004；各 21600 tick = 6 × 60 s）：

| 口 | 物料 | 0.5/s 预测 → 实测（偏差） | 0.55/s 预测 → 实测（偏差） |
| --- | --- | --- | --- |
| science#3 → 汇 | 化学包 | 0.5 → **0.4944**（−1.1%） | 0.5625 → **0.5611**（−0.25%） |
| science#0 / #1 / #2 | 引擎 / 高级电路 / 硫（吃） | 0.5 / 0.75 / 0.25 → −1.1% 各 | 0.5625 / 0.8438 / 0.2812 → −0.25% 各 |
| engine-unit#2 | 引擎（出） | 0.5 → 0.525（+5%，上游有余，带积满） | 0.5625 → 0.600（+6.7%） |
| advanced-circuit#3 | 高级电路（出） | 0.75 → 0.75（0.0%） | 0.8438 → 0.875（+3.7%） |
| plastic-bar#1 / sulfur#0 | 塑料 / 硫（出） | 1.5 → 1.489（−0.7%）/ 0.25 → 0.256（+2.2%） | 1.6875 → 1.744（+3.4%）/ 0.2812 → 0.289（+2.7%） |
| petroleum-gas#1 | 石油气（炼油厂出，一张网） | 17.386 → 17.375（−0.07%） | 19.560 → 20.25（+3.5%） |
| plastic-bar#2 + sulfur#1 | 石油气（两个消费者合计） | 17.386 → 17.333（−0.3%） | 19.560 → 20.222（+3.4%） |
| crude-oil-field#0 / petroleum-gas#0 | 原油（出 / 吃） | 38.64 → 38.85 / 38.61（+0.5% / −0.07%） | 43.47 → 45.08 / 45.0（+3.7% / +3.5%） |
| water-pump#0 + sulfur#2 | 水（含电厂） | 3.83 + 23.45 → 28.03 / 28.05（新模型 +2.7%） | 32.27 → 32.27（+1.2%） |
| iron-mine#0 / iron-row#2 | 铁矿 / 铁板 | 6.0 → 6.094 / 6.106（+1.6% / +1.8%） | 6.75 → 6.867 / 6.869（+1.7% / +1.8%） |
| copper-row#2 | 铜板 | 3.75 → 3.75（0.0%） | 4.219 → 4.375（+3.7%） |
| steel-row#2 | 钢 | 0.5 → 0.556（+11%） | 0.5625 → 0.586（+4.2%） |
| coal-mine#0 / 五个煤消费者合计 | 煤 | 3.323 → 3.386 / 3.367（+1.9% / +1.3%） | 3.833 → 3.903 / 3.886（+1.8% / +1.4%） |

电力（蒸汽电厂按峰值需求定台数，煤全部来自煤矿）：

| 成员 | 锅炉 / 蒸汽机 | 容量 / 峰值需求（MW） | 预测负载 → 实测（MW） | 掉电采样 | 电厂煤 预测 → 实测负载下（/s） |
| --- | --- | --- | --- | --- | --- |
| 0.5/s | 9 / 18 | 16.2 / 13.94 | 7.036 → **7.265**（+3.3%） | 0 / 6 | 1.759 → 1.816 |
| 0.55/s | 10 / 20 | 18.0 / 15.38 | 8.295 → **8.380**（+1.0%） | 0 / 6 | 2.074 → 2.095 |

电网 1 个，未供电 0。0.5/s 成员实测用电：AM2 3.97 MW、钻 1.83 MW、炼油厂 0.86 MW、化工厂 0.18 MW、抽油机 0.12 MW、爪子 0.31 MW。

**0.494 是不是缺陷**：0.5/s 成员的每一级都是**正好** 0.5/s：化学包链 8 台 AM2 × 0.0625 = 0.5，高级电路 1:3:6 正好 0.75，硫链正好 0.25。实测里化学包链的三种输入都有余（引擎出 0.525、吃 0.494；高级电路出 0.75、吃 0.742；硫出 0.256、吃 0.247），所以短的是化学包链本身：窗口 360 s 里 178 包，对 180 包差 2 包，正好是**一台机器的一次制作**（32 s 出 2 包）。这是有限窗口的整次量化，不是单元取整的错：取整（`machines_needed` 向上取整）在 0.5 / 0.0625 = 8 这里正好没有余量。0.55/s 成员是诚实的答案：10% 设计余量（化学包链 3 x3、9 台，0.5625），量化落在 0.5 之上，与电厂的 `headroom` 同一个道理。缺的是一个站点层的产率余量旋钮（`StationSpec` 没有；现在只能把 `rate` 写高），记为待办。

判断题的结果：默认答案（出生点那组矿）两轮都 `route` 失败（`iron-plate>steel-row` 无路，1294–1706 s）；问题文件本来就说默认铁矿在需求下只放得下 9 台钻（4.5 < 6/s）。fable-blue（油田旁的一组 + 管道权重 4）一次放通。

## 4. 不达标 / 没做 / 待办

- **产率余量**：站点按 `rate` 正好定规模；要实测 ≥ 目标得自己写高 `rate`（本表 0.55）。可加 `StationSpec.headroom`（同电厂），没做。
- **放置估算的"回头路"**：出口朝反方向时，`place.estimate` 把超出的整段距离按 `detour` 再计一遍（phase 7 的口径）。它把塑料链推离炼油厂 301 格；本任务用答案文件的 `pipe` 权重绕开，没改估算（改了会动旧站点的放置）。
- **填充估计超上限**：两站的长带（~200–400 格）填充估计 1.2–1.6 万 s，预热截在 7200 s；上游的 +2–4%（0.55/s 成员）是带还在积料时的多产，不是稳态偏差。
- **默认答案**：出生点那组路由失败、铁矿也不够；问题文件只给事实，没有"这组矿离油田 550 格、管道过不去"的提示（可加到 `patch_facts`：到需要液体的资源的距离 vs `pipeline_extent`）。
- `compare/blue-site` 的 0.5/s 行的水是旧模型判定的（见迭代 5），重跑 `--measure` 会按新模型重判。
- 1/s 档（铁 12/s → 两列）只在纸上与单元测试里（`test_iron_beyond_one_row_takes_two_rows_and_splits_the_ore`），没有实测。
- 平衡器、两列并一条带、高级炼油 / 裂化：不做（§1.8）。
- 海水泵够几台锅炉的检查仍按 1:1（保守，10C 的规则；实际 1 水 → 10 汽）：没放宽。
- `sweep site` 的绿瓶行（现在走蒸汽）没有重测（§4：不跑 sweep）。

## 5. 主会话的重跑命令与可能冲突的文件

```sh
uv run python scripts/extract_seed.py $FACTORIO_DATA_DUMP 2.1.23     # 合并后按 ADD 表重生成（加了 tile 一节）
uv run --extra solver fgen sweep site --measure --real-map --only green-science   # 绿瓶切到蒸汽电厂 + 煤矿：换解，重测
uv run --extra solver fgen sweep site --only red-science                          # 红瓶 render 应不变（一列、无水）
FGEN_PORTFOLIO_CORES=4 uv run --extra solver fgen compare config/variants/plastic-site.json --procs 1           # 一个消费者，应同 sha
FGEN_PORTFOLIO_CORES=4 uv run --extra solver fgen compare config/variants/red-site-power.json --procs 1         # 应同 sha（行多 allocation 不进表）
FGEN_PORTFOLIO_CORES=4 flock … uv run --extra solver fgen compare config/variants/blue-site.json --procs 1 --measure 2   # 本表（约 1.5 小时）
```

`direct_chain.plans` 的守卫放宽（写了 `belt_inputs` 的一段物品链允许）不碰 `direct_chain` / `fluid_chain` / `palette` / `solver_time` 四张表的任何行（它们没有"无中间物、非液体、写了 belt_inputs"的成员）；CP-SAT 驱动段没动。

可能与主线冲突：`src/fgen/gen/site_sweep.py`（`station_plan` 重写了 supply、`flows` / `predict` / `ports` / `judge`）、`src/fgen/data/seed/vanilla-2.0.json`、`src/fgen/data/loader.py`、`src/fgen/data/schema.py`、`scripts/extract_seed.py`、`src/fgen/gen/power.py`（`shore_anchor`、`water_per_steam`）、`src/fgen/route/pipe.py`（`route_links` 重写）、`src/fgen/site/place.py`、`src/fgen/site/decide.py`、`src/fgen/sim/site_measure.py`、`src/fgen/compare/families.py`、`src/fgen/gen/smelting_row.py`、`src/fgen/gen/direct_chain.py`（一行守卫）、`docs/VERIFY.md`、`config/variants/README.md`、`config/decisions/README.md`、`blueprints/index.jsonl`。

## 6. 统计

- 实机：1 次问题文件（`ask site`）、2 次站点实测；全在 `flock` 里。离线：`ask chain` 2 次、链表 2 张（`blue-chain` 68 s、`blue-advanced-circuit-chain` 166 s）、站点表 3 轮（1706 + 1150 s，1294 + 692 s，938 s）。
- 测试：`tests/test_multi.py` 17 个；全量 `uv run --extra solver pytest -m "not headless"` 530 过（9 min 42 s）；`ruff check` / `format --check` 过。
