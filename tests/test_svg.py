import xml.dom.minidom

from fgen.data.loader import load_seed
from fgen.layout.scene import arm_hand, build, lane_items, loop_ticks
from fgen.layout.svg import caption_of, picture_from_submission, to_html, to_svg

SUB = {
    "entities": [
        {"name": "transport-belt", "position": [0.5, 0.5], "direction": 4},
        {"name": "underground-belt", "position": [1.5, 0.5], "direction": 4},
        {
            "name": "underground-belt",
            "position": [4.5, 0.5],
            "direction": 4,
            "extra": {"type": "output"},
        },
        {"name": "inserter", "position": [0.5, 1.5], "direction": 0},
        {
            "name": "assembling-machine-1",
            "position": [1.5, 3.5],
            "extra": {"recipe": "iron-gear-wheel"},
        },
        {"name": "small-electric-pole", "position": [3.5, 2.5]},
    ],
    "inputs": [{"tile": [0, 0], "direction": 4, "item": "iron-plate"}],
    "outputs": [{"tile": [4, 0], "direction": 4}],
    "power": [3, 2],
}


def test_svg_well_formed_and_marks():
    gd = load_seed()
    pic = picture_from_submission(SUB)
    s = to_svg(pic, gd)
    xml.dom.minidom.parseString(s)
    assert s.count("<title>#") == len(SUB["entities"])
    assert 'stroke-dasharray="3 3"' in s  # the underground pair is joined
    assert ">iron-gear<" in s  # recipe label, shortened
    assert caption_of(pic, gd).startswith("5x5 = 25 tiles; 6 entities")
    page = to_html([("a", pic), ("b", pic)], gd)
    assert page.count("<svg") == 2


def test_motion_loops_without_a_jump():
    gd = load_seed()
    sc = build(picture_from_submission(SUB), gd)
    m = sc.motion
    assert m.lanes and m.arms
    loop = loop_ticks(m, 2.4)
    for ln in m.lanes:
        a = lane_items(ln, 0, m.dot_spacing)
        b = lane_items(ln, loop, m.dot_spacing)
        assert [(round(p.x, 6), round(p.y, 6)) for p in a] == [
            (round(p.x, 6), round(p.y, 6)) for p in b
        ]
    for arm in m.arms:
        h0, c0 = arm_hand(arm, 0, loop)
        h1, c1 = arm_hand(arm, loop, loop)
        assert c0 == c1 and h0.distance(h1) < 1e-6


def test_png_and_gif(tmp_path):
    import pytest

    raster = pytest.importorskip("fgen.layout.raster")
    gd = load_seed()
    pic = picture_from_submission(SUB)
    assert raster.to_png([("a", pic)], gd, tmp_path / "a.png").stat().st_size > 0
    from PIL import Image

    gif = raster.to_gif([("a", pic), ("b", pic)], gd, tmp_path / "a.gif", seconds=0.5)
    assert Image.open(gif).n_frames > 1


def test_view_page_carries_boxes_and_scenarios():
    import json

    from fgen.layout.view import to_view_html

    gd = load_seed()
    pic = picture_from_submission(SUB)
    data = {"scenarios": [{"name": "s", "entities": {"4": {"text": "t", "state": "working"}}}]}
    page = to_view_html(pic, gd, data)
    payload = json.loads(
        page[page.index("const DATA = ") + 13 : page.index(";\n", page.index("const DATA = "))]
    )
    assert payload["boxes"]["4"][2] == 3 * payload["tile"]  # the 3x3 machine
    assert payload["scenarios"][0]["name"] == "s"
    assert 'data-i="4"' in page


def test_view_page_notes_and_off_state():
    from fgen.layout.view import STATE_COLOURS, to_view_html

    gd = load_seed()
    pic = picture_from_submission(SUB)
    data = {
        "scenarios": [
            {
                "name": "s",
                "notes": ["model 15/s, measured 14.9/s"],
                "entities": {"4": {"text": "t", "state": "off"}},
            }
        ]
    }
    page = to_view_html(pic, gd, data)
    assert "off" in STATE_COLOURS
    assert "model 15/s, measured 14.9/s" in page
    assert "id='notes'" in page


def test_view_page_gauge_unsure_and_diff():
    import json

    from fgen.layout.view import gauge_prims, static_prims, tally, to_view_html, verdicts

    gd = load_seed()
    pic = picture_from_submission(SUB)
    ent = {"range": [0.8, 1.0], "tol": 0.03, "unit": "crafts/s"}
    data = {
        "gauge": {"target": 15, "tolerance": 0.01, "model": [14.5, 15.0], "measured": 14.7},
        "unsure": {"4": "near-full drop lane"},
        "texts": {"3": "shared text"},
        "scenarios": [
            {
                "name": "vs",
                "entities": {
                    "4": {**ent, "state": "below", "measured": 0.5},
                    "3": {**ent, "state": "below", "measured": 0.5},
                    "5": {**ent, "state": "inside", "measured": 0.9},
                },
            },
            {
                "name": "diff",
                "lane_mode": "diff",
                "lanes": [
                    {
                        "tile": [0, 0],
                        "dir": 4,
                        "side": -1,
                        "item": "iron-plate",
                        "fill": 0.5,
                        "speed": 0.03125,
                        "diff": -0.2,
                    }
                ],
            },
        ],
    }
    assert verdicts(data["gauge"]) == (False, "may pass (the range straddles the threshold)")
    assert verdicts({"target": 1, "model": [0.5, 0.5], "measured": 0.5})[1] == "will not pass"
    h, prims = gauge_prims(data["gauge"])
    assert h > 0 and prims
    n = tally(data["scenarios"][0], data["unsure"])
    assert (n["below"], n["below_flagged"], n["below_hole"], n["inside"]) == (2, 1, 1, 1)
    page = to_view_html(pic, gd, data)
    assert "id='gauge'" in page and "id='unsure'" in page and "judge: FAIL" in page
    payload = json.loads(
        page[page.index("const DATA = ") + 13 : page.index(";\n", page.index("const DATA = "))]
    )
    assert payload["unsure"] == {"4": "near-full drop lane"} and payload["texts"]["3"]
    sc = build(pic, gd)
    assert static_prims(sc, data)  # frames and hatches for a still
    assert any(p.fill == "#d62728" for p in static_prims(sc, data, 1) if hasattr(p, "fill"))


def test_view_png_still(tmp_path):
    import pytest

    raster = pytest.importorskip("fgen.layout.raster")
    gd = load_seed()
    data = {
        "gauge": {
            "target": 1.0,
            "tolerance": 0.01,
            "model": [0.0, 0.0],
            "measured": 0.0,
            "flow_only": 0.75,
        },
        "scenarios": [{"name": "s", "entities": {"4": {"state": "above"}}}],
    }
    out = raster.to_view_png(picture_from_submission(SUB), gd, data, tmp_path / "v.png")
    assert out.stat().st_size > 0
