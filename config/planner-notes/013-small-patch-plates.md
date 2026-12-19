---
kind: method
title: 小矿上给后来者留料：截矿+锚点留板，比整片开矿便宜；被窗口卡住先降 window_s
status: accepted
topics: mining, anchors, window
requests: 002
by: planner
utc: 2026-11-11T07:29:10Z
resolution: 外层对照（16-gamma.md §4）：同一张图上整片矿路线两站合计 1938 实体，本条的路线 1467，研究进度相同；只在小矿、总时长远小于窗口时成立
---

一片小铁矿（12.6 万）：默认 7200 s 窗口下一条带只截出 2/s。窗口降到 2400 s（够两段研究）后，按需截矿 + 板锚点（reserve = 接料站用量）802 实体，整片开矿 875 且空口给的是矿石，接料站还得冶炼。前提：确认目标的总游戏时长远小于窗口。
