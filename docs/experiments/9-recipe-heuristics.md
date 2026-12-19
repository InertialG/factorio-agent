# 9-recipe-heuristics：配方层的启发式限制（plan-phase9 任务 E）

分支 `phase9/recipe-heuristics`（接 `fgen` 的 `432804e`：任务 A、B、C 与任务 E 任务书）。
**这台机器同时在跑主会话的验收基准**（palette、direct-chain、fluid 的求解表与实测），所以本轮只跑了 ruff 与本任务自己的测试文件
（全部是穷尽后端、手写基线或纯算术，不建 CP-SAT 模型）；全量测试、任何 `fgen sweep` / `fgen compare` 真跑都留给主会话（命令见文末）。

## E1 算法侧

### 0. 纸上（动手前）

任务书 §10 E1 四条 + "禁止"一条。要回答的设计问题：

1. **名字从哪来、是否唯一**。`plans()` 的一项由（各段机器数、周期数 k、种类）决定，种类 = 直插（`lane_items` 为空）或两种上道
   （只放最终配方自己的中间物 / 放全部中间物）。只用 `"<配比> x<k>"` 不唯一：绿瓶 0.5/s 的前两个类型都是 `1:1:1:6 x1`
   （道上 2 种 / 3 种中间物），电路 2/s 的 `3:2 x1` 有直插与上道两种。
   - 取：**基名** `"<各段机器数> x<k>"`（任务书的写法，段序与 `ratio` 相同：中间物在前、最终配方在后）选中该配比与周期数的
     所有种类；**全名** = 基名 + 种类后缀，直插 `" direct"`、上道 `" lanes=<物品>+<物品>"`（规格里 `lane_items` 的顺序）。
   - 排除"直插型不加后缀"：那样直插型的全名等于基名，就没有办法只选直插型（测试 `test_capacity_refusals_only_for_selected_types`
     第一版就撞上了：`"3:2 x20"` 同时选中了上道型）。
   - 全名唯一的论证：同一种类内最终段机器数 b 不同则配比不同；不同种类的 `lane_items` 不同（`plans()` 构造种类时去重），后缀不同。
     测试在绿瓶、红瓶、电路三组 `plans()` 上逐个核对。
   - 组合驱动里原有的成员名（`"1:1:1:6 x1 reach"`，单元 meta 的 `portfolio.winner`）**不改**：改了就改了默认行为下的 meta；
     新的全名另走 `Member.type_name`、单元 meta 的 `period_type`。
2. **字段放哪**：`DirectChainParams` 加四个字段（变体文件的 `base` / `params` / `grid` 原样可写，`_typed` 把列表变元组、错字段名报错）：
   `period_types`、`levels`、`members`（`"<类型> <级别>"`）、`type_rank`。取默认值（空 / `"plans"`）= 什么都不选 = 任务 A 的行为。
   "只开指定成员"就是这三个过滤字段本身（写了才过滤，三者取交集）；不另设布尔开关——一个"是否只开"的开关在"不只开"时
   没有可证的含义（开别的成员按什么序？那又是一个偏好）。
3. **合并的级别**：`levels()` 把规格相同的级别合并到更全的名字下（给定调色板时三级都是 `full`）。若只按保留下来的名字匹配，
   `levels: ["reach"]` 在给定调色板上什么也选不中；而它的规格与 `full` 相同，选中 `full` 才对。于是加 `level_covers`：
   每个保留的级别带上与它同规格的所有级别名，选择按"覆盖的名字"匹配。`levels()` 的输出不变（改成从 `level_covers` 取前两项）。
4. **跨类型比较**：任务书要"按单元级的预设键跨类型取赢家"。周期预设（`PRESETS`）的项都是一个周期的；k 不同的类型按周期面积比
   没有意义（红瓶 1:5 ×2 的周期 140 格、单元 280 格；1:10 ×1 是 420 格）。取：
   - `UNIT_PRESETS` = `PRESETS` 的单元版 + `fewest` = (`machines`, `area`, `poles`, `inserters`)；`PRESETS` 本身不动
     （周期求解器拿到 `machines` 会崩：一个周期类型的机器数是规格定的，不是周期的项；`test_palette` 也钉着 `PRESETS` 的三项）。
   - `unit_metrics(per, k, gd, sc)`：周期项 × k（`kinds` 不乘），成本用精确分数（不同类型的成本尺度可以不同），
     `machines` = 放置里类型属于 `MACHINE_TYPES` 的实体数 × k（不写机器名）。键是这些项的元组，按词典序比。
   - **取消仍按结论**：`type_rank="plans"` 时与 A 相同（有解类型之后的成员取消）；单元预设时"晚到"不再是输的理由，不取消；
     唯一的例外是预设以 `machines` 开头（`fewest`）：机器数在求解前就知道（规格的段数 × k），已有解的单元机器更少时，机器更多的
     成员不可能赢，取消。论证：真正的赢家（所有成员都跑完时键最小者）机器数最少，只有"已有解的单元机器严格更少"才取消一个成员，
     所以赢家永远不会被取消；赢家只依赖成员自己的确定性结果，与槽位数、完成顺序无关（同 A）。
   - 平手：`plans()` 序 → 周期键 → 更全的级别（同 A 的"平手取 `full`"）。
   - 顺序驱动（证明驱动、穷尽后端、手写基线）也认 `type_rank`：每个选中的类型都跑，按同一个单元键取最小。
5. **事实，不给偏好**：`chain_facts(p, gd)` 只给能从种子数据算出、或由已有的精确松弛证明的量；排除只有两种理由：
   `throughput`（驱动在求解前已经做的 `_capacity_problems`：某物料的速率超过调色板里最快的一条带）与 `static`
   （每个子调色板级别都被 `static_refutation` 否定——8C 的静态带行，精确松弛）。
   **爪臂**：任务书要"最远的爪臂需求"。没有一个只看配方的、可证的闭式（机器 N/S 侧够得着几条带取决于骨架、高度、爪的取放格；
   带下地后带行不是整行），所以取"可证的下界"：按调色板里爪的够距（爪到最远取 / 放格的格数，从数据算）从小到大，
   只用够距 ≤ r 的爪、不用地下带，`static_refutation` 不否定的最小 r。被否定 ⇒ 在求解器的尺寸界内没有周期（精确松弛），所以这是
   "不用地下带时至少要 r 格够距"的证明，不是"通常需要"。流体配方不判（`decided: false`）。

### 1. 实现

- `src/fgen/gen/direct_chain.py`：四个字段；`SELECTION_DEFAULTS`、`params_json`（行与单元 meta 里的 `params` 去掉取默认值的
  选择字段，旧表的参数字节与键都不变；`LEGACY` 也加上它们，`asdict` 出来的键与旧行相同）；`type_base` / `type_name` /
  `type_matches` / `split_member` / `select_plans`（错名字报 `Infeasible` 并列出可选名）/ `level_selected` / `selects_all`；
  `_check_names` 校验级别名与 `type_rank`；`generate`：组合驱动之外的选择（只 `full` 级可跑，其余记一行"需要组合驱动"）、
  `type_rank` 的跨类型取最小；单元 meta 加 `period_type`、`level`。
- `src/fgen/gen/portfolio.py`：`level_covers`（`levels` 改为取它的前两项）；`members` 按选择过滤（默认分支照旧枚举 `plans()`）；
  `run`：`beaten()` 统一取消判据（默认 = `plan > decided()`，与旧代码同一个表达式），单元预设的赢家与失败行；
  `Result.unit`（只在 `type_rank` 下有，行里才多 `type` / `unit`）；`Outcome.extra`（只在 `type_rank` 下有 `type_rank`）。
- `src/fgen/solve/preset.py`：`UNIT_PRESETS`、`unit_metrics`、`unit_key`。
- `src/fgen/gen/chain_facts.py`（新）：`chain_facts(p, gd, static=True)`、`type_facts`、`reach`；格式 `fgen-chain-question/1`。
- `src/fgen/cli.py`：`fgen ask chain --recipe R --rate X [--params JSON] [--no-static] --out q.json`（`--params` 是变体文件
  `base` 那样的链参数，经同一个 `_typed` 校验）；`compare --rank` 多了 `fewest`。
- `src/fgen/compare/`：`RANKS` 加 `fewest`；`Family.unit_metrics`（直插链：`period.unit_metrics`，别的家族：面积等 + 预测的机器数）；
  `rank_key` 对单元预设读单元项；直插链行的 `period` 多 `type`、`level`、`unit_metrics`；`.md` 对直插链家族多一列 "type / level"，
  表头说明单元预设的口径；`params_json` 走 `direct_chain.params_json`。
- 四个特征化 sweep（direct-chain、fluid、palette、solver-time）行的 `params` 改用 `params_json`（默认时与旧行逐字节相同）。
- 测试 `tests/test_recipe_heuristics.py`（25 个，3 s）：命名唯一且与 `plans()` 对应、任务书的名字存在（红瓶 1/s 的 `1:5 x2`、
  `1:10 x1`，绿瓶 1/s 的 `1:1:1:6 x2`）、`select_plans`（基名选中所有种类、全名选一个、错名报错）、错级别 / 错 `type_rank` 报错、
  **默认成员 = 任务 A 的构造**（测试里抄了一份 A 的 `members`，在绿瓶 / 红瓶 / 电路上逐项相等；把所有类型名与所有级别显式写上也相等）、
  `level_covers`、过滤（级别、精确成员、交集、合并级别）、容量拒绝只对选中类型、`params_json` 与 sweep 键、变体文件解析、
  顺序驱动的 meta / 选择 / 子调色板拒绝 / `type_rank`（手写基线；用 monkeypatch 反转面积项证明"后面的类型能赢"）、`unit_metrics`、
  组合驱动（穷尽后端、单槽、进程内）默认与"显式全选"同赢家同状态、`summary()` 默认无新键、`fewest` 取消 6 台的类型、
  反转面积的 `compact` 不取消且后面的类型赢、`chain_facts`（电路：名字、段、份额按数据核对、上道 / 直插、级别、爪臂下界；
  40/s 给定调色板：排除只因吞吐，且被排除的恰是有料超带的类型）、`fgen ask chain`、对照表按 `fewest` 比单元而 `compact` 比周期、
  `.md` 的 "type / level" 列。

### 2. 默认行为不变的论证（§7；"解集、确定性时间、放置哈希不变"）

不改的：`cpsat.py`（随时可用驱动、证明驱动、`static_refutation`、`undominated`）**一字未动**；`plans()`、`_tag`、`period_for`、
`solve_period`、`levels()` 的输出、`Member.name` 都没动。

默认（四个字段都取默认值）下每条改过的路径：

| 路径 | 默认时 | 依据 |
| --- | --- | --- |
| `portfolio.members` | `selects_all` → `enumerate(plans())`，每个类型的级别取 `level_covers` 的 (名, 规格)，与 `levels()` 同序同值 | 测试：与抄下来的 A 版逐项相等（绿瓶 84 个成员、红瓶、电路） |
| `portfolio.run` 取消 | `beaten(r)` = `r.member.plan > decided()`，与旧代码同一表达式；运行中的杀进程判据同 | 代码同构；测试：默认与显式全选同状态序列 |
| `portfolio.run` 赢家 / 失败行 | `cross=False` 分支是旧代码原样（`pref` 移到分支外，值相同） | 同上，赢家、键、`failures` 相同 |
| `Outcome.summary()` / `Result.row()` | `extra={}`、`unit=None` → 键与值和旧的相同 | 测试：默认 summary 无 `type_rank`、成员行无 `type` / `unit` |
| `DirectChain.generate` 顺序循环 | `selects_all` → `plans(p, gd)`；`type_rank=="plans"` → 第一个有解即 `break`，与旧代码同 | 代码同构 |
| 单元 meta | 多了顶层 `period_type`、`level`；`params` 去掉默认值的新字段 = 旧的 `asdict` | 蓝图只取 layout 与 icon（`unit_to_blueprint`），哈希不受影响；sweep 的行只拷 `period` / `periods` / `ratio` |
| sweep 行的 `params` | `params_json` = 旧的 `asdict`（默认时） | 测试：`_key(asdict(p)) == _key(params_json(p))`；`test_palette::test_sweep_rows_keep_their_measurements` 过 |
| 对照表 | 直插链行的 `period` 多 `type` / `level` / `unit_metrics`，`.md` 多一列；排序、赢家、`diff`（按状态 / 蓝图）不变 | 表是生成物，新列是任务要的；`compact` / `cheap` / `simple` / `first` 的 `rank_key` 走旧分支 |

没有验证的：真跑。组合驱动的成员都是 CP-SAT 模型，默认路径"放置哈希不变"的实证要主会话在基准结束后跑（下面的命令）；
本轮按约定不跑 sweep 与 compare。

### 3. 数字（共享机器，主会话的基准在跑，只作量级）

- `fgen ask chain`：红瓶 1/s 14 个类型 0.3 s；电路 2/s 0.1 s；绿瓶 0.5/s（`belt_inputs` 电路板）28 个类型 **93 s**（几乎全在
  `static_refutation`：全调色板去掉地下带后骨架多、每个高度的带行排列多；`--no-static` 跳过）。
- 静态事实在这三组上**一个类型也没排除**：所有类型的 `reach` / `no-underground` / `full` 级都不被否定，爪臂下界都是 1 格。
  也就是说，9-portfolio 里"绿瓶要长臂爪"不是静态可证的事实（快速爪 + 不下地的模型在静态松弛下可行，是 CP-SAT 在盒内找不到）——
  这条只能在对照表里由成员的结果说，不能写成排除理由。

### 4. 给 E2 的问题文件示例

```sh
uv run --extra solver fgen ask chain --recipe automation-science-pack --rate 1 --out q-red-1.json
uv run --extra solver fgen ask chain --recipe logistic-science-pack --rate 0.5 \
    --params '{"belt_inputs": ["electronic-circuit"]}' --out q-green-0.5.json      # 约 1.5 分钟
uv run --extra solver fgen ask chain --recipe logistic-science-pack --rate 1 \
    --params '{"belt_inputs": ["electronic-circuit"]}' --out q-green-1.json
```

文件顶层：`format`、`recipe`、`target_rate`、`machine`、`params`、`palette`（爪：名字 / 够距 / 每秒件数；杆；带：一道 / 整带每秒件数；
地下带：最大距离）、`levels`（每级的调色板与它覆盖的级别名）、`static_bounds`、`types`、`excluded`、`selection`（四个字段的含义、
`unit_presets`）。红瓶 1/s 的 `types`（摘要，`order` 就是 `plans()` 序 = 默认的平手序）：

| order | type | 台 | k | 产率 / 富余 | 铁板占一道黄带 | 齿轮 | 爪臂下界 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | `1:10 x1 lanes=iron-gear-wheel` | 11 | 1 | 1.0 / 0 | 0.267 | 道上，每周期占 0.133 | 1 |
| 1 | `1:5 x2 lanes=iron-gear-wheel` | 12 | 2 | 1.0 / 0 | 0.267 | 道上，每周期占 0.067 | 1 |
| 2 | `1:6 x2 lanes=iron-gear-wheel` | 14 | 2 | 1.2 / 0.2 | 0.32 | 道上 0.08 | 1 |
| 3 | `1:4 x3 direct` | 15 | 3 | 1.2 / 0.2 | 0.32 | 机器到机器 | 1 |
| 4 | `1:2 x5 direct` | 15 | 5 | 1.0 / 0 | 0.267 | 机器到机器 | 1 |
| … | （共 14 个，至 `1:1 x10 lanes=iron-gear-wheel`，20 台） | | | | | | |

一个类型的完整条目（`types[1]`，节选）：

```json
{
  "type": "1:5 x2 lanes=iron-gear-wheel", "base": "1:5 x2", "order": 1, "kind": "lane",
  "lane_items": ["iron-gear-wheel"],
  "stages": [{"recipe": "iron-gear-wheel", "machines": 1}, {"recipe": "automation-science-pack", "machines": 5}],
  "machines_per_period": 6, "periods": 2, "machines": 12,
  "rate_per_period": 0.5, "rate": 1.0, "over_target": 0.0, "exact_ratio": [1, 10],
  "belts": [
    {"material": "iron-plate", "role": "input", "per_s": 2.0, "belt_share_fastest": 0.044444,
     "lane_share": {"transport-belt": 0.266667, "fast-transport-belt": 0.133333, "express-transport-belt": 0.088889}}
  ],
  "intermediates": [
    {"item": "iron-gear-wheel", "on": "lane", "supply_per_s": 2.0, "demand_per_s": 1.0, "surplus": 1.0,
     "lane_share_per_period": {"transport-belt": 0.066667, "fast-transport-belt": 0.033333, "express-transport-belt": 0.022222}}
  ],
  "throughput_problems": [],
  "reach": {"min_reach_without_undergrounds": 1, "decided": true, "by_reach": {"1": null, "2": null}},
  "levels": [{"level": "reach", "covers": ["reach"], "refuted": null}, {"level": "no-underground", "covers": ["no-underground"], "refuted": null},
             {"level": "full", "covers": ["full"], "refuted": null}]
}
```

E2 的 agent 读这个文件写变体文件：限制成员用 `members` / `period_types` + `levels`（每条带一句理由），放开成员用
`{"type_rank": "fewest"}` 或默认（全类型、全级别），表用 `"rank": "fewest"`（单元级）或 `compact`（周期级，同 k 时才可比）。
变体文件的写法见 `config/variants/README.md`"直插链的成员字段"。

### 5. 主会话要跑的验证（基准结束后，空机串行）

```
uv run ruff check . && uv run ruff format --check .
uv run --extra solver pytest -m "not headless"                     # 全量（含本任务 25 个）
uv run --extra solver fgen sweep palette                           # 默认路径：每行 blueprint_sha 应与 A 合并后的表相同
uv run --extra solver fgen sweep solver-time --only green-r0.5-portfolio   # 组合驱动默认：放置哈希 d5ec44ca603e6e78、成员 det s 相同
uv run --extra solver fgen sweep direct-chain                      # 证明行：不经组合驱动，应逐行相同
uv run --extra solver fgen sweep fluid                             # 同上
```

（`characterization/*.jsonl` 的 `params` 在默认值时与旧行逐字节相同，所以这几张表的 diff 只应有计时列。）
可选的第一张 E1 对照表（真跑，留给主会话或 E2）：红瓶 1/s，`members: ["1:5 x2 reach"]`、`["1:10 x1 full"]` 与放开的
`type_rank: "fewest"` / `"compact"` 并排，`rank: fewest` 与 `compact` 各看一遍（9-portfolio 待办里 1:5 ×2 对 1:10 的那道题）。

### 6. 未做 / 待定

- 没有真跑任何 CP-SAT 成员（见上）；E1 的"跨类型由 `rank` 决定"在真题上的效果（红瓶 1:5 ×2 是否在 `compact` 单元键下胜出）等对照表。
- `type_rank` 取不以 `machines` 开头的预设时，所有选中成员跑满各自预算（总墙钟 = 最慢的成员）；要省就得配合 `members` /
  `period_types` 先限制——这正是 E2 要做的判断，代码里没有加默认限制。
- 爪臂下界只是静态松弛的下界，在这三组配方上都是 1；更强的可证事实（例如按骨架数一个阶段必须够到的带数）需要新的证明，本轮没做。
- `_belt_suggestions`（`suggest=True` 时的建议）不看选择字段，按全部类型给建议。
- `docs/VERIFY.md`：本任务没有凭记忆写下的游戏数值或约定（够距、吞吐、带容量都从种子数据算），未新增条目。

### 7. 合并后的验证（主会话，2026-11-05，空机串行；合并提交 `5ac43a0`）

| 项 | 结果 |
| --- | --- |
| `ruff check` / `ruff format --check` | 过 |
| `pytest -m "not headless"` | 413 passed（380 s） |
| `fgen sweep direct-chain` | 27 行蓝图、实测逐位不变（204 s） |
| `fgen sweep fluid` | 11 行逐位不变（145 s） |
| `fgen sweep solver-time --only green-r0.5-portfolio,green-r0.5-anytime,circuit-r2-prove` | 放置哈希不变（组合驱动行 `d5ec44ca603e6e78`），成员确定性时间相同 |
| `fgen sweep palette` | 17 行里 16 行逐位不变；`green-r0.5-cheap` 换了放置但键相同（29×8 / 8 杆 / 28 爪 / 成本 323.5），首解确定性时间相同（37.963 det s），23 个模型里有一个停在 feasible 而不是 optimal（`cp_optimal` 3 → 2、`cp_feasible` 0 → 1）。这是 9-honest-failure 记录的"模型解到底时多 worker 子句共享不可复现"，不经过 E1 改的代码（首解相同、驱动未动）。按 §7 键不变差即可，`measured` 丢了，用 `--only green-r0.5-cheap --measure --measure-missing` 补测，结果见下 |

补测：`green-r0.5-cheap` 重解后仍是 29×8 / 8 杆 / 28 爪 / 323.5（首解 37.2 s 墙钟），实测 0.5/s（目标 0.5/s）；17 行 `measured` 齐。

## E2 agent 的启发式实验

记录在 `docs/experiments/9-e2-heuristics.md`（四张表 `compare/e2-*`，变体文件 `config/variants/e2-*.json`）。
