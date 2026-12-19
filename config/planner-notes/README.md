# 通用教训（跨存档）

规划 agent 在任何存档上都该知道的做法与坑。条目由 `uv run fgen notes --general add …` 写入，状态 `proposed`；外层审过改成 `accepted`（`fgen notes --general set ID --status accepted`）或 `rejected`。只对某一张地图成立的东西放 `world/<name>/notes/`，不放这里。格式见 `src/fgen/world/notes.py` 的文档串。
