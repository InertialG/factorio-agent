# 9-knobs：两个外部旋钮——约束与目标（plan-phase9 任务 F2）

分支 `phase9/knobs`（接 `fgen` 的 `6bb08db`：任务 A、B、C、E1、F1）。**这台机器同时在跑主会话的 F1 验证基准**，所以本轮只跑 ruff、本任务自己的测试文件、穷尽后端的秒级冒烟与一个 ≤ 60 s 盒、`--procs 1` 的 CP-SAT 成员；所有 `knobs-*` 变体文件由主会话串行跑（§6）。

## 1. 任务书

写在 `docs/plan-phase9.md` §11 "任务 F2"（动手前与本节、§2 一起先提交），提案文字保留。数字验收表照抄在那里；本记录 §5 逐项给结果。

## 2. 纸上设计（动手前）

holo："几个目标其实就是例子，分解下去其实就是什么样的约束和什么样的目标这两个"。所以本任务不加新的"情形"，只回答：两个旋钮各有哪些取值、哪些已有、哪些要加、各自进哪一层；然后让现有的方法（组合驱动、对照表、蓝图库）对这两个旋钮适配。

### 2.1 层（沿用 §10 E1 的分层表）

| 层 | 承载什么 | 谁写 |
| --- | --- | --- |
| 求解器（`solve/cpsat.py`、`solve/cycle.py`） | 周期内的硬约束（速率、配比、道容量、边界条件）与周期预设（`compact` / `cheap` / `simple`）；搜索的高宽上限（`max_width` / `max_height`，搜索尺寸，不是任务约束） | 代码；**本任务不动** |
| 生成器参数（`DirectChainParams`、`SiteParams`） | 任务层约束的值；周期预设 `preset`；跨类型的单元预设 `type_rank` | 变体文件的成员字段 |
| 变体文件（`config/variants/`） | 表的目标 `rank`；产率扫（`grid` 上的 `target_rate`）；是否对照库里的旧解 | agent |
| 站点问题文件 / 答案（`fgen ask site`、`config/decisions/`） | 矿预算（问题的 `goal` 字段：事实与判定）；选矿与放置偏好（已有） | 出题的人给目标，agent 读 |

### 2.2 约束旋钮

| 取值 | 现状 | 本任务 | 层 | 不可满足时 |
| --- | --- | --- | --- | --- |
| 调色板级别、`max_consumers`、`max_lane_consumers`、`intermediates`、E1 的类型 / 级别 / 成员 | 已有 | 不动 | 参数 | 已有（`rejected` / `proven` / `time-box`） |
| 搜索高宽上限 | 求解器参数（32×16），不暴露 | 不暴露：它是搜索尺寸；任务层的面积预算另设 | 求解器 | — |
| **面积预算** `max_area`（单元：周期面积 × k）、`max_period_area`（周期） | 无 | 加 | 参数 | 见下 |
| **机器数上限** `max_machines`（单元：各段机器数 × k） | 无（只能用 E1 的类型名间接点） | 加 | 参数 | `constraint`（求解前就知道） |
| **可用组件清单** `allowed_entities`（爪 / 带 / 杆 / 地下带的白名单） | 只有黑名单 `exclude` | 加 | 参数 | `constraint`（某类一个不剩） |
| **矿预算** `ore_budget`（资源 → 件 / 秒） | 无 | 加：数据与判定 | 站点参数 + 问题文件 `goal` | `constraint`（配方算出的矿耗超预算） |

**面积预算怎么进**（三种做法比较）：

- (a) **求解后过滤**：求解不变（同一个 `_SOLVED` 键、同一个模型、同一个确定性预算），在求解器给出的全部解（`periods` 与 F1 的 `seen`）里取满足预算者中按预设键最小的；最优解本来就在预算内时原样返回。另加一个求解前的**可证下界**：单元面积 ≥ k × Σ 各段机器数 × 机器占地（机器不重叠；占地从数据的碰撞盒算），下界超预算的类型不开进程。
- (b) 把预算当成求解器的界：随时可用驱动已经用 `best.area // h` 收紧宽度上界，加一个 `max_area` 形参也是一行；但这改了驱动（§7：会双向扰动随时可用行——更紧的宽度上界改变每个高度的模型与预算分配），而且证明驱动的筛宽度逻辑也要跟着动。
- (c) 改 `max_width` / `max_height`：面积预算不是矩形，表达不了。
- **取 (a)**。代价写明：`compact` 以面积为第一项，所以过滤不丢东西（时间盒里最小面积的解就是候选的第一个）；`cheap` / `simple` 下过滤只能在**见过的**解里挑，一个"更便宜且在预算内、但求解器没往那边走"的解找不到——这正是"约束不进求解器"的代价，表里会以 `over-budget` 而不是 `constraint` 出现。
- **诚实失败**：解都超预算时，若面积的最小值是证明过的（穷尽后端；证明驱动且预设为 `compact`；证明完成）→ `constraint`（"最小周期面积 X > 预算 Y，已证明"）；否则 → `over-budget`（"时间盒里见过的 N 个解最小 X > Y，未证明没有更小的"）。占地下界超预算 → `constraint`。
- 单元面积取 k × 周期面积（周期盒，铺 k 份）；布局的外框不会超过它，所以这个口径偏保守，记录里写明。

**机器数上限怎么进**：一个类型的机器数（各段机器数 × k）在求解前就确定，所以它是对 `plans()` 输出的**过滤**：`plans()` 不动（序、输出、E1 的名字都不变），在 E1 的 `select_plans` 之后、开成员之前去掉超限的类型，每个去掉的类型写一行 `task constraint: max_machines=…: <类型> needs N machines`。全部去掉 → `constraint`。在组合驱动（`portfolio.members`）与顺序驱动（`generate` 的循环）两处用同一个函数。

**可用组件清单怎么进**：`palette()` 是调色板的唯一出口（`plans()` 的规格、`levels()` 的子调色板、成本尺度都从它来），所以清单在这里收窄：`full` 调色板只取清单内的爪 / 杆 / 带 / 地下带；`given` 调色板去掉清单外的。首选等级（`inserter` / `pole` / `belt` 参数）不在清单内时，按 `exclude` 现有的规则取剩下的第一个（按名字序——这是已有行为，不是新偏好）。E1 的级别在收窄后的规格上照常推出（`reach` = 首选爪 + 取放格不同的爪、首选杆与带、无地下带；规格相同的合并），不新增级别名、不写死实体名。清单里写了不存在或不是这四类的名字 → `rejected`（列出可选名，同 E1 的错名字）；某一类一个不剩 → `constraint`。机器与管道不受清单约束（机器由配方与 `machine` 定；管道只在流体链里，另有参数）。

**矿预算怎么进**：任务书限定"只做数据与判定通路，不改放置"。

- 数据：`decide.ore_demand(gd, product, rate, resources)`：沿配方树往下走到矿（`site_sweep.supplier_family` 判断每种物料由谁供——与站点规划同一个函数，不 if 物料名），按配方的产量与用量精确累计（`Fraction`），得到每件产品的各矿耗；与站点契约里矿区的 `MinRate` 同一口径（契约按目标线性缩放，富余的中间物机器闲置，不多耗矿）。不计产能（无研究、无模块，同 `NO_RESEARCH`）。
- 判定：`decide.ore_budget(gd, product, rate, resources, budget)`：各矿的需求、占预算的比例、预算下的**产率上限**（预算 ÷ 每件矿耗，取最紧的那种矿）、紧的那种矿、在上限产率下顶层链的规模（`plans()` 序第一个类型的名字、机器数、k——这是 `plans()` 已有的序，不是新偏好），是否满足。
- 通路：`SiteParams.ore_budget`（变体文件成员字段）：`SiteFamily.build` 在规划之前判定，超预算 → 抛 `Infeasible`（`constraint`，原因里写需求、预算、产率上限），不规划、不放置；`fgen ask site --ore-budget iron-ore=5,copper-ore=3` 把同一个判定写进问题文件的 `goal` 字段（8A §4 第 2 点："目标应当写进问题文件"）。
- 排除：按预算自动降产率重规划（那是"默默放宽"）；按预算挑矿区或改钻机数（改放置 / 选矿，任务书不做）。

**失败种类**（任务 C 的 `classify`，按 `|` 分段判断每个类型）：新增两种——`constraint`（任务层约束可证地排除：上面各条的"可证"情形）与 `over-budget`（时间盒里见过的解都超预算，未证明）。一张行有多个类型时的优先级：`wall-clock` > `time-box` > `over-budget` > `constraint` > `proven` > `rejected`。理由：前两种"多给时间可能有解"最该先说；`over-budget` 也是"未证明"；`constraint` 排在 `proven` 前，因为"有类型被约束排除、其余类型搜完了没有"时，限制住可行性的是约束，放宽它可能就有解。原因串里用固定的标记（`task constraint:` / `over budget:`）让 `classify` 识别，不靠措辞猜。

### 2.3 目标旋钮

| 取值 | 现状 | 本任务 |
| --- | --- | --- |
| 周期预设 `compact` / `cheap` / `simple`（成员字段 `preset`） | 已有（求解器里的词典序键） | 不动 |
| 单元预设 `fewest` 等（成员字段 `type_rank`，表的 `rank`） | 已有（E1） | 不动 |
| 表的 `first`（首解秒数） | 已有 | 不动 |
| **产率**（给定面积或机器数上限求最大产率） | 无：产率是硬约束 | 加：表的 `rank: "rate"` + 产率扫的汇总 |

**产率最大怎么做**（两种比较）：

- (i) **在 CP-SAT 里最大化产率**：产率不是周期模型的变量——一个周期类型（各段机器数）与 k 定了产率，求解器只摆放。要在模型里选产率，就得把"选类型"放进模型（每个类型一套摆放变量加选择变量），模型尺寸乘以类型数，而 E1 的数据说一个 `full` 级成员 50 确定性秒都没有首解；这还要改两个驱动的阶段（首解 → 面积 → 目标）。排除。
- (ii) **在变体文件里扫产率**：`grid` 上 `target_rate` 多个取值 × 约束，每个成员是一次普通的生成（组合驱动照旧），表按预测产率取大；runner 对"除 `target_rate` 外参数相同"的每一组给出可行的最大产率。产率与机器数的关系由 `plans()` 定（离散），在机器数上限下，大产率是否可行常常求解前就知道（`constraint` 行，零成本）；面积预算下要求解。**取 (ii)**。
- 汇总的诚实：可行的最大产率只是**试过的取值**里的最大；比它大的取值若全部因 `constraint` / `proven` 失败，标"精确（在试过的取值里）"，有任一因 `time-box` / `over-budget` / `wall-clock` 失败则标"下界"；更小的取值不可行而更大的可行时标"非单调"（时间盒的偶然，或机器数整除带来的跳变）。
- `rank: "rate"` 的键：`[-预测产率, 机器数, 单元面积, 杆, 爪]`（产率大者先，平手按 `fewest` 的项）。预测产率（`predicted.throughput`）是硬指标；它可能高于目标（类型的富余），这就是该行实际能给的。

**换目标时先看旧解**：F1 的库按单元指标存了每个解。换目标或加约束时，`fgen blueprint rerank --rank R [--max-area] [--max-machines] [--allowed]` 只读索引（`--allowed` 读蓝图串里的实体名）重排；`--rank rate` 按配方分组、跨产率排。对照表写 `"library_rerank": true` 时，`.md` 多一节：每个成员"库里本次之前同一问题的解按成员约束过滤、按表的 `rank` 取最优"与"本次重解的行"并排（同一口径：库的单元指标），说明哪个好、是否同一个蓝图；没有库 / 没有旧解的格子留空。这一节回答"换目标要不要重解"。

### 2.4 排除了什么（及理由）

- 约束进求解器（面积 / 机器数作模型约束）：改驱动配置，§7 禁止；面积按 (a) 过滤，机器数本来就是求解前的事实。
- 自动放宽（预算不够就降产率、换带、加机器）：任务书要求诚实失败；建议只在 `--suggest` 时由生成器自己给（已有）。
- 新的预设或默认限制：E1 的"禁止"一条照旧，本任务只加入口，不加"什么叫好"。
- `allowed_entities` 管机器、管道：机器由配方与 `machine` 参数定，管道只在流体链里且已有 `pipe` / `pipe_to_ground` 参数；清单只管调色板的四类。
- 矿预算的"每单位矿的产出"作为目标：同一配方下由配方决定，排法改不了（提案已写）；只做预算约束。
- 一个变体文件里混多个表目标：表只有一个 `rank`；目标作为成员字段（`preset` / `type_rank`）进行，表按 `fewest` 跨类型并排，产率另开一份文件。

### 2.5 默认行为不变靠什么

新字段的默认值（`None` / `()` / `{}`）= 不过滤：`plans()`、`period_for` 的求解、`portfolio.members` 的成员、`palette()` 的输出都走原来的分支；`params_json`（直插链）与站点的 `params` 去掉取默认值的新字段，旧表的参数字节与续跑键不变；`LEGACY` 加上它们。测试逐项核对（§5）。

## 3. 实现

纸上设计照做，没有改方向的地方。`solve/`（两个后端、两个驱动）**一字未动**。

- `src/fgen/gen/base.py`：两个标记 `CONSTRAINT = "task constraint:"`、`OVER_BUDGET = "over budget:"`。
- `src/fgen/gen/direct_chain.py`：
  - `DirectChainParams` 四个字段 `max_area`、`max_period_area`、`max_machines`、`allowed_entities`；`KNOB_DEFAULTS`（`params_json` 去掉取默认值者，`LEGACY` 也加上）；`PALETTE_TYPES`（清单管的四类实体类型，`allowed_entities` 的校验与库的过滤共用）。
  - `palette()`：白名单收窄（`full` 在 `pick` 里，`given` 逐项过滤）；`_check_names` 在调色板某类为空时，若是清单造成的则抛 `task constraint:`，否则照旧（`exclude` 的错误）。`_check_constraints`：预算是正整数、清单里的名字是这四类实体（错名 → 不带标记的 `Infeasible`，`rejected`，建议里列出可选名）。
  - `constrain(p, gd, options)`：按类型的机器数（`unit_machines`）与机器占地下界（`machine_tiles`：k × Σ 台数 × `footprint.size`）过滤 `(plans 下标, 类型)`，每个去掉的类型一行；顺序驱动（`generate`）与组合驱动（`portfolio.members`）都在 E1 的选择之后调用它。
  - `period_for`：有面积预算时走 `_budgeted`：最优解在预算内原样返回（`info["area_budget"].binding = False`）；否则在 `periods + seen` 里取在预算内、过 `check_period` 与 `k` 份道容量者中按预设键最小的（尺度用这些周期的实体现算，`presets.scale_for`）；都不行时按"面积最小值是否已证明"给 `task constraint:` 或 `over budget:`。手写基线同样检查（只有一个解，超了就是 `constraint`）。
- `src/fgen/gen/portfolio.py`：`members` 调 `constrain`，排除行进 `failures`（与容量排除同一条路）。
- `src/fgen/compare/runner.py`：`classify` 先认标记；`KIND_ORDER`；`rank_key("rate")`（`RATE_TERMS`）；`frontier(rows)`（`finish` 写进 `meta["frontier"]`）；`library_rerank(vset, rows, old, new, gd)`。
- `src/fgen/compare/variants.py`：`RANKS` 加 `rate`；顶层字段 `library_rerank`（布尔，错类型报错）；`_typed` 之后调家族的 `check`（值的类型：加载时就报，退出码 1）。
- `src/fgen/compare/families.py`：`Family.check`；直插链与站点的 `check`；`SiteParams.ore_budget`、`SITE_DEFAULTS`（站点行的 `params` 默认时不含它）；`SiteFamily.build` 在读地形与规划之前判定矿预算。
- `src/fgen/compare/table.py`：`FAILURE` 加两种；表头说明 `rate`；"Largest feasible rate" 与 "Re-rank old solutions vs re-solve" 两节（后者只在 `library_rerank` 时出现，没有数据的格子 `-`）。
- `src/fgen/site/decide.py`：`ore_demand`、`ore_budget`（含 `chain_at_max_rate`）、`require_ore_budget`；`questions(..., goal=)` 写问题的 `goal` 字段。
- `src/fgen/blueprint/library.py`：`Constraints`（`of(params)` 从成员参数取）、`Library.entities`（读蓝图串）、`violations`、`rerank(..., constraints, gd)`（`excluded` 记每个问题被约束去掉几个）、`unit_area`（有周期面积与周期数时用生成器的口径，否则外框）、`question_key` / `entry_key`（`rate`：按配方跨产率，键 `[-产率, 机器, 面积, 杆, 爪]`，产率是库里记的目标产率）。不传约束时与 F1 的 `rerank` 相同（测试）。
- `src/fgen/cli.py`：`compare --rank rate`；`compare` 在 `library_rerank` 时先读一份运行前的库，写库后再读一份，算对照节；`blueprint rerank --rank rate --max-area --max-machines --allowed`；`ask site --ore-budget`（`parse_budget`）。
- 变体文件：`knobs-smoke.json`（穷尽后端）；`knobs-circuit.json`、`knobs-red.json`、`knobs-green.json`（4 级约束 × 3 个目标 = 12 个成员，`rank: fewest`，`library_rerank: true`）；`knobs-circuit-rate.json`（12 个成员）、`knobs-red-rate.json`、`knobs-green-rate.json`（各 8 个，`rank: rate`）。

### 约束的取值（都指向现有表的行，不凭记忆）

| 配方 | 面积预算 | 依据 | 机器数上限 | 依据 |
| --- | --- | --- | --- | --- |
| 电路 2/s | 120 | `characterization/palette` 的 `circuit-r2-compact`（随时可用 60 s）19x7 = 133 放不下；`circuit-r2-compact-prove` 的证明最小 9x11 = 99 放得下 | 5 | `plans()`：3:2 x1 是 5 台，2:1 x2 是 6 台 |
| 红瓶 1/s | 300 | `palette` 的 `red-r1-compact`（1:10 x1）周期 30x14 = 420 放不下；9-portfolio 的 1:5 x2（2 × 140 = 280）放得下 | 12 | 1:10 x1 = 11 台、1:5 x2 = 12 台 |
| 绿瓶 0.5/s | 232 | `compare/green-chain` 选中的 `pinned-4b`（`7abbb7dd66f26e83`）29x8 | 9 | 1:1:1:6 x1 的两种上道型 |

组件清单（三份共用）：`inserter`、`long-handed-inserter`、`fast-inserter`、`small-electric-pole`、`transport-belt`、`underground-belt`（"早期"：没有 bulk 爪、中杆、广域杆、红 / 蓝带）。电路的证明最小 99 用了 substation 与红带，在清单下不可用。产率扫：电路 1–6/s × {机器 ≤ 10, 面积 ≤ 280}；红瓶 0.5、1、1.5、2 × {机器 ≤ 15, 面积 ≤ 450}；绿瓶 0.25、0.5、0.75、1 × {机器 ≤ 12, 面积 ≤ 300}。干跑（只算 `constrain`，不求解）：电路的机器 ≤ 10 在 5、6/s 上、红瓶的机器 ≤ 15 在 1.5、2/s 上、绿瓶的机器 ≤ 12 在 0.75、1/s 上是零成本的 `constraint` 行；面积预算下所有产率都要求解。

## 4. 验证

**负载**：本地 16 核；主会话的 F1 基准在同一台机器上间歇运行（下面的 CP-SAT 一跑前后 1 分钟负载 1.89 → 3.91）。

- `uv run ruff check .`、`uv run ruff format --check .`：过。
- `uv run --extra solver pytest tests/test_knobs.py -q`：35 个全过，11 s（穷尽后端与替身结果，不建 CP-SAT 模型）。没有跑全量与别的测试文件（主会话跑）。
- `fgen compare config/variants/knobs-smoke.json --procs 1`（输出与库在临时目录）：4.1 s 墙钟，10 行：`unconstrained` 与 `area-133` 同一个蓝图 `4a00032820465bb6`（= `circuit-smoke` 的 `solver` 行）；`area-120` = `constraint`（"the smallest 5-machine period is proven to be 133 tiles"）；`area-40`、`machines-4`（求解前，0.0 s）、`allowed-no-fast` = `constraint`；`allowed-typo` = `rejected`；产率扫 `max_machines=6` 一组：试 1、2、3，可行 1、2，最大 2（`4a00032820465bb6`），3/s 因 `constraint` 失败 → `exact`、单调。同一命令再跑一次：对照节每个可行行 `same unit`（测试 `test_knobs_smoke_table_and_rerank`）。
- **一个 CP-SAT 小表**（不是任务书的大表；`--procs 1`、`FGEN_PORTFOLIO_CORES=3`、20 s 盒，电路 2/s，3 个成员，95 s 墙钟）：
  - `max_area=120`：`infeasible`，种类 `time-box`。12 段原因：`reach` / `no-underground` 级都是 `over-budget`（见过的周期最小 136–256 格），`full` 级 20 s 内一个周期都没有（`time-box`），2:1 x2 的 `reach` 级是 `constraint`（"smallest 3-machine period is proven to be 66 tiles, x2 = 132"——随时可用驱动在这个小规格上证完了）。按优先级取 `time-box`：诚实，因为 `full` 级再给时间可能找到 ≤ 120 的周期（证明最小 99 就在 `full` 调色板里）。这一行说明了做法 (a) 的代价：预算不进求解器，随时可用驱动不往小面积使劲。
  - `allowed_entities`（早期清单）：`ok`，21x7 = 147（`reach` 级），首解 6.3 s。
  - `max_machines=5` + `type_rank=fewest`：`ok`，17x8 = 136，首解 3.1 s；2:1 x2 两种类型没开成员。
  - `.md` 的对照节三行：库是空的，"no earlier solution"；`allowed-early` 与 `machines-5-fewest` 的重解键（库的单元指标）`5, 147, 3, 11` 与 `5, 136, 5, 14`。

### 每个旋钮的验证（单元测试，`tests/test_knobs.py`）

| 旋钮 | 测试 |
| --- | --- |
| 默认不变 | `params_json` 在默认时与 F2 之前逐字节相同、`LEGACY` 有新字段、站点 `params` 默认不含 `ore_budget`；电路 / 红瓶 / 绿瓶上 `constrain` 原样返回、无行；`palette` 不变；组合驱动的成员 = 不经 `constrain` 的构造（红瓶）；无约束的库 `rerank` = F1 的 |
| 机器数 | `plans()` 输出与序不变；留下的恰是 ≤ 上限的类型，排除行恰是其余的、带标记与数字；组合驱动成员都 ≤ 上限；全部排除 → `constraint` |
| 面积 | 占地下界（从数据算）：留下的恰是下界 ≤ 预算的，预算低于所有下界时不调用求解（打桩成失败）；最优解在预算内 → 布局相同、`binding: false`（单元与周期两种预算、手写基线）；低于证明最小 → `constraint`；替身结果：最优超预算而 `seen` 里有在预算内的 → 选它，`area_budget` 记录逐项核对；未证明 → `over-budget`；证明了但预设是 `cheap` → 仍是 `over-budget`，`compact` → `constraint` |
| 组件清单 | `full` 调色板是原调色板的过滤（序不变、无地下带）；首选等级不在清单 → 剩下的按名字序；给定调色板过滤；无地下带时 `no-underground` 并进 `full`（`level_covers`）；某类为空 → `constraint`；错名、机器名 → `rejected`（有建议）；预算 0 → 报错 |
| 失败种类 | 标记优先于措辞（`over budget` 段里有 "timed out" 仍是 `over-budget`）；`constraint` + `proven` → `constraint`，+ `time-box` → `time-box`，+ `over-budget` → `over-budget`；无标记的行与旧口径相同 |
| 产率目标 | `rank: rate` 按产率取大、平手按机器数；`frontier`：`exact` / `largest tried` / `lower bound` / `none feasible`、非单调、单个产率不成组、预测产率高于目标 |
| 矿预算 | `ore_demand`：红瓶每件的铁矿 / 铜矿按种子数据的配方逐级算出并对上、对产率线性、没开矿的资源不计；`ore_budget`：够 → ok，铁矿给一半 → 不 ok、最大产率 0.5、紧的是铁矿、没给预算的铜矿不限、预算里多写的资源列在 `unused_budget`；`require_ore_budget` 的原因带标记与数字；站点成员超预算 → 行 `infeasible` / `constraint`（没给地形：证明判定在规划之前）；问题文件的 `goal` 字段；`parse_budget` |
| 字段校验 | 负数、小数、布尔、字符串、清单不是名字列表 → 加载时 `ValueError`、CLI 退出码 1；`library_rerank` 非布尔、站点 `ore_budget` 负数 → 报错；七份 `knobs-*.json` 都能加载展开 |
| 重排 | 冒烟表两次：第一次"no earlier solution"，第二次"same unit"；`blueprint rerank --rank rate` 按配方跨产率、大产率在前；`--max-machines 3` 只剩 1/s 的那个解并报"excluded"；`--allowed` 只给杆和带 → "no solution meets the constraints"；`Library.violations` 逐项 |

## 5. 验收

| 项 | 判据 | 本轮 |
| --- | --- | --- |
| 默认不变 | `params_json` 逐字节、`plans()` / 求解 / 成员 / 调色板不变（测试）；主会话重跑 `circuit-smoke` 与一张求解表逐位不变 | 测试过；表待主会话（§6 第 1 步） |
| 约束的过滤 | 每个约束有测试；面积预算不改求解 | 过（面积预算在 `_SOLVED` 之后过滤，键不变） |
| 诚实失败 | 每个约束的不可满足各有一行，`constraint` / `over-budget`，原因带数字 | 冒烟表 4 种约束 × `constraint`、错名 `rejected`；`over-budget` 在 CP-SAT 小表与替身测试里 |
| 产率扫 | 每组的可行最大、成员、更大产率的种类、是否精确、非单调 | 过（冒烟表与 `test_frontier`） |
| 字段校验 | 错类型加载时报错，错名字生成时 `rejected` | 过 |
| 重排 | 不调用求解器；约束与 `rate` 有测试；没有库时留空 | 过 |
| 冒烟 | `knobs-smoke` 秒级，每种失败种类至少一行 | 4.1 s；`constraint`、`rejected`（`over-budget` 穷尽后端出不来：它总是证明的，见上） |
| 检查 | ruff 过；本任务测试过 | 过 |

## 6. 主会话要跑的

串行、空机（不与别的求解或实测同时）。4 核容器 `--procs 2`；本地 16 核可以 `--procs 4`（每个成员是一个组合驱动，`fgen compare` 会把核分给成员）。

```sh
# 1. 默认不变：在 6bb08db 与本分支上各跑一次，jsonl 去掉时间列后应相同
uv run fgen compare config/variants/circuit-smoke.json --procs 1 --no-library --out-dir /tmp/f2-base   # 在 6bb08db 上
uv run fgen compare config/variants/circuit-smoke.json --procs 1 --no-library --out-dir /tmp/f2-new    # 在本分支上
uv run --extra solver fgen sweep solver-time --only green-r0.5-portfolio   # 放置哈希应仍是 d5ec44ca603e6e78
uv run --extra solver pytest -m "not headless"                             # 全量（含本任务 35 个）

# 2. 冒烟（秒级），然后三份约束阶梯、三份产率扫，按配方由易到难
uv run fgen compare config/variants/knobs-smoke.json --procs 1
uv run --extra solver fgen compare config/variants/knobs-circuit.json --procs 2       # 12 成员，约 10–20 分钟
uv run --extra solver fgen compare config/variants/knobs-circuit-rate.json --procs 2  # 12 成员（2 行求解前就否），约 10–20 分钟
uv run --extra solver fgen compare config/variants/knobs-red.json --procs 2           # 12 成员，约 20–40 分钟
uv run --extra solver fgen compare config/variants/knobs-red-rate.json --procs 2      # 8 成员（2 行零成本），约 15–30 分钟
uv run --extra solver fgen compare config/variants/knobs-green.json --procs 2         # 12 成员，约 30–60 分钟
uv run --extra solver fgen compare config/variants/knobs-green-rate.json --procs 2    # 8 成员（2 行零成本），约 30–60 分钟
```

时长是粗估（60 s 盒；组合驱动的成员数随类型数涨，`fewest` 不取消同机器数的类型；绿瓶最慢），没有实测过。表写到 `compare/knobs-*.{jsonl,md}`，解进 `blueprints/`；因为 `library_rerank: true`，后跑的表的对照节会看到先跑的表进库的解（同一问题：同配方同产率，`rate` 表跨产率），所以**顺序有意义**：约束阶梯先、产率扫后，产率扫的对照节回答"换成产率目标时，库里已有的解够不够"。整套表的读法：同一配方的 12 行按约束级别看可行性与首解，按目标看键；`constraint` 行零成本，`over-budget` / `time-box` 行是"约束没进求解器"的代价。

## 7. 没做 / 待定

- 没有真跑任何 `knobs-*` 大表（§6）；一个 20 s 盒的 3 成员 CP-SAT 小表只作通路验证。
- 面积预算不进求解器（§2.2 (a)）：`cheap` / `simple` 下以及时间盒不够时会得到 `over-budget` 而实际存在在预算内的解（CP-SAT 小表的 `full` 级）。若表显示这一类行很多，下一步是给随时可用驱动一个可选的面积上界——那会改驱动，要按 §7 另立任务并重测随时可用行。
- 产率扫只知道试过的取值；不做自动二分（那是"替 agent 决定开哪些变体"，留给 agent 读表后再开一批）。
- `rate` 的库重排按库里记的目标产率，不是预测产率（库不存预测）。
- 矿预算：只判定，不降产率、不改选矿与钻机数；`chain_at_max_rate` 取 `plans()` 序第一个类型（不求解），只作规模的量级。没有对一个真实站点跑过（站点表要地形快照，主会话的事）。
- `allowed_entities` 不管机器与管道；流体链的管道另有参数。
- 一个变体文件只有一个表目标；目标作为成员字段进行，跨目标的比较要看行而不是赢家。
- `docs/VERIFY.md`：没有新的凭记忆数值（机器占地、实体类型、配方用量都从种子数据算；预算取值指向现有表的行），未改。
- 可能与 F1 / E1 冲突的文件：`src/fgen/gen/direct_chain.py`（`DirectChainParams`、`palette`、`_check_names`、`period_for`、`generate` 的开头）、`src/fgen/gen/portfolio.py`（`members`）、`src/fgen/compare/{runner,table,variants,families}.py`、`src/fgen/blueprint/library.py`（`rerank`）、`src/fgen/cli.py`（`compare`、`blueprint`、`ask` 的参数）、`config/variants/README.md`、`docs/scripts.md`、`docs/plan-phase9.md` §11。

## 8. 合并后的验证与六张刻画表（主会话，2026-11-05，合并提交 `16cfc0b`，机器只跑本脚本，`--procs 2`）

| 项 | 结果 |
| --- | --- |
| `pytest -m "not headless"` | 459 过、1 败：E1 的 `test_params_json_leaves_out_the_default_selection` 没排除 F2 的新字段，测试本身的问题，已修（`209833a`） |
| 默认不变 | `circuit-smoke` 合并前后除时间列逐位相同；`solver_time --only green-r0.5-portfolio` 放置哈希仍是 `d5ec44ca603e6e78`，成员确定性时间相同 |
| `knobs-smoke` | 4 s，10 行，每种失败种类至少一行 |

六张表（`compare/knobs-*.{jsonl,md}`）：

| 表 | 墙钟 | 结论 |
| --- | --- | --- |
| `knobs-circuit`（2/s，梯子） | 376 s | 无约束三目标都给 3:2 ×1 reach（compact / fewest 19×7 = 133 格；cheap 19×8 = 152 格、成本更低）；**面积预算 120 起 9 个成员全部 `over-budget`**，而 99 格的证明解存在（`solver_time` 的 `circuit-palette-prove`）。这是 §7 的局限：预算是过滤不是求解器的界，`reach` 级的解超预算、`full` 级 60 s 盒内无解 |
| `knobs-circuit-rate` | 264 s | 机器数 ≤ 10 与面积 ≤ 280 下可行最大产率都是 4/s（3:2 ×2 = 266 格、10 台），上界 `exact`（5/s 为 `constraint`） |
| `knobs-red`（1/s，梯子） | 493 s | 无约束三目标都给 1:10 ×1（390 格、11 台）；**面积预算 300 起全部换成 1:5 ×2（280 格、12 台）**，再加机器数 ≤ 12 与早期组件清单不变——这就是 9-portfolio 待定 2 的那道题，由约束旋钮而不是改默认序回答。重排旧解：库里 24 个旧解的最好者与重解打平（同键、不同单元） |
| `knobs-red-rate` | 264 s | 机器数 ≤ 15：最大 1/s（1.5/s 为 `constraint`，exact）；面积 ≤ 450：1.5/s 可行（1:5 ×3 = 420 格、18 台），更大的没试，`lower bound` |
| `knobs-green`（0.5/s，梯子） | 约 15 min | 12 个成员全部 ok，都是 1:1:1:6 ×1 reach 29×8 / 232 格 / 9 台；预算 232、机器 ≤ 9、早期组件清单都不改解。**重排旧解优于重解**：库里 39 个旧解中 `02a235bc731b8b8a` 的键 (9, 232, 6, 26) 比这次重解的 (9, 232, 7, 26) 少一根杆——老解来自调色板表的 simple 行，证明了库的价值：换目标时先重排再决定要不要重解 |
| `knobs-green-rate` | 1088 s | 机器数 ≤ 12：最大 0.5/s，exact（0.75 / 1 为 `constraint`，0.001 s 判掉）；面积 ≤ 300：0.5/s 可行，0.75 与 1/s 各 `time-box` **948–950 s**（12 台单周期 600 s 盒无解的老问题，每个成员烧满全部预算），`lower bound` |

库：六张表后 `blueprints/index.jsonl` 313 行。

### 待办（由这六张表给出）

1. **面积预算做进求解器**：给随时可用驱动一个面积上界（`max_area` 作为模型约束而非事后过滤），否则小预算下 `full` 级永远 time-box；要按 §7 对照，单独任务。
2. 产率扫的失败成员太贵（绿瓶 0.75 / 1 各 950 s）：先用 E1 的 `chain_facts` 或机器数预算把"注定不可行"的产率在开进程前判掉（机器数 ≤ 12 那组就是 0.001 s），面积组可以用"类型的机器占地 > 预算"的同一判据。
3. `rate` 重排用的是库里存的目标产率，不是预测吞吐。
