"""SVG / HTML output of a :class:`fgen.layout.scene.Scene` (what the marks mean is in
:mod:`fgen.layout.scene`). Every entity has a hover title (name, position, direction,
settings); poles show their supply area on hover. No third-party dependency.
:func:`to_html` puts one or more pictures on a page, all at the same scale."""

from __future__ import annotations

import html
from collections.abc import Mapping, Sequence
from typing import Any

from fgen.data.schema import GameData
from fgen.layout.model import Layout
from fgen.layout.scene import (
    LEGEND,
    Circle,
    Group,
    Line,
    Picture,
    Poly,
    Prim,
    Rect,
    Text,
    build,
    caption_of,
    picture_from_submission,
)

__all__ = ["Picture", "caption_of", "picture_from_submission", "prims_svg", "to_html", "to_svg"]

_H = {"m": "middle", "l": "start", "r": "end"}
_V = {"m": "middle", "s": "auto"}


def _esc(s: Any) -> str:
    return html.escape(str(s), quote=True)


def _paint(fill: str | None, opacity: float, stroke: str | None, width: float) -> str:
    out = f'fill="{fill}"' if fill else 'fill="none"'
    if fill and opacity != 1.0:
        out += f' fill-opacity="{opacity:g}"'
    if stroke:
        out += f' stroke="{stroke}" stroke-width="{width:g}"'
    return out


def _prim(p: Prim) -> str:
    if isinstance(p, Rect):
        a = f'x="{p.x:.1f}" y="{p.y:.1f}" width="{p.w:.1f}" height="{p.h:.1f}"'
        if p.radius:
            a += f' rx="{p.radius:g}"'
        if p.cls:
            return f'<rect class="{p.cls}" {a}/>'
        a += " " + _paint(p.fill, p.opacity, p.stroke, p.width)
        if p.dash:
            a += f' stroke-dasharray="{p.dash[0]:g} {p.dash[1]:g}"'
        return f"<rect {a}/>"
    if isinstance(p, Line):
        a = (
            f'x1="{p.x0:.1f}" y1="{p.y0:.1f}" x2="{p.x1:.1f}" y2="{p.y1:.1f}" '
            f'stroke="{p.stroke}" stroke-width="{p.width:g}" stroke-linecap="round"'
        )
        if p.dash:
            a += f' stroke-dasharray="{p.dash[0]:g} {p.dash[1]:g}"'
        if p.opacity != 1.0:
            a += f' opacity="{p.opacity:g}"'
        return f"<line {a}/>"
    if isinstance(p, Poly):
        pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in p.points)
        tag = "polygon" if p.closed else "polyline"
        a = _paint(p.fill if p.closed else None, p.opacity, p.stroke, p.width)
        if not p.closed:
            a += ' stroke-linecap="round" stroke-linejoin="round"'
        if p.opacity != 1.0 and not p.fill:
            a += f' opacity="{p.opacity:g}"'
        return f'<{tag} points="{pts}" {a}/>'
    if isinstance(p, Circle):
        return f'<circle cx="{p.cx:.1f}" cy="{p.cy:.1f}" r="{p.r:g}" ' + (
            _paint(p.fill, 1.0, p.stroke, p.width) + "/>"
        )
    assert isinstance(p, Text)
    a = (
        f'x="{p.x:.1f}" y="{p.y:.1f}" font-size="{p.size:g}" fill="{p.fill}" '
        f'text-anchor="{_H[p.anchor[0]]}" dominant-baseline="{_V[p.anchor[1]]}"'
    )
    if p.bold:
        a += ' font-weight="bold"'
    return f"<text {a}>{_esc(p.text)}</text>"


def prims_svg(prims: Sequence[Prim]) -> str:
    """SVG elements of loose primitives (no ``<svg>`` around them)."""
    return "".join(_prim(p) for p in prims)


def _group(g: Group) -> str:
    body = "".join(_prim(p) for p in g.items)
    title = f"<title>{_esc(g.title)}</title>" if g.title else ""
    cls = f' class="{g.cls}"' if g.cls else ""
    if g.ident is not None:
        cls += f' data-i="{g.ident}"'
    return f"<g{cls}>{body}{title}</g>"


def to_svg(pic: Picture | Layout, gd: GameData) -> str:
    sc = build(pic, gd)
    W, H = sc.width, sc.height
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:g} {H:g}" width="{W:g}" '
        f'height="{H:g}" font-family="sans-serif">'
        "<style>"
        ".supply{fill:#f1c40f;fill-opacity:0;stroke:none;pointer-events:none}"
        ".pole:hover .supply{fill-opacity:.15;stroke:#b7950b;stroke-dasharray:4 2}"
        "</style>"
        f'<rect width="{W:g}" height="{H:g}" fill="#fbfbf8"/>'
        + "".join(_group(g) for g in sc.groups)
        + "</svg>"
    )


def to_html(
    panels: Sequence[tuple[str, Picture]],
    gd: GameData,
    title: str = "layouts",
    notes: Mapping[str, str] | None = None,
) -> str:
    """One page, one panel per picture (caption, size line, SVG), same scale."""
    blocks = []
    for name, pic in panels:
        extra = (notes or {}).get(name, "")
        blocks.append(
            "<section>"
            f"<h2>{_esc(name)}</h2>"
            f'<p class="cap">{_esc(caption_of(pic, gd))}'
            + (f"<br>{_esc(extra)}" if extra else "")
            + "</p>"
            f'<div class="fig">{to_svg(pic, gd)}</div>'
            "</section>"
        )
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>{_esc(title)}</title>"
        "<style>body{font-family:sans-serif;margin:16px;background:#fff;color:#222}"
        "h1{font-size:18px}h2{font-size:15px;margin:18px 0 2px}"
        ".cap{font-size:12px;color:#555;margin:0 0 6px}"
        ".fig{overflow:auto;border:1px solid #ddd;display:inline-block;max-width:100%}"
        ".legend{font-size:12px;color:#444;max-width:1100px}"
        "#z{position:sticky;top:0;background:#fff;padding:4px 0;font-size:12px}"
        "</style></head><body>"
        f"<h1>{_esc(title)}</h1><p class='legend'>{_esc(LEGEND)}. "
        "Hover an entity for its name, position and settings; a pole for its supply area.</p>"
        "<div id='z'>zoom <input type='range' min='0.3' max='3' step='0.1' value='1' "
        "oninput=\"document.querySelectorAll('.fig svg').forEach(s=>{"
        "s.style.width=(s.viewBox.baseVal.width*this.value)+'px';"
        "s.style.height=(s.viewBox.baseVal.height*this.value)+'px'})\"></div>"
        + "".join(blocks)
        + "</body></html>"
    )
