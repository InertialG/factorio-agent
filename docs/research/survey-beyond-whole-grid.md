# 先行工作调研：越过"整格模型"那堵墙——分解、表示、结构搜索，以及 LLM 在其中的位置

调研时间 2026-11-16。调研局限：只做网页检索与抓取，没有做引用链追踪。来源分三档，每条后面标出：**正文**（读到了论文正文或表）、**摘要页**（只读到 arXiv/会议的摘要页，没有表里的数字）、**仅摘要**（只看到搜索引擎摘要，没抓到原文）。PDF 走本地 pypdf 抽文字，只读不执行。`survey-prior-art.md` §2、§4 已列的工作（Factorio-SAT、Patterson 2023、Reid 2021、FunSearch、AlphaEvolve、CP-Bench、EvoPlace）这里只在需要对照时提一句。检索词全部用的通用词。

## 一句话结论
在检索到的各个领域里，越过"精确整格模型"那堵墙，靠的都是人选定的表示或分解：设施布局的序列对与行布局，芯片的解析布局加合法化，装置布局的"先放设备、再布管"，分层装箱的逻辑 Benders。精确模型在这些领域的规模上限和本项目撞到的同一个量级：十几到二十个矩形，带布线的联合模型约 8 根管。"让结构本身成为搜索变量"的工作很少：遗传编程出草图、SMT 填洞；MAP-Elites 产数据、LLM 出草案、WFC 补全。LLM 在其中位置最清楚、也最有证据的一类，是提出"可能丢解、但让求解变快的附加约束"（streamliner），再由求解器在实例上实测筛选。项目里的"族"正是这种东西。检索范围内**没有找到** LLM 给 CP-SAT 设计邻域、或替模型推导 Benders/列生成分解的工作。

## 1. 别的领域怎样越过精确模型的墙

"结构谁给"一列是本调研的判别点：人 = 表示或分解由人设计；搜索 = 由算法在结构空间里搜出；LLM = 由语言模型提出。

| 类别 | 代表作与读到的规模 | 最优性 | 结构谁给 |
|---|---|---|---|
| 不等面积设施布局（精确 MILP） | Huchette、Dey、Vielma 的楼层布局 MILP（序列对等表述 + 新不等式）：基准 9–20 个矩形，CPLEX 每次限 4 h，部分实例内存溢出；文中说芯片设计要的大规模"超出现有精确方法"。**正文** https://ar5iv.labs.arxiv.org/html/1602.07760 | 是（小实例） | 人（序列对表述） |
| 同上，分支定界 | Ekstedt 等 2025：固定形状不等面积布局，48 h 内最优到 8 个资源。**仅摘要** https://research.chalmers.se/publication/545461/file/545461_Fulltext.pdf | 是 | 人 |
| 单行 / 多行布局 | 单行：SDP + 割平面最优到约 30–40 个设施，近优界到 100 个。多行：MILP 最优到 16 个部门。均为**仅摘要** https://grafo.etsii.urjc.es/optsicom/srflp.html ，https://optimization-online.org/wp-content/uploads/2015/10/5175.pdf | 是（小）/ 界（大） | 人（行结构固定） |
| 选型 + 布局（制造单元） | Dobrovoczki 等 2024（JMS）：逻辑 Benders，主问题选机器与机械臂并分配到单元，子问题对每个单元做二维矩形装箱，不可行就加 no-good 割。共 180 个实例，单元数 3–6、每单元 3–5 个槽。单元数 ≤ 4 且槽数 ≤ 4 时全部证到最优，平均 73 s；最大的一档一个都证不到。加对称破缺后，证到最优的实例数 75 → 122；再加冗余约束 123 → 144。单体 MILP 加同样的推理技巧后 104 → 136，原文结论是"强推理技巧的影响几乎与解法无关"。**正文** https://eprints.sztaki.hu/10802/1/Dobrovoczki_384_35454253_ny.pdf | 是（中小） | 人（分解） |
| 分层矩形装箱 | Grus 等 2025 预印本：一个块的所有出现用**同一种排法**，按层递归做逻辑 Benders，父层给子块宽高"计划"，子层回报实际尺寸，以阶梯形割回传。最多 7 层，平均约 400 个对象；单体 MILP（Gurobi）/ CP（CP Optimizer）在多层实例上"表现不好"，被剔出比较。实现版加了时间限与受限主问题，原文说割可能切掉可行解，**不保证最优**。用的不是 CP-SAT。**正文** https://arxiv.org/html/2512.20239v1 | 否（实现版） | 人（层次给定） |
| 芯片解析布局 | DREAMPlace：把全局布局当作神经网络训练，在 GPU 上比多线程 RePlAce 快约 40 倍、质量不降（**仅摘要** https://research.nvidia.com/publication/2020-06_dreamplace-deep-learning-toolkit-enabled-gpu-acceleration-modern-vlsi-placement ）。流程是连续松弛 → 合法化 → 详细布局。 | 否 | 人（连续松弛） |
| 宏单元 RL 及其争议 | Markov 的元分析（一人所写，不是 Cheng–Kahng 的评估本身）：在同一代理代价下，正确实现的模拟退火在 ICCAD 2004 的 17 个电路上胜过 Circuit Training；运行时间 Ariane 上 CT 32.31 h、SA 12.5 h、Cadence CMP 0.05 h；MLCAD 2023 竞赛前六名都是不用 ML 的解析法。**正文** https://arxiv.org/html/2306.09633v10 。Cheng–Kahng 2025-11 的更新称经典启发式仍然更好（**仅摘要**）。 | 否 | 人 / 学习 |
| 布局与布线分两段 | Belov 等（SoCS）：装置布局"通常分两段"，先放设备（管长用曼哈顿距离粗估），再布管。同时放设备与布管的满足性方法能做 10 台设备、15 根管，但**在少到 8 根管的实例上就找不到解**；真实的 LNG 局部有 76 台设备、85 根管，网格 1250×500×200。他们把基于优先级的多智能体寻路用到 3D 布管，在数百根管的工业实例上胜过此前方法。**正文** https://par.nsf.gov//servlets/purl/10179946 。CBS 本身见 Sharon 等（**仅摘要** https://webdocs.cs.ualberta.ca/~nathanst/papers/sharon12cbs.pdf ）。 | 否 | 人（两段） |
| CP-SAT 自身 | CP-SAT Primer 说 CP-SAT"擅长中小问题"，大问题建议**自己写 LNS**：内置的 LNS 子求解器（graph_arc/cst/dec/var_lns、rins/rens 等）必须与问题无关，"不知道问题结构"，而用户知道。矩形装箱一节：CP-SAT 找可行排法很强，但"多数情况下无法证明不可行"（90 s 限）。另记作者的一个经验：手写搜索策略只在坏模型上有帮助，模型加了对称破缺后反而更差。**正文** https://github.com/d-krupke/cpsat-primer （README，本地 grep）。 | — | — |
| 网格设施布局上的 CP-SAT 对比 | Gibson、Dhakal 2025-11：网格 2×2 到 6×6，一格一台机器；5×5 上 CP-SAT 0.033 s、CBC 9.6 s。规模太小、未见发表信息，只当弱来源。**正文** https://arxiv.org/pdf/2512.18034v1 | — | — |

小结：精确方法在两个地方站得住。一是十几到二十来个矩形的单体模型；二是"人给分解 + 推理技巧（对称破缺、冗余约束、no-good）"，可以到几十个对象并保留最优性证明（Dobrovoczki）。再往上，所有领域都放弃了全局最优：芯片用连续松弛加合法化，装置布局两段走，分层装箱用启发式 Benders。本项目的 (b) 分层与 (c) 两层分解加 no-good，在文献里分别对应"行布局"和"逻辑 Benders"，都是主流做法，不是退路。(a) 周期加拼接对应分层装箱里的"同一块到处复用同一种排法"。

## 2. LLM 提出分解、表示或结构，由求解器或评估器验证

| 工作 | LLM 提出的是什么 | 谁验证 | 规模 | 相对基线的增益 | 成本 | 档 |
|---|---|---|---|---|---|---|
| StreamLLM（Voboril 等，JAIR 2025） | MiniZinc 的**流线约束**（可能丢解、换速度），每次 5 条，带反馈 | 在 15 个小训练实例上实测，丢弃出错或超时的；前 3 条与原模型并行跑 | 7 类 CSP | 运行时间最多减 99%；某个社交高尔夫实例从 10 h 解不出降到约 3 min；21 条里 10 条在全部测试实例上保住可行，其中人工判为不丢解的 7 条 | 没报 LLM 调用数；算力约 300 CPU 天（含实例生成） | 正文 https://object.cloud.sdsc.edu/v1/AUTH_da4962d3368042ac8337e2dfdd3e7bf3/ml-papers-txt/JAIR/2025/generating_streamlining_constraints_with_large_language_models__8df3d7c4.txt |
| "Formalize, Don't Optimize"（2026-05） | 求解器代码里的搜索优化（界、种子、改写） | CP-SynC-XL：100 个问题，2,565 个实例 | — | 中位加速只有 1.03–1.12 倍；最弱的模型正确率降 7.4 个百分点；归纳出六种失效模式，例如未经证明的"紧"界占 13.5%、手算的种子占 19.5%；建议 LLM 只负责形式化，搜索交给经过验证的求解器 | — | 正文 https://arxiv.org/html/2605.12421 |
| LLM-LNS（Ye 等，ICML 2025） | 大规模 MILP 的邻域选择策略；内层进化策略，外层进化提示 | MILP 求解器 | "大规模"（摘要页无数字） | 摘要称超过 ACP、CL-LNS、Gurobi、SCIP | 无 | 摘要页 https://proceedings.mlr.press/v267/ye25j.html |
| DRAGON（AAMAS 2026） | 从当前解里挑"活跃片段"（每轮最多 20 个节点或物品）作子问题 | 子问题也由 LLM 重构；求解器版本只出现在消融里 | TSP 最多 2 万个节点、CVRP、BPP、MKP（约 300 万变量） | BPP 距下界 0.33%，FunSearch 0.69%；但慢：488 s 对 2.3 s | berlin52 一例 18 次调用 | 正文 https://arxiv.org/html/2601.06502v2 |
| ReEvo（NeurIPS 2024） | 启发式的 Python 函数（GLS 罚函数、ACO 启发量、GA 算子） | 跑算法计分 | TSP20–200（GLS）、TSP/CVRP 到 1000（NCO） | TSP200 的 GLS 差距 0.216%，原版 0.284% | 每次 GPT-3.5 调用约 $0.0003；约 100 次评估、约 5 min | 正文 https://arxiv.org/html/2402.01145v3 |
| EoH（ICML 2024） | 在线装箱等的启发式代码与"思路" | 跑算法计分 | 1k–10k 个物品 | 六组里五组最好，例如 1k_C500：2.13%，FunSearch 6.75% | 约 2,000 次查询；FunSearch 约 100 万次 | 正文 https://arxiv.org/html/2401.02051v3 |
| HELIX（Kahng 等，ICCAD 2026） | 改 OpenROAD 里全局与详细布局的 C++ 源码 | 编译后在 12 组设计与工艺节点上跑布局与布线 | 生产级流程 | HPWL 最多降 9%（几何平均 4.5%），布线后线长最多降 23%（几何平均 5.6%）；拟合度增益是预算相当的单次 LLM 基线的 7 倍 | 每次变异 8–12k token，15 代 | 正文 https://vlsicad.ucsd.edu/Publications/Conferences/430/c430.pdf |
| EvoPlace（2025） | 全局布局的优化算法代码 | 布局流程 | MMS、ISPD2005、ISPD2019 | HPWL 平均提高 5.05%、5.29%、8.30% | 无 | 摘要页 https://arxiv.org/abs/2504.17801 |
| VeoPlace（2026） | VLM 不微调，提议把基础布局器**限制在画布的哪些子区域** | 基础布局器加进化搜索，以合法化后的 gHPWL 计分 | ChiPFormer 10 个基准、Superblue 8 个 | 10 个里 9 个更好，最高降超过 32%；DREAMPlace 8 个全部更好，最多 4.4% | 无 | 正文 https://arxiv.org/pdf/2603.28733 |
| 建筑方案（arXiv 2402.00052） | GPT-4 写楼层规格与邻接约束；不可行时读 Gurobi 的 IIS 删掉一条约束 | Gurobi：建楼用 MILP，排楼层用 MIQP | 一楼一解；24 次运行 | 13 次初始约束不可行，反馈环修好 10 次 | 每次生成 5–60 min | 正文 https://arxiv.org/html/2402.00052v1 |
| ShinkaEvolve / AlphaEvolve（装箱） | 构造程序 | 几何校验器 | 26 个圆（连续问题） | Shinka 用 150 次评估超过 AlphaEvolve 的解 | 未报 | 正文 https://arxiv.org/html/2509.19349v1 ；AlphaEvolve 的六边形与圆装箱**仅摘要** https://arxiv.org/pdf/2511.02864 |

读法：
- LLM 写"整个求解器或启发式"的路线（ReEvo、EoH、HELIX、EvoPlace）在路由、装箱、芯片布局上有稳定的百分之几到十几的增益，验证者是跑分。
- LLM 写"给精确求解器的附加约束"的路线（StreamLLM）增益最大（数量级），代价是可能丢解，所以要在实例上实测，并且单独判断它保不保解。
- LLM 写"求解器内部的搜索技巧"被 2026-05 的研究判为常常不可靠。
- 圆装箱是连续问题，不能当格子布局的证据。
- 检索范围内**没有找到**：LLM 为 CP-SAT 设计 LNS 邻域；LLM 推导 Benders 或列生成分解；LLM 选择对称破缺并加以证明（CP 2026 有"LLM 生成约束 + 形式验证"的工作，**仅摘要** https://drops.dagstuhl.de/storage/00lipics/lipics-vol379-cp2026/LIPIcs.CP.2026.17/LIPIcs.CP.2026.17.pdf ）。用过的检索词："LLM large neighborhood search CP-SAT"、"LLM generated neighborhoods MiniZinc CP-SAT"、"LLM derive Benders column generation decomposition"。离"自动分解"最近的非 LLM 工作是 SCIP/GCG 的结构检测（**仅摘要**）。

## 3. "族"的发现能否自动化：结构空间的外层搜索

- **进化程序草图（Błądek、Krawiec 2017）**：遗传编程进化"带洞的部分程序"，评估每个个体时由 SMT 求解器填洞；在一组程序综合基准上胜过普通 GP，给相近时间预算也胜。这是"外层搜结构、内层精确解"最直接的先例，但对象是程序，不是布局。**正文** https://www.cs.put.poznan.pl/ibladek/publications/conferences/bladek2017_eps.pdf
- **TileGPT（Autodesk，GECCO 2024）**：MAP-Elites 产出带属性的多样设计数据 → 微调 GPT 生成高层设计 → 用波函数坍缩（WFC）补成满足约束的场地布局。原文称 QD 产生的数据对模型听从文字指令"必不可少"；页面上没有数字。**摘要页** https://www.research.autodesk.com/publications/generative-design-quality-diversity-data-synthesis-language-models/
- **约束 QD 做平面布局**（Sfikas、Liapis、Yannakakis，GECCO 2023）：MAP-Elites 的变体，可行与不可行解各存一个档案。**摘要页** https://arxiv.org/abs/2304.01642
- **WFC 就是约束求解**：Karth、Smith 把 WFC 重写成 ASP 来比较。WFC 是不回溯的简化求解器，SAT/ASP 表达力更强。**仅摘要** https://escholarship.org/content/qt1f29235t/qt1f29235t.pdf
- **拓扑 + 尺寸**：模拟电路把设计分成"选拓扑、定尺寸"两段，有数据驱动的做法覆盖 360 多种运放拓扑（**仅摘要** https://par.nsf.gov/servlets/purl/10569054 ）；也有"自上而下搜平面图拓扑、再自下而上定尺寸"的平面布局工作（仅摘要，同一次检索）。
- **分层装箱 LBBD**（§1）可以看成"层次固定、每层精确"；层次本身不搜。
- 结论：两层自动搜索（外层搜结构、内层精确解）在程序综合与模拟电路里有先例，在布局里只有 QD + WFC 这类生成式的。检索范围内**没有找到**"外层自动枚举布局结构族、内层 CP/SAT 证明族内最优"的布局工作。和本项目"族"最贴近的概念是 CP 里的 **streamliner**：人为加上、可能切掉最优解、换取可解性的约束，而 StreamLLM 已经把它的生成交给了 LLM，并用实测筛选。

## 4. 判断：机器 20–200 台、格子 500–5,000 的 Factorio 布局

以下是推断，不是文献直接给出的结论。

1. **分层 / 模块复用 + 逻辑 Benders**：先排模块，所有出现共用同一排法，父层给尺寸计划、子层回报实际尺寸并回传割。代表 Grus 等 2025（约 400 个对象、7 层）、Dobrovoczki 2024。本项目的周期加拼接是它的一层特例。
2. **先放后布 + 寻路式布线 + 不可行回传**：设备布局用代理代价，带子用优先级或 CBS 式多智能体寻路，布不通就给布局加 no-good。代表 Belov 等（SoCS）与 Patterson 2023 的三段。本项目的 (c) 已在这条线上，缺的是规模化的路由器。
3. **启发式或平铺的初解 + 问题专用的 CP-SAT LNS**：整格模型不扔，只当修复算子，每次放开一个窗口重解。代表 CP-SAT Primer 的 LNS 章、LLM-LNS（MILP）。这条路能放大整格模型，代价是没有全局最优证明。
4. **连续松弛加合法化**：DREAMPlace 一类。带子的方向性和格子离散性让它对 Factorio 的适用性不明，没找到先例。
5. **外层结构搜索 + 内层精确解**：外层由 GP、QD 或 LLM 提出族（草图、streamliner），内层求解，实测打分。代表 EPS 2017、StreamLLM、TileGPT。

**LLM 位置最清楚的是第 5 条**，路线 3 次之。第 5 条里，LLM 提出"放宽或收紧哪条结构假设"，产物是可读的约束，由求解器解、实测判，和 StreamLLM 的分工一一对应，裁判也不用动。路线 3 里 LLM 写邻域，在 MILP 上已有先例，在 CP-SAT 上没找到。照 "Formalize, Don't Optimize" 的证据，LLM 不应去写求解器内部的搜索技巧。

## 未核实
- LLM-LNS 的表内数字（只读到摘要页，PMLR PDF 未抽）；PALL（NeurIPS 2026，称在百万变量实例上胜过 Gurobi）仅摘要。
- 序列对、B*-tree 在 ami49、n300 一类基准上的模块数与结果；布局与布线联合迭代（可布性驱动的布局）的代表作；列生成在布局或布线上的用法；形状文法；"类 NAS 的布局结构搜索"。这些都没检索到可用的一手来源，没有写。
- Cheng–Kahng 2025-11 的更新、OrderPlace（称比 WireMask-EA 降线长 34.04%）、NeSyLNS（CP 2026）、ASP 版 streamliner（52% 有效、19% 语法错，来自第三方摘要）：均仅摘要。
- Ekstedt 2025、单行与多行布局的最优规模、DREAMPlace 的 40 倍：仅摘要。
- AlphaEvolve 在六边形与圆装箱上的具体数值：只来自二手来源。
- Gibson、Dhakal 的发表状态。
- Sakti 等 2016 那个"设备与管道同时求解、8 根管就找不到解"的原文（只经 Belov 转述）。
