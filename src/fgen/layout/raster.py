"""PNG and animated GIF output of a :class:`fgen.layout.scene.Scene` (Pillow, the
optional ``draw`` extra: ``uv run --extra draw ...``).

The GIF is a schematic, not a simulation: every belt lane is drawn as running full at
its tier's speed and every inserter swings at its rotation speed (both from the game
data), whether or not the real line would keep them busy. It shows which way things
move; rates come from the judge.

Several pictures stack vertically at the same scale, each with a caption strip.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from fgen.data.schema import GameData
from fgen.layout.scene import (
    LEGEND,
    Circle,
    Line,
    Motion,
    Picture,
    Poly,
    Prim,
    Rect,
    Scene,
    Text,
    build,
    caption_of,
    frame_motion,
    loop_ticks,
)

SS = 2  # supersampling factor
BG = "#fbfbf8"
FRAME_MS = 40  # GIF frame delay


def _rgba(colour: str | None, opacity: float = 1.0) -> tuple[int, int, int, int] | None:
    if colour is None:
        return None
    c = colour.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), round(255 * opacity)


_FONTS: dict[tuple[int, bool], Any] = {}


def _font(size: float, bold: bool = False) -> Any:
    key = (round(size * SS), bold)
    if key not in _FONTS:
        _FONTS[key] = ImageFont.load_default(size=key[0])
    return _FONTS[key]


def _dashed(
    d: ImageDraw.ImageDraw,
    a: tuple[float, float],
    b: tuple[float, float],
    fill: Any,
    width: int,
    dash: tuple[float, float],
) -> None:
    (x0, y0), (x1, y1) = a, b
    n = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
    if not n:
        return
    on, off = dash[0] * SS, dash[1] * SS
    s = 0.0
    while s < n:
        e = min(n, s + on)
        d.line(
            [
                (x0 + (x1 - x0) * s / n, y0 + (y1 - y0) * s / n),
                (x0 + (x1 - x0) * e / n, y0 + (y1 - y0) * e / n),
            ],
            fill=fill,
            width=width,
        )
        s = e + off


def _draw(d: ImageDraw.ImageDraw, p: Prim, dx: float, dy: float) -> None:
    k = SS
    if isinstance(p, Rect):
        if p.cls == "supply":
            return
        box = [(p.x + dx) * k, (p.y + dy) * k, (p.x + dx + p.w) * k, (p.y + dy + p.h) * k]
        fill = _rgba(p.fill, p.opacity)
        w = max(1, round(p.width * k))
        if p.dash:
            if fill:
                d.rectangle(box, fill=fill)
            x0, y0, x1, y1 = box
            out = _rgba(p.stroke)
            for a, b in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1))):
                _dashed(d, a, b, out, w, p.dash)
            for a, b in (((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))):
                _dashed(d, a, b, out, w, p.dash)
            return
        out = _rgba(p.stroke) if p.stroke else None
        if p.radius:
            d.rounded_rectangle(box, radius=p.radius * k, fill=fill, outline=out, width=w)
        else:
            d.rectangle(box, fill=fill, outline=out, width=w if out else 0)
    elif isinstance(p, Line):
        a = ((p.x0 + dx) * k, (p.y0 + dy) * k)
        b = ((p.x1 + dx) * k, (p.y1 + dy) * k)
        fill = _rgba(p.stroke, p.opacity)
        w = max(1, round(p.width * k))
        if p.dash:
            _dashed(d, a, b, fill, w, p.dash)
        else:
            d.line([a, b], fill=fill, width=w)
    elif isinstance(p, Poly):
        pts = [((x + dx) * k, (y + dy) * k) for x, y in p.points]
        w = max(1, round(p.width * k))
        if p.closed:
            d.polygon(
                pts,
                fill=_rgba(p.fill, p.opacity),
                outline=_rgba(p.stroke) if p.stroke else None,
                width=w if p.stroke else 0,
            )
        else:
            d.line(pts, fill=_rgba(p.stroke, p.opacity), width=w, joint="curve")
    elif isinstance(p, Circle):
        box = [
            (p.cx + dx - p.r) * k,
            (p.cy + dy - p.r) * k,
            (p.cx + dx + p.r) * k,
            (p.cy + dy + p.r) * k,
        ]
        d.ellipse(
            box,
            fill=_rgba(p.fill),
            outline=_rgba(p.stroke) if p.stroke else None,
            width=max(1, round(p.width * k)) if p.stroke else 0,
        )
    else:
        assert isinstance(p, Text)
        d.text(
            ((p.x + dx) * k, (p.y + dy) * k),
            p.text,
            fill=_rgba(p.fill),
            font=_font(p.size, p.bold),
            anchor=p.anchor,
            stroke_width=1 if p.bold else 0,
            stroke_fill=_rgba(p.fill) if p.bold else None,
        )


def _lines(text: str, size: float, width: float) -> list[str]:
    """``text`` broken at spaces into lines no wider than ``width`` px."""
    f = _font(size)
    out: list[str] = []
    for word in text.split(" "):
        if out and f.getlength(out[-1] + " " + word) <= width * SS:
            out[-1] += " " + word
        else:
            out.append(word)
    return out


class _Sheet:
    """Panels stacked vertically: static layer once, moving marks per frame."""

    def __init__(self, panels: Sequence[tuple[str, Picture]], gd: GameData) -> None:
        self.items: list[tuple[str, str, Scene]] = [
            (name, caption_of(pic, gd), build(pic, gd)) for name, pic in panels
        ]
        self.width = max(max(sc.width for _, _, sc in self.items), 640)
        text_w = self.width - 16
        caps = [_lines(cap, 10, text_w) for _, cap, _ in self.items]
        legend = _lines(LEGEND, 9, text_w)
        self.height = (
            sum(
                22 + 13 * len(c) + sc.height for c, (_, _, sc) in zip(caps, self.items, strict=True)
            )
            + 13 * len(legend)
            + 8
        )
        img = Image.new("RGBA", (round(self.width * SS), round(self.height * SS)), BG)
        d = ImageDraw.Draw(img, "RGBA")
        y = 0.0
        self.offsets = []
        for (name, _, sc), cap in zip(self.items, caps, strict=True):
            d.text((8 * SS, (y + 4) * SS), name, fill=(0, 0, 0), font=_font(13), anchor="lt")
            y += 22
            for line in cap:
                d.text((8 * SS, y * SS), line, fill=(85, 85, 85), font=_font(10), anchor="lt")
                y += 13
            self.offsets.append(y)
            for g in sc.groups:
                for p in g.items:
                    _draw(d, p, 0, y)
            y += sc.height
        for line in legend:
            d.text((8 * SS, y * SS), line, fill=(100, 100, 100), font=_font(9), anchor="lt")
            y += 13
        self.base = img

    def frame(self, t: float | None, loop: float) -> Image.Image:
        img = self.base.copy()
        if t is not None:
            d = ImageDraw.Draw(img, "RGBA")
            for (_, _, sc), y in zip(self.items, self.offsets, strict=True):
                for p in frame_motion(sc, t, loop):
                    _draw(d, p, 0, y)
        return img.resize((round(self.width), round(self.height)), Image.Resampling.LANCZOS)


def to_png(panels: Sequence[tuple[str, Picture]], gd: GameData, path: Path | str) -> Path:
    path = Path(path)
    _Sheet(panels, gd).frame(None, 0).convert("RGB").save(path, optimize=True)
    return path


def to_gif(
    panels: Sequence[tuple[str, Picture]],
    gd: GameData,
    path: Path | str,
    seconds: float = 2.4,
) -> Path:
    """Looping GIF; the loop is stretched so that every belt moves a whole number of
    item spacings (no jump at the seam)."""
    path = Path(path)
    sheet = _Sheet(panels, gd)
    first = sheet.items[0][2].motion
    lanes = [ln for _, _, sc in sheet.items for ln in sc.motion.lanes]
    loop = loop_ticks(Motion(lanes, [], first.spacing, first.ticks_per_second), seconds)
    tps = first.ticks_per_second
    step = tps * FRAME_MS / 1000  # ticks per frame, real time
    n = max(1, round(loop / step))
    frames = [sheet.frame(loop * i / n, loop).convert("RGB") for i in range(n)]
    pal = frames[0].quantize(colors=255, method=Image.Quantize.MEDIANCUT)
    q = [f.quantize(palette=pal, dither=Image.Dither.NONE) for f in frames]
    q[0].save(
        path,
        save_all=True,
        append_images=q[1:],
        duration=round(loop / n / tps * 1000),
        loop=0,
        optimize=False,
        disposal=1,
    )
    return path


def to_view_png(pic: Picture, gd: GameData, data: dict[str, Any], path: Path | str) -> Path:
    """A still of a numbers page (:mod:`fgen.layout.view`): the rate gauge, the layout
    with the first scenario's frames and lane strips, the unsure hatches, the frame tally."""
    from fgen.layout.view import GAUGE_WIDTH, gauge_prims, static_prims, tally, tally_text

    path = Path(path)
    sc = build(pic, gd)
    gh, gp = gauge_prims(data["gauge"]) if data.get("gauge") else (0.0, [])
    scs = data.get("scenarios") or [{}]
    lines = [str(data.get("title") or ""), str(scs[0].get("name") or "")]
    tt = tally_text(tally(scs[0], {str(k): v for k, v in (data.get("unsure") or {}).items()}))
    width = max(sc.width, GAUGE_WIDTH)
    wrapped = [w for line in [*lines, tt] if line for w in _lines(line, 10, width - 16)]
    top = gh + 13 * len(wrapped) + 6
    img = Image.new("RGBA", (round(width * SS), round((top + sc.height) * SS)), BG)
    d = ImageDraw.Draw(img, "RGBA")
    for p in gp:
        _draw(d, p, 0, 0)
    y = gh
    for line in wrapped:
        d.text((8 * SS, y * SS), line, fill=(40, 40, 40), font=_font(10), anchor="lt")
        y += 13
    for g in sc.groups:
        for p in g.items:
            _draw(d, p, 0, top)
    for p in static_prims(sc, data):
        _draw(d, p, 0, top)
    img = img.resize((round(width), round(top + sc.height)), Image.Resampling.LANCZOS)
    img.convert("RGB").save(path, optimize=True)
    return path
