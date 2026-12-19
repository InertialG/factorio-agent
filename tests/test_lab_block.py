"""The square lab block (``gen.lab_block``): one-way inserters in every gap, belts on the
west and north edges. Expected counts are derived from the seed geometry."""

import pytest

from fgen.data.loader import load_seed
from fgen.gen import lab_bank as lb
from fgen.gen import lab_block as blk
from fgen.gen.base import Infeasible
from fgen.geom import footprint
from fgen.geom.vec import Direction

PACKS = [n for n in load_seed().entity("lab").inputs][: blk.max_packs()]


@pytest.fixture(scope="module")
def gd():
    return load_seed()


def params(n_packs, **kw):
    extra = tuple((name, 1) for name in PACKS[1:n_packs])
    return blk.LabBlockParams(rate=0.01, unit_time_s=60.0, pack=PACKS[0], extra=extra, **kw)


@pytest.mark.parametrize("n_packs", range(1, blk.max_packs() + 1))
@pytest.mark.parametrize("side", [1, 2, 5])
def test_block_passes_the_bank_invariants_with_a_port_per_pack(gd, n_packs, side):
    unit = blk.generate(params(n_packs, side=side), gd)
    assert lb.invariants(unit, gd) == []
    items = [i for i in unit.interfaces if i.kind == "item"]
    assert [i.material for i in items] == PACKS[:n_packs]
    assert len({i.tile for i in items}) == n_packs
    assert unit.meta["labs"] == side * side and unit.meta["family"] == lb.FAMILY
    lw, _ = footprint.size(gd, "lab", Direction.N)
    inserters = [q for q in unit.layout.placements if gd.entity(q.name).type == "inserter"]
    edges = min(n_packs, 2)  # the second pack opens the north edge
    assert len(inserters) == lw * (2 * side * (side - 1) + edges * side)


def test_packs_are_dealt_near_belts_first_then_far(gd):
    d = blk.deal(PACKS)
    assert d == {
        "w_near": [PACKS[0], PACKS[2]],
        "n_near": [PACKS[1], PACKS[3]],
        "w_far": [PACKS[4]],
        "n_far": [PACKS[5]],
    }
    unit = blk.generate(params(len(PACKS), side=2), gd)
    longs = [q for q in unit.layout.placements if q.name == "long-handed-inserter"]
    assert len(longs) == 2 * 2  # one per edge lab on each of the two edges


def test_side_follows_the_rate_and_a_small_side_is_refused(gd):
    p = params(2, min_labs=10)
    assert blk.side_of(p, gd) == 4
    with pytest.raises(Infeasible, match="side"):
        blk.generate(params(2, min_labs=10, side=3), gd)
    with pytest.raises(Infeasible, match="at most"):
        too_many = tuple((n, 1) for n in load_seed().entity("lab").inputs[1 : blk.max_packs() + 1])
        blk.generate(
            blk.LabBlockParams(rate=0.01, unit_time_s=60.0, pack=PACKS[0], extra=too_many), gd
        )
