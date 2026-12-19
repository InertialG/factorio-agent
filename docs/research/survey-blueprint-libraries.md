# 先行工作调研：社区蓝图库，以及"石炉 + 黄爪"冶炼阵列的社区设计

调研时间 2026-11-13。调研局限：Factorio 官方论坛对本机的 curl 与 WebFetch 都返回 403，Reddit 官网与其 JSON 接口 403、WebFetch 拒绝抓取，redlib 镜像有 Anubis 工作量证明挡板（没有绕），所以论坛与 Reddit 只能经第三方存档接口 arctic-shift 读到标题、正文与部分评论，读不到图片；社区蓝图里大量设计只有截图，没有串。蓝图数据主要来自 factorioprints（它的数据库公开可读），所以下面的"社区设计"有明显的单一来源偏差；factorioprints 以外只拿到 FactorioCodex 的 3 张。所有实体计数、外框尺寸、格/炉都是我从解码后的 JSON 自己算的（标"算"）；产率、车道用法、"最紧凑"之类是页面作者的说法（标"声称"）；从 ASCII 渲染看出来的平铺周期是我的推算（标"推算"）。没有一张蓝图在游戏里实测过，2.0 以前的串导入 2.1.23 后是否原样工作也没核对。只有搜索摘要、没抓到原文的标"仅摘要"。

## 一句话结论
能用程序批量检索、且不登录就能取串的社区库只有 factorioprints（= factorio.school，Firebase 实时库公开可读，约 1.8 万条，另有按实体/标签/全文的 REST 搜索）和规模小得多的 FactorioCodex（486 条，JSON 接口）；factoriobin 量最大（31 万张蓝图）但按设计不提供搜索，factorioblueprints.tech 能搜但取串时服务端报 Cloudflare 1019，论坛与 Reddit 对本机封锁。在 factorioprints 上按标题/标签/实体共抓 1,847 条记录、解码 2,531 张含 ≥4 台石炉的蓝图，只用石炉 + 黄爪（加普通带、地下带、分流器、木杆/中杆）的有 263 张（175 条记录），其中 151 张就是同一个经典排法：宽 11 格的"进料带 | 爪 | 炉 | 爪 | 出料带 | 爪 | 炉 | 爪 | 进料带"柱，主体正好 11 格/炉。合乎零件清单的最密设计是 8.0 格/炉（Haxard 的"Stone - Left"，炼石砖，进料与产物同一条带，靠地下带让电杆让路，算）；炼铁铜板的最密是 9.0 格/炉（"Compact Smelting"，宽 9 格，三条带用地下带织在 3 格里，算），共用进料带的平铺能把经典柱压到 10.0（推算）。放开零件清单（长臂爪）后最好的是 7.5（炼钢，算）。没有人给出过下界的证明，社区也不用"格/炉"这个口径。

## A. 蓝图库

| 站点 | 现状（本次实测） | 规模 | 检索方式 | 不登录取串 | 许可 / 条款 | 限速 | 用"石炉冶炼"实际查到的 |
|---|---|---|---|---|---|---|---|
| **factorioprints.com**，与 **www.factorio.school**、factorioprints.xyz 是同一后端 | 活着。前端构建时间 2026-11-12（前端 JS 里的 `VITE_BUILD_TIME`），GitHub 仓库 2026-11-12 仍有推送（https://api.github.com/repos/FactorioBlueprints/factorio-prints ） | Firebase 的 `blueprintSummaries` 共 18,312 条（算，https://facorio-blueprints.firebaseio.com/blueprintSummaries.json ）；标签 `/production/smelting/` 下 1,018 条，`/general/early game/` 下 1,059 条（算，`/byTag/...json`） | ① Firebase REST 公开可读：`/blueprintSummaries.json`（全量，约 3 MB）、`/blueprints/<key>.json`（单条，含 `blueprintString`、描述、标签、日期）、`/byTag/<cat>/<tag>.json`、`/tags.json`；② 静态镜像 `https://factorio-blueprint-firebase-cdn.pages.dev/<key 前三位小写>/<key>.json`（水印 2026-11-11T16:07:19Z）；③ 站内搜索 REST：`https://www.factorio.school/api/blueprintSummaries/search/page/<n>?text=&entity=&tag=&recipe=&orderBy=Favorites&pageSize=100`，`text` 匹配标题、蓝图标签、描述，`entity` 按蓝图里的实体名过滤 | 能（上面 ①②） | GitHub 仓库 `license` 为 null；站内条款没查到 | 抓 1,164 条（约 1 条/秒）+ 镜像 683 条（约 5 条/秒）没被限，只有 1 次 SSL 断连 | `text=stone furnace` 按收藏排序头几条是 Nilaus' Base-in-a-Book、Tiered Universal Smelters、ElderAxe's Quick Start Base 等整本书，不是冶炼柱；`entity=stone-furnace` 共 997 条（翻页到底，算）；标题含 stone furnace 的最高收藏是 "Early Game Saturated Stone Furnace Setup"（32 收藏，2018）。分页元数据的 `numberOfPages` 恒为 2，实际要翻到返回不足一页为止 |
| **factoriobin.com** | 活着，统计页"5 小时前更新"（https://factoriobin.com/stats ） | 31,114 帖、318,047 张蓝图、33,600 本书（声称，统计页） | **没有搜索**，关于页写明不打算做搜索、标签、评论、账号（https://factoriobin.com/about ）；`/search?q=` 返回 404 | 只能按已知帖子地址取：`<帖子>/info.json`、`<帖子>/blueprint.txt`（302 到串）；没有列表接口，不知道地址就找不到 | 未声明许可；非官方、个人自费运营，请勿滥用 | 有限速，IP 短期缓存数小时，具体数没给 | 无法查询 |
| **factorioblueprints.tech**（**factorio.tools** 是同一站） | 页面活着，但三个蓝图页里内嵌的串字段都是 `error code: 1019`（Cloudflare 的计算错误），本次**取不到串** | 未声明 | 服务端渲染（Qwik），URL 参数 `query=`、`entities=`（可多个，`mode=AND/OR`）、`tags=`、`order=`；没有公开 API | 本次不能（见左） | 源码 AGPL-3.0（https://api.github.com/repos/barthuijgen/factorio-sites ，最后推送 2025-01-04）；站内条款未见 | 未遇到 | `query=stone furnace` 2 条："Tileable Stone Furnace"（♥3）、"stone furnace stack"（♥2）；`entities=stone-furnace` 首页 20 条，最高是 "Stone smelters"（♥41）、"30 spm early game"、"Raw Ore Science Pack"；`query=smelting` 首页有 "Tilable smelting array"、"1 Beam 8 Furnace Smelting Tileable" 等 |
| **FactorioCodex**（factoriocodex.com，新站） | 活着，最新蓝图 2026-11-12，已有 2.1.24 的蓝图 | 486 条（算，`/api/v1/blueprints?per_page=1` 的 `total`） | JSON API：`/api/v1/blueprints?q=&e=<实体>&t=<标签>&r=<配方>&sort=&page=&per_page=`；`/api/v1/blueprints/<id>/details` 给每张子蓝图的实体计数；`.../details/<component>/string` 给串 | 能 | 未见 | 未遇到 | `q=stone furnace` 1 条（#408）；`q=smelting` 3 条（#428、#260、#8）；`e=stone-furnace` 52 条，多为开局整本书 |
| **wiki.factorio.com** | 活着 | — | MediaWiki API `api.php?action=query&list=search` 可用 | — | — | — | 没有社区蓝图库；"Blueprint library" 页讲的是游戏内的蓝图库界面；`Tutorial:Blueprints`、`Tutorial:Blueprint_library` 404；Stone furnace 页没有排法。搜 "stone furnace smelting" 0 条 |
| **forums.factorio.com** | 对本机 403（curl 与 WebFetch 都是） | — | — | — | — | — | 读不到；搜索引擎里有若干冶炼帖（仅摘要） |
| **Reddit r/factorio、r/factorioblueprints** | 官网、`search.json`、`api.reddit.com`、RSS 全部 403；WebFetch 拒绝；redlib 镜像有 Anubis 挡板；pullpush 403 | — | 第三方存档 arctic-shift 可用：`https://arctic-shift.photon-reddit.com/api/posts/search?subreddit=&title=`、`/api/comments/tree?link_id=t3_<id>`；宽一点的标题词（"smelting"、"furnace"）返回 "Timeout. Maybe slow down a bit" | 只在少数帖子正文里有串 | — | 宽查询超时 | r/factorio 标题含 "stone furnace" 33 帖，几乎都是图片（imgur / i.redd.it）；r/FactorioBlueprints 0 帖。有一条评论用 ASCII 画了 11 宽的标准柱（见 B 表末行） |
| factorio-wiki.pages.dev 的"蓝图站对比" | 仅摘要，内容重复、疑似机器生成，没采用 | | | | | | |

另：factorioprints 前端里写着第二个外部查看器 `factorio-blueprint-playground.pages.dev` 与 `fbe.factorygamefan.com`，都是渲染/编辑工具，不是库。

## B. 石炉冶炼设计

口径：
- "外框"= 全部实体的包围盒（含进料头、分流器、电杆），"外框格/炉"= 外框面积 ÷ 石炉数。
- "主体格/炉"= 沿炉列方向只取石炉覆盖的那一段、横向取这一段里全部实体的宽度，面积 ÷ 石炉数；就是去掉进出料头后的稳态密度。炉子很少的小片段上这个算法会偏（例如 Hayden 的 4 炉片段算出 7.0，实际宽 11 格），这类在表里改用外框数。
- "平铺周期"是我从 ASCII 渲染推的：相邻两份能共用哪条带、背靠背放时的周期；推算，未在游戏里放过。
- 零件清单 = 石炉 + 黄爪（`inserter`），带子允许普通带、地下带、分流器，电杆木杆/中杆。"✓"= 实体名全在这张表里；"✗"后面写违规的零件。
- 声称产率按种子数 0.3125 片/秒/炉核对：48 炉 = 15/s，正好一条黄带。
- 每张蓝图的串在 `docs/research/smelting-blueprints/`（文件名见 `index.md`），数字都是对存下来的串重新解码算的。

按主体格/炉排序：

| 设计（文件） | 来源 | 日期（建 / 改） | 游戏版本（串里） | 带上物料 | 炉数 | 爪（算） | 带 | 杆（算） | 外框 w×h（算） | 外框格/炉（算） | 主体格/炉（算） | 平铺周期（推算） | 声称产率 | 零件清单 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| highly compressed stone furnace stack（fp-compressed-furnace-stack） | https://factorioprints.com/view/-OHykbf9SrJOGVbleqBl | 2025-01-31 | 2.0.32 | 混合带（作者称 sushi） | 48 | 黄 28、长臂 64、烧煤 4、快 2 | 黄，地下 53，分流 7 | 中杆 10 | 31×19 | 12.27 | 7.5 | — | 未给；作者称"框起来 27×18=486，只算炉 20×18=360，比几乎所有炉阵都省地"（声称；只算炉区的 20×18 与我算的主体一致） | ✗ 长臂、烧煤、快爪、显示板 |
| 10x75 Steel Smelting (Full Ore Belt In)（fp-10x75-steel） | https://factorioprints.com/view/-MNbT33juix3PWHJ44Ks | 2020-12-03 | 1.1.3 | 矿入、炉到炉直插出钢 | 96 | 黄 96、长臂 96 | 黄 8 段 + 地下 106 | 中杆 24 | 75×10 | 7.81 | 7.5 | — | 作者称"不用插件塔的最紧凑设计（据我所知）"（声称）；同一设计又见 https://factorioprints.com/view/-MA7-sS6TWTO45Gb3pgY /1 | ✗ 长臂；**炼钢**，不是板 |
| **Haxard "Stone - Left"**（fp-haxard-stone-left） | https://factorioprints.com/view/-Nw2_9LFnOP3nOWCTbmS /2/0 | 2024-04-22 | 1.1.104 | 炼石砖。每对炉排之间两条带，每台炉的两只爪都够到同一条带，所以进料（石 + 煤）与产物（砖）在同一条带上（推算） | 48 | 黄 96 | 黄 105，地下 22，分流 3 | 木杆 11（在带上，带用地下绕过） | 32×16 | 10.67 | **8.0** | 8.0（"炉炉 爪 带带 爪 炉炉"背靠背，8 行 2 列 2 炉） | 未给（按种子 48 炉 = 15 砖/s，要 30 石/s 进料，怎么喂够未核实） | ✓（但只适用于产物不能再进炉的物料，见末节） |
| Basic furnace setup (300/m)（fp-basic-furnace-300pm） | https://factorioprints.com/view/-OWlqnk-pmgREXRfBvUG | 2025-08-03 / 08-11 | 2.0.60 | 两条带：长臂够远带、黄爪够近带 | 16 | 黄 16、长臂 16 | 黄 20，地下 8 | 木杆 4 | 16×8 | 8.0 | 8.0 | 8.0 | 300/分（声称；16×0.3125×60 = 300，算符合） | ✗ 长臂 |
| Early smelting book "50x8 (Yellow Belt)"（fp-early-smelting-book-50x8） | https://factorioprints.com/view/-NR5CebXEP_hJ8qeNN8u /10/0 | 2023-03-21 | 1.1.76 | 两条带 | 48 | 黄 48、长臂 48 | 黄 47，地下 30 + 红地下 12 | 中杆 8，灯 8 | 50×8 | 8.33 | 8.0 | 8.0 | 未给 | ✗ 长臂、红地下带 |
| Smelt Process "T1 Smelt"（fp-smelt-process-t1） | https://factorioprints.com/view/-LHU3oBffnwguJh4iHAX /0 | 2018-07-15 | 0.16.51 | 两条带 | 48 | 黄 48、长臂 48 | 黄 73，地下 28 | 木杆 14、大杆 1 | 28×16 | 9.33 | 8.0 | — | 未给；作者称改自一个 Steam 创意工坊设计 | ✗ 长臂 |
| Плавка на углях（fp-plavka-na-uglyakh） | https://factorioprints.com/view/-N0kV6NM0yRydFeUbjA- | 2022-04-28 | 1.1.56 | 铁铜开局冶炼（作者说明） | 48 | 快 48、长臂 48 | 黄 78，地下 22 | 木杆 11 | 16×26 | 8.67 | 8.0 | — | 未给 | ✗ 快、长臂 |
| **Early and Compact Smelting**（fp-early-and-compact-smelting） | https://factorioprints.com/view/-LXd_DJ1l7YhC7IoTzeI | 2019-02-01 | 0.16.51 | 一行地下带织法：进料走地下段、炉从地下带两端口取料，产物落到地面段后向下穿过下排炉子之间的竖带离开（推算） | 16 | 黄 32 | 黄 29，地下 8 | 木杆 4，灯 2 | 21×8 | 10.5 | 8.75（主体 7 行） | 每 5 列 4 炉 × 7 行 = 8.75；如果另加一行收产物再竖向平铺约 10（推算） | 未给 | ✓ 除装饰灯 |
| **Early smelting book "Compact Smelting"**（fp-early-smelting-book-compact） | https://factorioprints.com/view/-NR5CebXEP_hJ8qeNN8u /2 | 2023-03-21 / 03-24 | 1.1.76 | 宽 9：炉炉 爪 [三条带用地下带织进 3 格，电杆在中间带上] 爪 炉炉；两排炉的进出都在中间 3 格里（推算） | 48 | 黄 96 | 黄 80，地下 77，分流 3 | 木杆 13 | 55×9 | 10.31 | **9.0** | 9.0（背靠背） | 未给；书的说明称从别人的书改成最便宜的材料、加减炉子到正好吃满一条带、可平铺（声称） | ✓ |
| 同上的拷贝 | 也在 https://factorioprints.com/view/-MSB8Z0GY_AJjqbUQiKY /2/2、https://factorioprints.com/view/-Nfu85CKNIygAGC2JZwp /1/2、https://factorioprints.com/view/-OBWb8-6LnADEeCzE0aE /3/5/2（2.0.76） | | | | | | | | 同上（算） | | | | | |
| Nyxxi "furnstack"（fp-nyxxi-furnstack） | https://factorioprints.com/view/-Nk96DTFc09SSvzKnjJ7 /0 | 2023-11-26 | 1.1.94 | 与上一行同一拓扑的竖向 4 炉片段，中间 3 列地下带织法 | 8 | 黄 16 | 黄 10，地下 12 | 木杆 2 | 9×8 | 9.0 | 9.0 | 9.0 | 未给 | ✓ |
| Smelting Book "Compact 1Y"（fp-smelting-book-compact-1y） | https://factorioprints.com/view/-LPg7BaSAJw7kbK7DAln /18 | 2018-10-25 / 2020-01-30 | 0.18.2 | 宽 9，两条带 | 48 | 黄 50、长臂 48 | 黄 112，地下 28 | 木杆 13 | 53×9 | 9.94 | 9.0 | 9.0 | 未给 | ✗ 长臂（这本书 175 收藏，本表最高） |
| Compact Yellow Belt Smelter (Output Reversed)（fp-compact-yellow-output-reversed） | https://factorioprints.com/view/-LW7kWsBuRglF77XVSL8 | 2019-01-13 | 0.16.51 | 宽 9，出料与进料同向离开（作者说明） | 48 | 快 48、长臂 48 | 黄 114，地下 28 | 中杆 8，灯 5 | 9×56 | 10.5 | 9.0 | 9.0 | 未给 | ✗ 快、长臂 |
| Smelting Book (Yellow / Red) "a.Yellow Steel"（fp-yellow-red-steel） | https://factorioprints.com/view/-LaCDcxBG5mVgbIEeNgf /2 | 2019-03-17 | 0.17.16 | 外侧带进矿煤，炉→炉直插出钢，中间两条出料带 | 96 | 黄 192 | 黄 237，地下 6，分流 5 | 木杆 42 | 19×54 | 10.69 | 9.5 | 共用外侧带约 9.0（推算） | 未给 | ✓ 但**炼钢** |
| **Miner and smelter book "Smelters"**（fp-miner-smelter-book-shared） | https://factorioprints.com/view/-NLelB3AbYhma-oKETwy /7/3 | 2023-01-13 / 2026-07-21 | 2.0.77 | 四列炉五条竖带，"带 爪 炉 爪 带 爪 炉 爪 带…"，中间的带两侧共用（推算） | 48 | 黄 96 | 黄 178，地下 4，分流 3 | 木杆 36 | 21×29 | 12.69 | 10.5 | 10.0（每加一列只加"爪炉爪带"5 格宽） | 未给 | ✓（2.0 原生、142 收藏） |
| Smelting in a Box "05. Steel A1 (1.5/s)"（fp-smelting-in-a-box-steel-a1） | https://factorioprints.com/view/-LGWD0KUVgK6q4I6n9O1 /16 | 2018-07-03 / 2019-03-05 | 0.17.5 | 横排共用带，炼钢 | 48 | 黄 96 | 黄 165，地下 6，分流 5 | 木杆 30 | 32×21 | 14.0 | 10.5 | 10.0 | 1.5 钢/s（声称，标签里；0.17 的钢配方，没按 2.1 核对） | ✓ 但**炼钢** |
| Bigfoot's smelting blocks "Smelter_72"（fp-bigfoot-smelter-72） | https://factorioprints.com/view/-NmlCbJipiuRoPpIcAzb /4 | 2023-12-28 | 1.1.100 | 与 Miner and smelter book 同一拓扑（共用带） | 72 | 黄 144 | 黄 206，地下 4 | 木杆 31 | 21×40 | 11.67 | （小片段算法不适用，取外框） | 10.0 | 未给；作者称拆成部件与可扩展阵列 | ✓ |
| **Early Game Saturated Stone Furnace Setup**（fp-early-game-saturated），经典宽 11 柱 | https://factorioprints.com/view/-LD7N3B_NwKW9B-x2tTm | 2018-05-22 | 0.16.43 | 外侧两带进料，作者称"分开的矿与煤带"（声称），中间出板 | 48 | 黄 96 | 黄 166，地下 2，分流 2 | 木杆 26 | 11×56 | 12.83 | 11.0 | 11.0；外侧进料带与邻柱共用则 10.0（推算） | "饱和"（声称；48 炉 = 15/s，算符合） | ✓ |
| NRC's Smelting "15/s Iron,Copper plate 03-A"（fp-nrc-15ps），经典宽 11 | https://factorioprints.com/view/-L_FiORubiDMrbtwXp5U /6 | 2019-03-06 / 2024-11-11 | 1.1.30 | 同上 | 48 | 黄 98 | 黄 160，地下 2，分流 1 | 木杆 26 | 11×51 | 11.69 | 11.0 | 11.0 | 15/s（声称；算符合） | ✓ |
| The Smelting & Refining Book "Early Smelting (more compact)"（fp-smelting-refining-more-compact），经典宽 11 横放 | https://factorioprints.com/view/-O5tVndLsl8C4TDkVP90 /1/6 | 2024-09-03 / 2026-08-31 | **2.1.17** | 上下两带进料、中间出板 | 48 | 黄 96 | 黄 159，地下 4，分流 3 | 木杆 24 | 52×11 | 11.92 | 11.0 | 11.0 | 未给 | ✓（本表唯一 2.1 版本的纯石炉黄爪柱） |
| SMELTER BOOK "Stone furnace yellow belt"（fp-smelter-book-2-0-32） | https://factorioprints.com/view/-OKZhUasB9pgefOLYfFy /0 | 2025-03-05 | 2.0.32 | 经典宽 11 | 48 | 黄 96 | 黄 166，地下 2，分流 2 | 木杆 36 | 52×11 | 11.92 | 11.0 | 11.0 | 未给 | ✓ |
| stone furnaces（fp-stone-furnaces-2-0-72） | https://factorioprints.com/view/-OikB__cX511Vy1O09Rn | 2026-01-12 | 2.0.72 | 经典宽 11 | 48 | 黄 96 | 黄 158，地下 2，分流 2 | 木杆 24 | 53×11 | 12.15 | 11.0 | 11.0 | 未给 | ✓ |
| Hayden's Smelteries "Segment"（fp-hayden-segment） | https://factorioprints.com/view/-NTVsbh4mdomA9s_cqTg /1 | 2023-04-20 | 1.1.80 | 宽 11，中间出料带用一对地下带（推算） | 4（可平铺片段） | 黄 8 | 黄 8，地下 2 | 木杆 3 | 11×4 | 11.0 | （小片段，取外框） | 11.0 | 未给 | ✓ |
| FactorioCodex #408 "Stone furnace"（codex-408-stone-furnace） | https://factoriocodex.com/api/v1/blueprints/408 | 2026-08-11 | 2.1.14 | 经典宽 11，作者称"基于传送带均衡"（声称） | 52 | 黄 104、快 2 | 黄 177，地下 6，分流 3 | 木杆 27 | 56×11 | 11.85 | 11.0 | 11.0 | 未给 | ✗ 2 只快爪（进料头处） |
| FactorioCodex #8 "Basic Smelting"（codex-8-early-game-smelting） | https://factoriocodex.com/api/v1/blueprints/8 | 2024-11-17 上传 | 0.15.16 | 经典宽 11 | 24 | 黄 48 | 黄 88，地下 2，分流 2 | 木杆 13，灯 3 | 30×11 | 13.75 | 11.0 | 11.0 | 未给 | ✓ 除装饰灯 |
| FactorioCodex #403 "starter furnace"（codex-403-starter-furnace） | https://factoriocodex.com/api/v1/blueprints/403 | 2026-08-06 | 2.0.73 | 未细看 | 20 | 黄 40 | 黄 79，分流 3 | 木杆 15 | 15×22 | 16.5 | 15.0 | — | 6.2 铁/s（声称"0.31×20"；按种子 20×0.3125 = 6.25） | ✓ |
| Reddit 评论里的 ASCII 柱（无串） | https://www.reddit.com/r/factorio/comments/1k2zqla/smelting_setup （帖子 2025-04-20；经 arctic-shift 读到评论） | 2025-04 | 未说 | 煤从左侧地下带进、矿从顶上分流器进，宽 11；同帖另一评论说"48 台石炉吃空一条黄带矿、产满一条黄带板，阵列按 12 的倍数做"（声称） | — | 黄（ASCII 标 I） | 黄 | 木杆 | 11 宽（ASCII 数格） | — | 11.0（推算） | — | — | ✓（按 ASCII 图例） |

总体统计（算，范围是本次抓到的 factorioprints 记录）：含 ≥4 台石炉的蓝图 2,531 张、来自 929 条记录；≥8 台石炉且只用清单零件的 263 张（按"记录 + 炉数 + 外框"去重，跨书的同一设计仍算多张），来自 175 条记录；其中主体 11.0 格/炉的 151 张，主体 <11 的只有 15 张，多数是上表 ✓ 的那几种拓扑及其拷贝，另有两张炼钢阵（一张 2.0.66 的 "steel furnace stack"、一张铁加钢混合）和 Bigfoot 的 12 炉小片段（小片段算法偏低）。版本分布从 0.15 到 2.1.17 都有，大多数是 0.16–1.1。另有 22 条记录解码失败（base64 长度或填充错误，键名前缀是最早一批记录），没有深究。

## C. 社区关于下界说了什么

- 能找到的只有比例与"据我所知"式的说法，没有任何证明，也没人用"每台炉多少格"这个口径：
  - "48 台石炉正好吃满一条黄带"在多处出现（Reddit 评论，见上表末行；搜索摘要里的 xgamingserver 指南，仅摘要 https://xgamingserver.com/blog/comprehensive-guide-to-smelting-in-factorio/ ）。按种子数据 15 ÷ 0.3125 = 48，相符。
  - 10x75 Steel 的作者："不用插件塔的最紧凑设计（据我所知）"（https://factorioprints.com/view/-MNbT33juix3PWHJ44Ks ），7.5 格/炉，但用长臂爪、做的是钢。
  - compressed furnace stack 的作者：只算炉区 360 格 / 48 炉，"比你能找到的几乎所有炉阵都省地"，自己也说"大概不实用"（https://factorioprints.com/view/-OHykbf9SrJOGVbleqBl ）。
  - 一条 Reddit 评论说顶尖设计用地下带不必超过 9 格宽（仅摘要，原帖经 redlib 镜像 https://redlib.hbubli.cc/r/factorio/comments/p7hi7m 被 Anubis 挡住、arctic-shift 也没取到评论；且说的是钢炉时代）。
  - 0.16 改了地下带后"地下带压缩技巧"失效，之后需要重新做最密的直插炉块（Reddit 2017-12 帖 7mf9xt 的正文与评论，经 https://arctic-shift.photon-reddit.com/api/comments/search?link_id=7mf9xt 读到）。
- 我的粗略计数（本调研的推理，不是社区来源，未核实）：每台炉至少两只爪（一进一出；黄爪够一格），炉 4 格 + 爪 2 格；一格直带最多被两侧两只爪共用，于是每台炉至少 1 格带，合计约 7 格/炉，还没算电杆。"炉炉 爪 带 爪 炉炉"这种 7 行排法要求一条带同时载矿、煤、产物；Early and Compact Smelting 的主体就是 7 行，但为了让产物离开每 5 列只放 4 台炉，落到 8.75；Haxard 用两条带、8 行，做到 8.0。地下带口的背面也能放爪，所以这个 7 不是严格下界。

## 未核实
- 所有 2.0 以前（0.15–1.1）的串在 2.1.23 里导入后是否原样可用、方向与地下带配对是否正确；本项目钉的 2.1.23 能否读入 2.1.24 的蓝图（FactorioCodex 已有 2.1.24 的条目）。
- 表中任何一张蓝图的实际产率；尤其 Haxard（同带进出）与 Early and Compact Smelting（地下带端口取料）的机理是从 ASCII 渲染推的，没有在游戏里跑过。
- 同带进出用于铁：铁板也是石炉的合法输入（炼钢），进料爪会不会把铁板塞进炉子；Haxard 只做石砖，可能正是这个原因（推测）。
- 车道分配（矿/煤各占哪条车道）大多数页面没写，蓝图本身也不记录，表里只能写"进料带/出料带"。
- 平铺周期一列全是推算，没有把两份蓝图实际拼起来验证。
- factorioprints 的条款与许可（仓库 license 为 null，站内没找到条款页）；FactorioCodex 与 factorioblueprints.tech 的使用条款。
- factorioblueprints.tech 的 1019 错误是暂时故障还是长期状态；factoriobin 的具体限速数。
- arctic-shift 对 Reddit 的覆盖是否完整（宽查询超时，只用了标题检索）；论坛（403）上可能有更密的设计没被看到。
- `entity=stone-furnace` 搜索返回 997 条是否就是全部（翻页到底，但没有与全量数据交叉核对）；只抓了标题/标签/实体命中的记录，标题与标签都不含冶炼字样、且搜索漏掉的蓝图不在统计里。
- factorio-wiki.pages.dev 的蓝图站对比（仅摘要，疑似机器生成）。
