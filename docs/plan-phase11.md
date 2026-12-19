# 阶段 11：新地图上的长程 agent——世界、账本、核对器

接续 `docs/plan-phase10.md` §9（求解器一边告一段落，2026-11-07）与 holo 2026-11-08 的方向："做一个长程的、负责读取地图现状并规划产业布局的 agent"。规则沿用 9 §7、10 §4；记录在 `docs/experiments/11-<task>.md`。

## 1. 原则（holo 2026-11-08 定）

1. **地图是真实，记录是假设。** 契约、已放置单元、链接是我们以为的世界；读地图就是把假设拿去对账，agent 看到的是偏差句，不是实体表。holo 的经验："读取地图状态是最难的一步，读不好就没法规划"——所以本阶段先做读，再做规划。
2. **新存档，不是玩家存档。** holo 很久没玩了；地图由我们建，固定种子，和平模式、不生虫巢。
3. **不是真的"游玩"。** 限制适度、不严格；暂时不能靠"游玩"解决的问题用**神力**（RCON 脚本）。神力只在跳出来的那个 agent（主会话，下称**外层**）手里，**不开放给规划 agent**；神力不限于下面列的几条，视情况可以更大，**每次动用记账**即可——反正有存档可退。
4. **holo 作为玩家可以从 PC 连上来看**，尽量不动东西。他动了也没关系：核对器正好把"记录以外的实体"当偏差报出来。
5. **测试与实测不挨着常驻世界**：要跑什么就从存档拷贝新开一个实例。存档比活世界滞后不超过 10 分钟可以接受。

## 2. 三样东西

| 东西 | 是什么 | 在哪 |
| --- | --- | --- |
| **世界** | 一个常驻的 headless 服务器与它的活存档；LAN 可见、UDP 固定端口；不自动暂停、每 10 分钟自动存档 | `world/<name>/`：`world.json`（种子、map-gen、mod、版本，进库）、`server.json`（pid、RCON 端口、UDP 端口、工作目录，不进库）、`save.zip`（活存档，不进库）、`snapshots/`（给测试开实例的拷贝，不进库） |
| **账本** | 追加写的 `ledger.jsonl`：每次神力（建图、清障、部署、研究、加速、塞燃料……）、每次快照、每次核对的一行：时间、tick、谁（外层 / 规划 agent 的请求号）、做了什么、消耗了什么 | `world/<name>/ledger.jsonl`（进库） |
| **核对器** | 只读。输入记录 + 活世界（或一份存档），输出偏差报告：(1) 自家实体往返——记录里的每个放置在地图上还在不在、方向与配方对不对；记录以外的玩家方实体按名字与位置聚成句；(2) 探针——研究进度、电网与缺电、矿区剩余（与上次相比耗了多少）、水与障碍；(3) 以后：契约流量对实测（第 2 项） | `src/fgen/world/`；记录在 `world/<name>/units/<unit>.json`（世界坐标下的放置、端口、契约；进库） |

规划 agent（第二轮）看到的只有核对器的输出、问题文件与蓝图库；它的产出是参数、判断题的答案和**请求**（"在站点 A 部署红瓶链 0.5/s"、"等 20 分钟再看"），不写坐标、不写生成器、不碰 RCON。

## 3. 限制与神力

限制（适度）：

- **研究是真研究**：不 `research_all`。实验室吃真瓶子，配方随科技解锁，研究进度是目标指标（holo 之前问过"目标用研究进度还是产率"——取研究进度）。
- **资源是真资源**：矿按地图生成，不画矿、不加无限矿；挖完就是挖完。
- **流程是真流程**：带、爪、电照常算；缺电就是缺电。
- 规划 agent 只能用**已解锁**的配方与实体（外层执行请求前核对 `force.recipes[...].enabled`）。

神力（只在外层，全部记账）：

- 建图与起服务器；清障（树、岩、悬崖；今天的 `real_map_prepare` 就是这么做的）；拍快照。
- 部署：蓝图幽灵 + 复活，建材凭空出现（`RconDeployer`，今天就是这样）。
- 开局手搓的那段用神力代替：研究 `automation`（组装机）等开局科技、首批燃煤（10C 的 `startup`）。
- 没有玩家在线时加速时间（`game.speed`）。
- 视情况更大：修地形、补料、重摆……记账即可。

## 4. 命令面（都在 `fgen world`）

| 命令 | 做什么 | 谁用 |
| --- | --- | --- |
| `fgen world new NAME [--seed N] [--map-gen FILE] [--port 34197]` | 建图（`ore-map-gen-settings.json` 为底，换种子）、起常驻服务器（LAN 可见、UDP 固定、自动存档 10 分钟）、写 `world.json` / `server.json`、账本第一行 | 外层 |
| `fgen world start NAME` / `stop NAME` | 从活存档重起 / `/quit` 保存并退出 | 外层 |
| `fgen world snapshot NAME` | `/server-save` 后把活存档拷到 `snapshots/<UTC>.zip`；测试与实测从这份开实例（`HeadlessServer(save=...)`） | 外层、测试 |
| `fgen world status NAME [--radius R] [--json]`、`fgen world status --save ZIP [--world NAME]` | 核对器：活世界，或一份存档上临时起一个实例（取测量锁） | 外层、规划 agent |
| `fgen world ledger NAME` | 打印账本 | 两者 |
| （第 1 项起）`fgen world god NAME deploy / research / ask ...` | 神力：部署站点（选矿 + 清障 + 建站 + 配方 + 起步燃料 + 研究入队，写 `units/`）、研究补队、在世界图上出选矿问题；每条记账（`god` 字段写用了哪种神力） | 外层 |
| （第二轮）`fgen world request NAME ...` / `apply` | 规划 agent 写请求，外层审过执行 | 分开 |

边界的实现不走权限系统，走命令面：`god` / `apply` 需要 `server.json` 里的 RCON 口令，规划 agent 的会话拿不到那个文件。

## 5. 分批

**第 0 项（本轮，只读）**：`world new/start/stop/snapshot/status/ledger`；核对器的 (1)(2)；`HeadlessServer` 加 `save=`（从存档起）、`run_save=` / `resume`（活存档原地）、`server_settings=`、`udp_port=`、`detach=`（不随父进程死、不注册 atexit）、`lock=False`（世界不占测量锁）。验证：(a) 新世界上 `status` 报自然状况（半径内各矿区与剩余、水、树石悬崖）与研究 0/N；(b) `saves` 分支的红瓶站存档上 `status --save` 以空记录对账，把整站报成"记录以外的实体"，按名字与位置成句；(c) headless 测试：部署一个小布局并写记录 → 零偏差；毁一个实体 → 一条缺失；多放一个 → 一条记录以外。

**第 1 项**：`god deploy`：用现有 `site` 流程（`ask site` → 答案 → `station_plan` → 路由 → 部署）在世界里放电厂 + 铁铜煤矿 + 冶炼 + 红瓶链 + 实验室，写 `units/` 与账本；开局科技用神力记账。holo 这时可以连进来看。

**第 2 项**：跑一段时间；核对器加契约流量对实测（`site_measure.run` 的统计口径，不加速或只在无人时加速）、剩矿与耗尽估计、电网负载、研究进度曲线。

**第二轮（不在本阶段开）**：规划 agent 的循环：读 `status` → 提请求 → 外层执行 → 再读。每步的机器时间预算等第 0、1 项跑过再定。

## 6. 验收

| 项 | 判据 |
| --- | --- |
| 0 | §5 的 (a)(b)(c)；`world status` 对活世界 ≤ 30 s（半径 300）；常驻服务器 holo 的客户端能连上（同版本 2.1.23 + Space Age 全套 mod）；`uv run pytest -m "not headless"` 全过、headless 新用例过 |
| 1 | 红瓶 0.5/s 站部署进世界后 `status` 零偏差；实验室在研究；账本上每条神力都有 |
| 2 | 核对器报的流量与 `site` 表同站点的实测口径一致（±5%）；矿区剩余随时间下降并与耗尽估计相符 |

## 7. 机器与约定

- **世界服务器不占测量锁**：`HeadlessServer(lock=False)`；"一次只有一个服务器"改为"一次只有一个**测量**服务器"（16 核跑两个 Factorio 没问题）。测量、`pytest -m headless`、`sweep --measure` 照旧排测量锁。
- UDP 34197 只开给 LAN（`ufw allow from <LAN-CIDR> to any port 34197 proto udp`）；RCON 仍只绑 127.0.0.1。
- 常驻进程是一个要维护的东西：崩了 `fgen world start NAME` 从活存档重起；自动存档 10 分钟兜底；`server.json` 的 pid 失效时 `status` 报"服务器不在"。
- 有玩家在线时不调 `game.speed`。
- `world/*/save.zip`、`snapshots/`、`server.json`、`work/` 进 `.gitignore`；`world.json`、`ledger.jsonl`、`units/` 进库（它们就是"记录"）。
- 世界上**不**调用 `runtime.prepare`（它 `research_all`）。

## 8. 非目标

玩家存档（holo 的老档）；虫子；多 surface / 星球；规划 agent 写生成器；按游戏规则造建材（建材凭空出现，记账）；蓝图库与求解器的改动（本阶段只消费它们）。

## 9. 第 2 项设计：规划 agent 自己读快照（2026-11-09，holo 定）

第 1 项收口时世界的样子：15 项红瓶科技研究完，实验室 `no_research_in_progress`，瓶子顶在带子上，全链停摆。第一稿设计是核对器加四句固定的话（流量、剩矿、电力、研究）并落一个样本文件；holo 两次拨正：(1) 这些游戏里随时读得到，不必落库；(2) "唯一的真实是地图存档，怎么读、读什么是设计问题——所有只读的东西都开放给规划 agent，它自己总结需要读什么"。于是改成下面这样。

### 9.1 原则

- **规划 agent 看到的永远是一份存档。** 它的问题（任意 Lua）在快照的一次性实例上跑，不碰活世界；实例里它写什么都无所谓，关掉就没了。神力边界因此不靠 Lua 白名单或静态过滤（靠不住），靠结构：活世界的 RCON 口令在 `server.json`，规划 agent 的会话拿不到。
- **读什么它自己总结。** 我们不预设句子；给的是工具（跑查询、返回 JSON、限输出大小）、起手示例（VERIFY §22 核对过的读法）与 Lua API 入口。它写出来好用的查询存成文件再按名字调，词汇从用法里长出来。
- **契约仍在我们手里。** 单元记录加 `meta.ports`（站点表 `ports` 列那张表每行加世界坐标与方向），`god deploy` 写；规划 agent 要把实测对契约就读这个文件。
- 不加常驻进程、不加样本文件（§9.3 第一稿作废）、不动 `game.speed`、不改求解器与 `site` 流程、不加规划层旋钮。

### 9.2 命令面

- `fgen world snapshot NAME` 照旧（活世界 `/server-save` 后复制到 `snapshots/<stamp>.zip`，记账）。
- `fgen world query NAME Q [Q ...] [--snapshot latest|new|PATH] [--arg k=v ...] [--max-bytes N] [--json]`：在一份快照的一次性实例上依次跑每个 Q，输出 JSON。Q 是 `world/NAME/queries/<q>.lua`、`config/queries/<q>.lua` 的名字或一个 `.lua` 路径；`--lua CODE` 跑一段内联 Lua。查询是一段返回 Lua 表的代码，`S`、`F`（surface、player force）与 `ARGS`（`--arg` 的键值）已就位；返回非表就包成 `{value=…}`。超过 `--max-bytes`（默认 256 KB）报错，让它在 Lua 里聚合。一次性实例排测量锁（一次一个测量服务器不变）；`--snapshot new` 先对活世界存一次。每次跑记一行 `query` 账（`by=planner`，不是神力）：快照、查询名、字节数、tick。
- 起手查询（`config/queries/`，都是 VERIFY §22 核对过的读法）：`flows`（流量统计的窗，物品与流体，产/耗）、`research`（研究表、当前进度、队列、研究室状态名、瓶子累计）、`power`（电网累计焦耳按实体名、缺电实体）、`ore`（区域内各资源的格数与余量、钻机的目标与余量）、`belts`（某范围内带子每线物品数，满线 = `belt_items_per_tile / belt_lanes`，常数由 Python 侧从种子注入 ARGS）、`entities`（区域内按名字计数）。规划 agent 的自己写的放 `world/NAME/queries/`，进库。
- `fgen world status` 保留：它是外层 agent 对**自己记录**的核对（缺失 / 变了 / 记录以外 + 自然探针），不是给规划 agent 的报告。

### 9.3 记录里的口

`UnitRecord.meta.ports`：每个有物料的口一行——`port`（`unit#k`）、`kind`、`material`、`role`、`lane`、`link`、输入的 `rate` / `min_rate`、输出的 `initial` / `depletion_s_lower_bound`、`tile`、`direction`。`god deploy` 从 `site.world(u).interfaces` 与 `site_sweep.ports(site)` 写。alpha 现有 11 条记录一次性回填：在快照的一次性实例上重跑 `station_plan`（契约速率只依赖产物、速率与参数，确定性），确定性家族的单元重生成后对齐记录的放置得到位姿，口随位姿；对不上的（求解器产物 `science`）只写速率，`tile` 为空并注明。回填改的是记录不是地图，不算神力，账本记 `records.ports`。

做下来（2026-11-09，`scripts/backfill_ports.py`，快照 20261108T161221Z）：重规划在同一张图上给出同样的单元名与链路；`science`（CP-SAT）居然原样重现，`labs`、两条炉排、两个分流、`power` 都对齐到了记录的位姿（电厂在重规划里锚到了别处，按布局对齐回来）；三个矿的单元**没有**原样重现（煤矿少了 3 格——holo 的手钻挖掉的；铁铜矿的钻机排法也随余量变了），它们只写速率，`tile` 为空并注明。分流器单元没有口（它不产不耗，站点表也不判它）。

### 9.4 验收（细化 §6 第 2 行）

- headless：平地站（`site_measure.flat_row` 的炉排，7.5 板/s）测一次 600 s 窗，同一实例上跑 `flows` 查询的 10 分钟窗，每种物料产/耗对实测 ±5%——证明的是这把尺子准（同一个计数器的两种取样），不是某句话对。做了：`tests/test_sim_site.py::test_flows_query_matches_measurement`，过。
- alpha 快照上 `fgen world query alpha flows research power ore belts entities` 都出 JSON，总耗时 ≤ 2 分钟（含起实例）。做了：六个查询各 17–60 ms，起实例约 30 s；`belts` 要 `--arg area=…`。
- `god deploy` 写出 `ports`（`god.unit_ports`，离线用例 `test_unit_ports_carry_contract_and_place`）；alpha 回填后 `status` 仍只报 holo 的那台钻机（记录的放置没动）。
- 第一稿里"矿点余量随时间下降与耗尽估计相符"、"自然差分区分新区块"两条不再是验收：余量与采掘速率都现读，差分与估计由规划 agent 自己写查询。

### 9.5 第二轮的两条（holo 2026-11-09，先记下）

- 规划 agent 一次任务里可以给求解器**多个**输入，不限一个。
- 它读世界只走快照；活世界的最小只读组（tick、在线）也不单开。

### 9.6 已核对与待核对

VERIFY §22：物品流量统计的窗可用；电网统计的 `get_flow_count` 量纲对不上，电力用累计值差分；`pipe.fluidbox` 读法报错待查；带子每线物品数、`is_chunk_generated`、钻机 `mining_target` 可用。
