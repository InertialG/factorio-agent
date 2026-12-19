# 站点的判断题与答案文件（阶段 8 任务 A）

站点里有两件事是**偏好**而不是计算：每种矿选哪个矿区，放置时带长、转弯、绕回、占矿之间怎么换。`fgen ask site` 把它们写成一份问题文件（候选 + 事实 + 默认答案 + 每个旋钮的含义），回答者（人或 agent）写一份答案文件放在这个目录，`fgen sweep site --real-map --decisions config/decisions/<name>.json` 按它规划、实测，行名加后缀 `@<name>`。没有答案文件就是默认（最近的矿区、默认权重），与阶段 7 的行为逐字节相同。

## 问题文件（`fgen ask site --product logistic-science-pack --rate 1 --out q.json`）

```json
{
  "product": "logistic-science-pack", "rate": 1.0, "window_s": 600,
  "patches": {
    "iron-ore": {
      "demand": 5.5,                       // 本站从这种矿要的矿石，件/秒（按契约算出）
      "default": "iron-ore@(-66,35)",      // 现行规则的答案：离出生点最近的 ≥50 格矿区
      "candidates": [ { "id": "iron-ore@(-66,35)", "tiles": 352, "total_amount": 156978,
                        "bounds": [[-66,35],[-38,63]], "size": [29,29], "centroid": [...],
                        "distance_to_spawn": 51.2, "mixed_ore_tiles_at_edge": 0,
                        "water_tiles_within_45": 0, "blocked_tiles_within_45": 12,
                        "distance_to_other_candidates": {"copper-ore": [["copper-ore@(-2,61)", 36.0]]},
                        "mining_at_demand": { "demand": 5.5, "drills": 12, "belt_rate": 5.5,
                                              "first_dry_s_lower_bound": 9000, "est_depletion_s": 28541,
                                              "dropped_by_reason": {...}, "params": {...} } }, ... ]
    },
    "copper-ore": { ... }
  },
  "place_costs": { "default": {"step": 1, "turn": 2, "detour": 2, "resource": 2, "slack": 12, "pipe": 1},
                   "meaning": { "step": "...", ... } },
  "order_priority": { "default": ["unit", "placed_neighbours", "linked_rate"], "meaning": "..." }
}
```

事实只来自地形快照、契约和生成器：`mining_at_demand` 是采矿生成器在该候选上按本站需求（一条带、窗口内不枯竭）实际跑出来的结果。问题里**没有坐标让你填**。

**问题文件的数是按什么口径算的**（10G，盲测 B2 / B3 / B14 / B15）：

- `patches.<资源>.demand` 与 `demand.power` 是**配方下界**：按配方的分数台机器、不算爪子、不取整（`decide.ore_demand`、`decide.power_estimate`）。站点不按它铺矿：每个矿按它所有消费者的**契约**之和铺（链取整到整台机器、冶炼列按契约、电厂的燃料口按满烧），电厂按规划后站点的峰值（每台机器满载、每个爪子不停摆，`power.site_demand_w`）定台数。盲测里红瓶 1/s：下界 1.365 MW、煤 0.557/s；规划的电厂峰值 3.545 MW（3 锅炉）、煤矿按 1.5/s 铺（3 台钻）；实测 1.815 MW、煤 0.694/s（`docs/experiments/10-blind-red.md` B2，`10-fixes2.md` §0）。蓝瓶差得更多（下界 5.78 MW、煤 3.08/s；煤矿契约 6.5/s，实测 9.91 MW，`10-blind-blue.md` B14）。
- `mining_at_demand.first_dry_s_lower_bound` 是按 `demand`、窗口 `window_s`（问题文件顶层，= `site_measure.WARMUP_CAP_S` 7200 s）算的；站点的矿按契约、按 `SiteParams.window_s`（不写时 `families.base_window()` = 实测的预热 240 s + 6 × 60 s 采样 = 600 s；实测时再按填充时间放长，最多 7200 s）重铺：契约更大、窗口更短（每台钻机的矿量下限更低），钻机更多、最先采空的那台更早——盲测里铁 10766 s 对站点的 1007 s。判断"窗口内会不会采空"看站点行的锚定单元（`anchors`），或下面的 `mining_at_planned`，不是 `mining_at_demand` 的这个数。

**10G 加的键**（旧键全保留；`uv run --extra solver fgen ask site …`，规划要解链）：

- 顶层 `planned`：站点在**默认矿区**上按 `--params`（`SiteParams` 的字段，不写时 `power: steam`、`water: pump`、配方用到的全部资源）**规划一次**（`decide.plan_facts`：`station_plan`，在真实地图流程会清障的那块矩形上，不放置、不路由）。`contracts`：每个锚定供料单元被要求的件/秒（它所有消费者的契约之和：链取整到整台机器、冶炼列、电厂燃料口）——**判断候选够不够拿这个比**；`mines`：默认矿区上实际铺出的钻机、产率、首台采空下界；`power`：电厂按它定台数的峰值 `peak_w`（上界一侧，实测负载更低）、锅炉 / 蒸汽机台数、`capacity_w`、燃料口契约 `fuel_contract_per_s`、满烧 `fuel_per_s_full`；`chains`：站点里每条链按什么产率解、什么类型、几台机器、`blueprint_sha`（蓝图库能 `fgen blueprint show`）；`window_s`：站点的窗口；`seconds`：规划的墙钟（离线、服务器锁外：红瓶 1/s 约 1 分钟（46 s），蓝瓶 0.5/s 4–6 分钟——AM2 链 236 s（`10-fixes2.md` §2.1）、AM3 / AM3 / AM2 链 364 s（`10-blind2-blue.md` 第 9 步）；`docs/scripts.md` 与 `--no-plan` 的帮助串同一组数）。规划失败时只有 `params` 与 `error`，其余照旧是下界。`--no-plan` 跳过。
- 每种资源 `planned_demand`（= `planned.contracts`），每个候选 `mining_at_planned`（液体资源 `field_at_planned`）：采矿生成器在这个候选上按契约、按站点窗口跑出的结果——站点选它时会铺的那组钻机。
- 每个候选 `supplies`：一句话，"supplies X/s of the Y/s needed (recipes' lower bound); X'/s of the Y'/s needed (planned station's contract)"，不够的标 `(short)`。
- 需求里有液体资源（原油）时，每个非液体候选 `fluid_resources.<资源>`：最近那块液体资源的 id、盒到盒的格距（与 `distance_to_other_candidates` 同口径）、种子常数 `pipeline_extent` 与 `exceeds_pipeline_extent`。管段有上限、带没有：超过不一定放不下（单元可以摆在中间），但盲测里默认那组矿离油田 658–740 格的那行 1675 s 后路由失败（`10-blind-blue.md` B10）。
- 某种需要的资源一个候选都没有时 `note`：说快照的范围、站点规划不了，并给要用的半径（`fgen ask site` 在服务器上只找该资源的实体，半径按 2 倍逐级到 1200，建议值 = 最近那格到出生点的距离 + 45 的边距，取整到 50）。
- 顶层 `default_check`：问题里已经能看出的、对默认答案不利的事实（默认矿区供不够、离液体资源超过管道上限、没有候选、快照里没有岸线而站要电厂 / 水源），每条一句；空 = 没看出来（路由仍可能失败）。

**10-fixes3 加的键**（第二次盲测 C2 / C4 / C7，`docs/experiments/10-fixes3.md`；旧键全保留）：

- 顶层 `snapshot`（C2）：`radius`、`grown_from`、`bounds`、`probed`。`--radius` 默认 300；没给数时半径里缺某种需要的资源，`ask site` 在**同一个服务器上**按探到的半径重拍快照（`grown_from: 300`），不用再问一次；给了数就钉死（只写 `note` 与建议半径，`grown_from: null`）。
- 顶层 `shore` 与每个候选 `shore`（C7）：岸线 = 有水邻格的可建陆地格（`power.shore_tiles`，与电厂 / 海水泵锚定同一个定义）。顶层：快照里的岸线格数、离出生点最近的距离；候选：最近岸线格 `nearest`、盒到它的格距 `distance`（与 `distance_to_other_candidates` 同口径）、`within_45` 清障边距内的岸线格数；没有岸线 `distance: null`。电厂锚在离**燃料矿**最近的岸线、水源锚在用水者上游矿区 / 油田中心最近的岸线，所以选煤矿时看它的 `shore.distance` 就知道电厂会离站多远（blind2 的 `coal@(232,170)` 以前只有 `water_tiles_within_45: 0`）。
- `planned.power.anchor` / `planned.water.anchor`（C7）：规划出的电厂 / 水源单元实际锚在的岸线格 `shore`、它要靠近的点 `near`、两者的 `distance`。
- `planned.fluid_networks`（C4）：规划里每个有消费者的液体输出口一项——`producer`、`consumers`、`material`、生产者与各消费者单元自己占掉的段长（`producer_extent`、`consumers_extent`）、`pipeline_extent`、`pipes_may_span` = 这张管网的**管子**最多还能跨多少格。一个口喂几个消费者是一张管网（10D），路由器按整张网判：全部管子的包围盒 + 生产者 + **每个**消费者的段长 ≥ 上限就拒绝——blind2 里每块矿都在上限内、默认权重却在 1053 s 后以"硫的气管段 343 格"失败，就是塑料与硫共用一张网。放置估算现在用同一个式子过滤候选（10-fixes3 C4），但还是要靠 `pipe` 权重把两个消费者都拉到生产者旁边：`pipes_may_span` 小就把 `pipe` 提到 `step` 以上。

候选的事实（`mining_at_*`、`field_at_*`）只在该候选的盒子外扩 45 格（`decide.NEAR`，真实地图流程清障的边距）上算：以前在整张快照上算，半径 600 的问题文件要 30 分钟（每次试铺都把 144 万格旋转一遍），现在 34 s（`10-fixes2.md` §2.2）。

**哪些东西不在答案文件里**（盲测 B1）：电从哪来（`power`：`fixture` / `steam`）、岸上的水从哪来（`water`：`fixture` / `pump`）、链参数（`chains`）、矿机参数（`mining`）、窗口（`window_s`）、矿预算（`ore_budget`）都是**站点变体文件**的字段（`SiteParams`，见 `config/variants/README.md` 的 `site` 家族），答案文件只认 `patches` / `place_costs` / `route_costs` / `order_priority`（加 `name` / `answered_by` / `rationale`）；写了别的键不报错也不起作用。

**`route_costs`**（plan-phase13，beta 回合 10）：路由器自己的权重与每条链接的搜索预算——`step`、`turn`、`resource`、`underground`、`max_expansions`（默认 400000；"gave up after N expansions" 是这个预算用完，"unreachable" 才是真堵）。几百格的链接穿过杂乱地形可能把预算用完，调大只多花时间不多花带子。问题文件顶层 `route_costs` 给默认值与含义。

## 答案文件（`config/decisions/<name>.json`）

```json
{
  "name": "haiku",
  "patches": { "iron-ore": "iron-ore@(101,192)" },      // 候选 id；没写的资源取默认
  "place_costs": { "resource": 4.0 },                      // 只写要改的权重；没写的取默认
  "order_priority": ["unit", "linked_rate", "placed_neighbours"],   // 可选，三个键的一个排列
  "answered_by": { "who": "claude-haiku", "date": "2026-10-30", "given": "q.json + this README" },
  "rationale": "一两句：为什么"
}
```

回答时该权衡的（没有标准答案）：储量 vs 到出生点 / 到另一种矿的距离（带越长，路由越慢、填充越久、占地越多）；`first_dry_s_lower_bound` 与 `est_depletion_s`（窗口内枯竭的候选会被生成器抬高 `min_ore` 而丢钻机）；混矿与周围的水 / 不可建格（放不下冶炼列和链）；`resource` 权重（压在矿上不违法，但挡住以后采矿）；`slack`（窗口越大候选越多、越慢）；`pipe`（10D：液体链路的每格权重，高于 `step` 时一个既吃管又吃带、两头相距很远的单元贴着它的液体生产者放——管段有上限，带没有）。

评价答案只看 agent 改不了语义的硬指标：路由带格与地下带数、钻机数、`first_dry_s_lower_bound`、`fill_time`、放置重试次数、实测产率与偏差。
