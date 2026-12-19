# 10-constraints：约束进模型（plan-phase10 任务 10A）

分支 `phase10/constraints`（接 `fgen` 的 `1931d70`）。机器：本地 16 核，**另有三个代理（10B、10C、10E）同机在跑**，所以本记录的墙钟一律旁记负载；`fgen compare` 一律 `FGEN_PORTFOLIO_CORES=4 … --procs 1`（plan-phase10 §4），不跑任何 `fgen sweep`，不起服务器。四张求解表由主会话合并前在空机上重跑对照（§6）。

## 0. 纸上（规则 1，动手前写下，2026-11-05）

### 0.1 现状

9-knobs（F2）的面积预算是**事后过滤**：求解不变，在求解器返回与见过的周期里取在预算内的（`direct_chain._budgeted`）。代价在 `compare/knobs-circuit.md` 里：电路 2/s 预算 120 的 9 个成员全部 `over-budget`——`reach` 级 60 s 盒里的解都是 133–256 格，`full` 级 60 s 盒里一个周期都没有；而 `full` 调色板 99 格的证明解存在（`solver_time` 的 `circuit-palette-prove`，9x11）。驱动不知道预算，所以它的确定性预算全花在预算外的宽周期上。

产率不是变量：一个周期类型（各段台数）与 k 定了产率，求解器只摆放。F2 的"产率作目标"是在变体文件里扫 `target_rate`（`knobs-circuit-rate`：12 个成员 263.6 s 墙钟，两个进程），每个产率一次完整的生成，表的 `frontier` 节读出最大可行。

### 0.2 面积预算进模型：几种做法

周期模型（`_solve_height`）的宽度是固定高度 `h` 下的变量或定值，宽度区间 `[lo, hi]` 由驱动给。所以"周期面积 ≤ B"在一个高度上恰好是 `W ≤ B // h`：**把宽度上界收紧到 `B // h` 就是把约束写进模型**（比加一条 `W*h ≤ B` 的约束行更好：区间更小，模型更小，`_bounds` 的面积下界与静态剪枝也跟着生效）。驱动里所有把 `max_width` 当宽度上界的地方都要换成 `min(max_width, B // h)`。

| 做法 | 内容 | 能否保持 §7（不设预算逐位不变） | 取舍 |
| --- | --- | --- | --- |
| (a) 事后过滤（F2 现状） | 求解不变，过滤返回与见过的 | 能（不改求解） | 已知不够：驱动不往预算里使劲（上面的电路 120） |
| (b) **驱动的宽度上界**：`solve(max_area=B)`；随时可用驱动每个高度 `w_top(h) = min(max_width, B // h, 现任面积 // h)`；第 1a 阶段的宽松尺寸裁到 `B // h`；第 1b 阶段的最宽探测在 `B // h` 而不是 `max_width`；证明驱动的初始 `w_hi` 同样；子周期铺排（`g` 份）的小规格得 `B // g` | 不设预算时 `B = None`，每处表达式按构造等于原表达式（`min` 不加项、裁剪不发生）——逐位不变是代码结构的事实，测试再按确定性时间、解与放置核对 | **取** |
| (c) 模型里加 `W*h ≤ B` 一行（宽度区间不动） | 每个模型多一条约束 | 能 | 比 (b) 弱：区间不缩、`_bounds` 的剪枝不生效、模型更大；固定宽度的模型里它要么恒真要么恒假，就是 (b) 的区间裁剪 |
| (d) 只把面积放进目标（`compact` 已经是第一项），改预算分配 | 不是硬约束：预算外的解照样被接受、占预算 | — | 排除：任务书要硬约束 |
| (e) 预算作"面积阶段"的终止条件（第 2 阶段降到 `≤ B` 就停） | 首解仍从最宽探测来，常在预算外 | 能 | 排除：问题在首解阶段（`full` 级 60 s 无首解），终止条件救不了 |

**与现有"面积阶段"的关系**：`compact` 的第 2 阶段本来就用"现任面积 // h"收紧宽度（`w_top`）；(b) 只是让这个上界在没有现任时就从 `B` 开始，有现任时取两者的小者——面积阶段的逻辑不改，相当于一个"面积为 B 的虚拟现任"，但它不进候选（没有这个周期）。`cheap` / `simple` 的 `w_top` 原来不按面积收紧（宽的可能更便宜），(b) 下它们也被 `B // h` 截住：预算是硬约束，与目标无关。

**单元面积 = 周期面积 × k 怎么落到周期层**：单元的面积口径是 k × 周期盒（F2 的口径，布局外框不会超过它），所以单元预算 `max_area` 与周期预算 `max_period_area` 合成一个周期上界 `cap = min(max_period_area, max_area // k)`（整数：k × 周期面积 ≤ `max_area` 当且仅当周期面积 ≤ `max_area // k`）。`cap` 进 `solve_period` 的备忘键（只在设了预算时追加一项，不设时键与原来逐位相同）。道容量的 k 份重解（`repeats = k`）带同一个 `cap`。

**诚实失败**（9-honest-failure 的种类，9-knobs 的标记）：驱动在 `cap` 下一个周期都没有时——

- 证明了（随时可用驱动的每个（高度，骨架）都关闭：`stats.proven`；证明驱动没超时）→ `constraint`：`task constraint: … proven: no N-machine period of at most cap tiles`。随时可用驱动原来对 `cheap` / `simple` 永不关闭（"更宽的可能更好"），但**一个周期都没有**时这个理由不成立：每个（高度，骨架）的宽度自下而上全部 `INFEASIBLE` 就是证明。所以 (b) 下、且仅在设了预算时，`cheap` / `simple` 在无解时也能关闭（不设预算时 `closed` 的算法不变，§7）。
- 否则 → `over-budget`：`over budget: … no N-machine period of at most cap tiles within the time box; one is not ruled out`。

机器占地下界（F2 的 `constrain`）照旧在求解前判掉；(b) 下驱动自己的 `_bounds`（机器 + 最少爪 + 一根杆）在 `cap` 上也给零成本的证明（窄预算下的大 k 类型）。

**哪些路径走新分支**：只有 `backend="cpsat"`（随时可用与证明两个驱动，以及组合驱动的每个成员——它们都调 `period_for`）且设了 `max_area` / `max_period_area`。穷尽后端总是证明最小面积，F2 的过滤对它已经是精确的（最小值超预算 = `constraint`），保留；手写基线只有一个解，保留。

**§7 论证（不设预算）**：`solve()` 的新形参 `max_area=None`；驱动里每处新表达式写成 `top = max_width if cap is None else min(max_width, cap // h)` 的形状，`cap is None` 时取原值；第 1a 阶段的裁剪与 `cheap` 的关闭条件都包在 `cap is not None` 里；`direct_chain` 的备忘键在 `cap is None` 时与原元组相同、`period_for` 在 `has_area_budget(p)` 为假时走原来那几行。`direct_chain` / `fluid_chain` / `palette` / `solver_time` 四张表的行都不设预算（预算只在变体文件里），所以它们走的每一行代码与改动前相同。测试（§2）：同一规格"不传 `max_area`"与"`max_area=None`"给出同一组确定性量（解、确定性时间、模型数、放置）；与改动前代码的逐位比对由主会话重跑四张表做。一个松预算（≥ 无预算的解）**不保证**给同一个解（它改变第 1b 阶段的探测宽度），不作为 §7 的论据。

### 0.3 产率作为目标项：几种做法

产率与类型的关系（`plans()`）：类型 = 每周期 b 台末端机 + 各中间配方 `ceil(b × 精确比)` 台，周期数 k；能力 = k × b × 单机速率。给定机器数上限 M，类型 (b, k) 可行的必要条件是 `k × 每周期台数 ≤ M`；给定面积上限 A，可证的必要条件是 `k × 每周期机器占地 ≤ A`。所以**候选产率是有限离散集**：所有满足上限的 (种类, b, k) 的能力。

| 做法 | 成员数 / 求解次数 | 预算 | 精确还是下界 | 能否保持 §7 | 取舍 |
| --- | --- | --- | --- | --- | --- |
| (i) 模型内按产率分层：把"选类型"放进一个 CP-SAT 模型（每个类型一套摆放变量 + 选择变量），目标先产率 | 1 个大模型 | 一份 | 证明完才精确 | 新模型、新驱动阶段，不碰默认路径 | 排除：模型尺寸 × 类型数，E1 的数据说一个 `full` 级成员 50 确定性秒都没有首解；还要改两个驱动的阶段（F2 已排除，理由不变） |
| (ii) 按产率二分调用现有生成 | ⌈log₂ 候选数⌉ 次生成 | 每次一份 `time_limit` | 二分假设单调；产率与可行性**不单调**（k 整除的跳变、时间盒的偶然：F2 的 `frontier` 专门标"非单调"），二分会跳过可行的大产率 | 能 | 排除：不单调时给错答案，且无"精确"可言 |
| (iii) 扫产率（F2 现状） | 候选数次生成（变体文件列多少就多少），并发 | 每成员一份 | 只在试过的取值里；`frontier` 标 exact / lower bound | 能 | 保留为对照：贵（`knobs-circuit-rate` 12 个成员 263.6 s，面积组每个失败产率 136–148 s） |
| (iv) **自上而下扫候选**：从数据算出上限内的全部候选产率（零成本），从大到小逐个调用现有生成（同一组约束），第一个可行的就是最大；更大的候选全部可证失败（`constraint` / `proven` / `rejected`）→ `exact`，有一个因时间或未证明失败 → `lower bound` | 失败候选数 + 1 次生成（机器数上限下大于最大可行的候选不存在时：0 次失败） | 每次一份 `time_limit`（同一个确定性预算，所以每次的结果与单独跑那个产率相同） | 精确 / 下界，按上面的规则 | 能：新字段 `maximize_rate` 默认关，关时 `generate` 不走新代码 | **取** |

(iv) 为什么"候选之外的产率"也被覆盖：任一产率 r 的 `plans(r)` 里每个类型的能力 ≥ r；若它在上限内，它的能力就是一个候选 c ≥ r，且 `target_rate = c` 时 `plans()` 产生同一个 (b, k)（k = ⌈c / (b × 单机速率)⌉），同一个求解。所以"最大可行能力"只需在候选上找；高于最大候选的产率，每个类型都超上限，是 `constraint`（零成本）。面积上限下候选只是被占地下界放行；真正可行与否要求解，而 (b) 让窄预算的大 k 候选在驱动的 `_bounds` 上零成本证明不可行。

**入口**：`DirectChainParams.maximize_rate: bool = False`（成员字段，`base` / `params` / `grid` 里都能写）。为真时 `target_rate` 是**下限**（只看 ≥ 它的候选），必须同时给 `max_machines` 或面积预算（否则候选无界：`rejected`）。行的单元是最大可行候选那次生成的单元（预测产率 = 它的 `predicted.throughput`），`unit.meta["max_rate"]` 记全部候选、每个试过的候选的状态 / 失败种类 / 墙钟、`bound`（`exact` / `lower bound`）；行里复制成 `max_rate`，`.md` 多一节 "Maximized rate"。表的 `rank: "rate"` 照常。一个候选都不可行 → 行 `infeasible`，原因是各候选原因的拼接（失败种类按 `classify` 的优先级）。

排除：自动放宽（换带、加机器）——不做；在组合驱动里并发跑多个候选——候选之间有"更大的先"的序，并发会烧掉多半用不上的小候选的预算，而组合驱动的每个成员已经占着槽位。

### 0.4 验收（§3 的 10A 行）与怎么测

1. 电路 2/s 预算 120 在 60 s 盒内给出 ≤ 120 格的周期：重跑 `knobs-circuit.json`（`FGEN_PORTFOLIO_CORES=4 --procs 1`），差异段应显示 `c1`/`c2` 的 `over-budget` 行变成 `ok`（`c3` 的早期组件清单里没有 substation 与红带：99 格解不在清单里，可能仍无解，那应是 `constraint` 或 `over-budget`）。
2. 红瓶 1/s 预算 300：`knobs-red.json` 给 1:5 ×2 或更好。
3. 最大产率模式在机器数 ≤ 10 的电路上给 4/s，墙钟 ≤ 263.6 / 2 = 131.8 s：新变体文件 `config/variants/max-rate-circuit.json`。

## 1. 实现

纸上方案照做，没有改方向的地方。

- `src/fgen/solve/cpsat.py`：`solve(..., max_area=None)`。随时可用驱动 `_anytime(..., area_cap=None)`：`w_cap(h) = max_width if area_cap is None else min(max_width, area_cap // h)`，`w_top` 从 `w_cap` 起算；第 1a 阶段的宽松尺寸裁到 `w_cap`（裁后 `_bounds` 放不下的丢掉、同尺寸同骨架去重），只在有上界时；第 1b 阶段的静态带行、屏、最宽探测都在 `w_cap(h)`；`prove` 下非面积预设的逐宽扫到 `w_cap(h)`；非面积预设的"永不关闭"改成"有上界且一个周期都没有时可以关闭"。证明驱动 `_proved(..., area_cap=None)`：每个高度的初始 `w_hi` 从 `w_cap` 起。子周期铺排的小规格得 `max_area // g`；第 0 级（首选等级）与全调色板两次 `_anytime` 都带 `area_cap`。
- `src/fgen/gen/direct_chain.py`（胶水）：`_memo_key`（有上界时追加 `("max_area", cap)`，否则原元组）、`period_cap(pl, p)`（CP-SAT 求解器布局且设了预算时 `min(max_period_area, max_area // k)`，否则 None）、`solve_period(..., max_area=None)`（非 CP-SAT 给上界报错；没有上界时 `cpsat.solve` 的调用不带新关键字）；`period_for`：上界进两次求解（1 份与 k 份道容量），无周期时 `_no_period_within`（`proven` → `task constraint: … proven: no N-machine period of at most C tiles`，否则 `over budget: … within the time box`）；`_budgeted(..., cap)` 记 `area_budget.in_model = {"period_cap": C}`（有上界时不写 `binding`：没有无预算的解可比）。`DirectChainParams.maximize_rate`（`KNOB_DEFAULTS`：默认值不进 `params_json`，`LEGACY` 跟着有），`generate` 开头为真时转 `max_rate.generate`。
- `src/fgen/gen/max_rate.py`（新模块，不是单元家族）：`candidates(p, gd)`、`generate(p, gd)`，见模块 docstring 与 §0.3。
- `src/fgen/compare/`：`families.DirectChainFamily.check` 校验 `maximize_rate` 是布尔；`describe` 把 `unit.meta["max_rate"]` 抄进行；`runner.solution_params(row)`：库里这一行的解按实际生成的产率归档（去掉 `maximize_rate`、`target_rate` 换成找到的产率）；`table.max_rate_md`（"Maximized rate" 一节）；`FAILURE["over-budget"]` 的说明改成两种口径都覆盖。
- `src/fgen/gen/portfolio.py`：只改模块 docstring 的 F2 一句（成本尺度段未碰）。
- 变体文件 `config/variants/max-rate-circuit.json`（机器数 ≤ 10、面积 ≤ 280 两个成员，`rank: rate`）；`config/variants/README.md`、`docs/scripts.md` 更新。

### 测试（`tests/test_constraints.py`，14 个，13 s）

| 项 | 测试 |
| --- | --- |
| §7 | 同一规格（全调色板 2:1 x1，3 s 盒）"不传 `max_area`"与"`max_area=None`"的解、见过的周期、确定性时间、模型数、剪枝计数、证明标志、预算花费逐项相同；无预算时备忘键 = 原元组、`cpsat.solve` 的调用不带 `max_area`、`info` 里没有 `area_budget` |
| 上界 | `period_cap` 的两种预算与 k、穷尽后端与手写基线为 None；上界进备忘键与 `cpsat.solve` 的调用 |
| 模型内 | 给定调色板 2:1 x1：证明驱动的最小面积 − 1 → 随时可用驱动（`compact` 与 `cheap`）和证明驱动都 `proven` 无解；= 最小面积 → 有解且每个候选 ≤ 上界；经 `generate`：`area_budget.in_model`、低于最小 → `constraint`（"proven: no 3-machine period"） |
| 诚实失败 | 替身：无周期且超时 → `over-budget`（原因带上界），证明了 → `constraint` |
| 最大产率 | 候选 = 从 `plans()` 推出的全部 k × 周期产率（≤ 上限），降序去重；高于最大候选时 `constrain` 一个类型都不留；下限；无单元上限 / 只有周期上限 → `rejected`，上限太小 → `constraint`；穷尽后端 `max_machines=6`：取最大候选、`exact`、单元与直接在那个产率生成的相同；替身：更大候选 `time-box` → `lower bound`，全 `constraint` → `exact`，全失败 → 原因每个候选一段、种类 `time-box`；表行 `max_rate`、`solution_params`、"Maximized rate" 节、错类型加载报错；新变体文件能加载 |

## 2. 验收（§3 的 10A 行）

全部 `FGEN_PORTFOLIO_CORES=4 uv run --extra solver fgen compare … --procs 1`，表在 `compare/`，解进 `blueprints/`。机器上同时有 10B/10C/10E 在跑，负载见各表表头（`knobs-circuit` 3.12 → 8.32，`knobs-red` 8.32 → 7.65，`max-rate-circuit` 2.44 → 3.63），墙钟只作量级；确定性预算下解不受负载影响（`wall_capped` 全 0）。

| 项 | 判据 | 结果 | 达标 |
| --- | --- | --- | --- |
| 电路 2/s 预算 120 | 60 s 盒内 ≤ 120 格的周期 | `knobs-circuit` 的 9 个预算成员**全部 `over-budget` → `ok`**（差异段逐行列出）：3:2 x1 `reach` 级 9x12 = 108 格，首解 6.3–10.5 s，成员墙钟 50–94 s；`compact` / `fewest` 键 (5, 108, 3, 11)，`cheap` (5, 108, 3, 13)；早期组件清单下（无 substation、红带）同样 108 格（`no-underground` 级） | 是 |
| 红瓶 1/s 预算 300 | 1:5 ×2 或更好 | 9 个预算成员**全部 ok**（F2 时 `cheap` 三行 `over-budget`）：1:10 x1 `reach` 25x12 = 300 格、**11 台**（1:5 x2 是 12 台、280 格）。按 `fewest`（机器数先）它更好、按面积（`compact` 的单元口径）1:5 x2 更小；默认 `type_rank: plans` 取 `plans()` 序第一个有解的类型，所以是它。**缺陷**：`c1`/`c2` 的解 102 根杆、24 爪（第 1b 阶段在 `B // h` 宽的探测解，第 3 阶段的打磨在盒内没改进它）；`c3`（早期清单，`no-underground` 级）同尺寸 13 杆 22 爪 | 是（按机器数）；杆数是待办 |
| 最大产率，电路机器数 ≤ 10 | 4/s，墙钟 ≤ `knobs-circuit-rate` 263.6 s 的一半（131.8 s） | `max-rate-circuit` 的 `machines-10`：候选 4 3 2 1（数据推出），只试 4/s 一次 → 3:2 x2 reach 19x7，`exact`，**42.2 s** | 是 |
| 最大产率，面积 ≤ 280（附加） | — | 候选 12 10 9 8 7 6 5 4 3 2 1：12、10、9、8、7 为 `constraint`（0.03–0.97 s，宽度上界下驱动零成本证明），6、5 为 `over-budget`（42.2 s、8.9 s），4/s ok（2 份 11x11 = 242 格），`lower bound`，**101.7 s**；F2 的扫产率在同一组里 5、6/s 各烧 136–148 s 的 `time-box` | — |
| 四张求解表默认路径逐位不变 | 主会话重跑 | 见 §3；本轮不跑 sweep | 待主会话 |

`knobs-circuit` 的无约束三行与 F2 的表同解（差异段只有名次变化）。`knobs-red` 的 `c0-free/cheap` 换了解（`b1fa05b2eab1206f` → `d6d513f4ef0f80c8`，键相同 (11, 420, 9, 22)，级别 `no-underground` → `full`）：这一行不设预算，所以拿 `1931d70` 的源码（`git archive`，`sys.path` 指过去）与本分支各跑一次这一个成员：**两边都是 `d6d513f4ef0f80c8`**——换解与 10A 无关，是 F2 表与现在之间已有的差异（同键的级别平手，9 记录过的多 worker 不可复现一类），按 §7 是同键换解，不算退化；它不在四张求解表里。

## 3. §7 怎么保证

1. 结构：不设预算时 `period_cap` 返回 None；`solve_period` 的备忘键是原元组、`cpsat.solve` 的调用不带新关键字；`solve` 里 `max_area=None` 传给子周期、第 0 级、全调色板与证明驱动，每处新表达式在 `None` 时求值为原表达式（`w_cap(h) == max_width`），第 1a 阶段的裁剪与 `cheap` 的关闭条件都包在 `area_cap is not None` 里。`maximize_rate` 默认 False，`generate` 不进 `max_rate`；`params_json` / `LEGACY` 不含它的默认值。四张求解表（`direct_chain`、`fluid_chain`、`palette`、`solver_time`）的用例都不设预算、不设 `maximize_rate`。
2. 测试：`test_no_bound_is_the_unchanged_driver`（解、见过的周期、确定性时间、模型数、剪枝、证明标志、预算花费逐项相等）、`test_memo_key_and_solver_call_without_a_budget`。
3. 对照：上面 `c0-free/cheap` 的新旧源码同成员同解。逐位对照四张表由主会话在空机上做（§4）。

一个松预算（≥ 无预算解）**不保证**同解：它改变第 1b 阶段的探测宽度（`knobs-circuit` 里预算 120 下 3:2 x1 得 108 格，比无预算的 133 格还小——预算把预算花到了窄宽度上）。这不是 §7 的范围（设了预算就是新分支）。

## 4. 给主会话的重跑命令（空机、串行）

```sh
# 默认路径逐位不变（除计时列）：合并前后各跑，对照 jsonl
uv run --extra solver fgen sweep solver-time
uv run fgen sweep direct-chain
uv run --extra solver fgen sweep fluid
uv run --extra solver fgen sweep palette
uv run --extra solver pytest -m "not headless"
# 10A 的验收表（本轮已跑、已进仓库；空机重跑看墙钟）
uv run --extra solver fgen compare config/variants/knobs-circuit.json --procs 2
uv run --extra solver fgen compare config/variants/knobs-red.json --procs 2
uv run --extra solver fgen compare config/variants/max-rate-circuit.json --procs 2
# 可选：F2 的其余预算表，看 over-budget 行变化
uv run --extra solver fgen compare config/variants/knobs-circuit-rate.json --procs 2
uv run --extra solver fgen compare config/variants/knobs-green.json --procs 2
```

## 5. 没做 / 待定

- 没跑四张求解表（任务书禁止）、`knobs-green*`、`knobs-*-rate`。
- 红瓶预算 300 的解杆数过多（102 杆）：预算下首解来自 `B // h` 宽的探测，打磨阶段在盒内没改进；可能的修法是有预算时把打磨预留调大或对首解所在尺寸先跑一次带目标的模型——改驱动，另立。
- `type_rank: plans` 下"更好"按 `plans()` 序（机器少）；要按面积选类型，用 `type_rank` 的单元预设（已有）。
- 最大产率模式顺序试候选，不并发；面积上限下失败候选的成本仍是每个一份盒子（本轮 6/s 42 s）。
- `maximize_rate` 只在直插链家族；站点家族没有。
- `docs/VERIFY.md`：没有新的凭记忆数值（候选、上界、占地都从种子与 `plans()` 算），未改。

## 6. 检查

- `uv run ruff check src tests`、`uv run ruff format --check src tests`：过。全仓库 `ruff check .` / `format --check .` 各有 1 处在 `scripts/extract_seed.py:65`（主线 `af22823` 加油链 `ADD` 表时的长行），不是本分支的改动，未碰（10B/10C 也在改那张表）。
- `tests/test_constraints.py` 14 个、`test_knobs.py` / `test_portfolio.py` / `test_compare_runner.py` 63 个：全过。
- `uv run --extra solver pytest -m "not headless"`（2026-11-06，空机）：**467 过、7 败**，12 分 20 秒。7 个都在 `test_fluid_chain.py`（6 个）与 `test_palette.py::test_costs_derive_from_the_recipes`（1 个），**拿 `1931d70` 的源码（`PYTHONPATH` 指向 `git archive` 出的 `src`）跑这两个文件是同样的 7 个失败**：是主线 `af22823` 给种子加了油链配方（石油气有了配方：`test_palette` 断言"原料没有配方"、流体链的一段式规划因此变了）引起的，与 10A 无关。主会话重跑 `fluid_chain` 表前要先处理它。
