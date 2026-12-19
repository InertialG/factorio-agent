"""A layout as a list of drawing primitives, shared by the SVG and the raster backends.

One square per tile (``TILE`` px). Entities are drawn from their footprint in the game
data; colours go by prototype type, belt tiers by name prefix (``fast-`` red,
``express-`` blue, ``turbo-`` green, otherwise yellow). What each mark means:

- belt: chevron in the flow direction;
- underground belt: chevron plus a dark bar on the closed side (downstream for an
  entrance, upstream for an exit); a dashed line joins each entrance to its exit;
- splitter: two-tile box with a chevron per tile, ``out:L``/``in:R`` for a priority,
  the filter item's name if any;
- inserter: an arrow from the pickup side to the drop side (vectors from the game data,
  see :mod:`fgen.geom.inserter`); long-reach inserters draw it across their reach;
- machine: box with its recipe; furnace: box with ``F``; pole: small brown square
  (its supply area shows on hover in SVG);
- ports (``inputs`` / ``outputs`` of a judge submission): green / red triangle in the
  flow direction with the item name outside; ``power``: a yellow ring.

:func:`build` returns a :class:`Scene` in pixels; :mod:`fgen.layout.svg` writes it as
SVG, :mod:`fgen.layout.raster` as PNG / animated GIF. :class:`Motion` lists what moves
in an animation (belt lanes, inserter arms) with speeds from the game data.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from fgen.data.schema import GameData
from fgen.geom import footprint
from fgen.geom.vec import Direction, Tile, Vec2
from fgen.layout.model import Layout, Placement

TILE = 24
MARGIN = 3  # tiles around the layout, room for the port labels and rulers

TYPE_FILL: dict[str, str] = {
    "furnace": "#a07856",
    "assembling-machine": "#8f9aa3",
    "mining-drill": "#6f8f6f",
    "electric-pole": "#8b5a2b",
    "pipe": "#5b8fa8",
    "pipe-to-ground": "#5b8fa8",
    "container": "#c49a52",
    "logistic-container": "#c49a52",
    "storage-tank": "#5b8fa8",
    "offshore-pump": "#5b8fa8",
    "lab": "#b7c7e0",
    "loader": "#999999",
    "loader-1x1": "#999999",
    "infinity-container": "#cc88cc",
    "electric-energy-interface": "#cc88cc",
}
UNKNOWN_FILL = "#ff66cc"
BELT_TIERS: tuple[tuple[str, str], ...] = (
    ("turbo-", "#5fbf5f"),
    ("express-", "#4a90d9"),
    ("fast-", "#d9534f"),
    ("", "#e3b93c"),
)
INSERTER_TIERS: tuple[tuple[str, str], ...] = (
    ("burner-", "#8b6b4b"),
    ("long-handed-", "#c0392b"),
    ("fast-", "#2e86c1"),
    ("bulk-", "#27ae60"),
    ("stack-", "#27ae60"),
    ("", "#d4ac0d"),
)
INK = "#222222"
IN_COLOUR = "#1e8449"
OUT_COLOUR = "#c0392b"
MARK_COLOUR = "#ff0000"

LEGEND = (
    "chevron = belt flow (yellow/red/blue = tier) · bar + dashed line = underground pair · "
    "arrow = inserter pickup->drop (yellow basic, blue fast, red long) · "
    "green/red triangle = input/output · yellow ring = power · red frame = overlap/mark"
)


def tier(name: str, table: tuple[tuple[str, str], ...]) -> str:
    for prefix, colour in table:
        if name.startswith(prefix):
            return colour
    return table[-1][1]


# ---- primitives (pixels) -----------------------------------------------------------


@dataclass
class Rect:
    x: float
    y: float
    w: float
    h: float
    fill: str | None = None
    opacity: float = 1.0
    stroke: str | None = None
    width: float = 1.0
    radius: float = 0.0
    dash: tuple[float, float] | None = None
    cls: str = ""


@dataclass
class Line:
    x0: float
    y0: float
    x1: float
    y1: float
    stroke: str
    width: float = 1.0
    dash: tuple[float, float] | None = None
    opacity: float = 1.0


@dataclass
class Poly:
    points: list[tuple[float, float]]
    fill: str | None = None
    stroke: str | None = None
    width: float = 1.0
    closed: bool = True
    opacity: float = 1.0


@dataclass
class Circle:
    cx: float
    cy: float
    r: float
    fill: str | None = None
    stroke: str | None = None
    width: float = 1.0


@dataclass
class Text:
    x: float
    y: float
    text: str
    size: float = 10
    fill: str = "#111111"
    anchor: str = "mm"  # Pillow anchors: m/l/r horizontally, m/s vertically
    bold: bool = False


Prim = Rect | Line | Poly | Circle | Text


@dataclass
class Group:
    items: list[Prim]
    title: str = ""
    cls: str = ""
    ident: int | None = None  # placement index, for pages that attach data to entities


@dataclass
class BeltLane:
    """A belt tile's lane: items move along ``direction`` at ``speed`` tiles/tick."""

    tile: Tile
    direction: Direction
    side: int  # -1 left of the flow, +1 right
    speed: float


@dataclass
class Arm:
    """An inserter arm: pivot, pickup and drop points in tiles, swing ticks (one way)."""

    pivot: Vec2
    pickup: Vec2
    drop: Vec2
    swing: float
    colour: str
    phase: float


@dataclass
class Motion:
    lanes: list[BeltLane] = field(default_factory=list)
    arms: list[Arm] = field(default_factory=list)
    spacing: float = 0.25  # tiles between items on a full lane (from the game constants)

    @property
    def dot_spacing(self) -> float:
        """Animation draws every other item of a full lane: less clutter."""
        return 2 * self.spacing

    ticks_per_second: float = 60


@dataclass
class Scene:
    width: float
    height: float
    groups: list[Group]
    motion: Motion
    origin: Tile  # tile drawn at pixel (MARGIN * TILE, MARGIN * TILE)
    size: tuple[int, int]  # layout bounding box in tiles
    boxes: dict[int, tuple[float, float, float, float]] = field(default_factory=dict)

    def px(self, x: float) -> float:
        return (x - self.origin.x + MARGIN) * TILE

    def py(self, y: float) -> float:
        return (y - self.origin.y + MARGIN) * TILE


# ---- pictures ---------------------------------------------------------------------


@dataclass(frozen=True)
class Port:
    """A boundary port: the tile the item crosses and the flow direction."""

    tile: Tile
    direction: Direction
    label: str = ""
    output: bool = False


@dataclass
class Picture:
    """What :func:`build` draws: a layout and the optional judge-submission extras."""

    layout: Layout
    ports: list[Port] = field(default_factory=list)
    power: Tile | None = None
    marks: dict[Tile, str] = field(default_factory=dict)  # tile -> text (red frame)


def short(name: str) -> str:
    """Recipe / item name shortened for a label: drop words many names share."""
    drop = {"plate", "wheel", "electronic", "science", "pack"}
    words = [w for w in name.split("-") if w not in drop] or name.split("-")
    return "-".join(words)


def _wrap(text: str, width: int) -> list[str]:
    lines: list[str] = []
    for w in text.split("-"):
        if lines and len(lines[-1]) + 1 + len(w) <= width:
            lines[-1] += "-" + w
        else:
            lines.append(w)
    return lines


def chevron(cx: float, cy: float, d: Direction, r: float, colour: str, width: float) -> Poly:
    v = d.vector()
    px, py = -v.y, v.x
    tip = (cx + v.x * r * 0.6, cy + v.y * r * 0.6)
    a = (cx - v.x * r * 0.2 + px * r * 0.6, cy - v.y * r * 0.2 + py * r * 0.6)
    b = (cx - v.x * r * 0.2 - px * r * 0.6, cy - v.y * r * 0.2 - py * r * 0.6)
    return Poly([a, tip, b], stroke=colour, width=width, closed=False)


def arrow(
    x0: float, y0: float, x1: float, y1: float, colour: str, width: float, opacity: float = 1.0
) -> list[Prim]:
    ang = math.atan2(y1 - y0, x1 - x0)
    h = TILE * 0.22
    a = (x1 - h * math.cos(ang - 0.5), y1 - h * math.sin(ang - 0.5))
    b = (x1 - h * math.cos(ang + 0.5), y1 - h * math.sin(ang + 0.5))
    return [
        Line(x0, y0, x1, y1, colour, width, opacity=opacity),
        Poly([(x1, y1), a, b], fill=colour, opacity=opacity),
    ]


def _title(p: Placement, i: int) -> str:
    bits = [f"#{i} {p.name}", f"pos ({p.position.x:g}, {p.position.y:g})", p.direction.name]
    bits += [f"{k}={v}" for k, v in sorted(p.extra.items())]
    return "  ".join(bits)


class _Builder:
    def __init__(self, gd: GameData, pic: Picture) -> None:
        self.gd = gd
        self.pic = pic
        self.tiles: dict[int, frozenset[Tile]] = {}
        self.unknown: set[int] = set()
        for i, p in enumerate(pic.layout.placements):
            try:
                self.tiles[i] = footprint.tiles_of(gd, p.name, p.position, p.direction)
            except (ValueError, KeyError):
                self.tiles[i] = frozenset({p.position.floor()})
                self.unknown.add(i)
        ent = [t for ts in self.tiles.values() for t in ts] or [Tile(0, 0)]
        extra = [q.tile for q in pic.ports] + ([pic.power] if pic.power else [])
        extra += list(pic.marks)
        every = ent + extra
        self.x0 = min(t.x for t in every)
        self.y0 = min(t.y for t in every)
        self.x1 = max(t.x for t in every)
        self.y1 = max(t.y for t in every)
        self.box = (
            min(t.x for t in ent),
            min(t.y for t in ent),
            max(t.x for t in ent),
            max(t.y for t in ent),
        )
        self.motion = Motion(
            spacing=gd.constant("belt_lanes") / gd.constant("belt_items_per_tile"),
            ticks_per_second=gd.constant("ticks_per_second"),
        )

    def px(self, x: float) -> float:
        return (x - self.x0 + MARGIN) * TILE

    def py(self, y: float) -> float:
        return (y - self.y0 + MARGIN) * TILE

    def centre(self, t: Tile) -> tuple[float, float]:
        return self.px(t.x + 0.5), self.py(t.y + 0.5)

    def rect(self, ts: Iterable[Tile]) -> tuple[float, float, float, float]:
        ts = list(ts)
        x0 = min(t.x for t in ts)
        y0 = min(t.y for t in ts)
        x1 = max(t.x for t in ts) + 1
        y1 = max(t.y for t in ts) + 1
        return self.px(x0), self.py(y0), (x1 - x0) * TILE, (y1 - y0) * TILE

    def type_of(self, p: Placement) -> str | None:
        e = self.gd.entities.get(p.name)
        return e.type if e else None

    # ---- entities -------------------------------------------------------------
    def entity(self, i: int, p: Placement) -> Group:
        tp = self.type_of(p)
        ts = self.tiles[i]
        x, y, w, h = self.rect(ts)
        title = _title(p, i)
        if i in self.unknown or tp is None:
            items: list[Prim] = [
                Rect(x, y, w, h, fill=UNKNOWN_FILL, stroke="#000000"),
                Text(x + w / 2, y + h / 2, "?"),
            ]
            return Group(items, title)
        if tp == "transport-belt":
            self.motion.lanes += self.lanes(p, ts)
            return Group(self.belt(p, x, y, w, h), title)
        if tp == "underground-belt":
            return Group(self.underground(p, x, y, w, h), title)
        if tp == "splitter":
            self.motion.lanes += self.lanes(p, ts)
            return Group(self.splitter(p, x, y, w, h, ts), title)
        if tp == "inserter":
            return Group(self.inserter(p, x, y, w, h), title)
        if tp == "electric-pole":
            return Group(self.pole(p, x, y, w, h), title, cls="pole")
        fill = TYPE_FILL.get(tp, "#b0b0b0")
        items = [
            Rect(x + 1.5, y + 1.5, w - 3, h - 3, fill=fill, stroke="#333333", width=1.5, radius=3)
        ]
        label = ""
        recipe = p.extra.get("recipe")
        if recipe:
            label = short(str(recipe))
        elif tp == "furnace":
            label = "F"
        elif tp == "mining-drill":
            label = "D"
        elif tp in ("container", "logistic-container"):
            label = "c"
        if label:
            lines = _wrap(label, max(3, int(w / 6.5)))
            fs = 11 if w >= 3 * TILE else 9
            ty = y + h / 2 - (len(lines) - 1) * fs * 0.55
            for k, line in enumerate(lines):
                items.append(Text(x + w / 2, ty + k * fs * 1.1, line, size=fs))
        if tp == "pipe-to-ground" and p.direction.is_cardinal:
            items.append(chevron(x + w / 2, y + h / 2, p.direction, TILE / 2, "#112233", 2))
        return Group(items, title)

    def lanes(self, p: Placement, ts: frozenset[Tile]) -> list[BeltLane]:
        speed = float(self.gd.entity(p.name).speed or 0)
        if not speed or not p.direction.is_cardinal:
            return []
        return [BeltLane(t, p.direction, s, speed) for t in sorted(ts) for s in (-1, 1)]

    def belt(self, p: Placement, x: float, y: float, w: float, h: float) -> list[Prim]:
        c = tier(p.name, BELT_TIERS)
        return [
            Rect(x + 1, y + 1, w - 2, h - 2, fill=c, opacity=0.55),
            chevron(x + w / 2, y + h / 2, p.direction, TILE / 2, INK, 2.2),
        ]

    def underground(self, p: Placement, x: float, y: float, w: float, h: float) -> list[Prim]:
        c = tier(p.name, BELT_TIERS)
        kind = str(p.extra.get("type", "input"))
        v = p.direction.vector()
        closed = v if kind == "input" else Vec2(-v.x, -v.y)
        cx, cy = x + w / 2, y + h / 2
        bx, by = cx + closed.x * w * 0.38, cy + closed.y * h * 0.38
        bar = (
            Line(bx, y + 2, bx, y + h - 2, INK, 5)
            if closed.x
            else Line(x + 2, by, x + w - 2, by, INK, 5)
        )
        return [
            Rect(x + 1, y + 1, w - 2, h - 2, fill=c, stroke=INK, width=1),
            bar,
            chevron(cx - closed.x * 3, cy - closed.y * 3, p.direction, TILE / 2.6, INK, 2),
        ]

    def splitter(
        self, p: Placement, x: float, y: float, w: float, h: float, ts: frozenset[Tile]
    ) -> list[Prim]:
        c = tier(p.name, BELT_TIERS)
        items: list[Prim] = [
            Rect(x + 1, y + 1, w - 2, h - 2, fill=c, stroke=INK, width=2, radius=4)
        ]
        for t in sorted(ts):
            cx, cy = self.centre(t)
            items.append(chevron(cx, cy, p.direction, TILE / 2.4, INK, 2))
        notes = []
        for key, mark in (("output_priority", "out"), ("input_priority", "in")):
            if key in p.extra:
                notes.append(f"{mark}:{str(p.extra[key])[0].upper()}")
        if "filter" in p.extra:
            f = p.extra["filter"]
            notes.append(short(str(f.get("name", f) if isinstance(f, dict) else f)))
        if notes:
            items.append(Text(x + w / 2, y + h / 2, " ".join(notes), size=8, fill="#000000"))
        return items

    def inserter(self, p: Placement, x: float, y: float, w: float, h: float) -> list[Prim]:
        c = tier(p.name, INSERTER_TIERS)
        e = self.gd.entity(p.name)
        cx, cy = x + w / 2, y + h / 2
        items: list[Prim] = [
            Rect(x + 3, y + 3, w - 6, h - 6, fill=c, opacity=0.35, stroke=c, width=1.5, radius=5)
        ]
        if e.pickup_position is not None and e.insert_position is not None:
            pk = p.position + Vec2.of(e.pickup_position).rotate(p.direction)
            dr = p.position + Vec2.of(e.insert_position).rotate(p.direction)
            reach = max(abs(pk.x - p.position.x), abs(pk.y - p.position.y))
            if reach > 1.6:  # long reach: the whole span
                a = (self.px(pk.x), self.py(pk.y), self.px(dr.x), self.py(dr.y))
            else:  # inside the own tile, from the pickup edge to the drop edge
                ux, uy = dr.x - pk.x, dr.y - pk.y
                n = math.hypot(ux, uy) or 1.0
                ux, uy = ux / n, uy / n
                a = (cx - ux * w * 0.42, cy - uy * h * 0.42, cx + ux * w * 0.42, cy + uy * h * 0.42)
            # a short arrow in ink on the tinted tile; a long one in the tier colour
            items += arrow(*a, c if reach > 1.6 else INK, 2.2)
            rot = float(e.rotation_speed or 0)
            if rot:
                self.motion.arms.append(
                    Arm(p.position, pk, dr, 0.5 / rot, c, (len(self.motion.arms) * 0.618) % 1)
                )
        items.append(Circle(cx, cy, 3, fill=INK))
        if "filters" in p.extra or "override_stack_size" in p.extra:
            items.append(Circle(x + w - 5, y + 5, 2.5, fill="#e91e63"))
        return items

    def pole(self, p: Placement, x: float, y: float, w: float, h: float) -> list[Prim]:
        e = self.gd.entity(p.name)
        r = float(e.supply_area_distance or 0)
        items: list[Prim] = []
        if r:
            cx, cy = x + w / 2, y + h / 2
            items.append(
                Rect(cx - r * TILE, cy - r * TILE, 2 * r * TILE, 2 * r * TILE, cls="supply")
            )
        items.append(
            Rect(
                x + w * 0.28,
                y + h * 0.28,
                w * 0.44,
                h * 0.44,
                fill=TYPE_FILL["electric-pole"],
                stroke=INK,
            )
        )
        return items

    # ---- extras ---------------------------------------------------------------
    def underground_links(self) -> list[Prim]:
        out: list[Prim] = []
        pls = self.pic.layout.placements
        by_tile: dict[Tile, list[int]] = {}
        for i, ts in self.tiles.items():
            for t in ts:
                by_tile.setdefault(t, []).append(i)
        for i, p in enumerate(pls):
            if self.type_of(p) != "underground-belt" or p.extra.get("type", "input") != "input":
                continue
            if not p.direction.is_cardinal:
                continue
            reach = int(self.gd.entity(p.name).max_distance or 0)
            (t0,) = self.tiles[i]
            for k in range(1, reach + 1):
                t1 = t0.neighbor(p.direction, k)
                hit = [
                    j
                    for j in by_tile.get(t1, [])
                    if pls[j].name == p.name and pls[j].direction == p.direction
                ]
                if hit:
                    if pls[hit[0]].extra.get("type", "input") == "output":
                        a, b = self.centre(t0), self.centre(t1)
                        out.append(Line(*a, *b, "#333333", 1.5, dash=(3, 3), opacity=0.6))
                    break
        return out

    def overlaps(self) -> list[Group]:
        seen: dict[Tile, int] = {}
        for ts in self.tiles.values():
            for t in ts:
                seen[t] = seen.get(t, 0) + 1
        return [
            Group(
                [Rect(self.px(t.x), self.py(t.y), TILE, TILE, stroke=MARK_COLOUR, width=3)],
                f"overlap: {n} entities",
            )
            for t, n in sorted(seen.items())
            if n > 1
        ]

    def ports(self) -> list[Group]:
        out = []
        for q in self.pic.ports:
            cx, cy = self.centre(q.tile)
            v = q.direction.vector()
            colour = OUT_COLOUR if q.output else IN_COLOUR
            pts = []
            for ang in (0.0, 2.4, -2.4):
                ca, sa = math.cos(ang), math.sin(ang)
                dx, dy = v.x * ca - v.y * sa, v.x * sa + v.y * ca
                pts.append((cx + dx * TILE * 0.42, cy + dy * TILE * 0.42))
            label = q.label or ("out" if q.output else "in")
            s = 1 if q.output else -1  # label upstream of an input, downstream of an output
            lx, ly = cx + s * v.x * TILE * 1.1, cy + s * v.y * TILE * 1.1
            anchor = "mm"
            if v.x:
                anchor = "lm" if s * v.x > 0 else "rm"
            out.append(
                Group(
                    [
                        Poly(pts, fill=colour, stroke="#000000", opacity=0.85),
                        Text(lx, ly, label, size=10, fill=colour, anchor=anchor, bold=True),
                    ],
                    f"{'output' if q.output else 'input'} {label} at {q.tile.x},{q.tile.y}"
                    f" flowing {q.direction.name}",
                )
            )
        if self.pic.power is not None:
            cx, cy = self.centre(self.pic.power)
            out.append(
                Group(
                    [Circle(cx, cy, TILE * 0.45, stroke="#f1c40f", width=3)],
                    f"power at {self.pic.power.x},{self.pic.power.y}",
                )
            )
        for t, text in self.pic.marks.items():
            out.append(
                Group(
                    [
                        Rect(
                            self.px(t.x) + 1,
                            self.py(t.y) + 1,
                            TILE - 2,
                            TILE - 2,
                            fill=MARK_COLOUR,
                            opacity=0.15,
                            stroke=MARK_COLOUR,
                            width=2.5,
                            dash=(4, 2),
                        )
                    ],
                    text,
                )
            )
        return out

    def grid(self) -> list[Prim]:
        out: list[Prim] = []
        for gx in range(self.x0, self.x1 + 2):
            major = gx % 5 == 0
            out.append(
                Line(
                    self.px(gx),
                    self.py(self.y0),
                    self.px(gx),
                    self.py(self.y1 + 1),
                    "#c8c8c8" if major else "#e4e4e4",
                    1 if major else 0.6,
                )
            )
        for gy in range(self.y0, self.y1 + 2):
            major = gy % 5 == 0
            out.append(
                Line(
                    self.px(self.x0),
                    self.py(gy),
                    self.px(self.x1 + 1),
                    self.py(gy),
                    "#c8c8c8" if major else "#e4e4e4",
                    1 if major else 0.6,
                )
            )
        for gx in range(self.x0, self.x1 + 1):
            if gx % 5 == 0:
                out.append(
                    Text(self.px(gx + 0.5), self.py(self.y0) - 4, str(gx), 9, "#888888", "ms")
                )
        for gy in range(self.y0, self.y1 + 1):
            if gy % 5 == 0:
                out.append(
                    Text(self.px(self.x0) - 4, self.py(gy + 0.5), str(gy), 9, "#888888", "rm")
                )
        bx0, by0, bx1, by1 = self.box
        out.append(
            Rect(
                self.px(bx0),
                self.py(by0),
                (bx1 - bx0 + 1) * TILE,
                (by1 - by0 + 1) * TILE,
                stroke="#555555",
                width=1.5,
                dash=(6, 3),
            )
        )
        return out

    def scene(self) -> Scene:
        W = (self.x1 - self.x0 + 1 + 2 * MARGIN) * TILE
        H = (self.y1 - self.y0 + 1 + 2 * MARGIN) * TILE
        pls = self.pic.layout.placements
        order = {"electric-pole": 3, "inserter": 2}
        idx = sorted(range(len(pls)), key=lambda i: order.get(self.type_of(pls[i]) or "", 1))
        groups = [Group(self.grid())]
        for i in idx:
            g = self.entity(i, pls[i])
            g.ident = i
            groups.append(g)
        groups.append(Group(self.underground_links()))
        groups += self.overlaps()
        groups += self.ports()
        bx0, by0, bx1, by1 = self.box
        return Scene(
            W,
            H,
            groups,
            self.motion,
            Tile(self.x0, self.y0),
            (bx1 - bx0 + 1, by1 - by0 + 1),
            {i: self.rect(ts) for i, ts in self.tiles.items()},
        )


def build(pic: Picture | Layout, gd: GameData) -> Scene:
    if isinstance(pic, Layout):
        pic = Picture(pic)
    return _Builder(gd, pic).scene()


def caption_of(pic: Picture, gd: GameData) -> str:
    w, h = build(pic, gd).size
    counts: dict[str, int] = {}
    for p in pic.layout.placements:
        counts[p.name] = counts.get(p.name, 0) + 1
    parts = ", ".join(f"{n} {k}" for k, n in sorted(counts.items(), key=lambda kv: -kv[1]))
    return f"{w}x{h} = {w * h} tiles; {len(pic.layout.placements)} entities ({parts})"


# ---- animation --------------------------------------------------------------------


def lane_items(lane: BeltLane, t: float, spacing: float) -> list[Vec2]:
    """Item centres (tiles) on a full lane at tick ``t``; positions along the flow are
    ``k * spacing + speed * t`` in world coordinates, so straight runs line up."""
    v = lane.direction.vector()
    left = Vec2(v.y, -v.x)
    c = lane.tile.center()
    along = c.x * v.x + c.y * v.y
    shift = (lane.speed * t + spacing / 2) % spacing
    k = math.ceil((along - 0.5 - shift) / spacing)
    out = []
    while (a := k * spacing + shift) < along + 0.5:
        d = a - along
        out.append(c + v * d + left * (-0.25 * lane.side))
        k += 1
    return out


def arm_hand(arm: Arm, t: float, loop: float) -> tuple[Vec2, bool]:
    """Hand position (tiles) and whether it carries an item, at tick ``t``. The swing is
    stretched a little so that a whole number of cycles fits the animation loop."""
    cycle = 2 * arm.swing
    n = max(1, round(loop / cycle))
    u = (t / (loop / n) + arm.phase) % 1.0
    vp = arm.pickup - arm.pivot
    vd = arm.drop - arm.pivot
    ap, ad = math.atan2(vp.y, vp.x), math.atan2(vd.y, vd.x)
    rp, rd = vp.length(), vd.length()
    carrying = u < 0.5
    s = u * 2 if carrying else (1 - u) * 2  # 0 at pickup, 1 at drop
    s = s * s * (3 - 2 * s)
    delta = ((ad - ap + math.pi) % math.tau) - math.pi
    if abs(abs(delta) - math.pi) < 1e-6:
        delta = math.pi
    ang = ap + delta * s
    r = rp + (rd - rp) * s
    return arm.pivot + Vec2(math.cos(ang) * r, math.sin(ang) * r), carrying


def loop_ticks(motion: Motion, seconds: float) -> float:
    """A loop length near ``seconds`` in which every belt moves a whole number of item
    spacings (so the GIF loops without a jump)."""
    target = seconds * motion.ticks_per_second
    periods = sorted({motion.dot_spacing / ln.speed for ln in motion.lanes})
    if not periods:
        return target
    best = target
    for n in range(1, int(target) * 4 + 1):
        cand = n * periods[-1]
        if cand < target * 0.5:
            continue
        if all(abs(cand / p - round(cand / p)) < 1e-6 for p in periods):
            best = cand
            if cand >= target:
                break
    return best


def frame_motion(scene: Scene, t: float, loop: float) -> list[Prim]:
    """The moving marks of one frame: belt items and inserter arms (with held items)."""
    m = scene.motion
    out: list[Prim] = []
    for ln in m.lanes:
        for c in lane_items(ln, t, m.dot_spacing):
            out.append(Circle(scene.px(c.x), scene.py(c.y), 2.6, fill="#5d4037"))
    for arm in m.arms:
        hand, carrying = arm_hand(arm, t, loop)
        x0, y0 = scene.px(arm.pivot.x), scene.py(arm.pivot.y)
        x1, y1 = scene.px(hand.x), scene.py(hand.y)
        out.append(Line(x0, y0, x1, y1, "#333333", 2.5))
        out.append(Circle(x1, y1, 3.2 if carrying else 2.2, fill="#5d4037" if carrying else INK))
    return out


# ---- inputs -----------------------------------------------------------------------


def _dir16(v: Any) -> Direction:
    return Direction.from_blueprint(int(v or 0))


def picture_from_submission(d: Mapping[str, Any]) -> Picture:
    """A judge submission (``{"entities": [{"name", "position": [x, y], "direction",
    "extra"}], "inputs", "outputs", "power"}``, directions in blueprint 16-way units)."""
    pls = [
        Placement(
            name=e["name"],
            position=Vec2(float(e["position"][0]), float(e["position"][1])),
            direction=_dir16(e.get("direction", 0)),
            extra=dict(e.get("extra") or {}),
        )
        for e in d["entities"]
    ]
    ports: list[Port] = []
    for key, is_out in (("inputs", False), ("outputs", True)):
        for q in d.get(key) or []:
            if q.get("lanes"):
                label = " / ".join(f"{k}:{short(v)}" for k, v in sorted(q["lanes"].items()))
            else:
                label = short(str(q.get("item") or ""))
            tile = Tile(int(q["tile"][0]), int(q["tile"][1]))
            ports.append(Port(tile, _dir16(q.get("direction")), label, is_out))
    power = d.get("power")
    return Picture(
        Layout(pls),
        ports=ports,
        power=Tile(int(power[0]), int(power[1])) if power else None,
    )
