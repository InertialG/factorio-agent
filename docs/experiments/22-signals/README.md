# 22-signals 的探针

记录在 `../22-signals.md`。一次性平地实例，不碰任何世界：

```
uv run python docs/experiments/22-signals/start.py WORKDIR      # 起实例，写 WORKDIR/conn.json
uv run python docs/experiments/22-signals/run.py WORKDIR FILE.lua [TICKS]   # 跑一段 Lua，再等 TICKS
uv run python docs/experiments/22-signals/sample.py WORKDIR e4.lua N STEP   # 每 STEP tick 读一次车的状态
kill PID                                                        # conn.json 里的 pid
```

- `a1`/`a2`：罐 → 泵；`b1`/`b2`：机器人数 → 爪子（`b2` 顺带导出两个探针的蓝图）；`g1`/`g2`：物流网络条件、车站限额。
- `lib.lua`：铺轨（`walk`）与放车（`train`）。`e3.lua`（对称两车）与 `e5.lua`（后车追前车）要在前面拼一行参数和 `lib.lua`：`(echo "local ARG_X, ARG_SIG, ARG_LIMIT = 701, true, false"; cat lib.lua e5.lua) > x.lua`。`e4`/`e6` 读状态（里面的环号要与 `ARG_X` 对上）。
