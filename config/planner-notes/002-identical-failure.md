---
kind: lesson
title: 换了旋钮结果逐字相同，就别再换旋钮：写脚手架请求
status: accepted
topics: route, plan
by: outer
utc: 2026-11-10T05:24:03Z
from: beta 009–012
source: 回填自 journal.md 与 docs/experiments/13-round3.md（2026-11-10）
---

同一条链接、同一格、同样的次数，说明这个旋钮根本没碰到原因。再试下一个旋钮每次要花一整回合的规划时间。
这时该做的是把失败原样交给外层（`fgen notes --scaffold add`，附请求号），同时准备一组几何上无关的备选。
报错里"gave up after N expansions"是搜索预算，"unreachable"才是墙；但两者都可能是别处的错误被盖住了。
