"""VERIFY 40: items per second of the three inserters we use (inserter, fast, long-handed)
at hand size 1 and 2, chest to chest and from the side of a moving full belt to a chest.
The flow model (``flow_model.py``) scales the plain inserter's measured swing rate by
rotation speed; this checks that for the other two and for hand 2.

``cd fgen-kernel && uv run --extra solver python <this file> [TICKS] [BONUS]`` prints one
JSON line per rig. Rigs are built with the helpers of ``pick_rates.py`` (same flat map, same
loaders and chests)."""

import json
import sys
from pathlib import Path

ARGS = sys.argv[1:]
sys.argv = [sys.argv[0]]  # pick_rates reads TICKS from argv at import
sys.path.insert(0, str(Path(__file__).parent))
import pick_rates as pr  # noqa: E402

from fgen.sim import lua  # noqa: E402
from fgen.sim.server import HeadlessServer  # noqa: E402

TICKS = int(ARGS[0]) if ARGS else 18000
BONUS = int(ARGS[1]) if len(ARGS) > 1 else 0


def rigs() -> list[pr.Rig]:
    out = []
    for name, reach in (("inserter", 1), ("fast-inserter", 1), ("long-handed-inserter", 2)):
        r = pr.Rig(f"{name}_chest", f"{name}: infinity chest to chest")
        r.put("infinity-chest", 8, 0, fill=True)
        r.inserter((8, -reach), (8, 0), (8, -2 * reach), name=name)
        out.append(r)
        r = pr.Rig(f"{name}_belt", f"{name}: side of a moving full belt to a chest")
        r.source(0, 0), r.belts(3, 12, 0), r.sink(13, 0)
        r.inserter((8, -reach), (8, 0), (8, -2 * reach), name=name)
        out.append(r)
    return out


def main() -> None:
    rs = rigs()
    with HeadlessServer() as srv:
        rc = srv.rcon
        rc.lua_json(lua.generate_chunks((8, 14 * len(rs) / 2), 6))
        rc.lua_json(lua.clear_area(((-10, -20), (30, 14 * len(rs) + 20))))
        info = rc.lua_json(pr.build_lua(rs))
        if info["bad"]:
            print(json.dumps({"not built": info["bad"]}))
            raise SystemExit(1)
        rc.lua(f"game.forces.player.inserter_stack_size_bonus = {BONUS}")
        srv.set_speed(1)
        srv.wait_ticks(pr.WARM)
        a = rc.lua_json(pr.count_lua(rs))
        srv.set_speed(64)
        srv.wait_until_tick(a["tick"] + TICKS, timeout=3600)
        srv.set_speed(1)
        b = rc.lua_json(pr.count_lua(rs))
    span = (b["tick"] - a["tick"]) / 60
    for r, (pa, _ga), (pb, _gb) in zip(rs, a["c"], b["c"], strict=True):
        print(
            json.dumps(
                {
                    "rig": r.name,
                    "bonus": BONUS,
                    "per_s": round((pb - pa) / span, 4),
                    "seconds": round(span, 1),
                }
            )
        )


if __name__ == "__main__":
    main()
