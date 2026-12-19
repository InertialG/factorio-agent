# 10-fixes：小修一批（plan-phase10 任务 10E）

分支 `phase10/fixes`（接 `fgen` 的 `1931d70`）。同机另有三个代理（10A、10B、10C）：不跑 `fgen sweep`、不起服务器；
唯一的 `fgen compare` 是验收命令（`FGEN_PORTFOLIO_CORES=4 … --procs 1`，表写进草稿目录，不进仓库）。五项各自独立，
每项先写复现测试（修之前红），再修，一项一个提交。

| 项 | 提交 | 复现测试 | 结果 |
| --- | --- | --- | --- |
| 1 组合驱动 `KeyError` | `9c8d80b` | `tests/test_portfolio.py::test_cost_scale_ignores_the_selected_levels` | 修好；默认路径的成本尺度输入不变 |
| 4 `--choose` 写 `Infinity` | `6cc8825` | `tests/test_compare_runner.py::test_choose_writes_standard_json` | 修好；旧文件能读，写回是标准 JSON |
| 3 事实文件的机器维度 | `470a7f8` | `tests/test_recipe_heuristics.py::test_chain_facts_machine_dimension` | 加了 `machines` 与 `selection.machine`，只加键 |
| 2 `ask chain` 静态否定慢 | `ca12c1c` | `tests/test_recipe_heuristics.py::test_chain_facts_static_budget` | 确定性预算；绿瓶不上带从 >30 分钟到 205 s，上带的答案逐项不变 |
| 5 产率扫前判掉 | `b2d1602` | `tests/test_knobs.py::test_area_budget_below_the_solver_floor_is_decided_before_solving` | **部分**：求解器自身的尺寸下界判掉一部分类型，验收的两行仍 time-box（§5） |

## 1. 组合驱动不选 `full` 级时的 `KeyError`（9-e2 §2.1）

- **复现**：`run()` 按类型缓存成本尺度，`plans_full` 只收选中了 `full` 的成员；没选 `full` 时退回**先完成的成员**的规格。
  测试用替身 `_solve_member`（每个成员的周期放下它调色板里的每种实体，不建 CP-SAT 模型），`levels=("reach", "no-underground")`、
  一个槽位（`reach` 先完成）：修前 `presets.metrics` 抛 `KeyError: 'inserter'`，与 E2 表里的报错相同。
- **修法**：`Member` 带上类型的完整规格（`full` 字段，`compare=False`：成员的相等与哈希不变，`test_default_members_unchanged` 照旧），
  `finish()` 的尺度一律按它算，与哪些级别被选、谁先完成无关。默认路径（选了 `full`）原来就是用 `full` 成员的 `pl.spec`，
  与新字段是同一个对象，所以赢家与键逐位不变（测试里同一类型两级的键与默认路径相等）。
- 顺带消掉 9-e2 记的静默问题：同类型两级不再用两种尺度。

## 2. `fgen ask chain` 静态否定慢（9-blind A5）

### 2.1 量

`static_refutation` 不建 CP-SAT 模型：慢在静态带行（`_Ctx._belt_rows`），它对每个（高度，骨架）枚举带在行上的全部排列
（`permutations(range(h), nb)`），有一对通过就返回。实测枚举速度约 2×10⁶ 个排列每秒（单核，`h` = 8–12，`nb` = 6 / 8）。

| 问题 | 静态否定调用 | 最大的规格 | 墙钟（修前） |
| --- | --- | --- | --- |
| 绿瓶 0.5/s，电路板上带（A5 的命令） | 140 次，112 个不同规格 | 26 个骨架、3–6 条带，上界 3.1×10⁷ 个排列；每个 `+iron-gear-wheel` 道型的 reach≤1 级约 4 s（要到 h ≥ 14 才通过） | 静态 58 s，整条命令 60 s（负载 0.7）；无一被否定 |
| 绿瓶 0.5/s，电路板不上带 | 同上 | 全中间物上道的类型 232 个骨架、5–8 条带，上界 5.1×10⁹ 个排列（约 40 分钟一个规格） | 第二个类型 30 分钟未完成（与主会话的观察相符） |

A5 报告的"绿瓶 0.5/s 带静态否定 30 分钟"在空机上用 A5 的命令（上带）复现不了（60 s，E1 记的 93 s 同量级）；
30 分钟这个量级只在电路板不上带时出现：每个全上道类型一个规格就是 5×10⁹ 个排列。

### 2.2 修法

- 预算按**排列数**算，不按时钟：`chain_facts.static_cost(spec)` 在运行前给出每个高度累计要枚举的排列数
  （与 `static_refutation` 的循环同一套骨架与宽度界），是确定的计数。
- `_refutation`：上界 ≤ `STATIC_BUDGET`（3.2×10⁷，约 16 s）照常整段调用；超出时只调用到预算覆盖的最高高度
  （`static_refutation(spec, max_height=top)`，函数本身不改）。那段里有一对通过 → 不被否定，结论精确；那段全否定 → 不能说否定，
  记 `unproven`。
- 事实文件（只加键）：级别上 `unproven`（原因与覆盖到的高度），`reach.unproven`（按爪臂），`reach.decided` 在下界来自未证的一步时为 `false`，
  顶层 `static_budget`。`excluded` 只收被证否定的级别（未证不排除）。
- 预算取 3.2×10⁷：覆盖上带问题里最大的规格（3.1×10⁷），所以上带的事实逐项不变；1×10⁷ 时不上带 102 s，但上带的 12 个
  `+iron-gear-wheel` 类型的 reach 会变成未证。

### 2.3 验证

| 问题 | 预算 | 墙钟 | 类型 | 级别被否定 / 未证 | reach 未决 |
| --- | --- | --- | --- | --- | --- |
| 绿瓶 0.5/s 上带 | 3.2×10⁷ | 62 s（`fgen ask chain` 整条 61 s，负载 6.5） | 28 | 0 / 0 | 0（与修前文件逐项相同，只多 `machines`、`static_budget`） |
| 绿瓶 0.5/s 不上带 | 3.2×10⁷ | **205 s**（负载约 7） | 28 | 0 / 24 | 12 |
| 绿瓶 0.5/s 不上带 | 1×10⁷ | 102 s | 28 | — | — |

目标"绿瓶 ≤ 5 分钟"达成（不上带的最坏情形 205 s）。组合驱动 `startable()` 里同样调用 `static_refutation`（父进程里串行），
不上带的全上道类型同样会卡；这里没改（会改表里成员的 `refuted` 状态，属于 §7 要对照的路径），记为待办。

## 3. 事实文件加机器维度（9-blind A7）

`chain_facts.machine_facts`：从游戏数据找能做该配方的机器（类型 `assembling-machine`、`crafting_categories` 与配方类别相交），
每种给 `crafting_speed`、各周期类型（名、每周期机器数、k、单元机器数、产率）与最少单元机器数；顶层 `machines`，
`selection.machine` 说明怎么选（参数 `machine`），`current` 标出本文件其余部分对应的机器。只调 `plans()`，不做静态否定
（要那台机器的完整事实，带 `--params '{"machine": …}'` 再问）。绿瓶 0.5/s 上带：`assembling-machine-1/2/3` 各 28 个类型，
最少 9 / 7 / 6 台。

## 4. `--choose` 写 `Infinity`（9-blind A8）

站点行没有成本项，`rank_key` 把缺的项排成 `inf`（排序用），`table.write` 与 `VariantSet.save` 用 `json.dumps` 直接写出 `Infinity`。
修法：`compare.variants.finite` / `dumps`（非有限浮点写成 `null`，`allow_nan=False`），表的 `.jsonl`、部分表、`.md` 的元数据注释、
变体文件都走它。排名每次由 `runner.finish` 从行重算，从不读回写下的键，所以 `null` 不影响排序；旧文件里的 `Infinity` 仍能读
（Python 的 `json` 接受），下次写回就是标准 JSON。已有的 `compare/*-site.jsonl`、`config/variants/{engine,advanced-circuit}-site.json`
没手改（主会话重跑或下次 `--choose` 时更新）。

## 5. 产率扫前判掉注定不可行的产率（9-knobs §8 待办 2）

### 5.1 量：任务书给的判据不够

`knobs-green-rate` 的面积组（`max_area=300`）0.75 与 1/s 各烧 948–950 s。任务书建议的判据"类型的机器占地 > 面积预算"
在 `constrain()` 里**已经有了**（F2），它判不掉这两行：0.75/s 最省的类型 `1:1:2:9 x1` 的机器只占 117 格，1/s 的 `1:1:2:12 x1` 占 144 格，
都远小于 300。机器数组能 0.001 s 判掉，是因为机器数本身就是约束量，面积不是。

### 5.2 能证的更紧的界

不建模型能证的最紧的下界，是 CP-SAT 求解自己用的尺寸界：每个（高度，骨架）的模型宽度从 `cpsat._bounds`
（带行占满整行，机器格 + 最少爪数 + 一根杆要放进其余行）起，求解器从不在它下面搜；再加上它的宽松尺寸
（`loose_sizes`，第一阶段的定宽探针）和子周期平铺（`g` 份小规格的界）。`direct_chain.solver_period_floor` 取这些的最小面积，
`floor_reasons` 在设了面积预算、后端是 CP-SAT 时，把 `下界 × k > max_area`（或周期下界 > `max_period_area`）的类型判成
`task constraint:`（`kind` = `constraint`），放在 `constrain()` 末尾（机器占地先判，原来的行文字不变）。毫秒级。

能不能更紧：静态带行（只对无地下带的级别有效）能把机器排不进宽度的情形再筛掉，但 `full` 级有地下带、带行不完整，
它的界只能是 `_bounds`，而类型只有全部级别都判掉才能不开成员。所以静态判定到此为止，剩下的要靠 10A 把面积放进模型。

核对：仓库蓝图库里 297 个直插链周期（CP-SAT、求解器布局）面积全部 ≥ 其类型（同基名里最小）的下界，没有反例；
`knobs-green-rate` 里每个有解行的周期面积 ≥ 该类型的下界（测试里逐行核）。

### 5.3 验证

| 产率 | 类型（`max_area=300`） | 修前开成员的类型 | 修后 |
| --- | --- | --- | --- |
| 0.25 | 28 | 28 | 28 |
| 0.5 | 28 | 28 | 25（判掉的都排在赢家之后，赢家与失败行不变） |
| 0.75 | 28 | 28 | 19（最省的 `1:1:2:9 x1` 下界 176 / 192 格） |
| 1 | 28 | 28 | 8（`1:1:2:12 x1` 下界 224 / 240 格） |

验收命令 `FGEN_PORTFOLIO_CORES=4 uv run --extra solver fgen compare config/variants/knobs-green-rate.json --procs 1 --only area-300@0.75,area-300@1`
（表写进草稿目录，23:01–23:24，负载 7.6 → 9.6 → 3.1）：

| 行 | 修前（9-knobs §8，`--procs 2`，负载 8.6–11） | 修后 | `kind` |
| --- | --- | --- | --- |
| `area-300@0.75` | 948 s | 1035 s（19 个类型仍开成员；负载更高，墙钟没降） | `time-box`（失败行同前：`1:1:2:9 x1: reach: solver found no 13-machine period (timed out …)`） |
| `area-300@1` | 950 s | **297 s**（8 个类型） | `time-box` |

**验收没达到**：两行不能秒级判成 `constraint`。0.75 与 1/s 最省的类型在求解器的搜索界内可能有 ≤ 300 格的周期，静态判定证不了没有；
要么靠 10A 的模型内面积约束（time-box 变成证明或更早的不可行），要么接受 time-box。

## 6. 测试与登记

- `uv run ruff check . && uv run ruff format --check .`：`src`、`tests` 两项都过；全仓库两项都只报 `scripts/extract_seed.py:65`（E501 与格式，`af22823` 加的流体表那一行），
  主线原样（本分支没碰）。
- 本任务改动相关的测试文件全过：`test_portfolio`、`test_recipe_heuristics`、`test_compare_runner`、`test_compare`、
  `test_compare_variants`、`test_knobs`。
- 全量 `FGEN_PORTFOLIO_CORES=4 uv run --extra solver pytest -m "not headless"`：458 passed、7 failed（556 s）。7 个失败
  （`test_fluid_chain.py` 6 个：`ValueError: plastic-bar / sulfur: a fluid made and used inside the period` 等；
  `test_palette.py::test_costs_derive_from_the_recipes`：`petroleum-gas` 不再是原料）**在主线基点 `1931d70` 的源码上同样失败**
  （把 `src/` 换回 `1931d70` 跑这两个文件：同样 7 个失败）。原因是 `af22823` 往种子里加了油链配方：`tree()` 把石油气当成链能做的中间物、
  成本表不再把它当原料。与本任务无关，没修（10B 碰流体链与种子，交主会话 / 10B 处理）。
- `docs/VERIFY.md`：本任务没有写下新的游戏数值或约定（排列枚举速度是本机实测，不是游戏常数），无新增条目。

## 7. 与 10A 可能冲突的位置

- `src/fgen/gen/direct_chain.py`：`constrain()` 末尾加了两行（`if not why: why = floor_reasons(p, pl, gd)`），其后新增独立函数
  `solver_period_floor`、`floor_reasons`（在 `constrain` 与 `has_area_budget` 之间）。10A 把 `max_area` 改成模型约束后，
  这个静态判定仍然有用（不开进程），合并时保留调用、按 10A 的 `max_area` 语义核一下 `floor_reasons` 的两个比较即可。
- `src/fgen/solve/cpsat.py`：没改。`solver_period_floor` 与 `chain_facts.static_cost` 读它的内部（`_Ctx`、`_bounds`、`loose_sizes`、
  `undominated`、`solve` / `static_refutation` 的默认高宽）；10A 若改了 `_bounds` 的含义或驱动的搜索界，这两处要跟着核。
- `src/fgen/gen/portfolio.py`：只动了 `Member`（新字段）与 `run()` 里成本尺度的两行。
