# 10F 盲测第一轮：红瓶 1/s 整站（真实地图）

2026-11-06，Fable 5.1，fresh session，分支 `phase10/blind`（自主线 `a686ad5`）。只读了 `CLAUDE.md`、`README.md`、`docs/scripts.md`、`config/variants/README.md`、`config/decisions/README.md`、`docs/design.md`、`docs/plan-phase10.md`（§4、§6、§7）；README 点名的例子文件（`config/variants/red-site-power.json`、`blue-site.json`、`knobs-red.json`、`config/decisions/executor-red.json`）当格式样例读过；为查一个文档没写清的问题读过 `src/fgen/site/decide.py` 的答案文件加载段（B1）。没读 `docs/experiments/10-*.md`、`9-blind-*.md`。

**结果：达标。** 实测 **1.050 包/s**（预测 1.05，目标 1），站点里只有成品汇一个夹具（1 个箱子 + 1 个 loader；电由 3 锅炉 / 6 蒸汽机的电厂单元给，煤从煤矿上带），掉电采样 7 个全 0。墙钟：20:14 开始，20:30 实测完，**约 16 分钟**（其中求解 3.4 分钟、出题 1.4 分钟、站点规划 + 实测 3.2 分钟）。

## 按顺序做了什么

| # | 命令 | 结果 |
| --- | --- | --- |
| 1 | `uv run --extra solver fgen ask chain --recipe automation-science-pack --rate 1 --out docs/experiments/10-blind/red-chain-q.json` | 1.2 s；AM1 14 个周期类型、0 排除；问题文件另列 AM2 / AM3 的类型摘要（AM2 最少 8 台：`1:7 x1 lanes=iron-gear-wheel`，1.05/s） |
| 2 | 写 `config/variants/blind-red-chain.json`（AM1 plans / fewest、AM2 plans / fewest、AM1 留 10% 余量 fewest；rank `fewest`） | |
| 3 | `FGEN_PORTFOLIO_CORES=4 uv run --extra solver fgen compare config/variants/blind-red-chain.json --procs 1` | 201 s，5 个成员全 `ok`；表 `compare/blind-red-chain.md` |
| 4 | `fgen compare … --choose am2-plans` | 见下 |
| 5 | `flock … 'uv run --extra solver fgen ask site --product automation-science-pack --rate 1 --out docs/experiments/10-blind/red-site-q.json --snapshot-out config/terrain/blind-red-r300.json.gz'` | 83 s；铁 4、铜 2、煤 2 个候选；快照与仓库里的 `ore-map-r300.json.gz` 逐字节相同 |
| 6 | 写答案 `config/decisions/blind-red.json`、站点变体 `config/variants/blind-red-site.json`（`power: steam`、链参数 `machine: assembling-machine-2`，答案 默认 vs blind-red） | |
| 7 | `flock … 'FGEN_PORTFOLIO_CORES=4 uv run --extra solver fgen compare config/variants/blind-red-site.json --procs 1 --measure 1'` | 规划两成员各约 95 s，同一个站点蓝图；实测第 1 名；总 190 s 墙钟（实测在 ×64 速度下很快） |
| 8 | `fgen compare … --choose decisions=default` | |

## 选择与依据

- **链**：`blind-red-chain` 的 `am2-plans`，`blueprint_sha` **`44e45af2285f4caf`**：AM2 `1:7 x1 lanes=iron-gear-wheel / reach`，周期 25×8，8 台机器、单元面积 200、预测 1.05/s。按 `fewest`（机器数先）它第一；AM1 的 plans 与 fewest 是同一个单元（1:10 x1，11 台、390 格、正好 1.0/s）；AM1 留余量（目标 1.1）给 1:6 x2，14 台、504 格、39 杆。取 AM2 的理由：机器最少、面积最小，并且自然有 5% 产率余量（正好 1.0 的链实测可能落在目标下面，plan-phase10 §6 的 10D 结果）。
- **答案**：`blind-red`：三种矿都取默认的最近候选（铁 `iron-ore@(-66,35)`、铜 `copper-ore@(-2,61)`、煤 `coal@(-35,28)`），`resource` 权重 4。理由写在答案文件里：需求小（铁 2、铜 1、煤约 0.56/s），三块矿彼此 3–36 格，问题文件里的首台钻机采空下界都在 7200 s 窗口外；铜矿旁有水（电厂岸线）；铁矿边 197 格混矿，加大占矿惩罚。结果：两种答案规划出**同一个站点蓝图**（`3233ded5030bd760`），权重 4 没改变任何放置。
- **站点**：`blind-red-site` 的 `decisions=default`，`blueprint_sha` **`3233ded5030bd760`**（compact 第一，被实测的那个；`blind-red` 是同一蓝图）。

## 实测（`compare/blind-red-site.jsonl` 的 `measured`）

| 量 | 值 |
| --- | --- |
| 成品 | 1.050/s，6 个采样全 1.05（预测 1.05，契约 1.05） |
| 窗口 | tick 313471–335071（预热 5177 s，按填充时间 2469 s 定） |
| 夹具 | 只有汇：`container` 1、`loader` 1；无 infinity 箱、无 energy interface |
| 电 | 3 锅炉、6 蒸汽机，容量 5.4 MW；实测负载 1.815 MW（预测 1.749，+3.8%），掉电采样 `[0,0,0,0,0,0,0]` |
| 矿 | 铁 2.186/s（预测 2.1，+4.1%）、铜 1.047/s（−0.3%）、煤 0.694/s（预测 0.664，+4.6%） |
| 实体 | 8 台组装机、11 台炉、9 台钻机、49 爪、52 杆、449 带、12 地下带、2 分离器、1 海水泵 |

## 缺陷清单

| # | 类型 | 什么 | 我怎么做的 |
| --- | --- | --- | --- |
| B1 | 文档 | `plan-phase10.md` §7 写"答案文件（`power="steam"`，无供料夹具）"，但 `config/decisions/README.md` 的答案文件格式里没有 `power`，只有 `patches` / `place_costs` / `order_priority`；`power` 实际是站点变体文件的 `SiteParams` 字段（`config/variants/README.md` 的 `site` 家族一段）。两处说法不一致，文档里找不到哪个对。 | 读了 `src/fgen/site/decide.py` 的答案加载段，确认答案文件不认 `power`；把 `power: "steam"` 写进站点变体文件的 `base`。 |
| B2 | 工具 / 文档 | 问题文件的煤需求只是下界（`demand.recipes.coal` 0.216 + 电厂燃料下界 0.341 = 0.557/s），规划出的煤矿按 1.5/s（3 台钻）定规模、实测吃 0.69/s；问题文件给的电厂功率下界 1.365 MW，实测 1.815 MW（+33%）。问题文件说了是"下界"，但回答者按下界判断"候选够不够、多久采空"会低估。 | 不影响这一轮（最近煤矿量足）；记下。 |
| B3 | 文档 | 问题文件里各候选的 `first_dry_s_lower_bound`（铁 10766、铜 8781、煤 7303 s，按 `window_s` 7200 规划）与站点行里的锚定单元（铁 1007、铜 969、煤 828 s）差一个数量级：站点规划用的是另一个窗口 / 另一组钻机（`SiteParams.window_s` 默认"实测的基础窗口"）。答案 README 叫回答者权衡的正是这个数，却没说站点会用什么窗口重算。 | 没有改 `window_s`（文档没说该改多少）；记下。实测不受影响。 |
| B4 | 工具 | 站点表的一行不记它里面的直插链是哪个蓝图：要核对"站点用的链 = 我选的链行 `44e45af2285f4caf`"，只能去 `blueprints/index.jsonl` 里按来源找（站点行的来源列着 `member: 1:7 x1 reach`）。CLAUDE.md 要求选择指向行，站点到链这一跳没有直接指针。 | 在蓝图库索引里核对：站点行的链成员是 `1:7 x1 reach`，与所选链行同类型同级别。 |
| B5 | 文档 | 实测行 `measured.same_render` 是 `false`，而 "Finalists measured" 表的 unit 列写 `same`、`measured.blueprint_sha` 等于行的 sha。README 只说"规划窗口按填充时间放长，所以实测的站点可能与离线行不同，`measured.same_render` 记了"，没说 `same` 与 `same_render` 各指什么；读表的人看不出被测的是不是这一行的渲染。 | 按 `blueprint_sha` 相同、`unit: same` 认定测的是这一行；记下。 |

非缺陷但值得记的：答案文件的 `resource: 4` 对这张图没有任何效果（两成员同一蓝图）；电厂 3 台锅炉只用 34% 容量（plan-phase10 §6 已记的 10C 带着走的缺陷，"按爪子峰值定台数"）。
