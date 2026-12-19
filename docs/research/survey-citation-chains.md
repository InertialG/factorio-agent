# 引用链追踪：谁引用了 FLE、Patterson 2023、Reid 2021、Factoriax、Prime Agent

调研时间 2026-11-16。调研局限：补的是同目录三份调研（`survey-prior-art.md`、`survey-self-optimisation.md`、`survey-self-evolution-definitions.md`）共同承认的盲区"没有追引用链"，它们写过的内容这里不重复。引用列表取自 Semantic Scholar 图谱 API 的 `/citations` 端点（每篇一次请求，`limit=1000`，返回里都没有下一页）；之后 Semantic Scholar 连续限流（429，约 20 分钟没恢复），OpenAlex 只取到五篇的被引数，随即用完无密钥的每日额度（申请密钥要邮箱，没申请）；Google Scholar 返回重定向，没有跟进。另用带引号的标题分别搜了 Patterson 2023 与 Reid 2021，结果里只有论文本身的各个镜像与 Reddit 帖，没有新的引用者。**两个索引的数都明显偏低**（见第 1 节），所以又用通用搜索（限 arxiv.org）补查 FLE 的引用者，并用 arXiv API 查了标题/摘要/备注里含 "factorio" 的全部论文（`all:` 只搜元数据，不搜正文）。筛选只看标题与摘要；入选的再抓摘要页或 HTML 全文的一部分。下面每条后面给实际抓取的网址；只有搜索摘要的标"仅摘要"。

## 一句话结论
在能拿到的引用链里（五篇种子，Semantic Scholar 共 40 条引用记录，去重并去掉种子之间的互引后 35 篇不同的工作，另由搜索补出 1 篇确认引了 FLE 的综述（仅摘要）与 3 篇是否引用不明的命中），**没有一篇做"LLM 不出坐标、写约束模型或求解程序、求解器解、真游戏实测判"这个组合**，也没有一篇用求解器或搜索排 Factorio 生产布局；Patterson 2023 在索引里只有 1 个引用者（一篇传送带分流网络的理论文），没有求解器排布局的后续。链上与本项目最近的是三篇各占一角的工作：OntoAct（LLM + 符号核验 + 真 Factorio 服务器，但做的是诊断修理而不是布局）、Linear Resources in Isabelle/HOL（形式化 Factorio 生产过程并证明无瓶颈，无 LLM、无求解器排布局）、分流网络稳态（传送带平衡的数学，无 LLM、无实测）。Prime Agent 的 25 个引用者全是通用自改进/外壳论文，摘要里没有一篇提 Factorio。

## 1. 各篇的引用数与筛选

| 种子 | S2 引用记录 | OpenAlex 被引数 | 入选（与三个方向相关） | 来源 |
|---|---|---|---|---|
| FLE（arXiv:2503.09617） | 8 | 7（并到 NeurIPS DOI） | 2：Factoriax（种子，已在 prior-art 里）、OntoAct | S2 citations 端点；OpenAlex `works/doi:10.48550/arXiv.2503.09617` |
| Patterson 2023（2310.01505） | 1 | 1 | 1：分流网络稳态 | 同上 |
| Reid 2021（2102.04871） | 6（其中 2 篇是 FLE 与 Patterson，Isabelle 那篇占 2 条记录） | 0（OpenAlex 挂在 ResearchGate DOI 上） | 2：Isabelle 线性资源、分流网络稳态（与上行重复） | 同上 |
| Factoriax（2610.05569） | 0 | 0 | 0 | 同上 |
| Prime Agent（2608.23552） | 25 | 22 | 0（按"Factorio / 布局求解"）；4 篇只按"LLM 写可执行程序并对环境核验"算邻近，见第 3 节 | 同上 |

API 网址形如 `https://api.semanticscholar.org/graph/v1/paper/arXiv:2503.09617/citations?fields=title,year,externalIds,abstract,venue&limit=1000`、`https://api.openalex.org/works/doi:10.48550/arXiv.2503.09617`。
- **FLE 的 8 是下限，不是全集**：Prime Agent 拿 FLE 当测试台（见 `survey-self-optimisation.md` §4），却不在 FLE 的 S2 引用列表里；2026 的综述 *Agentic Environment Engineering for LLMs*（arXiv:2606.12191）按 arXiv 编号引了 FLE（仅摘要，搜索结果所述），也不在列表里。NeurIPS 2025 的论文只有 7–8 个索引引用，和它的知名度不符；OpenAlex 已把 arXiv 版并到会议 DOI 上仍是 7，原因不知道。
- 搜索（限 arxiv.org，带引号的 FLE 编号与标题）补出的：2606.12191（环境工程综述，搜索摘要说它引了 FLE，仅摘要）；2608.23552（Prime Agent，本身是种子）；另有 3 篇命中但**是否引了 FLE 不知道**：2608.03571（多模态智能体的环境分布）、2606.17838（BabyAI 上的提示自动优化，搜索摘要说看不出与 FLE 有关）、2608.14352（ATLAS，从轨迹学自动机）。这四篇的摘要都与三个方向无关（arXiv API `id_list` 取的摘要，https://export.arxiv.org/api/query?id_list=2606.12191,2608.03571,2606.17838,2608.14352,2607.28268 ）。
- 筛掉的（FLE 链）：AtariBench、DungeonBench、lmgame-Bench（通用游戏基准）、A Rosetta Stone for AI Benchmarks（跨基准统计）、元宇宙 AI 风险政策文、"What can we learn about AGI from game AI?"（无摘要）。Reid 链：K(o)mplexity（教学用严肃游戏）。

## 2. 入选的工作

**OntoAct / Tacit-FLE**（arXiv:2610.21983，2026-10-15，https://arxiv.org/html/2610.21983 ，HTML 读了前 10 万字符，约一半）。
- 做了什么：把经验写成"实体类型—关系—条件"上的公理，LLM 提假设与动作，一个基于规则的符号核验器把条件对照观察判为真/假/未知并拦下违反条件的动作。
- 配套基准 Tacit-FLE：跑在 FLE 的 Factorio 服务器上，生成器按种子规格造工厂、注入隐藏故障、给一份分散的维修记录，要智能体诊断并修好；三类任务（链、合取、排除），工厂规模分小/中/大（1/2/4 个目标产品），中规模 36 题。
- 结果（GPT-5.6 Luna 不推理）：修复成功率 78.6% / 83.3% / 90.0%，最好的基线 64.3% / 66.7% / 65.0%；中规模加推理 97.2%，换 Terra 100%。
- **有真游戏、有 LLM、有符号核验；但 LLM 不产布局，工厂由生成器造，核验器是条件检查不是求解器。**
- 距离：在"LLM + 符号层 + 真 Factorio"上最近，在"布局求解"上无关。格数与机器数正文前半没给，不知道。

**Linear Resources in Isabelle/HOL**（Smola、Fleuriot，Journal of Automated Reasoning 2024，DOI 10.1007/s10817-024-09698-2；摘要取自 S2 返回的 abstract 字段，作者组新闻页仅摘要：https://aiml.inf.ed.ac.uk/news/our-paper-linear-resources-in-isabelle-hol-has-just-been-published-in-the-journal-of-automated-reasoning/ ）。
- 按输入输出资源刻画动作，把过程组合翻成直觉主义线性逻辑的推导来证明正确，整个框架在 Isabelle/HOL 里机械化并可导出可执行代码；示例是形式化 Factorio 的一部分、建模一条生产过程，证明它"没有瓶颈"。
- **无 LLM、无空间布局、无游戏实测**；后续版本进了 Archive of Formal Proofs（https://isa-afp.org/entries/ProcessComposition.html ，仅摘要）。
- 距离：它对应本项目的"裁判"而不是"设计者"——用证明代替实测来判一条流程，且只到资源流，不到格子。规模不知道（全文没读）。

**The steady-states of splitter networks**（Couëtoux、Gastaldi、Naves，arXiv:2404.05472，v2 2024-08，Fun with Algorithms 2024，https://arxiv.org/abs/2404.05472 ）。
- 把 Factorio 的分流器网络抽象成图，给出稳态的算法，提供若干平衡器设计，证明 n 条带的平衡网络至少要 Ω(n log n) 个节点；联系到流、带等式约束的流、马尔可夫链、Knuth–Yao。
- **无 LLM、无求解器排布局、无游戏实测**（摘要页所述）。
- 距离：与 Factorio-SAT 同属"带子层面的形式化"，对本项目的价值是平衡器规模的下界。

## 3. Prime Agent 的引用者（25 篇）
全是通用的外壳 / 记忆 / 自改进 / ARC-AGI-3 论文，摘要里没有一篇出现 Factorio（S2 返回的 abstract 字段逐条看过）。按"LLM 把对环境的理解写成可执行程序、再对照环境核验"算邻近的有四篇，都不是布局，也都不在 Factorio 上：Schema（2609.39140，程序归纳的外壳，ARC-AGI-3 58.7%→99.2%）、Twin（2608.14490，编码智能体写可执行世界模型，回放全部历史转移才允许行动，183 关清 179）、Kepler（2610.00834，可执行世界模型 + 回溯核验，25 个公开游戏 RHAE 100，并报告了源码泄漏导致的无效满分等三种评测失败）、Infinity Machine（2610.35579，候选解由智能体产出、公开分给提议者看、私有切分定胜负，外壳本身是可改的"基因组"，改动要过留出与成本检查）。这几篇与本项目的共同点是"LLM 产程序、硬核验"，差别是它们核验的是对规则的理解，不是设计的质量；Infinity Machine 的"私有切分 + 门控改外壳"对本项目"裁判不动、实测记账"的安排有参考价值。以上只读了摘要（S2 返回，https://api.semanticscholar.org/graph/v1/paper/arXiv:2608.23552/citations?fields=title,year,externalIds,abstract,venue&limit=1000 ）。

## 4. FLE 仓库与新的真 Factorio 论文（2026-09 之后）
- 发布：最新的 GitHub release 仍是 v0.4.3（2026-04-06）；之后 0.4.4–0.4.8 只是提交（2026-09-03 至 09-06，CLI、依赖、状态存取提速），**默认分支 2026-09-06 之后没有提交**，发布说明都没有新成绩（https://api.github.com/repos/JackHopkins/factorio-learning-environment/releases ，https://api.github.com/repos/JackHopkins/factorio-learning-environment/commits ）。
- 排行榜：页面用 JS 读 `processed/combined-results.json`；该文件只有 6 条，全是论文里的 2025-03 旧模型（Claude 3.5 Sonnet 293,206 分、lab 21.9% 居首），提交日期 2025-03-06（1 条）与 2025-03-07（5 条）（https://jackhopkins.github.io/factorio-learning-environment/leaderboard/processed/combined-results.json ）。**排行榜没有新成绩。**
- 仓库里有 `eval/spatial_reasoning`（最后提交 2025-05-15）、`feature/blueprint_mcts`（2024-11-29）等分支，名字和布局有关，但都停在 2025 年以前，没有对应论文（分支列表 API 只返回了前 100 个，字母序到 g 为止，后面没看）。
- arXiv 元数据含 "factorio" 的论文一共 9 篇（https://export.arxiv.org/api/query?search_query=all:factorio&sortBy=submittedDate&sortOrder=descending ）：2026-10/11 只有 OntoAct（10-15）与 Factoriax（10-04），11 月没有。三份旧调研漏掉的一篇：Neel Kant, *Develop AI Agents for System Engineering in Factorio*（arXiv:2502.01492，2025-02，立场文，提议用 Factorio 训练与评估"系统工程"能力、无实验（摘要页）；用每分钟产瓶数当总指标一说来自搜索摘要（仅摘要）；它早于 FLE，不是引用链上的结果，https://arxiv.org/abs/2502.01492 ）。另有 2020 年的 *Trains, Games, and Complexity*（2005.03192，运动规划复杂度，与本项目无关）。

## 5. 链外但与"LLM 写约束模型"最近的（搜索顺带看到，不在引用链上）
- *LLM-Guided Evolutionary Search for Constraint Model Reformulation*（arXiv:2607.28268，2026-07-30）：LLM 在进化框架里提出约束模型的改写，验证正确后按求解时间打分；问题是工业组合问题，不是空间布局，没有游戏（arXiv API 摘要）。这是"LLM 改约束模型、求解器跑分"最直接的一篇，但评的是求解速度，不是设计质量。
- *Constraint Is All You Need: Optimization-Based 3D Level Generation with LLMs*（PCG 研讨会 2025，ACM 页 403，PDF 未能解码）：据搜索摘要，LLM 把叙述转成空间约束，再用进化与贪心搜索放设施，用约束检查与智能体仿真评估（仅摘要）。
- Holodeck（arXiv:2312.09067）：LLM 出空间关系约束，DFS 或 MILP 求解，排 3D 房间（仅摘要）。

## 6. 回答："LLM 不出坐标、写约束模型/求解程序、求解器解、游戏实测判"有没有人做过
引用链里**没有**。查了 Semantic Scholar 的 40 条引用记录（35 篇非种子的不同工作）与搜索补出的 4 篇（1 篇确认引了 FLE、3 篇不明），按标题与摘要筛，入选 3 篇（OntoAct、Isabelle 线性资源、分流网络稳态），没有一篇既有 LLM 写模型、又有求解器排布局。最接近的三篇和差别：
1. **Patterson 等 2023**（种子本身）：约束求解器排 Factorio 蓝图，坐标由求解器给出，但模型是人写的、没有 LLM、没有游戏实测，最大 8×8。
2. **OntoAct / Tacit-FLE**：LLM + 符号核验 + 真 Factorio 服务器，但任务是诊断修理既有工厂，核验是条件检查，不排布局。
3. **LLM 改写约束模型（2607.28268，链外）**：LLM 写/改约束模型、求解器跑分，但不是布局，没有游戏，分数是求解时间。
另：FunSearch / AlphaEvolve / CP-Bench 已在 `survey-prior-art.md` §4，这里不重复。结论只对"能拿到的索引 + 元数据检索"成立：FLE 的索引引用明显不全，正文提到 Factorio 而标题摘要不提的论文这次查不到。

## 未核实
- FLE 的完整引用者列表（S2 8 条、OpenAlex 7 条都偏低；Google Scholar 没取到）；2606.12191 引 FLE 只有搜索摘要为据；2608.03571、2606.17838、2608.14352 是否引了 FLE 不知道。
- Patterson 2023 的工作坊版本（ModRef 2023，OpenReview F92zyax6kk）是否另有引用者挂在那条记录上（没查）；Reid 2021 GECCO 版（DOI 10.1145/3449726.3459463）的引用者（没查）。
- OntoAct 正文后半（附录 A 的工厂规模、格数、实体数）；Isabelle 那篇的 Factorio 模型规模与是否在游戏里核对；分流网络稳态正文是否有实测。
- *Constraint Is All You Need* 的方法细节（只有搜索摘要）；Holodeck（只有搜索摘要）。
- FLE 分支列表第 100 个之后的分支；FLE 是否有未上 arXiv 的 2026 后续（项目页、博客没看）。
