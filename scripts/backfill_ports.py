"""Backfill ``meta.ports`` on a world's unit records (plan-phase11 §9.3), once, for a
station deployed before records carried their ports.

The contracts come from re-running the planning stage on a throwaway instance of the
world's latest snapshot: the station plan's rates depend only on the product, the rate
and the parameters (deterministic), so the same plan comes back; the regenerated units
are then aligned to the recorded placements (``layout.transform.find_pose``) and the
ports follow the pose. A unit that does not regenerate identically (the solver's chain)
gets its contract rows with no tile. Nothing on the map changes (the instance is thrown
away); with ``--write`` the records are rewritten and one ``records.ports`` line goes on
the ledger (not god power).

    uv run --extra solver python scripts/backfill_ports.py alpha [--write]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from fgen.compare.families import SiteFamily, SiteParams
from fgen.data.loader import load_seed
from fgen.gen import lab_bank as lb
from fgen.gen import site_sweep as ss
from fgen.gen.power import SteamPowerParams
from fgen.geom.vec import Tile
from fgen.layout.model import PlacedUnit
from fgen.layout.transform import find_pose
from fgen.sim import site_measure as sm
from fgen.site.model import Site
from fgen.world import god, query, run
from fgen.world.state import World


def _key(placements) -> list[tuple[str, float, float]]:
    return sorted((p.name, p.position.x, p.position.y) for p in placements)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("name")
    ap.add_argument("--snapshot", default="latest")
    ap.add_argument("--write", action="store_true", help="rewrite the records and ledger")
    ap.add_argument("--radius", type=int, default=150)
    ap.add_argument("--margin", type=int, default=45)
    ap.add_argument("--window", type=float, default=7200.0)
    a = ap.parse_args(argv)

    gd = load_seed()
    w = World(a.name)
    recs = {r.name: r for r in w.records()}
    prep = [e for e in w.ledger() if e["act"] == "deploy.prepare"][-1]
    product, rate = prep["product"], float(prep["rate"])
    labs = recs.get("labs")
    if labs is None or "params" not in labs.meta:
        sys.exit("no labs record with params: cannot rebuild the lab bank")
    lp = lb.LabBankParams(**labs.meta["params"])
    _demand, _parts, site_params = god._resources_for(gd, product, rate, None)
    sp = SiteParams(
        product=product, rate=rate, **{**site_params, "resources": tuple(site_params["resources"])}
    )
    resources = list(sp.resources)
    snap = query.latest_snapshot(w) if a.snapshot == "latest" else Path(a.snapshot)
    with run.instance(snap) as srv:
        terrain, patches, _info = sm.real_map_prepare(
            srv,
            gd,
            resources,
            radius=a.radius,
            margin=a.margin,
            decisions=None,
            water=sp.power == "steam",
            water_near=SteamPowerParams(demand_w=0.0).fuel,
            pumps_near=tuple(ss.pump_resources(gd, product, resources)),
        )
    spec = SiteFamily.spec(sp, terrain, patches, a.window, None)
    spec.consumer = lambda gd_, product_, rate_: lb.generate(lp, gd_)
    plan = ss.station_plan(gd, terrain, spec)

    placed: list[PlacedUnit] = []
    report: dict[str, str] = {}
    unmatched: set[str] = set()
    for pu in plan.fixed:
        rec = recs.get(pu.name)
        if rec is None:
            report[pu.name] = "planned, no record"
            continue
        if _key(pu.world().layout.placements) == _key(rec.placements):
            placed.append(pu)
            report[pu.name] = "anchored, identical"
            continue
        got = find_pose(pu.unit, rec.placements)
        if got is None:
            placed.append(pu)
            unmatched.add(pu.name)
            report[pu.name] = "anchored, layout differs: rates only"
        else:
            placed.append(PlacedUnit(pu.name, pu.unit, *got))
            report[pu.name] = f"anchored elsewhere in the re-plan; recovered {got[0]} {got[1]}"
    for name, unit in plan.free:
        rec = recs.get(name)
        if rec is None:
            report[name] = "planned, no record"
            continue
        got = find_pose(unit, rec.placements)
        if got is None:
            placed.append(PlacedUnit(name, unit, Tile(0, 0)))
            unmatched.add(name)
            report[name] = "layout differs (solver unit): rates only"
        else:
            placed.append(PlacedUnit(name, unit, *got))
            report[name] = f"recovered origin {got[0]} pose {got[1]}"
    for name in recs:
        if name not in report and name != god.ROUTES_RECORD:
            report[name] = "recorded, not in the re-plan"
    site = Site(plan.terrain, placed, plan.links)
    ports: dict[str, list[dict]] = {}
    for name, rec in recs.items():
        if name == god.ROUTES_RECORD or name not in {u.name for u in placed}:
            continue
        rows = god.unit_ports(site, name)
        if name in unmatched:
            for r in rows:
                r["tile"] = None
                r["direction"] = None
                r["note"] = "position not recovered (unit does not regenerate identically)"
        ports[name] = rows
        rec.meta["ports"] = rows
    out = {
        "snapshot": str(snap),
        "units": report,
        "ports": {n: len(r) for n, r in ports.items()},
        "unmatched": sorted(unmatched),
        "rows": ports,
    }
    print(json.dumps(out, indent=1, default=str))
    if a.write:
        for name in ports:
            w.write_record(recs[name])
        w.ledger_append(
            "records.ports",
            snapshot=str(snap.relative_to(w.path)) if snap.is_relative_to(w.path) else str(snap),
            units={n: len(r) for n, r in ports.items()},
            unmatched=sorted(unmatched),
            note="meta.ports backfilled from a re-plan on the snapshot; placements untouched",
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
