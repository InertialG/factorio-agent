---
kind: lesson
title: 研究室台数按这组科技里最长的单位时间定，不按最短的
status: accepted
topics: labs, research
by: outer
utc: 2026-11-10T05:24:03Z
from: beta 001、004、009
source: 回填自 journal.md 与 docs/experiments/13-round3.md（2026-11-10）
---

默认按最短单位时间算台数，瓶子会堆着、研究反而慢。用 `pack_techs` 看单位时间分布，用 `lab.min_labs` 把研究室时间压到和瓶产相当。
估总时长时两头都算：瓶数 / 瓶速率，实验室·秒 / 台数，取大的。
