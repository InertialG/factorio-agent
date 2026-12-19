# 待实机核对清单（VERIFY）

阶段 0 时本环境没有 Factorio 二进制，下表内容原本都是**凭记忆**写下或由此推出的。阶段 1 起 headless 2.0.76（后迁移到 2.1.23）可用：标"已核对（2.0.76）"的行由 `uv run fgen verify`（`src/fgen/sim/verify.py`，测试 `tests/test_sim_verify.py`）或往返测试（`tests/test_sim_deployer.py`）在游戏里核对过，其余仍按"核对方法"待核。实机核对时只启用 `base` 模组（见 §0）。

"把握"一列是作者自评：**高** = 很确定（多年未变的基础值）；**中** = 记得 1.1 的值，2.0 可能改过；**低** = 只记得大概，或 2.0 格式细节不确定。

通用核对方法（下文简称 *dump 对比*）：在 headless 上执行 `factorio --dump-data`，用 `fgen.data.loader.load_dump(".../script-output/data-raw-dump.json")` 加载，与 `load_seed()` 按 `fields_used()` 列出的字段逐项对比（写个一次性脚本打印差异即可）。

## 0. 实机环境

- 测试服务器与数据 dump 启用 base + space-age + quality + elevated-rails + recycler（2.1 新增的内置 mod），即项目的目标 mod 组合；`FGEN_MODS` 可改。对种子集里的实体，base 与全开组合的原型没有差异，只有配方的 `categories` 不同。
- 平地测试场（`config/test-map-gen-settings.json`）：只把 water 的 `size` 设 0 仍会有湖，需要把 `property_expression_names.elevation` 固定为常数；2.0 的石头是单独的 `rocks` 自动放置项。建图后用 RCON 核对原点 200×200 内无阻挡地块、无实体（`tests/test_sim_server.py`）。
- RCON、`/sc` 与服务器启动的实测细节写在 `src/fgen/sim/rcon.py`、`src/fgen/sim/server.py` 的 docstring 里。

## 1. 种子数据（`src/fgen/data/seed/vanilla-2.0.json`）

**已核对（2.0.76，2.1.23 重新生成）。** 种子文件现在由 `scripts/extract_seed.py` 从真实 `--dump-data` 生成（`_provenance` 记录来源与版本），不再是手写数据，本节原有的逐项核对表作废。重新生成：

```
bin/headless.sh install && uv run python scripts/extract_seed.py "$(bin/headless.sh dump)" 2.1.23
```

手写版与 2.0.76 dump 的差异（供参考，说明哪些"记忆"不可靠）：

- 爪子 `extension_speed` 全部偏低（普通 0.035、快速/集装 0.1、长臂 0.05）；烧煤爪 `rotation_speed` 0.013。
- 大电杆 `maximum_wire_distance` 是 32，不是 30。
- 钢炉 `collision_box` ±0.7（仍是 2×2）；电钻 ±1.35（仍是 3×3）；地下管 y 方向 -0.29..0.2。
- 海水泵：`collision_box` x ±0.6、y -1.05..0.3，但 `tile_width = tile_height = 1`，能耗 60kW（电）；连接点 position (0,0) direction S（向岸侧）。几何库以 `tile_width/height` 优先于包围盒。
- 储液罐四个连接顺序为 N、E、S、W（内容一致）。
- ~~组装机 `crafting_categories` 多出 electronics、pressing 等；铜线、绿板配方类别是 `electronics`~~：这是 space-age 模组的改动，只开 base 时铜线、绿板是缺省的 `crafting`（见 §0）。
- 抽油机 `output_fluid_box` 连接用的是 `positions`（每方向一个），不是 `position`；`load_dump` 已兼容，几何库取 N 向那一个再旋转。

仍未由 dump 覆盖、需实机核对的数据项只剩 §2 的引擎常数。

### 2.0.76 → 2.1.23 迁移记录（2026-10-24）

- 配方的 `category`（单值）改为 `categories`（列表）；`RecipeProto.categories` 随之改为元组，生成器按集合相交判断机器能否生产。2.1 的铜线类别是 `crafting` + `electromagnetics`，1 型组装机的类别只剩 `crafting`、`advanced-crafting`（`basic-crafting` 取消）。
- `defines.inventory.furnace_source` 等熔炉专用常量取消，统一用 `crafter_input` / `crafter_output`。
- `LuaEntity.neighbours` 取消，地下带配对改读 `underground_belt_neighbour`（电杆铜线早已用 `get_wire_connector`）。
- `map-settings.json` 的 `enemy_expansion` 新增三个必填字段，缺了建存档直接失败；`config/test-map-settings.json` 已补。
- 2.1 多了内置 mod `recycler`，游戏会把它自动加进 `mod-list.json`。
- 烧煤钻 `vector_to_place_result` 从 (-0.5,-1.3) 改为 (-0.35,-1.3)；海水泵多了 60kW 能耗字段。
- 其余 VERIFY 条目在 2.1.23 上重跑 `fgen verify` 与全部 headless 测试，结论不变。

## 2. 引擎常数（种子文件 `_constants`，dump 里没有）

| 条目 | 当前假设值 / 约定 | 所在文件 | 核对方法 | 把握 |
| --- | --- | --- | --- | --- |
| 每秒 tick 数 | 60 | seed json `_constants.ticks_per_second` | 常识；无需 dump | 高 |
| 带速 ×8 常数 | 每格（两道合计）8 个物品，即每道 4 个；`items_per_second = speed × 60 × 8`，黄带 15/s | seed json `_constants.belt_items_per_tile`, `geom/belt.py` | 在 headless 里接满一条黄带，用生产统计测 60 秒流量 | 已核对（2.0.76）：`fgen verify` #8，loader 喂满的带 60 秒游戏时间实测黄/红/蓝 14.99/30.01/45.00 每秒，与公式一致 |
| 带道数 | 2 | seed json `_constants.belt_lanes` | 常识 | 高 |
| 爪子基础手持量 | 1（未研究任何手持加成；集装爪也按 1 算） | seed json `_constants.inserter_base_hand_size`, `gen/throughput.py` | 新开存档放各种爪子箱到箱，数每次搬几个；集装爪在 2.0 的基础手持量很可能 >1 | 已核对（2.0.76）：`fgen verify` #6，新势力无研究时烧煤/普通/长臂/快速/集装爪箱到箱最大手持都是 1（`bulk_inserter_capacity_bonus` 为 0），与假设一致 |
| 配方默认耗时 | 原型缺省 `energy_required` 取 0.5 | seed json, `loader.py` | Factorio 原型文档 | 高 |
| 燃烧效率 | 烧煤机器 `effectivity` 视为 1（未读取该字段） | `gen/throughput.py` `fuel_rate` | dump 查看 stone-furnace `energy_source.effectivity` | 已核对（2.0.76）：dump 中 stone-furnace / steel-furnace `energy_source.effectivity` 都是 1 |

## 3. 方向、坐标与几何约定

| 条目 | 当前假设值 / 约定 | 所在文件 | 核对方法 | 把握 |
| --- | --- | --- | --- | --- |
| 爪子方向 | N 向（direction=0）爪子**从北边取、往南边放**：取放格 = floor(中心 + 旋转后的 pickup/insert 向量) | `geom/inserter.py`, `gen/smelting_row.py` | headless 放一个 direction=0 的爪子，北边放箱子装货、南边放空箱，看物品流向；再放 E/S/W 各一个 | 已核对（2.0.76）：`fgen verify` #1，N 向爪子从北格取、往南格放（物品实测流向 + `pickup_position`/`drop_position` 取整都与 `geom/inserter.py` 一致）；E/S/W 为顺时针旋转。约定不变 |
| 向量旋转 | 顺时针 90°（N→E）把 (x,y) 映射为 (-y,x) | `geom/vec.py` | 放 E 向长臂爪，看取放格在东/西 | 已核对（2.0.76）：`fgen verify` #1，E 向爪子从东格取、往西格放，与 (x,y)→(-y,x) 一致 |
| 16 向 direction | 2.0 蓝图直接存 16 向整数 N=0,E=4,S=8,W=12；1.1 蓝图是 8 向（E=2），导入时按版本号 <2 换算 | `geom/vec.py`, `blueprint/import_.py` | 游戏导出一个各向带子的蓝图解码查看；fixtures 中 2.0.28 的铁轨 direction=4 与此一致（来源见 §5） | 已核对（2.0.76）：`defines.direction.east` = 4；游戏导出的东向带/地下带 direction = 4；往返测试四个方向全部一致 |
| 占地尺寸 | `ceil(collision_box 宽/高)`，原型有 `tile_width/tile_height` 时以其为准；E/W 时宽高互换 | `geom/footprint.py` | dump 对比；放实体看占格 | 已核对（2.0.76）：往返测试：蓝图导入后游戏实体的 position 与生成器给出的中心完全一致（含 2×2、3×3、2×1 分流器） |
| 中心奇偶 | 偶数边长中心在整数，奇数在 .5；不符合者判为 `position.misaligned` | `geom/footprint.py`, `layout/validate.py` | 游戏导出蓝图核对 position | 已核对（2.0.76）：同上，往返测试 position 逐个相等 |
| 供电区 | 以中心为圆心、半边长 `supply_area_distance` 的正方形内**完整**的格子；用电实体只要任一格落入即算供电 | `geom/pole.py`, `layout/validate.py` | 实放电杆，在覆盖边缘逐格放爪子看是否通电（游戏实际按碰撞箱与覆盖区相交判断，边缘情况可能不同） | 已核对（2.0.76）：`fgen verify` #9，小杆/中杆周围逐格放 1×1 爪子，通电与否与 `pole.supply_tiles` 完全一致；更大实体与覆盖区部分相交的情况未测 |
| 拉线距离 | 两杆中心距 ≤ 两者 `maximum_wire_distance` 的较小值即可连线 | `geom/pole.py` | 实放异种电杆拉线 | 高 |
| 电网连通 | 校验按拉线距离建图判连通；~~导出蓝图不写 2.0 `wires` 字段，假设放置蓝图时电杆会自动连线~~ → 现在导出器按同一张拉线可达图写出生成树 `wires` | `layout/validate.py`, `blueprint/export.py` | headless 导入生成的蓝图并建造，读回电网数量；若不自动连线，需在导出器写 `wires`（fixtures 显示铜线形如 `[e1, 5, e2, 5]`） | 已核对（2.0.76）：**与假设相反**：不写 `wires` 的蓝图建出来的电杆即使在拉线距离内也**不**自动连线（`fgen verify` #2，两个网络）。已改：`blueprint/export.py` 写出蓝图级 `wires`（`geom.pole.copper_tree`：拉线可达图的最小生成森林，连接器 id 来自种子 `_constants.wire_connector_pole_copper`），测试 `test_export_writes_pole_wires_as_spanning_tree`；写了 `wires` 后实测为一个网络 |
| 液体连接格式 | 2.0 `pipe_connections[]` 每项 `position`（实体内、相对 N 向中心）+ `direction`（指向外侧邻格）；dump 中 direction 可能是整数或名称，两者都接受 | `data/loader.py`, `geom/fluid.py` | dump 中查看 pipe / storage-tank / pumpjack 的 pipe_connections 原文 | 低 |
| 液体相邻判定 | 两连接点格相邻且方向相对才算连通；地下连接不参与 | `layout/validate.py` | 实放管道相邻、错位各一例 | 中 |

## 4. 带子与地下带约定

| 条目 | 当前假设值 / 约定 | 所在文件 | 核对方法 | 把握 |
| --- | --- | --- | --- | --- |
| 带道命名 | `left` / `right` 相对流向；向东流时 left 在北侧 | `geom/belt.py` | 在东向带上手放物品到北侧道，看游戏/脚本 API 报告的 lane 编号 | 已核对（2.0.76）：`fgen verify` #4，东向带：从北侧侧向汇入的物品在 `get_transport_line(defines.transport_line.left_line)`（=1）上，即 left = 北侧，与 `geom/belt.py` 一致 |
| 爪子放带落远道 | 侧面放带的爪子落在离自己远的那条道；从带子正前/正后放带未定义（代码抛错） | `geom/belt.py`, `gen/smelting_row.py`（输出带只占远道） | 实放爪子往带上放物品观察 | 已核对（2.0.76）：`fgen verify` #4，带北侧的爪子放到 right（南、远道），南侧的放到 left（北、远道），与 `geom.belt.drop_lane` 一致（维基 Inserters 页亦同） |
| 爪子从带取两道 | 进料爪从矿带两道都取（矿一道、煤一道的混带能同时供矿和燃料） | `gen/smelting_row.py` | 实测一列石炉 | 已核对（2.0.76）：冶炼列实测（`fgen sweep smelting --measure`）：矿走左道、煤走右道的混带供石炉/钢炉，所有炉子 `no_fuel` 探针为 0，产量达标 |
| 带子连续性 | 带的下一格是不反向的带（含侧向汇入）、同向的地下带入口、同向分流器即视为连续；分流器出口不检查 | `layout/validate.py` | 设计选择，非游戏事实；实机按需补充 | — |
| 带子终点声明 | 进料带末端是有意的死路，用 `Unit.meta["belt_terminals"]` 显式声明后不报 `belt.discontinuous` | `layout/validate.py`, `gen/smelting_row.py` | 设计选择；实机无需核对 | — |
| 地下带 `type` 字段 | 蓝图实体 `type` 取值 `"input"` / `"output"`；缺省按 `"input"` | `layout/validate.py` | 游戏导出一对地下带的蓝图解码查看 | 已核对（2.0.76）：`fgen verify` #3，游戏导出一对地下带：`type` 为 `"input"` / `"output"` |
| 地下带出入口方向 | 入口与出口的 `direction` 都等于物品流向；配对 = 同名同向、距离 1..`max_distance` 内最近的一个且类型相反 | `layout/validate.py` | 同上，并测最远配对距离 | 已核对（2.0.76）：`fgen verify` #3，入口和出口的 direction 都等于流向（东 = 4）；黄地下带最远配对偏移 = 5 = `max_distance`（即中间隔 4 格），与 `validate.py` 的 1..max_distance 一致 |

## 5. 蓝图字符串

| 条目 | 当前假设值 / 约定 | 所在文件 | 核对方法 | 把握 |
| --- | --- | --- | --- | --- |
| 字符串格式 | `"0"` + base64(zlib(JSON)) | `blueprint/codec.py` | fixtures 已能解码；游戏导入一个生成的字符串 | 已核对（2.0.76）：游戏 `import_stack` 接受导出器生成的字符串（返回 0），`export_stack` 产出的字符串 `decode` 正常 |
| 版本号打包 | `major<<48 \| minor<<32 \| patch<<16 \| build`，build 缺省 0（plan 只写了前三段；fixtures 里 2.0.28 的低 16 位是 1，故加了 build） | `blueprint/codec.py` | 游戏导出蓝图解码看 `version` | 已核对（2.0.76）：`fgen verify` #5，游戏导出的 `version` 解包为 2.0.76.0（build = 0），与 `pack_version` 一致 |
| 16 向 direction | 2.x 的 direction 值是 1.1 的两倍（N=0,E=4,S=8,W=12） | `geom/vec.py`, `blueprint/import_.py` | 维基 Blueprint string format 页已核对（"Direction appears to be double the previous values"） | 已核对 |
| N 向 direction 可省略 | 导出器**总是写出** direction（含 0）；fixtures 中电杆、组装机省略了 direction，说明游戏端接受缺省 | `blueprint/export.py` | 导入一个全写 direction=0 的蓝图确认无报错 | 已核对（2.0.76）：`fgen verify` #5，显式写 direction=0 与省略都能导入（返回 0）并完整建造；游戏自己导出时省略 N 向的 direction |
| icons 格式 | 导出 `{"signal": {"type": "item", "name": ...}, "index": 1}`；fixtures 中 signal 省略了 `type` | `blueprint/export.py` | 游戏导入确认两种都接受 | 已核对（2.0.76）：`fgen verify` #5，带 `type` 与不带 `type` 都接受；游戏自己导出时 signal 不写 `type` |
| `mirror` 字段 | 编解码原样保留；`layout.transform.mirror_*` **不**翻转实体的 `mirror` 标志（种子集里没有不对称实体） | `blueprint/*`, `layout/transform.py` | 阶段 5 放化工厂时核对游戏翻转蓝图时是否切换该标志 | 低 |
| 不可旋转实体的方向 | 变换会旋转所有实体的 direction（熔炉、箱子旋转后可能导出非 0 direction） | `layout/transform.py` | 导入旋转后的蓝图看游戏是否接受/忽略 | 已核对（2.0.76）：旋转后的冶炼列（熔炉、电杆写成 E/S/W）导入无报错；游戏读回熔炉、箱子、电杆、管道以及无流体配方的组装机 direction 一律为 0。比较规则放在 `geom.footprint.direction_matters` |
| 蓝图级字段 | 导入只取 `entities`；`wires`、`tiles`、`schedules` 等丢弃 | `blueprint/import_.py` | 设计选择；注意维基仍写 1.1 的 `neighbours`（铜线）字段，2.0 改为蓝图级 `wires`，维基页标注"需更新到 2.0" | — |
| 真实蓝图样本 | factorio.com、factorioprints.com、factorio.school、factoriobin.com 均被代理 403；改从 MIT 许可的 `redruin1/factorio-draftsman` 仓库取了 3 条 2.0 字符串（2.0.28 ×2、2.0.55 ×1），见 `tests/fixtures/SOURCES.txt`。**无法确认它们是游戏导出的，还是 draftsman 生成的** | `tests/fixtures/` | 从游戏里直接导出几条蓝图替换/补充 | 已补充（2.0.76）：另有 3 条由 headless 游戏自己 `create_blueprint` + `export_stack` 导出（`bp_2.0.76_game_*.txt`），`test_game_export_matches_generator` 核对游戏导出的冶炼列与生成器布局一致 |

## 6. 吞吐模型

| 条目 | 当前假设值 / 约定 | 所在文件 | 核对方法 | 把握 |
| --- | --- | --- | --- | --- |
| 爪子吞吐估算 | 每次搬运 = 转一整圈（去半圈、回半圈），`物品/秒 = 手持量 × 60 × rotation_speed`；忽略伸缩时间、带上拾取延迟与研究加成。普通爪 ≈0.84/s | `gen/throughput.py` | headless 箱到箱、带到炉各测 60 秒；结果写入 `characterization/smelting_row.jsonl` 的 `measured` | 箱到箱已实测（2.0.76，`fgen verify` #6）：普通 0.849/s（估 0.84）、长臂 1.198（1.2）、快速/集装 2.496（2.4）、烧煤 0.749（0.78），偏差 ≤4%。带到炉：冶炼列里爪子从未成为瓶颈（每炉需求 ≤0.65/s，远低于估计），所以这一估算在带取场景的精度仍未测到 |
| 机器产率 | `crafting_speed × 产物数 / energy_required`；不计启动、燃料短缺 | `gen/throughput.py` | 特征化实测 | 已核对（2.0.76）：18 组冶炼列实测稳态产量 = 炉数 × crafting_speed / energy_required（偏差 ≤2%，为 10 秒采样的整数量化） |
| 输出带容量 | 单侧冶炼列的输出只占远道，上限为单道容量（黄带 7.5/s）——这是本排法的性质，导致默认参数下 15/s 不可行 | `gen/smelting_row.py` | 实测一列 24 台石炉的输出 | 已核对（2.0.76）：24 台石炉单侧列输出只占远道，实测 7.5/s（= 黄带单道容量）；15/s 仍须换红带或双侧 |

## 7. 数据导出字段路径（`fields_used()`）

| 条目 | 当前假设值 / 约定 | 所在文件 | 核对方法 | 把握 |
| --- | --- | --- | --- | --- |
| 字段名与嵌套路径 | 见 `fgen.data.loader.fields_used()`；如 `energy_source.type`、`energy_source.fuel_categories`（缺省时读 `fuel_category`）、`fluid_box.pipe_connections`、抽油机 `output_fluid_box.pipe_connections` | `data/loader.py` | 对真实 dump 跑 `load_dump`，对每个字段统计"有值的原型数"，为 0 的就是路径错了 | 已核对（2.0.76）：`load_dump` 成功加载全部 53 个原型 |
| 向量/包围盒编码 | dump 中向量可能是 `[x, y]` 或 `{"x","y"}`，包围盒可能是 `[[..],[..]]` 或 `{"left_top","right_bottom"}`，两种都接受 | `data/loader.py` | 看真实 dump 原文 | 已核对（2.0.76）：dump 使用 `[x, y]` 与 `[[..],[..]]`；抽油机连接用 `positions` 列表 |
| dump 不含版本与常数 | `load_dump` 的版本号与引擎常数缺省取自种子文件 | `data/loader.py` | 调用时显式传 `version=` | — |

## 8. 仍未核对的条目（阶段 1 结束时）

| 条目 | 为什么还没核 | 建议做法 |
| --- | --- | --- |
| 每秒 tick 数（60） | 实测全部按 tick 计时，这个常数只用来把 tick 换成秒；带速、产率的实测与按 60 换算的预测一致，算间接证据 | 无需专门核对 |
| 带道数、配方默认耗时 | 常识/原型文档；dump 里种子配方都显式写了 `energy_required` | 无需专门核对 |
| 拉线距离（异种电杆、恰在边界） | 只测了同种小杆相距 7 格（< 7.5）能连；导出器只在 `wire_reaches` 为真时写 `wires`，游戏若拒绝过长的线会表现为 `power` 检查失败 | 在 verify 里加：小杆–中杆、恰好 7.5 格与 8 格各一例 |
| 供电区：多格实体部分落入覆盖区 | `fgen verify` #9 只用了 1×1 爪子 | 用 2×2 熔炉、3×3 组装机沿覆盖区边缘逐格平移 |
| ~~液体连接格式 / 液体相邻判定~~ | ~~阶段 1 没有液体单元~~ → 已核对（2.1.23），见 §13 | — |
| 爪子吞吐估算（带到炉/带到箱） | 冶炼列里爪子从不成为瓶颈；组装机→组装机已在阶段 4a 测过（§11），带→机器仍未单测 | 单爪从满带取到箱子测 60 秒，各爪种、带速各一组 |
| ~~`mirror` 字段~~ | → 已核对（2.1.23，化工厂），见 §13 | — |
| 组装机方向（流体配方） | 化工厂已核对（§13）；2 型/3 型组装机的流体配方仍未实测（种子里没有它们的流体配方） | 需要时同 §13 的外圈探针 |
| ~~采矿机（电钻）放置~~ | ~~平地测试场没有资源，蓝图里的电钻建不出来~~ → 已核对（2.1.23），见 §9 | — |


## 9. 采矿（阶段 2，2.1.23 实机）

核对脚本是阶段 2 开头的一次性 `/sc` 探测（结论落在 `src/fgen/geom/mining.py`、`src/fgen/sim/terrain.py` 的 docstring 里），之后由 headless 测试 `tests/test_sim_terrain.py`、`tests/test_sim_mining.py`、`tests/test_sim_real_map.py` 持续覆盖。

| 条目 | 结论 | 所在文件 | 核对方法 | 状态 |
| --- | --- | --- | --- | --- |
| 种子：`resource` 与大钻 | `resource` 原型读 `minable.mining_time`、`minable.result`（或 `results[]`）、`category`（缺省 `basic-solid`）、`infinite`、`minable.required_fluid`；矿 `mining_time` 1，铀矿 2 且要硫酸，原油 `basic-fluid`/`infinite`。钻机另读 `resource_categories`、`drops_full_belt_stacks`。大钻 5×5、`mining_speed` 2.5、半径 6.49、出料向量 (0,-2.85)、`resource_categories` 含 `hard-solid`。2.1 的电钻原型多了 `input_fluid_box`（采铀用），fgen 不读 | `data/loader.py`、`scripts/extract_seed.py`（`ADD` 表） | dump 重新生成种子 | 已核对（2.1.23 dump） |
| 出料落格 | 出料点 = 中心 + 旋转后的 `vector_to_place_result`，落在其所在格：N 向电钻在 (5.5,5.5) 的 `drop_position` 是 (5.5,3.65)，即足迹正前方一格、中间列；E/S/W 同理（旋转） | `geom/mining.py` | `drop_position` 读数 + 前方放带看物品 | 已核对 |
| 出料带道 | 落在**钻机一侧的近道**（出料点在带格里离钻机近的那半边，偏离中线 0.15 格）：N 向钻在东流带下方 → right（南）道；S 向钻在上方 → left（北）道；E 向钻在南流带西侧 → right（西）道。所以两侧钻机各占一道，带容量按道算 | `geom/mining.py` `drop_lane`、`gen/mining_patch.py` | 600 tick 后读 `get_transport_line(left/right).get_item_count()` | 已核对 |
| 钻机状态名 | `defines.entity_status`：`working`、`no_minable_resources`、`waiting_for_space_in_destination`（带满）、`no_power`、`low_power`；代码只用名字 | `sim/measure.py` | 遍历 `defines.entity_status` | 已核对 |
| 搜索区边界 | 资源格**中心**落在以钻机中心为心、半边长 `resource_searching_radius` 的正方形里才算：电钻 2.49 → 相对中心格偏移 -2..2（5×5）在内，偏移 3 不在（正/负方向、对角都测过）；大钻 6.49 → 偏移 6 在、7 不在（13×13）。正方形边（2.99）伸进偏移 2 那格 0.99 格，到不了偏移 3 那格——"半格"问题不存在 | `geom/mining.py` `search_range` | 单格矿放在不同偏移，看 `status` 与 `mining_target` | 已核对 |
| 运行时原型字段名 | `LuaEntityPrototype` 没有 `resource_searching_radius`（运行时叫 `mining_drill_radius`）；fgen 只在数据层读原型 dump 的名字 | — | `/sc` 读取报错 | 已核对 |
| tile 碰撞层格式 | `LuaTilePrototype.collision_mask` 是 `{layers = {名字 = true, ...}}`（不再是列表）。草/土只有 `ground_tile`；`water`/`deepwater` 有 `water_tile`、`item`、`player`、`resource`、`floor`、`doodad`；`out-of-map` 另有 `out_of_map`、`object` 等。电钻碰撞层 `is_lower_object, is_object, item, meltable, object, player, water_tile`；带 `floor, meltable, object, transport_belt, water_tile`；小杆 `is_lower_object, is_object, item, object, player, water_tile` | `sim/terrain.py` | `serpent.line(prototypes.tile[...].collision_mask)` | 已核对 |
| `find_tiles_filtered{collision_mask=列表}` | 匹配**含任一**层的格；"不可建" = 与参考实体（钻、带、杆）碰撞层的并集有交 | `sim/terrain.py` | 平地全可建、`set_tiles` 造的 water/deepwater 恰好被判为水且不可建；正常地图上 snapshot 的水 = `water`+`deepwater` 格数（1290），不可建格也正好是这些 | 已核对 |
| 同步生成区块 | 同一条 `/sc` 里 `request_to_generate_chunks` + `force_generate_chunk_requests()` 之后 `is_chunk_generated` 立即为真 | `sim/lua.py` `generate_chunks` | 调用前后读 `is_chunk_generated` | 已核对 |
| 画矿 | `create_entity{name='iron-ore', position={x+0.5,y+0.5}, amount=N}` 一格一个实体；`find_entities_filtered{type='resource'}` 读回位置与 `amount` 完全一致；同格再画需先销毁旧实体 | `sim/terrain.py` `paint` | `test_paint_and_read_back` | 已核对 |
| 钻机经蓝图放置 | 有矿时蓝图 ghost 能建出并 revive；足迹下无矿但搜索区内有矿的钻机也能放 | `sim/deployer.py` | 7 个画矿形状部署 | 已核对 |
| `mining_target` | 刚放下（还没跑 tick）时为 nil，开始采后才有值；实测里在探针中补记 | `sim/measure.py` | 读数 | 已核对 |
| 单钻产率 | 无科技时 = `mining_speed / mining_time`：电钻 0.5/s；画矿 7 形状共 271 台钻、20 条带，每条带 6×20 秒样本全部与契约相等（0% 偏差）。一道 15 台（=黄带单道 7.5/s）时实测 7.5/s，仅有 4/7560 个探针见到 `waiting_for_space_in_destination` | `geom/mining.py` `drill_rate` | `fgen sweep mining --measure` | 已核对 |
| 真实矿区边缘 | 正常地图起始区铁矿边缘格只有 2–90 矿，几秒就采空，钻机转 `no_minable_resources`；与相邻石矿重叠的钻机会混出石头。第一次端到端 5 条带偏差 -6%～-50%。生成器因此加了 `min_ore_amount_per_drill`（`low_ore`）与 `allow_mixed=False`（`mixed_resource`）；端到端把阈值抬到没有钻机会在实测窗口内采空（`first_dry_s_lower_bound`）后偏差 0% | `gen/mining_patch.py`、`sim/mining.py` | `fgen sweep mining --real-map` | 已核对 |
| 树与石头的实体类型 | 树 `tree`、石头 `simple-entity`；端到端前在矿区周围销毁（seed 20261024 清了 150 个），悬崖 `cliff` 保留为障碍 | `sim/mining.py` | 销毁计数 | 部分核对（只看了计数，没逐类核对类型名覆盖了所有障碍） |
| 已占格 | 非资源、非角色实体的 `bounding_box` 覆盖的格（钢箱 1 格、石炉 2×2 实测正确） | `sim/terrain.py` `occupied` | `test_occupied` | 已核对；树的碰撞盒很小，按 bounding_box 取整后只占 1 格（未逐棵核对） |
| 正常地图生成配置 | `config/ore-map-gen-settings.json`（测试场配置去掉 elevation 常数、各项 size 1、enemy-base size 0、peaceful）在 2.1.23 上可建图；seed 20261024 出生点 ±150 内有铁/铜/煤/石各一块，最近铁矿 352 格、29×29、(-66,35) 起，总量 156978 | `config/ore-map-gen-settings.json` | `tests/test_sim_real_map.py` | 已核对 |
| 大钻 `drops_full_belt_stacks` | 种子里有该字段。阶段 6a 实测大钻 + 极速带（`big-drill-medium`，63 台）：每道 9 台 × 2.5/s = 22.5/s，实测每条带 45/s，与按"单件"算的道容量一致（无堆叠科技时不影响道容量） | `gen/mining_sweep.py` | `fgen sweep mining --measure` | 已核对（只测了无科技、极速带） |
| 钻机出料到地下带 | 钻机的出料点落在地下带**入口或出口**格上时照常上带、道不变（阶段 6a：spike 12 台钻、落在 2 个入口 1 个出口上，6/s 全到；`lane-capacity` 每道 15 台满载两道都 7.5/s；8 个画矿用例 + 真实地图 0% 偏差）。不变量 `drill.output_blocked` 本来就把 `underground-belt` 算作合法输出 | `gen/mining_patch.py` | `fgen sweep mining --measure` | 已核对（2.1.23） |
| `lua.clear_area` | 改为默认保留 `resource` 实体（否则实测前的清场会把画的矿一起删掉）；冶炼列实测不受影响 | `sim/lua.py` | 全部 headless 测试 | — |

## 10. 连接路由与夹具（阶段 3a，2.1.23 实机）

一次性 `/sc` 探测之后由 headless 测试持续覆盖：`tests/test_sim_route.py`（电网、管道、侧向汇入地下带、悬崖旁可建性）、`tests/test_sim_clear.py`、`tests/test_sim_site.py`、`tests/test_sim_site_real.py`。

| 条目 | 结论 | 所在文件 | 核对方法 | 状态 |
| --- | --- | --- | --- | --- |
| infinity-pipe 过滤字段 | `LuaEntity.set_infinity_pipe_filter{name, percentage?, temperature?, mode?}`，`mode` 取 `at-least`（缺省）/`at-most`/`exactly`/`add`/`remove`；`get_infinity_pipe_filter()` 读回 `{name='water', percentage=1, temperature=15, mode='at-least'}`（温度缺省为该液体最低温）。种子新增 `infinity-pipe` 原型（四向连接，同管道） | `sim/harness.py`、`scripts/extract_seed.py` | 设过滤后读回；接管道 + 储液罐 120 tick 后罐满 25000 | 已核对 |
| 读液体量 | **2.1 没有 `LuaEntity.fluidbox`**（访问报 `LuaEntity doesn't contain key fluidbox`）；改用 `get_fluid(1)`（`{name, amount, temperature}` 或 nil）、`get_fluid_count(name?)`、`get_fluid_contents()`、`fluids_count`、`get_fluid_box_neighbours(i)`（连接到的实体列表） | `sim/site_measure.py` `tank_fluid` | 储液罐读数 | 已核对 |
| 地下管最远配对 | 偏移 10（= `max_underground_distance`，中间隔 9 格）能配对，偏移 11 不能；路由跳跃偏移取 2..`max_underground_distance` | `route/pipe.py` | 两端相对放置，`get_fluid_box_neighbours(1)` 计数 | 已核对 |
| 地下带跳跃上限 | 沿用 §4：最远配对偏移 = `max_distance`（黄带 5）。任务书 §3.4 写的 `n ≤ max_distance + 1` 与 §4 实测不符，按实测取 2..`max_distance` | `route/belt.py` | §4 | 已核对（2.0.76） |
| 侧向汇入到地下带入口/出口格 | 东向地下带入口或出口从北侧被带子侧向喂入，物品都只上 **left（近）道**，与普通带一致（900 tick 后下游带 left 有货、right 为 0）。路由器只往自己补的直带桩上汇入，从不选地下带格作汇入点，所以不需要禁止规则；吞吐未测 | `route/belt.py` | `test_side_load_onto_underground_ends_fills_near_lane` | 已核对（只看了道，没测速率） |
| 悬崖旁的可建性 | 斜向悬崖（如 `west-to-north`）的 `bounding_box` 带 `orientation`（0.125），`left_top/right_bottom` 是**未旋转**的框；阶段 2 按轴对齐取整会漏掉 3 格、多算 4 格。`RconTerrain.occupied` 改为取旋转后四角的外接框：6 种朝向的悬崖周围，小杆、中杆、带子、管道 `can_place_entity` 为假的格全部落在 `occupied` 里（保守：117 格中 57 格其实可放） | `sim/terrain.py` `AABB_FN` | `test_snapshot_marks_every_cliff_tile_poles_cannot_use` | 已核对；真实地图 seed 20261024 的矿区 ±45 格内没有悬崖，端到端没遇到 |
| 清障的实体类型与势力 | 树 `tree`、石头 `simple-entity`、地上物品 `item-entity`（名 `item-on-ground`）、尸体 `corpse`，势力都是 `neutral`；`clear_obstacles` 只删 neutral 的这四类。seed 20261024 最近铁矿 ±45 格：366 棵树、2 块石头、0 悬崖 | `sim/clear.py` | `test_clear_counts_match_snapshot`（计数 = 清前计数，清后快照 occupied = 剩余实体占格） | 已核对 |
| 脚本建的杆自动连线 | `create_entity` 建的夹具电杆会自动连到拉线范围内的杆，包括蓝图建出（并已写 `wires`）的杆；整站电网 id 唯一 | `sim/site_measure.py` | `networks()`：杆与用电实体各只有一个 `electric_network_id` | 已核对 |
| 物品统计口径 | `force.get_item_production_statistics(surface)`：`get_output_count` = 消耗（炉子吃矿、烧煤），`get_input_count` = 生产（钻机出矿、炉子出板）。infinity chest 出货与脚本清空汇箱都**不**计入（平地整站 iron-ore 生产 0、消耗 7.5/s）。燃料在开始燃烧时按整个计数，2 分钟窗口里石炉煤耗有 ±3% 的量化 | `sim/site_measure.py` | 平地整站读数 | 已核对 |
| 路由出的带与夹具 | 夹具 Unit + 路由器替代了阶段 1 的固定夹具；`test_sim_measure`（冶炼列）、`test_sim_mining`、`test_sim_real_map` 在新夹具下全部照旧通过 | `sim/harness.py` | 全部 headless 测试 | 已核对 |
| 真实地图整站预热 | 采矿供给恰等于冶炼需求（7.5/s）时，冶炼列 24 台炉的输入缓冲要很久才填满：40 s 预热后第一段只有 2/s，120 s 预热后 7.456/s（钻 7.5/s，差额是仍在进缓冲的矿）。平地用满带源时 60 s 足够 | `sim/site_measure.py` `REAL_MEASURE` | 实测样本 | 已核对 |

## 11. 直插链与组装机（阶段 4a，2.1.23 实机）

核对方法：阶段 4a 开头的一次性 spike（`create_entity` 手搭链，scratchpad 脚本，结论见 `docs/experiments/4a-cycle-solver.md` 迭代 1），之后由 `tests/test_sim_direct_chain.py` 与 `fgen sweep direct-chain --measure` 持续覆盖。

| 条目 | 结论 | 所在文件 | 核对方法 | 状态 |
| --- | --- | --- | --- | --- |
| 配方开局锁定 | 2.1.23 + 目标 mod 组合（含 space-age）下，`copper-cable`、`electronic-circuit` 开局 `enabled = false`：组装机能建、`recipe` 能设，但状态是 `recipe_not_researched`，永不开工。实测前 `force.recipes[name].enabled = true`（`lua.enable_recipes`，`RconCharacterizer.measure` 按单元里出现的配方自动解锁） | `sim/lua.py`、`sim/measure.py` | spike：解锁前 5 条链产出 0、状态全是 `recipe_not_researched`；解锁后正常 | 已核对 |
| 蓝图里组装机的 `recipe` | 蓝图实体的 `recipe` 字段经 `build_blueprint` + `revive` 后保留，组装机按它开工 | `blueprint/export.py`、`sim/deployer.py` | 16 个直插链单元实测全部达标 | 已核对 |
| 直插不需要隔格 | 两台 3×3 组装机之间只隔爪子那一格（取放向量 (0,-1)/(0,1.2) 本身决定：取自一侧相邻格、放进另一侧相邻格）即可机器到机器转运，不需要额外空格或箱子 | `solve/cycle.py`（槽位由取放向量算出） | spike + 全部直插链实测 | 已核对 |
| 组装机→组装机的爪子速率 | 爪子封顶时实测：快速爪 2.52/s（估计 2.4）、普通爪 0.85/s（估计 0.84），3 型铜线机（5/s）→ 绿板机（要 7.5/s）。组装机产出被取空的节奏**不**限制转运，`inserter_throughput_estimate` 对这种用法偏保守 | `gen/throughput.py` | spike：用 3 型让爪子成为瓶颈，绿板产率 × 3 = 铜线转运率 | 已核对（只测了快速、普通两种；长臂未单测） |
| 一个铜线机分给两台绿板机 | 中间的铜线机用两只爪子分别喂左右两台绿板机，产出按需分走（3:2 周期每台绿板机满速 1/s） | `solve/cycle.py`（最大流） | 3:2 周期实测 2/s、4/s | 已核对 |
| 混带取料 | 铁、铜各占一道的带上，爪子只取目标组装机配方需要的那种（铜线机只拿铜、绿板机只拿铁），两道都会取 | `solve/cycle.py`（混带骨架） | 全部单等级直插链实测达标 | 已核对（间接：按吞吐） |
| 近似配比的过剩 | 2:1 周期（铜线 4/s 供 3/s）里铜线机交替 `full_output` 停机，绿板产率不受影响；铜板只按实际用量消耗 | `solve/period.py` `flows` | R = 1 实测 1.0/s，探针 `full_output` 约 17% | 已核对 |
| 长臂爪跨带放货 | 长臂爪（pickup (0,-2)、insert (0,2.2)）从绿板机取货、跨过紧邻的铁带放到下一条输出带；9×12 周期实测 2/s、4/s 达标 | `solve/cycle.py`（`extra_inserters`） | `fgen sweep direct-chain --measure` 的 `fastlong-*` | 部分核对：吞吐已测；落在输出带哪一道（契约写 right = 远道）没有单独读道，夹具汇点两道都收 |
| 长臂爪从组装机取货的速率 | 估计 1.2/s（箱到箱已测 1.198，§6）；9×12 周期里每只长臂爪只运 1/s，没有逼到上限 | `gen/throughput.py` | 未单测组装机场景 | 待核：用 3 型铜线机→长臂爪→绿板机测封顶速率 |
| 中间产物走输入带的一条道（阶段 4b） | 齿轮机把齿轮直放到"铜 / 齿轮"混带的齿轮道，投放点在所有取货点上游；10 台红瓶机共用 1 台齿轮机，0.5/1/2 瓶/秒实测达标；过剩齿轮堵住道后齿轮机 `full_output` 停机 | `solve/cpsat.py`（`LANE`）、`gen/direct_chain.py` | `fgen sweep direct-chain --measure` 的 `red-r*` | 已核对（只测了黄带、快速爪；没测道上中间产物在链首被上游周期"抢走"的情形——投放在上游已排除它） |
| 侧装夹具的摆放 | 单道输入口的侧装喂料箱放在接入格旁边时，可能落到下一条输入带的另一侧、两条喂料线交叉；改为连不上时从接入格上游同一行进料 | `sim/harness.py` | 红瓶道版夹具 | 已核对 |
| 长链预热 | 直插链的稳态要等原料走完整条带、每台机器至少合成一两次：预热 = 60 s + 2 × 带上走完单元的时间 + 2 × 最慢合成；110 格长的红瓶链在 60 s 预热下只测到 1.35/2 | `gen/direct_chain_sweep.py` | 红瓶 sweep 前后对比 | 已核对 |

## 12. 运行时状态（阶段 4b，2.1.23 实机）

核对方法：阶段 4b 的 spike（`force.research_all_technologies()` 前后读 `LuaForce`，记录见 `docs/experiments/4b-cpsat-and-science.md`
迭代 B0），之后由 `tests/test_sim_runtime.py` 与四份 `fgen sweep ... --measure` 持续覆盖（每条实测记录带 `runtime`）。

| 条目 | 结论 | 所在文件 | 核对方法 | 状态 |
| --- | --- | --- | --- | --- |
| 全科技后的 force 加成 | 2.1.23 + 目标 mod 组合：254/277 科技研究完（无限科技停在当前等级）；`inserter_stack_size_bonus` 3、`bulk_inserter_capacity_bonus` 11、`belt_stack_size_bonus` 3、`mining_drill_productivity_bonus` 0.3 | `data/runtime.py`、`sim/runtime.py` | spike + `test_sim_runtime.py`（只断言 > 0，不写死数值） | 已核对 |
| 采矿产能进入产量 | 电钻每道产量 = 钻数 × 钻速 × (1 + 产能)，未满道的带实测与预测差 ≤ 1.5%（8 个画矿用例 + 真实地图） | `gen/mining_sweep.py` `predicted` | `fgen sweep mining --measure --real-map` | 已核对 |
| 大钻成叠放带 | `drops_full_belt_stacks` 的钻机按 `1 + belt_stack_size_bonus` 一叠放到带上：快带一道（22.5/s 件数上限）实测 29.2/s，不封顶 | `gen/mining_sweep.py` | big-drill-medium 用例 | 已核对（只测了 big-mining-drill + express 带） |
| 手持 4 的普通/快速/长臂爪 | 直插链、冶炼列在手持 4 下实测与研究前相同（机器封顶）；爪子估计按 `hand × tps × rotation_speed` 线性放大，未在爪子封顶的场景单测 | `gen/throughput.py` | 四份 characterization | 部分核对：没有用"爪子是瓶颈"的单元测手持 4 的实际速率 |
| 冶炼列测量统计量 | 10 s 样本只能分辨 1 件（5/s 时 2%），对比改用整窗口均值 `throughput_mean` | `sim/measure.py`、`gen/sweep.py` | 冶炼列重测：中位数 ±2%、均值 ≤ 0.7% | 已核对 |

## 13. 流体机器（阶段 5a，2.1.23 实机）

核对方法：阶段 5a 开头的一次性 spike（scratchpad 脚本，`create_entity` 手搭与蓝图导入两条路；过程与原始读数见
`docs/experiments/5a-fluids.md` 迭代 F0），之后由 `tests/test_geom.py`（口位置表）、`tests/test_validate.py`、
headless `tests/test_sim_fluid_chain.py` 与 `fgen sweep fluid --measure` 持续覆盖。

| 条目 | 结论 | 所在文件 | 核对方法 | 状态 |
| --- | --- | --- | --- | --- |
| 化工厂原型 | 2.1 dump 用 `fluid_boxes` 列表（每个盒有 `production_type`）：输入 (−1,−1)、(1,−1) 朝 N，输出 (−1,1)、(1,1) 朝 S；`use_mirroring: true`；2/3 型组装机另有 `fluid_boxes_off_when_no_fluid_recipe: true`。种子按 `ADD` 表补了化工厂、塑料与硫酸配方、硫与塑料棒物品、三种液体（`default_temperature`）和 `utility-constants` 的 `default_pipeline_extent`（种子常数 `pipeline_extent`） | `data/loader.py`、`scripts/extract_seed.py` | dump | 已核对 |
| 口位置 × 朝向 × 镜像 | 连接点先镜像（x → −x，E ↔ W）再随朝向顺时针旋转；无配方时 4 个盒各自独立，镜像交换 1↔2、3↔4；8 种姿态的外圈格逐一核对（表在 `tests/test_geom.py` `OBSERVED_NO_RECIPE`） | `geom/fluid.py` `machine_ports` | 外圈每格放管子读 `get_fluid_box_neighbours(1)`（返回 `{entity, index}`），24 种组合 × 脚本建/蓝图导入 | 已核对 |
| 配方与盒子的对应 | 配方的液体原料按顺序进输入盒、液体产物进输出盒；**同类只有一种液体时该类全部盒子都装它**（塑料：两个输入角都是石油气，`fluids_count = 1`；硫酸：两个输入角都是水、两个输出角都是硫酸）；该类没有液体时盒子闲置、**不连接**（塑料的输出角放管子，`get_fluid_box_neighbours` 为空）。双液体原料（`heavy-oil-cracking`，只作核对）：1 号盒（水）在 (−1,−1)、2 号盒（重油）在 (1,−1)，镜像对调。其他数量组合未见过，`box_fluids` 遇到就报错 | `geom/fluid.py` `box_fluids` | 同上，另读 `get_fluid_filter(i)` | 已核对（塑料、硫酸、裂化三种配方） |
| `mirror` 字段 | 蓝图实体 `"mirror": true` 导入后 `LuaEntity.mirroring == true`，`create_blueprint` 原样导出（未镜像的不写该键）；`create_entity{mirror=true}` 也认。塑料与硫酸的口几何对镜像不变 | `solve/period.py` `assemble`（写进 `extra`） | 读 `mirroring`、重新导出 | 已核对 |
| 输入口互通 | 输入连接 `flow_direction = input`：两个输入角**不**互通（一角进气，另一角接的管子是另一段、下游储罐始终空）；机器的盒子不属于任何段（`get_fluid_segment_id` 报错） | — | 段 id + 储罐读数 | 已核对 |
| 段内流量与管长 | 段是一个整体：infinity-pipe 源瞬间灌满同段的全部管子和储罐；泵（1200/s）往段里打，L = 1、10、100、300 根管后的储罐进量完全相同（20/tick）。**段外包框边长 > 320（`default_pipeline_extent`）时一点都不流**（L = 319/321/400，框宽 321.8/323.8/402.8；L = 300 框宽 302.8 正常）。所以速率不带距离项，只有段长上限；契约的液体口带 `segment_extent`，路由器检查连上之后 < `pipeline_extent` | `route/pipe.py`、`gen/direct_chain.py` | 泵 + 储罐，`get_fluid_segment_fluid`、`get_fluid_segment_extent_bounding_box` | 已核对（阈值只夹在 302.8 与 321.8 之间） |
| 地下管、储罐与段 | 管–地下管对–管是同一段；储罐属于段（段容量 = 管 100 × n + 25000）；地下管偏移 1（背对背紧挨）也配对；同轴同向的第三个地下管夹在中间时最近的配对、外侧落单；化工厂可以压在地下管跨越段上 | `layout/validate.py` `fluid.underground_unpaired`、`solve/cpsat_fluid.py` | 段 id、`get_fluid_box_neighbours` | 已核对 |
| 不同液体相邻 | `create_entity` 照放，两段并成一段（2.1 只在 GUI 给混液警告）——不变量 `fluid.unintended_adjacency` 必须由 fgen 自己守 | `layout/validate.py` | 段 id | 已核对 |
| infinity-pipe 作为汇 | `{name, percentage = 0, mode = 'exactly'}` 单独接在机器输出段上会把段清空、机器一直工作；与源在同一段时源赢。读不到吞了多少，**不作计量汇** | `sim/harness.py` | 状态 + 合成数 | 已核对 |
| 储罐读量 | `get_fluid(1)` 只给储罐那一份（按容量摊分）；整段用 `get_fluid_segment_fluid(1)`；计量汇每 tick 读整段、累加、`clear_fluid_segment_fluid(1)`：一台硫酸厂 10 次合成累计 499.9；`force.get_fluid_production_statistics(surface).get_input_count('sulfuric-acid')` 同为 500 | `sim/measure.py` | 累计 vs 合成数 vs 统计 | 已核对 |
| 全科技后的配方产能 | `research_all_technologies()` 后 `force.recipes['plastic-bar'].productivity_bonus = 0.1`（space-age 的塑料产能科技）：一台化工厂实测 2.2 棒/秒。`RuntimeState.recipe_productivity` 记录所有非 0 的配方产能，`direct_chain.predict` 与 `throughput.predict`（冶炼列）都经 `throughput.machine_rate` / `productivity_factor` 按它算（产物按系数加，每次合成的原料与燃料不变）；生成器仍按无研究设计 | `data/runtime.py`、`sim/lua.py` | 实测 vs 预测 | 已核对 |
| 化工厂的状态名 | 缺液体时 `fluid_ingredient_shortage`（计入 `machine_input_starved`） | `sim/measure.py` | `defines.entity_status` | 部分核对（名字存在；本轮实测里没出现过） |

## 14. 组件调色板与成本（阶段 4c，2.1.23 实机）

| 项 | 内容 | 用在 | 核对方式 | 状态 |
| --- | --- | --- | --- | --- |
| 实体成本 | `fgen.data.cost`：配方递归到"种子里没有配方产出"的原料，每单位记 1（约定，不是游戏数字；液体同样每单位 1，所以快/蓝带的润滑油按 20/40 单位计）。只用来比较实体，不对游戏作任何断言 | `solve/preset.py` `cheap` | 测试从种子配方重算 | 约定（无需核对） |
| 带行里的地下带对 | 带行可以是"平带…进口、空格、出口…平带"，空格里放爪子或 2×2 的变电站，物料穿过：99 的周期（快速 + 长臂爪、蓝带 + 蓝地下带、变电站压在带行上）实测 2/s = 目标 | `solve/period.py` `_check_row`、`solve/cpsat.py` `_belt_palette` | `fgen sweep palette --measure` | 已核对 |
| 地下带端的取放 | 求解器只让爪子在**平带格**上取放（保守：游戏里爪子也能从地下带端取放，但半格的道归属没核对过） | `solve/cpsat.py` | — | 约定（保守，未核对放宽） |
| 变电站、混带等级 | 一个周期里不同带行可以是不同等级（行内同级）；变电站供电 + 拉线跨周期（18）在 sweep 的 17 个单元里全部正常 | `solve/cpsat.py` `_poles` | 同上 | 已核对 |
| 集装爪无研究时的手持 | 种子里集装爪的取放格与快速爪相同、`rotation_speed` 相同、`bulk = true`，无研究时手持 = 引擎基础手持（与快速爪相同），所以被快速爪支配、调色板里自动去掉；有研究时 `bulk_inserter_capacity_bonus` 不同（§12），生成器按无研究设计 | `solve/cpsat.py` `undominated` | dump 字段 | 已核对（dump）；基础手持见 §12 |

## 15. 油链（阶段 10B，2.1.23 实机）

一次性 `/sc` 探针（`docs/experiments/10-oil.md` §0、§2）与 `fgen compare config/variants/plastic-site.json --measure 1` 的真实地图实测。

| 项 | 内容 | 用在 | 核对方式 | 状态 |
| --- | --- | --- | --- | --- |
| 炼油厂口 × 配方 | 5 个盒（输入 (−1,2)、(1,2) 朝 S；输出 (−2,−2)、(0,−2)、(2,−2) 朝 N），先镜像后旋转。配方的 `fluidbox_index`（按同类盒计数，1 起）指定盒：基础炼油原油进 2 号输入盒、石油气出 3 号输出盒，其余 3 个盒不存在（`fluids_count = 2`，外圈管子不连）；高级炼油没有 `fluidbox_index`，按顺序（水、原油；重、轻、气） | `geom/fluid.py` `box_fluids`、`tests/test_oil.py` `OBSERVED_BASIC` | 外圈每格放管子，读 `get_fluid_box_neighbours(i)` 与 `get_fluid_box_filter(i)`，3 配方 × 4 向 × 镜像 | 已核对 |
| 抽油机口 | 一个输出口：N 向 (1,−1) 朝 N，其余方向是它的旋转（dump 的 `positions[0]` + 旋转） | `geom/fluid.py`、`gen/oil_field.py` | 同上，4 向 | 已核对 |
| 抽油机产率 | 每秒 = `mining_speed / mining_time × results.amount × max(amount, minimum) / normal`：781204 的井预测 26.04/s，空转实测 25.99/s（−0.2%，7200 tick 窗口，force 液体统计 `get_input_count`）；全科技后（`mining_drill_productivity_bonus = 0.3`）实测 33.72/s，预测 26.04 × 1.3 = 33.85（−0.4%）——**抽油机吃采矿产能** | `gen/oil_field.py` `well_rate`、`predict` | 抽油机 → 管 → infinity-pipe 汇（`exactly 0`），7200 tick | 已核对 |
| 井的衰减 | 每次采矿循环（`mining_speed / mining_time` 次/秒）`amount −= infinite_depletion_amount`（10）：实测 9.99/s（有无科技相同，产能不加衰减） | `gen/oil_field.py` `amount_after` | 同上，读 `amount` | 已核对 |
| 油田聚类 | 原油井一格一个资源实体、彼此隔 3–8 格；按 dump 的 `resource_patch_search_radius`（12）聚类（Chebyshev 距离）。引擎是不是严格按这个半径定"一块"没有核对，fgen 只拿它做候选分组 | `terrain/model.py` `clusters`、`site/decide.py` `patch_rule` | — | 约定（未核对引擎语义） |
| 液体统计 | `force.get_fluid_production_statistics(surface)`：`get_input_count` = 产出、`get_output_count` = 消耗（同物品统计）；站点实测原油 20.03 产 / 20.0 耗，石油气 9.0 / 9.0 | `sim/site_measure.py` `run` | 站点实测与合成数一致 | 已核对 |
| 化工厂塑料 | 塑料站实测 0.989/s（预测 0.99 = 9 气/s ÷ 10 × 1.1 产能） | `gen/site_sweep.py` `_share` | 站点实测 | 已核对 |
| 液体链路的缓冲 | `fill_time` 按管子与机器盒的 `volume`（dump）算；管 100、地下管 100、抽油机输出盒 1000、炼油厂输入盒 1000、化工厂输入盒 1000；没核对"段满"与"机器满载"的时刻 | `gen/site_sweep.py` `fluid_buffer` | — | 部分核对（实测窗口里上游已稳态） |

## 16. 蒸汽电厂与站点功率（阶段 10C，2.1.23）

| 项 | 内容 | 用在 | 核对方式 | 状态 |
| --- | --- | --- | --- | --- |
| 锅炉产汽 | 每台锅炉每秒产 `energy_consumption / ((target_temperature − 水默认温度) × 蒸汽 heat_capacity)` 蒸汽、吃同量水（2.1.23 种子：60/s）；用蒸汽的 `heat_capacity`（不是水的）是凭记忆的游戏规则 | `gen/power.py` `numbers` | 实测：电网输出 / 锅炉煤耗 | 部分核对（单厂探针：1.5 MW 负载下两台锅炉 40 s 烧 14 块煤 ≈ 1.4 MW，与 4 MJ/块一致）|
| 蒸汽机功率 | `fluid_usage_per_tick × tps × (min(锅炉目标温度, maximum_temperature) − 蒸汽默认温度) × heat_capacity × effectivity`（900 kW） | 同上 | 单厂探针：每台 `energy_generated_last_tick` 6253 J（负载 1.5 MW + 爪子，4 台平分），不是满载 | 部分核对 |
| 海水泵 | 朝向 = 指向水的方向；`tile_buildability_rules` 里要 `water_tile` 的区域（随朝向旋转）覆盖到的格全是水（保守：部分覆盖也算），本格是陆地；`create_entity` 与默认 `can_place_entity` 都不查这条规则，朝错方向照样建得出来但不抽水（`build_check_type=manual` 才查）；不用电（`void`） | `gen/power.py` `water_tiles`、`anchor` | 探针（10-power §0）：47 格 × 4 朝向 | 已核对（规则形状）；保守包含部分覆盖格未放宽 |
| 电网统计 | 杆的 `electric_network_statistics`：`output_counts` = 发电者（按实体名，焦耳累计），`input_counts` = 用电者；`electric-energy-interface` 没有这个属性（只有杆有） | `sim/site_measure.py` `SETUP` | 单厂探针 | 已核对 |
| 爪子峰值功率 | `tps × (rotation_speed × energy_per_rotation + extension_speed × energy_per_movement) + drain`（连续摆动的上限；推导与游戏提示 13.2 kW 的量级一致，2.1.23 种子算出 15.1 kW） | `gen/power.py` `peak_power_w` | 站点实测负载 vs 预测 | 未核对（模型，偏上限）|
| 制作机 drain | 游戏对组装机默认 `energy_usage / 30` 的待机耗电不在种子里，峰值模型不计，由 `headroom`（0.1，偏好）盖住 | 同上 | — | 未建模 |
| 黑启动 | 冷电厂起不来（钻与爪要电）：部署后每台锅炉放一组燃料（`stack_size`），之后不补 | `sim/site_measure.py` `startup` | 站点实测 | 见 10-power |

## 17. 多产品站点（阶段 10D，2.1.23）

| 项 | 内容 | 用在 | 核对方式 | 状态 |
| --- | --- | --- | --- | --- |
| 海水泵抽什么 | 抽的是地块的 `fluid`：种子 `tile` 原型里 `collision_mask` 有 `water_tile` 的六种地块（dump 读出）都是 `water`；`pumping_speed × tps` = 1200/s 不随地块变（凭记忆：2.0 起海水泵按地块的 `fluid` 出液，`fluid_box.filter` 为空） | `gen/water.py` `pumped_fluid` | 站点实测：硫链的水口有水、水泵出口的力统计 | 未核对 |
| 液体统计含电厂 | 力的液体生产 / 消耗统计（`get_fluid_production_statistics`）把海水泵的出水算生产、锅炉的吃水算消耗；站点判定里水的一组加上电厂按预测负载推出的水 | `gen/site_sweep.py` `plant_fluids`、`judge` | 蓝瓶站实测（10-multi）：水的消耗 28.05/s = 硫链 3.83 + 电厂 24.22（实测负载 7.265 MW → 汽 242.2/s → 水 **1/10**），生产 28.03 | 已核对（含下一行的 1:10） |
| 锅炉的水汽比 | 锅炉按热容 × 量守恒换汽：1 水（`heat_capacity` 2 kJ）→ 10 汽（0.2 kJ）；`power.numbers` 的 `water_per_steam` = 两者热容之比（从种子）。10C 写的"吃同量水"不对（只影响泵够几台锅炉的保守检查：一台泵实际够 200 台，代码仍按 20 台拒绝） | `gen/power.py` `numbers`、`water_per_s` | 同上：0.1 × 242.2 = 24.22，与实测差在 0.01/s 内 | 已核对（2.1.23） |
| 并网分流 | 一个液体口经一张管网供几个消费者：段内流量够时各取所需（5a：段内流量与管长无关），不按份额分 | `route/pipe.py` `merge`、`site_sweep.flows` | 站点实测：石油气两个消费者的消耗 vs 预测 | 未核对 |

## 18. 持久世界与核对器（阶段 11 第 0 项，2.1.23）

| 项 | 内容 | 用在 | 核对方式 | 状态 |
| --- | --- | --- | --- | --- |
| `/server-save` | 不带名字时把**加载中的存档**写回原路径（日志 `Saving game as …/world/alpha/save.zip`），快照 = 存一次 + 复制 | `world/run.py` `snapshot` | 真机：快照文件生成、mtime 变 | 已核对 |
| 无人在线的自动存档 | `autosave_interval` 10 分钟、`auto_pause: false`：没有玩家时服务器照常自动存档（启动后 600.8 s 日志 `Saving to _autosave1 (non-blocking)`，写在 `save.zip` 旁边：`world/<name>/_autosave1.zip`，已 gitignore）；快照不依赖它 | `config/world-server-settings.json` | 真机：世界 alpha 无人在线 10 分钟 | 已核对 |
| 玩家力过滤 | `find_entities_filtered{force="player", type=…}` 不含树、岩石、矿、鱼（新世界 6164 棵树一棵没进"记录以外"） | `sim/lua.py` `read_entities(force=)` | 真机 `status` | 已核对 |
| 研究探针 | `F.technologies` 的 `researched` 计数、`F.current_research.name`、`F.research_progress`（0–1） | `world/probe.py` `overview` | 新世界只见 0 / 277、无研究；有研究后看进度 | 部分核对（计数） |
| 物品统计 | `F.get_item_production_statistics(S)` 的 `input_counts` = 产出、`output_counts` = 消耗（与 §15 液体统计同约定） | `world/probe.py` `overview` | 有站后与 `site_measure` 的口径对 | 未核对（物品） |
| 短电状态 | `entity.status == defines.entity_status.low_power / no_power` 按名计数 | `world/probe.py` `electric` | 有电厂后 | 未核对 |
| LAN 可见 | `visibility.lan: true`、无口令、`require_user_verification: false`；客户端能否在局域网列表里看到并连上（需 ufw 放行 udp/34197） | `config/world-server-settings.json` | holo 从 PC 连 | 已核对（2026-11-08 holo 连上 alpha，放了一台燃烧钻机；核对器把它报成记录以外） |
| RCON 与 `allow_commands` | RCON 的 `/sc` 不受 `allow_commands` 约束（测试服务器设置下一直可用）；世界设置写 `"true"` 只为将来玩家侧 | 同上 | — | 约定 |

## 19. 研究室与研究队列（阶段 11 第 1 项，2.1.23）

| 项 | 内容 | 用在 | 核对方式 | 状态 |
| --- | --- | --- | --- | --- |
| 研究室吃瓶速率 | 一台研究室每秒吃 `amount × researching_speed / unit_time_s` 个瓶（`amount` = 科技每单位的瓶数，`unit_time_s` = `research_unit_energy` ticks ÷ tick 率）；研究室组按最饿的科技（最短单位时间、最大瓶数）配台数 `ceil(rate / per_lab)`。凭记忆写下，没考虑研究速度加成（世界起步为 0） | `gen/lab_bank.py` `per_lab_rate`、`world/god.py` `lab_params` | 世界 alpha 快照的一次性实例（2026-11-09）：把 `physical-projectile-damage-1`（30 s 单位、1 瓶）置回未研究并入队，3 台研究室全 `working`，300 s 窗吃 30 瓶，公式算 30.0（比 0.9995）；研究进度 0.300 × 100 单位 = 30，1 瓶 1 单位。`laboratory_speed_modifier` 为 0 | 已核对（无加成；有加成时的乘法仍按推断） |
| `research_unit_energy` 的单位 | `LuaTechnology.research_unit_energy` 以 **tick** 计（automation 600 = 10 s，与 wiki 的 10 s 一致） | `world/god.py` `pack_technologies` | 真机读数 | 已核对（读数一致） |
| 只吃红瓶的科技 | 2.1.23 + 目标 mod 组合下 15 项（automation、electric-mining-drill、fast-inserter、gun-turret、heavy-armor、lamp、logistic-science-pack、logistics、military、physical-projectile-damage-1、radar、repair-pack、steel-processing、stone-wall、weapon-shooting-speed-1）；筛法：`enabled`、未研究、`research_unit_count > 0`、配料恰为一种且是红瓶 | 同上 | 真机读数 | 已核对 |
| 触发科技 | `automation-science-pack` 科技没有配料，由 `prototype.research_trigger`（`craft-item` lab ×1：**手工或机器制造一台研究室**）授予；蓝图复活不算制造，所以世界里由神力 `tech.researched = true` 授予并记账（`--trigger`）。触发科技用 `prototype.research_trigger ~= nil` 判，不能用 `research_unit_count == 0`（它是 1） | `world/god.py` `outside_prerequisites`、`grant_technologies` | 真机读数 + 测试 `test_research_queue_on_the_force` | 已核对 |
| 研究队列容量 | `F.add_research` 在队列满时返回 false；平地测试服务器上 15 项只进了 7 项，其余被拒——`research` 动作幂等，之后再跑把剩下的补进去 | `world/god.py` `queue_research`、`research` | 同上测试 | 已核对（容量 7） |
| 研究室状态名 | `defines.entity_status` 里研究室相关的名字（`working`、`no_research_in_progress`、`missing_science_packs`、`no_power`、`low_power`）凭记忆，探针按游戏给的名字计数 | `world/probe.py` `labs` | 世界里站起来后 `status` 的 `labs:` 一行 | 部分核对：世界 alpha 读到 `missing_science_packs`、`working`、`no_research_in_progress`（队列空了，tick 488318）三个名字，`no_power`、`low_power` 未见 |
| 解锁配方 | `F.recipes[r].enabled = true` 对部署布局里用到的配方（§11）；世界里只记真正从未解锁变为解锁的那些 | `world/god.py` `deploy_station` | 账本 `deploy.recipes` 行 | 约定 |


## 20. 游戏读回的方向（阶段 11 第 1 项，2.1.23）

| 项 | 内容 | 用在 | 核对方式 | 状态 |
| --- | --- | --- | --- | --- |
| 双向实体 | 蒸汽机（`generator`）放 S 读回 N：游戏只保留半圈内的方向。比较规则 `geom.footprint.canonical_direction` 对 `TWO_WAY_TYPES` 取 `direction mod 8` | `geom/footprint.py`、`layout/compare.py`、`world/reconcile.py` | 世界 alpha tick 242245：4 台蒸汽机记录 direction 8、读回 0，其余全同 | 已核对（蒸汽机）；E/W 是否同样合并为一类按对称性推断，未读过 |
| 还有哪些双向实体 | 只登记了 `generator`；铁轨、管道等别的双向类型没进这个表（管道在无向表里） | 同上 | 碰到时按世界 `status` 的"changed (direction)"补 | 低 |
| 分流器优先级读回 | `LuaEntity.splitter_output_priority` / `splitter_input_priority` 读回 `left`/`right`/`none`；比较键把 `none` 当缺省（蓝图里也省略） | `sim/lua.py` `READ_ENTITY_FN`、`sim/deployer.py`、`layout/compare.py` | 世界 alpha：holo 手改为平衡后读回 `none`，神力改回后读回 `left` | 已核对 |
| 科技包不是 item | 种子的 `items` 表里没有科技包（原型类型是 `tool`），"配方是否动流体"必须查 `fluids` 表（`gd.is_fluid`），不能用"不在 items 里" | `geom/footprint.py` `direction_matters` | 世界 alpha：5 台红瓶组装机记录 S、读回 N，之前被报成 changed | 已核对 |

## 21. 实体设置（配置好的原型，阶段 11，2.1.23）

一张表 `layout/settings.py`：每种实体类型有哪些设置（蓝图字段名）、缺省值、游戏读回表达式、直放时的设置语句。读取函数、比较键、核对器句子、直放代码都由它生成。核对方式统一为 `tests/test_sim_deployer.py::test_configured_prototypes_roundtrip`：蓝图建造与 `create_entity` 直放各一次，读回后按全部设置比较相等。

| 类型 | 字段 | 读回 | 状态 |
| --- | --- | --- | --- |
| assembling-machine | `recipe` | `get_recipe().name` | 已核对 |
| underground-belt | `type`（缺省 input） | `belt_to_ground_type` | 已核对 |
| loader / loader-1x1 | `type`（缺省 input） | `loader_type` | 未核对（表里有，没放过 loader） |
| splitter | `output_priority` / `input_priority`（缺省 none） | `splitter_output_priority` / `splitter_input_priority` | 已核对（含世界 alpha 的手改读回） |
| splitter | `filter`（蓝图里写裸名字或 `{name=…}`，比较只看名字） | `splitter_filter.name` | 已核对（裸名字 `iron-ore` 建造后读回 `{name=iron-ore}`） |
| inserter | `use_filters`（缺省 false）、`filter_mode`（缺省 whitelist）、`filters`（`[{index, name}]`，比较按 (index, name)） | `use_filters`、`inserter_filter_mode`、`get_filter(i).name` | 已核对（白名单 1 项、黑名单 2 项） |
| inserter | `override_stack_size` | `inserter_stack_size_override`（0 = 无） | 已核对（1） |
| container / logistic-container | `bar`（可用格数） | `get_inventory(chest).get_bar() - 1`，无限制时 `get_bar() == #inv + 1` | 已核对（铁箱 bar=4） |
| 2.0 字段的 quality / comparator | 蓝图里 `filters[].quality`、`filter.quality` 等不比较也不写 | — | 约定：只按名字 |

## 22. 随时间的探针用到的读法（阶段 11 第 2 项设计，2.1.23）

2026-11-09 在 alpha 快照（`snapshots/20261108T161221Z.zip`，tick 571832）的一次性实例上读过一遍；设计见 plan-phase11 §9。

| 读法 | 看到的 | 状态 |
| --- | --- | --- |
| `LuaFlowStatistics.get_flow_count{name, category="input"/"output", precision_index=defines.flow_precision_index.X, count=true}`（物品统计） | 五个窗都返回：five_seconds、one_minute、ten_minutes 为 0（链停摆），one_hour 632.7（非整数：分桶和），ten_hours 2418 = `get_input_count` 全程累计（存档才 2.6 h） | 已核对窗存在与量纲（物品数/窗）；窗值怎样分桶、相位怎样对齐未核对，设计里默认窗 10 分钟并给"自上次 status 以来"的差分作对照 |
| `electric_network_statistics.output_counts` / `input_counts` | 累计焦耳，按实体名（steam-engine 2.50 GJ；lab、assembling-machine-1、electric-mining-drill …） | 已核对量纲（与阶段 10C 一致） |
| `electric_network_statistics.get_flow_count{...}` | 三个窗都返回 made=4、used(assembling-machine-1)=6，对不上量纲 | **不用**；电力速率用累计值两次样本差分 |
| `transport_belt.get_transport_line(i)`：`#line` 与 `get_contents()` | 顶住的煤带每线 4 个（= 种子 `belt_items_per_tile` 8 / `belt_lanes` 2），`get_contents()` 返回 `[{name, quality, count}]` | 已核对；"每线满额"用种子常数算，不写死 |
| `surface.is_chunk_generated({x, y})`、`surface.get_chunks()` | (0,0) true、(40,40) false；共 2408 块 | 已核对 |
| `mining_drill.mining_target`（资源实体，带 `amount`）、`mining_progress`、`status` | burner 与电钻都读到目标与进度；`status` 是数字，要用 `defines.entity_status` 反查名字 | 已核对读法，未用到 |
| `pipe.fluidbox` | 对 `find_entities_filtered{type="pipe"}` 找到的第一个实体报 "LuaEntity doesn't contain key fluidbox" | **未解决**；流体口的填充率读法在实现时再查（可能要 `get_fluid_contents()`，或那条管在存档里是别的状态） |
| `prototypes.item[name].type` | 科技包在运行时读回 `"item"`（数据阶段的 `tool` 不暴露）；`research` 查询改用研究室原型的 `lab_inputs` 认瓶子 | 已核对（2.1.23，13 种瓶都读回 item） |
| 箱子的存量（`stock` 查询）：`find_entities_filtered{type="container"}`、`get_inventory(defines.inventory.chest)` 的 `get_contents()`、`#inv`、`count_empty_stacks()`、`supports_bar()` / `get_bar()` | 一次性实例（2026-11-11，全新地图上部署的红瓶站）：铁箱 2 个读回 64 格（`get_bar() - 1` = 32/箱）；4 箱里 155 块铁板占 3 格；空箱 `items` 为空表 | 已核对读法；限格（`bar`）时的可用格数没有用限过格的箱子核对 |
| `underground-belt` 的传送线 | `get_max_transport_line_index()` = 4；地下那两条在顶住时各读到 20 个（一格线 4 个） | 已核对；`belts` 查询的"满线"按 ≥ `lane_full` 计 |
| `prototypes.get_entity_filtered{{filter="type", type="lab"}}`、`lab_inputs` | 起手查询 `research` 用它列瓶子 | 已核对（headless 用例 `test_starter_queries_answer`：平地服务器上读到 automation-science-pack） |

## 23. 回合之间暂停（阶段 13 §2.4，2.1.23）

2026-11-09 在一次性平地实例上（`HeadlessServer(workdir=…)`，`config/test-server-settings.json`，与世界设置同为 `auto_pause: false`）逐项读过；回归在 `tests/test_sim_world.py::test_pause_stops_the_clock_and_the_world_still_answers` 与 `tests/test_sim_world_save.py::test_a_paused_save_reopens_paused_and_an_instance_runs`。

| 项 | 内容 | 用在 | 核对方式 | 状态 |
| --- | --- | --- | --- | --- |
| 真停 tick | `game.tick_paused = true` 后 `game.tick` 不再增长：隔 2 s 读两次都是 125（未暂停时 2 s 走 121 tick）；复位后 2 s 又走 121 | `world/run.py` `pause` / `resume` | RCON 读两次 | 已核对 |
| RCON 仍应答 | 暂停中 `/sc` 读写与普通命令（`/time`）都照常返回 | `world/run.py`、`world/probe.py` `overview` | 同上 | 已核对 |
| `/server-save` 仍写盘 | 暂停中 `/server-save` 回 "Saving the map"，0.2 s 内存档 mtime 变；写完 tick 不动、仍暂停 → 快照照拍，不必先复位 | `world/run.py` `snapshot` | 同上 | 已核对 |
| 暂停随存档保存 | 暂停中存的档（`/server-save` 或 `/quit`）重开后仍暂停、tick 不走：停起世界后仍是暂停；从快照开的一次性实例也会暂停着起来，所以 `run.instance` 起好后把 `tick_paused` 复位（只动实例） | `world/run.py` `instance`、`start` | 暂停存档 → `HeadlessServer(save=…)` 与 `resume=True` 各开一次 | 已核对 |
| `game.speed` 与暂停 | 两者独立：暂停中设 `game.speed = 8` 照样保存读回 8，但 tick 仍不动；复位后按当时的 speed 走。`wait` 先复位再提速，结束先回 1 再暂停 | `world/request.py` `exec_wait` | 同上 | 已核对 |
| `ticks_to_run` | 暂停前后都读回 0（单步运行不在用） | — | 同上 | 已核对（读数） |
| 暂停中建站 | 神力部署全是脚本放置（蓝图建造 + 复活、`create_entity`、塞燃料），不等 tick：暂停中 `RconDeployer.place_layout` 5 个实体全放上、tick 不变 | `world/god.py` `deploy_station` | 测试用例（小布局）；整站部署暂停中未跑过 | 部分核对（小布局） |
| 重复置位 | 已暂停再置 `true` 无副作用；`run.pause` / `resume` 状态未变时不写账 | `world/run.py` | 同上 | 已核对 |
| 玩家连入时 | 客户端连入暂停中的无头服务器：看到的是冻结画面还是被拒、`connected_players` 是否照常列出 | `request.pause_if_alone`、`exec_wait` | holo 连一次 | 未核对 |

## 24. 研究室爪子串联（阶段 13 §2.2，2.1.23）

2026-11-09 在一次性平地实例上（`HeadlessServer()`，脚本 `scripts/verify_lab_chain.py`，墙钟约 16 s）读过。每种排法各用一个 force（研究按 force 算），同一局里并排跑；研究室 3×3 横排、相邻两台之间一只爪子（从前一台取、放进后一台），链首由箱子经爪子上料（红从西、绿从南）；基线是同样 N 台、每台各一只爪子从自己的箱子上料。供电 `electric-energy-interface` + `small-electric-pole`。科技由脚本从游戏挑单位时间最短的：只吃红瓶的 `logistic-science-pack`（`research_unit_energy` 300 tick = 5 s，1 红/单位，一台研究室 0.2 瓶/s），红绿的 `chemical-science-pack`（600 tick，各 1，一台各 0.1 瓶/s）；研完当 tick 置回未研究再入队（每次完成有 1 tick 的 `no_research_in_progress`）。预热 3600 tick 后计 36000 tick 的窗；每 tick 读每台 `status`、`get_item_count`，每只爪子 `held_stack` 由空变满记一次"取"（手里几个、什么瓶、上下游该瓶的数），由满变空记一次"放"。研究量 = 完成次数与 `force.research_progress` 之差 × `research_unit_count`。默认 force 的 `inserter_stack_size_bonus` = 0、`laboratory_speed_modifier` = 0。

| 项 | 内容 | 用在 | 核对方式 | 状态 |
| --- | --- | --- | --- | --- |
| 取出的是什么 | 研究室里存的科学瓶（输入瓶）；红绿链里一只爪子两种都搬，两种大致对半交替（rg-chain-8 第一只链内爪子窗内红 258、绿 257） | 链模式 `gen/lab_bank.py` `feed="chain"` | 每次"取"记瓶名 | 已核对 |
| 什么时候取 | 只在**下游**研究室该瓶 ≤ 1 个时取（所有排法窗内 `down@pick` 只有 0、1，从没在 ≥ 2 时取）；不看上游留多少，常把上游最后一个也取走（N=4 链内爪子 `up@pick` 全是 0），上游照常 `working`（N=4 每台忙闲比 1.000），即正在消耗的那一瓶不在 `get_item_count` 里、取不走 | 同上 | 同上 | 已核对 |
| 研究室装到几个 | 爪子（箱子来的或研究室来的一样）在研究室该瓶 ≤ 1 时放整手：手容量 1 时研究室最多 2 个/种（N=2..12 链与基线 `max` 全是 2）；手容量 h 时最多 1 + h（加成 1：3；加成 2：4） | 链首单元的缓冲、`buffer_items` | 每台 `max` 与 `down@drop` | 已核对 |
| 一次取几个 | 从研究室取 = min(手容量, 上游现有)：无加成 1 个（= 种子 `inserter_base_hand_size`）；`inserter_stack_size_bonus` = 1 时 1–2 个（chain-8-bonus1 第二只：1×120、2×360），= 2 时 1–3 个；从箱子取总是整手（2、3） | 链长公式的爪子吞吐 | 每次"取"记手里个数；force 加成用 `F.inserter_stack_size_bonus = b` 直接设 | 已核对（无加成、+1、+2） |
| 多搬是否打断研究 | 未见：chain-4 无加成 / +1 / +2 研究量都是满额 0.8000 单位/s（比 1.000），chain-8 +1 为 0.999、+2 为 0.997 | — | 研究量对满额 | 已核对（调研里"每次传递打断研究室"的说法在 2.1.23 不成立） |
| 没在研究时 | 链照样把瓶传下去，每台装到 2 个后全停（idle-chain-4：窗内 0 次取，4 台都是 2 个、`no_research_in_progress`）；当前科技不吃的瓶也照样传、各装到 2 个后停，不堵别的瓶（红绿上料、只研红瓶科技：窗内绿瓶 0 次取、每台绿 2 个，研究量满额 1.000） | 链首可以多接一种用不上的瓶 | 同上 | 已核对 |
| 链的吞吐 | 整条链的供给就是链首爪子的吞吐，链上第 i 只爪子搬它后面所有研究室吃的、所有种瓶的总和。实测 `inserter` 窗内 514 次/600 s = 0.857 个/s（种子估算 `hand × tick 率 × rotation_speed` = 0.84），`fast-inserter` 1447 次/600 s = 2.41 个/s（估算 2.4）；能满开的台数 ≈ ⌊估算 / (一台每秒吃的各种瓶之和)⌋：`inserter` 红瓶 5 s 单位 4 台、红绿 10 s 单位 4 台（第一只链内爪子搬 3 台×0.2），`fast-inserter` 12 台 | `chain_len(p, gd)` | 下表 | 已核对（N = 2/4/8/12；估算偏保守约 2%） |
| 链末端会不会饿 | 超过吞吐时**末端整台饿死**，不是逐台递减：上游够得着的几台平分吞吐、忙闲比相同，后面的全 0。chain-8：前 5 台各 0.86、后 3 台 0.00；chain-12：同样前 5 台 0.86、后 7 台 0（总 0.857 单位/s = 链首爪子吞吐）。吞吐够时末端不饿（chain-4、fast-chain-12 末台 1.000） | 链长上限必须按吞吐算死，不能指望"慢一点也能用" | 每台 `status` 计 tick | 已核对 |
| 两种瓶同链 | 两种都沿链传，按瓶数交替搬，没有哪一种被偏爱；超吞吐时饿死的是末端几台，饿着的台里**另一种瓶装满 2 个**而缺的那种为 0（rg-chain-8 后几台红 0、绿 2），看起来像"某种瓶饿死"，实际两种流量相等（每台吃一单位各一个）。rg-chain-4 满额 1.000；rg-chain-8 0.662（各台 1.00 0.96 0.95 0.94 0.93 0.51 0 0）；换 `fast-inserter` 的 rg-fast-chain-8 满额 1.000 | 链首每种瓶一只爪子，链内爪子按瓶种数倍算负载 | 同上 | 已核对 |
| 研究室状态名 | 见到 `working`、`missing_science_packs`、`no_research_in_progress`（与 §19 一致）；没见 `no_power`、`low_power` | `world/probe.py` | 同上 | 已核对（三个名字） |

N 台的开工率（研究中的 tick ÷ 36000）与研究量（单位/s；满额 = N × `researching_speed` ÷ 单位时间）：

| 排法 | 爪子 | 瓶 | N | 研究量 | 满额 | 比 | 各台开工率 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 链 | inserter | 红 | 2 | 0.4000 | 0.4 | 1.000 | 1.00 1.00 |
| 链 | inserter | 红 | 4 | 0.8000 | 0.8 | 1.000 | 1.00 ×4 |
| 链 | inserter | 红 | 8 | 0.8571 | 1.6 | 0.536 | 0.86 ×5、0.00 ×3 |
| 链 | inserter | 红 | 12 | 0.8571 | 2.4 | 0.357 | 0.86 ×5、0.00 ×7 |
| 基线 | inserter | 红 | 2 / 4 / 8 / 12 | 0.4 / 0.8 / 1.5997 / 2.4 | 同 | 1.000 | 全 1.00 |
| 链 | fast-inserter | 红 | 8 | 1.5997 | 1.6 | 1.000 | 全 1.00 |
| 链 | fast-inserter | 红 | 12 | 2.3974 | 2.4 | 0.999 | 全 1.00 |
| 链 | inserter +1 | 红 | 4 / 8 | 0.8000 / 1.5987 | 0.8 / 1.6 | 1.000 / 0.999 | 全 1.00 |
| 链 | inserter +2 | 红 | 4 / 8 | 0.8000 / 1.5957 | 0.8 / 1.6 | 1.000 / 0.997 | 0.99–1.00 |
| 链 | inserter | 红绿 | 4 | 0.4000 | 0.4 | 1.000 | 全 1.00 |
| 链 | inserter | 红绿 | 8 | 0.5292 | 0.8 | 0.662 | 1.00 0.96 0.95 0.94 0.93 0.51 0.00 0.00 |
| 链 | fast-inserter | 红绿 | 8 | 0.8000 | 0.8 | 1.000 | 全 1.00 |

未核对：研究速度加成（`laboratory_speed_modifier`、品质研究室）下的链长按推断（吞吐公式不变、单台吃得更快）；带子上料的链首（这里链首从箱子上料）；"带在中间 + 双向链"、环形排法；预热之外的起步瞬态（短窗 600 + 3600 tick 时 chain-4 起步段头台忙闲比 0.93，36000 tick 窗内 1.000）。

## 25. 未生成区块上的蓝图（阶段 13 第三轮，2.1.23）

实机观察（beta 回合 14，西边蓝瓶站 4826 实体）：

- `LuaItemStack.build_blueprint{force_build=true}` 只要有**一个**实体落在未生成的区块上，整张蓝图一个幽灵都不放（返回空表，`import_stack` 仍是 0）；把那几个区块生成后同一串一次放满 4826 个。放在已生成但**未标记**（uncharted）的区块上可以放。
- 未生成区块上的地形读回（水、可建格）在这个案例里与生成后一致（海水泵放在同一格、建成后正常），但那里的树石是生成时才出现的，清障看不见它们；为稳妥起见工作矩形一律先生成。
- 结论（已改）：`real_map_prepare` 清障与快照前先把整个工作矩形生成出来；`RconDeployer.place_layout` 建前检查布局范围内的区块，缺就报 `DeployError`（回归测试 `test_place_layout_refuses_ungenerated_chunks`）。


## 26. 箱子缓冲、双排冶炼、松散采矿（2026-11-11，2.1.23）

只做过一次观察（全新地图、种子 277342372 的一次性实例，铁矿 + 煤矿 → 双排冶炼区 5/s，tick 14200 时 16 台炉全部开工、出口箱里 646 块铁板、三处箱子存量都在涨），没有按 tick 的实测，下面几条按推断在用：

- **爪子从带子取货的吞吐**按箱到箱的估计（`tp.inserter_throughput_estimate`）算缓冲区的组数；从运动的带子上取货更慢，组数可能偏少。要量：一组"带 → 爪 → 箱"在带子满载时的件/秒。
- **缓冲区出料**：单侧（`sides=1`）只上一条车道（爪子放在远侧车道，`beltgeom.drop_lane`），上限按一条车道算；两侧（`sides=2`）两排爪子面对面各放一条车道，上限按整条带算。出口是按需口（`on_demand`，上限 = 设计速率），没有量过它实际能给多少。
- **缓冲区两侧的进料**（`sides=2`）：头部一个分流器把来料分到两条进料带，按"各一半"在用；一侧箱子满了以后另一侧能不能吃到全部来料没有看。
- **分流器出口直接接转弯带**（冶炼区头部：分流器东侧两格的带子分别朝北、朝南）按"只有一个侧向来源的带子是弯带、车道不变"在用；观察里两条上料带都有矿和煤，没有逐道核对。
- **采矿出口的合并**（`mining_outlet.with_outlet`）：各行转弯后与前面的合流带一起进一个分流器、只接一个出口，按"两进一出、两条车道都用上、总量不超过一条带"在用。第二次观察（同一种子，tick 13156）里 40 台钻机全部 `working`，没有逐道数过出口带的占用。
- **钻机间距**取"搜索范围宽度 − 机体宽度"（`mining_patch.cover_gap`，电钻为 2），相邻钻机的搜索范围刚好相接；第一次观察里有 3 台钻机报 `no_minable_resources`：查了游戏，它们的搜索范围里已经没有矿实体——候选条件是"至少 1 格矿"，边上的钻机只压到几格薄矿，几分钟采完。`mining_outlet.cover_params` 把门槛提到搜索范围的 1/4（电钻 7 格）且够采 7200 秒；这两个数是定的，不是量的。
- 箱子限格（`bar`）走设置表已有的那一行，这次没有用到。
- **整片矿的出口是按需口**（2026-11-11，`with_outlet`：上限 = min(各行之和, 一条带)，两条车道各一半；只有一行时按那一行自己的车道比例）：按"带子满了钻机就停"在用。两站的实机观察里（见 `15-interfaces.md`）45 台钻机在缓冲区没满时全部 `working`、下游各拿各的；没有看过缓冲区满了以后的样子（箱子要几个小时才满），也没有逐道数过出口带。
- **空口在后来的规划里是按需口**（`god.record_unit`：上限 = `free`）：按"分流器级联的一个口，接的人少拿，剩下的顺着干线走或者堵回去"在用。观察：B 站从三个空口各拿 0.5–1.0/s（口许了 4.5–8.0/s），12 台炉全部开工。
- **`MineSpec.keep` = 0.9、`share` = 0.25、`spare` = 1** 都是定的数，不是量的。
- **两侧缓冲区的吞吐**（第一次按 tick 的实测，2026-11-11，同一种子的一次性实例，全科技、预热 600 s、10 × 60 s）：矿 → 缓冲区 → 双排冶炼区 5/s → 缓冲区 → 汇，汇 4.998/s，量完时铁板缓冲区存量 0——5/s 下进出都跟得上。全科技下爪子堆叠加成为 3；没有研究时出料一侧没有量。没有进表。
- **离矿净距与预留区**（第三次观察，`fresh3`，同一种子）：`ore_clear=10` 是看图定的摆放偏好，不是游戏数据；缓冲区的预留区按"涨到 `grow_to` 时多出来的列数"留地，真要加宽时是重新生成一个更长的缓冲区盖上去，没有做过。tick 41003 时 39 台钻机、16 台炉全部 `working`，三个读数的涨幅是两次 RCON 读数之差。

## 27. 出口站（阶段 15 §2.1，2026-11-11，离线写成；实机的部分见 §30）

只有离线测试（手写地形、规划加路由，`tests/test_outlet_station.py`），**还没有在游戏里部署过一座出口站**，`god.deploy_station(outlet=…)` 这条路没有不起服务器的测试。下面按推断在用：

- **空口的带子是死头**：没人接的空口，产品堆满带子后上游停（冶炼列的出料爪停、钻机 `waiting_for_space_in_destination`）。锚点的空口一直是这样用的（gamma 红站的煤空口），但"一座站的全部产出都只进死头"没有看过——电厂、矿、炉在全堵时是否都安静地停着、接上后是否自己恢复。
- **只有一个口的锚点**（两格带子、没有分流器）：按"和普通带子一样"在用。
- **几条冶炼列的出口站**：每列一个自己的锚点，口的 `free` 是那一列的份额；各列之间不合并。一个后来的站要的量超过单个口的 `free` 时只能分开接两个口（规划时会被拒），没有试过。
- **燃料的出口站**（产品是电厂也烧的煤）：矿按出口加电厂配，电厂那一口在锚点上优先；电厂估算里的燃料矿按"出口 + 电厂"算钻机数。没有实测。
- **规划里的流量预测对出口站是 0**（空口没人接就没有流量），`allocation` 只核对站内的契约；出口站的实测判定（`--measure` 的 `judge`）没有做。

## 28. 研究中心与送料（阶段 15 §2.2 / §2.3，2026-11-11，离线写成；实机的部分见 §30）

只有离线测试（`tests/test_research_centre.py`：手写地形、手写科技表、规划加路由、记录往返）。`god.deploy_station(kind="labs")` 与 `deliver=` 这两条路没有不起服务器的测试，**游戏里还没有部署过研究中心，也没有站往里送过瓶**。下面按推断在用：

- **研究室缺一种瓶时照样研只吃其余瓶的科技**：有红、绿两个进口而只有红瓶送到的研究室，研红瓶科技。研究中心"进口可以先空着"全靠这一条。
- **爪子不看当前科技就往研究室里放瓶**：绿瓶先到、当前科技只吃红瓶时，绿瓶照样进研究室存着（存到研究室的上限为止），带子不会因此堵死别的瓶——每种瓶各一条带。
- **空着的进口带是死头的反面**：没人送的进口带一直空着，爪子空转，没有别的后果。
- **台数的算法**：按"吃得最慢的科技也跟得上 `rate`"配台数（最长单位时间），按"吃得最快的科技"生成（最短单位时间、最大瓶数：爪子与进口容量）。两头取自同一张科技表的不同行，是上界；串联（`feed: chain`）的链长按最快的那头算，没有在混合科技表上测过。
- **科技表取的是每个非空子集**：`centre_technologies` 对 `packs` 的每个非空子集问一次"恰好吃这些瓶的科技"。三种瓶是 7 次查询；只统计部署那一刻还没研的科技，之后科技表变了台数不会跟着变。
- **固定端的电网**：研究中心的记录带 `power_port`，往里送瓶的站规划时把它的电线杆接进自己的电线杆生成树——两座站各有电厂时电网合成一个。按"并网无害"在用（gamma 的两座站碰巧并过网，没有出事），没有专门看过两座电厂并网后的出力分配。
- **`near` 的摆放**：研究室组放在离 `near` 最近的能放下的格子（`find_spot`，不看矿、不看链接代价）；规划的矩形把 `near` 那一格算进去，研究室组本身可能伸出清障范围之外的情况没有试过。
- **按记录部署**（`blueprint: SHA`）研究中心与送料站：记录的规格里带 `kind` / `near` / `deliver`，应当能走通，没有跑过。

## 29. 电厂站与共用电网（阶段 15 §2.4，2026-11-11，离线写成；实机的部分见 §30）

只有离线测试（`tests/test_power_grid.py`：手写地形、规划加路由、记录与账的往返）。`god.deploy_station(kind="power")` 与 `grid=` 没有不起服务器的测试，**游戏里还没有建过电厂站，也没有站接过别人的电网**。下面按推断在用：

- **电线杆建在已有电网的接线距离内就自动连上**：路由给出的杆链末端离固定端那根杆不超过两者较小的 `maximum_wire_distance`，按"蓝图建成（revive）时游戏自动接线"在用。gamma 的两座站就是这样碰巧并网的，没有专门核对过铜线确实连到了记录里那根杆上（而不是只连到别的近处的杆）。
- **并网后多台蒸汽机按需分担负荷**：一张网上的蒸汽机出力按比例分配，锅炉只在有人用汽时烧煤；账只按峰值相加（`drawn_w` = 各站 `peak_power_w` 之和），不看同时率——是上界，电厂会比账面空。
- **容量的口径**：`capacity_w` = min(锅炉供热, 蒸汽机出力)（`power.numbers`），已含电厂自己的 `headroom`（默认 10%）；电厂站"按 W 配"的意思是 `demand_w = W + 自己的用电`，所以账上能接的比 W 多出这份余量与取整。
- **钻机、爪子的峰值用电**取自种子的 `energy_usage`（`power.peak_power_w`，VERIFY §12 的口径）；研究室、装配机的待机耗电（drain）没有单独记。
- **电厂远时杆链很长**：规划矩形要包住那根杆，矩形内的障碍会被清掉（树、石头）；杆链本身只要落脚格，线可以跨水。没有试过几百格的杆链。
- **燃料走 `supplies` 的电厂**：电厂的燃料口接已部署的煤出口，电厂不再虚配一座燃料矿（`steam_plant` 在燃料是外部供给时不算矿的用电）；这也改了"燃料靠 `supplies` 的集成站"的电厂配法（以前会按一座并不存在的燃料矿多配一点），只影响世界里的规划，不影响各表。
- **`grid` 的归属**靠记录里的 `grid` 键（新写的记录才有）：阶段 15 之前部署的单元不带，默认规则认不出它们在哪张网上，会另外从电厂（或 `grid_at`）拉一条杆链。
- **按记录部署**（`blueprint: SHA`）带 `grid` / `kind: power` 的站：规格里带着这些键，应当能走通，没有跑过；按记录部署时容量在建之前由 `deploy_station` 再比一次。

## 30. 分区的实机验收（阶段 15，2026-11-11，2.1.23）

`docs/experiments/17-areas.md`：gamma 第一张快照的一次性实例上，电厂站 → 铁板区 → 铜板区 → 研究中心 → 红瓶站 → 绿瓶站，各一次部署，之后约 25 万 tick。§27–§29 里按推断在用的，这一次看到的：

- **实机看到了**：出口站的空口堆满后上游安静地停、接上后自己恢复（冶炼区先建，红瓶站两千多 tick 后才接）；整片煤矿的空口同时供电厂之外的两家；研究中心有红、绿两个进口而只有红瓶送到时照样研红瓶科技（红科技 15 项研完，绿瓶站那时还没建）；绿瓶后到也照常；五座站的电线杆建成后在同一个电网里（`electric_network_id` 只有一个），一座电厂带全部负荷，全程没有缺电；电厂的燃料口接整片矿的锚点。
- **仍然没看**：只有一个口的锚点；几条冶炼列的出口站；链产品的出口站；研究室串联（`feed: chain`）的研究中心；`grid_at`；几百格的杆链；用记录部署（`blueprint: SHA`）与 `base` 配这四样；两座电厂并网的出力分配。
- **新的约定：带子断头前面的格子不是空地**。后来的站的带子从已建单元的带子末端（冶炼列的进料带、空口）前面经过时，游戏会把断头接上去，断头里的东西流进新带子（第一次验收里铜冶炼列的矿石和煤就这样进了绿瓶站的铜板带）。`RconTerrain.belt_ends` 读出工作区里流向空地的带、地下带出口、分流器，`real_map_prepare` 把它们前面的格子并进占用格（本次规划要接的口除外）。实机测试 `tests/test_sim_terrain.py::test_belt_ends_are_the_tiles_ahead_of_dead_ends`。没有处理的近亲：新带子从已建带子的**侧面**经过不会接上（带子只流向路径上的下一格），但已建的**爪子**落点前面的空地、流体口前面的空地没有同样的保护。


## 31. 机器的产出算不算触发型科技的条件（阶段 16，2026-11-11，2.1.23，world epsilon）

- **核对过**：`craft-item` 触发（`steam-power` = 造 50 块铁板，`electronics` = 造 10 块铜板）由炉子的产出满足：epsilon 的铁板区、铜板区开炉后（tick 19154 → 37k 之间，铁板 700、铜板 422），两项都已研究，没有用 `--trigger`。读数：`world/epsilon/requests/004.result.json` 与 `fgen world query epsilon research --arg names=true`。
- 没核对：组装机的产出是否同样算（`automation-science-pack` 的条件是造一台 `lab`，我们的研究室是建站放下的，没有机器造它，所以这一项仍要 `--trigger`）。
- **核对过**（阶段 17，2026-11-12，epsilon 的彩排）：`mine-entity` 触发（`oil-processing` = 采原油）由抽油机满足：彩排里建了北面原油的塑料站（2 台抽油机），等 10 分钟游戏时间后 `oil-processing` 已研究，没有用 `--trigger`。读数：彩排目录的 `requests/013.result.json`（query 条目的 `oil_processing: true`）；活世界里的同一件事见 `docs/experiments/20-epsilon-3.md`。

## 32. 直线往返的铁路几何（阶段 16，2026-11-11，2.1.23，epsilon 的一次性实例）

`gen/rail_shuttle.py` 依赖的约定，在 epsilon 快照的一次性实例上用 `create_entity` 和一列车跑出来的：

- **核对过**：`straight-rail`（朝北）中心落在奇数坐标上，请求 (−50,110)、(−49,110)、(−49.5,110.5) 都落到 (−49,111) 一类的奇数点；占 2×2。
- **核对过**：车站朝北（北行的车停）放在轨道中心 x+2，朝南放在 x−2，`connected_rail` 才是这条轨道；反过来放得下但不连轨。车站 2×2，坐标也落在奇数点。
- **核对过**：车厢中心间距 7 = `joint_distance` + `connection_distance`（4 + 3，种子）；机车-车厢-车厢-反向机车用 `create_entity` 按 7 格排好就自动挂成一列（`front_movers` 1、`back_movers` 1）。
- **核对过**：停稳时领头机车中心在车站后 3 格（= 机车 `selection_box` 的半长），之后每节 +7：北站 107 → 110、117、124、131；南站 195 → 192、185、178、171。双头车在一段死头直轨上按调度来回，不需要弯道、环线、信号。
- **核对过**：调度 `{full}` → `{empty}`、`manual_mode = false`，一列车装满后开到卸车站，6 个爪子/节车厢把矿卸到带上（彩排：63 块后带子尽头满）。
- 没核对：爪子在车厢与带之间的实际吞吐（单元契约用的是 `inserter_throughput_estimate` 的粗估）；机车耗煤（起步燃料是一组 50 块/台，见 `fgen.world.rail.place_train`）。

## 33. 电网统计的单位（阶段 16，2026-11-11，2.1.23，world epsilon 快照）

- **核对过**：`pole.electric_network_statistics.get_flow_count{name=<发电机>, category="output", precision_index=ten_minutes, sample_index=i, count=false}` 的值是该采样里的平均 J/tick：epsilon 的 14 台蒸汽机 `energy_generated_last_tick` 之和 49.6 kJ 对采样 48.8–55.5 kJ（≈ 3.0 MW，容量 12.6 MW）。十分钟精度有 300 个采样（种子常数 `flow_samples_ten_minutes`，按 2.x 的统计窗口登记，没逐个数过）。`god.measured_draw` 取这些采样里所有输出项之和的最大值 × `ticks_per_second`。

## 34. 世界快照里已建管道的流体口（阶段 17，2026-11-12，2.1.23，epsilon 的彩排）

- **撞到的**：彩排里先建北面原油的塑料站、再建硫磺站，硫磺站的水管（离岸泵到化工厂）沿 y = −456 铺在塑料站原油管（y = −457，x 128–132）的旁边，两条管连成一个系统：塑料站的炼油厂 15 分钟游戏时间 0 次产出（缺液），两台抽油机"输出已满"。原因：世界快照里别的站的实体只是占用格，管道路由器不知道那里有流体口。
- **改法**：`RconTerrain.fluid_ports(area, gd)` 读出区域里每个有流体箱的实体（`fluids_count > 0`）的名字、位置、方向、镜像、配方，流体口按原型几何算（`geom/fluid.entity_ports`，与规划的布局同一个函数），标签取 `get_fluid(1)`；`real_map_prepare` 把它放进快照的 `Terrain.fluid_ports`，`RouteGrid.build` 当外来口：新管道不能对着它（皮带和别的实体照常可以挨着）。2.1 没有 `LuaEntity.fluidbox`（§10），所以读不到 `get_pipe_connections`。
- **核对过**：`tests/test_sim_terrain.py::test_fluid_ports_are_the_open_connections_of_built_pipes`（两根相邻管道四向口都在、地下管的普通口在它朝向那一侧）；彩排重跑后硫磺站换了解（sha 12fa5d44），两个前哨都在产出（炼油 242 次、塑料 70 次、硫磺 144 次 / 15 分钟）。
- **没做**：规划里新放的机器（化工厂、炼油厂的流体口）贴着快照里的外来管道——放置器不看 `fluid_ports`，只有路由的管道避开。没被撞到。

## 35. 电路线、铁路信号、车站限额（2026-11-12，2.1.23，一次性平地实例；探针在 `docs/experiments/22-signals/`）

- **核对过**（记录 `docs/experiments/22-signals.md` §1）：`get_or_create_control_behavior()` 的 `circuit_enable_disable` / `circuit_condition`（泵、爪子）；`get_wire_connector(defines.wire_connector_id.circuit_red, true).connect_to(…)`；罐把液量当信号发出（罐 10000 轻油、条件 `> 5000`，停在 4980）；机器人指令平台 `read_robot_stats` 的 `signal-T` = 建设机器人总数（爪子条件 `< 10`，停在 10）；爪子 `connect_to_logistic_network` + `logistic_condition`（停在 40）；车站 `set_trains_limit` + `trains_limit_signal`（箱里 3 块 → 限额 3）。
- **核对过**：蓝图里是实体的 `control_behavior` 与顶层 `wires = [[号, 口, 号, 口]]`，红线口 1；物品信号不写 `type`。
- **核对过**：`LuaRailEnd.get_rail_extensions("rail")` 给出可接的轨段与终点，照它建能铺出闭合的环（90° = 4 段弯轨）；`LuaRailEnd.out_signal_location` 是行进方向的信号位（北行：东侧 1.5 格、方向 8）；有信号时后车在信号前等（`wait_signal`），没信号时撞上前车；两站限额各 1、两列车跑同一调度会永久 `destination_full`。
- 没核对：绿线、运算器、连锁信号、会让线、车站的开关条件；玩家手里的线是否要 `circuit-network`（脚本与蓝图不要）。库里还没有用到这一节的代码。

## 36. 弯轨的几何与带弯道的往返线（阶段 20，2026-11-12，2.1.23，一次性平地实例）

- **实测**（`scripts/probe_rails.py` → `src/fgen/data/seed/rails.json`）：地面上的四种轨道件（直轨、半对角轨、弯轨 a、弯轨 b），游戏接受的每个方向各单独建在 (0,0)，读回的是实体位置（游戏会把位置吸到轨道网格上）、`get_rail_end(front|back).location` 的两端（点、朝外的方向，十六分之一圈），以及 1×1 木箱放不下的格子。直轨与半对角轨只接受 0、2、4、6，两种弯轨 0–14 的偶数，一共 24 个姿态。种子数据里新加的这三种原型只有通用字段，几何全在 `rails.json`。
- **假设，已由实机运行支持**：两块轨道件的端点重合、朝向相反就算接上；一个姿态平移偶数格仍是合法姿态。`footprint.tiles_of` 对弯轨、半对角轨和斜向直轨用实测格子。
- **核对过**（`scripts/verify_rail_route.py`）：直线、一个 90° 弯、斜向、掉头，共四种线。按 `gen/rail_route` 用蓝图建，实体全部建成；双头车按时刻表在两站间各跑 17–19 趟，没有卡住。
- 没核对：车停在弯道终点站时爪子与车厢是否对齐（终点站的形状与直线往返的北端相同，再转向，§32 核对过北端），由世界里的彩排读件数核对；高架轨；信号。

## 37. 爪子对着地下带口取放，顺带子方向放料的落道（2026-11-24，2.1.23，一次性平地实例；`scripts/experiments/strip6_probe.py`，记录 `docs/experiments/28-unit-density.md`）

- **实测**：普通爪能从地下带出口取料、从地下带入口的背面（盖板那一侧）取料；这样喂的石炉连续满速运转。
- **实测**：爪子顺着带子的轴线放料（从出口的后面往前放，或迎着入口的来向放）时，物品落在带子的**右侧道**（相对带子流向）。两种情形各量了一对对照：矿在左、煤在右时这类炉子做满 100 块就停（`full_output`），左右对调后满速。
- 没核对：对普通带（非地下带口）顺向放料是否同一规则（`unit_density.py` 按同一规则算）；红带、长臂爪。

## 38. 爪子从带子的近道与远道取料的速率（2026-11-25，2.1.23，一次性平地实例；探针 `docs/experiments/28-gear/spec38_feed2_left.json`、`_right.json`，记录 `docs/experiments/28-unit-density.md` 第 7 步）

- **实测**：普通爪从黄带取铁板喂一级组装机（齿轮，每台 2 只进料爪、吃不饱），料只在靠爪子的近道时每只爪 0.938 件/s，只在远道时 0.866 件/s（54000 tick，每台 899 对 830 件，满速 958）。
- **实测**：两条道都有料时先取近道：8 台一条带，前 4 台 0.94，近道吃完后的 4 台 0.86，中间是一个台阶。
- 种子的估算（`inserter_throughput_estimate`）是 0.84，对两条道都偏低；`fgen-kernel` 的求解器仍用估算。
- 没核对：快爪、长臂爪、红带蓝带、一次拿多件、从地下带口和分流器取料时是否同样分两档。

## 39. 齿轮下界用到的规则（2026-11-25 登记；2026-12-01 在 2.1.23 一次性平地实例上量了，探针 `scripts/experiments/pick_rates.py`，原始输出 `docs/experiments/28-gear/pick-rates.jsonl`，54000 tick；记录 `docs/experiments/28-unit-density.md` 第 10 步）

所有探针：普通爪、手持 1 件、铁板、黄带两道都满（来源是无限箱 + 装卸机），对照是同一台服务器上的带子侧面取料。

- **实测**，进料爪从下面每种来源取料都不超过带子侧面的 0.938 件/s（最大的就是对照本身）：带子侧面、带子在动 0.938（放进箱子；放进一级组装机做齿轮 0.937，与 §38 一致）；带子侧面、带子不动（断头堵满）0.908；迎着流向取带子断头 0.870；顺着流向取（站在弯道后面）0.937；地下带出口侧面 0.937（不动 0.908）、出口背面（封口那侧）0.751；地下带入口侧面 0.938（不动 0.908）、入口背面 0.882；分流器侧面 0.937（不动 0.910）、分流器空着的那一半的正前方 0.895；从地上取 0.856（快爪补料，读数等于摆动公式，爪子没在等料）。下界 B 版（15/s 是 232）用的就是这一条，所以现在成立。没量的：快爪、长臂爪、红蓝带、一次拿多件、只有一道有料（§38 量过近道只有一道时也是 0.938）、带子半满。
- **实测**，出料爪往带子侧面、地下带出口侧面、地下带入口侧面、分流器侧面、地上放料都是 0.857 件/s，与种子的摆动公式相同。
- **实测**，爪子能往地上放、从地上取（上面两例）。"地上的物品不能与爪子、电杆同格"没量。
- **读原型**（2.1.23）：爪子的取放向量 (0,−1)、(0,1.2)，小电杆供电距离 2.5（5×5）、连线 7.5，与 2.0.76 时相同；没有重做逐格放爪子的供电测试。
- **实测**：一条带子从侧面接进地下带入口，物品照常过去，但只走一道，7.5/s（短跑 3600 tick；长跑里计数的箱子满了，那一行的读数不算）。

## 40. 流量模型用到的爪子速率与几条假设（2026-12-01，2.1.23，一次性平地实例；`scripts/experiments/inserter_rates.py`，36000 tick，原始输出 `docs/experiments/29-flow-model/inserter-rates.jsonl`，记录 `docs/experiments/29-flow-model.md`）

- **实测**，件/s，手持 1 / 手持 2（`inserter_stack_size_bonus` 0 / 1），无限箱到箱子 与 从满速黄带侧面取料（近道）到箱子：
  - 普通爪 0.856 / 1.712 与 0.938 / 1.705；
  - 快爪 2.500 / 5.002 与 2.814 / 4.999；
  - 长臂爪 1.251 / 2.501 与 1.199 / 2.368。
- 读法：箱到箱子手持 2 恰好是 2 倍；带子侧面取料的好处（普通爪 +9.6%、快爪 +12.5%）手持 2 时没有了，长臂爪从带子取料一直比箱子慢（0.96、0.95）。长臂爪按旋转速度比例估是 1.224，实测 1.251，低估了 2%（电路板第 3 版 8/s 的布局因此被模型低估：7.5 对实测 8.000；改用实测值后对上）。
- **没量**：远道（只有普通爪、手持 1 量过，0.866，VERIFY 38；模型对其他爪与手持 2 沿用同一比例 0.923）；红蓝带；手持 2 以外的手大小（模型按倍数）；从分流器、地下带口取料时快爪、长臂爪的速率。
- **没量（假设）**：电力不足时机器与爪子按供电比例减速（`flow_rules.json` 的 `power_scales_speed`；模型页面的 "power 60%" 场景用它，数字只是这条假设的后果）。要量：电路板块布局接一个限功率的 `electric-energy-interface`，读 `crafts/s` 随供电满足率的变化。
- **没量（假设，来自一份布局的读数）**：往一条已接近满载（≥ 97%）的道上放料时，放料的爪子会等空位（齿轮 w25-cap089：一只出料爪 23% 的采样在 `waiting_for_space_in_destination`，它的道在末端读数 0.97；模型说该道还没满）。模型因此对这类布局过高估计 1–2.4%。没有单独的探针。
- **没量（规则）**：一条走不到出口的道上，某物料的剩余会越过自己最后一个取料站、堵住后面别的物料的取料站（绿瓶 search 的 0.000 与手搭线的 0.750 之间的差；`flow_model.py` 的 `hazards`）。规则是看过这两份之后写的，只有这一正一反，不算检验；`docs/VERIFY` 在 fgen-kernel 的 §51 是它的出处。
- **观察**：裁判窗口前的预热（18000 tick）对某些布局不够到稳态：绿瓶手搭线里做爪子的机器在窗口内做 0.806/s 而需求 0.75（余量 0.06/s 在往一条死端道上堆，窗口末端那条道还没满）；预热 108000 tick 后各机器与模型一致。判定用的产率不受影响（出口产率 0.750 两种预热都一样），逐实体的读数受影响。

## 41. 往道上放料、从道上取料的先后（2026-12-01，2.1.23，一次性平地实例；探针 `scripts/experiments/drop_lane_probe.py`，摘要 `drop_lane_table.py`，原始输出与账 `docs/experiments/29-flow-model/drop-lane/`，预热 36000 tick 后量 108000 tick，前后两半各算一次；记录 `docs/experiments/29-flow-model.md` "放料道的探针与 v3"）

所有探针：黄带，铁板（机器喂的是齿轮、弹匣），放料的爪子都在带子同一侧、放远道；除注明"同步"的对照外，每只放料爪（或喂机器的爪子）在前 600 tick 内随机时刻才开始动，相位互不相关。手持 1 与 2（`inserter_stack_size_bonus` 0 / 1）各一台服务器。

- **实测**：从无限箱取料的放料爪（三种爪，间距 1、2、3 格，同步与随机相位各几份）一排往空带上放，道能放满到 7.50/s；前面的爪子满速，最后一只吃掉剩下的空间，再往后的爪子拿不到。放满那只的等待比例就是算术：1 − 剩余空间 / 它的速率（普通爪 0.643/0.857 → 等 25%）。没有"道没满却放不进"的碎片损失。
- **实测**：先满一道（侧面并入）、再被 1–4 只爪子取走一部分、再放料，补回 7.50；带子从侧面并入（并入前有放料、并入后再放料、并入点就是装卸机前最后一格、来源是一道或两道、目标的另一道空或满）都是 7.50 或 15.00/s。
- **实测**：机器喂的放料爪（一、二、三级组装机做齿轮或弹匣，普通爪、快爪、长臂爪，每台一只或两只出料爪，以及一半从侧面并入），总供给 ρ = 0.90–1.07 倍道容量，每个配置两份随机相位，共 50 份（手持 1）：46 份道的通过量 = min(供给, 7.5)，差在 0.1% 以内；4 份差一个台阶：ρ 0.98 的两份少 0.9%、1.3%，ρ 1.00 与 1.03 各一份少 3.3%（7.25/s，最后一只放料爪 42–67% 的时间在等空位），同一配置的另一份不少。前后两半的读数一样（锁住的周期，不是没到稳态）。手持 2 的 50 份只有一个配置少 0.1–0.3%。读法：放料道不按占用率损失容量；接近满载时（ρ 约 0.98–1.04）机器喂的放料爪可能锁进一个达不到满道的周期，少多少按台阶走（这里最多 3.3%），会不会锁看相位，不是 ρ 的函数。
- **实测**：取料先取近道。普通爪手持 1：两道都满的带子旁边一排取料爪，前 8 只 0.938（近道），后 8 只 0.865（远道）；与 §38 一致。远道的速率（近道用完以后、远道没用完以前的那几只的平均）：普通爪 0.865 / 1.585（手持 1 / 2），快爪 2.550 / 4.848，长臂爪 1.169 / 2.256；近道 0.938 / 1.705、2.813 / 5.000、1.200 / 2.368。原来模型用的"远道 = 近道 × 0.923"对普通爪对，对快爪手持 1 偏高 2%、长臂爪手持 1 偏低 5%、快爪手持 2 偏低 5%。手持 2 的快爪、长臂爪只有 1–2 只爪子落在"只剩远道"的区间，数少。
- **实测**：手持 2 的爪子往带上一件一件地放；`flow_probe.py` 原来只在"手从有到空"时记数，手持 2 往带上放料时只记到一半（215 只探针爪子全部如此；已改为按手里数量的减少记）。盲测 A、B 批里手持 2 的出料爪的逐实体读数因此偏低一半，产率判定不受影响。
- 没量：红带蓝带；放料爪在道的近侧（在线放料）；带子转弯、地下带之后的放料；锁进周期的概率与配置的关系（这里 20 份 ρ 在 0.98–1.03 的里有 4 份）。

## 42. 从变稀的近道取料（2026-12-02，2.1.23，一次性平地实例；探针 `scripts/experiments/pick_density_probe.py`（`--table` 出摘要），原始输出与账 `docs/experiments/29-flow-model/pick-density/`，预热 36000 tick 后量 54000 tick，前后两半各算一次；记录 `docs/experiments/29-flow-model.md` "层外的粉框"）

取料爪在东流黄带北侧，取进一只总有空的箱子；近道铁板、远道铜板，所以按物品数就知道每件来自哪一道。近道的密度 ρ（占道容量）两种做法：`poi`（每 tick 按概率在道头放一件，间隔随机）与 `thin`（满道被上游 k 只全速爪子取走一部分）。远道：满且在动（`mov`）、满且不动（`stop`，排成队）、空（`none`）。每个配置两份随机相位。服务器 3 次（1 次试跑丢弃），无失败。

- **实测**：近道稀而间隔随机时，爪子手到时够得着哪件就拿哪件，大多是远道的。普通爪手持 1、远道不动：ρ 0.1、0.2、0.35、0.5、0.7、0.85 时总速率 0.860、0.860、0.865、0.874、0.887、0.906（近道份额 0.25、0.45、0.69、0.84、0.94、0.98），ρ 1 时 0.9375，近道为 0 时 0.869。远道在动与不动差不到 0.5%（不动的不更慢，快爪反而更快：2.61 对 2.50）。所以 §41 的"远道只在近道用完后才取"在随机间隔下不成立，速率在 ρ ≤ 0.35 时就是远道的速率。
- **实测**：上游全速爪子取稀的近道（`thin`，节拍整齐）时则是纯粹的近道优先：ρ 0.25–0.875 都是 0.9375、远道 0；k = 4 远道不动的一份掉到 0.85。整齐与随机之间的分界没量；层里由机器限速的上游爪子（齿轮行）表现得像随机。
- **实测**：没有远道时，单只爪子取不尽稀的随机道：普通爪拿到近道流量的 63%、45%、31%（ρ 0.1、0.2、0.35），快爪 97%、89%、74%，长臂爪 76%、57%、41%。模型用的是 min(速率, 流量)。
- **实测**：手持 2 在稀近道上低于两种纯速率：普通爪只取远道 1.764、近道满 1.704，ρ 0.1–0.35 时 1.46–1.50（−15%）；快爪 5.00 → 3.63–3.97，长臂爪 2.31 → 1.86–1.96。两半之间的差最大 0.17/s（快爪），比手持 1（≤ 0.003）大。
- **实测**：照 `mut-28ae42ff`、`mut-9ae7f442` 下排搭的齿轮行（出料进空箱）：缺料那台的两只爪子 0.864–0.880，布局实测 0.857–0.865；道的占用剖面（近道 3.6 → 0.1，远道 3.4–4.0）与布局一致。
- 没量：近道不动（排队）时；红带蓝带；同一物料两道都稀时；整齐与随机节拍之间的情形。

## 43. 同一种地下带按几何配对，不看流向（2026-12-17 登记，2026-12-19 实机量过）

来源：一个私有后续项目的集群里的冶炼 2 运行（内核 `holo/fgen-kernel` 的 `00aaf9f`；12-16 的任务 #11315 与 12-19 接力里的两次），三个设计 agent 各自撞到；它们的探针与笔记留在 `fgen-results/`（外来数据，只读不执行）。

- **实测**（`fgen-kernel` 的 `scripts/probe_underground_pairing.py`，2.1.23，蓝图建、读回，十二个情形，表在那边的 `docs/VERIFY.md` §52）：一件地下带的另一半，是它入地一侧、同一轴上、`max_distance` 以内的第一件同名地下带，条件是那一件的入地一侧朝回来；中间隔着一件同向的就断了。配上的两件若不是一入一出，游戏翻转其中一件。两个入口背对背（相邻或隔 2 格）成一对；同一种地下带的两条反向线交错（0 东入、1 西出、3 东出、4 西入）时 1 与 3 配对、0 与 4 落单；把其中一条线换成红地下带则照建；另一条轴上交叉的互不干扰。
- 推论成立：同一轴上两条反向的线要交错穿行，需要两种地下带。
- 用在哪：`fgen-kernel`（`green1` 3ccad5b）的 `layout/validate.py` 已按这条规则找另一半，新报 `underground.mispaired`；本分支的 `src/fgen/layout/validate.py` **还是旧的**（只在流向相同的件里找），动到它时照那边改。裁判不受影响（它拿读回的布局与提交对照）。
- 没量：红、蓝地下带各自的同类情形；手放（不经蓝图）时的翻转。

