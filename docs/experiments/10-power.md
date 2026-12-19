# 阶段 10 任务 10C：电力与煤成真单元；`ask site` 泛化

执行者：Fable 5.1（子代理），worktree `agent-a56f5f0bf3e5c3dd4`，分支 `phase10/power`，起点 `1931d70`。
开始 2026-11-05。规则：`docs/plan-phase10.md` §1–§4（规则 1：先写纸上方案与排除）、9 §7 不退化口径。

## 0. 调研核实（只读 + 两个探针）

| 任务书 / 记录的说法 | 核实结果 |
| --- | --- |
| 夹具：电是 `fixture/power`（`electric-energy-interface` + 一根杆），煤是 `*.coal` 无限箱 | 是。`site_sweep.add_fixtures` 给每个没接链路的物品输入配源夹具，全站一个电源夹具；冶炼列的煤口（右道，`MinRate` = 目标产率下的煤耗）在红瓶站里落到 `copper-row.coal` / `iron-row.coal` |
| 供料规则 `supplier_family` 已认资源 | 是：`coal` 是 `resource`（`gd.resources["coal"].product == "coal"`），站点给了煤矿区它就返回 `mine`；没给就是夹具。但 `demand_counts` 只走配方原料，不数冶炼列的**燃料口**，所以给了煤矿区它也会在第一个煤消费者登记时就生成煤矿（数错消费者个数） |
| 分离器只有 1 → 2 | 是；`station_plan` 对 n 个消费者串 n−1 个分离器，第一个消费者拿第一个分离器的一侧。分离器没有优先级 |
| 电杆路由 | `route/power.py` 把站里**全部** `power` 口用欧氏最小生成树连起来，不看链路；所以一个带 `power` 输出口的单元自然进同一张网 |
| `cmd_ask` 的规划器 | 缺陷 A2 属实：不是绿瓶就用 `red_science_plan`，矿写死铁铜，并为读需求白解一条链 |
| `decide.ore_demand` | 已是通用的（配方树 × `supplier_family`，精确分数），但不数燃料 |
| 种子数据 | 有 `offshore-pump`（字段表只有连接与能源类型）、`steam`/`water` 流体（只有默认温度）；**没有** `boiler`、`generator` 原型，流体没有 `heat_capacity`，海水泵没有 `pumping_speed` 与 `tile_buildability_rules`，爪子没有 `energy_per_rotation` |
| 地图上的水 | 半径 300 快照（`config/terrain/ore-map-r300.json.gz`）最近的湖 1200 格在 (50,6)..(89,52)；最近煤矿 (−35,28)..(−9,49)，与湖相隔约 60 格。阶段 7 的清障区（矿区并集 ±45）在 x ≤ 67 处切到湖的西岸 |

探针 1（`dump`）：`boiler` 碰撞盒 2.58×1.58（3×2），`energy_consumption` 1.8MW，`target_temperature` 165，水口两个（`[-1,0.5]` 朝西、`[1,0.5]` 朝东，同一个 `fluid_box`，可串联），蒸汽口 `[0,-0.5]` 朝北（`output_fluid_box`），能源 `burner`（`chemical`，效率 1，燃料槽 1）。`steam-engine`（`generator`）2.5×4.7（3×5），`fluid_usage_per_tick` 0.5，`maximum_temperature` 165，`effectivity` 1，两个口 `[0,±2]` 朝南 / 北。`steam` 默认 15°、`heat_capacity` 0.2kJ。`offshore-pump` 1×1、`pumping_speed` 20（每 tick）、`energy_source` `void`（2.x 不用电），`tile_buildability_rules`：本格要 `ground_tile`，北侧 `[[-1,-2],[1,-1]]` 要 `water_tile`；输出口 `[0,0]` 朝南。`burner-inserter` 带 `initial_fuel`（木头 25%）。

探针 2（2.1.23，矿图，湖西岸 47 个临水陆地格 × 4 个朝向）：`can_place_entity` 默认（`script`）检查对所有朝向都返回 true，`create_entity` 也都建得出来，但只有**面朝水**的那个朝向真的抽水（管子里 100 水）；`build_check_type=manual` 才检查 `tile_buildability_rules`（`(49,10)` 朝东：东侧 2 列 × 3 行全是水 → true）。所以纯函数规则必须自己判水，不能指望部署时报错：**海水泵朝向 = 指向水的方向，规则区（按朝向旋转后）覆盖到的格全是水，本格是陆地**。

## 1. 纸上方案（规则 1）

### 1.1 蒸汽电厂单元的结构

全部数字从种子读（下表括号里是 2.1.23 种子的值，只是为了读者核算）：

- 一台蒸汽机的功率 `P_e = fluid_usage_per_tick × ticks_per_second × (maximum_temperature − steam.default_temperature) × steam.heat_capacity × effectivity`（0.5 × 60 × 150 × 0.2kJ × 1 = 900 kW），吃蒸汽 `S_e = fluid_usage_per_tick × ticks_per_second`（30/s）。
- 一台锅炉产蒸汽 `S_b = energy_consumption / ((target_temperature − water.default_temperature) × steam.heat_capacity)`（1.8MW / (150 × 0.2kJ) = 60/s），吃水同量，烧燃料 `F_b = energy_consumption / (fuel_value × burner effectivity)`（1.8MW / 4MJ = 0.45 煤/s）。
- 一台锅炉配 `k = S_b / S_e` 台蒸汽机（2；不是整数则取整并按较小者算功率）。一台海水泵 `pumping_speed × tps` 水/s（1200），够 `1200 / 60 = 20` 台锅炉；超过就不可行（单泵布局）。
- 台数：`n_engines = ceil(D × (1 + headroom) / P_e)`，`n_boilers = ceil(n_engines / k)`，功率上限 `C = min(n_boilers × energy_consumption × eff, n_engines × P_e)`。`headroom`（默认 0.1）是布局偏好，不是游戏数据，原因见 1.3。
- 煤耗（tick 口径）：负载 `L` 时 `L / (fuel_value × eff)` 煤/s；契约的 `MinRate` 取**需求功率下**的煤耗 `D / fuel_value`（按需求定规模，同冶炼列按目标产率而不是按炉子台数），满载煤耗另记。

布局（单元自己的框架，水在北；锚定时整体旋转 / 镜像到真实岸线）：

```
y=-2 . ~ ~ ~                        水（规则区，不占格）
y=-1 . ~ ~ ~
y= 0 . . O .                        O 海水泵，面朝北（水），输出口朝南直接对锅炉的北水口
y= 1 b i B B E E E E E E E E E E    B 锅炉（朝东：2×3，北 / 南水口串联，东侧出蒸汽）
y= 2 b P B B E E E E E E E E E E    E 蒸汽机（朝东 5×3，两台串在锅炉东侧）
y= 3 b i B B E E E E E E E E E E    i 爪子：从煤带取煤放进锅炉；P 小电杆
...  （第二台锅炉紧贴在下面，水口串联；每两台锅炉之间留一行杆行，覆盖两侧的蒸汽机）
     b 煤带：自南向北，入口在最下面（契约的煤输入口，方向 N，`both` 道，直入）
```

细节在实现时按种子几何对齐（`geom.fluid.connection_points` 校验泵 → 锅炉、锅炉 → 机、锅炉 → 锅炉的口两两相对；杆的供电区按 `geom.pole` 覆盖每台蒸汽机与爪子）。单元内部手写布局即可：这是锚定单元不是周期；泵到锅炉零格管道（泵口直接对锅炉水口）。

接口契约：

- `item` 输入 `coal`（燃料是参数 `fuel`，默认煤，同 `SmeltingRowParams.fuel`）：煤带入口，`lane=both`，直入，`MinRate = D / fuel_value`，`buffer_items` = 入口到最后一个取煤点的带容量；
- `power` 输出：一根杆（`entity`、`position`），断言"`C` 瓦，需求 `D` 瓦"；
- `meta["power"]`：`demand_w`、`capacity_w`、台数、`fuel_per_s_at_demand`、`fuel_per_s_full`、每台机 / 炉的数字；`meta["anchor"]`：岸线格、朝向；`meta["startup"]`：黑启动（见 1.4）。

### 1.2 锚定：怎么选水边位置

候选 = 快照里每个"本格可建、四邻有水"的陆地格 × 8 个姿态（4 个朝向 × 镜像）；姿态把单元的泵放到候选格上，检查：

1. 泵的规则区（`tile_buildability_rules` 里要求 `water_tile` 的区域，按姿态旋转）覆盖到的格**全**是水（保守：部分覆盖的格也要求是水）；
2. 单元其余足迹全可建、不压矿（不挡以后的采矿；锚定单元不付资源格代价而是直接排除）、不碰已放的锚定单元（矿区单元）与它们口前的保留格，外加 1 格边距；
3. 煤口前的 `space.upstream` 格可建。

排序：到"燃料供给者"的距离（燃料的资源有矿区时是那个矿区的外接矩形，否则全部矿区的质心），近者先；平手按格坐标。取第一个放得下的。这和选矿一样是判断题（远一点的岸线也许空地更多），默认规则先给，答案文件以后可加 `power` 一项（本任务不做，记为后续）。

真实地图流程：清障 → 快照 → 生成 / 路由 → 部署。清障区要把岸线包进去：`real_map_prepare` 在要电厂时从原始快照找离燃料矿区最近的水格，把它 ±margin 并进清障矩形。

### 1.3 站点功率需求怎么算

`D = Σ` 站内每个非夹具单元的每个电力实体的**峰值**：

- 组装机、电炉、电钻：`energy_usage`（满载）；
- 爪子：`ticks_per_second × (rotation_speed × energy_per_rotation + extension_speed × energy_per_movement) + drain`（按游戏的能量模型推出的连续摆动上限，basic inserter 推得 13.2 kW，与游戏内提示一致；**未实机核对**，登记 VERIFY）；
- 杆、带、分离器：0。

不计：组装机的 drain（游戏对制作机默认 `energy_usage / 30`，种子里没有这个常数，不能写进代码）——由 `headroom` 盖住；爪子不会全程摆动、机器不会全部满载，所以 `D` 是上限，实测负载会低于它。实测比较"预测上限 vs 实测平均负载"，残差进记录。

电厂自己的爪子算进 `D`；煤矿区的电钻也算——但煤矿规模取决于锅炉煤耗，锅炉台数又取决于含煤钻的 `D`：不动点迭代（先不含煤矿定台数 → 算煤总需求 → 生成煤矿 → 加上它的钻再定台数，直到台数不变；一台钻 90 kW 对一台锅炉 1.8 MW，一两轮收敛）。

### 1.4 煤的供应链

- 消费者：每条冶炼列的燃料口（右道，侧向汇入）+ 电厂的煤口。`demand_counts` 要数燃料口（冶炼列用的炉子是燃烧型时，燃料口的材料按 `supplier_family` 判）与电厂（要电厂时煤 +1），否则供给者生成早了。
- 供给者：`supplier_family("coal")` = 煤矿区（站点给了煤的矿区时），一条带，按全部消费者 `MinRate` 之和取整到整台钻（`choose_mining` 原规则）。
- 分配：红瓶站煤去三处（两条列 + 电厂），用现有的串联分离器（1 → 2 → 2）。**电厂排第一个、它那一侧设 `output_priority`**：冷启动时煤先灌满到锅炉的带，否则带缓冲要灌 1000 s 以上，而黑启动的那一槽煤（50 块 × 4 MJ / 1.8 MW = 111 s 满载）先烧完 → 断电 → 钻停 → 永远起不来（一个真实的死锁，不是测量问题）。稳态下供 ≥ 需，优先级不改变流量；`flows` 的注水分配加一条"有优先级的一侧先拿"。
- 黑启动（`meta["startup"]`）：部署后每台锅炉放一槽燃料（燃料的 `stack_size`，从种子读）。这是一次性的初始条件，不是夹具——之后煤全部来自煤矿；实测窗口（预热数千秒之后）里这批煤早已烧完，力统计照常计。记录里写明。
- 冶炼列的煤口：生产者是分离器的输出（道从煤矿口复制），路由器照旧侧向汇入右道。

### 1.5 排除了什么

| 族 | 做法 | 排除理由 |
| --- | --- | --- |
| A. 电厂是周期 / 求解器单元 | 把泵、锅炉、蒸汽机交给 CP-SAT 排 | 结构固定（泵 → 锅炉 → 2 机，锅炉串联），没有要搜索的东西；而且流体在求解器里是 10B 的地盘。排除 |
| B. 电厂当自由单元由放置规则放 | 足迹 + 链路代价 | 泵必须贴水且朝水，放置规则不懂"规则区全是水"；它和矿区一样位置由地形决定。所以是锚定单元 |
| C. 一个泵对多排锅炉 + 管道网 | 大电厂常见布局 | 本站 1–3 台锅炉，一台泵够 20 台；多排要管道路由（10B 的 `route/` 管道），排除。超过一排的需求直接报不可行 |
| D. 太阳能 / 蓄电池 | 不烧煤 | 不在红瓶科技之前，且不是任务（任务是"煤成真"）。排除 |
| E. 烧煤用燃烧爪子（`burner-inserter`，自带初始燃料）| 不依赖电网 | 冷启动死锁仍在（钻要电，煤带是空的）；燃烧爪子自己还吃煤（50 kJ / 动作，比电爪贵一个量级）。排除，用电爪 + 黑启动 |
| F. 电厂单独一个煤矿区 / 煤矿出两条带 | 不用分流 | 只有一块近煤矿；`choose_mining` 固定一条带，改它是采矿生成器的事（8A 排除过同一族 B）。排除 |
| G. 煤用夹具、只换电 | 范围小 | 任务要求煤成真。排除 |
| H. 分离器 n → m / 平衡器 | 一次分三路 | 10D 的事；串联 1 → 2 够三路。排除 |

### 1.6 `ask site` 泛化（A2，A4）

- 规划器不再按产品名选、不再规划站点：需求 = `decide.ore_demand(gd, product, rate, 全部资源)`（不在需求里的资源不出题），对任何种子里有配方的产品成立；不规划就不解链，A4（`--chains` / `--params`）自然消失。
- `ore_demand` 加燃料：资源列表里有燃料的资源时，冶炼列每产一件按 `fuel_rate / machine_rate` 记燃料（精确分数）；电厂的煤是布局的函数（爪子、电杆），配方给不出，问题文件里另给一项**下界估计**（配方树上按分数台数的机器 `energy_usage` + 采矿的钻，不含爪子），标明是估计。现有调用者不传煤，结果逐位不变。

### 1.7 预期

- 红瓶 1/s：链 11 台组装机（若是 `assembling-machine-1` 75 kW）+ 冶炼列 0 电（石炉）+ 爪子约 40 把 + 钻约 8 台（铁 4、铜 2、煤 2） → `D` 约 2 MW 上下，2 台锅炉 4 台机（容量 3.6 MW）；0.5/s 约 1–1.5 MW，1 台锅炉 2 台机。
- 煤：两条列满载约 11 台石炉 × 0.0225 = 0.25 /s（1/s 档），电厂按需求 0.4–0.5 /s；煤矿 2 台钻（0.5/s 每台）够。
- 风险：路由（多了煤矿、两个分离器、一条到湖边约 60 格的煤带）；海水泵的水判定（探针 2 已核对规则）；冷启动（优先级 + 黑启动）。

## 2. 迭代记录

（按时间顺序追加。）
### 迭代 0：种子与单厂探针（离线 + 一次服务器）

- 种子：`loader.py` 加 `boiler`、`generator` 字段表（`energy_consumption`、`target_temperature`、`fluid_box(.filter)`、`output_fluid_box(.filter)`、burner `effectivity`；`fluid_usage_per_tick`、`maximum_temperature`、`effectivity`），`offshore-pump` 加 `pumping_speed` 与 `tile_buildability_rules`，爪子加 `energy_per_rotation` 与 `drain`，流体加 `heat_capacity`；`FluidBox` 加 `filter`（锅炉的水 / 蒸汽从数据读，不写名字）。`extract_seed.py` 的 `ADD` 加 `boiler`、`generator`（`steam-engine`）与 `boiler` / `steam-engine` / `offshore-pump` / `stone-furnace` 配方（成本模型）。按 ADD 表重生成（主会话合并时重生成）。
- `gen/power.py` 一次生成通过 `validate_unit`：1–3 台锅炉的布局如 §1.1（锅炉朝东、两台一组中间隔一行杆行与一根管、泵口直对第一台锅炉的北水口）；口两两相对的个数（`meta["fluid_links"]`）与设计相等，作为额外不变量。`layout/validate.py` 的物品容器类型加 `boiler`（爪子往锅炉燃料槽放东西不是 `drop_empty`）。
- 单厂探针（矿图，湖西岸，`anchor` 选的 `(49,10)` 朝东，2 台锅炉 4 台机，能量接口做 1.5 MW 负载）：蓝图部署 18 个实体全部复活；每台锅炉放 50 块煤后起机；4 台机各 `energy_generated_last_tick` 6253 J（= 1.5 MW + 爪子，平分）；杆的 `electric_network_statistics.output_counts["steam-engine"]` 是累计焦耳（`input_counts` 是用电者；能量接口本身没有这个属性）。稳态两台锅炉 40 s 烧 14 块（≈ 1.4 MW / 4 MJ），前 10 s 多烧（锅炉与机的水 / 蒸汽缓冲先灌满）。

### 迭代 1：红瓶 0.5/s 真实地图，第一次（`red_science_rows`，`power="steam"`，资源加 `coal`；4 min）

一次放通、零违例、电网 1 个、未供电 0；站里的夹具只剩 `science.automation-science-pack`。瓶 **0.500**（0.0%），矿 / 板 ≤ 1.1%。电厂 1 锅炉 2 机（1.8 MW，峰值需求 1.38 MW）。**预测的负载 1.25 MW vs 实测 0.71 MW（−43%）**，合并的煤行 −32%：负载模型把爪子按"连续摆动峰值 × 单元忙闲"算（约 40 把 × 15 kW），实测爪子一共 34 kW（`used_w`：组装机 427.5 kW = 6 × 75 kW × 95%、钻 247 kW、爪子 34 kW）。

### 迭代 2：负载模型改成"机器按忙闲、爪子只计 drain"，燃料不动点（离线改，同站重测；0.5 + 1 档 8.5 min）

- `power.load_w`：机器 / 钻 `energy_usage`（× 单元 `actual / cap`，矿按"被取量 / 能给量"），爪子只计 `drain`（一次摆动的能量不在数据里；峰值模型只用来定台数）。
- 电厂吃的煤 = 预测负载 / 燃料值；它决定煤矿多忙，煤矿的钻又是负载的一部分：`predict` 里迭代到不动点（`flows(..., burns=)` 把电厂的需求从契约 `MinRate` 换成预测的燃烧量）。第一版的参数名被 `flows` 里的局部变量 `draws` 遮住，煤矿口的预测停在契约值（这次实测里煤矿口 0.452 / 1.045 vs 实测 0.289 / 0.572，−36% / −45%，负载预测也因此偏高一点；迭代 3 是修好之后）；改名后离线核对煤矿口 = 分离器两侧之和 = 电厂 + 两列。

| case | 电厂 | 峰值需求 / 容量 (MW) | 预测负载 / 实测 (MW) | 掉电样本 | 煤（两列 + 电厂，合并）预测 / 实测 (/s) | 瓶 | 矿 / 板最大偏差 | 预热 (s) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| red-science-0.5 | 1 锅炉 2 机 | 1.38 / 1.8 | 0.731 / **0.708**（−3.1%） | 0 / 6 | 0.2907 / **0.2833**（−2.5%） | **0.500** | −1.1% | 4187 |
| red-science-1 | 3 锅炉 6 机 | 3.32 / 5.4 | 1.406 / **1.434**（+2.0%） | 0 / 6 | 0.5675 / **0.5694**（+0.3%） | **1.000** | −0.6% | 3973 |

（tick 口径：电网统计是游戏内累计焦耳，按样本 tick 差 / `ticks_per_second` 折成瓦；6 × 60 s 样本，每个样本 0.70–0.72 MW / 1.41–1.46 MW。实测电厂的煤 = 实测负载 / 4 MJ = 0.177 / 0.358 /s；冶炼列预测 0.108 / 0.216 /s，二者之和与实测的力统计煤耗一致。）

煤链路由（1/s 档）：煤矿 → 4 格带 → 分离器 1（优先侧 → 30 格带 + 1 对地下带到湖边电厂；另一侧 → 分离器 2 → 铜列 14 格 + 2 对地下、铁列 27 格 + 1 对地下），侧向汇入两列的右道；电厂在 `(50,8)` 岸线，朝东。1/s 档峰值需求 3.32 MW 需要 3 台锅炉（4 台机 3.6 MW 不够 3.32 × 1.1），实测只用了 27%：峰值模型对爪子偏上限很多——够安全，代价是两台多余的锅炉。

### 迭代 3：`fgen compare` 站点家族 + `--measure 2`（修好不动点之后；生成 142 / 130 s，实测两档约 9 min）

`FGEN_PORTFOLIO_CORES=4 flock … uv run --extra solver fgen compare config/variants/red-site-power.json --procs 1 --measure 2`，表 `compare/red-site-power.{jsonl,md}`（站点成员 `rate=0.5` `f9b36ebb502e55ba`、`rate=1.0` `c92b13b543d621a6`；实测按真实地图流程重走，`same_render` 为 False 是预热窗口变长后重新规划的站，与 8A 以来同）：

| 成员 | 瓶 | 矿 / 板最大偏差 | 电厂 | 预测负载 / 实测 (MW) | 掉电 | 煤（合并）预测 / 实测 | 煤矿口 预测 / 实测 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| rate=0.5 | **0.500**（0.0%） | −1.1% | 1 锅炉 2 机，1.8 MW | 0.707 / **0.708**（+0.1%） | 0 | 0.2849 / 0.2833（−0.5%） | 0.2849 / 0.2889（+1.4%） |
| rate=1.0 | **1.000**（0.0%） | −0.8% | 3 锅炉 6 机，5.4 MW | 1.338 / **1.432**（+7.1%） | 0 | 0.5504 / 0.5722（+4.0%） | 0.5504 / 0.5611（+1.9%） |

1/s 档的负载低估 7%：煤矿的忙闲改对之后少算了钻，剩下的是爪子真实摆动（实测快速爪 + 爪 89 kW，模型只计 drain 约 25 kW）与组装机 drain（模型不计）；煤的偏差跟着负载走（电厂的煤 = 负载 / 燃料值，实测 0.358 vs 预测 0.334）。两档都满载不掉电（6 个样本里没有一台用电者 `low_power`），电网 1 个，未供电 0。

### `ask site` 泛化（A2）

`cmd_ask` 不再规划站点、不再解链（A4 的 `--chains` / `--params` 因此不需要）：需求 = `cli.site_demand`（`decide.ore_demand` 对种子里全部资源 + 冶炼列燃料 + `decide.power_estimate` 给的电厂燃料下界）。实跑 `fgen ask site --product advanced-circuit --rate 0.5`：铜 2.5、铁 1.0（9-blind A2 说的正确值；旧版给 0.5 / 1.0）、煤 0.588（列 0.252 + 电厂下界 0.336，下界功率 1.34 MW），候选 煤 ×2、铜 ×2、铁 ×4。种子里没有站点家族能造的产品（如 `water`）直接报错退出。`--ore-budget` 的判定改用需求的键。

## 3. 验收（§3 的 10C 行）

| 判据 | 结果 |
| --- | --- |
| 红瓶 0.5 与 1/s 站点真实地图实测达标，只有成品汇一个夹具 | **达到**：两次独立实测（直接 `red_science_rows` 与 `fgen compare --measure 2`）瓶 0.500 / 1.000，上游 ≤ 1.1%；夹具只有 `science.automation-science-pack` |
| 电厂按功率需求定台数，满载不掉电，功率与煤耗按 tick 口径 | **达到**：台数 = ceil(峰值需求 × 1.1 / 900 kW) 取整到每锅炉 2 机；实测电网输出 0.708 / 1.432 MW（游戏内累计焦耳 / tick），容量 1.8 / 5.4 MW，掉电 0；煤耗见上表 |
| `ask site --product P` 对任何有配方的 P 给按 `ore_demand` 的需求 | **达到**：`tests/test_power.py::test_site_demand_for_any_product`（红瓶、高级电路、引擎、齿轮），实跑高级电路见上 |

## 4. 不达标 / 没做的

- 峰值模型对爪子偏上限太多：1/s 档 3 台锅炉只用了 27%。可选改法：按单元的物流量估爪子的摆动次数（需要"每次摆动的能量"，不在数据里，要实机标定一次）。
- 负载预测在 1/s 档低 7%（爪子摆动、制作机 drain 不计）。
- 电厂的岸线选择是默认规则（离燃料矿区最近、放得下的第一个岸格），没进判断题（`decide` 没有 `power` 一项）。
- 绿瓶站与 `fgen sweep site` 的其他场景仍是电 / 煤夹具（`green_science_rows` 未改；`station_plan` 的 `power` 默认仍是 `fixture`，所以旧变体文件与旧表不变）。
- 黑启动是一次性的初始燃料（每台锅炉一组），记在行的 `measured.startup`。
- 全量 `pytest -m "not headless"`：469 过、7 败——`test_fluid_chain.py` 6 个与 `test_palette.py::test_costs_derive_from_the_recipes`，**起点 `1931d70` 上同样 7 败**（用 HEAD 的干净导出副本复核）：主会话在 `af22823` 往种子里加了油链配方（石油气、轻油有了配方产出），塑料链因此多出中间物、成本模型不再把石油气当原料。与本任务无关，留给 10B / 主会话。
- headless 测试没有跑（`test_sim_site_real.py` 的断言用的是夹具版红瓶；本任务的真实地图实测走的是脚本与 `fgen compare --measure`）。

## 5. 主会话的重跑命令

```sh
uv run python scripts/extract_seed.py $FACTORIO_DATA_DUMP 2.1.23        # 合并后按 ADD 表重生成种子
uv run --extra solver fgen sweep site --measure --real-map --only red-science   # 红瓶两档：电厂 + 煤矿（只剩成品汇）
FGEN_PORTFOLIO_CORES=4 uv run --extra solver fgen compare config/variants/red-site-power.json --procs 1 --measure 2
```

`site` 表里红瓶行（含 `@sonnet-red`、`@executor-red` 等答案文件行）的渲染会变（多了煤矿、电厂、两个分离器）；flat / real-map / 绿瓶行不变。

## 6. 改动

- 新：`src/fgen/gen/power.py`（家族 `power/steam`：`numbers`、`generate`、`anchor`、`water_tiles`、`peak_power_w` / `site_demand_w` / `load_w`、`invariants`、`predict`），`tests/test_power.py`（16 个），`config/variants/red-site-power.json`，`compare/red-site-power.{jsonl,md}`。
- `site_sweep`：`StationSpec.power`、`steam_plant`（不动点定台数 + 锚定）、`demand_counts` 数燃料口与电厂、分离器优先侧给电厂、`allocate_first`、`flows(burns=)`、`predict` 的燃料不动点、`power_load`、`judge_power` 与 md 一段；`red_science_plan` / `green_science_plan` 收 `power`。
- `junction.splitter_unit(priority=)`（`output_priority`）。`site_measure`：`startup`（黑启动）、电网统计与掉电计数、`real_map_prepare(water=)` 把最近的水并进清障区、`red_science_rows` 用电厂 + 煤矿（资源 `RED_RESOURCES`）。`compare/families.SiteParams.power`。`decide.ore_demand` 计燃料、`decide.power_estimate`；`cli.site_demand` 与新 `cmd_ask`。`layout/validate` 的物品容器加 `boiler`。种子 / 字段表 / `VERIFY.md` §15。
