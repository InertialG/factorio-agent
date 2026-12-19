# 9 · F3 周期级入库：最小单元与按产率自动配 k（2026-11-07）

分支 `phase9/period-library`，任务书 `docs/plan-phase9.md` §11 "任务 F3"（动手前先提交，`6353cde`）。holo 的方向："最好是保存最小单元，重复数是可以修改的，在检索的时候应该可以检索到这种低于目标的，然后自动匹配到满足产率的 k 给出。"

## 1. 现状与问题

直插链求解器解的是周期 `Period`（最小重复单元：几台机器、带行与每道负载、管口、规格），生成器按 k = ceil(目标 / 周期产率)（`plans()`）用 `period.tile` 向东铺 k 份，再过 `lane_repeats`（一条带的道能承载几份周期）。F1 的库只存铺完的单元：蓝图串 + `periods: k` + 周期指标；周期对象、每周期产率、每道负载都没进库。后果：同一周期在 0.5、1、2/s 三档是三行（电路 207 行里大半如此），而且取回的蓝图不能换 k 再铺。

## 2. 实现

### 2.1 周期的 JSON（`solve/period.py`）

`period_json(per)` / `period_from_json(d)`：尺寸、放置（名、坐标、方向整数、`extra`）、带行（`y`、角色、每道物料、每道负载、带档）、管口、规格（`CycleSpec` 的 `asdict`，读回时列表还原成元组、阶段还原成 `Stage`）、`stage_of`、`fluid_of`、`meta` 的 JSON 子集（`metrics`、`inserters`、`poles`、`pipes`、`links`、`proved_optimal`；`seconds_to_find` 这类不进）。读回与原周期的 dataclass 字段相等（测试 `test_period_json_round_trips`）。

### 2.2 记录与重铺（`gen/direct_chain.py`）

- `period_record(per, pl, level, p, gd, params)`：用 `build_unit(per, replace(pl, periods=1), p, gd)` 建铺 1 份的单元，`psha` 取它的 `blueprint_sha`（与 F1 同一算式；k = 1 的单元因此与周期同 sha）；`metrics` 是它的单元指标（与 `index.jsonl` 同口径）；`rate` = `pl.rate`（每周期产品 / 秒）；`k_max` = `lane_repeats(per)`（没有带负载时为 None）；`inputs` / `outputs` 来自 `flows(spec)` 的每周期进出料加管口流量；文件内容 = `{"family", "period": period_json, "plan": {exact, rate, product, intermediate, intermediates}}`。
- `retile(data, k, params, gd, target_rate=None)`：从文件重建 `Period` 与 `ChainPlan(periods=k)`，`DirectChainParams(**params)` 换上目标产率（默认 k × 每周期产率；目标只影响契约的 `MinRate`，不影响蓝图），`build_unit`，过赢家过的四道检查：`check_period`、`lane_repeats ≥ k`、管段长度、`validate_unit`，不过就 `Infeasible`。
- 两处供解（赢家 `offer_solutions`、备选 `_alternative`）的 `Solution` 多带 `period=period_record(...)`。写入方（`compare`、各 `sweep`）代码不动。

### 2.3 库（`blueprint/library.py`）

- `PeriodRecord` dataclass；`Solution.period`。
- `Library` 多读写 `periods.jsonl`（`self.periods`，按家族、sha 排序），`add` 时：单元行加 `period_sha`，周期按 psha 去重（再来只追加 `units` 与来源），文件 `period/<psha>.json` 不存在才写；来源与单元的同一条再加 `k`。返回的计数多一项 `periods`（`_library_write` 打印）。
- 参数规范化：`params` 存进索引前先过一次 JSON（元组变列表），比较也用规范化后的值。F1 里 `sol.params`（带元组）与读回的 `e["params"]`（列表）永远不等，每次重跑都往来源里写一份 `params`；现在不会了。索引行的 `params` 本身的字节不变（`json.dumps` 本来就把元组写成列表）。
- 检索：`match_periods(rate, family, recipe, preset, constraints, gd)`：每个周期 k = `k_for` = max(1, ceil(rate / 每周期产率 − 1e-9))，k > `k_max` 的去掉，`tiled_metrics(pe, k)` = 面积、机器、杆、爪 × k，`cost` × k（6 位小数的一份成本乘 k，与精确值差 < 1e-5），`kinds` 不乘（与 `presets.unit_metrics` 同口径；面积能乘是因为周期的带行与管口横贯整个宽度，k 份的外框宽恰是 k 倍），约束套在推出的指标上（`_violations` 从 F2 的 `violations` 抽出来，周期行用自己的 `entities` 字段，不读文件），按预设键排，缺项最后，平手按 sha。
- `fgen blueprint periods [--recipe] [--rate X] [--rank P] [--max-area] [--max-machines] [--allowed]`、`fgen blueprint tile PSHA (--rate X | --k K)`（`cli.py`）。`tile` 先按 `k_max` 拦，再 `retile`，stderr 一行摘要（k、产率、指标、蓝图 sha、是否已在库里），stdout 蓝图串。两者都不写库。

## 3. 真跑

`FGEN_LIBRARY=/tmp/lib-f3 uv run fgen compare config/variants/circuit-smoke.json --procs 2`：3 个蓝图、3 个周期、4 条来源（与 F1 §5 同一组解；穷尽后端每个规格只交 1 个周期）。`fgen blueprint periods --rate 3 --rank compact`：三个 2/s 的周期各配 k = 2（`k_max` 恰为 2），面积 266、机器 10，按杆数 / 成本排。`tile 4a0003 --rate 3`：铺 2 份得到新蓝图 `0af69a7735a5b706`（库里没有这个 k 的单元，摘要标 "not in the library: a new tiling"）；`--k 99` 被 `k_max` 拦下。

脚本里的整表检查（电路 2/s 与 4/s 两次 `generate` 在收集作用域里，CP-SAT）：49 个单元、34 个周期；2/s 的赢家周期 `529828c5…` 与 4/s 的 `501f50e2…` 同一个周期（`units` 两项，k = 1 与 2）；每个单元按它的 k 从库里重铺，蓝图 sha 全部与单元行相同，指标与 `tiled_metrics` 相同（一行的成本差在 6 位小数的乘法误差内）。

## 4. 验收对照

| 项 | 结果 |
| --- | --- |
| 往返 | `test_period_json_round_trips`：放置、带行、管口、规格、标注相等，`check_period` 仍过 |
| 同一 k 字节相同 | `test_library_links_units_to_periods_and_retiles_them`：每个单元行的 `period_sha` 按同一 k 重铺，sha 等于单元 sha；k = 1 的 psha 等于单元 sha（`test_every_solution_carries_its_period`） |
| 换 k 可用 | `test_retile_to_another_k_is_valid`：2 倍目标 → k = 2，不变量通过，机器 ×2、宽 ×2；k_max + 1 → `Infeasible("… overload …")` |
| 检索 | `test_match_periods_computes_k_within_k_max`：k 按 ceil（整倍不进位），超 `k_max` 不列，预设排序、缺项最后，约束按 k 份套，`excluded` 计数；`cpsat.solve` 被 monkeypatch 成 fail |
| 去重与幂等 | 同一周期来自 2/s 与 4/s：一份文件、一行、`units` 两项；再 `add` 一次 `{"new": 0, "sources": 0, "periods": 0}` |
| 表的字节 | 特征化表与 compare 表不读库，字节不变；`index.jsonl` 的行多 `period_sha`，`params` 的字节不变 |
| 测试 | 见 §5 |

## 5. 测试与检查

`uv run --extra solver pytest -m "not headless"`：553 passed, 66 deselected（10 分 25 秒，含新模块 `tests/test_period_library.py` 的 7 个用例；F1 的 `test_library_dedups_by_sha_and_appends_sources` 只改了计数字典多出的 `"periods": 0`）。`uv run ruff check .`、`uv run ruff format --check .` 过。没有新的凭记忆数值（周期只存求解器已算出的东西，k 的算式是生成器原有的），`docs/VERIFY.md` 未改。

## 6. 没做 / 待定

- ~~仓库里 `blueprints/` 的 705 个直插链单元行还没有 `period_sha`，`periods.jsonl` 还不存在~~：2026-11-08 各表重跑后补上，见 §7。本轮没再出现的历史解（73 行，多数是 palette 旧候选）仍没有 `period_sha`：周期的带行与负载不能从蓝图串恢复，只能等它们再被解出来。
- 冶炼列、矿、油田、站点没有周期记录（不是周期生成器）；锚定单元可复用的是规则而不是坐标，另议（holo 2026-11-07 的第二个方向）。
- `fgen gen` 不写库；热启动未做。
- `rerank`（F2）仍按单元行；周期级的"换目标重排"就是 `periods --rate X --rank P`。

## 7. 填充记录（2026-11-08）

空机串行重跑全部求解表与 compare 表（脚本 `f3-regen.sh`，2026-11-07 21:20 起，11-08 01:57 止；每步前等负载降到 4 以下；对照脚本 `cmp_tables.py` 忽略耗时、负载、时间戳字段）。

| 项 | 结果 |
| --- | --- |
| 周期库 | `periods.jsonl` 549 个周期（reach 251、full 155、no-underground 143），`period/` 549 个文件；产品：电路 139、红瓶 98、蓝瓶 97、绿瓶 65、塑料 38、高级电路 34、引擎 34、硫酸 22、石油气 8、硫 6 |
| 单元行 | `index.jsonl` 736 → 767 行；直插链 735 行里 662 行带 `period_sha`（周期的 `units` 共 663 项，一个单元两处来源）；73 行是本轮没再被解出的历史解 |
| 四张求解表 | `direct_chain`、`fluid_chain`、`solver_time` 的蓝图全部不变（只有耗时字段）；`palette` 见下 |
| compare 表 | 32 张里 30 张蓝图不变；`blind-blue-site` 与 `knobs-green` / `knobs-red` 各一行换解，见下 |

换了解的行与处理（§7 口径：换解的行要补实测，`measured` 为空的换解行不算达标）：

| 表 / 行 | 旧 → 新 | 处理 |
| --- | --- | --- |
| `palette` green-r0.5-cheap | `f3346ced` 8 杆 323.5 → `51858509` 9 杆 324.5 | 组合驱动按完成顺序平手（`plan-phase10.md` §8 已记）。整表重跑后与**空机单独**重解（负载 0.47，28 分钟）两次都给 9 杆的解；实测 0.5/s 达标。**按 `cheap` 键差 1 杆（0.3%），本轮接受**；323.5 的蓝图仍在库里（`fgen blueprint show f3346ced`），要它时按 sha 取 |
| `palette` green-r0.5-simple | `f4eb9a5e` 1371.5 → `a92bd62d` 1367.5（更好） | 实测 0.5/s |
| `palette` circuit-r2-compact-prove | 蓝图不变 `39aaa763` | 旧实测丢失（整表重跑时该行重测），重测 2.0/s |
| `blind-blue-site` r0.55@blind-blue | `111b2b19` → `83af7390`（站内电路链平手换解，键相同） | 实测 0.5778/s（预测 0.5833），`chosen` 仍是它 |
| `blind-blue-site` r0.5@blind-blue | 路由失败 → `263d9730` ok | 10G 的 B9 修复（路由器不交回自交叉路径）后第一次重跑出来；实测 0.5111/s |
| `knobs-green` c3/cheap、`knobs-red` c1/compact | 换解，从未实测 | 不补（§7：原本没有实测的行不要求） |

实测命令（服务器锁下串行）：`fgen sweep palette --only green-r0.5-cheap,green-r0.5-simple,circuit-r2-compact-prove --measure --measure-missing`（28 分钟）、`fgen compare config/variants/blind-blue-site.json --procs 2 --resume --measure 2`（54 分钟）、再 `--only green-r0.5-cheap` 单独一次（28 分钟）。教训同 11-07：组合驱动的行不要与别的求解并发；但这次空机单独跑也没回到旧解，说明 F3 每个解多建一份 k = 1 单元改变了完成顺序——这类平手换解以后按 §7 补实测即可，不追求字节复现。
