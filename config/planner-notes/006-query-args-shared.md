---
kind: lesson
title: 一次 query 的 --arg 对所有查询共用，参数名相撞就分开跑
status: accepted
topics: query
by: outer
utc: 2026-11-10T05:24:03Z
from: beta 003
source: 回填自 journal.md 与 docs/experiments/13-round3.md（2026-11-10）
---

`--arg names=true` 是给 `research` 的，同一次调用里的 `flows` 把 `names` 当列表用，就报错。
