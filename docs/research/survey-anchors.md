# 调研：中转站 / 缓冲 / 锚点的社区形态

调研局限：WebSearch 对社区站（Factorio Prints、factorio.school、Reddit）只返回论坛与转载片段；wiki 部分页面 404。凡无来源支撑的数字见末节。

## 一句话结论
社区把"从线上取料"几乎都做成**带子上的分流器抽头（优先级/过滤）**，箱子缓冲只用于"产出端限格、削峰"，不是通用中转；接口约定在社区里是**"一进一出 + 留间距 + 蓝图名/图标"**的软约定，没有可机读的口标准，所以锚点单元的口契约（位置/朝向/物料/速率）要自己定。

## 形态清单

### 1. 分流器优先级抽头（最主流）
- 实体/科技：分流器（Logistics，黄带 15 items/s，基础分流器）。输入优先：先取优先输入，空隙才取另一路；输出优先：先填优先出口，满了才溢到另一路。
- 做法：总线一股经分流器分出，优先侧去支线，另一侧继续主线。代价：上游抽头会吃光，下游缺料（wiki 明说，解法是加产能）。
- 注意：分流器保持物品所在车道；官方论坛有"输入优先在刚接上时会漏出次路几个物品"的开发者回复（视为预期行为）。
- 尺寸：1x2（一格宽两带）。无吞吐上限问题（=带速）。
- 来源：https://wiki.factorio.com/Splitter 、https://wiki.factorio.com/Belt_transport_system 、https://wiki.factorio.com/Tutorial:Main_bus 、https://forums.factorio.com/viewtopic.php?p=592358

### 2. 分流器过滤抽头
- 过滤槽设物品后替换输出优先滑块：匹配物品走指定出口，其余走另一出口；输入优先仍可单独设。适合混合带（sushi / 双物料）上按物料取。2.0 前（0.16.17）已有，早期可用。
- 来源：https://wiki.factorio.com/Belt_transport_system

### 3. 地下带穿越 + 抽头
- Reddit 经验：用地下带钻到目标带再接优先分流器，所有带抽完后把总线"压"到单侧车道。黄地下带最长 4 格间距（wiki 表述为 4/6/8 对应三档带）。用于避开与其他带交叉。总线规范建议每 4 条带留 2 空格供地下带冒出。
- 来源：https://wiki.factorio.com/Tutorial:Main_bus 、https://wiki.factorio.com/Belt_transport_system

### 4. 非优先均分抽头
- 每级分流器均分，各带小份额；适合 2 宽/4 宽总线。吞吐不保证，早期够用但抽取量难控。
- 来源：https://wiki.factorio.com/Tutorial:Main_bus

### 5. 带子平衡器
- 用于多带合并/拆分、车道平衡（分流器一出口横接到另一带侧面可 50/50 分车道）。总线抽头后通常不必平衡（wiki），超大平衡器有吞吐限制。体积大，对"小锚点"不适合。
- 来源：https://forums.factorio.com/viewtopic.php?p=322308 、https://wiki.factorio.com/Tutorial:Main_bus

### 6. 箱子缓冲（产出端限格）
- 实体：木/铁/钢箱（wiki 对木箱写 16 格；铁/钢箱格数待核对）+ 爪子上下料。吞吐 = 爪子摆臂速度（基础爪 302°/s，wiki），不是带速。
- 论坛常见用法：产出到箱子并限制箱子格数，使"贪婪产线只占用有限时间"再让位，作为优先级手段；或"分拣箱内该物料少于 200 才放上带"。
- 反对/风险：缓冲掩盖产能短缺（箱满前看不出缺料）；爪子成为瓶颈；箱子需限格否则吃光材料。
- 来源：https://forums.factorio.com/viewtopic.php?p=468548 、https://wiki.factorio.com/Wooden_chest 、https://wiki.factorio.com/Inserter
- 2.x 限格：wiki 木箱页未写；通过箱子界面的红叉（bar）限制，待核对。

### 7. 2.0 堆叠爪 / 带容量
- 堆叠爪是 Space Age 独占（2.0.7 引入，需"Stack inserter"科技），**早期站不可用**；所有爪子 2.0.7 起带过滤选项（基础游戏，可用于箱子出口按物料取）。
- 来源：https://wiki.factorio.com/Stack_inserter 、https://wiki.factorio.com/Inserter
- 另 2.0.67 分流器可接电路网络（可读/控）。来源：https://wiki.factorio.com/Splitter

## 接口标注惯例
- 蓝图本身：命名 + 最多 4 个图标 + 蓝图书分层（wiki Blueprint 页）；2.0.7 加了蓝图参数化。
- 城市街区（city block）/Nilaus Base-in-a-Book：以"街区网格 + 标准进出口位置（一进左一出右）"规范接口，靠网格对齐而非每块标注；Nilaus 的原则是易复制的块结构。来源（二手）：https://nilaus.atlassian.net/wiki/spaces/PM/pages/2874998785/Factorio+Self-Expanding+Base 、https://forums.factorio.com/viewtopic.php?p=371816
- 总线规范：组内最多两种物料，侧向留 6–10 格扩展间距（wiki Main bus）。
- 社区没有输入/输出的机读标注；惯例靠蓝图名、图标、对齐网格（snap-to-grid / absolute grid，本次未在来源核实细节）。

## 对本项目"锚点单元"的建议
1. **主形态用优先分流器抽头**：早期科技即可、吞吐=带速、尺寸最小。依据：形态 1，wiki 与社区一致。
2. **锚点单元的口契约显式带"取料策略"**（输入优先/输出优先/过滤）：这是社区靠人脑理解的部分，要进契约。依据：形态 1–2。
3. **混合带用分流器过滤**，不为每种物料开箱。依据：形态 2。
4. **箱子中转只做可选变体**：箱+上下料爪，限格数（红叉 bar），契约写明吞吐=爪速、有缓冲时延；默认不用。依据：形态 6 的反对意见。
5. **口留穿越余量**：抽头点前后留地下带出入空间（每 4 带 2 格）和扩展间距，让新消费者能接入而不改旧站。依据：形态 3、Main bus 规范。
6. **抽头必须声明"会饿死下游"**：用优先级抽头时契约里记录上游产能 ≥ 所有抽头需求之和，由求解器校验。依据：wiki Main bus 的明确警告。

## 未核实项（待实机核对（2.1.23））
- 铁箱 32 格、钢箱 48 格（凭记忆）；箱子红叉限格在 2.x 的具体操作与 API 字段（bar）。
- 黄地下带最大间距 4（wiki 表述不明确对应哪档带，凭记忆为黄=4）。
- 黄分流器 15/s、快速爪/长臂爪摆臂速度与实际每秒搬运数。
- 分流器过滤/优先级的蓝图字段名与读回。
- snap-to-grid / absolute grid 的行为与 factorio.school、Factorio Prints 的具体蓝图实例（本次未取到页面）。
- "分流器输入优先刚接上时漏出"的具体数量。
