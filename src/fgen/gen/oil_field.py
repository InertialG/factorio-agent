"""Generator family: pumpjacks on an oil field (anchor unit, plan-phase10 task 10B).

An oil field is a group of crude-oil wells (one resource entity per tile, a few tiles
apart; :func:`fgen.terrain.model.clusters` with the resource's
``resource_patch_search_radius``). The unit puts one pumpjack on each chosen well,
joins their outputs into one pipe network and gives that network one fluid output
port; poles cover every pumpjack and are chained to one power port. Like the mining
unit it is anchored: its layout is in world coordinates.

Rates come from the data only (VERIFY §15): a pumpjack on a well of ``amount`` gives
``mining_speed / mining_time x product amount x max(amount, minimum) / normal`` per
second (no research), and every mining cycle (``mining_speed / mining_time`` per second)
takes ``infinite_depletion_amount`` from the well, so the yield falls slowly; wells are
chosen by their rate at the end of ``window_s`` (best first) until their sum reaches
``max_rate``. The port's contract carries the initial rate; ``meta.anchor`` the rate at
the end of the window.

Layout, deterministic: the root well is the chosen one nearest ``toward``; its pumpjack
faces the direction that leads furthest toward that point, a one-pipe stub outside its
output is the port (``direction`` outward, the tile in front kept free). Every other
pumpjack (nearest the root first) tries its four directions and routes from the tile
outside its output to any free tile next to the network's plain pipes
(:func:`fgen.route.pipe.search` with ``goals``; crude oil next to crude oil is the same
network, so every crude-oil connection is "own"); the shortest wins. Poles: one per
pumpjack on the free tile nearest the network whose supply area touches it, chained by
:func:`fgen.route.power.chain`; the first is the power port.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from fgen.data.schema import GameData
from fgen.gen.base import Infeasible
from fgen.geom import fluid as fluidgeom
from fgen.geom import footprint, pole
from fgen.geom.vec import CARDINALS, Direction, Tile
from fgen.layout.model import Interface, Layout, Placement, RateProfile, Unit
from fgen.layout.validate import Violation, validate_unit
from fgen.route import pipe as rpipe
from fgen.route import power as rpower
from fgen.route.belt import RouteError
from fgen.route.grid import RouteGrid
from fgen.terrain.model import Patch, Terrain

FAMILY = "anchor/oil-field"
MARGIN = 12  # tiles of routing room around the field (layout convention, not game data)


@dataclass(frozen=True)
class OilFieldParams:
    resource: str = "crude-oil"
    drill: str = "pumpjack"
    pole: str = "small-electric-pole"
    pipe: str = "pipe"
    pipe_to_ground: str = "pipe-to-ground"
    max_rate: float | None = None  # stop adding wells once this much flows (None: all)
    window_s: float = 0.0  # yields judged at the end of this window
    toward: tuple[float, float] = (0.0, 0.0)  # the port faces this point


def cycles_per_s(gd: GameData, drill: str, resource: str) -> float:
    e, r = gd.entity(drill), gd.resource(resource)
    if e.mining_speed is None:
        raise ValueError(f"{drill} is not a mining drill")
    return e.mining_speed / r.mining_time


def well_rate(gd: GameData, drill: str, resource: str, amount: float) -> float:
    """Fluid per second of one pumpjack on a well of ``amount`` (no research)."""
    r = gd.resource(resource)
    if r.normal is None:
        raise ValueError(f"{resource} has no 'normal' amount (not an infinite resource)")
    yield_ = max(amount, r.minimum or 0) / r.normal
    return cycles_per_s(gd, drill, resource) * r.results[0][1] * yield_


def amount_after(gd: GameData, drill: str, resource: str, amount: float, seconds: float) -> float:
    """A well's ``amount`` after ``seconds`` of pumping (one depletion per cycle)."""
    r = gd.resource(resource)
    per_s = cycles_per_s(gd, drill, resource) * (r.infinite_depletion_amount or 0)
    return max(float(r.minimum or 0), amount - per_s * seconds)


def _ptiles(gd: GameData, p: OilFieldParams, well: Tile, d: Direction = Direction.N):
    return footprint.tiles_of(gd, p.drill, well.center(), d)


def _output(gd: GameData, p: OilFieldParams, well: Tile, d: Direction) -> tuple[Tile, Direction]:
    """The pumpjack's output connection tile and its outward direction."""
    (conn,) = fluidgeom.connection_points(gd, p.drill, well.center(), d)
    return conn


def _volume(gd: GameData, name: str) -> float:
    e = gd.entity(name)
    for fb in (e.fluid_box, e.output_fluid_box):
        if fb is not None and fb.volume is not None:
            return fb.volume
    return 0.0


def choose_wells(
    gd: GameData,
    p: OilFieldParams,
    patch: Patch,
    terrain: Terrain | None = None,
    skip: frozenset[Tile] = frozenset(),
) -> list[tuple[Tile, float, float]]:
    """``(well, rate now, rate at the end of the window)`` of the wells to pump: best end
    rate first (ties: top-left first), skipping a well whose pumpjack would overlap one
    already chosen or (given ``terrain``) does not fit it -- a well another station
    already pumps -- or is in ``skip``, until the end rates reach ``max_rate``."""
    rows = []
    for t in patch.tiles:
        a = patch.amounts.get(t, 0)
        end = amount_after(gd, p.drill, p.resource, a, p.window_s)
        rows.append(
            (t, well_rate(gd, p.drill, p.resource, a), well_rate(gd, p.drill, p.resource, end))
        )
    rows.sort(key=lambda r: (-r[2], r[0].y, r[0].x))
    out: list[tuple[Tile, float, float]] = []
    taken: set[Tile] = set()
    for t, now, end in rows:
        if t in skip:
            continue
        ts = _ptiles(gd, p, t)
        if ts & taken:
            continue
        if terrain is not None and not terrain.can_build_all(ts):
            continue
        out.append((t, now, end))
        taken |= ts
        if p.max_rate is not None and sum(r[2] for r in out) + 1e-9 >= p.max_rate:
            break
    return out


class _WellBoxed(Infeasible):
    """A chosen well's pumpjack cannot join the field's pipe network."""

    def __init__(self, message: str, well: Tile) -> None:
        super().__init__(message)
        self.well = well


class OilField:
    family = FAMILY

    def generate(self, p: OilFieldParams, gd: GameData, patch: Patch, terrain: Terrain) -> Unit:
        """The field on the best wells; a well whose pumpjack finds no pipe to the
        others (boxed in by another station's pipes on a shared field) is dropped and
        the wells are chosen again without it."""
        skip: set[Tile] = set()
        while True:
            try:
                return self._generate(p, gd, patch, terrain, frozenset(skip))
            except _WellBoxed as e:
                skip.add(e.well)

    def _generate(
        self, p: OilFieldParams, gd: GameData, patch: Patch, terrain: Terrain, skip
    ) -> Unit:
        if gd.entity(p.drill).output_fluid_box is None:
            raise Infeasible(f"{p.drill} has no fluid output")
        if not gd.is_fluid(gd.resource(p.resource).product):
            raise Infeasible(f"{p.resource} is not a fluid resource (use the mining-patch family)")
        if patch.resource != p.resource:
            raise Infeasible(f"patch is {patch.resource}, params say {p.resource}")
        wells = choose_wells(gd, p, patch, terrain, skip)
        if not wells:
            raise Infeasible("no well to pump")
        end_rate = sum(w[2] for w in wells)
        if p.max_rate is not None and end_rate + 1e-9 < p.max_rate:
            raise Infeasible(
                f"the field gives {end_rate:.4g}/s at the end of the window, "
                f"{p.max_rate:.4g}/s wanted",
                ["another field (answer file)", "a shorter window"],
            )
        for w, _, _ in wells:
            if not terrain.can_build_all(_ptiles(gd, p, w)):
                raise Infeasible(f"the pumpjack on well {w} does not fit the terrain")
        fluid = gd.resource(p.resource).product
        lo = Tile(min(w.x for w, _, _ in wells) - MARGIN, min(w.y for w, _, _ in wells) - MARGIN)
        hi = Tile(max(w.x for w, _, _ in wells) + MARGIN, max(w.y for w, _, _ in wells) + MARGIN)
        grid = RouteGrid.build(gd, terrain, [], bounds=(lo, hi))
        # every pumpjack's footprint is taken before any pipe is laid
        for w, _, _ in wells:
            for t in _ptiles(gd, p, w):
                grid.blocked.add(t)
        tx, ty = p.toward
        root = min(wells, key=lambda r: (r[0].x + 0.5 - tx) ** 2 + (r[0].y + 0.5 - ty) ** 2)[0]
        order = sorted(
            (r[0] for r in wells if r[0] != root),
            key=lambda t: (abs(t.x - root.x) + abs(t.y - root.y), t.y, t.x),
        )
        jacks: list[Placement] = []
        pipes: list[Placement] = []
        # the root: the direction whose stub leads furthest toward the target
        best = None
        for d in CARDINALS:
            ct, cd = _output(gd, p, root, d)
            stub, front = ct.neighbor(cd), ct.neighbor(cd, 2)
            if not (grid.free(stub) and grid.free(front)):
                continue
            off = cd.tile_offset()
            gain = (tx - stub.x) * off.x + (ty - stub.y) * off.y
            key = (-gain, d.quarter_turns)
            if best is None or key < best[0]:
                best = (key, d, stub, cd, front)
        if best is None:
            raise _WellBoxed(f"no free tile outside the root pumpjack on {root}", root)
        _, d0, stub, out_dir, front = best
        jack0 = Placement(p.drill, root.center(), d0)
        jacks.append(jack0)
        grid.add([jack0], "jack", fluid_all=fluid)
        stub_p = Placement(p.pipe, stub.center())
        grid.add([stub_p], "net", fluid_all=fluid)
        pipes.append(stub_p)
        grid.blocked.add(front)  # the link leaves the port here
        for w in order:
            tried = []
            for d in CARDINALS:
                ct, cd = _output(gd, p, w, d)
                start = ct.neighbor(cd)
                if not grid.free(start):
                    continue
                own = frozenset(k for k, lab in grid.fluid_ports.items() if lab == fluid)
                own |= {(ct, cd)}
                net = {q.position.floor() for q in pipes if q.name == p.pipe}
                goals = frozenset(
                    n for t in net for n in (t.neighbor(x) for x in CARDINALS) if n not in net
                )
                if start in goals or any(start.neighbor(x) in net for x in CARDINALS):
                    path = [Placement(p.pipe, start.center())]
                else:
                    try:
                        path = rpipe.search(
                            grid,
                            start,
                            cd,
                            start,
                            own,
                            frozenset(),
                            f"well {w}",
                            p.pipe,
                            p.pipe_to_ground,
                            goals=goals,
                        )
                    except RouteError:
                        continue
                tried.append((len(path), d.quarter_turns, d, path))
            if not tried:
                raise _WellBoxed(f"no pipe from the pumpjack on {w} to the network", w)
            _, _, d, path = min(tried, key=lambda x: (x[0], x[1]))
            jack = Placement(p.drill, w.center(), d)
            jacks.append(jack)
            grid.add([jack], "jack", fluid_all=fluid)
            grid.add(path, "net", fluid_all=fluid)
            pipes += path
        poles = self._poles(gd, p, grid, jacks, stub)
        placements = jacks + pipes + poles
        fluids = {len(jacks) + k: fluid for k in range(len(pipes))}
        ts = [q.position.floor() for q in pipes]
        extent = (
            max(
                max(t.x for t in ts) - min(t.x for t in ts),
                max(t.y for t in ts) - min(t.y for t in ts),
            )
            + 1
        )
        rate = sum(w[1] for w in wells)
        buffer = sum(_volume(gd, q.name) for q in pipes) + len(jacks) * _volume(gd, p.drill)
        ifaces = [
            Interface(
                "fluid",
                fluid,
                stub,
                out_dir,
                None,
                rate,
                "output",
                [
                    "mining productivity 0 (no research)",
                    f"{len(jacks)} pumpjacks; each cycle lowers its well (infinite_depletion)",
                ],
                rate_profile=RateProfile.fixed(rate),
                entity=p.pipe,
                temperature=gd.fluids[fluid].default_temperature if fluid in gd.fluids else None,
                segment_extent=extent,
                buffer_items=buffer,
            ),
            Interface(
                "power",
                None,
                poles[0].position.floor(),
                Direction.N,
                None,
                None,
                "input",
                [f"connect a {p.pole}-compatible wire to this pole"],
                entity=p.pole,
                position=poles[0].position,
            ),
        ]
        plo, phi = patch.bounds
        meta: dict[str, Any] = {
            "family": self.family,
            "params": asdict(p),
            "machine": p.drill,
            "icon": fluid,
            "fluids": fluids,
            "anchor": {
                "resource": p.resource,
                "patch_bounds": [[plo.x, plo.y], [phi.x, phi.y]],
                "patch_tiles": len(patch.tiles),
                "total_amount": patch.total_amount,
                "drills": len(jacks),
                "wells": [
                    {
                        "tile": [w.x, w.y],
                        "amount": patch.amounts.get(w, 0),
                        "rate": round(a, 4),
                        "rate_end": round(b, 4),
                    }
                    for w, a, b in wells
                ],
                "rate": rate,
                "rate_after_window": end_rate,
                "window_s": p.window_s,
                "first_dry_s_lower_bound": None,  # infinite: the yield falls, never to 0
                "est_depletion_s": None,
            },
            "pipes": len(pipes),
            "undergrounds": sum(1 for q in pipes if q.name == p.pipe_to_ground) // 2,
            "poles": len(poles),
        }
        unit = Unit(Layout(placements), ifaces, meta)
        bad = [v for v in self.invariants(unit, gd, terrain)]
        if bad:
            raise Infeasible(
                "oil field invalid: " + "; ".join(f"{v.code}: {v.message}" for v in bad)
            )
        return unit

    def _poles(
        self, gd: GameData, p: OilFieldParams, grid: RouteGrid, jacks: list[Placement], near: Tile
    ) -> list[Placement]:
        out: list[Placement] = []
        for k, j in enumerate(jacks):
            jt = j.tiles(gd)
            if out and any(pole.supply_tiles(gd, p.pole, q.position) & jt for q in out):
                continue
            ref = out[-1].position.floor() if out else near
            best = None
            x0 = min(t.x for t in jt) - 4
            y0 = min(t.y for t in jt) - 4
            for x in range(x0, x0 + 11):
                for y in range(y0, y0 + 11):
                    t = Tile(x, y)
                    c = footprint.center_at_tile(gd, p.pole, t)
                    if not all(
                        grid.free(q) for q in footprint.tiles_of(gd, p.pole, c, Direction.N)
                    ):
                        continue
                    if not pole.supply_tiles(gd, p.pole, c) & jt:
                        continue
                    key = (abs(x - ref.x) + abs(y - ref.y), y, x)
                    if best is None or key < best[0]:
                        best = (key, c)
            if best is None:
                raise Infeasible(f"no room for a pole next to pumpjack {k}")
            q = Placement(p.pole, best[1])
            if out:
                prev = out[-1]
                hop = rpower.chain(
                    grid, p.pole, (prev.name, prev.position), (q.name, q.position), "field power"
                )
                grid.add(hop, "power")
                out += hop
            grid.add([q], "power")
            out.append(q)
        return out

    def invariants(
        self, unit: Unit, gd: GameData, terrain: Terrain | None = None
    ) -> list[Violation]:
        out = validate_unit(unit, gd, terrain.resources if terrain is not None else None)
        if terrain is not None:
            for k, q in enumerate(unit.layout.placements):
                bad = [t for t in q.tiles(gd) if not terrain.can_build(t)]
                if bad:
                    out.append(
                        Violation(
                            "terrain.unbuildable", f"#{k} {q.name} on {bad[0]}", frozenset(bad)
                        )
                    )
        return out


def generate(p: OilFieldParams, gd: GameData, patch: Patch, terrain: Terrain) -> Unit:
    return OilField().generate(p, gd, patch, terrain)


def predict(unit: Unit, gd: GameData, rs: Any = None) -> dict[str, Any]:
    """The field's output under a force state: every well's rate x (1 + mining
    productivity). Whether the pumpjack takes the mining productivity bonus is checked
    by the site measurement (VERIFY §15)."""
    bonus = 1.0 + (rs.mining_drill_productivity_bonus if rs is not None else 0.0)
    a = unit.meta["anchor"]
    return {"throughput": a["rate"] * bonus, "throughput_end": a["rate_after_window"] * bonus}


def field_reach(gd: GameData, resource: str) -> int | None:
    """The clustering radius of a resource's patches (None: 4-connected tiles)."""
    return gd.resource(resource).resource_patch_search_radius if resource in gd.resources else None


__all__ = [
    "FAMILY",
    "OilField",
    "OilFieldParams",
    "amount_after",
    "choose_wells",
    "field_reach",
    "generate",
    "predict",
    "well_rate",
]
