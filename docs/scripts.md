# 命令与脚本地图

`fgen` 的子命令、它们写哪张表、要不要服务器、大致时长，以及阶段 9 之后每张表的去向。时长按 4 核容器、机器安静时；与别的求解或实测同时跑会翻倍（墙钟），游戏内按 tick 的实测不受影响。入口都在 `src/fgen/cli.py`；表生成器在 `src/fgen/gen/*_sweep.py` 与 `src/fgen/compare/`。

## 生成与检查（无服务器）

| 命令 | 做什么 | 模块 | 时长 |
| --- | --- | --- | --- |
| `fgen gen smelting --rate R [...]` | 冶炼列：ASCII + 契约 + predict + 蓝图 | `gen/smelting_row.py` | 毫秒 |
| `fgen gen mining --case NAME [...]` | 画好的矿区上铺钻机（锚定单元） | `gen/mining_patch.py`, `terrain/paint.py` | 毫秒 |
| `fgen gen direct-chain --recipe R --rate X [...]` | 直插链：周期求解 × k；`--prove` 证明最小；`--simulate` 顺带实测。随时可用 CP-SAT 走组合驱动（阶段 9 A：周期类型 × 子调色板级别并发，槽位 = 核数 ÷ 1.5，`FGEN_PORTFOLIO_CORES` 限核数） | `gen/direct_chain.py`, `gen/portfolio.py`, `solve/` | 秒到分（绿瓶默认参数 60 s 盒：首解约 4 s，总约 36 s / 6 核） |
| `fgen compare FILE [--procs N] [--only] [--rank] [--resume] [--suggest] [--memo]` | **阶段 9**：变体文件的每个成员并排生成（家族 `direct-chain` / `smelting` / `mining` / `site`），一张硬指标表 → `compare/<name>.{jsonl,md}`，含与上一张表的差异；默认不算建议、每个成员空备忘；`--resume` 续跑（`<name>.partial.jsonl`）。**F2**：成员字段 `max_area` / `max_period_area` / `max_machines` / `allowed_entities`（站点 `ore_budget`）是任务层约束，失败种类 `constraint` / `over-budget`；`--rank rate` 与按 `target_rate` 的扫给出"可行最大产率"一节；变体文件 `library_rerank: true` 时 `.md` 多"按新键重排旧解 vs 重解"一节。**10A**：直插链（CP-SAT）的面积预算进求解器（驱动的宽度上界），`maximize_rate: true` 是最大产率模式（"Maximized rate"一节，`exact` / `lower bound`） | `compare/` | 成员最慢者 × 成员数 ÷ 进程数 |
| `fgen compare FILE --choose NAME [--by] [--why]` | 把表里的一行（与 `asked_by.question`）写回变体文件的 `chosen`，重渲染 `.md` | `compare/` | 毫秒 |
| `fgen decode / encode / render / validate` | 蓝图字符串工具 | `blueprint/`, `layout/` | 毫秒 |
| `fgen draw IN... -o OUT.html\|.svg\|.png\|.gif [--check] [--seconds S]` | 画图：蓝图串、蓝图 JSON 或裁判提交（`fgen-kernel` 的 `run-*.json`，带进出口与电源）。HTML 一页多块、同一比例、悬停看实体设置；PNG/GIF 竖排叠放（要 `--extra draw`，Pillow），GIF 是示意动画（每条带按满带、按带速走，爪子按转速摆，速度从种子数据来；不是模拟，产率看裁判）；HAPI 能直接显示 PNG/GIF，显示不了 SVG。`--check` 把 `validate` 的违例标红（不标带子断头） | `layout/scene.py`（图元）、`svg.py`、`raster.py` | 毫秒；GIF 约 2 s |
| `fgen draw SUB.json --numbers DATA.json -o page.html\|.png` | 带数字的动画页：按情景（供料、电力、实测）切换，带上物品按流量的疏密走、按物料着色，机器框按状态着色、进度条按开工率，悬停看推演与实测的数字，可调速度。可选部分（旧数据文件照样能画）：顶上的产率尺（目标、裁判容差、模型区间、实测点、过不过）；逐实体的模型区间对实测（灰在区间里、粉低于、蓝高于，悬停有小尺）；斜线的"模型没把握"层；带子的差值着色（`lane_mode: diff`）。`.png` 出页面打开时的静态图（要 `--extra draw`）。数字文件的格式在 `layout/view.py`；流量模型的页与总览由 `scripts/experiments/flow_pages.py` 生成（读法见 `experiments/29-flow-model.md`"怎么读这些页"）；用现成零件算数字的试做版是 `scripts/experiments/view_data.py`（在 `fgen-kernel` 里跑） | `layout/view.py`、`raster.py` | 毫秒 |
| `fgen blueprint show SHA` / `ls [--family] [--recipe]` / `rerank --rank PRESET|rate [--family] [--recipe] [--max-area N] [--max-machines N] [--allowed a,b]` | **阶段 9 F1**：蓝图库：按 sha（前缀可）取回索引行与蓝图串；列出；把同一问题（家族 + 配方 + 产率）的所有解按另一个预设的项重排（库里的单元指标，不重解）。**F2**：按约束过滤（`--allowed` 读蓝图串里的实体），`--rank rate` 按配方跨产率排 | `blueprint/library.py` | 毫秒 |
| `fgen blueprint periods [--recipe R] [--rate X] [--rank PRESET] [--max-area N] [--max-machines N] [--allowed a,b]` / `tile PSHA (--rate X \| --k K)` | **阶段 9 F3**：周期级（最小单元）：`periods` 列库里的周期，给了 `--rate` 就按 k = ceil(X / 每周期产率) 算份数、去掉超过 `k_max`（一条带的道能承载的份数）的、单元指标按周期指标 × k 推出并按预设排；`tile` 把一个周期按 k 铺出蓝图串（过赢家过的检查），不重解、不写库 | `blueprint/library.py`、`gen/direct_chain.py`（`period_record` / `retile`） | 毫秒 |
| `uv run --extra solver fgen ask chain --recipe R --rate X [--params '{...}'] [--no-static] --out q.json` | 直插链的配方层问题（阶段 9 E1）：`plans()` 的每个周期类型（全名 / 基名、机器数、周期数 k、产率与富余、各带料与中间物占一道的比例、最短爪臂下界）、子调色板级别、可证的排除（吞吐、静态否定）、每种可用机器下的类型摘要（阶段 10 10E）；静态否定有确定性预算（超出的级别标 `unproven`，不算排除）；`--params` 是变体文件 `base` 那样的链参数。**问的是哪条链**（10G，盲测 B6）：链参数默认把机器能做的中间物全收进同一条链（化学包 = 7 段的整树链）；站点里要独立成链的中间物写进 `belt_inputs`（`--params '{"belt_inputs": ["engine-unit", "advanced-circuit"]}'`），再对每个中间物各问一次（`--recipe engine-unit --rate …`），规则见 `config/variants/README.md` 的 `site` 家族 | `gen/chain_facts.py`, `gen/direct_chain.py` | 无服务器；红瓶 1/s 约 0.3 s，绿瓶 0.5/s（电路板上带）的 28 个类型约 1 分钟，不上带约 3.5 分钟（静态否定，`--no-static` 跳过） |
| `uv run --extra solver fgen ask site --product P --rate X --out q.json [--params '{...}'] [--no-plan] [--radius R] [--snapshot-out T.json.gz] [--ore-budget RES=X,...]` | 站点判断题（选矿候选 + 事实、放置偏好）写成问题文件；**10C**：任何种子里有配方的产品都行，需求按配方算（种子里全部资源的 `ore_demand` + 冶炼列燃料 + 电厂燃料下界，是**下界**）；**10G**：再在默认矿区上按 `--params`（站点变体文件 `base` 里的 `SiteParams` 字段：`chains`、`power`、`water`、`headroom`…；不写时 `power: steam`、`water: pump`）把站点**规划一次**（不放置、不路由），写成 `planned`（各矿的契约、电厂台数与燃料契约、各链按什么产率解与 `blueprint_sha`）与每个候选的 `mining_at_planned`、`supplies`、到液体资源的距离对 `pipeline_extent`、`default_check`；需要的资源在半径里没有候选时写 `note` 并探出要用的半径（格式见 `config/decisions/README.md`）；**10-fixes3 C2**：`--radius` 默认 300，没给数时半径里缺某种需要的资源就在同一服务器上按探到的半径重拍（问题文件顶层 `snapshot` 记 `radius` / `grown_from` / `probed`），给了数就钉死（只写 `note`）；**C7**：顶层与每个候选的 `shore`（岸线事实）、`planned.power.anchor` / `water.anchor`；**C4**：`planned.fluid_networks`（每张管网的管子还能跨多少格）；`--no-plan` 跳过规划；`--ore-budget`（F2）把矿预算与它的判定写成问题的 `goal`；`--snapshot-out` 同时把快照写成文件（`compare` 的采矿 / 站点家族的 `terrain`） | `site/decide.py`, `cli.py`, `terrain/model.py` | 起一次服务器拍快照（盲测：半径 300 约 1.5 分钟；半径 600 那次 30 分钟，几乎全是离线算候选事实，10G 后离线部分 34 s，`docs/experiments/10-fixes2.md` §2.2）+ 规划一次（离线、锁外：红瓶 1/s 约 1 分钟（46 s）、蓝瓶 0.5/s 4–6 分钟（AM2 链 236 s，`10-fixes2.md` §2.1；AM3 / AM3 / AM2 链 364 s，`10-blind2-blue.md` 第 9 步），链的求解占大头；`--no-plan` 的帮助串与 `config/decisions/README.md` 用同一组数） |

## 特征化表（`characterization/`，回归用；`--measure` 需服务器）

| 命令 | 表 | 不带 `--measure` | 带 `--measure` | 去向（阶段 9） |
| --- | --- | --- | --- | --- |
| `fgen sweep smelting` | `smelting_row` | 秒 | 约 2 分钟 | **保留**（回归）；冶炼列参数的选择用 `compare` 的 `smelting` 家族 |
| `fgen sweep mining [--real-map]` | `mining_patch` | 秒 | 30 s（画矿）/ 15 s（真实地图） | **保留**（回归）；采矿参数的选择用 `compare` 的 `mining` 家族（快照文件 + `decide.patch_id`） |
| `fgen sweep direct-chain` | `direct_chain` | 约 30 分钟（绿瓶证明） | +实测 | **保留**；prove 行是"周期不变"的裁判；链参数的选择用 `compare` 的 `direct-chain` 家族 |
| `fgen sweep fluid` | `fluid_chain` | 约 7 分钟 | +实测 | **保留**（回归） |
| `fgen sweep palette` | `palette` | 约 40 分钟（两行证明） | 约 40 分钟 | **保留**（回归）；随时可用行按 §7 新口径对照 |
| `fgen sweep solver-time [--only] [--procs 1,4]` | `solver_time` | 10–40 分钟 | 不实测 | **保留**；任务 A、C 的时间口径表（`*-portfolio` 行的 `procs` 是组合驱动的槽位数） |
| `fgen sweep site [--real-map] [--only] [--decisions] [--rates] [--keep-save]` | `site` | 秒（flat） | 约 25 分钟（全场景） | **实测回归表保留**；规划部分已并入 `compare` 的 `site` 家族（变体 = 答案文件 × 链参数，行名 `@name` 保留，`--measure` 走同一条真实地图流程）：新的站点选择开变体文件，不再加 `--decisions` 场景 |

`fgen compare` 与上表每个 `fgen sweep` 都把各行的**全部**可行解写进蓝图库 `blueprints/`（直插链：求解器的全部候选与旁路记录、组合驱动每个成员——输了的、被取消的——报告过的周期；其余家族：行的单元；站点：站点与其中各链的解），表写完后按表里 `measured.blueprint_sha` 补实测；`--library DIR`（或 `$FGEN_LIBRARY`）换目录，`--no-library` 不写。`compare` 的 `.md` 成员表多一列 `in library`（该行进库的蓝图数）；特征化表的字节不变。 **F3**：直插链的每个解同时记它的周期到 `blueprints/period/<psha>.json` 与 `blueprints/periods.jsonl`（`psha` = 铺 1 份的 `blueprint_sha`，k = 1 的单元与周期同 sha），单元行加 `period_sha`；旧行在表重跑时补上。

特征化表的键是 `params`，行有 `measured` 就是回归数据：**只由 sweep 生成，不手改**。`compare/` 的表是对照用的、按变体名；两者不混。去向（任务 B 定）：sweep 模块都不并入 `compare`——它们回答"改了代码有没有退化"，键是 `params`、行集合固定；`compare` 回答"这次选哪个"，行集合由变体文件决定。站点表的规划部分是唯一的重叠，已由 `site` 家族承担。

## 实机检查与实测

| 命令 | 做什么 | 时长 |
| --- | --- | --- |
| `fgen verify [--ids]` | `docs/VERIFY.md` 的实机检查，JSON 一行一项 | 约 15 s |
| `fgen gen direct-chain ... --simulate [--keep-save LABEL]` | 单元实测；`--keep-save` 把存档留下 | 分钟 |
| `fgen sweep ... --measure` | 见上表 | 见上表 |
| `fgen compare FILE --measure TOP_K [--attach PORT]` | 全部成员生成完后实测前 k 名（一个服务器；站点家族用矿图）；决赛前的离线重生成在服务器锁外，锁只在服务器起着的那段（下面"服务器锁"） | 每个成员一次实测（站点同 `sweep site --real-map` 的一行：重新规划 + 路由 + 部署 + 实测，规划与路由的时长同生成）；站点**生成**本身（规划 + 路由，每个成员）：红瓶 1/s 约 95 s，蓝瓶 0.5/s 15–28 分钟（盲测 B11，`compare/blind-*-site`，见 `config/variants/README.md`） |
| `fgen sweep direct-chain\|fluid\|palette --measure --measure-missing` | 已有同一蓝图（按 `blueprint_sha`）实测的行保留，只测其余（换解后补测用） | 按缺的行数 |
| `uv run --extra solver pytest -m "not headless"` | 不起服务器的全量测试 | 约 12–15 分钟 |
| `uv run --extra solver pytest -m headless` | 需要二进制 | 约 3–5 分钟 |

**服务器锁**（一台机器一次只能有一个 Factorio 服务器；10-fixes3 C1 / C5）：`HeadlessServer.start()` 自己取 `.fgen-server.lock`（`flock`；路径 `$FGEN_SERVER_LOCK`，默认主检出根目录下的那个文件，worktree 里也指向它；空串不锁），`stop()` 放。所以上表的命令**直接跑，不要包 `flock`**：锁只盖住服务器真在跑的那段——`compare --measure` 决赛前在本进程里的离线重生成（蓝瓶一个成员约 20 分钟）、`ask site` 的候选事实（34 s）与规划（1–6 分钟）都在锁外，别人这段时间能用服务器。拿不到锁时打一行 "waiting for the server lock …" 然后阻塞等。要手工排队时不要写 `flock LOCK -c '<字符串>'`（隔离会话的命令检查拒绝），把命令写进脚本文件 `flock LOCK bash script.sh`——里面起的服务器识别到锁已在手，不会等自己。`--attach PORT` 复用别人的服务器时不取锁。

## 世界（阶段 11，持久地图；`world/<name>/`）

| 命令 | 做什么 | 模块 | 时长 |
| --- | --- | --- | --- |
| `fgen world new NAME [--seed N] [--map-gen FILE] [--port 34197] [--save ZIP]` | 建世界目录（`world.json`、账本）、生成地图（或从 `--save` 起）、起长驻服务器：LAN 可见、游戏端口钉 udp/34197、RCON 只听本机（口令在 gitignore 的 `server.json`）、不拿测量锁、脱离会话；神力"生成地图"记账 | `world/run.py`, `world/state.py` | 约 2 s |
| `fgen world start / stop / snapshot / ledger / ls [NAME]` | 起 / 停（`/quit` 存档）/ 存一次并复制到 `snapshots/<stamp>.zip` / 打印账本 / 列世界与运行状态；每个动作一行账 | `world/run.py` | 秒 |
| `fgen world pause NAME` | 回合之间停住世界的钟（plan-phase13 §2.4）：RCON 置 `game.tick_paused = true`，一行 `pause` 账（`by=outer`，`tick`，`god="game.tick_paused"`）；已暂停时不写账。暂停中 RCON、`/server-save`、快照照常，暂停随存档保存（停起后仍暂停），`run.instance` 开快照后自动复位（只动实例）；`status` 的第一句带 `paused` / `running`（VERIFY §23） | `world/run.py` `pause`, `world/probe.py` `overview` | 秒 |
| `fgen world resume NAME` | 复位 `game.tick_paused`，一行 `resume` 账（同上字段）；已在跑时不写账 | `world/run.py` `resume` | 秒 |
| `fgen world status NAME [--radius 300] [--json]` | 只读核对：记录的单元逐个回读（缺失 / 变了 / 记录以外的簇）+ 研究、电网、研究室、自然（矿块与上次之差、障碍）探针，输出句子；记一行 `reader` 账 | `world/reconcile.py`, `world/probe.py` | 新世界半径 300 约 1 s（预算 30 s） |
| `fgen world ports NAME [--json]` | 只读（plan-phase17 §2.2）：从记录列出后来的站能接的东西——空着的出口（`supplies`，还能给的 `free`）、没人送料的进口（`deliver`，`accepts`）、电厂（容量、按账已用、空余；接电网用 `grid`）、每份记录的电杆口（`grid_at`），每行带记录名#口、物料、坐标、所在电网；与问题文件的 `spare_ports` / `free_inputs` / `plants` 同源（`god.open_ports`） | `world/god.py` `open_ports` | 瞬时 |
| `fgen world readout NAME [--json]` | 只读（plan-phase18 §1.1）：每次部署的站点记录里每条物品链接的带子读数——两端曼哈顿距离、路径长（地面带 + 地下跨过的格）、绕行比（(路径 + 1) / 曼哈顿，直线 1.0；侧向汇入的链接可以略小于 1）、拐弯、地下对数、地下跨过别的东西的次数（含世界里别的站）、与别的带（含别的站）并排的格数；按站分短链（≤ 32 格）/ 长链汇总，列最绕的短链 | `site/readout.py` | 秒 |
| `fgen world status --save ZIP [NAME] [--radius R]` | 同上，但在一次性实例上对任意存档对账（给了 NAME 用它的记录，否则空记录），不写任何东西 | 同上 | 约 2 s（含起实例） |
| `uv run --extra solver fgen world god NAME deploy [--product P] [--rate X] [--decisions FILE] [--params JSON] [--lab JSON] [--station NAME] [--packs A,B] [--anchor MAT:SPARE[:RESERVE] ...] [--buffer MAT[:GROW] ...] [--mine MAT ...] [--block MAT ...] [--outlet PORTS] [--from MAT=RECORD#PORT ...] [--radius 150] [--margin 45] [--window 7200] [--trigger] [--dry-run] [--json]` | 神力部署（第 1 项）：按配方算每种矿的需求 → 在世界自己的地图上选矿、生成区块、清障（`deploy.prepare`）→ `station_plan`（蒸汽电厂、海水泵、**研究室组**代替计数汇）→ 放置与路由 → 挡路的剧情道具清掉（坠毁飞船，`deploy.props`）→ 解锁布局用到的配方（`deploy.recipes`）→ 一张蓝图建站（`deploy.build`）→ 锅炉起步燃料（`deploy.fuel`）→ 写 `units/<unit>.json` + `units/routes.json` → 只吃该瓶的科技按先决顺序入队（`research.queue`，不算神力）；`--trigger` 先把触发型先决科技标为已研究（`deploy.technologies`，神力）。留下任何夹具就拒绝；世界里已有单元时必须 `--station NAME`，记录名变成 `<station>.<unit>`。`--dry-run` 只规划、路由并打印渲染（清障仍发生并记账）。`--packs A,B`（plan-phase12）：研究室的科技要几种瓶就列几种（产品在内），科技按"配料恰为这组瓶"筛，其余瓶按科技的配比在站内自产（`StationSpec.co_products`，各自一条链接到研究室组的第二条带）。`--anchor MAT:SPARE[:RESERVE]`（plan-phase13 §2.1）：该物料经一个锚点单元出站（`gen/anchor.py`，优先分流器级联），前几个口接本站消费者、SPARE 个口留空，生产者按消费者之和加 RESERVE 定尺寸；记录 `meta.ports` 里空口带 `spare: true`、`free`（还能给的速率）、`linked_to: null`。`--from MAT=RECORD#PORT`：该物料从已部署记录的空口取（`god.resolve_supplies` → `record_unit` 把记录重建成固定端进 `SitePlan.fixed`，不重放不重建），消费者之和超过口的 `free` 在放置前就拒（`ContractUnmet`）；建成后旧记录的该口写 `linked_to`、兄弟空口的 `free` 扣减，账 `deploy.link`（神力）。请求规格里对应字段 `anchors: {MAT: {spare, reserve}}`、`supplies: {MAT: "RECORD#PORT"}`。`--outlet PORTS`（plan-phase15 §2.1）：出口站——产品可以是本站能产的任何固体（采的、炼的、链做的），不建研究室、不读科技、不排研究，产品经锚点的 PORTS 个空口离站（请求规格 `outlet: {ports: N}`；`site_sweep.OutletSpec`），后来的站用 `--from` 接。`--lab '{"feed": "chain"}'`（plan-phase13 §2.2）：研究室串联——链首从带子上料，后面的台靠爪子传瓶，三种瓶时第三条带走链首西侧（只能一条链）；链长 `lab_bank.chain_len` 按爪子吞吐与各瓶每台速率算（VERIFY §24） | `world/god.py`, `gen/lab_bank.py`, `gen/anchor.py`, `gen/site_sweep.py` `take_product` | 红瓶 0.5/s 约 1–2 分钟（CP-SAT）|
| `fgen world god NAME research [--product P] [--packs A,B] [--trigger]` | 把该瓶（或这组瓶）的科技再入队（队列容量有限，先进 7 项；幂等） | `world/god.py` `research` | 秒 |
| `fgen world god NAME ask [--product P] [--rate X] [--params JSON] [--radius 150] [--out FILE]` | `ask site` 的问题文件，但在**世界自己的地图**上（`ask site` 起的是同设置的新图）；默认写 `world/NAME/decisions/questions-<product>-<rate>.json`，答案文件给 `deploy --decisions` | `world/god.py` `write_questions`, `cli.questions_for` | 约 1 分钟（含规划一次） |
| `fgen world query NAME [Q ...] [--snapshot latest\|new\|PATH] [--arg K=V ...] [--lua CODE] [--max-bytes N] [--json]` | 规划 agent 读世界的唯一口（第 2 项，plan §9）：在一份快照的一次性实例上依次跑每个查询（`world/NAME/queries/<Q>.lua`、`config/queries/<Q>.lua` 或 `.lua` 路径；一段返回表的 Lua，`S`/`F`/`ARGS` 就位），输出 JSON；不带 Q 列出可用查询与说明；不碰活世界；超过 `--max-bytes` 报错；每次一行 `query` 账（`by=planner`，不是神力）。起手查询见 `config/queries/README.md` | `world/query.py`, `config/queries/` | 起实例约 30 s + 每个查询几十 ms |
| `uv run --extra solver fgen world ask NAME --product P --rate X [--packs A,B] [--params JSON] [--radius 150] [--snapshot latest\|PATH] [--out FILE]` | 规划 agent 的选矿问题（第二轮，plan-phase12 §6）：与 `god ask` 同一份问题文件，但在**快照的一次性实例**上出，不碰活世界；写 `world/NAME/decisions/questions-P-X.json`，账 `ask`（`by=planner`，不算神力） | `world/god.py` `write_questions`, `cli._world_ask` | 约 1 分钟（含起实例与规划一次） |
| `fgen world request NAME [ID] [--json]` | 列请求（编号、种类、裁决）或打印一份请求与它的结果 | `world/request.py` | 秒 |
| `fgen blueprint plans [--recipe P]` / `fgen blueprint plan SHA [--string]` | 站点记录（plan-phase14 §3.1）：世界里每次规划（`plan`、`deploy`，成功或失败）写一份到 `blueprints/plan/<sha>.json`（给规划 agent：规格、硬指标、单元、口、链接、用时）+ `<sha>.site.json.gz`（给算法：放置的单元与接口、链接、路由，可不经求解重建 `Site` / `Connection`）+ 索引 `blueprints/plans.jsonl`；sha 是所建实体布局的 `blueprint_sha`（与账本 `deploy.build` 的相同）。`--string` 导出蓝图串。请求里 `deploy` 条目写 `blueprint: SHA` 就照记录建，不重新规划（先按现在的地图核对，再清障）；`plan` / `deploy` 规格写 `base: SHA` + `release: {units, links}` 在一份记录（成功或失败）的基础上再规划（§3.3：没放开的单元不重放，两端没动的链接不重铺；结果带 `pin`） | `blueprint/siterecord.py`, `blueprint/objjson.py`, `site/pin.py`, `world/god.py`, `world/request.py` | 即时；从记录部署蓝站约 40 s |
| `fgen notes ls\|search\|show\|add\|set [WORDS…] --world NAME \| --general \| --scaffold [--kind K] [--topic T] [--request N] [--status S\|all] [--full] [--title T --body TEXT --slug S --by WHO] [--resolution TEXT]` | 规划 agent 的记事簿：本世界条目 `world/NAME/notes/`（`fact` / `action` / `lesson`）、通用教训 `config/planner-notes/`（规划 agent 提 `proposed`，外层审成 `accepted` / `rejected`）、脚手架建议 `docs/scaffold-requests/`（`open` → `done` / `declined` / `deferred`，`resolution` 写提交或理由）；一条一个 `NNN[-slug].md`，头部 `key: value`；`search` 要求每个词都出现，默认只列各库的有效状态；无服务器、不记账 | `world/notes.py` | 即时 |
| `uv run --extra solver fgen world apply NAME ID [--refuse K:REASON ...] [--grant K:TEXT ...] [--only k,k] [--no-snapshot] [--no-pause]` | 外层对一份请求的裁决与执行（plan-phase12 §3）：`plan` 在快照实例上逐组 `deploy --dry-run`（临时世界收它的账）；`deploy` / `research` / `wait` / `snapshot` / `query` 在活世界或最新快照上做；`research` 带 `until_done` 时同一条里等待并补队列（队列剩 `QUEUE_LOW` 项就补，`done` / `blocked` / `max_ticks` 三种结束，一行 `wait` 账加每次补队一行 `research.queue`）；`other` 不自动执行，必须 `--grant` 或 `--refuse`；条目执行完后无人在线就暂停世界（`--no-pause` 关掉；`wait` 开头先复位、结束无人在线再暂停，有人在线不暂停不提速），然后拍快照；写 `requests/ID.result.json`（含 `paused`），账 `request`（`by=planner:ID`）、`judge`、执行产生的神力行都带 `request` 字段 | `world/request.py` | `plan` 每组约 1 分钟；`deploy` 1–2 分钟；`wait` 看提速 |
| `uv run --extra solver fgen world do NAME FILE [--rehearse [--snapshot latest\|new\|PATH]] [--no-snapshot] [--no-pause]` | 直接游玩（plan-phase16）：FILE 里的条目记成下一份请求并立即以玩家身份执行（账 `by: player`，`done` 代替 `judge`）。`--rehearse`（plan-phase17 §2.1）：同样的条目在拷贝上跑——`.cache/rehearse/<name>-<stamp>/` 放世界目录的已提交部分、快照（默认最新）当活存档、蓝图库的拷贝（`$FGEN_LIBRARY` 指过去），起一个服务器写进拷贝的 `server.json`，执行完停掉；结果文件与账都在拷贝里，活世界、仓库里的世界目录与库都不动。条目种类 `lua`（一段 Lua，`rcon.print` 的输出回到结果）只在彩排里能跑，用来验证下游（往车厢塞矿等） | `world/request.py` `do`, `world/rehearse.py` | 彩排起服务器约 2 s + 条目本身 |
| `uv run --extra solver python scripts/backfill_ports.py NAME [--write]` | 一次性：给部署在记录带口之前的站补 `meta.ports`——在最新快照的一次性实例上重跑规划，`find_pose` 把重生成的单元对齐到记录的放置，口随位姿；对不上的只写速率。`--write` 才改记录并记一行 `records.ports`（不是神力） | `scripts/backfill_ports.py`, `world/god.py` `unit_ports`, `layout/transform.py` `find_pose` | 约 1.5 分钟（含 CP-SAT） |

## 脚本（`bin/`、`scripts/`）

| 脚本 | 做什么 |
| --- | --- |
| `bin/headless.sh install \| dump \| path` | 下载 headless（钉版本）、按 `FGEN_MODS` 导出 `data-raw-dump.json` |
| `bin/publish-save.sh SAVE.zip [msg]` | 把存档推到孤儿分支 `saves`（主分支不进存档） |
| `scripts/extract_seed.py DUMP VERSION [mods]` | 从 dump 重新生成种子数据（加原型改 `ADD` 表） |
| `scripts/probe_rails.py` | 实测轨道件的端点与占地，写 `src/fgen/data/seed/rails.json`（阶段 20，VERIFY §36） |
| `scripts/verify_rail_route.py` | 平地上建四种带弯道的往返线、放车跑，核对 `gen/rail_route` |
| `.claude/hooks/session-start.sh` | 云端会话启动：`uv sync`、装 headless、导出 dump |

## 目录

| 目录 | 内容 | 进仓库？ |
| --- | --- | --- |
| `characterization/` | 回归表（`params` 为键，含实测） | 是，只由 sweep 生成 |
| `compare/` | 对照表（变体名为键，硬指标；`*.partial.jsonl` 是未完成的运行） | 支撑了某个已提交选择的表进；草稿表与 partial 不进 |
| `blueprints/` | 蓝图库（F1）：`<family>/<sha>.txt` + `index.jsonl`（每个 sha 一行：问题、参数、类型 / 级别、预设与指标、实测摘要、来源、F3 的 `period_sha`）；周期（F3）：`period/<psha>.json`（周期本身 + 重铺用的计划字段）+ `periods.jsonl`（每周期一行：类型、每周期产率、`k_max`、进出料、铺 1 份的指标、由它铺出的单元、来源） | 是，只由 `compare` / `sweep` 写；与它所依据的表同一提交进 |
| `config/terrain/` | 地形快照（`fgen ask site --snapshot-out`，`compare` 的 `terrain`） | 支撑了已提交选择的进 |
| `config/decisions/` | 站点判断题的答案文件（`@name`） | 是 |
| `config/variants/` | 变体文件（`fgen compare` 的输入） | 是 |
| `docs/experiments/` | 每个任务的实验记录（迭代、失败、统计） | 是 |
| `docs/plan-phase*.md` | 任务书 | 是 |
| `saves/` | 存档 | 否（`saves` 分支） |
| `world/<name>/` | 持久世界（阶段 11）：`world.json`、`ledger.jsonl`、`units/`、`nature.json` 进；`save.zip`、`snapshots/`、`server.json`、`work/` 不进 | 部分（见左） |
