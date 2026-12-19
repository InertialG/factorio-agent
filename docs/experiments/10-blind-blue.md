# 10F 盲测第二轮：蓝瓶 0.5/s 整站（真实地图）

2026-11-06，Fable 5.1，同一个 fresh session，接第一轮（`10-blind-red.md`，读过的文件同那里）。为写站点变体文件读过 README 点名的 `config/variants/blue-site.json`（`water: pump` 的样例）——它是 10D 的成品，里面有链参数与答案名，这一点让本轮不完全"盲"：我的链机器与答案是从问题文件与表推出来的，但见过一个可行的先例（见末节）。

**结果：达标。** 实测 **0.5889 包/s**（运行时预测 0.5833，+1.0%；目标 0.5），只有成品汇一个夹具（1 箱子 + 1 loader；11 锅炉 / 22 蒸汽机的电厂、煤矿上带、2 台海水泵、抽油机 + 炼油厂），掉电采样 7 个全 0。墙钟：20:31 开始，23:00 实测完，**约 2 小时 30 分**（链出题 3.5 分、三张链表 26 分、出题两次 32 分（r600 那次 30 分）、站点表 + 实测 63 分，其余是读表与写文件）。

## 按顺序做了什么

| # | 命令 | 结果 |
| --- | --- | --- |
| 1 | `fgen ask chain --recipe chemical-science-pack --rate 0.5 --out docs/experiments/10-blind/blue-chain-q.json` | 3 分 15 秒；28 个类型，**全部是一条 7 段的整配方链**（引擎、高级电路、齿轮、管、电路板、铜线、化学包同在一个周期），AM1 最少 39 台、AM2 27 台；`reach` / `no-underground` 级别被静态否定（B6） |
| 2 | 同上加 `--params '{"belt_inputs":["engine-unit","advanced-circuit"]}'` → `blue-chain-split-q.json`；`--recipe advanced-circuit --rate 0.75` → `advanced-circuit-chain-q.json`；`--recipe engine-unit --rate 0.5` → `engine-chain-q.json` | 秒级；化学包 4 个类型（AM2 `4 x2` 8 台、AM3 `1 x5` 5 台），高级电路 16 个（AM2 `1:3:6 x1` 10 台），引擎 16 个（AM2 `1:1:7 x1` 9 台、AM3 `1:1:4 x1` 6 台） |
| 3 | 写 `config/variants/blind-blue-chain.json`、`blind-advanced-circuit-chain.json`、`blind-engine-chain.json`（各 AM2 / AM3 × plans / fewest，rank `fewest`），依次 `FGEN_PORTFOLIO_CORES=4 uv run --extra solver fgen compare … --procs 1` | 化学包 2 分钟、高级电路 19.8 分钟（AM3 两成员各 546 s 无解，B8）、引擎 3.8 分钟 |
| 4 | 三次 `--choose`（见下） | |
| 5 | `flock … 'fgen ask site --product chemical-science-pack --rate 0.5 --out docs/experiments/10-blind/blue-site-q.json --snapshot-out config/terrain/blind-blue-r300.json.gz'` | 1.5 分钟；`crude-oil x0`（`candidates: []`、`default: null`），B7 |
| 6 | 同上加 `--radius 600` → `blue-site-q-r600.json`、`config/terrain/blind-blue-r600.json.gz` | **30 分钟**；油田 5、铁 8、铜 5、煤 5 个候选 |
| 7 | 写答案 `config/decisions/blind-blue.json`、站点变体 `config/variants/blind-blue-site.json`（三个成员：0.5 默认答案、0.5 blind-blue、0.55 blind-blue；rank `rate`） | |
| 8 | `flock … 'FGEN_PORTFOLIO_CORES=4 uv run --extra solver fgen compare config/variants/blind-blue-site.json --procs 1 --measure 1'` | 3758 s：默认答案 1675 s 后 `route`（硫的带找不到路）；0.5 blind-blue 1163 s 后 `route`（**高级电路的带"自己和自己交叉"**，B9）；0.55 blind-blue 920 s `ok`，实测它 |
| 9 | `--choose r0.55@blind-blue` | |

## 选择与依据

- **化学包链**：`blind-blue-chain` 的 `am3-plans`，**`1e86f055717a468f`**：AM3 `1 x5 direct / no-underground`，周期 3×8 × 5，5 台、120 格、预测 0.5208/s（4% 余量）；AM2 是 `4 x2`，8 台、192 格、正好 0.5。按 `fewest` 第一。
- **高级电路链**：`blind-advanced-circuit-chain` 的 `am2-plans`，**`c512fd865a0dacd3`**：AM2 `1:3:6 x1 lanes=electronic-circuit+copper-cable / reach`，30×9，10 台、270 格、0.75/s 正好。AM3 两个成员 16 个类型全部时间盒内没有周期（`time-box`，未证明），所以只剩 AM2。
- **引擎链**：`blind-engine-chain` 的 `am3-plans`，**`e1280b507bcacfdf`**：AM3 `1:1:4 x1 lanes=iron-gear-wheel+pipe / reach`，20×8，6 台、160 格、0.5/s 正好（AM2 `1:1:7 x1` 9 台、216 格、0.525/s）。按 `fewest` 第一。
- 站点变体文件的 `chains` 只钉这三张表定下的**机器**（与化学包的 `belt_inputs`），不钉 `members`：周期类型随产率变，0.55/s 时 0.5/s 的类型名不再存在（B13）。
- **答案** `blind-blue`：油田 `crude-oil@(336,429)`（最近，2 台抽油机 50/s ≥ 41.7/s，45 格内 119 格水）；铁 `iron-ore@(277,234)`（离油田 201、离煤 53，6/s）、铜 `copper-ore@(127,370)`（离油田 188）、煤 `coal@(232,170)`（离铁 53、离油田 307）；`pipe` 权重 4。理由：默认那组矿离油田 658–740 格，问题文件说默认铁矿在 6/s 需求下只铺得出 4.5/s 的钻机；管道段有上限而带没有，按 README 把化工厂拉向炼油厂。理由全文在答案文件里。
- **站点**：`blind-blue-site` 的 `r0.55@blind-blue`，**`111b2b19ce1b989e`**——唯一可行的成员；按 0.55/s 定规模（引擎链正好 0.5/s，10D 记录过正好定规模的站实测落在目标下面 1%）。站点里实际的链（蓝图库来源）：化学包 AM3 `3 x2 direct`、高级电路 AM2 `1:2:4 x2 lanes`、引擎 AM3 `1:1:5 x1 lanes`——都是按 0.55/s 重解的，不是第 4 步选中的 0.5/s 行（B13）。

## 实测（`compare/blind-blue-site.jsonl` 的 `measured`）

| 量 | 值 |
| --- | --- |
| 成品 | 0.5889/s（采样 0.567 / 0.633 / 0.6 / 0.6 / 0.567 / 0.567），运行时预测 0.5833，离线预测 0.5625，契约 0.625 |
| 窗口 | tick 434787–456387，预热 7200 s（上限） |
| 夹具 | 只有汇：`container` 1、`loader` 1 |
| 电 | 11 锅炉、22 蒸汽机，容量 19.8 MW；实测 9.91 MW（预测 10.50，−5.6%），占容量 50%；掉电采样全 0 |
| 矿与流体 | 铁 6.883/s（+0.1%）、铜 4.383/s（+0.2%）、煤 4.281/s（−3.6%）、原油 44.68/s（−0.9%）、石油气 20.0/s（−1.4%）、水 37.1/s（−5.7%）、硫 0.267/s（−8.6%，最差的口；表的说明：缓冲还在灌） |
| 实体 | 32 台组装机类（AM2 / AM3 / 化工厂 / 炼油厂）、45 炉、38 钻机类（含抽油机）、194 爪、233 杆、2922 带、58 地下带、6 分离器、151 管、14 地下管 |

## 缺陷清单（接第一轮 B1–B5）

| # | 类型 | 什么 | 我怎么做的 |
| --- | --- | --- | --- |
| B6 | 文档 / 工具 | `fgen ask chain --recipe chemical-science-pack` 默认把整棵配方树当一条链（7 段，最少 39 台 AM1），问题文件不提示"站点里引擎、高级电路是各自的链"；怎样把一种原料拆成单独的链（`belt_inputs`）只在 `--params` 的帮助串与 `blue-site.json` 的样例里出现，README / variants README 没有一句。站点按什么规则把哪些中间物做成单独的链也没写。 | 照 `blue-site.json` 的样例加 `belt_inputs: [engine-unit, advanced-circuit]` 重新出题，另为高级电路与引擎各出一题；整配方链的那题（3 分 15 秒）白跑。 |
| B7 | 工具 / 文档 | `fgen ask site` 默认半径 300 时油田一个候选都没有：问题文件写 `crude-oil: {candidates: [], default: null}`，不报错也不提示加半径；README 没说蓝瓶要多大半径。`--radius 600` 那次跑了 **30 分钟**，`docs/scripts.md` 写的是"约 2 分钟"。 | 看到仓库里有 `ore-map-r600.json.gz` 才猜到 600，重新出题。我拍的 r600 快照与仓库里的 `ore-map-r600.json.gz` 不逐字节相同（r300 的相同），原因没查。 |
| B8 | 词汇 / 工具 | 高级电路 0.75/s 用 AM3：16 个周期类型、每个三级，全部 `time-box`（未证明），每个成员 546 s；行的原因把所有类型的统计串成一段，看不出是"每个类型都没解"。不知道是真不可行还是盒子太小，文档没说该把 `time_limit` 放到多少。 | 改用 AM2（同表的可行行）；没有再开加大时间盒的一批。 |
| B9 | 工具（路由器 bug） | `r0.5@blind-blue` 路由失败：`link advanced-circuit: belt path crosses itself at Tile(x=334, y=130)`——路由器自己找出的路径自交，然后整行判 `route` 不可行（1163 s）。按"失败移到下一个候选"的规则它应该换候选或换路，而不是交出一条自交的路再拒绝。 | 不改代码；同一答案 0.55/s 的成员（单元尺寸不同，放置不同）放通了，取它。0.5/s 档本身没有放通的行。 |
| B10 | 工具 | 默认答案（`r0.5@default`）花了 **1675 s** 才以 `route`（硫的带 400001 次扩展后放弃）失败。问题文件已经写明默认铁矿在 6/s 需求下只铺得出 4.5/s、默认矿离油田 658–740 格（超过管段上限）；站点家族没有在规划前用这些事实判掉（契约或距离），而是放置、路由到底。 | 只当对照跑一次；下一批不再开默认答案。 |
| B11 | 文档 | 蓝瓶站点成员的规划要 15–28 分钟一个（920 / 1163 / 1675 s），整张表 63 分钟；`docs/scripts.md` 写 compare 的站点实测是"数分钟"，没有规划时长；任务书 §7 的"约 1.5 h"才是对的量级。 | 后台跑、等。 |
| B12 | 词汇 | 站点层没有"产率余量"旋钮：想要实测 ≥ 目标只能把 `rate` 写高（0.55）。0.5 的行按精确规模建，链正好 0.5/s 时实测会落在目标下（10D 已记，plan-phase10 §6 "带着走的"）。这是"约束进模型"的缺口：目标是下限，模型却按等号定规模。 | 加 0.55/s 成员，按 rank `rate` 让它进决赛。 |
| B13 | 文档 / 工具 | 链表的行是按某个产率解的单元（类型名如 `1:1:4 x1` 只在 0.5/s 存在），站点按自己的 `rate` 重解每条链；所以 CLAUDE.md 要求的"选择指向它所依据的那一行"到站点只剩"机器"这一个参数，站点里实际的链（0.55/s：`3 x2`、`1:2:4 x2`、`1:1:5 x1`）没有任何表行支撑，表里也不显示（同 B4）。文档没说链表该按站点的哪个产率开（目标？目标 × 余量？还要算上站点里多消费者的分配）。 | 站点变体只钉机器与 `belt_inputs`，不钉 `members`；在记录里写明站点里实际的链类型（从 `blueprints/index.jsonl` 的来源读）。更好的做法是按 0.55/s 再开三张链表，没做（每张 2–20 分钟）。 |
| B14 | 工具 / 文档 | 问题文件的煤需求与功率仍是下界：煤 3.08/s、电 5.78 MW；规划出的煤矿契约 6.5/s（13 台钻），实测吃 4.28/s，电 9.91 MW（+71%）。我按下界在煤候选里比较"7 台钻 3.5/s 够不够"，实际要的是两倍的钻机。同 B2，蓝瓶上差得更多。 | 选的煤矿 306 万储量，没受影响；记下。 |
| B15 | 工具 | 问题文件里候选的 `first_dry_s_lower_bound`（铁 7687、铜 7510、煤 10060 s）与站点行的锚定单元（铁 1922、铜 2050、煤 3470 s）仍对不上（同 B3）：站点按更大的契约（铁 7、铜 4.5、煤 6.5/s）铺了更多钻机。回答者按问题文件判断"窗口内不枯竭"是按错的规模判的。 | 记下；实测未受影响。 |

## 盲测的边界

- 见过 `config/variants/blue-site.json`（README 点名的 `water: pump` 样例），里面有 10D 的链参数（AM2、`belt_inputs`、成员名）与它的答案名 `fable-blue`；`plan-phase10.md` §6（允许读）也写了"默认答案矿不够、离油田 550 格，答案选油田旁的矿区并把管道权重提到 4"。我的 `belt_inputs` 直接来自那个样例（B6：文档里没有别的出处）；答案的取舍（油田旁一组矿、`pipe` 4）与 §6 的描述一致，问题文件本身也给得出这个结论（默认铁矿 `belt_rate` 4.5 < 6、矿到油田 658–740 格）。没有读 `config/decisions/fable-blue.json`。
- 我的 AM2 高级电路与 AM2 引擎行的蓝图（`c512fd865a0dacd3`、`a0e7cab061a00ec3`）与 `blue-site.json` 问题串里引用的 10D 行相同：同一规格的随时可用求解给同一个周期，可复现。
