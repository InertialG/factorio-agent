# 变体文件与对照表（阶段 9 任务 B）

模型可靠的长处不是想出一个新排法，而是**同时开几条路、按硬指标并排看、选一个**。这个目录把每一次这样的选择写成一份**变体文件**；`fgen compare` 把文件里的每个成员各放一个进程、各给各的预算去生成，写出一张只含硬指标的表到 `compare/<name>.{jsonl,md}`。凡是进仓库的选择（钉住的参数、答案文件、任务书里的"取 X"），都要指向它所依据的那一行（`compare/<name>.jsonl` 的 `variant` 与 `blueprint_sha`），不能凭记忆钉。

```sh
uv run --extra solver fgen compare config/variants/circuit-smoke.json            # 穷尽后端，秒级，演示用
uv run --extra solver fgen compare config/variants/mining-smoke.json             # 采矿家族，画好的矿区，毫秒级
uv run fgen compare config/variants/knobs-smoke.json --procs 1                   # F2 两个旋钮：约束的过滤与失败、产率扫，秒级
uv run --extra solver fgen compare config/variants/green-chain.json --procs 4     # 绿瓶链：当年手钉 GREEN_CHAIN 回答的那道题
uv run --extra solver fgen compare config/variants/green-site.json --procs 2      # 站点家族：答案文件 × 链参数（要地形快照，见下）
uv run --extra solver fgen compare FILE --only a,b --rank cheap --out-dir /tmp/x # 只跑几个成员、换排序、换输出目录
uv run --extra solver fgen compare FILE --resume                                 # 中断后续跑：同名同参数的行不再生成
uv run --extra solver fgen compare FILE --measure 2                              # 决赛：全部生成完后只实测排名前 2 的成员
uv run fgen compare FILE --choose NAME --by WHO --why "一句话"                    # 把选中的行写回变体文件的 chosen
```

退出码：0 有可行成员；2 一个都不可行；1 文件错 / `--choose` 的行不存在或不可行。进度一行一个成员打到 stderr（并行时按完成顺序），失败行带失败种类。

## 文件格式

```json
{
  "name": "green-chain",
  "family": "direct-chain",
  "base": {"recipe": "logistic-science-pack", "target_rate": 0.5, "backend": "cpsat", "time_limit": 60},
  "variants": [
    {"name": "pinned-4b", "params": {"palette": "given", "intermediates": "lane"}, "note": "为什么试它"}
  ],
  "grid": {"palette": ["full", "given"], "intermediates": ["lane", "auto"]},
  "rank": "compact",
  "asked_by": {"who": "claude-…", "date": "2026-10-30", "question": "这组变体要回答什么"}
}
```

- `family`（`fgen.compare.families`）：
  - `direct-chain`（`DirectChainParams`）、`smelting`（`SmeltingRowParams`）；
  - `mining`（`MiningPatchParams`），输入 `terrain` 与 `patch`：`terrain` 是地形快照文件（`fgen ask site --snapshot-out F.json.gz` 写，按清障后读，同判断题）或 `painted:<case>`（`fgen sweep mining` 的画矿用例）；`patch` 是候选 id（`decide.patch_id`，如 `iron-ore@(-66,35)`），不写取默认（最近的候选；画矿用例取画的那块）。`resource` 跟着矿区走。
  - `site`（`SiteParams`：`product`、`rate`、`resources` 要开矿的资源、`chains` 每种产品的直插链参数覆盖、`mining` 矿机参数覆盖、`window_s` 不枯竭窗口，默认实测的基础窗口 600 s；`headroom`（10G，盲测 B12）产率余量：顶层链按 `rate × (1 + headroom)` 定规模、上游按契约跟着走，与电厂 `SteamPowerParams.headroom` 同义，默认 0 = 正好按 `rate`，行名与 `rate` 仍是目标，盲测里写 `rate: 0.55` 的那一行可以写成 `rate: 0.5, headroom: 0.1`）、`power` 电从哪来：`fixture` 夹具（默认，10C 之前的行为）/ `steam` 蒸汽电厂锚在离燃料矿区最近的岸线，燃料按供料规则供，要开燃料矿就把它的资源写进 `resources`，见 `red-site-power.json`）、`water` 岸上的液体（水）从哪来：`fixture` 液体夹具（默认，10D 之前的行为）/ `pump` 海水泵单元锚在用水者上游锚定单元（矿区、油田）最近的岸线（10D，见 `blue-site.json`）；一种液体多个消费者走同一张管网（路由器并网），一种冶炼产物超过一列的上限时按精确装箱开几列（10D），输入 `terrain` 与 `decisions`（`config/decisions/` 的答案文件，`null` = 默认答案）。行就是 `fgen sweep site` 的特征化行（离线规划 + 路由），行名 `case` 保留 `<case>@<答案名>` 的约定（`green-science-0.5@haiku-green`）。
    - **站点里哪些东西是独立的链**（10G，盲测 B6）：一条链的参数决定它自己做哪些中间物——`direct_chain.tree` 把链的机器能做的配料（任意深度，液体除外）全收进同一条链，**`belt_inputs` 里的物料除外**；链外的每种输入按 `site_sweep.supplier_family` 各配一个供料单元：资源的产物 → 矿 / 油田（资源要在 `resources` 里），炉子能炼的 → 冶炼列，组装机能做的 → 另一条链（`chains` 里同名产品的参数，没写取默认）。所以要让化学包站里引擎、高级电路各是一条链，化学包的链参数写 `"belt_inputs": ["engine-unit", "advanced-circuit"]`；`fgen ask chain` 要问的是同一条链，`--params '{"belt_inputs": [...]}'` 同样写（盲测里不写时问的是 7 段的整树链，最少 39 台 AM1，白跑 3 分钟）。
    - **站点按自己的产率重解每条链**（盲测 B13）：顶层链按 `rate`（10G：× (1 + `headroom`)），中间物的链按它的消费者契约之和（上游链取整到整台机器之后的 `MinRate`），供料单元同样按契约。所以链表（`direct-chain` 家族）里的周期类型名只在它解的那个产率上存在：站点变体的 `chains` 钉机器、`belt_inputs` 这类参数，不钉 `members` / `period_types`（换个产率名字就不在 `plans()` 里，直接报错）。站点里实际用了哪条链，看站点行的 `site.chains`（每条链的类型与 `blueprint_sha`，10G B4），那个 sha 在蓝图库里能 `fgen blueprint show`。
    - **时长**（盲测 B11，墙钟，`--procs 1`、`FGEN_PORTFOLIO_CORES=4`）：红瓶 1/s 整站每个成员约 95 s（`compare/blind-red-site`；离线只做 `station_plan`、不放置不路由是 91 s，`10-fixes2.md` §0，所以几乎全是链的求解）；蓝瓶 0.5/s 整站每个成员 15–28 分钟（`compare/blind-blue-site`：920 / 1163 / 1675 s，大头是路由——默认答案那行 1675 s 是硫的带搜了 40 万次扩展后放弃）。按 4 核同时只跑一个成员估；一张三成员的蓝瓶站点表约一小时。
- `base`：所有成员共用的参数（与输入）；`variants[].params` 与 `grid` 是在它上面的覆盖。字段名必须是该参数 dataclass 的字段或该家族的输入，写错直接报错（否则一个错字就是一个默认值，表就白跑了）；JSON 列表在元组字段上自动变元组。
- `grid`：笛卡尔积，成员名由取值拼成（`intermediates=lane;palette=full`）。长取值（一组链参数、一个答案文件路径）写成 `{"name": "pinned-4b", "value": {...}}`，成员名用 `name`。`variants` 与 `grid` 可以同时给。
- `rank`：`compact` / `cheap` / `simple` 用该预设的词典序项（`fgen.solve.preset.PRESETS`）比周期指标；没有周期的家族只比面积；`fewest`（单元级预设，`UNIT_PRESETS`：机器数、面积、杆、爪）比**整个单元**（直插链：机器数 + 周期项 × 周期数 k；别的家族：机器数 + 该家族的面积等），跨周期类型的成员用它比才公平；`first` 比到首个周期的秒数；`rate`（阶段 9 F2）= 预测产率大者先（`predicted.throughput`），平手按 `fewest` 的项——产率作目标项时配合按 `target_rate` 的扫（见下）。只是排序，硬约束不变。

### 直插链的成员字段（阶段 9 E1）

`direct-chain` 家族的成员可以直接点名周期类型与子调色板级别（`DirectChainParams` 的字段，`base` / `params` / `grid` 里都能写）。**都不写时与之前逐位相同**（同一组成员、同一个赢家、同一个放置）；写了才过滤。名字从 `fgen ask chain` 的问题文件来（`types[].type` / `types[].base`），不手编。

- **周期类型的命名**：`"<各段机器数> x<k>"` 是**基名**（`type_base`），段的顺序是中间物在前、最终配方在后（与 `ratio` 相同，如 `"3:2 x1"`、`"1:5 x2"`、`"1:1:1:6 x2"`）；**全名**（`type_name`）再加种类：直插型 `" direct"`（`"3:2 x1 direct"`），上道型 `" lanes=<物品>+<物品>"`（上道的中间物，按规格里的顺序：`"1:1:1:6 x1 lanes=inserter+transport-belt"`）。全名在 `plans()` 里唯一；基名选中同配比同周期数的所有种类（绿瓶 0.5/s 的 `"1:1:1:6 x1"` = 两种上道型）。
- `period_types`：只开这些类型（全名或基名的列表）；空 = 全部。写了 `plans()` 里没有的名字直接报错（列出可选的名字）。
- `levels`：只开这些级别（`reach` / `no-underground` / `full`，任务 A 的三级）；空 = 全部。规格相同被合并的级别（给定调色板时三级是同一个规格，合并为 `full`）用任何一个被合并的名字都选得中它。
- `members`：精确的成员列表，每项 `"<类型> <级别>"`（类型可写全名或基名，如 `"1:5 x2 reach"`、`"1:10 x1 lanes=iron-gear-wheel full"`）；空 = 全部。三个字段同时写时取交集。
- `type_rank`：类型之间怎么比。`"plans"`（默认，任务 A 的行为）= `plans()` 序里最早有解的类型，类型内按 `preset` 的键；写一个单元级预设（`fewest`，或 `compact` / `cheap` / `simple` 的单元版）= 每个选中的类型都跑，按**单元**的键（`unit_metrics`：机器数从放置里类型属于 `MACHINE_TYPES` 的实体数出来、周期项 × k、成本按精确分数）取最小者，平手按 `plans()` 序、再按周期键、再取更全的级别。`fewest` 以机器数开头，所以已有解的单元机器更少时，机器更多的成员按结论取消（不按时间）；其余预设不取消任何成员（总墙钟 = 最慢的成员）。
- 只有组合驱动（`backend="cpsat"`、`prove=false`）跑子调色板级别；顺序驱动（证明驱动、穷尽后端、手写基线）只跑 `full`，选了别的级别而没选 `full` 的类型记一行"需要组合驱动"并跳过。`period_types` 与 `type_rank` 两种驱动都认。
- 行里记了用的是哪个：`period.type`、`period.level`（单元 meta 的 `period_type`、`level`），`.md` 的 "type / level" 列；单元级的项在 `period.unit_metrics`。这些字段取默认值时不写进行的 `params`（旧表的参数键不变）。

```json
{
  "name": "red-split",
  "family": "direct-chain",
  "base": {"recipe": "automation-science-pack", "target_rate": 1.0, "backend": "cpsat", "time_limit": 60},
  "variants": [
    {"name": "split-reach", "params": {"members": ["1:5 x2 reach"]}, "note": "一句理由（为什么限制成这样）"},
    {"name": "open-fewest", "params": {"type_rank": "fewest"}, "note": "放开成员：全类型、全级别"}
  ],
  "rank": "fewest"
}
```

### 两个外部旋钮：约束与目标（阶段 9 F2）

任务层的约束是成员字段（`base` / `params` / `grid` 里都能写），**不写 = 之前的行为**（取默认值时不进行的 `params`，旧表的键不变）。约束不满足时行是 `infeasible`，失败种类说清楚是哪一种，从不默默放宽：

- `max_area`（单元面积 = 周期面积 × k，周期盒；布局外框不会超过它）、`max_period_area`（周期面积）：**CP-SAT 后端（阶段 10 10A）**下预算进求解器：周期上界 `min(max_period_area, max_area // k)` 是两个驱动每个高度 `h` 的宽度上界 `cap // h`（`cheap` / `simple` 也被截住），驱动的确定性预算只花在预算内的宽度上；一个周期都没有时，每个（高度，骨架）都关闭 → `constraint`（"proven: no N-machine period of at most C tiles"，任何预设），否则 → `over-budget`（盒子用完，未证明没有）。不设预算时求解器的每一行与之前相同。**穷尽后端与手写基线**仍是 F2 的过滤（穷尽搜索证明最小面积，过滤对它是精确的）：最小值超预算 → `constraint`。机器占地（k × 各段台数 × 机器碰撞盒）已超预算的类型不求解（`constraint`）。
- `max_machines`（单元的机器数 = 各段台数 × k）：按类型过滤 `plans()` 的输出（`plans()` 本身不动），超限的类型各记一行 `task constraint:`；一个都不剩 → `constraint`。机器数在求解前就知道，所以这一条零成本。
- `allowed_entities`：调色板（爪 / 杆 / 带 / 地下带）的白名单，`full` 与 `given` 两种调色板都收窄；首选等级不在清单里时取剩下的第一个（同 `exclude`）；子调色板级别在收窄后的规格上照常推出（无地下带时 `no-underground` 并进 `full`）。某一类一个不剩 → `constraint`；写了不存在或不是这四类的名字 → `rejected`（列出可选名）。机器与管道不受它管。
- 站点家族 `ore_budget`（资源 → 可用件 / 秒）：规划之前按配方算出本站各矿的需求（`decide.ore_demand`，与契约同口径），超预算 → `constraint`（原因里写需求、预算与预算允许的最大产率），不规划、不放置。`fgen ask site --ore-budget iron-ore=5,copper-ore=3` 把同一个判定写进问题文件的 `goal`。

失败种类多了两种：`constraint`（约束可证地排除）与 `over-budget`（未证明）；一行有多个类型时按 `wall-clock` > `time-box` > `over-budget` > `constraint` > `proven` > `rejected` 取。数值类型在加载变体文件时检查（负数、非整数、清单不是名字列表 → 文件错，退出码 1）。

**最大产率模式**（阶段 10 10A）：成员字段 `maximize_rate: true`（直插链），必须同时给 `max_machines` 或 `max_area`（单元上限；只给 `max_period_area` 不限 k，`rejected`），`target_rate` 变成**下限**。候选产率从数据算（零成本）：`plans()` 的每种周期 × k 份、k × 每周期台数 ≤ `max_machines`、k × 每周期机器占地 ≤ `max_area` 的能力；从大到小逐个做一次普通生成（同一组约束、同一个确定性预算），第一个有单元的就是行的单元。高于最大候选的产率每个类型都超上限（可证）。行的 `max_rate`：`rate`、`bound`（`exact` = 更大的候选全部可证失败：`constraint` / `proven` / `rejected` / `contract`；`lower bound` = 有因时间或未证明失败的）、`candidates`、每次尝试的 `tried`（产率、类型、状态、失败种类、墙钟）。`.md` 多 "Maximized rate" 一节。表配 `"rank": "rate"`。库里这一行的解按它实际生成的产率归档。现成文件：`max-rate-circuit.json`（机器数 ≤ 10、面积 ≤ 280）。

**产率作目标（扫）**：在 `variants` 或 `grid` 上扫 `target_rate`，与约束组合，`"rank": "rate"`。表的 `.md` 多一节 "Largest feasible rate"：除 `target_rate` 外参数相同的每一组，试过的产率、可行的、最大可行产率与它的成员、更大产率的失败种类；`exact` = 更大的全部可证失败（`constraint` / `proven` / `rejected` / `contract`），`lower bound` = 有更大的因时间或未证明失败，`largest tried` = 没试更大的，非单调时标出。只知道试过的取值。

**先看旧解**：顶层写 `"library_rerank": true`，`.md` 多一节 "Re-rank old solutions vs re-solve"：每个成员，蓝图库里本次运行之前同一问题（家族、配方、产率；`rank: "rate"` 时跨产率）的解按成员的约束过滤、按表的 `rank` 排（库的单元指标，不重解），与本次重解的行并排；没有库或没有旧解的格子是 `-`。命令行同一件事：`fgen blueprint rerank --rank R [--max-area N] [--max-machines N] [--allowed a,b,...]`。

```json
{
  "name": "knobs-red",
  "family": "direct-chain",
  "base": {"recipe": "automation-science-pack", "target_rate": 1.0, "backend": "cpsat", "time_limit": 60},
  "variants": [
    {"name": "c1-area/fewest", "params": {"max_area": 300, "type_rank": "fewest"}, "note": "预算指向的那一行"},
    {"name": "c2-area+machines/cheap", "params": {"max_area": 300, "max_machines": 12, "preset": "cheap"}}
  ],
  "rank": "fewest",
  "library_rerank": true
}
```

现成的文件：`knobs-smoke.json`（穷尽后端，秒级：每种约束的过滤与失败、机器数上限下的产率扫）；`knobs-circuit.json` / `knobs-red.json` / `knobs-green.json`（约束逐步收紧 × 目标 `compact` / `cheap` / `fewest`，各 12 个成员）；`knobs-*-rate.json`（机器数或面积上限下的产率扫）。预算的取值指向现有表里的行（见各成员的 `note` 与 `docs/experiments/9-knobs.md`）。
- `asked_by`：谁、何时、为了回答什么问题开的这组变体。表头会打出来。
- `chosen`：由 `--choose NAME` 写，不手写：选中的 `variant`、它的 `blueprint_sha`、表的路径、`asked_by.question`、排名与键、实测产率（同一蓝图时）、`by`、日期、`why`。表头打出"Chosen"，并说这次重跑的表里那一行还是不是同一个单元；进仓库的选择指向这里。

## 表里有什么、没有什么

有：状态（`ok` / `infeasible` / `error`）与原因、失败种类（`time-box` 时间盒用完未证明、`wall-clock` 有模型被墙钟停下（重跑可能不同）、`proven` 搜完了没有周期、`rejected` 参数 / 容量检查否掉、`contract` 站点契约不满足、`route` 路由不通、`constraint` 任务层约束可证地排除、`over-budget` 面积预算内没找到周期而未证明：10A 起预算在求解器里，之前是见过的解都超预算）、墙钟秒、到首个周期的秒数、求解秒数与是否证明、周期尺寸 / 杆 / 爪 / 管、成本、种类数、单元面积、机器数、预测产率、蓝图哈希、渲染与契约。全是 agent 改不了语义的量。

没有：生成器自报的诊断、任何坐标、"好不好"的判断。判断是读表的人或 agent 做的，做完把选的行写进它的产物（答案文件、任务书、代码注释），用 `--choose` 写回变体文件。

`.md` 另有：**与上一张表的差异**（成员增删、状态变化、换解 `solution a -> b`、名次变化；`.jsonl` 里变了的行带 `since_previous`）、决赛实测（`--measure`）、不可行成员的建议（只有 `--suggest` 时才有生成器自己的那些）。

## 成本的口径

- **不算建议**（默认）：不可行的直插链不再为更快的带、更小的目标各解一遍（第一张绿瓶表每个全调色板成员为此多付 4–24 分钟）；`--suggest` 打开。
- **备忘按成员清**（默认）：每个成员从空备忘（`direct_chain._SOLVED`）开始，所以每行的墙钟就是它自己的成本，并且与 `--procs` 无关（共享备忘时哪些成员命中取决于成员落在哪个进程）。`--memo` 改为同一进程内共享，命中的行标 `(memo)`、墙钟不算成本；成员很多且共享规格时省时间。
- **续跑**：跑的过程中每完成一个成员就写 `compare/<name>.partial.jsonl`；中断后 `--resume` 读它（和上一张完整表），`variant` 名与参数键（参数 + 输入）都相同的行直接沿用（表里标 `(resumed)`），只生成其余。完整表写出后删掉 partial 文件。
- **决赛实测** `--measure TOP_K`：试错的梯子 validate → predict → 离线放置路由 → 求解（以上都在生成里）→ 实测，广度放在便宜的级；全部成员生成完、进程池关掉之后，前 k 名在本进程里逐个重新生成（空备忘）并核对蓝图哈希，再起**一个**服务器逐个实测（求解与实测不同时跑）。直插链 / 冶炼列 / 采矿在平地测试图上测（采矿把快照里那块矿画上去，同 `fgen sweep mining --measure`），站点在矿图服务器上重走真实地图流程（清障 → 快照 → 规划 → 路由 → 部署 → 实测，`site_measure.station_rows`，同 `fgen sweep site --real-map`；规划窗口按填充时间放长，所以实测的站点可能与离线行不同，`measured.same_render` 记了）。两个"同不同"不是一回事（10G，盲测 B5）："Finalists measured" 表的 `unit` 列 `same` = 决赛前在本进程里**重新生成的离线单元**与表里那一行同一个 `blueprint_sha`（实测记在这一行名下；`measured.blueprint_sha` 就是这个 sha）；`measured.same_render` = 真实地图流程在**服务器自己的快照**上、按填充时间放长的窗口**重新规划**出的、真正被部署的站点，渲染与离线行相同。`unit: same` 而 `same_render: false`（盲测红瓶）的意思是：实测属于这一行，但被部署的站点不是离线那张图——多半是窗口放长后矿区按更高的矿量下限重铺了钻机，或真实清障后的地形不同；要看被测的站点长什么样，读 `measured` 里的实体统计与 `fill_time`。实测写进行的 `measured`（游戏内按 tick，与 `characterization/` 同口径），已有同一蓝图的实测就沿用、不再测；重新生成的表里蓝图没变的行也沿用旧实测。**服务器锁**（10-fixes3 C5）：决赛前的离线重生成（蓝瓶一个成员约 20 分钟）在锁外，`HeadlessServer` 起来时才自己取 `.fgen-server.lock`、停掉就放——命令不要再包 `flock`（`docs/scripts.md` "服务器锁"）。**锅炉的引燃煤不是夹具**（10-fixes3 C6；阶段 10 §1 的"无供料夹具"口径）：`power: steam` 的站部署后给每台锅炉放一组煤（`stack_size`，种子；一次、不补，`measured.startup.power.inserted` 记了放了多少）——冷电厂起不来（钻与爪要电），之后稳态窗口里每一块煤都来自站里的煤矿；夹具是实测窗口里**持续**供料 / 吸收的无限源、汇、电源、液体源（`fgen.sim.harness`：infinity chest、energy interface、infinity pipe），`sink_units` 之外的实体统计里没有它们就是"只有汇一个夹具"。核对口径：煤矿产 ≈ 锅炉 + 炉子耗（blind2：4.28 = 4.28/s）。

## 机器与可复现性

- 随时可用驱动的时间盒是**确定性预算**（CP-SAT 确定性时间折算），所以同一成员单独跑和并排跑给同一个周期；并排只改墙钟。墙钟上限（`WALL_FACTOR`）在机器被占满时仍可能被触到，那时结果会变：任务 C 之后这样的行标 `wall-capped`（失败行的种类是 `wall-clock`），表头记了前后负载。
- **时间盒有多大**（10G，盲测 B8）：直插链的 `time_limit`（默认 60）是**每个成员**（一个周期类型 × 一个子调色板级别）的确定性预算：`time_limit × cpsat.DET_PER_SECOND`（= 1）确定性秒，墙钟上限 `time_limit × cpsat.WALL_FACTOR`（= 2）秒；不是整行的。一行的墙钟 ≈ 没被静态否定的成员数 × 每个成员的墙钟 ÷ 槽位（`portfolio.slots` = ⌊核数 ÷ 1.5⌋，`FGEN_PORTFOLIO_CORES=4` 时 2）。例：`compare/blind-advanced-circuit-chain` 的 AM3 行 16 个类型 × 3 级 = 48 个成员、每个 20–31 s、2 个槽位 → 546 s，全部 `time-box`。所以"全 `time-box`"说的是每个成员各用完了自己的 60 确定性秒、没有一个证明无解；要分清"盒子太小"还是"真不可行"，用 `members` / `period_types` 只开一两个类型、把 `time_limit` 放大（如 300），或开 `prove: true` 的成员（证明驱动，`PROVE_DET_PER_SECOND` = 4）。失败行的 `failure.types`（10G）按类型列出每个类型、每级的失败种类，`.md` 的 "Infeasible members by period type" 一节是它的汇总。
- 一个 CP-SAT 模型约吃 1.5 核：4 核机器 `--procs 2` 为宜；默认取核数的一半。成员进程里证明驱动自己的进程池关掉（`cpsat.PROCS = 1`），不嵌套。
- 成员多于进程数时排队；同一张表里的成员各自独立，没有共享预算、也不会因为一个成员先出解而取消别的（那是任务 A 要做进求解器里的事：组合驱动、先出解者赢）。
- 地形快照：`fgen ask site --product P --rate X --snapshot-out config/terrain/<name>.json.gz` 在出题的同时把那张快照（清障前、半径 `--radius`）写成文件（`fgen.terrain.model.save_terrain`，格式 `fgen-terrain/1`）；家族按清障后读（`decide.cleared`）。快照是生成的数据，进仓库与否看支撑的选择（同 `compare/`）。
