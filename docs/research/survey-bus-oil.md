# 调研：早期总线 / 红绿瓶布局 / 基础炼油（2026-11-09）

只读调研，来源以 WebFetch/WebSearch 实取为准；未取到的单列在末尾。工具限制：未取到 factorio.school、Factorio Prints、Nilaus、KatherineOfSky 的页面内容，第 2、3 节主要靠 wiki 与论坛搜索摘要，较薄。

## 一句话结论
总线方向社区公认"看个人习惯"，取料侧差别确实小；真正有影响的是模块与上下游的相对位置、地下带/交叉所需的留空。石油在 2.x 起始区域内不会生成，必须走远路；2.0 的流体是"整段瞬时可用 + 区域范围上限"，所以管道长短不再是流量问题，而是"段不能超过范围"的硬约束，需要泵断开。

## 总线与取料惯例
- 方向：wiki Tutorial:Main bus："Horizontal or vertical is a matter of preference"（取决于你怎么处理从总线分出的产线，以及显示器形状）。拐角很少，通常只在遇到湖泊时才需要。（[wiki](https://wiki.factorio.com/Tutorial:Main_bus)）
- 取料：用分流器（splitter）分出支线；0.16 起分流器有优先级，可让右侧带子先被取用；不带优先级的分出会均摊各带各道。4 宽总线中间分出一组只能给两侧各半条带，"取两条带不等于两条带的产出"。分出后通常不必再加车道平衡器。
- 早期内容：铁（多条，常为 4 的倍数，配合地下带长度）、铜（总量与铁相当）、钢；之后加齿轮、电路板。铜线等常在现场做，不上总线。
- 间距：每 4 条带留约 2 格空位给地下带出入口/交叉；相邻产线之间留 3–10 格。可用蓝图虚影预留"假车道"。
- 反例（朝向/位置有影响的情况）：wiki 只明确提到湖泊逼出拐角、总线过宽难管理；其余"朝向重要"的反例（如炉排与矿的相对位置）wiki 没写，属本项目自己的观察，社区共识未查到。

## 红绿瓶布局惯例
- 红瓶：1 个齿轮机可喂约 10 台红瓶机（红瓶 5 s、齿轮 0.5 s，同级机器）；论坛有人实测只能到 8，限制来自爪子/带吞吐，另有说 12。（[论坛搜索结果](https://forums.factorio.com/forum/viewtopic.php?p=119542)）直插（DI）被认为比比例更重要，因为避开带子瓶颈。
- 实验室比例：论坛说法 5 红 : 6 绿 : 12 蓝（机器数，二手）；"只要红绿够喂满实验室就无所谓比例"。
- 绿瓶：爪子+传送带+齿轮（需要一个 inserter 和一条 belt），经典排法有多种，本次没有取到具体蓝图链接与尺寸；可参考 [mbrp 绿瓶布局汇总](https://data.mbrp.com/?p=14464)、论坛 [Very early r/g science factories](https://forums.factorio.com/viewtopic.php?p=237999)（均未打开细读）。
- 镜像成对 / 朝向标注 / 直插链 vs 总线取料的取舍：**未查到可引用来源**。常识上直插链省带子、总线取料易扩展，见"未核实项"。

## 旋转/镜像/网格经验
- 本次没有取到攻略原文说"把模块转一下/镜像以少走带子"，也没取到蓝图书 absolute grid 的官方描述。以下只是推断，见未核实项。
- 可引用的相关事实：总线类设计强调为地下带出入口留空位、模块间留 3–10 格（见上），说明模块边界到总线的"端口留空"比朝向本身更重要。

## 基础炼油起手与 2.0 流体规则
- 配方（[wiki Oil processing](https://wiki.factorio.com/Oil_processing)）：basic oil processing 输入 100 原油，输出 45 石油气，5 秒，炼油厂。抽油机产量该页只说 "Pumpjacks produce a certain amount of Crude oil per second"（看面板），无固定数；wiki 此页也未给塑料/硫酸的化工厂比例。
- 标准步骤（常识，来源未核实）：研究 oil processing → 在油田放抽油机并管到炼油厂 → 石油气接化工厂做塑料（需煤）/硫（需水，再做硫酸要铁板）→ 产物上带或进箱。
- 2.0 流体（wiki [Fluid system](https://wiki.factorio.com/Fluid_system)）：
  - "The fluid within a single pipeline segment has no limit on its flow within that segment."
  - 范围上限："spreading outside a 320×320 tiles or 10×10 chunk area"，超过则流动停止，要用 "a pump" 断开；过长时覆盖层变红。
  - "theoretical maximum throughput limit of 6000 fluid per second (100 fluid per tick)" 针对每个输入/输出连接，实际约 4200/s，按输入/输出评估而非按机器。
  - 地下管只在两个相对方向连接；普通管四向。
- FFF #416（[原文](https://www.factorio.com/blog/post/fff-416)）："Pipes, underground pipes, and storage tanks are merged into fluid 'segments'."；"Machines can push fluid into a segment at an unlimited rate"，"can pull from a segment at a rate proportional to how full the segment is"；"Longer pipelines have higher throughput, but take longer to fully empty."；流体不再沿管线传播，推入的流体在段内任何点立即可用。
- FFF #430（[原文](https://www.factorio.com/blog/post/fff-430)）："Pipelines are constrained to a 250x250 tile area."；"Exceeding this limit will cause all flow through the pipeline to cease."；泵可断开管线，泵改为 1200/s。
- **冲突**：FFF 写 250x250，当前 wiki 写 320×320 / 10×10 区块。可能是后续版本调整，也可能是 wiki 表述不同；2.1.23 的实际值待实机核对。对规划的含义：一段连续管网（含机器、储罐）的外接范围必须小于该值，否则要加泵分段。
- 管线与带子交叉：用地下管/地下带；wiki 本次未取到专门条目。

## 原油的地图分布
- wiki [Map generator](https://wiki.factorio.com/Map_generator)："Uranium ore and crude oil do not spawn in the starting area."；起始区固定大小，保证煤、铁、铜、石至少各一块；起始区外资源富集度随离起始区距离增加。
- 具体距离 wiki 没写。社区经验（[Steam 讨论搜索结果](https://steamcommunity.com/app/427520/discussions/0/1480982971168999922)等，多为 2016–2018 与一条 2024 Reddit）：首个油田有时很远，常用火车带流体车厢或建前哨；油田常在虫巢后；调大起始区会更远。注意这些帖子年代较早，2.x 未单独核对，但 wiki 当前条文仍写不在起始区生成。
- 启示：真实地图上油田与基地之间不存在"几十格内"的假设，管道/火车/就地化工是三选一。

## 对本项目下一阶段的建议
1. 放置时的旋转/镜像：把 (朝向×镜像) 当成可枚举的变体（8 种，或只用 4 种旋转），按路由硬指标（总带长、拐弯数、交叉数）排序，而不是靠经验法则；社区资料没有可借的规则，生成器自己的数据更有说服力。
2. 优先把"炉排—矿—链"相对位置放进变体空间，链的输入侧（左/右）只作低优先级，符合现有观察。
3. 为每个模块声明端口留空（地下带出入口 2 格、模块间 3–10 格），作为放置的软约束，参考总线惯例。
4. 石油段：先把"远油田"当成一类场景，选项为 (a) 原地炼油 + 固体产物（塑料/硫）用带或箱运出，(b) 长管道。(a) 避开管网范围上限。
5. 流体网络建模：每个连通管网记录外接范围，超过 250（保守）则必须插泵；上限值做成种子数据、实机核对后再定，不在代码里写死。
6. 先做基础炼油（只出石油气）：配方数字全部从种子取（100→45/5 s），比例由求解器算，不引入手抄的 "20:5:17" 之类高级炼油数。

## 未核实项（待实机核对（2.1.23））
- 管线范围上限是 250×250 还是 320×320（两个官方来源冲突）；是否按外接框、是否含机器/储罐。
- 泵的流量 1200/s 及品质加成；每连接 6000/s、实际约 4200/s 在 2.1.23 的值。
- 抽油机每秒产量、起始产量与枯竭曲线；基础炼油在本项目 mod 组合（含 space-age）下的配方是否与 vanilla 一致。
- 塑料/硫/硫酸化工厂配比与炼油厂:化工厂比例（凭记忆，来源没看到）。
- 红瓶 1:10 的齿轮比例（论坛有 8/10/12 三种说法）；绿瓶经典排法尺寸与蓝图链接；5:6:12 的实验室比例。
- 社区蓝图是否成对提供镜像版、如何标注朝向；蓝图书 snap-to-grid / absolute grid 的用法（本次未取到）。
- "总线取料侧差别不大"社区是否明确认同：只有 wiki"方向看偏好"一句，其余是推断。
- 2.x 起始区外油田的典型距离：只有轶事。
