# 10-fixes3：第二次盲测之后的小修（plan-phase10 §9 的 C1–C7 与 §8 可选项）

分支 `phase10/fixes3`（接 `fgen` 的 `46df264`）。任务书：`docs/plan-phase10.md` §9 的 C1–C7 与 §8 末尾的三个
可选项；缺陷原文见 `docs/experiments/10-blind2-blue.md`，B 系列的处理先例见 `10-blind-blue.md` 与 `10-fixes2.md`。机器约定：
另一个代理在同机空机串行重跑求解表与对照表，所以本轮**不跑任何 `fgen sweep` / `fgen compare` / `--measure`，不起服务器，不碰
`.fgen-server.lock`，不跑全量测试**；只跑 ruff 与改动涉及的单个测试文件（`FGEN_PORTFOLIO_CORES=2 uv run --extra solver pytest
tests/test_xxx.py -m "not headless"`）。规则 1：每一项先写纸上方案（§1），再写复现测试（修前红），再修；一组一个提交。
§7 口径：不写新字段 / 不给新参数时默认路径的蓝图字节不变；每项都写明会不会动现有表。

## 0. 调研核实（只读，离线）

- **C4 的根子**：放置估算（`site/place.py` `candidates`）已经有 `fluid_too_long` 过滤——但它只看**这一条链路的两个口**
  （候选口到生产者口的盒长 + 两端单元的 `segment_extent`）；路由器（`route/pipe.py`）对**共用一个液体输出口的几个消费者**
  判的是**整张管网**：全部管子的包围盒长 + 生产者的 `segment_extent` + **每个**消费者的 `segment_extent`（"a shared network adds
  every consumer's, conservatively"）。蓝瓶站里石油气口同时喂塑料与硫两台化工厂：放硫的化工厂时，它自己到炼油厂口的盒长
  在上限内，但塑料那一支已经把管网拉向另一边，网的包围盒 + 三个 `segment_extent` 过了 320。所以"每块矿都在管道上限内"
  （问题文件的 `exceeds_pipeline_extent` 全 false）却路由失败是两个检查口径不一致，不是估算的"回头路"问题本身（那是
  `pipe` 权重解决的另一半：权重 4 把化工厂拉近）。
- **已提交的表里有几行是放置重试过的**（`placement_attempts > 1`）：`grep` `compare/*.jsonl` 与 `characterization/site.jsonl`，
  只有 `compare/plastic-site.jsonl` 两行是 2；塑料站的石油气口只有一个消费者（没有"同伴"），所以 §1.3 的过滤对它们不生效。
  其余所有站点行 `placement_attempts` 1：第一个候选就放通了——过滤只删"路由必败"的候选，不会动第一个放通的候选的位次。
- **C5 的时间都花在哪**：`compare.runner.measure_finalists` 先在本进程**离线**重新生成前 k 名（蓝瓶一个成员约 20 分钟，
  规划 + 路由），核对 `blueprint_sha`，之后才进 `open_measure()`（起服务器）。盲测把整条命令包在 `flock` 里，所以那 20 分钟
  别人排不上服务器。站点家族在服务器上的那段（`site_measure.station_rows`：快照 → 规划（链复用 `units`）→ `warmup_for` 路由
  ≤ 3 次 → 部署 → 实测）本来就必须在服务器起着时做，约 5 分钟。`fgen ask site` 同理：服务器只用来拍快照（+ 探半径），
  之后的候选事实（34 s）与规划（4–6 分钟）离线，但命令包在锁里。
- **C6 的事实**：`sim/site_measure.py` `startup` 的 docstring 已经写明"Not a fixture: nothing is refilled; every later fuel item
  comes from the site's own mine"；每台锅炉放一组（`stack_size`，种子）燃料，部署后一次，`measured.startup` 记下。文档
  （fresh session 读的 `config/variants/README.md`、`docs/scripts.md`、`plan-phase10.md` §7）没有一个字。
- **C7**：`gen/power.shore_tiles(terrain)`（有水邻格的可建陆地格）是电厂与海水泵锚定共用的岸线定义（`shore_anchor`），
  问题文件里没有它；`plan_facts` 规划出的 `plan.fixed` 里电厂与水源单元的 `meta["anchor"]` 已带 `shore` 与 `distance`（到
  `near` 的距离），只是没写出来。
- **C2**：`cmd_ask` 在候选为空时已经用 `probe_radius` 探到了最近资源与建议半径（13 s），只是写进 `note` 让人再问一次。
- **C3**：`--no-plan` 帮助串"11 min for blue"是 10G 修裁剪之前整张快照上的数（642 s）；`scripts.md` 的 236 s 是裁到清障矩形后
  （盲测链参数 AM2）；blind2 的 364 s 是 AM3 / AM3 / AM2 链（AM3 高级电路 16 类型全 `time-box`，占大头）。`--radius` 的帮助
  不写默认值。

## 1. 纸上方案（规则 1）

### 1.1 文档组（C1、C3、C6）

| 条 | 改哪里 | 写什么 |
| --- | --- | --- |
| C1 | `plan-phase10.md` §4 第 41 行；`docs/scripts.md` 新一段"服务器锁" | 服务器自己取锁（§1.3 C5），命令**不要再包 `flock`**；要手工排队时不用 `-c '<字符串>'`（隔离会话的命令检查拒绝），把命令写进脚本文件再 `flock LOCK bash script.sh`（同一把锁） |
| C3 | `cli.py` `ask` 的 `--no-plan` / `--radius` 帮助串；`docs/scripts.md` `ask site` 行；`config/decisions/README.md` `planned.seconds` 一句 | 规划时长统一写"红瓶 1/s 约 1 分钟（46 s）、蓝瓶 0.5/s 4–6 分钟（AM2 链 236 s；AM3 / AM3 / AM2 链 364 s，`10-blind2-blue.md` 第 9 步）"，出处都指向记录；`--radius` 写默认 300 与 C2 的放大规则 |
| C6 | `config/variants/README.md` 决赛实测一段；`docs/scripts.md`；`plan-phase10.md` §7 的达标句 | 按阶段 10 §1 的口径（夹具 = 实测窗口里**持续**供料 / 吸收的无限源 / 汇 / 电源 / 液体源），锅炉的一次性引燃煤**不算夹具**：部署后每台锅炉放一组（`stack_size`，种子）煤，之后不补，稳态窗口里每一块煤都来自站里的煤矿；`measured.startup.power.inserted` 记了放了多少；核对口径：煤矿产 ≈ 锅炉 + 炉子耗（blind2：4.28 = 4.28/s） |

排除：不改 `design.md` 的夹具定义（它已经是"无限源 / 汇"）。

### 1.2 问题文件组（C2、C7、C4 的事实半截）

- **C2 放大半径**：`--radius` 默认改成 `None`（= 300 起）。拍完 300 的快照，需求里的某种资源没有候选 → `probe_radius`
  （已有）→ **在同一个服务器上**按建议半径（几种资源缺时取最大）重拍一次快照，再算候选；问题文件顶层加 `snapshot`
  （`radius`、`grown_from`、`bounds`、`probed`）。显式给了 `--radius R` 则钉死（今天的行为：空候选 + `note` + 建议半径），
  这样"我就要 300 的问题文件"仍可得。放大只发生在**默认路径会失败**的情形（没有候选就规划不了），没有候选缺失时与今天
  逐字节相同（多一个 `snapshot` 键）。否决：按需求推默认半径（推不出：油田在哪与需求无关）；每次都探半径（多一次区块生成）。
  复现测试：`cli.snapshot_for` 抽成纯流程函数（拍快照、找候选、探半径、重拍各是可替换的调用），假服务器下断言 300 没油 →
  探到 500 → 重拍 500 → `grown_from: 300`；钉了 `--radius 300` 不重拍。
- **C7 岸线事实**：每个候选加 `shore`：`{"nearest": [x, y], "distance": 盒到岸线格的距离, "within_45": 45 格内岸线格数}`
  （岸线 = `power.shore_tiles`，与锚定同一个定义），没有岸线时 `distance: null`；顶层 `shore`：`{"tiles": n, "nearest_to_spawn": d,
  "meaning"}`；`planned.power` 加 `anchor`：`{"shore", "distance"}`（规划出的电厂实际锚在哪、离燃料矿多远），`planned.water`
  同样（水源单元）；`default_check`：快照里一格岸线都没有而规划要电厂 / 水源时写一句"no shore: the steam plant / water
  source cannot be anchored; ask with a larger --radius"。复现测试：画一张带水的地形，断言候选的 `shore.distance` 等于手算，
  没水的地形 `distance: null` 且 `default_check` 有那一句。
- **C4 的事实半截**：`planned.fluid_networks`：规划里每个有消费者的液体输出口一项——生产者单元、消费者单元列表、生产者
  `segment_extent`、各消费者 `segment_extent` 之和、`pipeline_extent`、`pipes_may_span` = 上限 − 两者之和（这张管网的管子
  最多还能跨多少格，含所有消费者）。回答者由此知道"硫 + 塑料共用一张网时管子只剩 N 格"，决定 `pipe` 权重。只读契约
  （`unit.interfaces[].segment_extent`）与链路，不放置。

问题文件只加键，`ask site` 不写任何表：现有表不受影响。

### 1.3 工具组（C4 的放置过滤、C5 的服务器锁）

- **C4 放置时按整张管网判**（选这一种，理由见下）：`LinkEnd` 加 `peers: tuple[Interface, ...]`（默认空）——这个消费者口
  所连的生产者口**已放好的其他消费者**的世界口；`build.ends_of` 填它（只对液体口）；`fluid_too_long` 的盒长按
  {候选口、生产者口、所有同伴口} 外侧格的包围盒算，`segment_extent` 加上生产者、每个同伴与自己——与路由器
  `route/pipe.py` 的 `total` 同一个式子，而且是它的下界（管子至少要盖住所有连接格的包围盒），所以**作为过滤是精确的**：
  删掉的候选路由一定失败，留下的与今天同序。
  三个选项的比较：(a) 问题文件 / 放置前检查——放置前不知道单元会被放到哪，只能给事实（§1.2 做了事实半截）；
  (b) 默认权重在默认检查失败时自动换 `pipe: 4` 重来——失败的那个成员先要花 1053 s 才知道失败，再翻倍；且"换权重"
  是偏好不是计算，答案文件的语义会变得不确定；(c) 放置时把路由器的管网判据提前到候选过滤——零成本（每个候选多
  一次 O(同伴数) 的盒长），确定性，不改任何第一次就放通的站。取 (c) + (a) 的事实。
  对默认字节：只删路由必败的候选，所以 `placement_attempts` 1 的站逐位不变；`placement_attempts > 1` 且失败原因是共用
  管网段长的站，最终放置多半相同（重试本来就是把同一个消费者移到下一个候选）但 `placement_attempts` 会变小。§0 查过：
  已提交的表里只有 `plastic-site` 两行重试过，且石油气口只有一个消费者（无同伴）→ 不受影响。blind2 的 `blind2-oil`
  成员（默认权重）：修后硫的化工厂会跳过那些候选，可能一次放通（也可能仍失败于别的链路）——那张表没进仓库。
  复现测试：`test_multi.py` 加共用口的例子——两个消费者，第二个的自身盒长在上限内、加上同伴后超过 → 被过滤；
  `test_site_build.py` 断言 `ends_of` 填了同伴。
- **C5 服务器自己取锁**：`sim/server.py` 加 `server_lock_path()`（`$FGEN_SERVER_LOCK`；空串 = 不锁；默认是**主检出**根目录
  下的 `.fgen-server.lock`——worktree 的 `.git` 是文件，顺着 `gitdir:` 找到主仓库，这样 `.fgen-server.lock`
  正是 §4 那把锁）与 `ServerLock`（`fcntl.flock`，标准库）。`HeadlessServer.start()` 在建存档之前取锁（拿不到先 `LOCK_NB`
  失败就打一行 "waiting for the server lock …" 再阻塞），`stop()` 释放；`attach()` 不锁（不拥有服务器）。**与外层 `flock`
  兼容**：`flock` 命令把持锁的 fd 留给子进程，`/proc/self/fd` 里有指向同一文件的 fd 就视为已持有、不再取（否则会自己
  等自己）。效果：`compare --measure` 的离线重生成（20 分钟）、`ask site` 的候选事实与规划都在锁外，只有服务器起着的
  那段持锁。否决：把站点家族的实测拆成"快照 → 停服务器 → 规划 → 再起服务器"（地图要重生成、清障两遍，改动大）；
  `--measure` 复用表里同 sha 的离线单元（站点行的离线单元是重新规划出来的，没法从表里恢复）。
  复现测试（无服务器）：`server_lock_path` 的三种解析；`ServerLock` 取到后另一个进程 `LOCK_NB` 拿不到、释放后拿到；
  外层已持有（本进程先 `flock` 一个 fd）时 `ServerLock` 识别为已持有、不阻塞。
  对默认字节：无（不碰生成）。对流程：headless 测试的 `server` fixture 走 `start()`，也会取锁——这正是 §4 想要的排队。

### 1.4 §8 可选项（先看代价）

- **102 杆打磨**（`knobs-red` c1 / c2：`1:10 x1 lanes / reach` 25×12 带 102 杆，c3 `no-underground` 同尺寸 13 杆）：在驱动层
  （`solve/cpsat.py` 的随时可用驱动）首解之后的打磨没把杆数当目标项改进。任何改法都会换 `knobs-red` 六行与可能的
  `palette` / `solver_time` 行的解 → 违反本轮"不动默认字节"的约定，且要主会话空机重跑核对。**不做**；提议见 §3。
- **电厂按峰值偏大**（红瓶 1/s 峰值 3.545 对实测 1.815 MW，蓝瓶 16.97 对 9.91）：按负载定台数需要站点的流量模型
  （`site_sweep.power_load` 要已放置、已路由的 `Site`），电厂却在放置前生成——是个不动点；或者用"契约利用率 × 机器功率 +
  爪子按件数摆动"的规划期模型，但爪子每次摆动的能量种子里没有（VERIFY §16 "未核对"），要实机标定。改默认会换所有
  `power: steam` 站点行的锅炉数。**不做**；提议见 §3。
- **站点家族只在清障矩形上规划**（10-fixes2 §3 已提议）：会换所有站点行的蓝图（`same_render` 更常为真，但要全部重测）。
  **不做**；本轮不加新参数（提议见 §3）。

## 2. 实现与结果

提交：`659f761`（工具组：C5 锁、C4 放置过滤）、`da2a26d`（问题文件组：C2、C7、C4 事实、C3 的帮助串）、最后一个提交（文档组：C1、C3、C6、新键的说明、本记录、`plan-phase10.md` §9 末段）。实现与 §1 一致，两处补充：C2 的 `probed` 在重拍之后仍记第一轮探到的结果（第一版被重拍后的空 hints 覆盖，测试抓到）；C7 的 `within_45` 用 `_between` 同口径的曼哈顿盒距（不是切比雪夫）。

| 条 | 结果 | 复现测试（修前红、修后绿） | 对默认字节 |
| --- | --- | --- | --- |
| C1 | 做了：`plan-phase10.md` §4 改写（命令不包 `flock`；要手工排队写脚本文件），`docs/scripts.md` 新段"服务器锁" | 文档 | 无 |
| C2 | 做了：`cli.snapshot_for`——默认半径 300 没候选 → `probe_radius` → 同一服务器上按建议半径重拍；`--radius` 给了数就钉死；问题文件顶层 `snapshot`（`radius` / `grown_from` / `bounds` / `probed`） | `test_question_planned.py::test_the_default_radius_grows_to_the_probed_one_in_the_same_run`（假服务器：300 → 500 重拍、钉 300 不重拍、探不到不重拍） | 无（`ask site` 不写表） |
| C3 | 做了：`--no-plan` / `--radius` 帮助串、`docs/scripts.md`、`config/decisions/README.md` 同一组数（红瓶 46 s；蓝瓶 236 / 364 s，出处各指到记录） | 文档 | 无 |
| C4 | 做了，取"放置时按整张管网过滤"（§1.3 的 (c)）+ 事实：`LinkEnd.peers`（`build.ends_of` 填：同一生产者液体口已放好的其他消费者），`fluid_too_long` 的包围盒跨所有连接格、`segment_extent` 加所有消费者——路由器 `route/pipe.py` 的同一个式子且是它的下界；`planned.fluid_networks`（`pipes_may_span`）；decisions README 写明"`pipes_may_span` 小就提 `pipe`" | `test_multi.py::test_placement_judges_a_shared_fluid_network_as_the_router_does`（自身在上限内、加同伴后超过 → 过滤；靠近生产者的候选不被过滤；无同伴的口 `peers == ()`）、`test_question_planned.py::test_the_planned_station_says_how_far_a_shared_fluid_network_may_span` | 只删路由必败的候选：`placement_attempts` 1 的站逐位不变；§0 查过已提交表里重试过的只有 `plastic-site` 两行且无同伴 → 不受影响 |
| C5 | 做了：`sim/server.py` `ServerLock` / `server_lock_path` / `lock_inherited` / `main_checkout`，`HeadlessServer.start()` 取、`stop()` 放，起失败也放；`attach()` 不锁；外层 `flock` 持有时识别为已持有 | `tests/test_fixes3.py` 四个（路径解析含 worktree；另一进程 `LOCK_NB` 拿不到 / 释放后拿到；外层已持有不阻塞；`start()` 早失败释放） | 无 |
| C6 | 做了：`plan-phase10.md` §7 达标句、`config/variants/README.md` 决赛实测段写明夹具口径与"引燃煤不是夹具"及核对口径 | 文档（代码 `site_measure.startup` 的 docstring 本来就这么说） | 无 |
| C7 | 做了：`decide.shore_facts`（每个候选 `shore`：`nearest` / `distance` / `within_45`）、顶层 `shore`（格数、离出生点最近）、`planned.power.anchor` / `planned.water.anchor`、无岸线的 `default_check` 一句 | `test_question_planned.py::test_candidates_carry_the_distance_to_the_nearest_shore` | 无 |

跑过的测试文件（`FGEN_PORTFOLIO_CORES=2 uv run --extra solver pytest … -m "not headless"`，逐个、不并行）：`tests/test_fixes3.py`、`tests/test_multi.py`、`tests/test_site_build.py`（32 过）；`tests/test_question_planned.py`、`tests/test_decide.py`（10 过）；`tests/test_knobs.py -k "question or decide or budget"`（10 过，它也调 `decide.questions`）。`uv run ruff check . && uv run ruff format --check .` 干净。全量测试与 headless 没跑（规则）。

## 3. 没做 / 带着走

- **102 杆打磨（§8 可选）**：没做。原因：在驱动层（`solve/cpsat.py` 随时可用驱动的首解 / 打磨）或布局后处理里减杆都会换 `knobs-red` c1 / c2 六行（`0de03a17f1e69707`，102/24/0）与可能的 `palette` / `solver_time` 行的解，违反本轮"不动默认字节"。提议（下阶段）：**opt-in** 的杆修剪后处理——`DirectChainParams.prune_poles: bool = False`，在周期出来后贪心删杆（删后 `validate` 的供电覆盖不变量仍成立才删，确定性顺序），不碰求解器；默认 False 字节不变，开了的成员进 `compare` 对照（c1 / c2 预期从 102 降到 c3 的 13 一级）。
- **电厂按峰值偏大（§8 可选）**：没做。原因：按负载定台数需要 `site_sweep.power_load`，它要已放置、已路由的 `Site`（流量模型），电厂却在放置前生成——不动点；规划期的"契约利用率 × 机器功率 + 爪子按件数摆动"模型需要爪子每次摆动的能量，种子里没有（VERIFY §16 的峰值模型本身"未核对"），要实机标定。改默认会换所有 `power: steam` 站点行的锅炉数（`red-site-power`、`blue-site`、`blind*-site`、`site` 表红绿行）。提议：`SiteParams.power_sizing: "peak" | "load"`（默认 `peak`，字节不变）；`load` 用两遍规划（第一遍按峰值放置路由，`power_load` 得到负载，第二遍按负载 × (1 + headroom) 重生成电厂），实测对照红瓶 1/s（峰值 3.545 对实测 1.815 MW）与蓝瓶（16.97 对 9.91）。
- **站点家族只在清障矩形上规划（§8 可选，10-fixes2 §3 已提议）**：没做。原因：会换所有站点行的蓝图（放置窗口与岸线候选随地形范围变），要全部重测。提议：`SiteParams.plan_area: "snapshot" | "cleared"`（默认 `snapshot`），`cleared` 时 `SiteFamily.build` 先 `work_area` 再 `crop`（`plan_facts` 已经这样做），新站点开成员用它，`same_render` 更常为真、规划更快（蓝瓶 642 → 236 s）。
- C4 的另一半没动：放置估算的"回头路"计价把消费者推远（10D 带着走）仍要靠 `pipe` 权重；本轮只保证"必败的候选不再试"。blind2 的 `blind2-oil`（默认权重）成员修后会不会一次放通没验证（那张表没进仓库，本轮不跑 `compare`）。
- `lock_inherited` 靠 `/proc/self/fd`（Linux）；别的平台退化成"总是取锁"（包了 `flock` 会等自己）。项目只在 Linux 跑。
- 锁文件默认路径按主检出算（worktree 的 `.git` 文件）；`.fgen-server.lock` 本轮没碰（没起服务器）。第一次真实 `ask site` / `--measure` 时核对两点：两个会话一个等一个的 stderr 提示；`snapshot.grown_from` 在没油田的默认半径下是 300。

## 4. 主会话要重跑的表

- **预期不变**：`direct_chain`、`fluid_chain`、`palette`、`solver_time`（没碰求解器、生成器）；`site` 与所有 `compare/*-site` 表的离线行（放置过滤只删路由必败的候选；已提交表里 `placement_attempts > 1` 的只有 `plastic-site` 两行，且其石油气口单消费者、不受 `peers` 影响）。`compare` 站点行的 `.jsonl` 不多键（`fluid_networks` / `shore` 只进问题文件）。
- **要重跑核对的**：无必须项。若主会话重跑 `plastic-site`，`placement_attempts` 应仍为 2（第一次失败不是共用管网的段长）。
- `ask site` 的问题文件多了 `snapshot`、`shore`、`planned.power.anchor` / `water.anchor` / `fluid_networks`；仓库里没有进版本的问题文件要更新。

## 5. 可能与主线冲突的文件

`src/fgen/sim/server.py`、`src/fgen/site/place.py`、`src/fgen/site/build.py`、`src/fgen/site/decide.py`、`src/fgen/cli.py`（`snapshot_for`、`cmd_ask`、`ask` 解析器）、`tests/test_multi.py`、`tests/test_question_planned.py`、`tests/test_fixes3.py`（新）、`docs/plan-phase10.md`（§4、§7、§9 末段）、`docs/scripts.md`、`config/decisions/README.md`、`config/variants/README.md`。
