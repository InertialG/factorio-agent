"""The generator families a variant file can name, and what each puts in a row.

A family knows its parameter dataclass, its **inputs** (member fields that are not
parameters: a terrain snapshot, a patch id, an answer file), how to build a member
(``build``), which hard metrics go in the row (``describe``), which of them a preset
ranks (``metrics``), and how a finalist is measured (``measure``, needs a server:
``map_gen`` names the map, None for the flat test map). Families:

- ``direct-chain`` (:class:`fgen.gen.direct_chain.DirectChainParams`): the periodic
  solver; the row carries the period statistics.
- ``smelting`` (:class:`fgen.gen.smelting_row.SmeltingRowParams`).
- ``mining`` (:class:`fgen.gen.mining_patch.MiningPatchParams`), inputs ``terrain`` (a
  snapshot file written by ``fgen ask site --snapshot-out``, or ``painted:<case>`` for a
  painted case of :mod:`fgen.gen.mining_sweep`) and ``patch`` (a candidate id,
  :func:`fgen.site.decide.patch_id`; omitted: the default answer, the nearest candidate
  of ``resource``). The snapshot is read as it will be after clearing
  (:func:`fgen.site.decide.cleared`), like the judgment questions.
- ``site`` (:class:`SiteParams`: product, rate, mined resources, chain parameters per
  product), inputs ``terrain`` and ``decisions`` (an answer file under
  ``config/decisions/``, or omitted for the default answer). The row is the
  characterization row of ``fgen sweep site`` (case name ``<case>@<answer>``), planned
  and routed offline on the snapshot; measuring re-runs the real-map flow (clear ->
  snapshot -> plan -> route -> deploy) in an ore-map server.

Measurement options are the sweeps' (``warmup_s`` and friends from the CLI); game time
is counted in ticks by the harnesses, as in ``characterization/``.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from fgen.data.runtime import NO_RESEARCH, RuntimeState
from fgen.data.schema import GameData
from fgen.gen.sweep import _jsonable, blueprint_sha, format_interface
from fgen.layout.model import Unit
from fgen.layout.render import to_ascii
from fgen.solve.preset import MACHINE_TYPES
from fgen.terrain.model import Patch, Terrain

CHARS = {"pipe-to-ground": "u"}
PERIOD_KEYS = (
    "width",
    "height",
    "area",
    "machines",
    "poles",
    "inserters",
    "pipes",
    "seconds",
    "proven",
    "timed_out",
    "wall_capped",
    "unproven_infeasible",
    "preset",
    "metrics",
    "entities",
    "backend",
)
PAINTED = "painted:"


@dataclass
class Built:
    """What a member's build returns: the unit (whose blueprint the row hashes) and
    whatever the family needs to describe or measure it."""

    unit: Unit
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MeasureOpts:
    warmup_s: float = 60.0
    sample_s: float = 10.0
    samples: int = 6
    speed: float = 64.0


class Family:
    name = ""
    params: type = object
    period = False
    inputs: tuple[str, ...] = ()
    map_gen: str | None = None  # the map a finalist is measured on (None: flat test map)

    def build(self, params: Any, inputs: dict[str, Any], gd: GameData, *, suggest: bool) -> Built:
        raise NotImplementedError

    def check(self, params: Any) -> None:
        """Value checks a variant file fails on at load time (``ValueError``), beyond the
        field names: the task-level constraint fields' types (plan-phase9 F2)."""

    def describe(self, b: Built, gd: GameData) -> dict[str, Any]:
        u = b.unit
        return {
            "predicted": _jsonable(self.predict(b, gd)),
            "blueprint_sha": blueprint_sha(u, gd),
            "render": to_ascii(u.layout, gd, chars=CHARS),
            "interfaces": [format_interface(i) for i in u.interfaces],
        }

    def predict(self, b: Built, gd: GameData, rs: RuntimeState = NO_RESEARCH) -> dict[str, Any]:
        raise NotImplementedError

    def metrics(self, row: dict[str, Any]) -> dict[str, Any]:
        """The values a preset's terms are read from (missing terms rank last)."""
        return {"area": (row.get("predicted") or {}).get("area")}

    def unit_metrics(self, row: dict[str, Any]) -> dict[str, Any]:
        """The values a unit preset's terms (:data:`fgen.solve.preset.UNIT_PRESETS`, with
        ``machines``) are read from: the family's metrics plus the unit's machines."""
        return {**self.metrics(row), "machines": (row.get("predicted") or {}).get("machines")}

    def measure(
        self, srv: Any, gd: GameData, params: Any, inputs: dict[str, Any], b: Built, o: MeasureOpts
    ) -> dict[str, Any]:
        raise NotImplementedError

    def measured_rate(self, m: dict[str, Any]) -> float | None:
        """The measured product rate (items/s over the sampled ticks)."""
        return m.get("throughput")


def _unit_measure(srv: Any, gd: GameData, unit: Unit, warmup_s: float, o: MeasureOpts) -> dict:
    from fgen.sim.measure import RconCharacterizer

    ch = RconCharacterizer(srv, gd)
    try:
        return ch.measure(
            unit, warmup_s=warmup_s, sample_s=o.sample_s, samples=o.samples, speed=o.speed
        )
    finally:
        ch.clear(unit)


class DirectChainFamily(Family):
    name = "direct-chain"
    period = True

    def __init__(self) -> None:
        from fgen.gen.direct_chain import DirectChainParams

        self.params = DirectChainParams

    def build(self, params: Any, inputs: dict[str, Any], gd: GameData, *, suggest: bool) -> Built:
        from fgen.gen import direct_chain as dc

        return Built(dc.generate(params, gd, suggest=suggest))

    def check(self, params: Any) -> None:
        for f in ("max_area", "max_period_area", "max_machines"):
            v = getattr(params, f)
            if v is not None and (isinstance(v, bool) or not isinstance(v, int) or v <= 0):
                raise ValueError(f"{self.name}: {f} must be a positive integer or null, got {v!r}")
        al = params.allowed_entities
        if not isinstance(al, tuple) or not all(isinstance(n, str) and n for n in al):
            raise ValueError(f"{self.name}: allowed_entities must be a list of names, got {al!r}")
        if not isinstance(params.maximize_rate, bool):  # plan-phase10 10A
            raise ValueError(
                f"{self.name}: maximize_rate must be true or false, got {params.maximize_rate!r}"
            )

    def predict(self, b: Built, gd: GameData, rs: RuntimeState = NO_RESEARCH) -> dict[str, Any]:
        from fgen.gen import direct_chain as dc

        return dc.predict(b.unit, gd, rs)

    def describe(self, b: Built, gd: GameData) -> dict[str, Any]:
        out = super().describe(b, gd)
        u = b.unit
        per = dict(u.meta["period"])
        p = {k: per.get(k) for k in PERIOD_KEYS if k in per}
        phases = per.get("phases") or {}
        p["first_feasible_s"] = phases.get("first_feasible_s")
        p["phases"] = dict(phases)
        p["periods"] = u.meta.get("periods")
        p["ratio"] = u.meta.get("ratio")
        # E1: the period type and sub-palette level the unit came from (the names the
        # selection fields take), and the unit-level terms of the unit presets
        p["type"] = u.meta.get("period_type")
        p["level"] = u.meta.get("level")
        mt = per.get("metrics") or {}
        k = u.meta.get("periods") or 1
        if mt:
            p["unit_metrics"] = {
                "machines": self.predict(b, gd)["machines"],
                **{t: mt[t] * k for t in ("area", "poles", "inserters") if t in mt},
                "cost": None if mt.get("cost_units") is None else round(mt["cost_units"] * k, 6),
                "kinds": mt.get("kinds"),
            }
        out["period"] = _jsonable(p)
        if u.meta.get("max_rate") is not None:  # plan-phase10 10A: the rate as the objective
            out["max_rate"] = _jsonable(u.meta["max_rate"])
        return out

    def metrics(self, row: dict[str, Any]) -> dict[str, Any]:
        m = dict((row.get("period") or {}).get("metrics") or {})
        return m or super().metrics(row)

    def unit_metrics(self, row: dict[str, Any]) -> dict[str, Any]:
        """The unit presets' terms (machines, the period terms times ``k``)."""
        m = dict((row.get("period") or {}).get("unit_metrics") or {})
        return m or super().unit_metrics(row)

    def measure(self, srv, gd, params, inputs, b, o):  # type: ignore[no-untyped-def]
        from fgen.gen.direct_chain_sweep import warmup_s

        return _unit_measure(srv, gd, b.unit, warmup_s(b.unit, gd, o.warmup_s), o)


class SmeltingFamily(Family):
    name = "smelting"

    def __init__(self) -> None:
        from fgen.gen.smelting_row import SmeltingRowParams

        self.params = SmeltingRowParams

    def build(self, params: Any, inputs: dict[str, Any], gd: GameData, *, suggest: bool) -> Built:
        from fgen.gen import smelting_row as sr

        return Built(sr.generate(params, gd))

    def predict(self, b: Built, gd: GameData, rs: RuntimeState = NO_RESEARCH) -> dict[str, Any]:
        from fgen.gen import throughput as tp

        return tp.predict(b.unit, gd, rs)

    def measure(self, srv, gd, params, inputs, b, o):  # type: ignore[no-untyped-def]
        return _unit_measure(srv, gd, b.unit, o.warmup_s, o)


# ---- terrain inputs ----------------------------------------------------------------------

_TERRAIN: dict[str, tuple[Terrain, Patch | None]] = {}  # per process: snapshots are big


def load_terrain(ref: str) -> tuple[Terrain, Patch | None]:
    """``painted:<case>`` (the painted case's terrain and patch) or a snapshot file (read
    as after clearing; no patch). Cached per process."""
    if ref not in _TERRAIN:
        if ref.startswith(PAINTED):
            from fgen.gen import mining_sweep as ms

            name = ref[len(PAINTED) :]
            case = next((c for c in ms.CASES if c.name == name), None)
            if case is None:
                raise ValueError(f"no painted case {name!r}; known: {[c.name for c in ms.CASES]}")
            patch, terrain = ms.case_terrain(case)
            _TERRAIN[ref] = (terrain, patch)
        else:
            from fgen.site import decide
            from fgen.terrain.model import load_terrain as load

            if not Path(ref).exists():
                raise FileNotFoundError(
                    f"terrain snapshot {ref} not found (write one with `fgen ask site "
                    "--snapshot-out FILE`)"
                )
            _TERRAIN[ref] = (decide.cleared(load(ref)), None)
    return _TERRAIN[ref]


def _need(inputs: dict[str, Any], key: str, family: str) -> Any:
    if inputs.get(key) is None:
        raise ValueError(f"{family}: the variant set needs `{key}`")
    return inputs[key]


class MiningFamily(Family):
    name = "mining"
    inputs = ("terrain", "patch")

    def __init__(self) -> None:
        from fgen.gen.mining_patch import MiningPatchParams

        self.params = MiningPatchParams

    def choose(self, params: Any, inputs: dict[str, Any]) -> tuple[Terrain, Patch]:
        from fgen.site import decide

        terrain, painted = load_terrain(_need(inputs, "terrain", self.name))
        want = inputs.get("patch")
        if want is None and painted is not None:
            return terrain, painted
        resource = want.split("@")[0] if want else params.resource
        d = decide.Decisions(patches={resource: want} if want else {})
        patch = d.choose(
            terrain, resource, min_tiles=1 if painted is not None else decide.MIN_TILES
        )
        if patch is None:
            raise ValueError(f"no {resource} candidate in {inputs['terrain']}")
        return terrain, patch

    def build(self, params: Any, inputs: dict[str, Any], gd: GameData, *, suggest: bool) -> Built:
        from dataclasses import replace

        from fgen.gen.mining_patch import MiningPatch
        from fgen.site import decide

        terrain, patch = self.choose(params, inputs)
        if params.resource != patch.resource:
            params = replace(params, resource=patch.resource)  # the patch names its resource
        unit = MiningPatch().generate(params, gd, patch, terrain, _suggest=suggest)
        return Built(unit, {"terrain": terrain, "patch": patch, "patch_id": decide.patch_id(patch)})

    def predict(self, b: Built, gd: GameData, rs: RuntimeState = NO_RESEARCH) -> dict[str, Any]:
        from fgen.gen import mining_sweep as ms

        c = ms.contract(b.unit) if "suggestions" in b.unit.meta else None
        rates = ms.predicted(c, rs) if c else [i.rate or 0.0 for i in b.unit.interfaces]
        w, h = b.unit.layout.size(gd)
        a = b.unit.meta["anchor"]
        return {
            "area": w * h,
            "machines": a["drills"],
            "throughput": sum(rates),
            "contract": sum(
                i.rate or 0.0 for i in b.unit.interfaces if i.kind == "item" and i.role == "output"
            ),
            "first_dry_s_lower_bound": a.get("first_dry_s_lower_bound"),
            "est_depletion_s": a.get("est_depletion_s"),
            "runtime": rs.to_json(),
        }

    def describe(self, b: Built, gd: GameData) -> dict[str, Any]:
        from fgen.gen.mining_patch import render

        out = super().describe(b, gd)
        out["render"] = render(b.unit, gd, b.extra["terrain"])
        out["patch"] = {"id": b.extra["patch_id"], "shape": b.extra["patch"].describe()}
        out["poles"] = b.unit.meta.get("poles")
        out["dropped_by_reason"] = b.unit.meta.get("dropped_by_reason")
        return out

    def metrics(self, row: dict[str, Any]) -> dict[str, Any]:
        return {"area": (row.get("predicted") or {}).get("area"), "poles": row.get("poles")}

    def measure(self, srv, gd, params, inputs, b, o):  # type: ignore[no-untyped-def]
        """Painted like ``fgen sweep mining --measure``: the patch's ore (from the
        snapshot) painted on the flat test map at its own tiles, the unit at the world
        origin, the sweep's measurement options."""
        from fgen.gen import mining_sweep as ms
        from fgen.sim import mining
        from fgen.sim.measure import RconCharacterizer
        from fgen.sim.terrain import RconTerrain

        patch: Patch = b.extra["patch"]
        lo, hi = patch.bounds
        area = (lo.translate(-12, -12), hi.translate(12, 12))
        rt = RconTerrain(srv.rcon)
        rt.generate(area)
        rt.clear_resources(area)
        res = {t: (patch.resource, patch.amounts[t]) for t in patch.tiles}
        rt.paint(res)
        try:
            m = mining.measure_unit(RconCharacterizer(srv, gd, origin=mining.ORIGIN), b.unit)
        finally:
            rt.clear_resources(area)
        if "suggestions" in b.unit.meta:
            m.update(ms.compare(ms.contract(b.unit), m))
        return m

    def measured_rate(self, m: dict[str, Any]) -> float | None:
        st = m.get("sink_throughput")
        return sum(st) if st else None


# ---- site ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SiteParams:
    """A science (or any) station planned by :func:`fgen.gen.site_sweep.station_plan`:
    ``product`` at ``rate``/s, mines on the ``resources`` (patches chosen by the answer
    file, default the nearest), ``chains`` = direct-chain parameter overrides per
    product (a product left out takes the defaults), ``mining`` = overrides on the mines'
    base parameters, ``window_s`` = no drill may run dry within it (None: the
    real-map measurement's base window, ``site_measure.RED_MEASURE``). ``ore_budget``
    (plan-phase9 F2) = items/s available per resource: a station whose ore demand (from
    the recipes, :func:`fgen.site.decide.ore_budget`) exceeds it is refused before
    planning (``task constraint``), never shrunk to fit; empty = no budget. ``power``
    (plan-phase10 10C): ``fixture`` = an energy-interface fixture (before 10C),
    ``steam`` = a steam plant on the shore nearest the fuel's patch, its fuel supplied
    like any material (list the fuel's resource in ``resources`` to mine it). ``water``
    (plan-phase10 10D): ``fixture`` = a fluid the shore gives (water) comes from a fluid
    fixture, ``pump`` = from an offshore pump anchored on the shore nearest the patches
    upstream of its consumer (``fgen.gen.water``). ``headroom`` (plan-phase10 10G, B12):
    the product's chain is sized to ``rate x (1 + headroom)`` and everything upstream to
    its contracts (as the steam plant's own headroom); the row keeps ``rate`` as its
    target and name; 0 = sized to exactly ``rate``."""

    product: str
    rate: float
    resources: tuple[str, ...]
    chains: dict[str, dict[str, Any]] = field(default_factory=dict)
    mining: dict[str, Any] = field(default_factory=dict)
    window_s: float | None = None
    ore_budget: dict[str, float] = field(default_factory=dict)
    power: str = "fixture"
    water: str = "fixture"
    headroom: float = 0.0


# SiteParams fields added later at the values that change nothing: left out of a row's
# params (and so of the resume key), as the direct chain's ``params_json`` does
SITE_DEFAULTS: dict[str, Any] = {
    "ore_budget": {},
    "power": "fixture",
    "water": "fixture",
    "headroom": 0.0,
}


def base_window() -> float:
    from fgen.sim.site_measure import RED_MEASURE as m

    return m["warmup_s"] + m["samples"] * m["sample_s"]


def site_case(product: str, rate: float, decisions: Any) -> str:
    """The ``fgen sweep site`` case name (``red-science-0.5``, ``green-science-1``,
    otherwise ``<product>-<rate>``) with ``@<answer>`` under an answer file."""
    from fgen.gen import site_sweep as ss
    from fgen.sim.site_measure import case_name

    names = {ss.RED_RECIPE: ss.red_case, ss.GREEN_RECIPE: ss.green_case}
    case = names[product](rate) if product in names else f"{product}-{rate:g}"
    return case_name(case, decisions)


class SiteFamily(Family):
    name = "site"
    params = SiteParams
    inputs = ("terrain", "decisions")
    map_gen = "ore-map-gen-settings.json"  # fgen.sim.mining.ORE_MAP

    @staticmethod
    def decisions(inputs: dict[str, Any]) -> Any:
        from fgen.site.decide import Decisions

        ref = inputs.get("decisions")
        return Decisions.load(ref) if ref else None

    @staticmethod
    def spec(
        p: SiteParams,
        terrain: Terrain,
        patches: dict[str, Patch],
        window: float,
        dec: Any,
        units: dict | None = None,
        suggest: bool = True,
    ) -> Any:
        from fgen.gen import site_sweep as ss
        from fgen.gen.direct_chain import DirectChainParams
        from fgen.gen.mining_patch import MiningPatchParams

        return ss.StationSpec(
            p.product,
            p.rate,
            patches,
            window,
            chains={k: DirectChainParams(**_tuples(v)) for k, v in p.chains.items()},
            mining=MiningPatchParams(**{"max_belts": 1, **p.mining}) if p.mining else None,
            units=units if units is not None else {},
            costs=dec.place_costs if dec else None,
            route_costs=dec.route_costs if dec else None,
            order_priority=dec.order_priority if dec else None,
            suggest=suggest,
            power=p.power,
            water=p.water,
            headroom=p.headroom,
        )

    def check(self, params: Any) -> None:
        if params.power not in ("fixture", "steam"):
            raise ValueError(f"{self.name}: power must be fixture or steam, got {params.power!r}")
        if params.water not in ("fixture", "pump"):
            raise ValueError(f"{self.name}: water must be fixture or pump, got {params.water!r}")
        h = params.headroom
        if not isinstance(h, int | float) or isinstance(h, bool) or h < 0:
            raise ValueError(f"{self.name}: headroom must be a number >= 0, got {h!r}")
        b = params.ore_budget
        if not isinstance(b, dict) or not all(
            isinstance(k, str) and isinstance(v, int | float) and not isinstance(v, bool) and v >= 0
            for k, v in b.items()
        ):
            raise ValueError(
                f"{self.name}: ore_budget must map resources to items/s >= 0, got {b!r}"
            )

    def build(self, params: Any, inputs: dict[str, Any], gd: GameData, *, suggest: bool) -> Built:
        from fgen.gen import site_sweep as ss
        from fgen.site.build import require_supply
        from fgen.site.decide import DEFAULT

        p: SiteParams = params
        if p.ore_budget:  # F2: judged from the recipes before anything is planned
            from fgen.site import decide

            decide.require_ore_budget(
                decide.ore_budget(gd, p.product, p.rate, p.resources, p.ore_budget)
            )
        terrain, _ = load_terrain(_need(inputs, "terrain", self.name))
        dec = self.decisions(inputs)
        d = dec or DEFAULT
        patches = {}
        for res in p.resources:
            patch = d.choose(terrain, res, gd=gd)
            if patch is None:
                raise ValueError(f"no {res} candidate in {inputs['terrain']}")
            patches[res] = patch
        window = p.window_s if p.window_s is not None else base_window()
        plan = ss.station_plan(
            gd, terrain, self.spec(p, terrain, patches, window, dec, suggest=suggest)
        )
        require_supply(plan)  # 10G B10: a short mine fails here, not after routing
        site, conn, log = ss.plan_and_connect(plan, gd)
        case = site_case(p.product, p.rate, dec)
        row, _ = ss.plan_row(case, site, gd, placement=log)
        lay = conn.site_layout(site)
        unit = Unit(lay, meta={"icon": p.product})
        return Built(
            unit, {"site": site, "conn": conn, "row": row, "case": case, "window_s": window}
        )

    def predict(self, b: Built, gd: GameData, rs: RuntimeState = NO_RESEARCH) -> dict[str, Any]:
        from fgen.gen import site_sweep as ss

        site, conn, row = b.extra["site"], b.extra["conn"], b.extra["row"]
        pred = ss.predict(site, gd, rs)
        # the product leaves the top unit into a sink fixture
        top = [
            p
            for p in row["ports"]
            if p.get("sink") and p["role"] == "output" and p["port"].split("#")[0] == ss.TOP_NAME
        ]
        lay = conn.site_layout(site)
        lo, hi = lay.bounds(gd)
        fill = ss.fill_time(site, conn, gd, rs)
        machines = sum(1 for q in lay.placements if gd.entity(q.name).type in MACHINE_TYPES)
        return {
            "area": (hi.x - lo.x + 1) * (hi.y - lo.y + 1),
            "machines": machines,
            "throughput": sum(pred.get(p["port"], 0.0) for p in top),
            "fill_s": fill.get("seconds"),
            "runtime": rs.to_json(),
        }

    def describe(self, b: Built, gd: GameData) -> dict[str, Any]:
        from fgen.gen.sweep import blueprint_sha as sha

        row = b.extra["row"]
        counts: dict[str, int] = {}
        for q in b.unit.layout.placements:
            t = gd.entity(q.name).type
            counts[t] = counts.get(t, 0) + 1
        routes = row["connection"]["routes"]
        site = b.extra["site"]
        return {
            "case": b.extra["case"],
            "predicted": _jsonable(self.predict(b, gd)),
            "blueprint_sha": sha(b.unit, gd),
            "render": row["render"],
            "interfaces": [],
            "site": {
                "window_s": b.extra["window_s"],
                "units": len(row["site"]["units"]),
                "routes": len(routes),
                "entities_by_type": dict(sorted(counts.items())),
                "anchors": row["anchors"],
                "placement_attempts": len(row["placement"] or []),
                "params": row["params"],
                "ports": row["ports"],
                "checks": row["connection"]["checks"],
                "warnings": row["connection"]["warnings"],
                "chains": site_chains(site, gd),
            },
        }

    def metrics(self, row: dict[str, Any]) -> dict[str, Any]:
        by = (row.get("site") or {}).get("entities_by_type") or {}
        return {
            "area": (row.get("predicted") or {}).get("area"),
            "poles": by.get("electric-pole"),
            "inserters": by.get("inserter"),
        }

    def measure(self, srv, gd, params, inputs, b, o):  # type: ignore[no-untyped-def]
        """The real-map flow (``site_measure.station_rows``) for this member: choose the
        answer's patches in the server's own snapshot, clear, snapshot, plan with the
        window the buffers need, route, deploy, measure; its options are the site
        sweep's (``RED_MEASURE``), not ``o``. The measured plan may differ from the
        offline row (the warm-up window grows to the estimated fill time; the clearing
        is the real one): ``same_render`` says whether it did."""
        import json

        from fgen.gen import site_sweep as ss
        from fgen.sim import mining, site_measure
        from fgen.sim.server import REPO_CONFIG
        from fgen.site.build import require_supply

        p: SiteParams = params
        dec = self.decisions(inputs)
        terrain, _ = load_terrain(inputs["terrain"])
        lo, hi = terrain.bounds()
        radius = max(-lo.x, -lo.y, hi.x + 1, hi.y + 1)
        seed = json.loads((REPO_CONFIG / mining.ORE_MAP).read_text()).get("seed")

        def planner(gd, snap, patches, rate, *, window_s, units, decisions):  # type: ignore[no-untyped-def]
            spec = self.spec(p, snap, patches, window_s, decisions, units)
            plan = ss.station_plan(gd, snap, spec)
            require_supply(plan)  # 10G B10
            return plan

        (row,) = site_measure.station_rows(
            srv,
            gd,
            planner,
            lambda r: site_case(p.product, r, None),
            (p.rate,),
            "fgen compare finalist",
            radius=radius,
            margin=45,
            seed=seed,
            keep_last=False,
            decisions=dec,
            resources=p.resources,
            power=p.power,
            pumps_near=tuple(ss.pump_resources(gd, p.product, p.resources))
            if p.water == "pump"
            else (),
        )
        out = dict(row.get("measured") or {})
        out["judged"] = row.get("judged")
        out["infeasible"] = row.get("infeasible")
        out["case"] = row["case"]
        out["product"] = p.product
        out["same_render"] = row.get("render") == b.extra["row"]["render"]
        return out

    def measured_rate(self, m: dict[str, Any]) -> float | None:
        from fgen.gen import site_sweep as ss

        ports = ((m.get("judged") or {}).get("ports")) or []
        got = [
            p.get("measured")
            for p in ports
            if p["port"].split("#")[0] == ss.TOP_NAME and p.get("material") == m.get("product")
        ]
        got = [x for x in got if x is not None]
        return sum(got) if got else None


def site_chains(site: Any, gd: GameData) -> list[dict[str, Any]]:
    """Every direct chain inside a site (plan-phase10 10G, B4): the unit's name, recipe,
    the rate it was solved at, its period type, level and period count, machines, and
    its ``blueprint_sha`` (the unit as generated, before placement: the key of the
    blueprint library's entry and of a ``direct-chain`` table row of the same unit)."""
    return chain_rows([(pu.name, pu.unit) for pu in site.units], gd)


def chain_rows(units: list[tuple[str, Unit]], gd: GameData) -> list[dict[str, Any]]:
    """:func:`site_chains` over ``(name, unit)`` pairs (a plan's free units too)."""
    from fgen.gen import direct_chain as dc
    from fgen.gen.sweep import blueprint_sha as sha

    out = []
    for name, unit in units:
        m = unit.meta
        if m.get("family") != dc.DirectChain.family:
            continue
        params = m.get("params") or {}
        out.append(
            {
                "unit": name,
                "recipe": params.get("recipe"),
                "rate": params.get("target_rate"),
                "machine": params.get("machine"),
                "type": m.get("period_type"),
                "level": m.get("level"),
                "periods": m.get("periods"),
                "machines": sum(
                    1 for q in unit.layout.placements if gd.entity(q.name).type in MACHINE_TYPES
                ),
                "blueprint_sha": sha(unit, gd),
            }
        )
    return out


def _tuples(d: dict[str, Any]) -> dict[str, Any]:
    return {k: tuple(v) if isinstance(v, list) else v for k, v in d.items()}


def registry() -> dict[str, Family]:
    fams: list[Family] = [DirectChainFamily(), SmeltingFamily(), MiningFamily(), SiteFamily()]
    return {f.name: f for f in fams}


def params_json(params: Any) -> dict[str, Any]:
    from fgen.gen import direct_chain as dc

    if isinstance(params, dc.DirectChainParams):  # E1 / F2 fields at defaults: out
        return _jsonable(dc.params_json(params))
    d = asdict(params)
    if isinstance(params, SiteParams):  # F2: the ore budget only when set
        d = {k: v for k, v in d.items() if not (k in SITE_DEFAULTS and v == SITE_DEFAULTS[k])}
    return _jsonable(d)


__all__ = [
    "Built",
    "Family",
    "MeasureOpts",
    "SiteParams",
    "load_terrain",
    "registry",
    "site_case",
]
