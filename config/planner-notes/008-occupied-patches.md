---
kind: lesson
title: 问题文件看不出矿已经被先前的站占着：自己核剩余供给
status: accepted
topics: ask, mining
by: outer
utc: 2026-11-10T05:24:03Z
from: beta 004、009
source: 回填自 journal.md 与 docs/experiments/13-round3.md（2026-11-10）
---

`default_check` 为空不代表默认矿够用。先前的站挖着同一块时，用 `drill_reserves` 和已有站的契约估剩余，或者放一组对照规划让 `ContractUnmet` 说话（那很快，不到一分钟）。
