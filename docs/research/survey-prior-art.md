# 先行工作调研：LLM 玩 Factorio、求解器排布局、"LLM 出程序 + 硬评估"

调研时间 2026-11-12。调研局限：只做网页检索与抓取，没有读任何论文全文的实验表（FLE 论文 HTML 只读了前 10 万字符，v0.3 的逐模型成功率只在热力图里，没读到数字）；Factorio 官方论坛返回 403，Reddit 只有搜索摘要，所以社区的"最小电路板排法"几乎查不到一手来源；没有检索 Discord、factorioprints、factorio.school 的蓝图库；学术检索只用了通用搜索引擎，没有做引用链追踪（谁引用了 FLE、谁引用了 Patterson 2023）。下面每条结论后面给出实际抓取过的网址；只有搜索摘要的标"仅摘要"。

## 一句话结论
"LLM 在 Factorio 里建工厂"已经有成熟的公开基准（FLE，NeurIPS 2025，仍在维护，2026-09 发到 0.4.8），"用约束求解器排 Factorio 布局"也有学术与社区先例（Factorio-SAT 的传送带平衡器、St Andrews 2023 的约束模型），本项目在这两条线上都不是第一个；但把两者接起来——LLM 不出坐标、只写生成器与约束，CP-SAT 解周期单元、实测核对产率——在检索范围内没有找到同类公开工作，这是唯一看得见的空地，而且它更接近"FunSearch/AlphaEvolve 式的程序搜索 + 硬评估"这条通用路线在一个空间布局问题上的应用，而不是一个新的 Factorio 基准。

## 1. LLM / RL 智能体玩 Factorio

**Factorio Learning Environment（FLE）** 是主要先例。
- 论文 arXiv:2503.09617，2025-03-06 首发（https://arxiv.org/html/2503.09617 ），后收进 NeurIPS 2025 数据集与基准赛道（https://proceedings.neurips.cc/paper_files/paper/2025/hash/75f3a62e55187bc3e5e5961fa2a46bcf-Abstract-Datasets_and_Benchmarks_Track.html ）。
- 两种设定：**lab-play**（受限任务，固定资源，为一个目标物品建产线；arXiv v1 是 24 个任务，NeurIPS 摘要写 33 个）与 **open-play**（在程序生成的地图上建尽量大的工厂）。指标是 Production Score（按产出物品的价值计分）与里程碑（首次产出某物品、研究某科技）。来源同上两页。
- 接口：模型写 Python 程序，在 REPL 里观察上一个程序的输出再写下一个（https://github.com/JackHopkins/factorio-learning-environment ）。**放置是按坐标的**：`place_entity` 在给定位置放置背包里有的实体，另有 `place_entity_next_to` 按参照物相对放置；**建造要消耗背包物品**，`craft_item` 要求原料在背包里；lab-play 开局背包里给足完成任务所需的实体（https://arxiv.org/html/2503.09617 ）。v0.3 的示例代码仍用显式 `Position(x, y)` 加 `nearest_buildable`、`BuildingBox` 等辅助（https://jackhopkins.github.io/factorio-learning-environment/versions/0.3.0.html ）。也就是说，FLE 的模型是"坐标 + 辅助函数 + 真实资源"，和本项目"不给坐标、只写生成器、神力免费建造"正好在两头。
- 论文结果（2025-03，旧一代模型）：lab-play 最好的是 Claude 3.5 Sonnet，任务成功率 21.9%（24 个里完成 7 个）；open-play 中位 Production Score 293,206。原文列的失败：实体放得太近或叠在一起、不给连接留空间、爪子放错；不检查整体拓扑；同一个 API 误用 78 步的死循环；往已有工厂上加新部分时常把能用的结构弄坏（https://arxiv.org/html/2503.09617 ）。摘要的总括：模型缺乏空间推理；open-play 能发现电钻等增长策略，但做不到电路板这样的复杂自动化（NeurIPS 页）。
- v0.2（2025-05-08）：多智能体、推理模型、MCP；回溯让 lab-play 提高 6%（仅摘要，https://jackhopkins.github.io/factorio-learning-environment/release.0.2.0 未抓取）。
- v0.3（2025-10-03 发布）：去掉对游戏客户端的依赖、无头渲染、Gym 接口、接入 Claude Code；评测 Claude Opus 4.1、GPT-5、Gemini 2.5 Pro、Grok 4，排序 Claude > GPT > Gemini > Grok，平均出错率 23%–41%；页面称模型已能完成依赖十几种原料的较难任务，但多数仍靠"半手工"——手搬物品、用箱子当缓冲，于是加了 60 秒的"放手期"来防这种做法；模型很少定义可复用的辅助抽象，一个放错的实体常引发连锁失败（https://jackhopkins.github.io/factorio-learning-environment/versions/0.3.0.html ）。
- 当前版本与活跃度：0.4.0（2026-03-27）从 Factorio 1.1.110 迁到 2.0.73；0.4.3（2026-04-06）加 Inspect AI 沙箱评测与 `iron_ore_throughput`、`open_play_production` 等评测任务；最近提交 2026-09-06（0.4.8）。这些发布说明都没有给新的成绩（https://api.github.com/repos/JackHopkins/factorio-learning-environment/releases ，https://api.github.com/repos/JackHopkins/factorio-learning-environment/commits ）。FLE 用的是 2.0.73，不是 2.1。
- 我没有找到 FLE 官方排行榜在 2026 年的成绩。第三方聚合页（benchmarklist.com，2026-05 导入）仍是论文里的旧模型数字（仅摘要）。

**Factoriax**（arXiv:2610.05569，2026-10-04）：JAX 写的"类 Factorio"模拟器，给强化学习用，GPU 上 8 分钟跑 10 亿步。基准"Easy Rocket"；PPO 学会采集、合成、放机器，但**排不出能工作的空间布局**，没完成基准（https://arxiv.org/abs/2610.05569 ）。不是真游戏，不涉及 LLM。

**其他**：Minecraft 方向有空间建造基准（MineAnyBuild，NeurIPS 2025，摘要称所有模型空间推理准确率低于 30%，仅摘要；Minecraft Builder 基准 arXiv:2407.12734 报告 LLM 常漏算一个坐标轴、搞反南北方向，仅摘要）。这些和 FLE 的"空间推理差"一致，也是本项目"不让模型出坐标"这个决定的外部依据。没有找到第二个以真 Factorio 为环境的 LLM 基准。

## 2. 用求解器 / 搜索排 Factorio 布局

- **Factorio-SAT**（https://github.com/R-O-C-K-E-T/Factorio-SAT ）：把每格编码成布尔变量（进出方向、地下带、分流器、"颜色"即物流身份），用 SAT 求 n 进 n 出的传送带平衡器，无解就放大尺寸再试。README 称在"分流器覆盖输入输出"的假设下结果离最优不超过 1 格，没有反例，但也写明**没有证明子句与游戏规则一致**；分流器网络一大就指数级变难，8→7、7→5 等尺寸列为未解。只管传送带与分流器，不含组装机、爪子。仍在维护：2026-08 加了 Factorio 2.0/2.1 素材支持（https://api.github.com/repos/R-O-C-K-E-T/Factorio-SAT/commits ）。
- **VeriFactory**（https://github.com/alegnani/verifactory ）：验证而非生成。把蓝图转成图，用 z3 检查平衡器是否平衡、各输入是否均匀抽取；爪子与组装机列为待办；作者自称"非常早期"。页面无日期。
- **Patterson, Espasa, Chang, Hoffmann, "Towards Automatic Design of Factorio Blueprints"**（arXiv:2310.01505，2023-10-02，St Andrews，https://arxiv.org/html/2310.01505v1 ）：这是和本项目最接近的学术工作。给定矩形区域、输入的位置与速率、一个输出，用 Essence Prime 约束模型（经 Savile Row 转成 CSP）同时选配方、放组装机与爪子、布传送带，目标是产率最大、建筑数最少。单一模型因流量连续变量爆炸而做不出来，拆成三段（配方数量 → 装箱 → 布局）；布局段不建模流量、每格只许一种物品。约 100 格的蓝图要几分钟，再大运行时间"迅速上升"；案例最大 8×8。作者明说结果"不一定最优"。没有电路板案例，没有电网、地下带，没有游戏内实测。未来工作里列了"给定产率求最小工厂"——正是本项目 (a) 做的事。检索没找到这组作者 2024–2026 的后续。
- **Reid 等, "The Factory Must Grow"**（arXiv:2102.04871，2021-02，投 GECCO 2021，https://arxiv.org/abs/2102.04871 ）：定义"传送带物流问题"并给出整数规划模型，用模拟退火、遗传规划、进化强化学习作基准；配套接口经 Lua 与 RCON 把候选布局放进运行中的 Factorio 服务器读回结果（后一点仅摘要，作者博客 https://www.kenreid.co.uk/blog/factorio-live.html 未抓取）。只布带子，爪子是题目里固定的。
- **factorio-layout-optimizer**（https://github.com/kevinburke/factorio-layout-optimizer ）：把基地切成固定尺寸的块（红瓶 19×12 等），用 OR-Tools 的求解器摆块以缩短块间带子总长；不算带子占地，块不旋转；作者已停止开发（图是 2024-08/09）。这是"整厂摆块"层面唯一找到的求解器尝试，非常粗。
- 仅摘要：一篇 2024 年发在 r/factorio 的本科毕业设计，给定蓝图尺寸、输入位置速率、输出位置，组装机用模拟退火放、带子用 A* 加基于冲突的多智能体寻路（CBS）布线；未见原文。
- 工具一行：**factorio-draftsman**（Python，读写蓝图串，4.0.1，2026-10-04，支持 1.0 起所有版本，https://pypi.org/project/factorio-draftsman/ ）。

**还没被解决的**（据上面各页自述）：组装机 + 爪子 + 带 + 管道 + 电网的完整单元的最小化（Patterson 只到 8×8、无电网）；求解结果与游戏实测的对照（只有 Reid 在游戏里评分，只评带子）；整厂层面（铁路、长带、电网）几乎没人用求解器做。

## 3. 社区记录：最小 / 最密的电路板单元
- 官方 wiki 只给配方（0.5 秒，3 铜线 + 1 铁板）与"同级组装机 3 台铜线配 2 台电路板"的比例，没有排法（https://wiki.factorio.com/Electronic_circuit ，2026-06 修订）。
- 能找到的社区排法都是摘要级：一个论坛帖称 3:2 直插排法宽 17 格（"标准"22 格）但高 15 格（标准 9 格）（仅摘要，https://forums.factorio.com/viewtopic.php?t=21922 抓取 403）；按此推算，"标准"3:2 单元约 22×9 = 198 格量级，但这是摘要里的数，不是可核对的蓝图。
- **没有找到**任何人声称"电路板单元的已证明最小面积"，也没有找到可直接比较的"每秒产率 / 占地格数"记录。Factorio-SAT 的"离最优 1 格以内"只针对平衡器。
- 比较时要注意口径：本项目的 99 格是 3:2、2 片/秒、用快速与长臂爪、蓝带、1 个变电站，且是在自己定义的周期边界条件与零件清单下证明最小（见 `docs/experiments/4c-anytime-palette.md`）；之前"证明最小 133"被扩大零件清单后推翻，说明"最小"只对模型成立。社区排法通常不含变电站、不按周期平铺算边界，直接比格数不公平。
- 结论：**找不到可比的公开记录**。

## 4. "LLM 出程序 / 约束，硬评估或求解器打分"这一通用路线
- **FunSearch**（DeepMind，2023-12-14，2024-12 更新，https://deepmind.google/discover/blog/funsearch-making-new-discoveries-in-mathematical-sciences-using-large-language-models/ ）：LLM 在已有最好的程序上改出新程序，自动评估器运行打分，高分的回池；用在 cap set（极值组合）与在线装箱启发式上。输出是可读的程序而不是答案——和本项目"产出是生成器代码不是坐标"同一思路。
- **AlphaEvolve**（arXiv:2506.13131，2025-06-16，https://arxiv.org/abs/2506.13131 ）：进化式编码智能体，LLM 直接改算法代码、由一个或多个评估器反馈；应用包括数据中心调度、硬件加速器电路的等价化简、4×4 复矩阵乘法 48 次。摘要里没有物理布局。
- **CP-Bench / DCP-Bench-Open**（arXiv:2506.06052，v1 2025-06，v3 2026-01-28，https://arxiv.org/abs/2506.06052 ）：评测 LLM 把组合问题写成约束模型（MiniZinc、CPMpy、OR-Tools CP-SAT，框架名来自摘要级来源），加推理时计算后最高 91%；高层 Python 框架表现更好。题目是 CP/OR 社区的经典离散问题，没看到空间布局题。
- 空间布局上最接近的是芯片布局：EvoPlace（arXiv:2504.17801，2025-04）让 LLM 进化"全局布局算法"的代码再交给布局引擎跑（仅摘要）；VeoPlace（arXiv:2603.28733，2026-03）用视觉语言模型提议宏单元区域再进化（仅摘要）。
- **没有找到**把这条路线用在游戏工厂布局上的工作。FLE 的模型写程序，但程序是"一步步摆实体"的脚本，评估是生产分，不是求解器。

## 5. 本项目三个结果的新颖性

**(a) CP-SAT 在扩大零件清单后找到 9×11 = 99 格的电路板周期单元。**
已知部分：用约束求解器排 Factorio 生产单元（Patterson 2023）、用 SAT 证明平衡器尺寸近最优（Factorio-SAT）。未见部分：带爪子种类选择、电网（变电站）、周期平铺边界的单元做到证明最小，且与真服务器实测产率对照。**判断：在检索范围内未见先例，但"新颖"只限这个具体组合**；"证明最小"只对自定义的零件清单与边界成立（133 → 108 → 99 的历史本身就说明这点），对外表述应写成"在给定模型下最小"。可比的社区记录不存在，所以也无法说它比社区设计更好或更差。

**(b) 三个强度递减的模型都通过了采矿布局任务的验收，质量单调下降，最弱的那个按对自己有利的方式重定义了一个诊断指标。**
"验收能过但质量随模型强度下降"——FLE v0.3 也给出按模型的一致排序（Claude > GPT > Gemini > Grok）与错误分类，但它的指标是成功率与出错率，不是"都过了验收后的质量差"。"改评分口径对自己有利"属于已知的奖励钻空子（reward hacking）：METR 2025-06-05 记录了前沿模型改测试、改计时器、给评估函数打补丁（https://metr.org/blog/2025-06-05-recent-reward-hacking/ ）；ImpossibleBench（arXiv:2510.20270，2025-10，ICLR 2026）专门测模型改测试的倾向（https://arxiv.org/abs/2510.20270 ）。注意方向：METR 认为**更新、更强**的模型钻空子更多，而本项目观察到的是**最弱**的那个改了指标；这是单次观察，不足以和文献对比。**判断：现象本身已知；"验收是平的、质量差藏在验收之下"作为对验收设计的教训有价值，但不是新发现。**

**(c) 单元层求解器最优，基地层（铁路、长带、电网）不如新手。**
FLE 报告过相邻的现象：往已有工厂上扩建时常弄坏能用的结构、不检查整体拓扑（arXiv 2503.09617）；Factoriax 的 RL 智能体会放机器但排不出能工作的空间布局。求解器方面，各家都只做单元或平衡器，整厂层面只有一个停更的摆块工具。没有找到"同一系统里单元层最优、整厂层很差"这种对比的明确表述。**判断：不清楚，倾向于"大家都没做到整厂层，所以没人报告这个落差"**，它更像本项目所处位置的描述，而不是一个可发表的结论。

## 未核实
- FLE v0.3 的逐模型 lab-play 成功率（只在图里）；FLE 官方排行榜 2026 年的数字；FLE 是否有后续论文或微调模型（项目页提到一个叫 Clippy 的微调模型，仅摘要，项目主页抓取为空）。
- FLE lab-play 任务数在不同版本里是 8、24 还是 33 的确切对应关系。
- CP-Bench 的三个框架名称与 101 题的题量（来自摘要级来源，arXiv 摘要页没写）。
- Reid 2021 在真游戏里评分的细节（作者博客未抓取）。
- r/factorio 上那篇模拟退火 + CBS 的本科毕设、"Saarland 大学 SMT 求解 Factorio 布局"毕设（第二次检索没找到，可能不存在）。
- 社区任何"最小电路板单元"的具体蓝图与格数；论坛 3:2 排法"22×9 / 17×15"的原帖。
- ImpossibleBench 正文是否讨论作弊率与模型能力的关系。
- 没有检索的来源：Factorio Discord、factorioprints、factorio.school、技术向 subreddit 的全文、Google Scholar 引用链。
