# ruff: noqa: E501  (the embedded JavaScript)
"""An HTML page that shows a layout together with numbers about it: a model's
prediction and the game's measurement, per entity and per belt lane, for one or more
scenarios (say supply 100 % / 80 % / 40 %, power 60 %).

The page draws the layout once (:mod:`fgen.layout.svg`) and animates what the data says:
items move along each lane at the belt's speed, as dense as the lane's ``fill`` (rate
over capacity), coloured by item; machines get a frame coloured by ``state`` and a bar
that fills once per craft at the rate the data gives. Hover shows the entity's text.
Nothing here models anything: the numbers come from the data file, and the animation is
those numbers made visible, not a simulation.

Data file (JSON)::

    {"title": "...", "items": {"iron-plate": "#7f8c8d", ...},          # colours, optional
     "per_tile": 4,                     # items per lane per tile at fill 1 (game constant)
     "gauge": {"target": 15, "tolerance": 0.01,                         # optional
               "model": [14.5, 15.0], "measured": 14.78,
               "flow_only": 0.75, "notes": ["..."]},
     "unsure": {"12": "why the model is unsure here", ...},             # optional
     "texts": {"12": "hover text used where a scenario's entity has none"},  # optional
     "scenarios": [
       {"name": "supply 100%", "summary": "model 15.0/s, measured 15.000/s",
        "notes": ["..."], "lane_mode": "diff",                          # optional
        "entities": {"12": {"text": "line 1\\nline 2", "state": "working",
                            "util": 0.93, "craft_s": 0.5,
                            "range": [0.85, 0.94], "measured": 0.93,  # optional
                            "tol": 0.03, "unit": "crafts/s"}},
        "lanes": [{"tile": [x, y], "dir": 4, "side": -1, "item": "iron-plate",
                   "fill": 0.6, "speed": 0.03125, "diff": -0.12}]}]}

``dir`` is the blueprint 16-way direction of the flow; ``side`` -1 is the lane on the
left of the flow, +1 the right. ``state`` is one of ``working``, ``limited`` (works part
of the time), ``starved`` (waits for input), ``blocked`` (output full), ``idle``,
``off`` (model and measurement disagree), ``unknown``, and for a comparison of a model's
range with a measurement ``inside`` (grey), ``below`` (pink), ``above`` (blue); ``util``
is the share of time crafting, ``craft_s`` the seconds per craft at full speed (for the
bar). An entity with ``range`` and ``measured`` gets a small gauge in its hover box:
the range, the range widened by ``tol`` (an absolute tolerance in the same unit), the
measured value. A scenario may carry ``notes``, a list of lines shown under the summary.

Optional parts (old files without them render as before):

- ``gauge``: a rate gauge above the layout, full scale and zoomed to 95-101 % of the
  target: the target, the judge's pass band (``target x (1 - tolerance)`` up to
  ``target x (1 + tolerance)``), the model as a range ``[lower, upper]`` (one number:
  ``lower == upper``), the measured rate as a dot, pass / fail in words. ``flow_only``
  (optional) is a rate the model gives before a flag sets its prediction to 0, drawn as
  a hollow tick. The gauge only draws the numbers it gets; where the range comes from is
  the data's business.
- ``unsure``: entity index -> reason. Those entities are hatched (a layer that can be
  switched off) and the reason is added to their hover text; the page counts the
  ``below`` frames inside and outside the layer.
- ``lane_mode: "diff"`` on a scenario: each lane that has a number ``diff`` (measured -
  model as a share of the lane's capacity) gets a strip, red where the game moves less,
  blue where it moves more, white-grey where they agree (``diff`` 0); lanes without
  ``diff`` get none. Items still move by ``fill``.

:func:`gauge_prims` and :func:`static_prims` return the gauge and the first scenario's
frames and hatches as drawing primitives, so :mod:`fgen.layout.raster` can write a PNG
of the page's static state.
"""

from __future__ import annotations

import html
import json
from collections.abc import Mapping
from typing import Any

from fgen.data.schema import GameData
from fgen.layout.scene import (
    LEGEND,
    MARGIN,
    TILE,
    Circle,
    Line,
    Picture,
    Poly,
    Prim,
    Rect,
    Scene,
    Text,
    build,
    caption_of,
)
from fgen.layout.svg import prims_svg, to_svg

STATE_COLOURS = {
    "working": "#27ae60",
    "limited": "#f39c12",
    "starved": "#e74c3c",
    "blocked": "#8e44ad",
    "idle": "#7f8c8d",
    "unknown": "#bdc3c7",
    "off": "#e84393",
    "inside": "#9a9a9a",
    "below": "#e84393",
    "above": "#2e86de",
}
COMPARE_STATES = ("inside", "below", "above")
PASS_COLOUR = "#1e8449"
FAIL_COLOUR = "#c0392b"
MODEL_COLOUR = "#2e86de"
HATCH_COLOUR = "#d35400"
GAUGE_WIDTH = 760
ZOOM = (0.95, 1.01)  # the zoomed scale of the gauge, as shares of the target


# ---- the rate gauge ---------------------------------------------------------------


def verdicts(g: Mapping[str, Any]) -> tuple[bool | None, str]:
    """(judge passes?, the model's statement) for a gauge."""
    t, tol = float(g["target"]), float(g.get("tolerance", 0))
    thr = t * (1 - tol)
    lo, hi = (float(v) for v in g["model"])
    m = g.get("measured")
    passed = None if m is None else float(m) >= thr - 1e-9
    if hi < thr - 1e-9:
        model = "will not pass"
    elif lo >= thr - 1e-9:
        model = "passes"
    else:
        model = "may pass (the range straddles the threshold)"
    return passed, model


def _fmt(v: float) -> str:
    return f"{v:.3f}".rstrip("0").rstrip(".") if abs(v) < 100 else f"{v:.1f}"


def gauge_prims(g: Mapping[str, Any], width: float = GAUGE_WIDTH) -> tuple[float, list[Prim]]:
    """Height and primitives (pixels, origin top left) of the rate gauge."""
    t, tol = float(g["target"]), float(g.get("tolerance", 0))
    thr = t * (1 - tol)
    lo, hi = (float(v) for v in g["model"])
    m = None if g.get("measured") is None else float(g["measured"])
    fo = None if g.get("flow_only") is None else float(g["flow_only"])
    passed, model = verdicts(g)
    out: list[Prim] = []
    y = 16.0
    if passed is not None:
        word = "PASS" if passed else "FAIL"
        out.append(
            Text(
                8,
                y,
                f"judge: {word}  (measured {_fmt(m or 0)}/s, passes at >= {_fmt(thr)}/s)",
                13,
                PASS_COLOUR if passed else FAIL_COLOUR,
                "lm",
                bold=True,
            )
        )
    rng = _fmt(hi) if abs(hi - lo) < 1e-9 else f"{_fmt(lo)} to {_fmt(hi)}"
    y += 18
    out.append(Text(8, y, f"model: {rng}/s, so it {model}", 13, MODEL_COLOUR, "lm", bold=True))
    y += 14
    x0, x1 = 118.0, width - 24.0
    vmax = max(t * (1 + tol), hi, m or 0, fo or 0) * 1.04
    for label, a, b in (
        ("full scale", 0.0, vmax),
        (f"zoom {ZOOM[0]:.0%}-{ZOOM[1]:.0%}", t * ZOOM[0], t * ZOOM[1]),
    ):
        y += 22
        out += _scale(y, x0, x1, a, b, label, t, tol, lo, hi, m, fo, passed)
        y += 22
    per_line = int((width - 16) / 5.6)  # about 5.6 px per character at size 11
    for note in g.get("notes", []):
        for line in _wrap_words(str(note), per_line):
            y += 14
            out.append(Text(8, y, line, 11, "#444444", "lm"))
    return y + 10, out


def _wrap_words(text: str, width: int) -> list[str]:
    lines: list[str] = []
    for w in text.split(" "):
        if lines and len(lines[-1]) + 1 + len(w) <= width:
            lines[-1] += " " + w
        else:
            lines.append(w)
    return lines


def nice_ticks(a: float, b: float, n: int = 6) -> list[float]:
    """About ``n`` round numbers (1, 2, 5 x 10^k apart) from ``a`` to ``b``."""
    import math

    span = b - a
    if span <= 0:
        return [a]
    raw = span / n
    p = 10 ** math.floor(math.log10(raw))
    step = next(k * p for k in (1, 2, 5, 10) if k * p >= raw)
    first = math.ceil(a / step - 1e-9) * step
    return [first + k * step for k in range(int((b - first) / step + 1e-9) + 1)]


def _scale(
    y: float,
    x0: float,
    x1: float,
    a: float,
    b: float,
    label: str,
    t: float,
    tol: float,
    lo: float,
    hi: float,
    m: float | None,
    fo: float | None,
    passed: bool | None,
) -> list[Prim]:
    def X(v: float) -> float:
        return x0 + (min(max(v, a), b) - a) / (b - a) * (x1 - x0)

    out: list[Prim] = [
        Text(8, y, label, 11, "#555555", "lm"),
        Line(x0, y + 9, x1, y + 9, "#888888", 1),
    ]
    for v in nice_ticks(a, b):
        out.append(Line(X(v), y + 9, X(v), y + 13, "#888888", 1))
        out.append(Text(X(v), y + 20, _fmt(v), 9, "#777777", "mm"))
    band0, band1 = t * (1 - tol), t * (1 + tol)
    if band1 > a and band0 < b:
        out.append(
            Rect(X(band0), y - 9, max(2.0, X(band1) - X(band0)), 18, fill=PASS_COLOUR, opacity=0.18)
        )
    if a <= t <= b:
        out.append(Line(X(t), y - 11, X(t), y + 11, "#222222", 1.5, dash=(3, 2)))
    # the model's range
    if hi < a or lo > b:
        edge = x0 if hi < a else x1
        out.append(_offscale(edge, y, MODEL_COLOUR, hi < a))
    else:
        w = max(4.0, X(hi) - X(lo))
        xa = X(lo) if X(hi) - X(lo) >= 4 else X(hi) - w / 2
        out.append(
            Rect(xa, y - 5, w, 10, fill=MODEL_COLOUR, opacity=0.55, stroke=MODEL_COLOUR, width=1.2)
        )
    if fo is not None and a <= fo <= b:
        out.append(Rect(X(fo) - 2, y - 7, 4, 14, stroke=MODEL_COLOUR, width=1.2))
    if m is not None:
        colour = PASS_COLOUR if passed else FAIL_COLOUR
        if a <= m <= b:
            out.append(Circle(X(m), y, 5.5, fill=colour, stroke="#000000", width=1.2))
        else:
            out.append(_offscale(x0 if m < a else x1, y, colour, m < a))
    return out


def _offscale(x: float, y: float, colour: str, left: bool) -> Poly:
    """A value off the scale: a small arrow head at the edge it lies beyond."""
    s = -1 if left else 1
    return Poly([(x + s * 7, y), (x, y - 5), (x, y + 5)], fill=colour, stroke="#000000", width=0.8)


# ---- frames and hatches -----------------------------------------------------------


def hatch_lines(
    x: float, y: float, w: float, h: float, step: float = 6.0, colour: str = HATCH_COLOUR
) -> list[Prim]:
    """Diagonal lines (lower left to upper right) clipped to a rectangle."""
    out: list[Prim] = []
    c = step / 2
    while c < w + h:
        # the line u + v = c in box coordinates (u right, v up from the bottom edge)
        pts = []
        for u, v in ((c, 0.0), (0.0, c), (w, c - w), (c - h, h)):
            if -1e-9 <= u <= w + 1e-9 and -1e-9 <= v <= h + 1e-9:
                pts.append((x + u, y + h - v))
        pts = sorted(set(pts))
        if len(pts) >= 2:
            (ax, ay), (bx, by) = pts[0], pts[-1]
            out.append(Line(ax, ay, bx, by, colour, 1.3, opacity=0.75))
        c += step
    return out


def unsure_prims(sc: Scene, unsure: Mapping[str, Any]) -> list[Prim]:
    out: list[Prim] = []
    for i in unsure:
        b = sc.boxes.get(int(i))
        if b:
            out += hatch_lines(b[0] + 1, b[1] + 1, b[2] - 2, b[3] - 2)
    return out


def tally(scenario: Mapping[str, Any], unsure: Mapping[str, Any]) -> dict[str, int]:
    """Comparison frames of a scenario: inside / below / above, and the ``below`` ones
    inside (flagged in advance) and outside (a hole in the model) the unsure layer."""
    n = {"inside": 0, "below": 0, "above": 0, "below_flagged": 0, "below_hole": 0}
    for i, e in (scenario.get("entities") or {}).items():
        st = e.get("state")
        if st in COMPARE_STATES:
            n[st] += 1
            if st == "below":
                n["below_flagged" if i in unsure else "below_hole"] += 1
    return n


def tally_text(n: Mapping[str, int]) -> str:
    if not (n["inside"] + n["below"] + n["above"]):
        return ""
    return (
        f"frames: {n['inside']} inside the model's range (grey), {n['below']} below it (pink: "
        f"{n['below_flagged']} inside the hatched 'model unsure' layer = flagged in advance, "
        f"{n['below_hole']} outside it = holes in the model), {n['above']} above it (blue)"
    )


def static_prims(sc: Scene, data: Mapping[str, Any], scenario: int = 0) -> list[Prim]:
    """What the page's script draws over the layout when it opens (frames of one scenario)
    plus the unsure hatches; for a still image."""
    out = unsure_prims(sc, data.get("unsure") or {})
    scs = data.get("scenarios") or []
    if not scs:
        return out
    S = scs[scenario]
    for i, e in (S.get("entities") or {}).items():
        b = sc.boxes.get(int(i))
        if not b or not e.get("state"):
            continue
        out.append(
            Rect(
                b[0] + 1,
                b[1] + 1,
                b[2] - 2,
                b[3] - 2,
                stroke=STATE_COLOURS.get(e["state"], "#000000"),
                width=4 if b[2] > TILE else 2.5,
            )
        )
    if S.get("lane_mode") == "diff":
        for L in S.get("lanes") or []:
            if L.get("diff") is not None:
                out.append(_strip(sc, L))
    return out


def diff_colour(d: float) -> tuple[str, float]:
    """Colour and opacity of a lane strip for measured - model (share of capacity)."""
    if abs(d) < 1e-9:
        return "#bbbbbb", 0.35
    return ("#d62728" if d < 0 else "#1f6fd1"), min(0.9, 0.3 + abs(d) * 2)


def _strip(sc: Scene, L: Mapping[str, Any]) -> Rect:
    vec = {0: (0, -1), 4: (1, 0), 8: (0, 1), 12: (-1, 0)}[int(L["dir"])]
    left = (vec[1], -vec[0])
    off = -0.25 * L["side"]
    cx = L["tile"][0] + 0.5 + left[0] * off
    cy = L["tile"][1] + 0.5 + left[1] * off
    w = 1.0 if vec[0] else 0.5
    h = 0.5 if vec[0] else 1.0
    colour, op = diff_colour(float(L["diff"]))
    return Rect(sc.px(cx - w / 2), sc.py(cy - h / 2), w * TILE, h * TILE, fill=colour, opacity=op)


_JS = r"""
const D = DATA, svg = document.querySelector('#fig svg');
const NS = 'http://www.w3.org/2000/svg';
const px = x => (x - D.origin[0] + D.margin) * D.tile;
const py = y => (y - D.origin[1] + D.margin) * D.tile;
const VEC = {0:[0,-1],4:[1,0],8:[0,1],12:[-1,0]};
const palette = ['#e67e22','#2980b9','#8e44ad','#16a085','#c0392b','#2c3e50','#d35400','#7f8c8d'];
const colours = Object.assign({}, D.items || {});
const unsure = D.unsure || {};
let next = 0;
function colour(item){ if(!(item in colours)) colours[item] = palette[next++ % palette.length]; return colours[item]; }
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
// move native titles out of the way: the panel shows them
const titles = {};
svg.querySelectorAll('g[data-i]').forEach(g => {
  const t = g.querySelector(':scope > title');
  if (t) { titles[g.dataset.i] = t.textContent; t.remove(); }
});
const strips = document.createElementNS(NS, 'g'); svg.appendChild(strips);
const over = document.createElementNS(NS, 'g'); svg.appendChild(over);
const dots = document.createElementNS(NS, 'g'); svg.appendChild(dots);
let sc = 0, speed = 1, paused = false, t = 0, last = null, lanes = [], bars = [];

function diffColour(d){
  if (Math.abs(d) < 1e-9) return ['#bbbbbb', 0.35];
  return [d < 0 ? '#d62728' : '#1f6fd1', Math.min(0.9, 0.3 + Math.abs(d) * 2)];
}

function tally(S){
  const n = {inside:0, below:0, above:0, flagged:0, hole:0};
  for (const [i, e] of Object.entries(S.entities || {})) {
    if (!(e.state in n)) continue;
    n[e.state]++;
    if (e.state === 'below') { if (i in unsure) n.flagged++; else n.hole++; }
  }
  if (!(n.inside + n.below + n.above)) return '';
  return `frames: ${n.inside} inside the model's range (grey), ${n.below} below it (pink: ${n.flagged} inside the hatched 'model unsure' layer = flagged in advance, ${n.hole} outside it = holes in the model), ${n.above} above it (blue)`;
}

function build(){
  over.innerHTML = ''; dots.innerHTML = ''; strips.innerHTML = ''; lanes = []; bars = [];
  const S = D.scenarios[sc];
  document.getElementById('summary').textContent = S.summary || '';
  document.getElementById('notes').textContent = (S.notes || []).join('\n');
  document.getElementById('tally').textContent = tally(S);
  for (const [i, e] of Object.entries(S.entities || {})) {
    const b = D.boxes[i]; if (!b || !e.state) continue;
    const r = document.createElementNS(NS, 'rect');
    r.setAttribute('x', b[0]+1); r.setAttribute('y', b[1]+1);
    r.setAttribute('width', b[2]-2); r.setAttribute('height', b[3]-2);
    r.setAttribute('fill', 'none'); r.setAttribute('stroke', D.states[e.state] || '#000');
    r.setAttribute('stroke-width', b[2] > D.tile ? 4 : 2.5); r.setAttribute('pointer-events', 'none');
    over.appendChild(r);
    if (e.util != null && e.craft_s && b[2] > D.tile) {
      const bg = document.createElementNS(NS, 'rect'), fg = document.createElementNS(NS, 'rect');
      for (const q of [bg, fg]) { q.setAttribute('x', b[0]+6); q.setAttribute('y', b[1]+b[3]-11);
        q.setAttribute('height', 5); q.setAttribute('pointer-events', 'none'); over.appendChild(q); }
      bg.setAttribute('width', b[2]-12); bg.setAttribute('fill', '#ffffff99');
      fg.setAttribute('fill', D.states[e.state] || '#000');
      bars.push({fg, w: b[2]-12, util: e.util, period: e.craft_s * 60, phase: Math.random()});
    }
  }
  for (const L of S.lanes || []) {
    if (!(L.dir in VEC)) continue;
    const v = VEC[L.dir], left = [v[1], -v[0]];
    const cx = L.tile[0] + 0.5, cy = L.tile[1] + 0.5;
    if (S.lane_mode === 'diff' && L.diff != null) {
      const off = -0.25 * L.side, sx = cx + left[0]*off, sy = cy + left[1]*off;
      const w = v[0] ? 1 : 0.5, h = v[0] ? 0.5 : 1, [c, op] = diffColour(L.diff);
      const r = document.createElementNS(NS, 'rect');
      r.setAttribute('x', px(sx - w/2)); r.setAttribute('y', py(sy - h/2));
      r.setAttribute('width', w * D.tile); r.setAttribute('height', h * D.tile);
      r.setAttribute('fill', c); r.setAttribute('fill-opacity', op); r.setAttribute('pointer-events', 'none');
      strips.appendChild(r);
    }
    if (!(L.fill > 0)) continue;
    const spacing = 1 / (Math.min(1, L.fill) * D.per_tile);
    const n = Math.ceil(1 / spacing) + 1, pool = [];
    for (let k = 0; k < n; k++) {
      const c = document.createElementNS(NS, 'circle');
      c.setAttribute('r', 3); c.setAttribute('fill', colour(L.item)); c.setAttribute('pointer-events', 'none');
      dots.appendChild(c); pool.push(c);
    }
    lanes.push({cx, cy, v, left, side: L.side, spacing, speed: L.speed, pool});
  }
  const lg = document.getElementById('items'); lg.innerHTML = '';
  for (const it of new Set((S.lanes || []).map(l => l.item))) {
    lg.innerHTML += `<span style="color:${colour(it)}">●</span> ${esc(it)} &nbsp; `;
  }
  document.getElementById('difflegend').style.display = S.lane_mode === 'diff' ? 'block' : 'none';
}

function draw(){
  for (const L of lanes) {
    const along = L.cx * L.v[0] + L.cy * L.v[1];
    const shift = ((L.speed * t) % L.spacing + L.spacing) % L.spacing;
    let k = Math.ceil((along - 0.5 - shift) / L.spacing), j = 0;
    for (; j < L.pool.length; j++, k++) {
      const a = k * L.spacing + shift, c = L.pool[j];
      if (a >= along + 0.5) { c.setAttribute('visibility', 'hidden'); continue; }
      const d = a - along, off = -0.25 * L.side;
      c.setAttribute('visibility', 'visible');
      c.setAttribute('cx', px(L.cx + L.v[0]*d + L.left[0]*off));
      c.setAttribute('cy', py(L.cy + L.v[1]*d + L.left[1]*off));
    }
  }
  for (const B of bars) {
    const f = ((t * B.util / B.period) + B.phase) % 1;
    B.fg.setAttribute('width', B.w * f);
  }
}

function frame(ts){
  if (last != null && !paused) t += (ts - last) / 1000 * D.tps * speed;
  last = ts; draw(); requestAnimationFrame(frame);
}

// a small gauge for one entity: range, range +- tolerance, measured
function mini(e){
  const lo = e.range[0], hi = e.range[1], m = e.measured, tol = e.tol || 0;
  const a = Math.min(lo - tol, m) , b = Math.max(hi + tol, m);
  const pad = Math.max((b - a) * 0.15, 0.02), A = Math.max(0, a - pad), B = b + pad;
  const W = 220, X = v => 6 + (v - A) / (B - A) * (W - 12);
  const col = D.states[e.state] || '#444';
  return `<svg width="${W}" height="26" style="display:block;margin-top:4px">` +
    `<line x1="6" y1="13" x2="${W-6}" y2="13" stroke="#999"/>` +
    `<rect x="${X(lo - tol)}" y="8" width="${Math.max(1, X(hi + tol) - X(lo - tol))}" height="10" fill="${D.states.inside}" fill-opacity="0.25"/>` +
    `<rect x="${X(lo)}" y="8" width="${Math.max(2, X(hi) - X(lo))}" height="10" fill="#2e86de" fill-opacity="0.6"/>` +
    `<circle cx="${X(m)}" cy="13" r="5" fill="${col}" stroke="#000"/>` +
    `<text x="6" y="25" font-size="9" fill="#666">${A.toFixed(2)}</text>` +
    `<text x="${W-6}" y="25" font-size="9" fill="#666" text-anchor="end">${B.toFixed(2)}</text></svg>`;
}

function rel(e){
  const lo = e.range[0], hi = e.range[1], m = e.measured, u = e.unit || '/s';
  const dev = m < lo ? (m - lo) / Math.max(lo, 1e-9) : m > hi ? (m - hi) / Math.max(hi, 1e-9) : 0;
  const tolp = e.tol != null ? `; tolerance ±${e.tol.toFixed(3)}` : '';
  const r = Math.abs(hi - lo) < 5e-4 ? hi.toFixed(3) : `${lo.toFixed(3)}–${hi.toFixed(3)}`;
  return `model ${r} ${u}, measured ${m.toFixed(3)} ${u}` +
    (dev ? ` (${dev > 0 ? '+' : ''}${(dev*100).toFixed(1)}% off the range)` : ' (inside)') + tolp;
}

const tip = document.getElementById('tip');
svg.addEventListener('mousemove', ev => {
  const g = ev.target.closest('g[data-i]');
  if (!g) { tip.style.display = 'none'; return; }
  const i = g.dataset.i, e = (D.scenarios[sc].entities || {})[i];
  let h = '';
  if (e && e.range && e.measured != null) h += `<b>${esc(rel(e))}</b>` + mini(e);
  const txt = (e && e.text) || (e && (D.texts || {})[i]);
  h += esc(titles[i] || '') + (txt ? '\n\n' + esc(txt) : '');
  if (i in unsure && document.getElementById('unsure-on').checked)
    h += `\n\n<span style="color:${D.hatch}">model unsure here: ${esc(unsure[i])}</span>`;
  tip.innerHTML = h;
  tip.style.display = 'block';
  tip.style.left = (ev.pageX + 14) + 'px'; tip.style.top = (ev.pageY + 14) + 'px';
});
svg.addEventListener('mouseleave', () => tip.style.display = 'none');

const sel = document.getElementById('sc');
D.scenarios.forEach((s, k) => { const o = document.createElement('option'); o.value = k; o.textContent = s.name; sel.appendChild(o); });
sel.onchange = () => { sc = +sel.value; build(); };
document.getElementById('sp').onchange = ev => speed = +ev.target.value;
document.getElementById('pause').onclick = ev => { paused = !paused; ev.target.textContent = paused ? 'play' : 'pause'; };
document.getElementById('unsure-on').onchange = ev => {
  const u = document.getElementById('unsure'); if (u) u.style.display = ev.target.checked ? '' : 'none';
};
document.getElementById('zoom').oninput = ev => {
  svg.style.width = (svg.viewBox.baseVal.width * ev.target.value) + 'px';
  svg.style.height = (svg.viewBox.baseVal.height * ev.target.value) + 'px';
};
build(); requestAnimationFrame(frame);
"""


def to_view_html(pic: Picture, gd: GameData, data: Mapping[str, Any], name: str = "") -> str:
    sc = build(pic, gd)
    unsure = {str(k): v for k, v in (data.get("unsure") or {}).items()}
    payload = {
        "origin": [sc.origin.x, sc.origin.y],
        "margin": MARGIN,
        "tile": TILE,
        "tps": gd.constant("ticks_per_second"),
        "per_tile": data.get(
            "per_tile", gd.constant("belt_items_per_tile") / gd.constant("belt_lanes")
        ),
        "boxes": {str(i): b for i, b in sc.boxes.items()},
        "states": STATE_COLOURS,
        "hatch": HATCH_COLOUR,
        "items": data.get("items", {}),
        "unsure": unsure,
        "texts": {str(k): v for k, v in (data.get("texts") or {}).items()},
        "scenarios": data.get("scenarios", []) or [{"name": "layout only"}],
    }
    title = data.get("title") or name or "layout"
    states = " ".join(f'<span style="color:{c}">■</span> {k}' for k, c in STATE_COLOURS.items())
    esc = html.escape
    fig = to_svg(pic, gd)
    if unsure:
        hatch = prims_svg(unsure_prims(sc, unsure))
        fig = fig.replace("</svg>", f"<g id='unsure' pointer-events='none'>{hatch}</g></svg>")
    gauge = ""
    if data.get("gauge"):
        gh, gp = gauge_prims(data["gauge"])
        gauge = (
            f"<div id='gauge'><svg xmlns='http://www.w3.org/2000/svg' width='{GAUGE_WIDTH}' "
            f"height='{gh:g}' viewBox='0 0 {GAUGE_WIDTH} {gh:g}' font-family='sans-serif'>"
            f"{prims_svg(gp)}</svg></div>"
        )
    unsure_box = (
        f"<label style='color:{HATCH_COLOUR}'><input id='unsure-on' type='checkbox' checked> "
        f"hatched = model unsure ({len(unsure)})</label>"
        if unsure
        else "<input id='unsure-on' type='checkbox' checked hidden>"
    )
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>{esc(title)}</title><style>"
        "body{font-family:sans-serif;margin:12px;color:#222}"
        "h1{font-size:17px;margin:0 0 4px}.cap{font-size:12px;color:#555;margin:2px 0}"
        "#bar{position:sticky;top:0;background:#fff;padding:6px 0;font-size:13px;z-index:2;"
        "border-bottom:1px solid #eee}#bar select,#bar button{margin-right:10px}"
        "#summary{font-weight:bold;margin:6px 0}#notes,#tally{white-space:pre-wrap;font-size:12px;color:#444}"
        "#tally{color:#222}#fig{overflow:auto;border:1px solid #ddd}"
        "#tip{position:absolute;display:none;background:#fffff0;border:1px solid #999;"
        "padding:6px 8px;font:12px/1.35 monospace;white-space:pre;pointer-events:none;"
        "z-index:3;box-shadow:2px 2px 6px #0003}"
        ".legend{font-size:12px;color:#444;margin:4px 0}"
        "</style></head><body>"
        f"<h1>{esc(title)}</h1><p class='cap'>{esc(caption_of(pic, gd))}</p>"
        f"{gauge}"
        "<div id='bar'>scenario <select id='sc'></select>"
        "speed <select id='sp'><option>0.1</option><option>0.25</option>"
        "<option>0.5</option><option selected>1</option><option>2</option></select>"
        "<button id='pause'>pause</button>"
        f"{unsure_box} "
        "zoom <input id='zoom' type='range' min='0.5' max='3' step='0.1' value='1'>"
        "<div id='summary'></div><div id='tally'></div><div id='notes'></div></div>"
        f"<div id='fig'>{fig}</div>"
        f"<p class='legend'>items: <span id='items'></span></p>"
        "<p class='legend' id='difflegend' style='display:none'>lane strips: "
        "<span style='color:#d62728'>■</span> the game moves less than the model's range "
        "<span style='color:#1f6fd1'>■</span> more <span style='color:#bbbbbb'>■</span> "
        "inside the range; darker = further off; no strip = no flow reading (a full lane's "
        "occupancy is a queue, not a flow)</p>"
        f"<p class='legend'>frame: {states}; bar = one craft at the data's rate</p>"
        f"<p class='legend'>{esc(LEGEND)}</p><div id='tip'></div>"
        f"<script>const DATA = {json.dumps(payload)};\n{_JS}</script>"
        "</body></html>"
    )
