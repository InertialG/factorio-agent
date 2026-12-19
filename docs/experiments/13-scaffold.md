# 阶段 13 脚手架记录

任务书 `docs/plan-phase13.md`（holo 2026-11-09 批）。每批一节：量了什么、改了哪里、测试。

## 批 0：位姿——8 个位姿对 4 个（§2.3，2026-11-09）

在 beta 的快照上重做第二轮的两次规划（红瓶站：开局快照、0.5/s、8 台研究室；绿瓶站：回合 5 的快照、`green-slack` 答案文件、15 台），`SitePlan.poses` 分别为 4 个朝向（现状）与 4 个朝向 × 镜像。一次性实例，不碰 beta。

| 站 | 位姿 | 实体 | 路由里的带 / 地下带 / 电杆 | 规划墙钟 |
| --- | --- | --- | --- | --- |
| 红瓶 | 4 | 482 | 264 / 16 / 21 | 48.6 s |
| 红瓶 | 8 | 480 | 264 / 16 / 19 | 53.3 s |
| 绿瓶 | 4 | 1196 | （第二轮 006 的数：416 / 48 / 32） | 291.5 s |
| 绿瓶 | 8 | 失败 | `ContractUnmet: iron-split#0 MinRate(3.75): links supply 0/s` | — |

结论：红瓶省 2 根电杆、带子一根不少；绿瓶一个被镜像的单元让分离器输入的供给核对为零（镜像后的车道或口的契约没对上，`layout/transform` 的 `_swap_lane` 覆盖不到这条路径）。按任务书"没赚就到此为止"：`poses` 保持 4 个朝向，镜像位姿不进默认搜索；镜像契约的那个缺口记在这里，等有需要镜像的单元时再查。脚本在会话草稿目录（`poses.py`），不进库。

## 批 1：锚点单元与已部署单元当固定端（§2.1，2026-11-09）

调研（`docs/research/survey-anchors.md`）的结论进了设计：主形态是优先分流器抽头，箱子缓冲作为可选变体暂未做。

改了哪里：
- `gen/anchor.py`：`anchor_unit(gd, material, producer, shares, spare, reserve, priority)`——一进多出的分流器干线，每级一个抽头、两格一级、抽头左右交替（抽头前面两格的引导空间不被下一级挡住），最后一根干线带是最后一个口；消费者口在前、空口在后；`first` 消费者（蒸汽电厂）的那级带 `output_priority`。空口的契约速率 = `reserve`。`predict` = 带子容量。
- `gen/site_sweep.py`：`StationSpec.anchors`（物料 → `AnchorSpec(spare, reserve)`）与 `StationSpec.external`（物料 → 已部署的 `(PlacedUnit, 口)`）。`supply` 先看 `external`：固定端进 `plan.fixed`（一次），消费者直接链到那个口，`plan.supplies` 记 `external` 行，`require_supply` 用它在放置前拒"要的比空口能给的多"；否则生产者按消费者之和加 `reserve` 定尺寸（炉排分多排时 reserve 跟第一排）。`feed` 对有锚点规格的物料生成一个锚点单元代替分离器级联。`demand_counts`、`consume`、`add_fixtures` 把 `external` 的物料当"有人供"处理，不往下走配方树。`ports()` 不列锚点（与分离器同：没有计数器），`flows` 的优先级与 `shared` 认锚点家族。
- `site/build.py`：`require_supply` 对 `external` 行的建议词改成"空口的 free 不够：少要一点、换口、或建一个 reserve 更大的站"。
- `site/decide.py`、`cli.site_demand`：`stop` 集合——外部供给的物料不再算矿与电力下界。
- `world/god.py`：`unit_ports` 多记 `entity`、`approach`、`upstream`；锚点走 `anchor_ports`（输入、消费者口带 `linked_to`、空口带 `spare: true`、`free`、`linked_to: null`）。`record_unit(rec)` 把记录重建成固定端（世界坐标、位姿恒等、`meta.anchor` 让 `Site.check` 不把快照里"已占"的自家格子当不可建）。`resolve_supplies(w, {物料: "记录#口"})` 校验是该物料的输出口、未接、是空口。`deploy_station(..., anchors, supplies)`：固定端不进蓝图、不进记录；建成后 `link_supplies` 给旧记录的口写 `linked_to`、兄弟空口扣 `free`，账 `deploy.link`（神力）；报告多 `anchors`、`supplies`、`links`。
- `world/request.py`：规格字段 `anchors`、`supplies`（`supplies_of` 对世界的记录解析）；`cli`：`--anchor MAT:SPARE[:RESERVE]`、`--from MAT=RECORD#PORT`。
- 简报 `world/beta/PLANNER.md` 加了锚点与 `supplies` 的用法。

测试 `tests/test_anchor.py`（6 项）：单元几何与契约（抽头位置、交替、优先侧、口前空间不压自家格子）；站内锚点（炉排尺寸含 reserve、空口没夹具、路由零违例）；记录行与 `record_unit` 往返；**第二个站从已部署锚点的空口取铁板**——地形把第一座站的格子当已占，第二座站不建铁矿与铁炉排，新实体与旧站零重叠，流量预测拿到契约，要得比 reserve 多在放置前被拒并点名"deployed"；`resolve_supplies` 的四种拒绝；`site_demand` 的 `stop`。

未做 / 待核对：箱子缓冲变体；锚点在世界里实际部署一次并让第二座站接上（第三轮里做，进 VERIFY）；老记录（beta 现有两站）的口没有 `entity`，不能当供给端——它们也没有空口，无妨。

## 批 2：研究室爪子串联（§2.2，2026-11-09）

**实机核对**（子 agent，`scripts/verify_lab_chain.py`，VERIFY §24）：爪子只在下游研究室该瓶 ≤ 1 时取、一次一手（无加成 1 个）、不看上游留多少；一条链的供给就是链首爪子的吞吐（`inserter` 实测 0.857/s，种子估算 0.84；`fast-inserter` 2.41/s，估算 2.4），链上第 i 只爪子搬它后面所有台吃的所有瓶；超过吞吐时**末端整台饿死**而不是逐台递减（chain-8：前 5 台 0.86、后 3 台 0）。红瓶 5 s 单位：`inserter` 一链 4 台、`fast-inserter` 12 台；红绿同链两种瓶交替搬，没有偏爱。调研里"每次传递打断研究室"在 2.1.23 不成立（加成 +1/+2 研究量仍满额）。

**实现**：`LabBankParams.feed = "belt" | "chain"`（默认 belt，旧行为逐字不变）。`chain`：研究室 4 格一台，相邻台之间一只朝西的爪子（从西台取、放东台），链首上方一只爪子从带子上料；`chain_len(p, gd)` = min(各瓶 ⌊爪速/每台该瓶速率⌋, 1 + ⌊爪速/每台各瓶之和⌋)（VERIFY §24 的两条约束），台数超过就分成几条链并排，带子跨过所有链首。带子改成**向西流**、口在东端，这样链首西侧那一列不被任何口的引导格占用，第三种瓶的带子从西侧竖着进（只能一条链；超过链长就 `Infeasible` 并建议更快的爪子）。`invariants` 认可链内爪子从研究室取。`lab_params(**lab)` 透传 `feed`、`inserter`，所以请求里 `lab: {"feed": "chain"}` 就能用。`characterization/lab_bank` 表没另起：§24 的表加脚本就是它。

测试 `tests/test_lab_bank.py` +3：链长公式只从种子来；链式研究室组只给链首上料、链内爪子从一台取放下一台、口在东端朝西、带子模式逐字不变；三种瓶单链、第三口在西侧朝南、各口引导格不压自家格子、超链长拒绝并点名爪子、带子模式三瓶拒绝并指向 `feed='chain'`。

未核对：带子上料的链首（核对时链首从箱子上料；带上两道各有瓶时每手仍 1 个，应当一样）；研究速度加成下的链长按推断；在世界里部署一次。

## 批 3：回合之间暂停（§2.4，2026-11-09）

子 agent 实现并实机核对，见 VERIFY §23：`run.pause/resume`（`game.tick_paused`，账 `pause`/`resume`，状态未变不写账）；`probe.overview` 与 `status` 报 `paused`；`apply` 执行完无人在线就暂停（`--no-pause` 关），`wait` 开头复位、结束回 1 倍速再暂停，有人在线不暂停不提速；快照对暂停中的世界照拍；暂停随存档保存，所以 `run.instance` 开快照后先复位（只动实例）。测试：`tests/test_world_request.py` +6（离线），`tests/test_sim_world.py`、`tests/test_sim_world_save.py` 各 +1（headless）。未核对：玩家连入暂停中的服务器看到什么（等 holo 连一次）。
