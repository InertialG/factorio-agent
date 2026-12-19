# 9-honest-failure：诚实的失败与可复现的单次试验（plan-phase9 任务 C）

分支 `phase9/honest-failure`（接 `fgen` 的 `ddd2d74`）。机器：本地 16 核（不是任务书假设的 4 核容器），墙钟数字旁记 1 分钟负载；与阶段 7/8 的墙钟不直接可比。

## C1：`MinRate` 不足是错误，不是警告

**纸上**（任务书给的两族）：

| 族 | 做法 | 对现有行的影响 | 取舍 |
| --- | --- | --- | --- |
| 拦 | `plan_and_connect` 路由后若有失败的契约检查（或整站不变量违例）抛 `ContractUnmet`，站点行变成 `infeasible`（理由 + 建议 + 失败的检查），不实测 | 只有 `green-science-1`（默认答案）：铁列 `MinRate` 5.5，铁矿 9 台钻契约 4.5 | **取**：契约是无科技的设计数，站在无科技下供不上就不该判 `ok`；选矿属于判断题，失败行把"换候选 / 缩窗口"交回答案文件 |
| 按运行时算 | `choose_mining` 读运行时的采矿加成 | 同一行改为"达标" | 排除：把科技状态混进契约，站点在别的存档里会静默供不上；实测本来就按运行时预测，契约层应保持保守 |

**改动**：`fgen.site.build.require_contracts` / `ContractUnmet`；`site_sweep.infeasible_row`、`site.md` 渲染；`site_measure.station_rows` 捕获后记行；`decide.patch_facts` 的 `mining_at_demand` 加 `meets_demand`（答题时就能看到某候选供不上需求）。单元测试 `test_plan_and_connect_refuses_a_short_supplier`。

**现有行的影响表**（`site.jsonl` 里 `ok: False` 的检查）：

| case | 失败检查 | 新判定 |
| --- | --- | --- |
| green-science-1 | `iron-row#0 MinRate(5.5)`：links supply 4.5/s | **`infeasible`**（`--real-map --only green-science --rates 1` 重跑确认；建议"iron-mine (anchored): another candidate in the answer file, or a shorter window"） |
| 其余 9 行 | 无 | 不变 |

两份 agent 答案（`@haiku-green`、`@sonnet-green`）选了别的铁矿，契约全过——默认规则"最近的矿"在 1 档窗口下不够，判断题的答案够：这正是要交给 agent 的那类选择。

## C2：终解随墙钟走——根因不在墙钟

**复现**（本地 16 核，旧代码 `ddd2d74`）：硫酸 r100 证明行连跑 8 次，得到 2 个不同蓝图（`3241c372` ×3、`b26b5b80` ×5；表里实测的是第三个 `75892a93`），**每次都 `proven`、没有触到任何上限**。`PROVE_WALL` 取 1.0 / 1.5 / 3.0 与 `PROCS` 1 / 4 都换不掉它；把传给 CP-SAT 的 `max_time_in_seconds` 改成常数 500 也换不掉。

**定位**：把终解模型（h=7、w=11、带目标）导出成 proto，脱离本库单独解：同一模型、同一参数、**顺序**跑两次，目标相同（11003024）、解不同、分支数不同。即 OR-Tools 9.15 的 `interleave_search` + 4 worker 本身不可复现——8C F1/F2 归给墙钟的现象，根因在这里。逐项关参数：

| 配置（同一模型） | 墙钟 s | 确定性 s | 可复现 |
| --- | --- | --- | --- |
| 4 worker interleave（旧） | 9.2 | 26.8 | 否 |
| + `max_deterministic_time` 1000 | — | 26.7 | 否 |
| 只关 `share_glue_clauses` | 16 | 47 | 否 |
| 关 glue + binary 子句共享 | 26 | 56.3 | **是** |
| 1 worker | 9.6 | 8.7 | **是** |

**广度**（从绿瓶证明行、红瓶 1:10、硫酸 r100 导出 80 个模型，挑最重的逐个对拍，上限 120 s）：

| 模型 | 4w 共享（旧） | 1 worker | 4w 不共享 |
| --- | --- | --- | --- |
| 绿瓶 29×8 终解（带目标） | **27.2 s 证明** | 120 s 未证明、目标差 1000 | **29 s 证明，可复现** |
| 绿瓶筛（无目标、不可行）×3 | 6.6–6.7 s | **3.4–3.8 s，可复现** | — |
| 红瓶 1:10 终解 | 120 s 未证明 | 120 s 未证明、同目标 | 确定性 150 s 停，同目标，可复现 |
| 红瓶筛（不可行） | 1.1 s | **0.3 s** | — |
| 硫酸 r100 终解 | 9.2 s | 9.7 s | 19.5–26 s |
| 硫酸 w=12 首解（无目标、可行） | ~22 s | **41 s** | — |

**第一版（退回）**：所有无目标模型 1 worker、所有带目标模型关子句共享。四张表重跑（`fluid`、`direct-chain`、`palette`）：证明行按键全部不变，但**随时可用行有涨有跌**——`palette` 的 red-r1-compact 9/22 → 69/30 杆/爪、green-r0.5-compact 成本 5644 → 16026、plastic-r2-simple 3×8 → 3×9（cheap 两行反而变好）。按 §7 不算达标。2×2 拆因（四行，"杆/爪"或成本）：

| 行 | 4w 共享（旧） | 1w 首解 + 共享 | 4w 不共享 | 1w + 不共享 |
| --- | --- | --- | --- | --- |
| red-r1-compact（随时可用） | **9/22** | 9/22 | 72/30 | 69/30 |
| green-r0.5-compact（随时可用） | **5644** | 16026 | 5644 | 16026 |
| plastic-r2-simple（随时可用） | **3×8** | 3×9 | 3×8 | 3×9 |
| red-r1（证明，墙钟顶） | 9/22 | 9/22 | 9/22 | 46/24 |

随时可用驱动的路径对任何配置变化都敏感（两个因素各自改了不同的行），而旧配置在随时可用驱动里**实际上可复现**：每个模型都被确定性上限停下，旧表 10 月的哈希（`afe93df6`、`1095d747`）今天原样复现。不可复现只出在**跑到底**的模型——证明驱动的终解（多个最优解）。

**取（第二版）**：只动证明驱动。`_solve_height(reproducible=True)`：筛（无目标，只用它的状态）1 worker（`FEASIBILITY_WORKERS`），终解模型 4 worker interleave 关子句共享；定宽首解模型保持旧配置（只用状态与兜底解）。随时可用驱动一字不改。另外两处：

- 证明驱动的定宽扫描里，最小可行宽度之后的宽度本来就是白算：`_Pool.run(until="INFEASIBLE")` 按宽度序读到第一个非不可行就停、杀掉其余进程。这一条同时修了另一个不可复现源：旧代码把白算的宽度的确定性时间也记进账，账随 `PROCS` 变。
- 证明驱动的确定性盒：每个模型另给"盒里剩下的确定性时间"（`PROVE_DET_PER_SECOND` = 4 × `time_limit`；一个模型约 2.5 确定性 s / 墙钟 s，见上表），墙钟只作保险。

**C3 一并处理**：任何模型若因墙钟（而不是确定性上限）停下，记 `cp_wall_capped`，周期元数据 `wall_capped`，`direct_chain` / `fluid_chain` / `palette` / `solver_time` / `compare` 表里标 `wall-capped`。随时可用驱动的 `WALL_FACTOR` 触顶也走这一条。

**单次核对**（第一版代码，两份并发 + 一份 `PROCS=1`；证明驱动部分与第二版相同）：

| case | 并发 A | 并发 B | `PROCS=1` |
| --- | --- | --- | --- |
| acid-r100 | `84f1acdf`，69.137 确定性 s，证明，33.5 s | 同 | 同（32.4 s） |
| plastic-r2 | `0597a940` 证明 | 同 | 同 |

第二版：acid-r100 两份并发仍是 `84f1acdf`；red-r1（证明，60 s 墙钟顶）给 `a615c295`——**旧代码今天在这台机器上给的也是 `a615c295`**（57 杆），表里的 9/22 是旧代码在别的负载下多跑了几步的结果；该行标 `wall-capped`。

## 表重跑

第一遍（第二版代码，四张表顺序跑、机器安静，22:02–23:01，负载 2–6）对旧表（`ddd2d74`，旧行多为 4 核容器测的）：

| 表 | 行 | 按键 | 蓝图变了的行（`measured` 需补） |
| --- | --- | --- | --- |
| `fluid_chain` | 11 | 全部相同 | plastic-r4、plastic-fastonly-r2、acid-r1、acid-r2、acid-r100（全是证明终解） |
| `direct_chain` | 29 | 全部相同；red-r1/r2 是墙钟顶行（9/22，标记） | red-r0.5、red-direct-r0.5/r1/r2、green-r0.5、green-r1（证明终解） |
| `palette` | 17 | 15 行相同；green-r0.5-cheap 8/28 → 9/28（成本 1348 → 1352，无实测，见第二遍） | circuit-r2-compact-prove、-4a（证明终解） |
| `solver_time` | 20 | 证明行周期全部相同或更好 | 不实测 |

`solver_time` 的证明行（墙钟跨机器不可比，看确定性时间与结果）：

| 用例 | 旧 | 新（p4） |
| --- | --- | --- |
| **red-lane-r1-prove（红瓶 1:10）** | 600 s 超时、未证明，57/22，588 确定性 s | **172 s 证明**，30×13 / 9 / 22，425 确定性 s |
| green-r0.5-prove | 约 31 分钟（`direct_chain` 注释） | 105 s 证明，29×8 / 7 / 26 |
| circuit-palette-prove | 无行 | 429 s 证明，9×11 / 1 / 13（`wall-capped` ×2：两个筛被墙钟停下，结论仍是证明） |
| circuit-fastlong-r2-prove | 40.7 s | 12.9 s |
| circuit-palette-4a-prove | 57.8 s | 15.9 s |
| green-12-anytime | 无首解 | 无首解（任务 A 的事） |



第二遍（同一代码，四张表**同时**跑，23:01–23:41，负载 6.8–11.9）对第一遍：

| 表 | 周期与渲染 | 首解确定性时间 |
| --- | --- | --- |
| `fluid_chain` | 11 行逐字相同（只有"solved in X s"不同） | — |
| `direct_chain` | 全部渲染块相同 | — |
| `palette` | 17 行键、渲染全部相同（green-r0.5-cheap 仍是 9/28：用 `ddd2d74` 的旧代码今天跑这一行也是 9/28 / 1352，旧表的 8/28 来自更早的一次运行，不是本轮改动） | — |
| `solver_time` | 20 行周期、`proven` 全部相同 | 19 行逐位相同；唯一不同的 circuit-palette-prove（120.688 / 120.724）正是标 `wall-capped` 的行 |

**补测**：新开关 `fgen sweep direct-chain|fluid|palette --measure --measure-missing`——表里已有同一蓝图（按 `blueprint_sha`，不论在哪一行）的实测原样保留，只测其余。补测 20 行，全部达标：

| 表 | 行（目标 → 实测） |
| --- | --- |
| `fluid_chain` | plastic-r4 4 → 4.4、plastic-fastonly-r2 2 → 2.2、acid-r1/r2 → 50（一台满速）、acid-r100 100 → 100（与旧实测相同） |
| `direct_chain` | red-r0.5 0.5、red-direct-r0.5 0.6、red-direct-r1 1、red-direct-r2 2、green-r0.5 0.55、green-r1 1.0；**red-r1 1、red-r2 2 第一次有实测** |
| `palette` | 两条证明行 2 / 2；circuit-r2-compact、green-r0.5-compact/cheap/simple、acid-r50-compact 第一次有实测（全部达标） |

三张表现在没有一行缺实测。

## 验收

| 项 | 判据 | 结果 |
| --- | --- | --- |
| `MinRate` 不足 | `site.jsonl` 不再有 `ok: False` 却判 `ok` 的行；给出对现有行的影响表 | **达到**：唯一的一行（green-science-1 默认答案）现在是 `infeasible`；影响表见 C1 |
| 确定性终解 | 三类表重跑两次（安静 / 并行）逐字节相同，或差异行带 `wall_capped` | **达到**：四张表两遍周期与渲染全同；唯一数值差的行带 `wall-capped` |
| 墙钟触顶 | 盒子按确定性时间，墙钟只作保险，触到时标出 | **达到**：`cp_wall_capped` → `period.wall_capped`，五张表标出 |
| 不退化（§7） | 产率、不变量、按预设键不变差；换解行重测补回 | **达到**：证明行键全同（红瓶 1:10 变好：证明了）；随时可用驱动一字未改；换解 13 行 + 新测 7 行全部达标 |
| 测试 | `pytest -m "not headless"` 全绿 | **达到**：360 过 |

## 待办 / 留给任务 A

- 随时可用驱动的可复现性是"实际上"而非"按构造"：它的模型都被确定性上限停下才可复现。任务 A 的组合驱动要沿用这一条：成员的每个模型都要有确定性上限；跑到底的模型（证明、终解）用 `reproducible=True`。
- 1 worker 在**不可行**模型上快 1.8–3.7×、在**可行**的首解模型上慢约 2×（硫酸 w=12 41 s vs 22 s）。组合驱动的成员可以按这一点配：筛与定宽扫描单线程多开，带目标的模型 4 线程。
- 本机 16 核：一个 4 线程模型约 1.5–2.5 核（确定性 s / 墙钟 s ≈ 2.5），1 线程模型 1 核。`fgen compare --procs` 在本机可取 6–8；墙钟数字要写明核数。
- 证明驱动的墙钟上限仍按 `PROVE_WALL`；红瓶 1:10 在 `direct_chain` 里（60 s 盒）仍是墙钟顶行，`solver_time` 的 600 s 盒里已证明。
