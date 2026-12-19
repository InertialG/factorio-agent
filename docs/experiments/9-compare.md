# 9-compare：变体运行器与对照表的剩余部分（plan-phase9 任务 B）

分支 `phase9/compare`（接 `fgen` 的 `9503be0`，任务 C 合并之后）。机器：本地 16 核；同时有任务 A 的子代理在另一个 worktree 跑 CP-SAT 基准与测试，下面的墙钟旁都记了 1 分钟负载。**本轮没有起任何 Factorio 服务器**（实测与地形快照留给主会话串行跑，命令见末节）。

## 1. 失败成员的成本：不算建议的开关

**改动**（只碰 `generate` 的建议分支，求解驱动段一字未动）：`DirectChain.generate(params, gd, *, suggest=True)` 与模块级 `generate` 加关键字参数；`suggest=False` 时不可行不再调 `_belt_suggestions`（为更快的带、更小的目标各解一遍），理由不变。`site_sweep.StationSpec.suggest` 把开关传给站点里生成的链。runner 默认 `suggest=False`，`fgen compare --suggest` 打开；参数检查自带的建议（如 `bad-machine` 的）照旧，它们不求解。

**失败的种类**：`runner.classify` 从生成器的理由（直插链按周期类型用 `|` 拼的每一段）分出 `time-box`（确定性盒用完、未证明）、`wall-clock`（有模型被墙钟停下，`cp_wall_capped > 0`，重跑可能不同）、`proven`（搜完无周期）、`rejected`（参数 / 容量检查否掉），站点另有 `contract`（`ContractUnmet`）与 `route`（`RouteError`）。行里存 `failure: {kind, parts}`，表里状态写成 `infeasible (time-box)`，表下列出每种的含义。

**备忘口径（二选一，取"按成员清"）**：每个成员开始前清空 `direct_chain._SOLVED`，所以每行墙钟就是它自己的成本，并且与 `--procs` 无关；`--memo` 恢复共享备忘，命中的行仍标 `(memo)`。理由：共享时哪些成员命中取决于成员落到哪个进程，同一张表 `--procs 1` 与 `--procs 4` 给出不同的墙钟列，而且命中会把不可行成员的成本藏起来（见下表 auto 两行）。

**验证**：`compare/green-chain.{jsonl,md}` 重新生成（`--procs 4`，1 分钟负载 2.04 → 3.46，另一代理的 pytest 同时在跑，峰值负载约 11；墙钟 1173 s，旧表 1720 s 是 `--procs 2`、4 核容器，不直接可比）：

| 成员 | 旧表墙钟 s（建议开、共享备忘） | 新表墙钟 s（建议关、空备忘） | 失败种类 / 周期类型数 | 新表各周期类型盒的求解秒之和 |
| --- | --- | --- | --- | --- |
| pinned-4b | 46.0 | 27.1 | ok，`7abbb7dd66f26e83` | — |
| lane / 6 / given | 45.9 | 27.3 | ok，同一蓝图 | — |
| lane / 12 / given | 0.014 (memo) | 27.1 | ok，同一蓝图 | — |
| auto / 6 / given | 0.011 (memo) | **47.7** | ok，同一蓝图 | — |
| auto / 12 / given | 0.017 (memo) | 28.7 | ok，同一蓝图 | — |
| lane / 6 / full | 844.2 | **560.1** | time-box，12 段 | 559.8 |
| lane / 12 / full | 1461.6 | **978.1** | time-box，24 段 | 978.1 |
| auto / 6 / full | 249.5 | 750.9 | time-box，16 段 | 750.8 |
| auto / 12 / full | 580.8 | 1069.8 | time-box，28 段 | 1069.8 |

读法：

- 给定调色板的 5 个成员仍给同一个周期 29×8 / 7 杆 / 26 爪（`7abbb7dd66f26e83`，与旧表、8C 证明最小相同），首解 4.7 s（旧表 8.4 s 是 4 核容器）。**auto 多付多少**这次量到了：`max_lane_consumers=6` 时 47.7 s 对 lane 的 27.3 s（直插型的盒先烧掉约 20 s）；12 台时 auto 只多 1.6 s。
- 全调色板成员不算建议之后，墙钟**等于**各周期类型盒的求解秒之和（差 < 0.5 s）：成本全在 `plans()` 的 12–28 个选项**顺序**各烧一个约 40–60 s 的盒。建议在 lane 两行上原来多付了 284 s 与 483 s（旧墙钟 − 新墙钟）；auto 两行旧表反而更快，是因为它们的 lane 选项在同一进程里命中了前面成员的备忘——旧表的墙钟列在这里是错的，这正是改口径的理由。
- 所以任务书 §9 "为建议多付 4–24 分钟"只对了一半：建议是 5–8 分钟，另外 9–18 分钟是顺序时间盒本身。后一半是**任务 A（组合驱动）**的事，不是 runner 能省的；建议这一半已经省掉。
- 全调色板 4 行"不可行"的种类都是 `time-box`（未证明，不是无解），没有 `wall-clock` 行。

单元测试：`test_generate_without_suggestions_skips_the_resolves`（打桩 `_belt_suggestions`，关时不调用、理由不变）、`test_runner_rows_say_why_a_member_failed`、`test_classify`（6 种）、`test_every_member_starts_from_an_empty_memo`。

## 2. 决赛实测 `--measure TOP_K`

梯子：validate → predict → 离线放置路由 → 求解（这些都在成员生成里）→ 实测（只给前 k 名）。`runner.measure_finalists`：全部成员生成完、进程池关闭之后，前 k 名在主进程里逐个**重新生成**（空备忘），核对 `blueprint_sha` 与表里那一行相同（不同就记 `measure_error` 并在表里标 `other unit`），然后才进入 `open_measure()`（起**一个**服务器）逐个实测——求解与实测不会同时跑。`--procs 1` 时直接用本进程里生成好的单元，不重建。已有同一蓝图的实测不再测；重新生成的表里蓝图没变的行沿用上一张表的实测（同特征化 sweep 的"保留蓝图未变的旧实测"）。

每个家族的实测：直插链 / 冶炼列用 `RconCharacterizer.measure`（预热 = `direct_chain_sweep.warmup_s` 的口径 / CLI 的 `--warmup`，采样参数同 sweep 默认）；采矿把快照里那块矿画到平地测试图的原坐标上再测（同 `fgen sweep mining --measure` 的画矿口径），并按契约对比；站点在矿图服务器上走 `site_measure.station_rows`（清障 → 快照 → 规划 → 路由 → 部署 → 实测，同 `fgen sweep site --real-map`；规划窗口按填充时间放长，所以实测的站点可能与离线行不同，`measured.same_render` 记了是否相同）。`measured` 的内容与 characterization 同口径（游戏内按 tick：`window_ticks`、`ticks_per_second`、`startup_ticks`），另加 `blueprint_sha`、按实测时的科技状态重算的 `predicted_throughput` 与 `measured_rate`。

**本轮未实测**。验证到起服务器之前：`test_measure_finalists_measures_the_top_k_once`（只测第 1 名、第二次不再起服务器、新表沿用实测）、`test_cli_measure_builds_everything_before_the_server`（`--procs 2 --measure 2`，打桩服务器，日志顺序是"全部生成 → server up → 两个成员 → server down"）。真服务器的测试写在 `tests/test_sim_compare.py`（`@pytest.mark.headless`，用 `server` 夹具 + `--attach`）：电路冒烟集的证明 19×7 实测到目标 ±5%，画矿采矿成员实测在容差内。为避开同时实测，站点家族没有 headless 测试（要矿图服务器，与 `test_sim_site_real.py` 同类，留给主会话手跑）。

## 3. 续跑

跑的过程中每完成一个成员，CLI 就把已完成的行写到 `compare/<name>.partial.jsonl`；`--resume` 读 partial 与上一张完整表，`variant` 名与参数键（参数 dataclass 全字段 + 家族输入）都相同的行直接沿用（`resumed: true`，表里墙钟标 `(resumed)`），只生成其余；完整表写出后删 partial。改了参数的同名成员不沿用。验证：`test_resume_skips_rows_with_the_same_name_and_params`（打桩 `build` 一调用就失败）、`test_cli_resume_picks_up_an_interrupted_run`（第二个成员处 `KeyboardInterrupt`，partial 里只有第一行、没有完整表；`--resume` 后第一行沿用、第二行新生成、partial 删除）。

## 4. 家族

新模块 `src/fgen/compare/families.py`：每个家族是一个类（参数 dataclass、**输入**、`build`、`describe`、`metrics`、`measure`、`map_gen`），`variants.py` 的 `families()` 读它的注册表；runner 里原来写死在直插链上的周期字段移进 `DirectChainFamily.describe`。变体文件里属于家族输入的键（不是参数字段）在 `base` / `variants` / `grid` 里与参数并列写，展开时分出来放进 `Member.inputs`。网格值可写 `{"name": ..., "value": ...}`，给长取值（一组链参数、一个答案文件）一个短成员名。

- **采矿**（`mining`，`MiningPatchParams`）：输入 `terrain`（快照文件，按清障后读 `decide.cleared`，同判断题；或 `painted:<case>`，即 `mining_sweep.CASES` 的画矿用例）与 `patch`（`decide.patch_id`；不写取默认答案——最近的候选，画矿取画的那块）。`resource` 跟矿区走。行：预测（契约 + 无科技预测、钻数、`first_dry_s_lower_bound`）、`patch.id`、杆数、丢钻原因、地形上的渲染。排序项：面积、杆。快照文件格式 `fgen-terrain/1`（`terrain/model.py` 的 `save_terrain` / `load_terrain`，`.json` 或 `.json.gz`，往返精确），由 `fgen ask site --snapshot-out FILE` 写（与判断题用同一张快照）。验证：`test_terrain_snapshot_round_trips`、`test_mining_family_on_a_snapshot_file_and_a_painted_case`（同一矿区画矿与快照文件 + id 给同一蓝图；错的 id 是 `error` 行）、`config/variants/mining-smoke.json`（8 成员，0.25 s）。
- **站点**（`site`，`SiteParams`：`product`、`rate`、`resources`、`chains`、`mining`、`window_s`）：输入 `terrain` 与 `decisions`（答案文件或 `null`）。离线：按答案文件选矿（`Decisions.choose`）→ `station_plan`（链参数按产品覆盖）→ `plan_and_connect` → `plan_row`，即 `fgen sweep site` 的那一行；行名 `case` 保留 `<case>@<答案名>`（`site_measure.case_name`），`site` 字段里有端口契约、锚点、放置次数、检查与警告，`predicted` 有面积、机器数、无科技下产品产率与填充时间估计；`ContractUnmet` / `RouteError` 是 `infeasible` 行（种类 `contract` / `route`）。排序项：站点外框面积、杆、爪。离线窗口默认取实测的基础窗口（`RED_MEASURE` 的预热 + 采样），不做实测那边按填充时间的放长（要运行时科技状态，离线没有）。`site_measure.station_rows` 加了 `resources` 参数（原来写死铁铜两种；默认值不变）。`resources` 在 `SiteParams` 里没有默认值：开哪些矿是变体文件说的，代码里不写物料名。验证：`test_site_family_answer_files_by_chain_params`——画的地形（两块铁、一块铜）存成快照文件，**2 份答案文件（默认、远处的铁）× 2 组链参数（小杆、中杆）一张表**，四行都 `ok`、产品预测 1.0/s、无警告，答案换了铁矿就换了站点（蓝图不同），行名 `red-science-1` / `red-science-1@far`（`--procs 2`，67 s）。`config/variants/green-site.json` 是验收要的真实地图那张（绿瓶 0.5 × 默认 / `haiku-green` × 4b 钉的链参数按 `compact` / `cheap`），等快照文件，见末节。

`fgen sweep site --decisions` 的能力（答案文件 → 选矿与放置权重 → `@name` 行）现在由 `site` 家族承担；`sweep site` 本身不动（任务书 §4 最后一条），其实测表保留为回归。

## 5. 表

- **差异**：`table.write` 写之前读上一张完整表，`diff` 列出新成员、删掉的成员、状态变化、换解（`solution a -> b`）、名次变化，`.md` 一节"Changes since the previous table"，`.jsonl` 里变了的行带 `since_previous`。上面的绿瓶表重跑：成员、状态、蓝图、名次都没变（"None"）。
- **`chosen`**：`fgen compare FILE --choose NAME [--by] [--why]` 不生成任何东西：从表里取那一行（必须 `ok`），把 `variant`、`blueprint_sha`、表路径、`asked_by.question`、名次与键、同一蓝图的实测产率、`by`、日期、`why` 写进变体文件的 `chosen`，并重渲染 `.md`（`.md` 末尾带一行 `<!-- fgen-compare-meta … -->` 记运行的元数据，所以不用重跑）。表头打出 Chosen 并说重跑后那一行**是否还是同一个单元**；成员表里那一行标 `(chosen)`。验证：`test_cli_table_changes_and_choose`、`test_diff_shows_added_removed_and_changed_solutions`。绿瓶表这次**没有**写 `chosen`：选哪一行是读表的人的事（阶段 8 的 `GREEN_CHAIN` 就是 `pinned-4b` 那一行，主会话若同意可 `--choose pinned-4b --by …`）。
- **备忘口径**写进了表头（"Costs:" 一行）与 `config/variants/README.md`。

## 6. 文档

`docs/scripts.md`：`compare` 的新开关与 `--choose`、`ask site --snapshot-out`、`--measure TOP_K`，"去向"列落实（所有 sweep 保留为回归；站点表的规划部分由 `site` 家族承担，新的站点选择开变体文件；`compare/*.partial.jsonl` 不进仓库；新目录 `config/terrain/`）。`config/variants/README.md`：家族与输入、命名网格值、`chosen`、成本口径、续跑、决赛。`docs/VERIFY.md` 不用加：本轮没有凭记忆写的游戏数值（实测参数沿用 CLI 与 sweep 已有的默认值）。

## 7. 没做的与原因

- **任何实测与快照**：机器上同时在跑任务 A 的基准；`--measure` 的代码路径测到起服务器之前，真服务器测试写好但没跑。
- **真实地图的站点对照表**（验收的第二条）：要半径 300 的快照文件，拍快照要起矿图服务器，留给主会话；画的地形上的同形状对照已在单元测试里跑通。
- **sweep 模块并入**：按任务书先不动。
- `CLAUDE.md` 的 `fgen compare` 一行没改（子代理不改项目指令文件）：主会话合并时可补上 `--resume` / `--measure` / `--choose` 与 `mining` / `site` 家族。
- 采矿的排序项只有面积与杆：采矿成员的产率也会不同，预设里没有"产率"项，读表时看 `predicted/s` 列；要不要给采矿加一个按产率的排序是一个提议，没做。

## 8. 主会话串行跑的命令

一次一条，不与求解同时：

```sh
# 1. 真实地图快照（矿图服务器，约 2 分钟），绿瓶 0.5 的判断题顺带重出
uv run --extra solver fgen ask site --product logistic-science-pack --rate 0.5 --radius 300 \
    --out /tmp/q-green-0.5.json --snapshot-out config/terrain/ore-map-r300.json.gz
# 2. 站点对照（离线：4 个成员，每个解电路链 + 绿瓶链，--procs 2）
uv run --extra solver fgen compare config/variants/green-site.json --procs 2
# 3. 决赛实测：前 2 名在矿图上走真实地图流程（每个数分钟）；用 --resume 不必重解
uv run --extra solver fgen compare config/variants/green-site.json --procs 2 --resume --measure 2
# 4. 绿瓶链表的第 1 名实测（平地测试图）
uv run --extra solver fgen compare config/variants/green-chain.json --resume --measure 1
# 5. 需要二进制的新测试
uv run --extra solver pytest tests/test_sim_compare.py -m headless
```

## 统计

`uv run --extra solver pytest -m "not headless"`：第一遍 378 过、2 败（`test_station.py` 的两个测试用只收 `(p, gd)` 的假链生成器，站点里传 `suggest=` 让它们炸了；改为只在关建议时才传关键字），修后 `test_station.py` + 两个 compare 测试模块 38 个全过；第一遍其余 378 个全过（8 分 11 秒，负载 3–11，与任务 A 的测试并行）。新测试 20 个（`tests/test_compare_runner.py`）+ 2 个 headless（`tests/test_sim_compare.py`，未跑，只确认能收集）。`ruff check` / `ruff format --check` 通过。`compare/*.partial.jsonl` 进 `.gitignore`。
