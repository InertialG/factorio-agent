"""holo 2026-11-11: chest buffers, the double-row smelting block, loose mines with one
outlet -- generated units on hand-written terrain (no server)."""

from __future__ import annotations

import math

import pytest

from fgen.gen import buffer as bf
from fgen.gen import throughput as tp
from fgen.gen.base import Infeasible
from fgen.gen.mining_outlet import cover_params, with_outlet
from fgen.gen.mining_patch import MiningPatchParams, cover_gap
from fgen.gen.mining_patch import generate as gen_mine
from fgen.gen.smelting_block import SmeltingBlockParams
from fgen.gen.smelting_block import generate as gen_block
from fgen.gen.smelting_row import SmeltingRowParams
from fgen.gen.smelting_row import generate as gen_row
from fgen.geom import belt as beltgeom
from fgen.geom import mining
from fgen.layout.validate import validate_unit
from fgen.terrain import paint
from fgen.terrain.model import Terrain, patches


def _count(unit, gd, type_: str) -> int:
    return sum(1 for p in unit.layout.placements if gd.entity(p.name).type == type_)


def _patch(shape):
    t = Terrain.from_resources(paint.to_resources(shape, "iron-ore"), margin=30)
    (p,) = patches(t, "iron-ore")
    return p, t


@pytest.mark.parametrize("rate", [0.5, 2.5, 7.5])
def test_a_buffer_is_sized_by_its_inserters_and_leaves_on_one_lane(gd, rate):
    p = bf.BufferParams("iron-plate", rate)
    u = bf.generate(p, gd)
    n = math.ceil(rate / tp.inserter_throughput_estimate(gd, p.inserter) - 1e-9)
    assert u.meta["buffer"]["stacks"] == n == _count(u, gd, "container")
    assert _count(u, gd, "inserter") == 2 * n
    inp, out, power = u.interfaces
    assert (inp.role, inp.lane, out.role, power.kind) == ("input", "both", "output", "power")
    # on demand: the chests give what is asked, up to what the inserters move
    assert out.lane in ("left", "right") and out.fixed_rate() is None
    assert out.rate_profile.limit == rate
    assert validate_unit(u, gd) == []


@pytest.mark.parametrize("rate", [2.5, 7.5, 15.0])
def test_a_two_sided_buffer_takes_a_whole_belt_and_gives_a_whole_belt(gd, rate):
    p = bf.BufferParams("iron-ore", rate, sides=2)
    u = bf.generate(p, gd)
    assert validate_unit(u, gd) == []
    inp, out, power = u.interfaces
    assert (inp.lane, out.lane, power.kind) == ("both", "both", "power")
    assert out.rate_profile.limit == rate
    n = _count(u, gd, "container")
    assert n % 2 == 0 and n == u.meta["buffer"]["stacks"] == len(bf.chest_tiles(u, gd))
    assert n * tp.inserter_throughput_estimate(gd, p.inserter) >= rate - 1e-9


def test_a_buffer_keeps_the_ground_it_would_grow_into(gd):
    """``grow_to``: past the output end, as wide as the buffer and as long as the extra
    stacks of the larger rate -- the reserve is exactly what the grown unit adds."""
    cap = beltgeom.items_per_second(gd, "transport-belt")
    small = bf.generate(bf.BufferParams("iron-plate", 5.0, sides=2), gd)
    kept = bf.generate(bf.BufferParams("iron-plate", 5.0, sides=2, grow_to=cap), gd)
    big = bf.generate(bf.BufferParams("iron-plate", cap, sides=2), gd)
    assert "reserve" not in small.meta
    assert kept.layout == small.layout and kept.interfaces == small.interfaces
    reserve = set(kept.meta["reserve"])
    assert reserve and not reserve & kept.layout.tiles(gd)
    (w, h), (bw, bh) = kept.layout.size(gd), big.layout.size(gd)
    assert h == bh and len(reserve) == (bw - w) * h
    out = kept.interfaces[1]
    assert out.tile.neighbor(out.direction) in reserve  # the output belt runs through it
    # nothing to keep when it is already that large; refused where it means nothing
    assert "reserve" not in bf.generate(bf.BufferParams("coal", cap, sides=2, grow_to=cap), gd).meta
    with pytest.raises(Infeasible):
        bf.generate(bf.BufferParams("coal", 2.0, grow_to=5.0), gd)
    with pytest.raises(Infeasible):
        bf.generate(bf.BufferParams("coal", 2.0, sides=2, grow_to=2 * cap), gd)


def test_a_buffer_refuses_what_one_lane_cannot_carry_and_takes_a_slot_limit(gd):
    cap = tp.belt_lane_capacity(gd, "transport-belt")
    with pytest.raises(Infeasible, match="one lane"):
        bf.generate(bf.BufferParams("iron-plate", cap + 1), gd)
    u = bf.generate(bf.BufferParams("iron-plate", 1.0, bar=4, flow="-"), gd)
    chests = [p for p in u.layout.placements if gd.entity(p.name).type == "container"]
    assert all(p.extra == {"bar": 4} for p in chests)
    assert u.meta["buffer"]["slots"] == 4 * len(chests)
    inp, out, _ = u.interfaces
    assert out.direction == inp.direction.opposite and out.tile.x == inp.tile.x


def test_the_block_takes_the_rows_input_and_needs_fewer_poles(gd):
    rate = 5.0
    row = gen_row(SmeltingRowParams(target_rate=rate), gd)
    block = gen_block(SmeltingBlockParams(target_rate=rate, buffer=False), gd)
    assert _count(block, gd, "furnace") == _count(row, gd, "furnace")
    assert _count(block, gd, "electric-pole") < _count(row, gd, "electric-pole")
    # the same feed contract: one belt, ore lane and fuel lane, one port group
    feed = lambda u: [  # noqa: E731
        (i.material, i.lane, i.port_group, i.requires)
        for i in u.interfaces
        if i.role == "input" and i.kind == "item"
    ]
    assert feed(block) == feed(row)
    (out,) = [i for i in block.interfaces if i.role == "output"]
    assert out.lane == "both" and out.fixed_rate() == pytest.approx(rate)
    # three pole rows: the middle one serves both output-inserter rows
    assert (
        len({p.position.y for p in block.layout.placements if p.name == "small-electric-pole"}) == 3
    )


def test_the_blocks_plates_leave_through_a_buffer_on_one_network(gd):
    block = gen_block(SmeltingBlockParams(target_rate=5.0), gd)
    assert validate_unit(block, gd) == []
    assert [i.kind for i in block.interfaces].count("power") == 1
    (out,) = [i for i in block.interfaces if i.role == "output"]
    assert out.lane in ("left", "right") and block.meta["buffers"][0]["material"] == "iron-plate"


@pytest.mark.parametrize(("axis", "flow"), [("x", "+"), ("x", "-"), ("y", "+"), ("y", "-")])
def test_a_loose_mine_covers_the_patch_without_undergrounds_and_has_one_outlet(gd, axis, flow):
    patch, terrain = _patch(paint.l_shape(0, 0, 24, 20, 8, 5000))
    packed = gen_mine(MiningPatchParams(axis=axis, flow=flow), gd, patch, terrain)
    p = MiningPatchParams(axis=axis, flow=flow, drill_gap="cover", row_gap="cover")
    loose = gen_mine(p, gd, patch, terrain)
    assert _count(loose, gd, "underground-belt") == 0 < _count(packed, gd, "underground-belt")
    assert _count(loose, gd, "mining-drill") < _count(packed, gd, "mining-drill")

    def covered(u):
        out = set()
        for q in u.layout.placements:
            if gd.entity(q.name).type == "mining-drill":
                out |= mining.search_tiles(gd, q.name, q.position) & patch.tiles
        return out

    assert len(covered(loose)) >= 0.95 * len(covered(packed))
    assert cover_gap(gd, p.drill) > 0
    unit = with_outlet(loose, gd, terrain)
    assert validate_unit(unit, gd, terrain.resources) == []
    # the rows merge through splitters into one whole belt; no chests in the mine
    outs = [i for i in unit.interfaces if i.kind == "item"]
    assert len(outs) == 1 and outs[0].role == "output" and outs[0].lane == "both"
    cap = beltgeom.items_per_second(gd, p.belt)
    # on demand up to what the rows give: the drills behind a full belt wait
    assert outs[0].on_demand() and outs[0].fixed_rate() is None
    limit = outs[0].rate_profile.limit
    assert limit == min(cap, unit.meta["outlet"]["rows_rate"])
    assert sum(v for _, v in outs[0].rate_profile.lanes) == pytest.approx(limit)
    assert [i.kind for i in unit.interfaces].count("power") == 1
    assert _count(unit, gd, "container") == 0
    assert _count(unit, gd, "splitter") == unit.meta["outlet"]["rows"] - 1


def test_cover_params_keep_drills_off_slivers(gd):
    patch, terrain = _patch(paint.l_shape(0, 0, 24, 20, 8, 5000))
    p = cover_params(gd, "iron-ore")
    assert (p.drill_gap, p.row_gap) == ("cover", "cover")
    unit = gen_mine(p, gd, patch, terrain)
    rate = mining.drill_rate(gd, p.drill, "iron-ore")
    assert p.min_ore_tiles_per_drill > 1
    for q in unit.layout.placements:
        if gd.entity(q.name).type == "mining-drill":
            ore = mining.search_tiles(gd, q.name, q.position) & patch.tiles
            assert len(ore) >= p.min_ore_tiles_per_drill
            assert sum(terrain.resources[t][1] for t in ore) >= rate * 7200


def test_the_default_mine_is_unchanged_by_the_new_knobs(gd):
    patch, terrain = _patch(paint.rectangle(0, 0, 20, 14, 1000))
    a = gen_mine(MiningPatchParams(), gd, patch, terrain)
    b = gen_mine(MiningPatchParams(drill_gap=0, row_gap=0), gd, patch, terrain)
    assert a.layout.placements == b.layout.placements
