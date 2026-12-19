# 先行工作调研：社区蓝图库里的电路板（绿板）加工阵列，顺带电钻采矿阵列

调研时间 2026-11-14。沿用 `survey-blueprint-libraries.md` 的站点结论与取串办法，没有重新摸索站点。

调研局限：
- **单一来源**。串几乎全部来自 factorioprints（= factorio.school，Firebase 公开可读）。FactorioCodex 按配方查 `r=electronic-circuit` 有 128 条，看过的 3 条都是城市块或插件塔，不在零件清单里，只记在 §E。论坛与 Reddit 对本机的封锁沿用上一份的结论，没有重试；Reddit 存档接口 arctic-shift 本次四个标题查询全部返回 "Timeout. Maybe slow down a bit"，所以没有任何论坛或 Reddit 来源。factorioblueprints.tech 沿用上一份"取不到串"的结论，没有重试。
- **没有实机实测**。下面的产率都是从解码的 JSON 按种子数据算的上限，不是游戏里读到的数。
- **2.0 以前的串**（本文多数是 0.15–1.1）导入 2.1.23 后是否原样可用、方向与地下带配对是否正确，没有核对。0.15–0.18 有"昂贵模式"配方，铜线机与板机 5:1 的那几张是它（§B 末），2.x 没有这个模式。
- 只抓了配方检索命中、且标题含 circ/green/electronic/chip 等词的记录（744 条）。标题不含这些词的整本书（基地书、商场书）里也有电路板阵列，不在统计里。

数字口径：
- **算**：我从解码的 JSON 算的。**声称**：页面作者说的。**推算**：我从 ASCII 渲染读出来的（平铺周期、带子用途、换零件后的效果），没在游戏里放过。
- 种子数据（`src/fgen/data/seed/vanilla-2.0.json`）：铜线 0.5 s 出 2，电路板 0.5 s 吃 1 铁 3 铜线；1 型机速度 0.5、2 型 0.75。所以 2 型板机 1.5 板/s、2 型线机 3 线/s，2 型 3 线机 : 2 板机恰好平衡（3 板/s）；1 型同样是 3:2（2 板/s）。
- **机器产率** = min(Σ 板机 × 速度 ÷ 0.5，Σ 线机 × 速度 × 4 ÷ 3)。不计带子容量与爪子。
- **手持 1 产率**（本仓库任务的口径：无研究、爪子手持 1）：每台机器的进料爪子能力 = Σ 60 × `rotation_speed`（普通爪 0.84/s、长臂 1.2/s、快速爪 2.4/s，VERIFY 里这两种实测为 0.857 与 2.41）；板机 ≤ 进料能力 ÷ 4、≤ 出料能力；线机 ≤ 进料能力 × 2、≤ 出料能力。爪子方向按 VERIFY 已核对的约定（N 向从北取、往南放）。这个算法不知道每只爪子搬的是铁还是铜线，所以是手持 1 下的**上界**（推算）。
- **格/(板/s)** = 外框面积 ÷ 产率。外框 = 全部实体的包围盒（含电杆、灯、进出料头）。"单元格/(板/s)"是我从渲染读出的重复周期乘宽度、除以周期里的产率（推算）。
- 机器本身的下界：2 型 3 线 2 板 = 5 台 × 9 格 = 45 格出 3 板/s，**15.0 格/(板/s)**；1 型是 22.5（算，只算机器、不算爪子与带子）。

## 一句话结论
零件清单内（1/2 型组装机、普通/长臂/快速爪、黄带、地下带、分流器、小电杆）的社区绿板设计在 factorioprints 上能找到 56 张（54 条记录），几乎全是 3 线机配 2 板机（40 张）、铜线机直插板机（49 张），按单元排成三族：铜线机竖列在外、板机在内、中间夹进铁/出板带的"竖列镜像"，线机横排在上下、板机横排在里、中间两三条带横穿的"横排镜像"（沿带平移，周期 9 格），以及 2×2 板机块被上下两排线机夹住的"方块"；最密的清单内设计是 **34.5 格/(板/s)**（2 型、"Basic green circuit" 23×9 一份 6 板/s，以及 2.0.32 的 9×23 横排单元，算），手持 1 下最好约 40（算，上界）；只差红带的方块族做到 28.5（算），但它的地下带对间距 7 格、黄地下带够不着（算）。这些都比本仓库电路板任务的 agent 解（4–15/s 时 25–27 格/(板/s)，`docs/kernel-inventory.md` §15）松。放开零件后的主流是 3 型机 + 插件塔、线机板机 1:1 上下直插、集装爪（232 张插件塔纯绿板里 167 张是 1:1）。采矿：清单内的设计都是"两排钻机夹一带"，10.5 格/台（算）；唯一更密的是 0.15 年代的 "SUPER COMPACT tileable mining"：钻机压在地下带上方、只往地下带的进出口放矿，稳态 10.0 格/台（外框 11.0 算，稳态推算）。

## A. 检索与数量（算）

| 步骤 | 数 |
|---|---|
| factorio.school 搜索 `recipe=electronic-circuit`（翻到底） | 2,911 条记录 |
| `recipe=copper-cable` | 3,628 条 |
| 两者交集 | 2,665 条 |
| 交集里标题含 circ / green / electronic / gc / chip 等词，下载 | 744 条 |
| `entity=electric-mining-drill`（翻到底，602 条）里标题含 mine / drill / ore / outpost / patch、不含 mall / science 的，下载 | 178 条 |
| 解码出的蓝图里含 ≥ 2 台电路板组装机的 | 848 张（622 条记录） |
| 其中同一张里也有铜线机的 | 842 张 |
| 其中实体全在零件清单内、没有插件、没有别的配方 | **56 张（54 条记录）** |
| 只差红带/红地下/红分流（及恒量组合器、灯、箱子）的 | 另 102 张 |
| 解码失败 | 4 张 |

下载约 1 条/秒（Firebase REST，SSL 断连时退到静态镜像），没有被限速。请求只带通用 User-Agent。

56 张清单内设计的构成（算）：
- 线机 : 板机 = 3:2 的 40 张；5:1 的 4 张（标题都写 "Expensive"/"Marathon"，是旧版昂贵模式）；1:1 的 4 张；其余零星。
- 1 型机 30 张，2 型 24 张，混用 2 张。
- 爪子：只用快速爪 24 张；普通 + 长臂 13 张；快速 + 长臂 12 张；只用普通爪 4 张。
- 电杆：只用小电杆（木杆，`small-electric-pole`）37 张；只用中杆 13 张；两种都有 4 张；无杆 2 张。
- 有至少一只爪子从线机直接取、放进板机（直插）的 49 张（88%）；其余铜线先上带再取。
- 版本：0.15 7 张、0.16 15、0.17 8、0.18 3、1.0 4、1.1 12、2.0 5、2.1 1。

## B. 清单内的绿板设计

按机器产率的格/(板/s) 排序；"单元"一列是我从渲染读出的重复单元（推算）。文件名见 `docs/research/circuit-blueprints/index.md`。

| 设计（文件） | 来源 | 日期 | 版本 | 族 | 线:板 | 机型 | 爪（算） | 杆（算） | 外框（算） | 机器产率（算） | 格/(板/s)（算） | 手持 1 产率 / 格（算，上界） | 单元与格/(板/s)（推算） | 声称 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Green-Red Circuit Factory "Green"（fp-green-red-factory-2-0） | https://factorioprints.com/view/-Oo5cH_ou_l7_Rwllmxy /0 | 2026-03-19 | 2.0.74 | B 变体 | 18:18 | 2 型 | 普通 36、长臂 36 | 中杆 20 | 29×21 | 18（线机限） | 33.8 | 7.2 / 84.6 | 线机一排 9 台、板机一排 9 台，长臂隔带直插；1:1 是线机不够 | "simple" |
| **Basic green circuit**（fp-basic-green-circuit） | https://factorioprints.com/view/-KyNkyasn0XYtDmZLJbj | 2017-11-07 | 0.15.32 | A | 6:4 | 2 型 | 快 22 | 小杆 8 | 23×9 | 6 | **34.5** | 5.2 / **39.8** | 单元 = 整张，竖向可平铺（周期 9）；与邻列共用外侧铜带则 22×9 → 33.0 | 铁 6/s、铜 9/s、出 6/s，"两份够一道黄带"；作者说改自 https://factorioprints.com/view/-KZGOP6ZtlxoHLZ7x51K |
| **Green Circuits (Tilable)**（fp-green-circuits-tilable-2-0） | https://factorioprints.com/view/-OIX2nTMpPLkfyIV3Kgl | 2025-02-07 | 2.0.32 | B | 6:4 | 2 型 | 快 16、长臂 6 | 中杆 5 | 9×23 | 6 | **34.5** | 4.8 / 43.1 | 单元 = 整张，沿带横向平移周期 9；出板带 15/s 满前最多接 2 份 | "Additional tile" |
| Electronic Circuit (green) Full belt Layout（fp-electronic-circuit-full-belt） | https://factorioprints.com/view/-Mh5_O0KT8yH8ZZAZRv1 /0 | 2021-08-14 | 1.1.37 | B | 18:12 | 2 型 | 快 54、长臂 12 | 中杆 13 | 29×23 | 18 | 37.1 | 14.4 / 46.3 | 横向周期 9 × 23 → 34.5 | 书里另有红带、蓝带版 |
| Green Circuits Design 2.0（fp-green-circuits-design-2-0） | https://factorioprints.com/view/-ODwdA8dT8-022TQjoJm | 2024-12-12 / 2026-09-23 | 2.0.23 | A | 6:4 | 2 型 | **普通 28**、长臂 4 | 小杆 10 | 26×9 | 6 | 39.0 | 3.4 / 69.6 | 两侧各两条进料带 | "从 Nilaus 的设计升级"、可堆叠 |
| Green Circuits V1（fp-green-circuits-v1） | https://factorioprints.com/view/-MJs4gQp7bGSr4Vl5sBc | 2020-10-17 | 1.0.0 | A | 18:12 | 2 型 | 快 66 | 小杆 2、中杆 18 | 22×32 | 18 | 39.1 | 15.6 / 45.1 | 竖向周期 10 × 22 → 36.7（算，自动找周期） | 铜在外侧两带，铁在中间四条带的外两条，板从中间两道出 |
| Green circuit production, 2-belt（fp-green-circuit-double-belt-cable） | https://factorioprints.com/view/-L_AgnKr6Vde3caWLuxl | 2019-03-05 | 0.17.5 | B（铜线走带） | 6:4 | 2 型 | 快 22 | 小杆 12 | 9×27 | 6 | 40.5 | 2.4 / 101 | 板机每台只有一只快爪从混带取铁和线 | — |
| skylinescircuits "EG Greens 12/s"（fp-skylinescircuits-12ps） | https://factorioprints.com/view/-NoErHvWH6XoCx3KftW_ /0 | 2024-01-16 | 1.1.101 | A | 12:8 | 2 型 | 快 44 | 中杆 12 | 24×21 | 12 | 42.0 | 10.4 / 48.5 | 竖向周期 9 × 24 → 36.0（算，自动找周期） | 标签 12/s |
| Compact tileable green circuit "T1 4/s"（fp-compact-tileable-t1-am1） | https://factorioprints.com/view/-LVJtzy_0h-SDBvoZBOT | 2019-01-03 | 0.16.51 | D | 6:4 | **1 型** | 快 28 | 小杆 7 | 19×9 | 4 | 42.8 | 4.0 / 42.8 | 换 2 型机：6 板/s → 28.5，手持 1 上界 4.8 → 35.6（推算：把 JSON 里的 1 型改成 2 型重算） | 4/s；"研究爪子容量 2 级、换 2 型机得 6/s" |
| Circuits Book "Green Circuits, Tileable"（fp-circuits-book-single） | https://factorioprints.com/view/-LJfjkSpitWSxn3_nD4O /0 | 2018-08-12 | 0.16.51 | B 半边 | 3:2 | 2 型 | 快 14、长臂 4 | 中杆 3 | 11×12 | 3 | 44.0 | 3.0 / 44.0 | 族 B 的一半（只有一侧） | — |
| Early Game Green Circuits 2x 15/s（fp-early-game-2x15） | https://factorioprints.com/view/-NIx2caa7moYOsGFiXfP | 2022-12-10 | 1.1.72 | A 竖向平铺 | 46:30 | 2 型 | 快 240 | 小杆 64 | 26×80 | 45 | 46.2 | 45 / 46.2 | 竖向周期 10 × 26 → 43.3；但出料只有两条黄带 | **30/s**（"两条满黄带"）；按 30 算是 69.3 格/(板/s)，机器多建了一半 |
| Electronic circuit green（fp-electronic-circuit-green-am1） | https://factorioprints.com/view/-M4yVMiI4lS8nzRdG6po | 2020-04-15 | 0.18.18 | A | 6:4 | 1 型 | 快 22 | 小杆 9 | 21×9 | 4 | 47.3 | 4.0 / 47.3 | 换 2 型 → 31.5，手持 1 → 36.4（推算，同上） | — |
| The Circuit Book "[电路板]"（fp-circuit-book-2-1-green） | https://factorioprints.com/view/-O5tdYHBzmLLrYWeydMv /33 | 2024-09-03 / 2026-08-31 | **2.1.17** | B | 6:4 | 2 型 | 快 22 | 小杆 7 | 9×32 | 6 | 48.0 | 5.2 / 55.4 | 上下各三条铜带，族 B 加进料头 | 书 47 收藏；"汇集多位作者" |
| Modular Electronic (Green) Circuits v2 黄带（fp-modular-electronic-v2） | https://factorioprints.com/view/-LYO8oRdbFLCgn8zzhZQ /1 | 2019-02-10 / 03-02 | 0.16.51 | A 竖向平铺 | 60:40 | 2 型 | 快 320 | 小杆 120 | 30×103 | 60 | 51.5 | 60 / 51.5 | 竖向周期 10 × 30 → 50.0 | "4 道满板"、进料 4 道铁 + 每侧 3 条铜；4 道黄 = 30/s，按 30 算是 103 格/(板/s) |
| Green Circuit Production (Yellow Belt)（fp-green-circuit-yellow-belt） | https://factorioprints.com/view/-LLVitOZA1lZKUicp9kd | 2018-09-03 | 0.16.51 | B 横向平铺 | 24:16 | 2 型 | 快 96 | 小杆 42 | 37×28 | 24 | 43.2 | 19.2 / 54.0 | 横向周期 9 × 28 → 42.0（算，自动找周期） | — |

清单外但只差红带的几张（对照，算）：

| 设计（文件） | 来源 | 版本 | 族 | 线:板 | 外框 | 机器产率 | 格/(板/s) | 手持 1 | 清单外零件 | 换黄零件的障碍 |
|---|---|---|---|---|---|---|---|---|---|---|
| **Compact Green Circuits**（fp-compact-green-circuits-red） | https://factorioprints.com/view/-M6qaXABEG190PI2Psmb | 0.17.79 | C | 12:8 | 19×18 | 12 | **28.5** | 9.0 / 38.0 | 红带、红地下、红分流 | 地下带对间距 7（算），黄地下带最大 5（种子 `max_distance`）；带上流量 ≤ 12/s，按流量黄带够（推算，车道没查） |
| 同一设计的拷贝（Bored Bob 书 /9/11） | https://factorioprints.com/view/-MK838341qyh6s0EHWm2 /9/11 | 1.0.0 | C | 12:8 | 19×18 | 12 | 28.5 | 10.4 / 32.9 | 同上 | 同上 |
| Green Chip Assembly Line Segment Lv. 2（fp-green-chip-segment-lv2） | https://factorioprints.com/view/-LFfd9Ii1hOl-X3rMH4w | 0.16.51 | 小段 | 3:2 | 13×7 | 3 | 30.3 | 2.6 / 35.0 | 红带、红地下、2 只木箱 | 地下带间距 5（算），黄地下够；作者说长排要在段之间配平（声称） |
| relatively compact green circuits（fp-relatively-compact-red） | https://factorioprints.com/view/-McY_QFY-8_9NQURN_Ha | 1.1.35 | C | 24:16 | 39×19 | 24 | 30.9 | 20.8 / 35.6 | 红带、红地下、红分流 | 地下带间距 7（算） |
| Green circuit 9×22（fp-green-circuit-9x22-red） | https://factorioprints.com/view/-Ndjj08UonwQgT-0xseH | 1.1.87 | B | 6:4 | 9×22 | 6 | **33.0** | 5.4 / 36.7 | 只有红带（无地下带） | 每条带流量 ≤ 6/s，换黄带不降产率（推算） |

### 三（四）个族

**族 A：竖列镜像**（Basic green circuit、Green Circuits Design 2.0、Green Circuits V1、skylines、Early Game 2x15、Modular v2、1 型的 M4yVMi 等）。从外到内：铜带 | 爪 | 3 台线机竖排 | 爪（直插）| 2 台板机竖排 | 爪 | 中间 1–4 条竖带（进铁、出板）| 对称的另一半。一份单元 = 6 线 4 板，宽 21–30、高 9–10。组合方式：沿竖带方向平移（带子贯穿，进料带从一端进、出板带从另一端出）；左右相邻两列可以共用外侧铜带（推算）。用 2–4 条进料带（每侧一条铜，中间一两条铁）、中间 1–2 条出板带。

**族 B：横排镜像**（Green Circuits (Tilable) 2.0、Full belt Layout、Circuit Book 2.1、Yellow Belt 0.16、9×22）。从上到下：铜带 | 爪 | 3 台线机横排（9 宽）| 爪（直插）| 2 台板机 | 爪（长臂跨过近带）| 两三条横带（铁、出板）| 对称的下半。一份单元 = 9 宽 × 22–23 高、6 线 4 板。组合方式：沿横带方向平移，周期 9 格，带子贯穿；进料上下两条铜带 + 中间一条铁带，出料中间一条（推算）。单元本身 33.0–34.5 格/(板/s)，是清单内平铺后最密的稳态。

**族 C：方块**（只在红带设计里见到）。4 台板机拼成 6×6 的方块，上下各一排 3 台线机直插，方块之间是竖向的红地下带与分流器（送铁、收板），整体再上下镜像。28.5–30.9 格/(板/s)。省地方靠的是板机四面都用上：上下两面接线机，左右两面接带。代价是长地下带（间距 7）。本仓库限口版 agent 在 2/s 以上做出的也是这个形状（`kernel-inventory.md` §15："2×2 的机器围一条混带，再上下镜像"）。

**族 D：四象限**（只有 "T1 4/s"）。19×9 里放 6 线 4 板：板机两两相对放在上下两行，线机三台分在两侧与中线，中间一行横带收板。1 型机 42.8；换 2 型 28.5（推算），是清单内机器产率最密的排法，但手持 1 下只有 35.6（推算），作者自己也说要研究爪子容量才到 6/s。

另：铜线走带的设计（"2-belt"、0.15 的 "Modular Green Circuits" 539 收藏）手持 1 下很差（板机一只快爪取混带，2.4/s ÷ 4 = 0.6 板/s 一台），社区普遍用直插。

### 最密几张的样子

图例：`E` 2 型板机，`w` 2 型线机，`e` 1 型板机，`1` 1 型线机，`f` 快速爪，`i` 普通爪，`L` 长臂，`P` 小杆（木杆），`M` 中杆，`o` 灯，`U`/`u` 地下带入口/出口，`X` 分流器，`^>v<` 黄带（流向），`A}V{` 红带，`c` 箱子。由 `scratchpad` 里的渲染脚本从存下的串画，爪子不显示方向。

Basic green circuit（族 A，23×9，6 板/s，34.5，算）：铜带在最外两列，线机竖排三台，快爪直插两台板机，中间三列带进铁、出板（`>v<` 是两侧往中间 `v` 侧载，推算）：
```
^.www.....^v^.....www.^
^.www..o..^v^..o..www.^
^fwwwfEEEP^v^PEEEfwwwf^
^fwwwfEEEfuvufEEEfwwwf^
^PwwwPEEEf>v<fEEEPwwwP^
^.wwwfEEEf>v<fEEEfwww.^
^fwwwfEEEfUvUfEEEfwwwf^
^.www.EEEP^v^PEEE.www.^
^.www..o..^v^..o..www.^
```

Green Circuits (Tilable)，2.0.32（族 B，9×23，6 板/s，34.5，算）：上下铜带、线机横排、板机，中间两条横带由长臂跨带取放：
```
<<<<<<<<<
..f.Mff..
wwwwwwwww
wwwwwwwww
wwwwwwwww
..ffMff..
..EEEEEE.
..EEEEEE.
..EEEEEE.
...L..L..
...MLL...
>>>>>>>>>
<<<<<<<<<
...LffL..
..EEEEEE.
..EEEEEE.
..EEEEEE.
..ffMff..
wwwwwwwww
wwwwwwwww
wwwwwwwww
..f.Mff..
<<<<<<<<<
```

T1 4/s（族 D，19×9，1 型 4 板/s；换 2 型 6 板/s → 28.5，推算）：
```
v.111eee.vUeee111.v
Uf111eee.vPeee111fU
fP111eeefUfeee111Pf
111offffPouffffo111
111f>>v>>>v<^<<f111
111Pffff..UffffP111
uf111eeefufeee111fu
v.111eee.vPeee111.v
v.111eee.vueee111.v
```

Compact Green Circuits（族 C，红带，19×18，12 板/s，28.5，算）：
```
}}}}}}}}}}}}}}}}}}}
.fMff.ffMff.ffMff.f
.wwwwwwwwwwwwwwwwww
.wwwwwwwwwwwwwwwwww
.wwwwwwwwwwwwwwwwww
XUMffMffuXUMffMffuX
XfEEEEEEfXfEEEEEEfX
{fEEEEEEfVuEEEEEEU{
AuEEEEEEU{fEEEEEEfA
VuEEEEEEU{fEEEEEE.V
{.EEEEEEfAuEEEEEEU{
XfEEEEEEfXfEEEEEEfX
XUMffMffuXUMffMffuX
.wwwwwwwwwwwwwwwwww
.wwwwwwwwwwwwwwwwww
.wwwwwwwwwwwwwwwwww
..Mff.ffMff.ffMff.f
}}}}}}}}}}}}}}}}}}}
```

它们靠什么省地方（推算）：
- **直插**：线机与板机之间只隔一格爪子，铜线不上带。省掉铜线带，也省掉板机取铜线的那一侧。
- **镜像共用中间带**：两半板机共用中间的铁带和出板带（族 A、B），长臂爪跨过近的一条带够远的一条（族 B 的 `L`）。
- **电杆塞进爪子行**：杆子放在爪子行或线机列的空格里，不单占一行一列。
- **方块**（族 C）：板机四个面都在用，代价是长地下带。
- 机器本身占外框的比例：34.5 的两张是 45/103.5 ≈ 43%；28.5 的方块是 53%（算）。

## C. 与本仓库电路板任务的对照

只作参照（`docs/kernel-inventory.md` §15，那里的数是游戏实测的，规则是无研究、手持 1、外框包住全部、出口纯净；零件清单与本调研相同）：不限口数 4/s 108 格、8/s 216、15/s 380，即 25.3–27 格/(板/s)；限口数 4/s 144、8/s 276，即 34.5–36。社区清单内最好的 34.5（机器产率）在手持 1 下约 40（上界），所以 agent 的条带解比所见社区设计密，限口版与社区族 B 相当。社区设计普遍假设研究过爪子容量（"T1 4/s" 的作者明说），也不在意面积，口径不完全一致。

## D. 放开零件之后（对照，简写）

- 统计（算）：786 张不合清单的电路板蓝图里，3 型机 429 张、带插件塔 339 张、装插件 420 张；另 324 张同时做别的配方（红板、蓝板链）。
- 插件塔纯绿板 232 张里，线机 : 板机 = **1:1 的 167 张（72%）**、3:2 只有 18 张。最常见的排法（推算，从下面三张的渲染）：一台线机正上方一台板机、集装爪直插，这样的竖列两侧夹 3 宽的插件塔列，进出料是蓝带或地下带贯穿；整列沿竖向平移。1:1 是否在插件塔下正好平衡取决于每台机器分到的塔数与插件，种子里没有插件效果，没有算。
- 代表（声称）：Compressed Green Circuits（0.15.9，13×29，289 收藏）"一条蓝带铁 + 一条蓝带铜进、一整条绿板出"；Late Game Electric Circuit Setup 80/s（0.15.30，27×22）"22×27 出两条满蓝带"，即约 7.4 格/(板/s)（按声称算），作者说转自 Reddit https://www.reddit.com/r/factorio/comments/6p9jnx/ ；Green Circuits 2700/min（0.16.51，13×36）说基于 DaveMcW 的 UPS 优化设计（论坛 https://forums.factorio.com/viewtopic.php?t=83879 ，本机读不到）。
- 不带插件塔、放开到红/蓝带的 188 张里 2 型机 118 张，排法与 §B 的族 A、B 相同，只是单元更长（推算）。

Compressed Green Circuits 的前 16 行（`B` 插件塔，`k` 集装爪）：
```
...V....AV...
BBBV....uVBBB
BBBUowwwkVBBB
BBBckwwwfUBBB
BBBkMwwwUMBBB
BBBckEEEu{BBB
BBBufEEEkABBB
BBBVkEEEkABBB
BBBU.wwwkuBBB
BBBckwwwkUBBB
BBBkMwwwUMBBB
BBBckEEEu{BBB
BBBufEEEkABBB
BBBVkEEEkABBB
BBBV.wwwkuBBB
BBBUowwwkVBBB
```

## E. FactorioCodex

`/api/v1/blueprints?r=electronic-circuit` 共 128 条（算），多为开局书与商场；`q=circuit` 12 条。看过三条（算）：#198 "Electronic Circuit Block"（2.0.72，140×140 城市块，63 线 48 板 2 型机 + 快爪，带火车站与组合器）、#430 "Green Circuit Production"（2.0.77，480 台 3 型机 + 插件塔 + 火车）、#136 "electronic-circuit"（2.0.66，6 台 3 型机 + 插件塔）。都不在零件清单内，没有存串。

## F. 采矿阵列（简写）

统计（算）：含 ≥ 8 台电钻的蓝图 380 张（154 条记录）；只用电钻 + 带子/地下带/分流器 + 小杆/中杆、无插件的 93 张（40 条记录）。按外框算，最好的就是 **10.5 格/台**（多张），没有一张清单内的低于 10.5。

- **标准排法**（如 "Electric Mining Book / Tier 1 Medium Mining"，0.17.45，7×18、12 台，10.5 算；"Miner and smelter book / Miners"，2.0.77，7×12、8 台，10.5 算）：两排钻机朝中间一条带出矿，电杆放在带子那一列上，带子用一对地下带绕过电杆。宽 7，每 6 行 4 台。本仓库采矿任务的 agent 解也是 10.5（315 格 / 30 台，`kernel-inventory.md` §15）。
  ```
  DDDvDDD
  DDDUDDD
  DDD.DDD
  DDDPDDD
  DDDuDDD
  DDDvDDD
  ```
- **更密的：SUPER COMPACT tileable mining blueprint**（fp-mining-super-compact，https://factorioprints.com/view/-L0AA-VH9GlXbgWAffhU ，创建 2017-12-12，串的版本字段为 0，1,168 收藏，是 `entity=electric-mining-drill` 里收藏最多的）。作者："3 台钻机、2 个地下带、1 根电杆的镶嵌"（声称）。机理（推算）：出矿带是一串首尾相接的地下带对，每 6 行露出一对出口/入口；钻机压在地下带的隐藏段上方，东西朝向的两台和下一层朝北的一台都把矿放到露出的那两格上；每 3 行一层，相邻两层错开 5 列。每 10 列 × 6 行放 6 台钻机，**稳态 10.0 格/台**；这张 22×21 的样张外框是 11.0（42 台，算，边缘参差）。串里用的是蓝地下带，但每对入口到出口的距离是 5（算），黄地下带的 `max_distance` 也是 5（种子），换黄应当够（推算）。一条出矿列每 6 行收 3 台的矿，即每行 0.25 矿/s，60 行就满一条黄带（推算，按种子钻机 0.5 矿/s）。
  ```
  DDDMDDDDDDDDDMDDDDDD..
  DDDUDDDDDDDDDUDDDDDD..
  DDDuDDDDDDDDDuDDDDDD..
  ..DDDDDDMDDDDDDDDDMDDD
  ..DDDDDDUDDDDDDDDDUDDD
  ..DDDDDDuDDDDDDDDDuDDD
  DDDMDDDDDDDDDMDDDDDD..
  DDDUDDDDDDDDDUDDDDDD..
  DDDuDDDDDDDDDuDDDDDD..
  ```
- 按"钻机覆盖范围"算低于 10.5 的另外几张都用了清单外的东西：钻机直接往车皮里放（"Direct Mining to 8 wagons"，3×54 里 16 台，10.1）、往箱子里放让机器人收（"Bot Mining Array"，10.45）、带插件或蓝带的大矿区（10.3–10.4，主要是边缘效应）。

## 未核实

- 所有产率都没有实测；"手持 1 产率"不知道每只爪子搬什么，是上界。带子容量只在声称与我读出的几张里核对过（Early Game 2x15、Modular v2 的实际产率受出料/进料带限制，表里的机器产率高估）。
- 0.15–1.1 的串导入 2.1.23 是否原样可用；SUPER COMPACT 的版本字段为 0（很早的格式），能否导入没核对。
- 族 A–D 的带子用途、侧载方向、车道分配都是从 ASCII 推的；"共用外侧铜带 → 33.0"、"换 2 型 → 28.5"、"换黄地下带"都是推算，没有拼起来验证。
- 插件塔 1:1 是否平衡；Late Game 80/s 等声称产率。
- 只抓了标题命中关键词的记录；整本基地书里的电路板阵列、FactorioCodex 其余 125 条、factoriobin（无搜索）、论坛与 Reddit（封锁/超时）都没覆盖。
