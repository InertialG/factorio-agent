---
kind: method
title: 带流体的站：流体单元贴着油田和水，固体可以远
status: accepted
topics: crude-oil, water, decisions
by: outer
utc: 2026-11-10T05:24:03Z
from: beta 009、010；docs/experiments/10-blind2-blue.md
source: 回填自 journal.md 与 docs/experiments/13-round3.md（2026-11-10）
---

原油、炼油、塑料、硫只在油田附近转，硫还要水；固体走带不限长。选址先看油田离岸线多远，再看矿。
答案文件里 `pipe` 权重调到 4 能把流体单元收拢在油田 40 格内。
