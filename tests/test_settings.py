"""Entity settings (``fgen.layout.settings``): the constructor arguments of a configured
prototype, in blueprint form, and what is generated from the table (the comparison key,
the Lua reader, the direct-placement apply code). Offline; the game round trip is in
``test_sim_deployer.py``."""

from __future__ import annotations

from fgen.geom.vec import Direction, Tile, Vec2
from fgen.layout import settings
from fgen.layout.compare import same
from fgen.layout.model import Layout, Placement
from fgen.sim import lua
from fgen.sim.deployer import entity_to_placement


def P(name, x, y, d=Direction.N, **extra):
    return Placement(name, Vec2(x, y), d, extra)


def test_defaults_fill_in_and_keys_normalise():
    assert settings.compare_key("splitter", {}) == settings.compare_key(
        "splitter", {"output_priority": "none", "input_priority": "none"}
    )
    assert settings.compare_key("underground-belt", {}) == (("type", "input"),)
    # an item reference is compared by name, a filter list by (index, name)
    a = {"filters": [{"index": 2, "name": "copper-plate"}, {"index": 1, "name": "iron-plate"}]}
    b = {
        "filters": [
            {"index": 1, "name": "iron-plate", "quality": "normal"},
            {"index": 2, "name": "copper-plate"},
        ]
    }
    assert settings.compare_key("inserter", a) == settings.compare_key("inserter", b)
    assert settings.compare_key("splitter", {"filter": "iron-ore"}) == settings.compare_key(
        "splitter", {"filter": {"name": "iron-ore", "quality": "normal"}}
    )
    assert settings.differing("inserter", a, {}) == ["filters"]
    assert settings.differing("splitter", {"output_priority": "left"}, {"filter": "x"}) == [
        "filter",
        "output_priority",
    ]
    assert settings.non_default("inserter", {"use_filters": False, "override_stack_size": 2}) == {
        "override_stack_size": 2
    }
    assert settings.fields("container") == {"bar"} and settings.fields("lab") == frozenset()


def test_same_layout_sees_every_setting(gd):
    base = [P("inserter", 0.5, 0.5, Direction.E), P("iron-chest", 2.5, 0.5)]
    assert same(
        Layout(base),
        Layout(
            [P("inserter", 0.5, 0.5, Direction.E, use_filters=False), P("iron-chest", 2.5, 0.5)]
        ),
        gd,
    )
    for change in (
        dict(use_filters=True),
        dict(filters=[{"index": 1, "name": "copper-plate"}]),
        dict(override_stack_size=1),
        dict(filter_mode="blacklist"),
    ):
        other = [P("inserter", 0.5, 0.5, Direction.E, **change), P("iron-chest", 2.5, 0.5)]
        assert not same(Layout(base), Layout(other), gd), change
    assert not same(Layout(base), Layout([base[0], P("iron-chest", 2.5, 0.5, bar=4)]), gd)
    # fields that are not settings are ignored
    assert same(
        Layout(base), Layout([base[0], P("iron-chest", 2.5, 0.5, items={"iron-plate": 3})]), gd
    )


def test_reader_and_apply_code_come_from_the_table():
    fn = lua.READ_ENTITY_FN
    for etype, rows in settings.SETTINGS.items():
        assert f'if e.type == "{etype}" then' in fn
        for s in rows:
            assert f'd.settings["{s.field}"] = {s.lua}' in fn
    code = lua.apply_settings(
        "splitter", {"output_priority": "left", "input_priority": "none", "filter": "iron-ore"}
    )
    assert "e.splitter_output_priority = v" in code and "splitter_input_priority" not in code
    assert "e.splitter_filter = v" in code
    assert lua.apply_settings("inserter", {"use_filters": False}) == ""
    assert lua.apply_settings("lab", {"anything": 1}) == ""
    script = lua.create_entities([{"name": "splitter"}], {1: code})
    assert "if i == 1 then" in script and "apply(i, e)" in script


def test_entity_to_placement_copies_settings():
    e = {
        "name": "inserter",
        "type": "inserter",
        "position": {"x": 3.5, "y": 4.5},
        "direction": 8,
        "settings": {"filters": [{"index": 1, "name": "copper-plate"}], "use_filters": True},
    }
    p = entity_to_placement(e, Tile(3, 4))
    assert p.position == Vec2(0.5, 0.5) and p.direction == Direction.S
    assert p.extra == e["settings"]
    assert entity_to_placement({**e, "settings": {}}, Tile(0, 0)).extra == {}
