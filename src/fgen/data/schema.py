"""Dataclasses mirroring the subset of Factorio ``data.raw`` that fgen reads.

Field names intentionally match ``data.raw`` (and ``factorio --dump-data``) so that a
real dump can be loaded without renaming. Only fields the geometry library, the
validator or the generators actually read are present; see ``loader.fields_used()``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

type Vector = tuple[float, float]
type BoundingBox = tuple[Vector, Vector]

_SI_PREFIX = {"": 1.0, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9, "T": 1e12, "P": 1e15}
_ENERGY_RE = re.compile(r"^\s*([0-9.eE+-]+)\s*([kKMGTP]?)([WJ])\s*$")


def parse_energy(value: str | float | int) -> float:
    """Parse a Factorio energy string such as ``"90kW"`` or ``"4MJ"``.

    Returns watts for ``W`` and joules for ``J``. Plain numbers are returned as-is.
    """
    if isinstance(value, int | float):
        return float(value)
    m = _ENERGY_RE.match(value)
    if not m:
        raise ValueError(f"unparseable energy value: {value!r}")
    number, prefix, _unit = m.groups()
    return float(number) * _SI_PREFIX[prefix]


@dataclass(frozen=True)
class EnergySource:
    type: str  # "electric" | "burner" | "void" | "heat" | "fluid"
    fuel_categories: tuple[str, ...] = ()
    drain: str | None = None  # electric: constant draw while connected (inserters)
    effectivity: float | None = None  # burner: share of the fuel's energy used


@dataclass(frozen=True)
class PipeConnection:
    """2.0 pipe connection: ``position`` lies inside the entity (relative to its centre,
    for the north-facing entity) and ``direction`` points outward from that tile."""

    position: Vector
    direction: int
    connection_type: str = "normal"  # "normal" | "underground" | "linked"
    flow_direction: str = "input-output"
    max_underground_distance: int | None = None


@dataclass(frozen=True)
class FluidBox:
    pipe_connections: tuple[PipeConnection, ...] = ()
    production_type: str | None = None  # crafting machines: "input" | "output"
    volume: float | None = None  # fluid units the box holds (phase 10: link buffers)
    filter: str | None = None  # the only fluid the box takes (boiler: water / steam)


@dataclass(frozen=True)
class TileRule:
    """One ``tile_buildability_rules`` entry (offshore pump): the ``area`` (relative to
    the north-facing entity's centre) must lie on tiles of the ``required`` collision
    layers (plan-phase10 10C; 2.1.23: the pump's own tile needs ``ground_tile``, the
    area north of it ``water_tile``)."""

    area: BoundingBox
    required: tuple[str, ...] = ()


@dataclass(frozen=True)
class EntityProto:
    name: str
    type: str
    collision_box: BoundingBox
    tile_width: int | None = None
    tile_height: int | None = None
    flags: tuple[str, ...] = ()
    energy_source: EnergySource | None = None
    energy_usage: str | None = None
    # inserter
    pickup_position: Vector | None = None
    insert_position: Vector | None = None
    rotation_speed: float | None = None
    extension_speed: float | None = None
    energy_per_movement: str | None = None
    bulk: bool = False
    # electric-pole
    supply_area_distance: float | None = None
    maximum_wire_distance: float | None = None
    # transport-belt / underground-belt / splitter
    speed: float | None = None
    max_distance: int | None = None
    # furnace / assembling-machine
    crafting_speed: float | None = None
    crafting_categories: tuple[str, ...] = ()
    # mining-drill
    mining_speed: float | None = None
    resource_searching_radius: float | None = None
    vector_to_place_result: Vector | None = None
    resource_categories: tuple[str, ...] = ()
    drops_full_belt_stacks: bool = False
    # fluids
    fluid_box: FluidBox | None = None
    output_fluid_box: FluidBox | None = None
    # crafting machines (2.0+): ``fluid_boxes`` list, each with a ``production_type``
    fluid_boxes: tuple[FluidBox, ...] = ()
    fluid_boxes_off_when_no_fluid_recipe: bool = False
    use_mirroring: bool = False
    max_underground_distance: int | None = None
    # container (and cargo wagon)
    inventory_size: int | None = None
    # rolling stock (plan-phase16): cars couple ``joint_distance + connection_distance``
    # apart; the selection box's long half is where a stopped lead car's centre sits
    # behind its train stop (VERIFY §32)
    selection_box: BoundingBox | None = None
    joint_distance: float | None = None
    connection_distance: float | None = None
    # plan-phase10 10C: steam power (inserter rotation energy; boiler; generator; pump)
    energy_per_rotation: str | None = None
    energy_consumption: str | None = None  # boiler
    target_temperature: float | None = None  # boiler
    fluid_usage_per_tick: float | None = None  # generator
    maximum_temperature: float | None = None  # generator
    effectivity: float | None = None  # generator
    pumping_speed: float | None = None  # offshore pump, per tick
    tile_buildability_rules: tuple[TileRule, ...] = ()
    # plan-phase11 item 1: labs (research units per second = speed / unit time)
    researching_speed: float | None = None
    inputs: tuple[str, ...] = ()  # lab: the science packs it takes

    @property
    def is_electric(self) -> bool:
        return self.energy_source is not None and self.energy_source.type == "electric"

    @property
    def is_burner(self) -> bool:
        return self.energy_source is not None and self.energy_source.type == "burner"


@dataclass(frozen=True)
class ItemProto:
    name: str
    type: str
    stack_size: int
    fuel_value: str | None = None
    fuel_category: str | None = None


@dataclass(frozen=True)
class FluidProto:
    """A ``fluid`` prototype: the default temperature (contract ``temperature``) and the
    heat capacity per unit per degree (steam power, plan-phase10 10C)."""

    name: str
    default_temperature: float
    heat_capacity: str | None = None


@dataclass(frozen=True)
class TileProto:
    """A ``tile`` prototype (plan-phase10 10D): its collision ``layers`` (water tiles
    carry ``water_tile``) and the ``fluid`` an offshore pump on its shore pumps."""

    name: str
    fluid: str | None = None
    layers: tuple[str, ...] = ()


@dataclass(frozen=True)
class ResourceProto:
    """A ``resource`` prototype (ore patch tile, oil well). ``results`` are the
    ``minable`` products as ``(name, amount)``; ``category`` defaults to
    ``basic-solid`` as in ``data.raw``."""

    name: str
    mining_time: float
    results: tuple[tuple[str, float], ...]
    category: str = "basic-solid"
    infinite: bool = False
    required_fluid: str | None = None
    # infinite resources (crude oil): an entity's ``amount`` per 100% yield (``normal``)
    # and the yield floor it never drops below (``minimum``); None for ores
    normal: int | None = None
    minimum: int | None = None
    infinite_depletion_amount: int | None = None  # ``amount`` lost per mining cycle
    # entities of this resource within this many tiles of each other form one patch for
    # the engine (crude oil: wells are not 4-connected); None: 4-connected tiles
    resource_patch_search_radius: int | None = None

    @property
    def product(self) -> str:
        return self.results[0][0]


@dataclass(frozen=True)
class RecipeProto:
    name: str
    categories: tuple[str, ...]  # 2.1: ``categories`` list; 2.0 had a single ``category``
    energy_required: float
    ingredients: tuple[tuple[str, float], ...]
    results: tuple[tuple[str, float], ...]
    # fluid -> 1-based index among the machine's boxes of its kind (input boxes for an
    # ingredient, output boxes for a product) when the recipe names one (``fluidbox_index``,
    # basic oil processing); a fluid without one follows the order rule (geom.fluid)
    fluidbox_index: tuple[tuple[str, int], ...] = ()


@dataclass(frozen=True)
class GameData:
    entities: dict[str, EntityProto]
    recipes: dict[str, RecipeProto]
    version: str
    source: Literal["seed", "dump"]
    items: dict[str, ItemProto] = field(default_factory=dict)
    resources: dict[str, ResourceProto] = field(default_factory=dict)
    fluids: dict[str, FluidProto] = field(default_factory=dict)
    tiles: dict[str, TileProto] = field(default_factory=dict)  # plan-phase10 10D
    # Engine constants that are not part of any prototype (ticks per second, items per
    # belt tile). They live in the seed file, never in code.
    constants: dict[str, float] = field(default_factory=dict)

    def entity(self, name: str) -> EntityProto:
        try:
            return self.entities[name]
        except KeyError:
            raise KeyError(f"unknown entity {name!r} in {self.source} data") from None

    def recipe(self, name: str) -> RecipeProto:
        try:
            return self.recipes[name]
        except KeyError:
            raise KeyError(f"unknown recipe {name!r} in {self.source} data") from None

    def resource(self, name: str) -> ResourceProto:
        try:
            return self.resources[name]
        except KeyError:
            raise KeyError(f"unknown resource {name!r} in {self.source} data") from None

    def is_fluid(self, name: str) -> bool:
        return name in self.fluids

    def constant(self, name: str) -> float:
        try:
            return self.constants[name]
        except KeyError:
            raise KeyError(f"engine constant {name!r} missing from game data") from None
