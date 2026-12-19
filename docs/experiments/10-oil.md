# 实验 10B：油链进站点（plan-phase10 任务 10B）

执行者：claude-opus-5.5（子代理），worktree `agent-a44424404a29c729a`，分支 `phase10/oil`，起点 `1931d70`。
开始 2026-11-05 22:35 UTC。规则：`docs/plan-phase10.md` §3（10B 判据）、§4（机器与并行约定）、6a 规则 1（动手前先写纸上方案与排除）。
同机还有 10A / 10C / 10E 三个代理：`fgen compare` 一律 `--procs 1` + `FGEN_PORTFOLIO_CORES=4`，起服务器的命令都包在
`flock .fgen-server.lock` 里，不跑 `fgen sweep`。

## 0. 调研与两次实机探针（22:35–23:05，写代码前）

只读调研 + 两次一次性 `/sc` 探针（scratchpad 脚本，`flock` 排队）。结论：

| 事实 | 核实结果 |
| --- | --- |
| 快照带不带原油 | **带**：`RconTerrain.resources` 读所有 `type='resource'` 实体，原油井一格一个实体（中心在格中心，`amount` 是产率量）。但 `config/terrain/ore-map-r300.json.gz` 里 **一口井都没有**：这张图（seed 20261024）最近的油田在 (336..364, 429..463)，8 口井，离出生点 557–579 格；第二块在 (410..438, 475..501)，8 口井，635–665 格。所以任何油站都在出生点 550 格外，快照半径要 ≥ 600 |
| 井不是 4 连通的矿区 | 井之间隔 3–8 格，`patches()`（4 连通）把每口井算成 1 格的矿区，`min_tiles = 50` 一个候选都没有。dump 的原油原型有 `resource_patch_search_radius = 12`（引擎把这个半径内的资源实体算一块；铁矿等没有这个字段）→ 用它做油田的聚类半径（Chebyshev ≤ 12），读种子不写死 |
| 抽油机产率 | 原型：`mining_speed` 1、原油 `minable.mining_time` 1、`results` 10、`normal` 300000、`minimum` 60000、`infinite_depletion_amount` 10。按 2.0 的规则：每秒 = mining_speed / mining_time × 10 × max(amount, minimum) / normal（593921 → 19.8/s）。探针里两口井 10 s 内 `amount` 掉了 100（每次采矿循环 −10）。**探针的速率读数作废**（储罐没接上，测到的是两根管的容量 200 封顶），产率留给站点实测核对。全科技后 `mining_drill_productivity_bonus = 0.3`，抽油机吃不吃这个加成也留给实测 |
| 抽油机口 | 只有一个输出口：N 向 (1,−1) 朝 N（外侧格 (1,−2)）；E/S/W 是它的旋转（(2,1)、(−1,2)、(−2,−1)），与 `loader.py` 取 `positions[0]` + `geom.fluid` 旋转一致 |
| 炼油厂口 × 配方 × 姿态 × 镜像（24 种，外圈放管子读 `get_fluid_box_neighbours(i)` 与 `get_fluid_box_filter(i)`） | 5 个盒：输入 (−1,2)、(1,2) 朝 S，输出 (−2,−2)、(0,−2)、(2,−2) 朝 N；先镜像后旋转（与化工厂同）。**基础炼油只用两个盒**：原油进 2 号输入盒 (1,2)，石油气出 3 号输出盒 (2,−2)，其余三个口不存在（`fluids_count = 2`，外圈管子不连）。这是配方的 `fluidbox_index`（原油 2、石油气 3，**按同类盒计数**）：现有 `box_fluids` 的"同类一种液体灌满全部同类盒"规则对它是错的。高级炼油没有 `fluidbox_index`，按顺序：水 1、原油 2；重油 3、轻油 4、石油气 5 |
| 塑料直插链 | **当前主线已坏**：种子新加的 `light-oil-cracking`（化工厂能做，主产物石油气）让 `direct_chain.tree` 把石油气当成链内中间物，`generate` 报 "a fluid made and used inside the period"——`fluid_chain` 表一重跑就全红。液体从不是链内中间物（周期模型里没有"周期内造、周期内用的液体"），`tree` 跳过液体即恢复原行为 |
| 炼油厂单元能否走周期求解器 | 能，差一行：基础炼油没有任何物品原料与产物，周期里**没有带**，`_solve_height` 的对称性破缺 `row[0]` 越界。加 `if nb:` 守卫后 5×7 一次证明最小（4.1 s）：原油口在西 (0,0)、石油气口在东 (4,6)，一根小杆。这是模型段（不是 10A 改的驱动段），对有带的周期一字不变 |
| 管道路由 | `route/pipe.py`（3a）已经有：直管 + 地下管跳跃（跳过带、别的管、杆，端点不能进同轴同名地下管的跨越段）、外来液体口不贴、段长 < `pipeline_extent`；带路由用地下带跨管；杆最后放（在空格上）。缺：一条链路多源汇流（油田里几口井并一根管）、液体 `MinRate` 的契约检查、与带交叉的单元测试 |
| 站点的流量预测 | `flows` / `predict` / `ports` / `judge` / `fill_time` 只看物品链路；化工厂的液体输入口、炼油厂（无物品产出）都会被跳过或报错 |

## 1. 纸上方案（规则 1）

### 1.1 单元切分

塑料 0.5/s 的站点：

```
油田（锚定，anchor/oil-field） --原油管--> 炼油厂单元（direct_chain，oil-refinery × basic-oil-processing）
   --石油气管--> 塑料单元（direct_chain，chemical-plant × plastic-bar） --塑料带--> 汇
                    ^-- 煤（夹具；煤矿进站点是 10C）      电：夹具（10C）
```

需求（无科技）：塑料 0.5/s = 0.25 次/s × 20 气 = 5 气/s；基础炼油 100 原油 → 45 气 / 5 s，一台 9 气/s、20 原油/s；5 气/s 要 11.1 原油/s
（一台炼油厂 5/9 负荷）；一口 593921 的井 19.8/s。全科技后塑料 +10% 配方产能（5a）、采矿 +30%（若抽油机吃）。

| 族 | 做法 | 取舍 |
| --- | --- | --- |
| A. 三个单元 + 两条管道链路（选） | 油田是锚定单元（同矿区：世界坐标，契约给固定产率）；炼油厂与化工厂各是一个 `direct_chain` 单元（单阶段液体周期，5a 的路子）；单元间管道由路由器放 | 每个单元自己的预测与实测；放置、路由、供料规则都复用；炼油厂只差上面那一行 |
| B. 一个"油链"大单元（炼油厂 + 化工厂一起进周期） | 周期里同时有原油、石油气两种液体，石油气周期内造、周期内用 | 排除：周期模型明确不支持周期内的液体中间物（`FluidCtx` 报错）；为它扩模型就是"液体走机器到机器"，而管道其实就是路由能做的事 |
| C. 油田里直接摆炼油厂 | 抽油机 → 炼油厂在一个锚定单元里 | 排除：炼油厂的位置不该由矿定；炼油厂单元可以放在离消费者近的地方，原油管长不影响速率（5a：段内流量与管长无关） |
| D. 泵 / 储罐做缓冲 | 链路上加泵或储罐 | 排除：5a 实测段内不限流、只有段长 ≤ 320 的上限；本站的链路几十格。`pump` 不进种子（不加 `loader.py` 字段表） |
| E. 高级炼油 | 水 + 原油 → 重 / 轻 / 气 | 排除（本任务）：三种产物都要有出路，否则重油满了整台停；塑料只要气，基础炼油就够。高级炼油、裂化、润滑油是 10D（蓝瓶）的事；种子里已有配方，`box_fluids` 的顺序规则已核对过它的口 |

### 1.2 每个接口的流体契约（流量口径：每秒，换算成每 tick 是 ÷ `ticks_per_second`，都从种子读）

- **油田输出口**（`kind = fluid`，`role = output`，`material = crude-oil`）：`rate` = 选中井的无科技产率之和（上式），`rate_profile = fixed`；
  `temperature` = 原油默认温度；`segment_extent` = 油田内部汇流管网的外包长边；`buffer_items` = 口所在段在单元内的容量
  （管子 `fluid_box.volume` 之和 + 抽油机输出盒容量）。`meta.anchor` 给每口井的位置、`amount`、产率，以及**衰减**：每次采矿循环
  `amount −= infinite_depletion_amount`，窗口 T 秒后产率 ≥ 初始 × (1 − 循环数 × 10 / amount)，`rate_after_window` 写进 meta，
  选井按窗口末的产率选（同矿区的 `first_dry_s_lower_bound` 思路）。
- **炼油厂单元**：原油输入口 `MinRate` = 消费者要的石油气 × 100/45（`direct_chain` 现成的按目标缩放）；石油气输出口 `rate` = 台数 × 9/s。
- **塑料单元**：石油气输入口 `MinRate` = 目标 × 10 气/棒；煤带口 `MinRate`；塑料输出带。
- 液体 `MinRate` 由路由器检查（新增：生产者的固定产率 ≥ 消费者的 `MinRate`，进 `conn.checks`，不够 → `ContractUnmet`，同物品）。
- 液体口的 `buffer_items`（新）：单元内同一段的管子容量 + 该口机器盒的容量（`fluid_boxes[].volume`，种子新读的字段）；
  `fill_time` 对液体链路 = （生产者口 + 路由管子 × `volume` + 消费者口）÷ 盈余，与物品链路同一公式、不再跳过。

### 1.3 管道路由的词汇与算法

不新写一遍路由：`route/pipe.py` 已经是"纯函数、输入 `Site`、输出实体"，词汇是直管、地下管（跳 2..`max_underground_distance`，
跨越段下面可以是带、别的液体的管、杆、单元）；带的路由在管子之后被路由时用地下带跨管（`connect` 的 belt → pipe → power，失败一次
换 pipe → belt → power 重试）；杆最后放在空格上（与管、带共存）。本任务只**加**：

1. `search(..., goals=...)`：目标可以是一组格（汇流：油田里第 k 口井的管接到已有管网旁边任何一格）；默认行为不变。
2. 液体链路的 `MinRate` 检查（上面）。
3. 单元测试（手写 `Terrain`）：管道跨一条已路由的带（必须用地下管）、带跨已路由的管（地下带）、杆与两者共存、汇流。

油田内部的汇流用同一个 `search`（在油田自己的 `RouteGrid` 上，`own` = 所有原油口：同一种液体互相贴着没关系）。

### 1.4 炼油厂多口几何怎么进 `geom/fluid.py`

`RecipeProto.fluidbox_index`（新字段，`ingredients[]/results[].fluidbox_index`）；`box_fluids`：配方给了某液体的盒号就只放那个盒
（同类盒里第 n 个），其余同类盒闲置；没给的走原来的两条规则——化工厂的塑料 / 硫酸 / 裂化不受影响（它们没有 `fluidbox_index`），
`fluid_chain` 逐位不变。闲置口照旧保守处理（不许对着任何液体连接）。镜像、旋转不动。

### 1.5 站点家族认流体供料（A3）

`supplier_family` 只加分支、顺序不变（红 / 绿 / 电路站的供料逐个不变）：

1. 资源的产物是该物料 → 产物是液体（`gd.is_fluid`）时 `FIELD`（油田锚定单元），否则 `MINE`（有矿区才建，否则夹具）——同一判据；
2. 熔炉能做 → `ROW`；3. 默认组装机能做 → `CHAIN`；
4. **新**：别的组装机类实体（种子里按名排序的第一个）能做该物料为主产物的配方（按配方名排序的第一个）→ `CHAIN`，机器由数据定
   （塑料 → `chemical-plant`；石油气 → `basic-oil-processing` 在 `oil-refinery` 上：按名排序 `basic-oil-processing` 在
   `light-oil-cracking` 之前，`advanced-oil-processing` 的主产物是重油）；5. 否则夹具。

`station_plan` 的供料从"物品输入口"扩到"物品与液体输入口"；液体供给者的输出口按物料找（不再要求"恰好一个物品输出"）；
一种液体多个消费者（要管道分流）**本任务不做**，报 `Infeasible`（10D 的分配）。`ore_demand` 把液体原料也往下走（原油计入）。
`fgen ask site --product plastic-bar` 的问题文件给油田候选（按聚类半径分块，事实：井数、每口井产率、总产率、离出生点距离、
抽油机生成器在需求下选了几口井）。

### 1.6 实测

站点流程照旧：清障 → 快照 → 生成 / 路由 → 部署 → 实测。快照半径 600（油田在 557 格外）；清障区 = 选中油田 ± 45。
`site_measure.run` 的统计加液体（`get_fluid_production_statistics`），液体口与物品口一起判定。成品 = 塑料汇。

### 1.7 不做 / 留给别人

煤与电是夹具（10C）；液体分流、多产品（10D）；高级炼油与裂化（10D）；不许地下管时的拓扑不可行（5a F6 遗留）。

## 2. 迭代记录

（按时间顺序追加。）

### 迭代 1：数据与几何（22:50–23:00，离线）

- 种子：`loader.py` 字段表加 `recipe.ingredients[]/results[].fluidbox_index`、`resource.normal/minimum/infinite_depletion_amount/resource_patch_search_radius`、
  各液体实体的 `volume`（`fluid_box.volume`、`fluid_boxes[].volume`、`output_fluid_box.volume`）；按 `ADD` 表重新生成，`vanilla-2.0.json`
  只多了原油的 4 个字段（其余字段 `extract_seed` 本来就整段复制）。`pump` 不加（§1.1 D）。
- `geom/fluid.py` `box_fluids`：配方给了盒号的液体只进该盒（§1.4）；`tests/test_oil.py` 的 `OBSERVED_BASIC` 是 8 种姿态的实测表。
- **两个主线回归（都是种子新配方引起，不是本任务引入）**：`light-oil-cracking` 让塑料链把石油气当链内中间物，`sulfur` 让硫酸链把硫当链内中间物
  （3:1 周期、21 s 超时无解，`test_sulfuric_acid_outputs_on_a_pipe` 红）。修法同一条规则：`direct_chain._producer` / `tree` 不把**带液体的配方**
  当中间物（液体走管、不进周期内）。修后 `fluid_chain` 10 个可行行重新生成单元，`blueprint_sha` 与表里**逐个相同**（scratchpad 脚本只比 sha、
  不写表；不许地下管那一行是 60 s 超时，没重跑）。
- `solve/cpsat.py`：一行 `if nb:` 守卫（无带的周期），模型段，不碰驱动段。炼油厂 5×7 证明最小 4.1 s；硫（水 + 气两种液体输入）3×9 证明最小 4.9 s。

### 迭代 2：油田单元、供料规则、站点（23:00–23:20，离线）

- `terrain/model.py` `clusters` / `patches(reach=)` / `nearest_patch(reach=)`；`site/decide.py` `patch_rule`（数据里有聚类半径的资源按它聚类、
  一口井也是候选；矿照旧 4 连通 + 50 格）。
- `gen/oil_field.py`（新家族 `anchor/oil-field`）：选井、汇流（`route.pipe.search(goals=)`）、杆链（`route.power.chain`）、契约（§1.2）。
  手写地形 3 口井：一个口、`validate_unit` 0 违例。
- `route/pipe.py`：`goals`（汇流），液体 `MinRate` 进 `conn.checks`（够 → True，不够 → False → `ContractUnmet`）。
- `site_sweep`：`FIELD`、`other_machine_recipe` / `chain_machine`、`StationSpec.chain_params(gd, recipe)`、供料与流量图看物品 + 液体口
  （`_material_ports`；只有物品口的单元与原来逐个相同）、`port_supply` 认油田、`_share` 按链终配方的产能（红绿电路站的配方产能都是 0）、
  `fill_time` 的液体分支（`fluid_buffer`：口的 `buffer_items` 或单元同液体管子 + 机器盒容量）、`add_fixtures` 给没接的液体口配液体夹具、
  一种液体多消费者 → `Infeasible`。`ore_demand` 往液体原料走（原油计入）。
- `sim/site_measure.py`：采样加液体统计；`real_map_prepare` 按 `patch_rule` 找油田。`fgen ask site` 的需求按种子里所有资源的配方算（合并 10C 后 `--resources` 已去掉：问题文件不再规划站点）
  （默认仍是红 / 绿那两种矿）。
- 失败 1：顶层链没传 `gd`，塑料落到 1 型组装机（`has no fluid boxes`）——改为顶层链也按数据选机器（红绿电路的机器不变）。

### 迭代 3：问题文件、快照、变体、实测（23:00–23:45）

- `flock … fgen ask site --product plastic-bar --rate 0.5 --radius 600（当时还有 `--resources crude-oil`，合并 10C 后去掉） --snapshot-out config/terrain/ore-map-r600.json.gz
  --out docs/experiments/10-oil/site-plastic-0.5.json`：46 s（含半径 600 快照，gzip 1.0 MB）。需求原油 11.11/s；5 个油田候选（默认 = 最近
  `crude-oil@(336,429)`，6 口井 109.8/s，一台抽油机就够：26.04/s，窗口 7200 s 末 23.64/s）；`crude-oil@(347,463)` 单井窗口末 6.4/s 不够，
  事实里写明。
- `config/variants/plastic-site.json`（链参数 default / given-5a）：离线 2 成员 37 s / 19 s，**同一个站点** `1cc73958b9026830`（400 格、2 台机器、
  预测 0.9/s 无科技）。路由（离线）：原油 3 根管；石油气 6 根管 + 1 对地下管；煤带 5、塑料带 4；补 1 根杆。放置第一次
  失败一次（石油气口外那格被炼油厂的闲置口对着，路由器拒绝），把塑料单元换到下一个候选后通过——放置的估算没看"外来液体口对着的格"，记作待改。
- `flock … fgen compare config/variants/plastic-site.json --procs 1 --resume --measure 1`（`FGEN_PORTFOLIO_CORES=4`）：真实地图清障 → 快照 → 规划 →
  路由 → 部署 → 实测，预热 658.7 s（填充估计 209 s，原油链路 2900 单位 / 13.85/s），窗口 tick 41579..63179（6 × 3600 tick），首件 775 tick。
  实测时的规划与离线不同（`same_render = false`：清障后的真实快照）。

| 口 | 物料 | 契约（无科技） | 预测（实测 force state） | 实测 | 偏差 |
| --- | --- | --- | --- | --- | --- |
| crude-oil-field#0（油田出） | 原油 | 26.04 | 20.0（炼油厂满速在取） | 20.03 | +0.2% |
| petroleum-gas#0（炼油厂进） | 原油 | MinRate 11.11 | 20.0 | 20.0 | 0.0% |
| petroleum-gas#1（炼油厂出） | 石油气 | 9.0 | 9.0 | 9.0 | 0.0% |
| science#2（化工厂进） | 石油气 | MinRate 5 | 9.0 | 9.0 | 0.0% |
| science#0（煤，夹具） | 煤 | MinRate 0.25 | 0.45 | 0.45 | 0.0% |
| **science#1（塑料 → 汇）** | 塑料 | 2.0（单机） | 0.99 | **0.989** | −0.1% |

电网 1 个、无断电。**判据达到**：塑料 0.989/s ≥ 0.5/s，管道全由路由器放，站点里塑料由化工厂单元造（不再是夹具）。站点比目标多产：
一台炼油厂 9 气/s 全给化工厂（汇取一切），化工厂按 9 气 / 10 × 1.1 跑——目标 0.5/s 只定了台数下限。

- 抽油机空转核对（spike 3，7200 tick）：无科技 25.99/s（预测 26.04，−0.2%），全科技 33.72/s（预测 33.85，−0.4%：抽油机吃采矿产能 +30%），
  井 `amount` 每秒掉 9.99（预测 10）。站点里油田被消费者限流（20/s），所以站点行测不到它的产能，这次单测补上。

## 3. 不达标与没做的

- 液体分流（一种液体多消费者）没做：报 `Infeasible`，留给 10D。
- 煤、电是夹具（10C）；水（硫、硫酸）没有供给者，站点里是液体夹具。
- 高级炼油 / 裂化 / 润滑油的站点单元没做（几何已核对，`box_fluids` 能给口）。
- 放置估算不避开"外来液体口对着的格"，第一次放置会被路由器拒一次（有回退，一次通过）。
- `fluid_chain` 表的 `plastic-noptg-r2`（60 s 超时）没重生成核对；其余 10 行单元 sha 相同。主会话按 §4 重跑四张表。
- `advanced-circuit-site` 的站点会变：塑料现在由化工厂链供，石油气由炼油厂链供，原油没有油田时是液体夹具（以前塑料是物品夹具）；
  `compare/advanced-circuit-site.*` 需要重跑。
- 快照 `config/terrain/ore-map-r600.json.gz` 1.0 MB（油田在 557 格外，没有更小的做法：快照只能是以出生点为心的正方形）。

## 4. 主会话的重跑命令

```
uv run --extra solver fgen sweep fluid                       # fluid_chain：期望逐位不变
uv run --extra solver fgen sweep site --only red-science,green-science   # 红绿站点 render 不变（无液体）
FGEN_PORTFOLIO_CORES=4 uv run --extra solver fgen compare config/variants/plastic-site.json --procs 1 --measure 1
uv run --extra solver fgen compare config/variants/advanced-circuit-site.json --procs 1   # 塑料不再是夹具
```

## 5. 统计

- 实机：3 次探针（油井位置、口几何、抽油机空转）+ 1 次问题文件 + 1 次站点实测；全在 `flock` 里。
- `validate` 失败 0；实测与预测最大偏差 0.4%（抽油机单测）；路由失败 1 次（放置回退修好）；种子引起的主线回归 3 个（已修：塑料、硫酸两条链的中间物；`test_palette` 把石油气当原料的断言改为原油）。
- 测试：`tests/test_oil.py` 19 个；`uv run --extra solver pytest -m "not headless"` 479 个全过（13 min 45 s，含上面那条断言修改后单独重跑的 `test_palette` / `test_fluid_chain`）；headless `test_sim_site.py` 过；`ruff check` / `format --check` 过。
