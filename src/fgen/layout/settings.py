"""Entity settings: the constructor arguments of a configured prototype (holo, 2026-11-08:
"一个只拿取铜板的机械臂，一个只制作齿轮的组装机" are kinds; position and direction come
with the placement).

A :class:`Placement` stores them in ``extra`` in **blueprint form** (the field names and
shapes of the blueprint JSON: ``recipe``, ``type``, ``output_priority``, ``filters`` ...),
which the exporter passes through untouched. This table says, per entity type, which
fields exist, what a missing field means (``default``), how the game reads each one back
(``lua``: an expression over the entity ``e`` that yields the blueprint form, ``nil`` when
the setting is at its default) and how to set it on a built entity (``lua_set``, used by
the direct control path). The entity reader (:func:`fgen.sim.lua.read_entities`), the
comparison key (:mod:`fgen.layout.compare`), the reconciler's "changed" sentences and the
round-trip tests are all generated from it: a new setting is one row here, nowhere else.

Field names and read expressions are engine conventions, not numbers, so they live in
code; whether each row was checked against the game is in VERIFY §21. Types without a
row have no settings (belts, poles, labs, furnaces, boilers, generators, pumps ...).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


def _ident(v: Any) -> Any:
    return v


def _name_of(v: Any) -> Any:
    """An item reference in blueprint form: a bare name or ``{name, quality, ...}``."""
    return v.get("name") if isinstance(v, dict) else v


def _filters_key(v: Any) -> Any:
    return tuple(sorted((int(f["index"]), _name_of(f)) for f in (v or [])))


@dataclass(frozen=True)
class Setting:
    field: str  # blueprint field, the key in Placement.extra
    lua: str  # read-back expression over `e`, blueprint form, nil at the default
    default: Any = None  # what a missing field means
    key: Callable[[Any], Any] = _ident  # comparison key of a blueprint-form value
    lua_set: str | None = None  # statement(s) over `e` and `v` applying a value
    create: bool = False  # also a `create_entity` parameter under the same name


_RECIPE = Setting(
    "recipe",
    "(function() local r = e.get_recipe() return r and r.name or nil end)()",
    lua_set="e.set_recipe(v)",
    create=True,
)
_UG_TYPE = Setting(
    "type",
    '(e.belt_to_ground_type ~= "input") and e.belt_to_ground_type or nil',
    default="input",
    create=True,
)
_LOADER_TYPE = Setting(
    "type", '(e.loader_type ~= "input") and e.loader_type or nil', default="input", create=True
)
_SPLITTER = (
    Setting(
        "output_priority",
        '(e.splitter_output_priority ~= "none") and e.splitter_output_priority or nil',
        default="none",
        lua_set="e.splitter_output_priority = v",
    ),
    Setting(
        "input_priority",
        '(e.splitter_input_priority ~= "none") and e.splitter_input_priority or nil',
        default="none",
        lua_set="e.splitter_input_priority = v",
    ),
    Setting(
        "filter",
        "(function() local f = e.splitter_filter return f and {name = f.name} or nil end)()",
        key=_name_of,
        lua_set="e.splitter_filter = v",
    ),
)
_INSERTER = (
    Setting("use_filters", "e.use_filters or nil", default=False, lua_set="e.use_filters = v"),
    Setting(
        "filter_mode",
        '(e.inserter_filter_mode ~= "whitelist") and e.inserter_filter_mode or nil',
        default="whitelist",
        lua_set="e.inserter_filter_mode = v",
    ),
    Setting(
        "filters",
        "(function() local out = {} for i = 1, e.filter_slot_count do"
        " local f = e.get_filter(i)"
        " if f then out[#out + 1] = {index = i, name = f.name or f} end end"
        " return #out > 0 and out or nil end)()",
        default=(),
        key=_filters_key,
        lua_set="for _, f in ipairs(v) do e.set_filter(f.index, f.name) end",
    ),
    Setting(
        "override_stack_size",
        "(e.inserter_stack_size_override > 0) and e.inserter_stack_size_override or nil",
        lua_set="e.inserter_stack_size_override = v",
    ),
)
_BAR = Setting(
    "bar",
    "(function() local inv = e.get_inventory(defines.inventory.chest)"
    " if inv and inv.supports_bar() and inv.get_bar() <= #inv then return inv.get_bar() - 1 end"
    " return nil end)()",
    lua_set="e.get_inventory(defines.inventory.chest).set_bar(v + 1)",
)

SETTINGS: dict[str, tuple[Setting, ...]] = {
    "assembling-machine": (_RECIPE,),
    "underground-belt": (_UG_TYPE,),
    "loader": (_LOADER_TYPE,),
    "loader-1x1": (_LOADER_TYPE,),
    "splitter": _SPLITTER,
    "inserter": _INSERTER,
    "container": (_BAR,),
    "logistic-container": (_BAR,),
    # plan-phase16: a train stop's name (what a schedule names; VERIFY §32)
    "train-stop": (Setting("station", "e.backer_name", lua_set="e.backer_name = v"),),
}


def settings_for(entity_type: str) -> tuple[Setting, ...]:
    return SETTINGS.get(entity_type, ())


def fields(entity_type: str) -> frozenset[str]:
    return frozenset(s.field for s in settings_for(entity_type))


def compare_key(entity_type: str, extra: dict[str, Any]) -> tuple[tuple[str, Any], ...]:
    """``(field, key)`` for every setting of the type, defaults filled in: two placements
    with the same key are the same configured entity."""
    return tuple((s.field, s.key(extra.get(s.field, s.default))) for s in settings_for(entity_type))


def differing(entity_type: str, a: dict[str, Any], b: dict[str, Any]) -> list[str]:
    """The settings whose keys differ between two extras (for a "changed" sentence)."""
    ka, kb = dict(compare_key(entity_type, a)), dict(compare_key(entity_type, b))
    return sorted(f for f in ka if ka[f] != kb[f])


def is_default(entity_type: str, field: str, value: Any) -> bool:
    for s in settings_for(entity_type):
        if s.field == field:
            return s.key(value) == s.key(s.default)
    return False


def non_default(entity_type: str, extra: dict[str, Any]) -> dict[str, Any]:
    """The settings of ``extra`` that are not at their default (what a blueprint writes)."""
    return {
        s.field: extra[s.field]
        for s in settings_for(entity_type)
        if s.field in extra and not is_default(entity_type, s.field, extra[s.field])
    }


__all__ = [
    "SETTINGS",
    "Setting",
    "compare_key",
    "differing",
    "fields",
    "is_default",
    "non_default",
    "settings_for",
]
