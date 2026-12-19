# 10-fixes2：盲测之后的小修（plan-phase10 任务 10G）

分支 `phase10/fixes2`（接 `fgen` 的 `c3dc13b`）。任务书：`docs/plan-phase10.md` §8 的 B1–B15 分组；缺陷原文见
`docs/experiments/10-blind-red.md`、`10-blind-blue.md`。机器约定照 §4：不跑任何 `fgen sweep`，`fgen compare` 一律
`FGEN_PORTFOLIO_CORES=4 … --procs 1`，起服务器的命令排 `flock`。规则 1：每一项先写纸上方案（本文 §1），再写复现测试（修前红），
再修；一组一个提交。

## 0. 调研核实（只读，离线）

- **B9 能离线复现**：在 4–8 × 3–7 的随机小地形（20% 墙）上直接调 `route.belt.search`，4000 个随机起点 / 终点里 102 个报
  `belt path crosses itself`（脚本只用手写 `Terrain`，不起服务器）。原因：A* 的状态是（格，进入方向，刚出地下带），不是格；同一格
  以两个方向进入是两个状态，最便宜的状态路径可以两次经过同一格（例：起点只能往前或转弯，目标要求从起点格的反方向进入，唯一的
  路就是绕一圈再穿过起点格）。路径搜完之后才检查自交，检查到就抛 `RouteError`——路由器交出一条自己也认为不合法的路再拒绝。
  站点流程（`build.plan_and_connect`）对 `RouteError` 会换放置候选（6 次），所以 B9 那一行是 6 次都失败、最后一次的错误恰好是自交；
  失败行不记放置日志，看不出前 5 次是什么（顺带修：失败原因里带上试了几次放置）。
- **B2 / B14 的量**：红瓶 1/s（`ore-map-r300` 默认矿区，链 AM2）离线规划一次 91 s（链的求解占绝大部分），电厂按峰值 3.545 MW
  定 3 锅炉 / 6 蒸汽机（容量 5.4 MW），电厂的煤口契约 `MinRate` 0.886/s（峰值负载下）、满烧 1.35/s，煤矿按 1.5/s（3 台钻）铺；
  问题文件给的是下界 1.365 MW、煤 0.557/s，实测 1.815 MW、煤 0.694/s。**站点按契约（满烧 + 冶炼列）铺煤矿**，所以判断"这块
  煤矿够不够"该拿 1.5/s 比，不是 0.557。
- **B3 / B15 的口径**：问题文件的 `mining_at_demand` 按配方需求、窗口 `site_measure.WARMUP_CAP_S`（7200 s）跑采矿生成器；站点
  按各矿消费者契约之和（整台机器取整、电厂满烧）铺钻机，窗口是 `SiteParams.window_s`，默认 `families.base_window()` =
  `RED_MEASURE` 的预热 + 采样 = 240 + 6 × 60 = 600 s（实测时再按填充时间放长，最多 7200 s）。窗口短 → 每台钻机的矿量下限低 →
  更贫的格也放钻机 → 最先采空的那台更早；契约大 → 钻机更多。两件事叠起来差一个数量级（铁 10766 s vs 1007 s）。
- **B7 的 30 分钟**：见 §2.2 的计时（离线跑 `decide.questions` 于 `ore-map-r600`）。
- **快照文件（第 4 项）**：`blind-red-r300.json.gz` 与 `ore-map-r300.json.gz` 解压后逐字节相同，`.gz` 文件不同只因 gzip 头里记了
  原文件名与 mtime（`save_terrain` 用 `gzip.open(path)`）。`blind-blue-r600` 与 `ore-map-r600` 解压后只有 `occupied` 不同：
  425 / 455 格，**全部在水格上**、每簇 ≤ 5 格——是鱼（`fish` 实体在水里游动 / 重生，`RconTerrain.occupied` 收了除资源与角色外的
  所有实体）。水格本来就不可建，`cleared()` 也丢掉 `occupied`，所以两张快照对任何生成器、放置、路由都等价；但按 A9 规则只有逐字节
  相同才删。

## 1. 纸上方案（规则 1，动手前写下）

### 1.1 文档组（B1、B3 / B15、B5、B6、B7 / B11 的时长、B13）

只改 fresh session 读的文件：`docs/scripts.md`、`config/variants/README.md`、`config/decisions/README.md`、`plan-phase10.md` §7
关于 `power` 的那一句。每条写明出处（表的行、测得的时长、代码的位置）。

| 条 | 改哪里 | 写什么 |
| --- | --- | --- |
| B1 | `plan-phase10.md` §7；`config/decisions/README.md` | `power` / `water` / `headroom` 是站点变体文件（`SiteParams`）的字段，答案文件只有 `patches` / `place_costs` / `order_priority` |
| B3 / B15 | `config/decisions/README.md` | 问题文件的 `first_dry_s_lower_bound` 按哪个需求、哪个窗口算；站点按什么重算（契约、`window_s` 默认 600 s、实测再放长）；新键 `mining_at_planned`（§1.2）是站点会铺的那一组 |
| B5 | `config/variants/README.md` 决赛实测一段 | "Finalists measured" 的 `unit: same` = 决赛前重生成的离线单元与表里那一行同一个 `blueprint_sha`（实测属于这一行）；`measured.same_render` = 真实地图流程在服务器自己的快照上、按填充时间放长的窗口**重新规划**出的站点与离线行渲染相同；`false` 时被部署的站点不是离线那张图（多半是钻机多了），实测量的是它 |
| B6 | `config/variants/README.md` 站点家族一段；`docs/scripts.md` 的 `ask chain` 行 | 站点里谁是独立的链：链参数的 `dc.tree` 把机器能做的中间物全收进同一条链，`belt_inputs` 里的物料除外；链外的输入按 `supplier_family` 各有供料（矿、冶炼列、链）。所以要让引擎 / 高级电路成为独立的链，在化学包的链参数里写 `belt_inputs`，`ask chain` 的 `--params` 同样写 |
| B7 / B11 时长 | `docs/scripts.md` | `ask site` 的时长按半径（r300 约 1.5 分钟、r600 实测 30 分钟，离线部分的计时见 §2.2）；蓝瓶站点 `compare` 每个成员 15–28 分钟（`blind-blue-site` 920 / 1163 / 1675 s），红瓶约 95 s（`blind-red-site`） |
| B8 时间盒 | `config/variants/README.md` | `time_limit` 是每个（类型，级别）成员的确定性预算；墙钟 ≈ 成员数 × 每成员秒数 ÷ 槽位（槽位 = 核数 ÷ 1.5）；`blind-advanced-circuit-chain` 的 AM3 行 16 类型 × 3 级、每个成员 20–31 s、546 s |
| B13 | `config/variants/README.md` 站点家族一段 | 站点按自己的 `rate` 重解每条链：顶层链按 `rate × (1 + headroom)`，中间物的链按其消费者契约之和（整台机器取整之后的）；链表要对齐，按问题文件新键 `planned.chains[].rate`（§1.2）开；站点行的 `site.chains` 记每条链的 `blueprint_sha`（B4） |

排除：不重写 README 的结构；不改 `design.md`。

### 1.2 问题文件组（B2 / B14、B7、B10、10D 的"矿到油田距离"）

**B2 / B14：规划一次还是只给上界？** 两条路：(a) 只从配方推一个上界（每台机器满载 + 爪子峰值）——爪子数只有布局知道，推不出；
(b) 在默认矿区上用 `station_plan` 规划一次（不放置、不路由：链要解，矿、冶炼列、电厂按契约生成），把电厂的台数 / 峰值 / 煤口契约、
每种矿被铺成的契约原样写出。取 (b)：数就是站点会用的数（同一个函数），代价是链的求解（红瓶 1/s 实测 91 s；蓝瓶见 §2.2），
`ask site` 本来就要起服务器拍快照（1.5–30 分钟），不改变量级。为了规划出的站点就是变体文件会建的那个，`ask site` 加
`--params JSON`（`SiteParams` 的字段：`chains`、`mining`、`power`、`water`、`window_s`、`headroom`；`product` / `rate` 来自命令行，
`resources` 默认是需求里的全部资源），不写时 `power: steam`、`water: pump`（§1 的"无供料夹具"站）；`--no-plan` 跳过。
规划失败（链无解、站点错）不让出题失败：`planned.error` 记原因，下界照旧。

新键（旧键全保留，`demand` 仍是配方下界）：

- 顶层 `planned`：`{"params", "seconds", "power": {boilers, engines, capacity_w, peak_w, fuel, fuel_contract_per_s,
  fuel_per_s_at_peak}, "contracts": {resource: 件/秒}, "chains": [{unit, recipe, rate, machine, type, machines, blueprint_sha}],
  "meaning"}`；`demand.power` 里的下界不动，`meaning` 写清"下界 = 配方；`planned` = 站点会按它铺的契约（上界一侧）"。
- 每种资源 `patches[r].planned_demand`（契约）；每个候选 `mining_at_planned`（采矿生成器在该候选上按契约、按站点窗口
  `base_window()` 的结果，同 `mining_at_demand` 的字段）——B3 / B15 的数就是站点会铺的那组钻机的。
- 每个候选 `supplies`：一句话 "supplies X/s of the Y/s needed (planned contract Z/s)"，与 `meets_demand` 同源。
- **B7**：`patches[r].note`——候选为空时写"半径 R 的快照里没有 r 的候选（任何格数），再拍更大的快照"，并给建议半径：
  不靠猜，`ask site` 在候选为空时用服务器只**找资源实体**（生成区块 + `find_entities_filtered{name=r}`，按半径逐级 ×2 到 1200）
  找到最近的那一格，建议半径 = 它到出生点的切比雪夫距离 + 边距 45，向上取整到 50。离线测试只测"候选为空 → 有 note"的分支
  与建议半径的算法；服务器探针放在 CLI 里（`probe_radius`），本轮不实机跑（出题会起服务器）。
- **B10 + 10D**：需求里有液体资源（原油）时，每个非液体候选加 `fluid_resources`：`{资源: {"nearest": id, "distance": 格,
  "pipeline_extent": 种子常数, "exceeds_pipeline_extent": bool}}`；顶层 `default_check`：默认答案的每条可判定的事实一句话
  （矿供不够契约、离最近液体资源超过管道上限），回答者几秒就能否掉默认。距离用两个矿区盒子之间的格距（`_between`），
  与 `distance_to_other_candidates` 同口径。管道上限只是事实：带没有上限，单元可以放在两者之间，所以不判死，只写出来。
- **B10 的另一半（工具）**：站点家族在**放置之前**判掉"锚定矿供不够它消费者契约"的站：`station_plan` 记下每个矿 / 油田
  生成出的产率与它被要求的契约之和（`SitePlan.short`，新字段，默认空，旧流程不读），`SiteFamily.build` 与 `measure` 的规划
  闭包在 `plan_and_connect` 之前调 `ss.require_supply(plan)`：短了就抛 `ContractUnmet`（种类 `contract`），原因写"放置前：
  iron-mine 给 4.5/s，消费者契约要 6/s"。`fgen sweep site` 的流程不调它（特征化表的字节不动；那里短了照旧在路由后报）。

排除：问题文件里不放坐标；不按距离替回答者选矿；不在 `decide.questions` 里求解链（规划在 CLI 里，`questions` 只接受规划结果）。

### 1.3 工具组

- **B9 自交路径**：`belt.search` 找到自交路径时，禁掉"第二次落到该格"的那一步（从那个状态出发、放置覆盖该格的动作），重新
  搜索，最多 `SELF_CROSS_RETRIES` 次；仍自交或无路 → `RouteError("no belt path (... self-crossing paths excluded)")`，站点流程照
  旧规则换下一个放置候选。没自交的路径一次都不会重搜，所以所有现有路由逐位不变。否决：把走过的格并进 A* 状态（指数级）；
  只禁整格（起点格被禁就再无路）。复现测试：随机小地形里挑一个修前自交、修后有合法路径的手写 `Terrain`（§0），外加一个
  "唯一路径必须自交"的例子修后报无路而不是交出自交路径。`plan_and_connect` 失败时原因加"after N placement attempts"。
- **B12 `headroom`**：`StationSpec.headroom` / `SiteParams.headroom`（默认 0.0 = 今天的定规模）：顶层链按 `rate × (1 + headroom)`
  生成，其余按契约跟着走（与电厂的 `SteamPowerParams.headroom` 同义：按需求 × (1 + h) 定规模）；行名、`rate` 仍是目标。
  `SITE_DEFAULTS` 加 `headroom: 0.0`，旧行的参数键不变。
- **B4 链的 `blueprint_sha`**：`SiteFamily.describe` 的 `site` 加 `chains`：站点里每条直插链单元的名字、配方、产率、类型、机器数、
  `blueprint_sha`（同库里那一行的 sha）；`.md` 的站点行加一节 "Chains inside each site"。只在 `compare` 的站点行，特征化表不动。
- **B8 `time-box` 原因**：组合驱动的失败行按**全名**（`type_name`：`… direct` / `… lanes=…`）而不是基名开头——只在整行不可行时
  （成功行的 `rejected` 列表不动，四张求解表的可行行逐位不变）；`compare` 的 `failure` 加 `types`：每个类型一项（全名、各级别的
  种类、类型的种类），`.md` 加 "Infeasible members by period type" 一节（"16 types: time-box 16"）。时间盒的大小写进 README（§1.1）。
- **`sweep site` 共用存档的矿区耗竭**：每次实测后（清掉站点之后）把站点范围里的资源恢复成规划时快照的量
  （`RconTerrain.clear_resources` + `paint`），所以同一服务器上后面的产率档与场景看到的是新地图；`measured.restored_resources`
  记恢复的格数。只改 `sim/site_measure.py` 的 `_measure_plan`；`keep=True`（留存档）时不恢复（站点还在地图上）。否决：每个场景
  重开服务器（地图生成 + 清障各一遍，墙钟翻倍，且要改 `cli.py` 的流程）。复现测试：替身服务器，断言实测后恢复了规划快照里的量。
- **可选**：10A 102 杆打磨、10C 电厂按爪子峰值偏大——见 §3 末尾（时间允许才做，先写纸上）。

### 1.4 快照文件（第 4 项）

- `blind-red-r300.json.gz` 内容与 `ore-map-r300` 相同 → 删，`blind-red-site.json` 指向 `ore-map-r300.json.gz`（表的 `inputs.terrain`
  由主会话重跑时更新；蓝图不受影响：内容相同）。
- `blind-blue-r600.json.gz` 只差水格上的鱼 → 不删（不逐字节相同），记录原因。
- `save_terrain` 写 gzip 时不记文件名与 mtime（`mtime=0`、`filename=""`），同一快照写两次逐字节相同；旧文件照读。复现测试：
  同一 `Terrain` 存成两个不同名字的 `.gz`，字节相同。

## 2. 实现与结果

提交：`70316ac`（文档组）、`71d2fd1`（工具组）、`3230084`（问题文件组）、`9f75546`（快照文件）、最后一个提交（文档补新键 + 本记录）。
实现与 §1 的纸上方案一致，只有一处偏离：B10 的"放置前判掉"用的是 `SitePlan.supplies`（每个锚定供料单元的产率与契约，
`short()` 取不够的），没用单独的 `short` 字段——问题文件的 `planned.mines` 读同一份数据。

| 条 | 结果 | 复现测试（修前红、修后绿） |
| --- | --- | --- |
| B1 | 做了：`plan-phase10.md` §7 那一句、`config/decisions/README.md` 写明 `power` / `water` 等是 `SiteParams` | 文档 |
| B2 / B14 | 做了：`ask site` 在默认矿区上规划一次，`planned`（契约、电厂峰值 / 台数 / 燃料契约）、`planned_demand`；下界照旧在 `demand` | `tests/test_question_planned.py::test_the_question_carries_the_planned_station` |
| B3 / B15 | 做了：文档写清口径；候选加 `mining_at_planned`（按契约、按站点窗口 600 s） | 同上（`window_s` 600 vs 7200） |
| B4 | 做了：`compare` 站点行 `site.chains`（每条链的类型、产率、机器数、`blueprint_sha`），`.md` "Chains inside each site" | `tests/test_compare_runner.py::test_site_family_answer_files_by_chain_params`（加断言） |
| B5 | 做了：`config/variants/README.md` 决赛实测一段 | 文档 |
| B6 | 做了：`site` 家族一段与 `scripts.md` 的 `ask chain` 行写 `belt_inputs` 与"谁是独立的链" | 文档 |
| B7 | 做了：无候选时 `note` + 服务器探出的半径（只找该资源实体，2× 逐级到 1200）；**30 分钟的原因找到并修了**：候选事实在整张快照上跑采矿生成器（每次试铺旋转 144 万格），改成只看候选盒子外扩 45 格 → r600 蓝瓶问题文件离线部分 34 s（之前 > 25 分钟没跑完，py-spy 停在 `mining_patch._transform_terrain`）。实机：`fgen ask site --product chemical-science-pack --rate 0.5`（r300）13 s，`crude-oil` 探到 429.5 格、建议 `--radius 500` | `test_question_planned.py::test_no_candidate_says_so_and_the_radius_to_ask_for`、`::test_the_generators_see_the_patch_neighbourhood_only`；`tests/test_fixes2.py::test_the_radius_probe_doubles_until_it_finds_the_resource` |
| B8 | 做了：无解行的每段按**全名**（`… direct` / `… lanes=…`）开头（可行行的 `rejected` 不变），`failure.types`，`.md` "Infeasible members by period type"；时间盒大小写进 README | `test_fixes2.py::test_classify_lists_each_period_type`、`::test_failure_lines_of_a_chain_without_a_period_name_the_full_type` |
| B9 | 做了：找到原因（A* 状态 ≠ 格，最便宜的状态路径可两次过一格），自交时禁掉"再次落到该格"的那一步重搜（≤ 16 次），否则报普通 no-path，站点流程照旧换放置候选；失败原因带放置次数。随机小地形 4000 例：102 例修前自交，12 例修后找到合法路径、90 例报无路；其余 2019 例路径逐位不变 | `tests/test_route_belt.py::test_router_never_hands_back_a_self_crossing_path`、`::test_router_reports_no_path_when_every_path_crosses_itself`；`tests/test_site_build.py::test_a_routing_failure_says_how_many_placements_were_tried` |
| B10 | 做了：事实（`supplies`、`fluid_resources` 对 `pipeline_extent`、`default_check`）+ 工具（`compare` 站点家族放置前 `require_supply`，种类 `contract`）。r600 蓝瓶的 `default_check` 四条：默认铁 4.5 / 6（按配方下界、7200 s 窗口；按契约与 600 s 窗口够 6）、铁 / 铜 / 煤离油田 740 / 658 / 725 格 > 320 | `test_question_planned.py::test_a_short_default_and_a_far_fluid_field_are_in_the_facts`、`tests/test_station.py::test_a_short_mine_is_refused_before_placement` |
| B11 / B7 时长 | 做了：`scripts.md`、variants README 写实测时长与出处 | 文档 |
| B12 | 做了：`SiteParams.headroom` / `StationSpec.headroom`（默认 0，不进旧行的参数键） | `test_station.py::test_headroom_sizes_the_product_chain_above_the_target` |
| B13 | 做了：文档；问题文件的 `planned.chains` 给站点会按什么产率解每条链 | 文档 + B2 的测试 |
| 矿区耗竭 | 做了：每次实测清掉站点后把规划快照里该范围的资源画回原量（`site_measure.restore_resources`），`measured.restored_resources` 记格数；`keep` 时不动 | `test_fixes2.py::test_a_measurement_puts_back_the_ore_it_mined`（替身服务器；实机没跑，`sweep` 归主会话） |
| 快照文件 | `blind-red-r300` 删（内容相同，gzip 头不同），`blind-red-site.json` 指向 `ore-map-r300`；`blind-blue-r600` 留（差在水格上的鱼）；`save_terrain` 的 gzip 不带文件名与时间 | `test_fixes2.py::test_the_same_snapshot_is_the_same_file_under_any_name` |
| 10A 102 杆打磨 | **没做**（可选；没写纸上方案，改驱动会动 `knobs-red` 表） | — |
| 10C 电厂偏大 | **没做**（可选；需要实机标定每次摆动的能量） | — |

### 2.1 规划的数（离线，`ore-map-r300` / `ore-map-r600`，默认矿区）

| 站 | 规划墙钟 | 下界（问题文件旧键） | 规划（`planned`） | 盲测实测 |
| --- | --- | --- | --- | --- |
| 红瓶 1/s（AM2） | 46 s（整张快照上 91 s） | 1.365 MW、煤 0.557/s | 峰值 3.545 MW、3 锅炉 / 6 机、煤契约 1.102/s → 煤矿 1.5/s | 1.815 MW、煤 0.694/s |
| 蓝瓶 0.5/s（盲测链参数） | 236 s（整张快照上 642 s，答案不同） | 5.78 MW、煤 3.08/s | 峰值 14.35 MW、9 锅炉 / 18 机、煤契约 5.22/s → 煤矿 5.5/s | 9.91 MW、煤 4.28/s |

### 2.2 问题文件的计时

蓝瓶 0.5/s 在 `ore-map-r600`：`decide.questions` 修前跑了 25 分钟以上仍未完（被我停掉；py-spy 采样全在
`mining_patch._transform_terrain` 旋转整张地形），修后 33.8 s。

## 3. 没做 / 带着走

- 10A 102 杆、10C 电厂按爪子峰值偏大（见上表）。
- **`compare` 站点家族也在整张快照上规划**：蓝瓶在 r600 上 `station_plan` 642 s，裁到真实地图流程的清障矩形是 236 s
  （红瓶 91 → 46 s）。裁了会让离线行与实测行用同一块地（`same_render` 更常为真），但会换掉所有站点行的蓝图——
  提议，没做（要主会话决定并重测）。
- `RconTerrain.occupied` 收了水里的鱼，两次快照不逐字节相同（`blind-blue-r600` vs `ore-map-r600`）；可排除 `fish` 类型，没做。
- 问题文件的规划用默认矿区；回答者换了矿，契约会变（矿的契约多半不变，窗口内钻机会变）。
- 全量 `uv run --extra solver pytest -m "not headless"`：546 过（585 s）；ruff 干净。headless 没跑。
- 恢复资源只有替身测试；第一次真实 `sweep site --real-map` 时核对 `restored_resources` 与第二档的矿量。

## 4. 主会话要重跑的表

- `characterization/site`（`fgen sweep site --real-map --measure`）：矿区恢复改变后面场景 / 档位看到的矿量（绿瓶 1/s 预期不再欠铁）；
  `measured` 多 `restored_resources`。行的规划与默认路径代码未变，表的离线部分应逐位不变。
- `compare/*` 里有无解直插链行的表（如 `blind-advanced-circuit-chain`、`knobs-*`）：重跑后 `failure` 多 `types`、原因换全名、`.md` 多一节；
  可行行逐位不变。站点表（`blind-*-site`、`blue-site`、`red-site-power`、`plastic-site`、`advanced-circuit-site`）重跑后多 `site.chains`
  与一节；`blind-red-site` 的 `inputs.terrain` 换成 `ore-map-r300`（内容相同）。
- 四张求解表（`direct_chain` / `fluid_chain` / `palette` / `solver_time`）：可行行不应变（`rejected` 列表未改）；如有整行无解的组合驱动行，原因换全名。

## 5. 可能与主线冲突的文件

`src/fgen/route/belt.py`、`src/fgen/site/build.py`、`src/fgen/site/decide.py`、`src/fgen/cli.py`（`cmd_ask`、`ask` 解析器）、
`src/fgen/compare/{families,runner,table}.py`、`src/fgen/gen/{site_sweep,portfolio,direct_chain}.py`、`src/fgen/sim/site_measure.py`
（`real_map_prepare` 拆出 `work_area`、`_measure_plan`）、`src/fgen/terrain/model.py`、`config/variants/README.md`、
`config/decisions/README.md`、`docs/scripts.md`、`docs/plan-phase10.md` §7 一句、`config/variants/blind-red-site.json`，
删 `config/terrain/blind-red-r300.json.gz`。
