# 11-world：持久世界与只读核对器（plan-phase11 第 0 项）

2026-11-08。任务书 `docs/plan-phase11.md` §5 第 0 项：世界目录、长驻服务器、只读核对器、`fgen world` 命令面。这一轮**不**部署任何东西；神力只用了一次（生成地图），记在账本上。

## 1. 做了什么

| 件 | 在哪 | 说明 |
| --- | --- | --- |
| 世界目录 `world/<name>/` | `src/fgen/world/state.py` | `world.json`（种子、地图模板、mod 组合、任务书）、`ledger.jsonl`（账本，一行一条：`utc` / `act` / `by` / 其余字段）、`units/*.json`（单元记录：家族 + 世界坐标的放置）、`nature.json`（上次自然探针，下次算差量）进仓库；`save.zip`、`snapshots/`、`server.json`（pid、RCON 端口与随机口令，0600）、`work/` 被 gitignore |
| 长驻服务器 | `sim/server.py` 新参数 `save` / `run_save` / `resume` / `server_settings` / `udp_port` / `detach` / `lock`；`world/run.py` | `os.setsid` 脱离会话、不注册 atexit、不拿测量锁（`lock=False`），`config/world-server-settings.json`：LAN 可见、4 个玩家位、无口令、不因无人暂停、10 分钟自动存档 3 槽；游戏端口钉 udp/34197，RCON 只听 127.0.0.1 |
| 核对器 | `world/reconcile.py`、`world/probe.py` | (1) 自己记录的实体逐个回读：缺失 / 变了（按 `layout.compare.placement_key`）/ 记录以外的玩家力实体按 8 格网格聚成簇；(2) 探针：研究、电网（短电的按名计数）、研究室状态、自然（矿块 + 障碍，与上次比给出"挖了多少"）。输出是句子（`sentences`），`--json` 给原始报告 |
| 命令面 | `cli.py` `fgen world new / start / stop / snapshot / status / ledger / ls` | `status --save ZIP [NAME]` 在一次性实例上对账（不写任何东西），其余对着长驻服务器；`status` 以 `by: reader` 记一行账 |

测试：`tests/test_world.py`（离线 9 个：目录与账本、记录往返、匹配 / 聚簇 / 句子、服务器选项）、`tests/test_sim_world.py`（headless：部署 5 个实体 → 零偏差；毁一条带 + 远处多一个炉 → 1 缺失 + 1 簇；空记录 → 全部是记录以外，2 簇；平地无矿）、`tests/test_sim_world_save.py`（headless、自起服务器：`save_label` 留下的存档用 `save=` 开出来实体在；`run_save` + `resume` 原地续、`/quit` 存回原处）。

## 2. 真机运行（本机，2.1.23）

```
uv run fgen world new alpha            # 2.2 s：种子 1535330025（随机），模板 config/ore-map-gen-settings.json，起服务器
uv run fgen world status alpha         # 0.85 s（预算 30 s）
uv run fgen world snapshot alpha       # 0.8 s → world/alpha/snapshots/20261108T133403Z.zip
uv run fgen world status --save red-science-1ps.zip --radius 200   # 1.8 s，含起一次性实例
```

新世界 `alpha` 的 `status`（原文）：

```
world: tick 744 (0h00m of game time), speed 1, nobody online
research: 0 of 277 technologies done; nothing being researched
power: 0 electric network(s), 0 poles, 0 consumers; nobody short of power
records: none (nothing deployed through the ledger yet)
nature within (-300,-300)..(299,299): coal 2 patch(es), copper-ore 2 patch(es), iron-ore 1 patch(es), stone 1 patch(es)
  - coal #1: 437 tiles, 443511 left, around (3.1,-45)
  - coal #2: 232 tiles, 906739 left, around (-218,-42.9)
  - copper-ore #1: 494 tiles, 1526062 left, around (206.9,104.8)
  - copper-ore #2: 372 tiles, 194127 left, around (30.6,-72.9)
  - iron-ore #1: 579 tiles, 287575 left, around (42.5,57.7)
  - stone #1: 190 tiles, 98696 left, around (-17.9,72)
obstacles: fish x21, simple-entity x130, tree x6164; water tiles: 7537
```

`saves` 分支的红瓶站存档（`red-science-1ps.zip`，实测时 `runtime.prepare` 把科技全研究了）以空记录对账：

```
world: tick 453755 (2h06m of game time), speed 1, nobody online
research: 254 of 277 technologies done; nothing being researched
power: 1 electric network(s), 33 poles, 62 consumers; nobody short of power
records: none (nothing deployed through the ledger yet)
unrecorded: 344 player entities in 1 cluster(s) that no record claims:
  - 344 entities at (-49,47)..(30,96): transport-belt x232, small-electric-pole x33, inserter x22, fast-inserter x22 (+7 more kinds)
nature within (-200,-200)..(199,199): coal 1 patch(es), copper-ore 1 patch(es), iron-ore 2 patch(es), stone 3 patch(es), uranium-ore 1 patch(es)
  ...
```

整个站是一簇、没有一棵树混进来（玩家力过滤），与 §5 (b) 预期一致。"254 of 277" 正是世界上**不能**做的事（`research_all`）留下的样子。

## 3. 观察

- 核对一次不到 1 s，半径 300 的自然探针（6164 棵树、7537 格水）也在里面；30 s 的预算留给以后带契约流量的 (3)。
- `status` 每次记一行 `reader` 账。10 分钟一次的话一天 144 行，可接受；若将来由外层循环高频调用，再考虑只记有偏差的那次。
- 第二次 `status` 的自然差量为零（没人挖）；差量逻辑（同一块按包围盒重叠认同一块，`amount` 之差报"mined"）只在离线测试里验过。
- `/server-save` 直接把加载中的存档写回原路径（服务器日志 `Saving game as .../world/alpha/save.zip`），所以快照 = 存一次 + 复制，不用等自动存档。
- 无人在线也自动存档：启动后 600.8 s `Saving to _autosave1 (non-blocking)`，落在 `save.zip` 旁边（`world/alpha/_autosave1.zip`，gitignore 了）（`VERIFY.md` §18）。
- holo 连进来后（tick 125830，`online: <player>`）`status` 把坠毁飞船 `crash-site-spaceship` 报成了 1 个记录以外的玩家力实体：自由游戏场景的残骸在玩家力上，但没人建它。核对器现在跳过 `crash-site-` 前缀（`reconcile.SCENARIO_PREFIXES`）。
- 自然探针看的是**已生成的区块**：holo 连进来后同一半径 300 里多出了 1 块石头和 1 块铀（玩家在场让服务器多生成了区块），之前的 `status` 不是漏报。以后「按范围发现自然」要么先 `force.chart` / `request_to_generate_chunks` 把半径内的区块生成出来（神力，记账），要么接受范围随探索增长。
- 版本钉在 2.1.23：holo 的客户端降级配合，没有必要的更新不追新（holo 2026-11-08）。
- 一次性实例（`status --save`、headless 测试）与长驻服务器同时跑没有冲突：各自的 RCON 端口随机、游戏端口不同；测量锁只被一次性实例拿。

## 4. 账本（到本轮结束）

```
create   by outer   god: map generation, seed 1535330025
start    by outer   pid …
status   by reader  tick 744, deviations 0
snapshot by outer   snapshots/20261108T133403Z.zip, tick 1905
status   by reader  ×2
```

## 5. 没做完 / 留给 holo

- **防火墙**：主机的 ufw 默认拒绝入站，holo 从 PC 连需要放行 LAN 到 udp/34197 这一条（命令见 `README.md` 持久世界一节）；本会话的权限分类器不让我动防火墙，没加。客户端连接因此**未验证**（验收 §6 第 2 条待做）。
- 第 1 项见 §6（已做）；第 2 项（流量 / 矿余量 / 研究进度随时间）下一轮。

## 6. 第 1 项：`god deploy` 把红瓶站放进世界（2026-11-08 下午）

**做法**：`fgen world god alpha deploy --rate 0.5 --trigger`。`world/god.py` 读游戏里只吃红瓶的科技（15 项），按最饿的一项（5 s 单位、1 瓶）给研究室组定台数，再把 `site` 流程（`real_map_prepare` → `station_plan` → `plan_and_connect` → `place_layout` → `startup`）跑在世界服务器上；计数汇换成研究室组 `gen/lab_bank.py`（`StationSpec.consumer`），电厂按含研究室的全站需求定容量。先 `--dry-run` 看过一遍。

**数字**（两次 `real_map_prepare`，一次 dry run 一次实建，都记了账）：

| 项 | 值 |
| --- | --- |
| 墙钟 | dry run 55 s，实建 56 s |
| 单元 | 10（coal-mine、coal-split、coal-split2、copper-mine、copper-row、iron-mine、iron-row、labs、power、science）+ routes |
| 研究室 | 3 台（每台 0.2/s，最饿科技单位 5 s） |
| 实体 | 455 建成 / 455，failed 空；清障 1754 棵树；路上没有坠毁残骸 |
| 需求 | 煤 0.279/s、铜矿 0.5/s、铁矿 1.0/s |
| 矿 | 煤 437 格、铜 372 格、铁 579 格（都在 150 格半径内） |
| 配方 | 解锁 automation-science-pack（iron-gear-wheel 本来就开） |
| 科技 | 神力授予触发科技 automation-science-pack；队列进 7 项（automation、electric-mining-drill、fast-inserter、gun-turret、military、steel-processing、heavy-armor），8 项被拒（队列容量 7，之后 `god research` 补） |
| 蓝图 sha | 26aa5f8ca0701098 |

**账本新增行**：`deploy.prepare` ×2（god：chunk generation + obstacle clearing）、`deploy.recipes`、`deploy.build`（god：blueprint build）、`deploy.fuel`（god：start-up fuel，电厂 2×50 煤）、`deploy.technologies`（god：trigger technologies marked researched）、`research.queue`（不是神力）。

**验收**（plan §6 第 1 行）：
- 建成后第一次 `status`（tick 242245）报 10 处偏差：power 的 4 台蒸汽机、science 的 5 台组装机都是 "direction"，加 holo 的钻机。两处都是比较规则的错：蒸汽机放 S 游戏读回 N（双向实体）；红瓶组装机的配方被当成动流体——种子的 `items` 表没有科技包（原型是 `tool`），"不在 items 里"被当成了流体。改成查 `fluids` 表 + 双向实体按半圈比较（`geom.footprint.canonical_direction`，VERIFY §20）后，tick 253920 起 `status` 只剩 1 处偏差：holo 在 (-3,-38) 的 burner-mining-drill，不是记录的东西，属预期。
- 研究室：tick 242245 三台都 `missing_science_packs`（链还没热），tick 254517 两台 `working`、一台缺瓶，automation 30%，已消耗 4 瓶。研究真的在走。
- 神力每条都在账本上（见上）。

**没做 / 留意**：
- 研究室吃瓶速率的公式（VERIFY §19 第一行）还没用消耗统计核对，第 2 项的探针做了再看。
- `status` 的 `obstacles` 一行会随探索区域变化（这次 300 格半径内 tree 8834），第 2 项要把自然变化按块增长区分开。
- 队列里剩 8 项科技，等队列空了再跑 `fgen world god alpha research`（幂等）。
- holo 看了站以后（2026-11-08 晚）：红瓶链不对称（它是 `compact` 预设在 30 s 时间盒内的最好解，`proven=False`，1:5 配比本身没有对称排法）；铜板的地下带从蒸汽机底下穿过（跳跃边不看中间是什么，一对只加 2 的代价）；位置估价不看中间挡了什么；煤分流器电厂优先导致启动期熔炉等很久，holo 手改成平衡——核对器当时**没看见**（只比配方和方向），补上 `output_priority`/`input_priority` 的比较后报出来了。holo 的裁定：优先是对的，只是启动延迟高，他的习惯是电厂单独几台钻机供煤；链跑起来后神力改回优先并记账（`fix.splitter`）。这些都是对当前这一小站的观察，不是长期规则；holo 随后裁定这些旋钮是规划 agent 的事，脚手架不越俎代庖，本阶段只做第 2 项。
- holo 的另一个要求：分流器属性别单加，几乎每种元件都有属性和开关，要做通用——"配置好的原型"（只拿铜板的爪子、只做齿轮的组装机是不同的种类，位置与朝向是放置时才给）。于是有了 `layout/settings.py` 一张表（VERIFY §21）：读取函数、比较键、核对器句子、直放代码都由它生成；配置好的实体在平地服务器上蓝图与直放两种方式往返相等，世界 alpha 在新读取函数下仍零偏差（tick 488318）。求解器词汇换成种类留到真有需要（第一个大概率是混合带上的过滤爪子）。
- tick 488318：15 项只吃红瓶的科技全部研究完（18/277），队列空，三台研究室 `no_research_in_progress`，共吃 526 瓶。再往下要绿瓶，是规划 agent 的目标选择，脚手架不替它选。

## 7. 第 2 项：随时间的探针（2026-11-09 起，设计阶段）

holo 说"继续第二项吧"。按约定先写设计再动手：plan-phase11 §9（原则：只读不装脚本、口径与 `site_measure.run` 同源、契约进记录的 `meta.ports`、带子本身当缓冲读口的状态、采掘速率以流量账为准、自然差分按新生成区块区分、样本文件画曲线）。动手前在 alpha 快照的一次性实例上把要用的读法过了一遍（VERIFY §22）：物品流量统计的时间窗能用；电网统计的窗口数对不上量纲，改用累计值差分；管子的 fluidbox 读法报错，留到实现时查。

世界此刻（tick 571832）：全链停摆——瓶子顶在实验室口，三台实验室 `no_research_in_progress`，这是核对器第 2 项要能一句话说清的状态。

**改向（同日）**：holo 看了设计后两次拨正——"这些游戏里随时读得到，不必落库"；"唯一的真实是地图存档，怎么读、读什么是设计问题，所有只读的东西都开放给规划 agent，它自己总结需要读什么"。于是第 2 项从"核对器加四句话"变成"规划 agent 自己读快照"（plan §9 重写）。另两条先记下给第二轮：规划 agent 一次任务可以给求解器多个输入；读世界只走快照。

**做了**：
- `fgen world query NAME Q…`（`world/query.py`）：在最新快照的一次性实例上跑任意 Lua（返回表 → JSON），`S`/`F`/`ARGS` 就位，输出超 256 KB 报错，每次一行 `query` 账（`by=planner`）。查询名先在 `world/NAME/queries/` 找（规划 agent 自己写的，进库），再在 `config/queries/`（六个起手：flows、research、power、ore、belts、entities）。对 alpha 快照全部跑通，每个几十毫秒。
- 读法核对（VERIFY §22）：物品流量统计的窗能用；电网统计的 `get_flow_count` 量纲对不上，电力只给累计焦耳；科技包在运行时 `prototypes.item[x].type` 读回 `item`，`research` 改用研究室原型的 `lab_inputs` 认瓶子；地下带 4 条传送线，地下那两条顶住时各 20 个；`pipe.fluidbox` 读法报错未解。
- 契约进记录：`god.unit_ports(site, name)`（站点表 `ports` 列 + 世界坐标与方向），`deploy_station` 写进 `meta.ports`；alpha 用 `scripts/backfill_ports.py` 回填——在快照实例上重跑规划，`layout.transform.find_pose` 把重生成的单元对齐到记录的放置（science 的 CP-SAT 解原样重现；电厂在重规划里锚到别处，按布局对齐回来；三个矿因余量变了没有原样重现，只写速率，`tile` 空）。账本 `records.ports`，不算神力。
- 验收：`tests/test_sim_site.py::test_flows_query_matches_measurement`——平地炉排站 600 s 窗，`flows` 的 10 分钟窗对 `site_measure.run` 的均值 ±5%（同一个计数器）。

**没做 / 留意**：
- 分流器单元没有口（站点表就不判它），规划 agent 要看分流就读带子（`belts`）。
- `fgen world status` 保留为外层 agent 对自己记录的核对；它的自然探针差分仍会把新生成区块算进 tiles——要分清就写查询，不再做成句子。
- 第一稿里的"样本文件 / 曲线"没有做：游戏自己存着历史（流量窗到 1000 小时），不存的只有科技完成的 tick 与矿余量历史，现在没有用处。

## 8. 收尾（2026-11-09）

研究室吃瓶速率公式（VERIFY §19 第一行）在 alpha 快照 20261108T161221Z 的一次性实例上核过：`physical-projectile-damage-1`（30 s 单位、1 瓶）置回未研究并入队，3 台研究室 `working`，300 s 窗吃 30 瓶对公式 30.0，研究进度 0.300 × 100 单位 = 30。尺子在第二轮开始前校准，不由被测的 agent 自己校。`pipe.fluidbox` 读法留给流体配方出现时。

holo 同日定下第二轮：新存档、同种子，规划 agent 自己建红瓶；阶段 11 第 2 项的尺子成为它的评价部分。设计稿 `docs/plan-phase12.md`。
