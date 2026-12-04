# SPDX-License-Identifier: LGPL-2.1-or-later
"""More Onshape-style drafting tools:

* ordinate, baseline and chain dimensions from one zero point
* centerlines between two edges, chamfer callouts
* surface texture (ISO 1302 / ISO 21920) and weld (ISO 2553) symbols
* balloons and a parts list (bill of materials) for assemblies

Ordinate dimensions, surface and weld symbols are DrawingKit annotations
(see annot.py): they stay attached to their view and redraw when it moves.
Baseline/chain dimensions, centerlines and balloons are TechDraw's own
objects, so they behave like any other TechDraw item.
"""

import math
import re

import FreeCAD as App

from . import annot
from . import core
from . import fonts
from . import smartdim

GAP = 1.5          # gap between a feature and its extension line (mm on paper)
ROW = 8.0          # first dimension row from the view's edge
STEP = 7.0         # spacing of stacked rows


# ---------------------------------------------------------------------------
# Picks -> points
# ---------------------------------------------------------------------------
def ent_point(ent, near=None):
    """A point for a picked thing: the point itself, a circle's centre, or
    the end of a line nearer ``near`` (local)."""
    if ent.kind in ("vertex", "centre", "circle", "arc"):
        return ent.point
    a, b = ent.pts
    if near is None:
        return a
    return a if math.hypot(a[0] - near[0], a[1] - near[1]) <= \
        math.hypot(b[0] - near[0], b[1] - near[1]) else b


def _vertex_name(view, ent, near=None):
    if ent.kind == "vertex":
        return "Vertex%d" % ent.index
    return smartdim.vertex_at(view, ent_point(ent, near))


def _row_obstacles(page, view, exclude=()):
    """Texts, symbols and other views a new row of dimensions must miss."""
    from . import clearance
    obs = clearance.obstacles(page, exclude=exclude, views=False)
    for v in core.part_views(page):
        if not core.same(v, view):
            try:
                obs.append(core.view_box(v))
            except Exception:
                pass
    return obs


def _band_free(band, obs, gap=1.0):
    return not any(band[0] < o[2] + gap and o[0] - gap < band[2] and
                   band[1] < o[3] + gap and o[1] - gap < band[3] for o in obs)


def view_callouts(page, view):
    """The leader (diameter / radius) dimensions on a view: hole callouts."""
    out = []
    for d in page.Views:
        try:
            if d.isDerivedFrom("TechDraw::DrawViewDimension") and d.References2D and \
                    core.same(d.References2D[0][0], view) and d.Type in ("Diameter", "Radius"):
                out.append(d)
        except Exception:
            continue
    return out


def push_callouts_out(page, view, axis, lo, hi, outer, gap=2.0):
    """Dimensions go next to the view, callouts outside them: move each
    callout text of ``view`` that sits between the view and ``outer`` (the
    far side of a row of dimensions: above the view for axis 'x', right of
    it for 'y'), within ``lo``-``hi`` along the edge, out past ``outer``
    and clear of other texts. Returns the callouts moved."""
    from . import clearance
    x0, y0, x1, y1 = core.view_box(view)
    edge = y1 if axis == "x" else x1
    moved = []
    calls = view_callouts(page, view)
    for d in sorted(calls, key=lambda d: float(d.X) if axis == "x" else float(d.Y)):
        b = clearance.dimension_label_box(d)
        if b is None:
            continue
        a0, a1 = (b[0], b[2]) if axis == "x" else (b[1], b[3])
        c0, c1 = (b[1], b[3]) if axis == "x" else (b[0], b[2])
        if a1 < lo or a0 > hi or c1 < edge or c0 > outer + gap:
            continue
        shift = outer + gap - c0
        obs = [o for o in clearance.obstacles(page, exclude=[d], views=True)]
        for _ in range(12):
            nb = (b[0], b[1] + shift, b[2], b[3] + shift) if axis == "x" else \
                (b[0] + shift, b[1], b[2] + shift, b[3])
            if not clearance._hits(nb, obs, gap=1.0):
                break
            shift += STEP
        if axis == "x":
            d.Y = float(d.Y) + shift
        else:
            d.X = float(d.X) + shift
        moved.append(d)
    return moved


def free_row(page, view, axis, lo, hi, depth, start=0, exclude=(), most=12):
    """First row number (from ``start``) whose strip beside the view is
    clear: rows run above the view for axis 'x', right of it for 'y'.
    ``lo``-``hi`` is the strip's page extent along the view edge and
    ``depth`` how far it reaches out from the row line."""
    x0, y0, x1, y1 = core.view_box(view)
    obs = _row_obstacles(page, view, exclude)
    for k in range(start, start + most):
        at = (y1 if axis == "x" else x1) + ROW + k * STEP
        band = (lo, at - 1.0, hi, at + depth) if axis == "x" else (at - 1.0, lo, at + depth, hi)
        if _band_free(band, obs):
            return k
    return start


# ---------------------------------------------------------------------------
# Baseline and chain dimensions (TechDraw dimensions)
# ---------------------------------------------------------------------------
def add_baseline(page, view, origin, features, axis="x", chain=False):
    """Horizontal (axis 'x') or vertical ('y') dimensions from ``origin`` to
    each feature (baseline, stacked rows) or between neighbours (chain, one
    row). Picks are smartdim.Ent. Returns the dimensions."""
    i = 0 if axis == "x" else 1
    o = ent_point(origin)
    pts = sorted(((ent_point(f, o), f) for f in features), key=lambda t: abs(t[0][i] - o[i]))
    pts = [(p, f) for p, f in pts if abs(p[i] - o[i]) > 1e-6]
    if not pts:
        raise ValueError("Pick features away from the zero point")
    doc = page.Document
    x0, y0, x1, y1 = core.view_box(view)
    cx, cy = core.view_center(view)
    s = core.view_scale(view)
    side = 1 if pts[-1][0][i] >= o[i] else -1
    names = [_vertex_name(view, origin)] + [_vertex_name(view, f, o) for _, f in pts]
    coords = [o] + [p for p, _ in pts]
    dims = []
    # rows start where they miss callouts, ordinates and other views
    span = sorted(c[i] * s + (cx if axis == "x" else cy) for c in coords)
    callouts = view_callouts(page, view)   # these move out of the way instead
    k0 = free_row(page, view, axis, span[0] - 3.0, span[-1] + 3.0, 5.0, exclude=callouts)
    last = k0 + (0 if chain else len(coords) - 2)
    outer = (y1 if axis == "x" else x1) + ROW + last * STEP + 5.0
    push_callouts_out(page, view, axis, span[0] - 3.0, span[-1] + 3.0, outer)
    for n in range(1, len(coords)):
        a = 0 if not chain else n - 1
        dim = doc.addObject("TechDraw::DrawViewDimension", "Dimension")
        dim.Type = "DistanceX" if axis == "x" else "DistanceY"
        dim.MeasureType = "Projected"
        dim.References2D = [(view, [names[a], names[n]])]
        page.addView(dim)
        fonts.style_dimension(dim)
        row = k0 + (0 if chain else n - 1)
        mid = (coords[a][i] + coords[n][i]) / 2.0 * s
        if axis == "x":
            dim.X, dim.Y = mid, (y1 - cy) + ROW + row * STEP
        else:
            dim.X, dim.Y = (x1 - cx) + ROW + row * STEP, mid
        from . import standards
        standards.style_dimension(dim)
        dims.append(dim)
    return dims


# ---------------------------------------------------------------------------
# Ordinate dimensions (one annotation per set)
# ---------------------------------------------------------------------------
def add_ordinate(page, view, origin, features, axis="x"):
    """Ordinate dimensions: '0' at the zero point and each feature's distance
    from it, on extension lines that end in one row beside the view."""
    if not features:
        raise ValueError("Pick at least one feature")
    # lines: use the end nearer the row (top for X ordinates, right for Y)
    far = (0.0, 1e9) if axis == "x" else (1e9, 0.0)
    o = ent_point(origin, far)
    pts = [list(ent_point(f, far)) for f in features]
    radii = [f.radius if f.kind in ("circle", "arc") else 0.0 for f in features]
    x0, y0, x1, y1 = core.view_box(view)
    ox, oy = annot.view_point(view, o)
    # row position, kept as the annotation's offset (drag it to move the row)
    s = core.view_scale(view)
    alongs = [annot.view_point(view, q)[0 if axis == "x" else 1] for q in pts + [list(o)]]
    callouts = view_callouts(page, view)   # these move out of the way instead
    k = free_row(page, view, axis, min(alongs) - 3.0, max(alongs) + 3.0, 12.0, exclude=callouts)
    off = (0.0, (y1 - oy) + ROW + k * STEP) if axis == "x" else ((x1 - ox) + ROW + k * STEP, 0.0)
    outer = (y1 if axis == "x" else x1) + ROW + k * STEP + 12.0
    push_callouts_out(page, view, axis, min(alongs) - 3.0, max(alongs) + 3.0, outer)
    p = {"axis": axis, "pts": pts, "radii": radii, "tsize": annot.default_size()}
    return annot._new(page, "ordinate", "Ordinate %s" % axis.upper(), p, "view", view, o, off)


def _fmt(v):
    s = "%.2f" % v
    return s.rstrip("0").rstrip(".") if "." in s else s


def draw_ordinate(sk, view, origin_page, box, p):
    """Extension lines from each point to the row, values at their ends;
    texts that would collide are spread out with a short jog."""
    axis = p.get("axis", "x")
    i = 0 if axis == "x" else 1
    s = core.view_scale(view)
    pts = p.get("pts") or []
    size = 3.5 * sk.k
    ox, oy = origin_page
    radii = p.get("radii") or [0.0] * len(pts)
    items = [(0.0, (ox, oy), 0.0)]
    for q, r in zip(pts, radii):
        qp = annot.view_point(view, q)
        items.append(((qp[i] - origin_page[i]) / s, qp, r * s))
    # one value per distance: features in line share an extension line
    # (from the one nearest the row)
    j = 1 - i
    merged = {}
    for t in items:
        key = round(t[0], 3)
        if key not in merged or t[1][j] + t[2] > merged[key][1][j] + merged[key][2]:
            merged[key] = t
    items = sorted(merged.values(), key=lambda t: t[1][i])
    # spread value positions so neighbours are at least 1.4 text heights apart
    want = [t[1][i] for t in items]
    pos = list(want)
    for n in range(1, len(pos)):
        pos[n] = max(pos[n], pos[n - 1] + size * 1.4)
    shift = (sum(want) - sum(pos)) / len(pos) if pos else 0.0
    pos = [v + shift for v in pos]
    for n in range(1, len(pos)):
        pos[n] = max(pos[n], pos[n - 1] + size * 1.4)
    for (val, (px, py), rad), at in zip(items, pos):
        txt = _fmt(abs(val))
        if axis == "x":
            row = box[1]
            jog = row - 2.5 * sk.k
            start = (px, py + rad + GAP)     # just off a hole's edge, not through it
            if abs(at - px) > 1e-6:
                sk.line(start, (px, jog - 2.0 * sk.k), 0.25)
                sk.line((px, jog - 2.0 * sk.k), (at, jog), 0.25)
                sk.line((at, jog), (at, row), 0.25)
            else:
                sk.line(start, (px, row), 0.25)
            sk.text(at, row + 0.8 * sk.k, txt, anchor="start", rot=90)
        else:
            col = box[0]
            jog = col - 2.5 * sk.k
            start = (px + rad + GAP, py)
            if abs(at - py) > 1e-6:
                sk.line(start, (jog - 2.0 * sk.k, py), 0.25)
                sk.line((jog - 2.0 * sk.k, py), (jog, at), 0.25)
                sk.line((jog, at), (col, at), 0.25)
            else:
                sk.line(start, (col, py), 0.25)
            sk.text(col + 0.8 * sk.k, at, txt, anchor="start")
    # zero point mark: small circle
    sk.circle((ox, oy), 0.8 * sk.k, 0.25)
    return [t[0] for t in items]


# ---------------------------------------------------------------------------
# Centerlines and chamfers
# ---------------------------------------------------------------------------
def add_centerline(view, a, b):
    """Centerline between two lines (mode 1) or two points (mode 2), TechDraw's
    own cosmetic centerline. Returns its tag."""
    if a.kind == "line" and b.kind == "line":
        names, mode = ["Edge%d" % a.index, "Edge%d" % b.index], 1
    else:
        names, mode = [_vertex_name(view, a), _vertex_name(view, b)], 2
    tag = view.makeCenterLine(names, mode)
    from . import props
    col = props.colour("centre_colour")
    if tag and col != props.BLACK:
        try:
            cl = view.getCenterLine(tag)
            fmt = dict(cl.Format)
            fmt["color"] = props.rgb(col) + (0.0,)
            cl.Format = fmt
            view.replaceCenterLine(cl)
        except Exception:
            pass          # TechDraw's own colour then
    view.recompute()
    return tag


def chamfer_text(ent, style="iso"):
    """'1 x 45°' (or 'C1' for ISO 13715 short form) from a slanted line."""
    (ax, ay), (bx, by) = ent.pts
    dx, dy = abs(bx - ax), abs(by - ay)
    if dx < 1e-6 or dy < 1e-6:
        raise ValueError("Pick the slanted chamfer edge")
    ang = math.degrees(math.atan2(dy, dx))
    from . import textlayer
    if textlayer.values_unit() == "in":
        # lengths shown in inches: three places, as an inch drawing reads
        # (ASME: no zero before the point, '.030')
        from . import dims
        nz = dims.drop_leading_zero if dims.no_leading_zero() else (lambda s: s)
        size = lambda v: nz("%.3f" % (v / 25.4))
    else:
        size = _fmt
    leg = min(dx, dy)
    if abs(ang - 45.0) < 0.5:
        return ("C%s" % size(leg)) if style == "c" else "%s x 45°" % size(leg)
    # leg along the longer side and its angle
    return "%s x %s°" % (size(max(dx, dy)), _fmt(min(ang, 90 - ang)))


# ---------------------------------------------------------------------------
# Surface texture symbol (ISO 1302 / ISO 21920-1)
# ---------------------------------------------------------------------------
SURF_PROCESS = [("any", "√ Any process"), ("remove", "▽ Material removal required"),
                ("noremove", "⊙ Material removal not allowed")]
LAYS = ["", "=", "⊥", "X", "M", "C", "R", "P"]


def add_surface(page, x, y, params, box=None):
    """Surface symbol on the edge at page point (x, y)."""
    kind, view, local, vbox = annot.attach_point(page, x, y)
    sdir = (0.0, 1.0)
    if kind == "view":
        hit = annot.nearest_edge(view, local, max_dist=4.0 / core.view_scale(view))
        if hit is not None:
            local, (nx, ny) = hit
            x, y = annot.view_point(view, local)
            cx, cy = core.view_center(view)
            if nx * (x - cx) + ny * (y - cy) < 0:
                nx, ny = -nx, -ny
            sdir = (nx, ny)
    p = dict(params)
    p["dir"] = [sdir[0], sdir[1]]
    if box is None:
        # sitting right on a top surface; otherwise on a leader out from it
        on_top = sdir[1] > 0.9
        off = (0.0, 0.0) if on_top else (sdir[0] * 12.0 + 4.0, sdir[1] * 12.0 + 6.0)
        avoid = "on-surface" if on_top else "default"
    else:
        off = (box[0] - x, box[1] - y)
        avoid = "explicit"
    return annot._new(page, "surface", "Surface %s" % p.get("ra", ""), p, kind, view,
                      local if kind == "view" else (x, y), off, avoid=avoid)


def draw_surface(sk, anchor, box, p, values):
    """Upright √ symbol with its point at ``box``; a leader with an arrow to
    the surface when the symbol isn't sitting on it."""
    k = sk.k
    h1 = 5.0 * k                       # ISO 1302: H1 = 1.4 h, H2 = 2 H1 (h = 3.5)
    h2 = 2.0 * h1
    t = math.tan(math.radians(30))
    bx, by = box
    left = (bx - h1 * t, by + h1)
    right = (bx + h2 * t, by + h2)
    sk.line(left, (bx, by))
    sk.line((bx, by), right)
    proc = p.get("process", "any")
    if proc == "remove":
        sk.line(left, (bx + h1 * t, by + h1))
    elif proc == "noremove":
        r = h1 * t * 0.75
        sk.circle((bx, by + h1 * 0.55), r)
    ra = values.get("ra", p.get("ra", ""))
    method = values.get("method", p.get("method", ""))
    w = max(len(ra), len(method), 3) * 2.2 * k + 2.0 * k
    sk.body = (left[0], by, right[0] + w, right[1] + (4.5 * k if method else 1.0 * k))
    if ra or method or p.get("all_around"):
        sk.line(right, (right[0] + w, right[1]))
    if p.get("all_around"):
        sk.circle(right, 0.9 * k)
    if method:
        sk.text(right[0] + 1.0 * k, right[1] + 2.4 * k, method, anchor="start", editable="method")
    if ra:
        sk.text(right[0] + 1.0 * k, right[1] - 2.4 * k, ra, anchor="start", editable="ra")
    lay = p.get("lay", "")
    if lay:
        sk.text(bx + h2 * t * 0.75 + 1.5 * k, by + 1.2 * k, lay, anchor="start", size=3.0)
    ax, ay = anchor
    if math.hypot(bx - ax, by - ay) > 0.5:
        sk.line((bx, by), anchor)
        annot.draw_arrow(sk, anchor, (bx, by))


# ---------------------------------------------------------------------------
# Weld symbol (ISO 2553, system A: with the dashed identification line)
# ---------------------------------------------------------------------------
WELDS = [("fillet", "◺ Fillet"), ("v", "V  V-butt"), ("square", "‖ Square butt"),
         ("bevel", "⊾ Bevel butt"), ("plug", "⊓ Plug / slot"), ("spot", "○ Spot"),
         ("edge", "∥ Edge / flare")]


def _dashed_default():
    try:
        from . import standards
        return bool(standards.weld_dashed_line())
    except Exception:
        return True


def add_weld(page, x, y, params, box=None):
    kind, view, local, vbox = annot.attach_point(page, x, y)
    if kind == "view":
        hit = annot.nearest_edge(view, local, max_dist=4.0 / core.view_scale(view))
        if hit is not None:
            local = hit[0]
            x, y = annot.view_point(view, local)
    off = (15.0, 12.0) if box is None else (box[0] - x, box[1] - y)
    p = dict(params)
    if "iso_line" not in p:
        # ISO 2553's dashed identification line; none under AWS A2.4 (ASME)
        from . import standards
        p["iso_line"] = bool(standards.weld_dashed_line())
    return annot._new(page, "weld", "Weld %s %s" % (p.get("type", ""), p.get("size", "")), p,
                      kind, view, local if kind == "view" else (x, y), off,
                      avoid="default" if box is None else "explicit")


# half the width of each weld symbol (k = 1), drawn about as tall as the text
_GLYPH_HALF = {"fillet": 1.75, "v": 2.1, "square": 1.2, "bevel": 1.9, "plug": 2.3, "spot": 1.9,
               "edge": 1.2}


def _weld_glyph(sk, kind, cx, base, up, k):
    """Weld symbol standing on the reference line at x = cx; ``up`` = +1 for
    the other side (above), -1 for the arrow side (below)."""
    k = k * 7.0 / 6.0          # 3.5 tall: as tall as the size text beside it
    h = 3.0 * k * up
    if kind == "fillet":
        sk.poly([(cx - 1.5 * k, base), (cx - 1.5 * k, base + h), (cx + 1.5 * k, base)])
    elif kind == "v":
        sk.line((cx - 1.8 * k, base + h), (cx, base))
        sk.line((cx, base), (cx + 1.8 * k, base + h))
    elif kind == "square":
        sk.line((cx - 1.0 * k, base), (cx - 1.0 * k, base + h))
        sk.line((cx + 1.0 * k, base), (cx + 1.0 * k, base + h))
    elif kind == "bevel":
        sk.line((cx - 1.2 * k, base), (cx - 1.2 * k, base + h))
        sk.line((cx - 1.2 * k, base), (cx + 1.6 * k, base + h))
    elif kind == "plug":
        sk.poly([(cx - 2 * k, base), (cx - 2 * k, base + h), (cx + 2 * k, base + h), (cx + 2 * k, base)])
    elif kind == "spot":
        sk.circle((cx, base), 1.6 * k)
    else:   # edge
        sk.line((cx - 0.8 * k, base), (cx - 0.8 * k, base + h))
        sk.line((cx + 0.8 * k, base), (cx + 0.8 * k, base + h))
        sk.line((cx - 0.8 * k, base + h), (cx + 0.8 * k, base + h))


def _weld_text_w(sk, txt):
    """Width of a weld symbol's size or length text (default text size)."""
    if not txt:
        return 0.0
    from . import fonts
    try:
        f = fonts.width_factor(sk.font)
    except Exception:
        f = 0.6
    return len(txt) * annot.gdt.FONT * sk.k * f


def draw_weld(sk, anchor, box, p, values):
    """Arrow line from the joint to the reference line; symbol, size and
    length on the arrow side (below) or other side (above); ISO dashed
    identification line; all-around circle and field-weld flag."""
    k = sk.k
    ax, ay = anchor
    bx, by = box
    kind = p.get("type", "fillet")
    size = values.get("size", p.get("size", ""))
    length = values.get("length", p.get("length", ""))
    # room for the size left of the symbol and the length right of it
    half = _GLYPH_HALF.get(kind, 2.0) * k
    left_room = half + 1.6 * k + _weld_text_w(sk, size) + 1.5 * k
    right_room = half + 1.6 * k + _weld_text_w(sk, length) + 1.5 * k
    L = max(22.0 * k, left_room + right_room)
    right = ax <= bx                   # reference line runs away from the joint
    x_end = bx + L if right else bx - L
    sk.body = (min(bx, x_end), by - 5.0 * k, max(bx, x_end), by + 6.0 * k)
    sk.line((bx, by), (x_end, by))
    sk.line((bx, by), anchor)
    annot.draw_arrow(sk, anchor, (bx, by))
    side = p.get("side", "arrow")
    cx = bx + (L * 0.45 if right else -L * 0.45)
    x_lo = min(bx, x_end)
    cx = min(max(cx, x_lo + left_room), x_lo + L - right_room)
    if p.get("iso_line", _dashed_default()) and side != "both":
        # dashed line on the side the symbol is NOT on (ISO 2553 system A)
        dy = 1.6 * k if side == "arrow" else -1.6 * k
        sk.line((bx + (2 * k if right else -2 * k), by + dy), (x_end, by + dy), 0.25, dash=True)
    ups = {"arrow": [-1], "other": [1], "both": [-1, 1]}[side]
    for u in ups:
        _weld_glyph(sk, kind, cx, by, u, k)
        ty = by + u * 2.0 * k
        if size:
            # left of the symbol, clear of it (ISO 2553 / AWS A2.4)
            sk.text(cx - half - 1.6 * k, ty, size, anchor="end",
                    editable="size" if u == ups[0] else None)
        if length:
            sk.text(cx + half + 1.6 * k, ty, length, anchor="start",
                    editable="length" if u == ups[0] else None)
    if p.get("all_around"):
        sk.circle((bx, by), 1.3 * k)
    if p.get("field"):
        sk.line((bx, by), (bx, by + 5.0 * k))
        sk.poly([(bx, by + 5.0 * k), (bx + (3 if right else -3) * k, by + 4.0 * k), (bx, by + 3.0 * k)],
                fill=True)
    process = values.get("process", p.get("process", ""))
    if process:
        tx = x_end + (1.0 if right else -1.0) * k
        sk.line((x_end, by), (tx + (2 if right else -2) * k, by + 2 * k))
        sk.line((x_end, by), (tx + (2 if right else -2) * k, by - 2 * k))
        sk.text(tx + (3 if right else -3) * k, by, process, anchor="start" if right else "middle",
                editable="process")


# ---------------------------------------------------------------------------
# Parts list and balloons
# ---------------------------------------------------------------------------
def is_subassembly(o):
    """An App::Part (or a link to one) with a part number of its own: a
    sub-assembly, one item of the parts list (ASME Y14.34)."""
    src = o.getLinkedObject(True) if hasattr(o, "getLinkedObject") else o
    return src is not None and src.isDerivedFrom("App::Part") and \
        bool(_part_number_prop(src) or _part_number_prop(o))


def _leaf_parts(objs, out=None, nested=False, subassemblies=True):
    """Solid parts under the given objects (assemblies, App::Part, links).
    A sub-assembly below the top (an App::Part with a part number) is one
    part, unless ``subassemblies`` is False (every part flattened)."""
    out = [] if out is None else out
    from .explode import EXPLODED_OF
    for o in objs:
        if getattr(o, EXPLODED_OF, None) is not None:
            out.append(o)        # a part of an exploded view: one item, as the part it stands for
            continue
        group = getattr(o, "Group", None)
        if nested and subassemblies and is_subassembly(o):
            shp = core.shape_of(o)
            if shp is not None and shp.Solids:
                out.append(o)
                continue
        if o.isDerivedFrom("App::Part") or (group and not hasattr(o, "Tip")
                                             and o.TypeId not in ("PartDesign::Body",)):
            # every child counts, shown or not (a file opened without the GUI
            # reports them all hidden) - except shapes another one is built
            # from, like the inputs of a boolean cut
            _leaf_parts([g for g in (group or []) if not _consumed(g)], out, True, subassemblies)
            continue
        shp = core.shape_of(o)
        if shp is None or not shp.Solids:
            continue
        out.append(o)
    return out


def _consumed(o):
    for parent in getattr(o, "InList", []):
        if parent.isDerivedFrom("Part::Feature") and not parent.isDerivedFrom("PartDesign::Body"):
            return True
    return False


def _base_name(label):
    """A part's name without the number copies get: 'Pin001' (FreeCAD's
    own), 'Bolt_2', 'Bolt 2'. Names that end in a number of their own
    ('PRT-1001', 'SHCS 10-32 X 3-8', 'M6') are left alone."""
    return re.sub(r"(?<=[A-Za-z])(\d{3}|[ _]\d{1,3})$", "", label) or label


def _signature(o):
    """What makes two parts the same item: the linked source, else a part
    number property, else the name (any trailing number dropped: FreeCAD
    renames a copy 'Pin001', or 'X 3-8' to 'X 3-001') and the shape."""
    from .explode import EXPLODED_OF
    if getattr(o, EXPLODED_OF, None) is not None:
        return _signature(getattr(o, EXPLODED_OF))   # a part of an exploded view
    s = core.shape_of(o)
    bb = s.BoundBox
    dims = sorted([round(bb.XLength, 3), round(bb.YLength, 3), round(bb.ZLength, 3)])
    src = o.getLinkedObject(True) if hasattr(o, "getLinkedObject") else o
    if src is not o:
        key = src.Name
    else:
        pn = _part_number_prop(o)
        key = ("#" + pn) if pn else (re.sub(r"[\s_-]*\d+$", "", o.Label) or o.Label)
    return (key, round(s.Volume, 3), tuple(dims))


PART_NO_PROPS = ("PartNumber", "Part_Number", "PartNo", "Part_No", "Number")
DESCRIPTION_PROPS = ("Description", "PartDescription", "Part_Description")


def _part_number_prop(obj):
    for p in PART_NO_PROPS:
        v = getattr(obj, p, None)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def part_number(obj, name=None):
    """A part number property if the part has one, else its name."""
    return _part_number_prop(obj) or name or _base_name(obj.Label)


def part_description(obj):
    """A description property, else FreeCAD's description (Label2), else ''."""
    for p in DESCRIPTION_PROPS:
        v = getattr(obj, p, None)
        if isinstance(v, str) and v.strip():
            return v.strip()
    v = getattr(obj, "Label2", "") or ""
    return v.strip()


def bom_columns(asme=None):
    """(headers, widths, keys) of the parts list: ASME Y14.34 order
    ITEM | PART NO. | DESCRIPTION | MATERIAL | QTY, ISO 7573 order with the
    quantity second."""
    from . import standards
    asme = standards.is_asme() if asme is None else asme
    if asme:
        return (["ITEM", "PART NO.", "DESCRIPTION", "MATERIAL", "QTY"],
                [12.0, 32.0, 58.0, 38.0, 12.0], ["item", "part_no", "description", "material", "qty"])
    return (["ITEM", "QTY", "PART NO.", "DESCRIPTION", "MATERIAL"],
            [12.0, 12.0, 32.0, 58.0, 38.0], ["item", "qty", "part_no", "description", "material"])


def bom_items(objs, subassemblies=True):
    """[{'item', 'name', 'part_no', 'description', 'qty', 'material',
    'objects'}] - identical parts (same source or same name and shape)
    counted together. A sub-assembly with a part number is one item
    (``subassemblies`` False lists its parts instead)."""
    groups = {}
    order = []
    for o in _leaf_parts(objs, subassemblies=subassemblies):
        key = _signature(o)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(o)
    out = []
    for n, key in enumerate(order):
        objs_ = groups[key]
        from .explode import original
        first = original(objs_[0])       # an exploded view's part: the part it stands for
        src = first.getLinkedObject(True) if hasattr(first, "getLinkedObject") else first
        name = _base_name(src.Label)
        out.append({"item": n + 1, "name": name, "part_no": part_number(src, name),
                    "description": part_description(src), "qty": len(objs_),
                    "material": core.part_material(src) or "", "objects": objs_})
    return out


def add_parts_list(page, view, place=None, asme=None):
    """Parts list table above the title block (or above a hole table there)."""
    from . import tables
    items = bom_items(view.Source)
    if not items:
        raise ValueError("No solid parts found in this view")
    headers, widths, keys = bom_columns(asme)
    p = {"title": "PARTS LIST", "headers": headers, "widths": widths,
         "rows": [[str(i[k]) for k in keys] for i in items],
         "editable": True, "view": view.Name, "tsize": 3.5}
    W, Ht = tables.table_size(p)
    if place is None:
        frame, title = core.drawing_area(page.Template.Template, *core.page_size(page))
        top = (title or frame)[3]
        for v in page.Views:
            if getattr(v, annot.KIND, "") == "holetable":
                hw, hh = tables.table_size(annot._params(v))
                top = max(top, float(v.Y) + hh / 2.0)
        place = ((title or frame)[2] - W / 2.0, top + 3.0 + Ht / 2.0)
    return annot._new(page, "bom", "Parts list", p, "free", None, place, (0, 0)), items


def seen_shapes(view, items):
    """{object name: the part as the view shows it}: in a section, only
    what the section keeps (the half cut away hides nothing)."""
    keep = None
    try:
        if view.isDerivedFrom("TechDraw::DrawViewSection"):
            from . import hatching
            if hatching.supported(view) and not hatching.is_aligned(view):
                keep = hatching._kept(view)[0]
    except Exception:
        keep = None
    out = {}
    for it in items:
        for o in it["objects"]:
            s = core.shape_of(o)
            if s is None:
                continue
            if keep is not None:
                try:
                    k = s.common(keep)
                    s = k if not k.isNull() and k.Volume > 1e-12 else None
                except Exception:
                    pass
            if s is not None:
                out[o.Name] = s
    return out


def part_at(view, px, py, items=None, shapes=None, tol=None):
    """The part under a page point (nearest the viewer), or None. ``tol``
    (model mm) is how near the line of sight must pass; by default 1.5 mm
    on paper, for a click."""
    import Part
    shape = core.source_shape(view.Source)
    d, right, up = core.view_axes(view)
    p = core.page_to_model(view, px, py, shape)
    span = shape.BoundBox.DiagonalLength + 10.0
    ray = Part.LineSegment(p + d * span, p - d * span).toShape()
    tol = 1.5 / core.view_scale(view) if tol is None else tol
    items = items or bom_items(view.Source)
    shapes = shapes if shapes is not None else seen_shapes(view, items)
    best = None
    for it in items:
        for o in it["objects"]:
            s = shapes.get(o.Name)
            if s is None:
                continue
            try:
                dist, pairs, _ = s.distToShape(ray)
            except Exception:
                continue
            if dist > tol or not pairs:
                continue
            depth = max(App.Vector(a).dot(d) for a, _b in pairs)
            if best is None or depth > best[0] + 1e-6:
                best = (depth, it, o)
    return (best[1], best[2]) if best else (None, None)


def add_balloon(page, view, origin, place, text):
    """TechDraw balloon: arrow at page point ``origin``, bubble at ``place``."""
    doc = page.Document
    b = doc.addObject("TechDraw::DrawViewBalloon", "Balloon")
    b.SourceView = view
    page.addView(b)
    fonts.style_dimension(b)
    # balloon positions are in the view's own (unscaled) units from its centre
    cx, cy = core.view_center(view)
    s = core.view_scale(view)
    b.OriginX, b.OriginY = (origin[0] - cx) / s, (origin[1] - cy) / s
    b.X, b.Y = (place[0] - cx) / s, (place[1] - cy) / s
    b.Text = str(text)
    try:
        b.BubbleShape = "Circular"
        b.EndType = "Dot"          # ISO 128: a leader ending inside a part ends in a dot
    except Exception:
        pass
    return b


def _face_samples(face, n=3):
    """Points spread over a face (not only its middle, which for a ring or
    a washer is the hole)."""
    pts = []
    try:
        u0, u1, v0, v1 = face.ParameterRange
        for i in range(n):
            for j in range(n):
                u = u0 + (u1 - u0) * (i + 0.5) / n
                v = v0 + (v1 - v0) * (j + 0.5) / n
                p = face.valueAt(u, v)
                if face.isInside(p, 1e-6, True):
                    pts.append(p)
    except Exception:
        pass
    return pts


def visible_point(view, obj, item, items, shapes=None):
    """A page point on ``obj`` that is visible in the view (for auto
    balloons): on its cut face in a section, else anywhere it shows,
    however thin (a washer seen edge on)."""
    shape = core.source_shape(view.Source)
    shapes = shapes if shapes is not None else seen_shapes(view, items)
    oshape = shapes.get(obj.Name)
    if oshape is None:
        return None
    bb = oshape.BoundBox
    d = core.view_axes(view)[0]
    cands = []
    faces = list(oshape.Faces)
    # faces square to the line of sight first (they show as areas: a cut
    # face in a section, a washer's flat side), the biggest first
    def facing(f):
        try:
            n = f.normalAt(*f.Surface.parameter(f.CenterOfMass))
            return abs(n.dot(d))
        except Exception:
            return 0.0
    faces.sort(key=lambda f: (-round(facing(f), 1), -f.Area))
    for f in faces[:40]:
        try:
            cands.append(f.CenterOfMass)
        except Exception:
            pass
        cands.extend(_face_samples(f))
    cands.append(bb.Center)
    for v in oshape.Vertexes[:40]:
        cands.append(bb.Center + (v.Point - bb.Center) * 0.8)   # just inside a corner
    for e in oshape.Edges[:40]:
        try:
            cands.append(e.valueAt((e.FirstParameter + e.LastParameter) / 2.0))
        except Exception:
            pass
    # visible spots on the part; prefer one near the view's edge (short
    # leader) but a little inside the outline, so the dot lands on the part
    x0, y0, x1, y1 = core.view_box(view)
    strict = 0.02 / max(core.view_scale(view), 1e-9) + 1e-4
    good = []
    for c in cands[:200]:
        px, py = core.model_to_page(view, c, shape)
        edge = min(px - x0, x1 - px, py - y0, y1 - py)
        if edge < 0:
            continue
        it, o = part_at(view, px, py, items, shapes, tol=strict)
        if o is obj:
            good.append((edge if edge >= 2.0 else 1e6, (px, py)))
        if len(good) >= 12:
            break
    if not good:
        return None
    best = min(good)[1]
    if min(good)[0] >= 1e6:      # only outline points: move 30% towards the centre
        mx, my = core.model_to_page(view, bb.Center, shape)
        moved = (best[0] + (mx - best[0]) * 0.3, best[1] + (my - best[1]) * 0.3)
        if part_at(view, moved[0], moved[1], items, shapes, tol=strict)[1] is obj:
            best = moved
    return best


def _hits_box(c, r, b):
    return b[0] - r < c[0] < b[2] + r and b[1] - r < c[1] < b[3] + r


def _crosses_box(a, b, box):
    """True if the segment a-b runs through the rectangle."""
    x0, y0, x1, y1 = box
    if (a[0] < x0 and b[0] < x0) or (a[0] > x1 and b[0] > x1) or \
            (a[1] < y0 and b[1] < y0) or (a[1] > y1 and b[1] > y1):
        return False
    for t in [i / 20.0 for i in range(21)]:
        x, y = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
        if x0 <= x <= x1 and y0 <= y <= y1:
            return True
    return False


def balloon_place(pt, box, taken, gap=12.0, spacing=10.0, avoid=(), area=None, texts=()):
    """Bubble position just outside the view box, on the side nearest
    ``pt`` that has room: clear of other bubbles (``taken``), other views'
    boxes (``avoid``) and inside the drawing ``area`` if given. Neither
    the bubble nor its leader may run over ``texts`` (captions, dimension
    texts) if another place will do."""
    x0, y0, x1, y1 = box
    d = {"left": pt[0] - x0, "right": x1 - pt[0], "bottom": pt[1] - y0, "top": y1 - pt[1]}
    r = spacing / 2.0

    def ok(c):
        if any(math.hypot(c[0] - t[0], c[1] - t[1]) < spacing for t in taken):
            return False
        if any(_hits_box(c, r, b) for b in avoid):
            return False
        if area is not None and not (area[0] + r < c[0] < area[2] - r and area[1] + r < c[1] < area[3] - r):
            return False
        if any(_hits_box(c, r, b) or _crosses_box(pt, c, b) for b in texts):
            return False
        return True

    first = None
    for side in sorted(d, key=d.get):
        if side in ("left", "right"):
            base, along = (x0 - gap if side == "left" else x1 + gap, pt[1]), (0.0, 1.0)
        else:
            base, along = (pt[0], y0 - gap if side == "bottom" else y1 + gap), (1.0, 0.0)
        first = first or base
        for n in range(0, 12):
            for sgn in ((1,) if n == 0 else (1, -1)):
                c = (base[0] + along[0] * spacing * n * sgn, base[1] + along[1] * spacing * n * sgn)
                if ok(c):
                    return c
    return first


def auto_balloons(page, view):
    """One balloon per parts-list item, just outside the view on the side
    nearest the part, kept clear of each other."""
    items = bom_items(view.Source)
    box = core.view_box(view)
    avoid = []
    for v in core.part_views(page):
        if not core.same(v, view):
            try:
                avoid.append(core.view_box(v))
            except Exception:
                pass
    for v in page.Views:          # tables and title block
        if getattr(v, annot.KIND, "") in ("bom", "holetable", "revtable", "toltable", "table"):
            from . import tables
            w, h = tables.table_size(annot._params(v))
            avoid.append((float(v.X) - w / 2, float(v.Y) - h / 2, float(v.X) + w / 2, float(v.Y) + h / 2))
    area = None
    try:
        frame, title = core.drawing_area(page.Template.Template, *core.page_size(page))
        area = frame
        if title:
            avoid.append(title)
    except Exception:
        pass
    # captions and dimension texts: no bubble or leader over them
    texts = []
    try:
        from . import clearance
        for v in page.Views:
            if v.isDerivedFrom("TechDraw::DrawViewDimension"):
                b = clearance.dimension_label_box(v)
            elif v.isDerivedFrom("TechDraw::DrawViewPart"):
                b = clearance.caption_box(v)
            else:
                b = None
            if b:
                texts.append(b)
    except Exception:
        pass
    taken = []
    plan = []
    shapes = seen_shapes(view, items)
    for it in items:
        pt = None
        for o in it["objects"]:
            pt = visible_point(view, o, it, items, shapes)
            if pt:
                break
        if pt is None:
            continue
        place = balloon_place(pt, box, taken, avoid=avoid, area=area, texts=texts)
        taken.append(place)
        plan.append([it, pt, place])
    uncross(plan)
    return [add_balloon(page, view, pt, place, it["item"]) for it, pt, place in plan]


def _segments_cross(a, b, c, d):
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return (orient(a, b, c) * orient(a, b, d) < 0) and (orient(c, d, a) * orient(c, d, b) < 0)


def uncross(plan, rounds=10):
    """Swap bubble positions of balloons whose leaders cross (in place).
    ``plan``: [[item, point, place], ...]."""
    for _ in range(rounds):
        swapped = False
        for i in range(len(plan)):
            for j in range(i + 1, len(plan)):
                a, b = plan[i], plan[j]
                if _segments_cross(a[1], a[2], b[1], b[2]):
                    a[2], b[2] = b[2], a[2]
                    swapped = True
        if not swapped:
            break
    return plan


# ---------------------------------------------------------------------------
# Hook for annot.render
# ---------------------------------------------------------------------------
def draw(kind, sk, sym, anchor, sdir, box, p, values):
    """Draw a drafting annotation; returns its editable field names."""
    if kind == "ordinate":
        view = getattr(sym, annot.LINK)
        draw_ordinate(sk, view, anchor, box, p)
        return []
    if kind == "surface":
        draw_surface(sk, anchor, box, p, values)
        return ["method", "ra"]
    if kind == "weld":
        draw_weld(sk, anchor, box, p, values)
        return ["size", "length", "process"]
    raise ValueError("Unknown drafting kind %s" % kind)
