---
kind: method
title: 补研究队列用一条 research + until_done，不手写 wait / research 交替
status: accepted
topics: research, request
by: outer
utc: 2026-11-10T05:24:03Z
from: beta 002、007、016–018 之后加的能力
source: 回填自 journal.md 与 docs/experiments/13-round3.md（2026-11-10）
---

`{"kind": "research", "product": P, "packs": [...], "until_done": true, "max_ticks": N}`。
结果 `kept.stopped`：`done`、`blocked`（看 `kept.waits_on`）、`max_ticks`。
一组瓶的科技等着另一组瓶的先决科技时，按顺序写两条。
