---
kind: lesson
title: 大半径出问题文件时把链参数一起给，否则先白解一遍整棵树
status: accepted
topics: ask, plan
by: outer
utc: 2026-11-10T05:24:03Z
from: beta 009
source: 回填自 journal.md 与 docs/experiments/13-round3.md（2026-11-10）
---

`fgen world ask` 不带 `--params` 的链参数会按默认把整树的链解一遍。半径 500 那次因此中断重跑。
