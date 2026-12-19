"""Regenerate the seed data file from a real ``factorio --dump-data`` dump.

Usage: uv run python scripts/extract_seed.py <data-raw-dump.json> <factorio-version> [mods]

``mods`` defaults to the ``<dump>.mods`` stamp written by ``bin/headless.sh dump``.

Keeps the entity / recipe / item *names* and the ``_constants`` of the existing seed,
and for each prototype copies from the dump only the fields fgen reads (plus any key
already present in the seed), so the seed stays small while being real data.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from fgen.data.loader import SEED_FILE, fields_used

# Prototypes added on top of the names already in the seed (type -> names). Adding a
# name here and re-running the script is how the seed grows; never edit the JSON.
ADD: dict[str, list[str]] = {
    "mining-drill": ["big-mining-drill", "pumpjack"],
    "resource": ["iron-ore", "copper-ore", "coal", "stone", "uranium-ore", "crude-oil"],
    "infinity-pipe": ["infinity-pipe"],  # phase 3a: fluid source fixture
    # phase 4b: science packs and their intermediates (direct_chain family)
    "recipe": [
        "automation-science-pack",
        "logistic-science-pack",
        "inserter",
        "transport-belt",
        "plastic-bar",  # phase 5a: fluid machines
        "sulfuric-acid",
        # phase 4c: the recipes of every palette entity, so that entity costs derive
        # from the data (recursively down to raw materials)
        "fast-inserter",
        "long-handed-inserter",
        "bulk-inserter",
        "small-electric-pole",
        "medium-electric-pole",
        "big-electric-pole",
        "substation",
        "fast-transport-belt",
        "express-transport-belt",
        "underground-belt",
        "fast-underground-belt",
        "express-underground-belt",
        "pipe",
        "pipe-to-ground",
        "iron-stick",
        "advanced-circuit",
        "engine-unit",  # phase 9 D: blind-test recipe
        # phase 10: the oil chain and blue science (plan-phase10)
        "basic-oil-processing",
        "advanced-oil-processing",
        "heavy-oil-cracking",
        "light-oil-cracking",
        "sulfur",
        "lubricant",
        "chemical-science-pack",
        "boiler",  # phase 10 10C: entity costs of the steam plant
        "steam-engine",
        "offshore-pump",
        "stone-furnace",
        "lab",  # plan-phase11 item 1: the lab bank's entity cost
        # plan-phase18 milestone 4: construction robots
        "battery",
        "electric-engine-unit",
        "flying-robot-frame",
        "construction-robot",
        "storage-tank",
        # plan-phase19 milestone 5: purple and yellow packs for the science park
        "production-science-pack",
        "electric-furnace",
        "productivity-module",
        "rail",
        "utility-science-pack",
        "low-density-structure",
        "processing-unit",
    ],
    "assembling-machine": ["chemical-plant", "oil-refinery"],
    # plan-phase11 item 1: the lab bank that takes a world station's science packs
    "lab": ["lab"],
    "item": [
        "sulfur",
        "plastic-bar",
        "iron-ore",
        "copper-ore",
        "coal",
        "stone",
        # plan-phase18 milestone 4
        "battery",
        "electric-engine-unit",
        "flying-robot-frame",
        "construction-robot",
        # plan-phase19 milestone 5
        "electric-furnace",
        "low-density-structure",
        "processing-unit",
    ],
    # phase 10 10C: steam power (``fgen.gen.power``) and the recipes of its entities
    "boiler": ["boiler"],
    "generator": ["steam-engine"],
    "fluid": [
        "petroleum-gas",
        "water",
        "sulfuric-acid",
        "crude-oil",
        "heavy-oil",
        "light-oil",
        "lubricant",
        "steam",
    ],
    # phase 10 10D: the water tiles (``collision_mask`` has ``water_tile``) and their
    # ``fluid``: what the site's offshore pumps pump (``fgen.gen.water``)
    "tile": ["water", "deepwater", "water-green", "deepwater-green", "water-shallow", "water-mud"],
    # plan-phase16 milestone 2: a straight shuttle line (``fgen.gen.rail_shuttle``)
    "straight-rail": ["straight-rail"],
    "train-stop": ["train-stop"],
    "locomotive": ["locomotive"],
    "cargo-wagon": ["cargo-wagon"],
    # plan-phase20: curved lines (``fgen.gen.rail_path``; geometry in ``rails.json``)
    "curved-rail-a": ["curved-rail-a"],
    "curved-rail-b": ["curved-rail-b"],
    "half-diagonal-rail": ["half-diagonal-rail"],
}

# Engine constants read from the dump (``_constants`` key -> path in the dump); the
# other ``_constants`` are kept from the existing seed.
DUMP_CONSTANTS: dict[str, tuple[str, ...]] = {
    # longest side of one fluid segment's bounding box before it stops flowing (2.1)
    "pipeline_extent": ("utility-constants", "default", "default_pipeline_extent"),
}

SEED_PATH = Path(__file__).resolve().parents[1] / "src" / "fgen" / "data" / "seed" / SEED_FILE


def main() -> None:
    dump_path, version = sys.argv[1], sys.argv[2]
    if len(sys.argv) > 3:
        mods = sys.argv[3]
    else:
        stamp = Path(dump_path + ".mods")
        mods = stamp.read_text().strip().split(":", 1)[-1] if stamp.exists() else "unknown"
    dump = json.loads(Path(dump_path).read_text(encoding="utf-8"))
    seed = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    used = fields_used()

    out: dict = {
        "_provenance": (
            f"extracted from factorio {version} --dump-data (mods: {mods}; see "
            "bin/headless.sh dump) by scripts/extract_seed.py"
        ),
        "_version": version,
        "_constants": dict(seed["_constants"]),
    }
    for key, path in DUMP_CONSTANTS.items():
        v: Any = dump
        for part in path:
            v = v[part]
        out["_constants"][key] = v
    missing = []
    wanted_names = {t: dict(v) for t, v in seed.items() if not t.startswith("_")}
    for proto_type, names in ADD.items():
        for name in names:
            wanted_names.setdefault(proto_type, {}).setdefault(name, {})
    for proto_type, protos in wanted_names.items():
        keys = {f.split(".")[0].split("[")[0] for f in used.get(proto_type, [])}
        out[proto_type] = {}
        for name, old in protos.items():
            raw = dump.get(proto_type, {}).get(name)
            if raw is None:
                missing.append(f"{proto_type}/{name}")
                continue
            wanted = keys | set(old)
            out[proto_type][name] = {k: raw[k] for k in raw if k in wanted}
    if missing:
        sys.exit(f"not in dump: {missing}")

    text = json.dumps(out, indent=2, ensure_ascii=False) + "\n"
    SEED_PATH.write_text(text, encoding="utf-8")
    n = sum(len(v) for k, v in out.items() if not k.startswith("_"))
    print(f"wrote {SEED_PATH} ({n} prototypes, version {version})")


if __name__ == "__main__":
    main()
