# 9-blueprint-library：保存所有解——蓝图库（plan-phase9 任务 F1）

分支 `phase9/blueprint-library`（接 `fgen` 的 `da7bec4`：任务 A、B、C、E1 与 §11 提案）。机器：本地 16 核、空机。本轮**没有**跑任何 `fgen sweep`、没有起服务器；`characterization/` 与 `compare/` 下的表一个字节没动（主会话串行重跑并对照，命令见 §6）。

## 1. 任务书

写在 `docs/plan-phase9.md` §11 "任务 F1"（动手前先提交，`d2f4343`），提案文字保留。数字验收表照抄：

| 项 | 判据 | 本轮 |
| --- | --- | --- |
| 默认解不变 | 四张求解表重跑后除时间列外逐位不变（主会话）；单元测试：`candidates=3` 与全部保留的 `periods[0]` 放置相同、`periods[:3]` 相同、确定性时间与计数相同（两个驱动） | 测试过（§3）；表待主会话 |
| 表的字节 | 特征化表里 `period.candidates` 仍只列前 3 个 | `TABLE_CANDIDATES = 3`，测试过 |
| 库的写入 | `circuit-smoke` 真跑：库的行数 ≥ 可行成员的不同蓝图数，`.md` 每行有进库解数；再跑一次索引不变 | 3 个蓝图、4 条来源；再跑 0 新蓝图、0 新来源（§5） |
| 去重 | 同一 sha 两个来源：一个文件、一行、两条来源 | 测试过 |
| 取回 | `show` 的蓝图串解码后 sha 等于索引的 sha | 测试过 |
| 重排 | 不调用求解器；按预设项排、缺项排最后 | 测试过（`cpsat.solve` 打桩成失败） |
| 测试 | 全量 `not headless` 绿、ruff 过 | 见 §7 |

## 2. 实现

### 2.1 求解器：放开上限，旁路记录

先读了 `candidates` 在两个后端里的作用（规则：如果上限参与剪枝或搜索就停下来改旁路记录）：

- **CP-SAT（`cpsat.solve`）**：`candidates` 只出现在两处 `return SolveResult(found[:candidates], stats)`。随时可用驱动的 `found` 是 `take()` 收下的**每次改进**（加种子），证明驱动的 `found` 是每个高度的最优；两个驱动都不读 `candidates`。所以它**不参与搜索**，默认改成 `None`（不截断）即可，赢家、确定性时间、所有计数逐位不变。
- **穷尽后端（`cycle.solve`）**：`candidates` 是**停止条件**（`len(found) >= candidates` 就 `break`），找满之前继续在同一面积里枚举；放开会多搜，而 `found` 最后按（面积、放置数）重排，**多找到的解可能排到第一**——会改解。所以这里**不动**，默认仍是 3，docstring 写明了理由；它找到的就是它能交出的全部（电路冒烟集各规格都是 1 个）。

在此之外，驱动见过却不当候选的可行周期另记在 `SolveResult.seen`（新字段，默认空列表），**只追加、从不读**：

| 来路 | 记什么 | 位置 |
| --- | --- | --- |
| 随时可用驱动 | `take()` 里没有改进当前最优的周期（原来直接丢掉） | `_anytime(..., seen=)` 的 `elif` 分支 |
| 第 0 级（只用首选等级） | 除了当种子的最优之外的改进 | `solve` 里 `f0[1:]` |
| 证明驱动 | 筛宽度用的定宽首解模型读回的每个周期（原来只用它们的状态，以及在目标模型来不及时顶替） | `_proved` 的 `firsts`，结尾去掉已当候选的那个 |

证明驱动的**屏幕模型**（不带杆的松弛）的解不是完整周期，不记。子周期铺排（`g > 1`）的小规格只用它的最优当种子（铺好的种子已在候选里），它的其余解不记（任务书"不做"）。

### 2.2 组合驱动：报告带上周期

原来成员向父进程报告的是 `("period",)`（只说"有了"）；现在是 `("period", per)`，父进程存进 `Result.seen`（单槽在进程内同样传）。被取消、被墙钟杀掉的成员死前出过的解因此留了下来——它们不会走到发回备忘的 `"done"`。父进程**只存**，取消依旧"按结果定、不按时间定"（`beaten()` 不看 `seen`），赢家不变；代价是子进程里每次改进多一次 pickle（墙钟微秒级，不计确定性时间）。`Result.row()` 不变，所以 `solver_time` 的 `portfolio.rows` 字节不变。

### 2.3 收集：生成器"供"、表"认领"

`src/fgen/blueprint/library.py`。收集是旁路：

- 生成器在 `collecting()` 作用域里调用 `offer(thunk)`；作用域外 `offer` 什么也不做，也就**什么都不建**（`fgen gen` 与测试里的 `generate` 不付任何代价）。
- 直插链 `DirectChain.generate` 成功返回前（`library.active()` 时）调用 `offer_solutions`：生成的单元本身（`origin=winner`），加上**每个**备选周期的 thunk——组合驱动的每个成员：它的求解在备忘里的 `periods`（`candidate`）与 `seen`（`seen`），以及它报告过的周期（`reported`）；顺序驱动：每个试过的周期类型在备忘里的 `periods` 与 `seen`。thunk 在认领时才建单元：`check_period`、`k` 份不超道（`lane_repeats`）、管段长度、`validate_unit` 任一不过就跳过（计数 `skipped`）——赢家过了的检查备选也得过。
- 表在每一行认领（`claim`）：把待建的 thunk 建出来、按 sha 去重（同 sha 优先留生成器选中的那个），行的单元若没人供就自己加进去。`fgen compare` 在 `runner.build_row_with` 里认领，**在取完该行墙钟之后**，所以 `wall_s` 不含建备选单元的时间；多进程时组随行一起从子进程回来。站点在 `site_sweep.plan_row` 认领（站点整体 + 其中各链的全部解），`station_plan` 开头清掉上一个站点没认领的。各 sweep 在算 `blueprint_sha` 的那一行认领；`solver_time` 在每个用例之后认领（行没有蓝图，`row_sha` 空）。
- `Library.add` 写文件与索引（按 sha 去重、追加来源；同一来源只更新日期，所以重跑不加东西），表写完后 `measured_from_rows` 按 `measured.blueprint_sha` 补实测摘要。

`blueprint_sha` 的口径没变（`gen/sweep.py`：编码串 sha256 前 16 位）；库里 `string_sha(blueprint_string(unit))` 是同一个算式，测试核对两者相等。冒烟里库的 `4a00032820465bb6`、`80cbd4ff40784151` 就是 `characterization/direct_chain.jsonl` 的 `solver-r2`、`solver-medium-r2` 的实测蓝图。

## 3. "默认解不变"的论证与测试

**论证**：

1. `candidates` 在 CP-SAT 后端里只切返回的列表，两个驱动都不读它（§2.1）；`seen` 只追加不读；所以搜索的每一步——哪些模型、什么界、多少确定性预算、`take()` 的比较——与改动前相同，赢家与计数相同。
2. `periods` 的排序口径不变（随时可用：按键；证明：`compact` 键），只是不截断，`periods[0]` 不变。
3. 表的字节：特征化表里唯一列出候选的是 `period.candidates`（`direct_chain._solver_info`），现在明确取 `res.periods[:TABLE_CANDIDATES]`（3），与原来 `periods[:3]` 相同；组合驱动的成员行、`solver_time` 的行不含 `seen`；compare 的 `.jsonl` 多一个 `library` 字段（compare 表本来就由主会话重跑）。
4. 组合驱动的取消与赢家只看结果（§2.2），报告里多带的周期不进比较。
5. 穷尽后端不动（§2.1）。

**测试**（`tests/test_blueprint_library.py`）：

- `test_keeping_every_candidate_changes_no_search[anytime|prove]`：同一规格（电路 3:2 + 长臂爪调色板；随时可用 6 s 确定性盒，证明 60 s 盒跑到证完）`candidates=3` 与默认各解一次：`periods[0]` 的放置与 `placement_sha` 相同、`periods[:3]` 相同、`seen` 相同、`nodes`（除两个墙钟毫秒计数 `cp_build_ms` / `cp_solve_ms`）与 `pruned` 与 `budget_spent_ms` 与 `proven` 全同；`seen` 里没有候选、全部过 `check_period`。
- `test_the_proof_driver_records_its_first_periods`：证明驱动的 `seen` 非空、都不比最优小。
- `test_portfolio_members_report_their_periods[1|2]`：单槽与分叉两种，可行成员都有报告的周期、赢家在其中，`portfolio_items` 里同时有 `candidate` 与 `reported`。（第一版没清备忘，第二个参数化里的成员命中了第一个的备忘、什么也没解、也就什么也没报——备忘命中的成员的解只能从备忘里取，`portfolio_items` 正是这样取的。）
- `test_table_candidates_stay_three`、`test_unit_sha_is_the_tables`、`test_generate_offers_nothing_outside_a_scope`。

**改动前后对照**（真跑，在 `git archive` 出来的基线 `src/` 与本分支上各跑一次同一张 CP-SAT 小表：电路 2/s，给定调色板随时可用 / 全调色板随时可用 / 给定调色板证明，10 s 盒，`--procs 3`）：三行除时间外逐字段相同，蓝图 `9d5aed777ee5ee19` / `a536b9bade29e22d` / `6606ad8a3caf4dab` 相同。这张表的库里有 13 个蓝图：给定调色板组合成员 7 个候选 + 2 个只在报告里出现的（共 9，含赢家），证明 1 个旁路记录（定宽首解）+ 赢家，全调色板 1 个（`full` 级 10 s 内无解，赢家是 `reach` 级）。

## 4. 库的格式

见 `library.py` 模块 docstring；摘要：

- `blueprints/<family>/<sha>.txt`：蓝图串一行。家族目录用 compare 的家族名：`direct-chain`、`smelting`、`mining`、`site`。
- `blueprints/index.jsonl`（按家族、sha 排序，一 sha 一行）：`sha`、`family`、`recipe` / `rate`（问题：直插链的配方与目标、站点的产品（与 case）、冶炼列的配方与目标、矿的资源）、`params`（E1 `params_json`）、`type` / `level` / `periods`、`preset` / `period_metrics`（求解器的周期指标，有则记）、`metrics`（从布局数的单元指标，跨家族同口径：外框面积、机器（组装机、炉、矿机）、杆、爪 + 管、原料成本、非机器的种类数）、`measured`（表名 + 产率等摘要，补实测时覆盖）、`date`、`sources`。
- 来源：`table`、`name`（变体名或 case）、`case`（compare 站点成员下站点自己的 case）、`row_sha`、`winner`（该次生成选中它）、`origin`（`winner` / `candidate` / `seen` / `reported` / `unit`）、`member`（组合成员或周期类型）、`rank`（compare 行的名次）、与条目不同的 `params`、`date`。
- `rerank`：问题 = （家族、配方、产率），每个问题的解按预设（`compact` / `cheap` / `simple` / `fewest`）的项对 `metrics` 排序，缺项排最后，平局按 sha；只读索引，不重解（F2 换目标时先重排旧解再决定要不要重解）。

## 5. 真跑

`uv run fgen compare config/variants/circuit-smoke.json --procs 2`（输出与库都在临时目录）：4 个可行行（`solver`、`baseline`、两个 `pole=`；`bad-machine` 不可行）→ 3 个蓝图、4 条来源（`solver` 与 `pole=small-electric-pole` 是同一个蓝图，两条来源）、0 跳过；`.md` 成员表多一列 `in library`（每行 1）。同一命令再跑（`--procs 1`）：0 新蓝图、0 新来源。`fgen blueprint ls` / `rerank --rank cheap` / `show 4a0003` 的输出见测试 `test_compare_writes_every_row_and_is_idempotent`。

## 6. 给主会话的验证命令

主会话串行跑（不与别的求解或实测同时）：

```sh
# 1. 四张求解表逐位不变（除墙钟 / 负载 / utc 列）。sweep 现在会写 blueprints/，那就是要提交的库
uv run --extra solver fgen sweep direct-chain
uv run --extra solver fgen sweep fluid
uv run --extra solver fgen sweep palette
uv run --extra solver fgen sweep solver-time
git diff --stat characterization/     # 期望：只有时间列变（jsonl 里 seconds / phases / *_s / load / utc），蓝图 sha 与周期不变
# 逐行核对（时间字段去掉后相同）：
uv run python - <<'EOF'
import json, subprocess
WALL = {"seconds", "phases", "load_before", "load_after", "utc", "nproc", "build_s", "wall_s",
        "first_feasible_s", "started_s", "seconds_to_find", "cp_build_ms", "cp_solve_ms"}
def strip(x):
    if isinstance(x, dict): return {k: strip(v) for k, v in x.items() if k not in WALL}
    if isinstance(x, list): return [strip(v) for v in x]
    return x
for t in ("direct_chain", "fluid_chain", "palette", "solver_time"):
    old = subprocess.run(["git", "show", f"HEAD:characterization/{t}.jsonl"], capture_output=True, text=True).stdout
    new = open(f"characterization/{t}.jsonl").read()
    a = [strip(json.loads(l)) for l in old.splitlines() if l.strip()]
    b = [strip(json.loads(l)) for l in new.splitlines() if l.strip()]
    print(t, "same" if a == b else "DIFFERS", len(a), len(b))
EOF
# 2. 一次 compare 真跑看库的行数
uv run fgen compare config/variants/circuit-smoke.json
wc -l blueprints/index.jsonl
uv run fgen blueprint ls --family direct-chain
uv run fgen blueprint rerank --rank cheap --recipe logistic-science-pack
```

期望：四张表 `same`（`palette` 与 `solver_time` 的随时可用行是确定性盒，同一机器上应逐位相同；若有行带 `wall_capped` 而换了解，那是任务 C 的墙钟保险，与本任务无关，按 §7 处理）；`blueprints/index.jsonl` 的行数 ≥ 四张表与 compare 里可行行的不同蓝图数，直插链的随时可用与组合行各有多个解进库。

## 7. 测试与检查

- `uv run ruff check .`、`uv run ruff format --check .`：过。
- `uv run --extra solver pytest -m "not headless"`（空机 16 核，8 分 12 秒）：424 过、1 失败——失败的是本文件第一版的 `test_keeping_every_candidate_changes_no_search[prove]`：证明驱动用了 6 s 盒，被墙钟停下（`cp_wall_capped 1`），两次的确定性时间 13.0 / 12.3 s 不同。这是任务 C 记过的墙钟保险（被墙钟停的模型不可复现），与 `candidates` 无关：同一规格 60 s 盒两次都证完（约 13 s）、计数全同。测试改成证明用 60 s 盒，并先断言两次都没有墙钟停下的模型；改后本文件 12 个全过（119 s）。
- 新测试 12 个（`tests/test_blueprint_library.py`，约 2 分钟，大头是两个驱动各解两遍与证明驱动的用例）。`tests/conftest.py` 加了自动夹具：`FGEN_LIBRARY` 指到每个测试的临时目录，测试里的 `fgen compare` / `fgen sweep` 不会写进仓库的 `blueprints/`。

## 8. 没做 / 待定

- 周期级蓝图（未铺 `k` 份的单周期）不单独进库；站点里的冶炼列、矿等子单元不单独进库（站点整体与其中的链进库）。
- `fgen gen` 不写库（任务书只要 compare 与 sweep）。
- `mining --real-map` 的真实地图行、站点表的实测不补进库的 `measured`（站点行没有 `blueprint_sha`）；画矿行按行的 `blueprint_sha` 补。
- 用库里的解给求解器热启动（F2 之后再议）。
- 库的体积：一个蓝图几 KB；绿瓶全调色板这类组合成员多的行一次可能进几十个，`index.jsonl` 会比表大。是否要按家族分索引、是否给 `ls` 分页，等主会话跑出第一版库再定。
- 没有新的凭记忆数值（库只数布局里的实体，类型名与成本都来自种子数据），`docs/VERIFY.md` 未改。

## 8. 合并后的验证（主会话，2026-11-05，合并提交 `6bb08db`）

| 项 | 结果 |
| --- | --- |
| `pytest -m "not headless"` | 全过（503 s） |
| `fgen compare circuit-smoke` | 1 s，库写入正常 |
| `fgen sweep direct-chain` / `fluid` / `solver-time` | 蓝图、放置、实测逐位不变；差异只有失败原因字符串里嵌的墙钟秒、带 wall cap 行的 `cp_det_ms`、600 s 成员确定性时间小数点后第三位的抖动 |
| `fgen sweep palette` | 17 行里赢家的渲染与实测 16 行不变（组合驱动内部成员 ok / cancelled 的归属随完成顺序变，赢家不变）；`green-r0.5-simple` 换了放置但键相同（29×8 / 6 杆 / 26 爪 / 成本 5486），`det_time_ms` 255706 → 255459：同 E1 验证时的 cheap 行，是多 worker 不可复现，与本任务无关；按 §7 `--only green-r0.5-simple --measure --measure-missing` 补测：重解后键相同，实测 0.5/s，17 行 `measured` 齐 |
| 库 | 四张表跑完 `blueprints/index.jsonl` 249 行，1.4 MB |

另一个子代理（F2）在本验证期间同机跑了它的单元测试与一张 20 s 盒的小表，负载 2–9；上面"逐位不变"的判定不看墙钟列。
