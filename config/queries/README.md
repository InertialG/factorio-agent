# 起手查询（plan-phase11 §9）

规划 agent 读世界只读快照：`fgen world query NAME Q [Q ...]` 在 `world/NAME/snapshots/` 最新一份（或 `--snapshot new|PATH`）的一次性实例上依次跑每个 Q，输出 JSON。Q 先在 `world/NAME/queries/<Q>.lua` 找（规划 agent 自己写的，进库），再在这里找；`.lua` 路径也行；`--lua CODE` 跑一段内联代码。

一个查询就是一段 Lua，**返回一个表**（返回别的会包成 `{value = …}`）。已就位的名字：`S`（surface）、`F`（player force）、`ARGS`（`--arg k=v` 的键值，值能当 JSON 解析就解析；另有 CLI 从种子注入的 `lane_full`、`ticks_per_second`）。文件开头的 `--` 注释块是它的说明，`fgen world query NAME` 不带 Q 时列出来。输出超过 `--max-bytes`（默认 256 KB）报错——在 Lua 里聚合，别把整张地图搬出来。

这里的查询只用名字与 `defines`，不写引擎数字（带子每线满额由 CLI 从种子算好放进 `ARGS.lane_full`）。读法的核对状态见 `docs/VERIFY.md` §22。

| 查询 | 回答什么 |
| --- | --- |
| `flows` | 物品与流体的流量统计：窗内产/耗（`--arg window=one_minute`）与全程累计 |
| `research` | 研究表、当前科技与进度、队列、研究室状态名、瓶子累计 |
| `power` | 每个电网的累计焦耳（按实体名，产/用）与缺电实体 |
| `ore` | 各资源的格数、余量、范围；钻机的状态、目标资源与该格余量 |
| `belts` | 某范围内每条带子每线的物品数（满 = `lane_full`，空 = 断供）；需要 `--arg 'area=[[x0,y0],[x1,y1]]'` |
| `entities` | 某势力（默认 player）在某范围内按名字计数 |
| `stock` | 某范围内箱子里各物品的件数、箱数、可用格与已用格——缓冲区的存量读数；`--arg 'area=[[x0,y0],[x1,y1]]'` 取缓冲区记录里出口那一行的 `area` |
