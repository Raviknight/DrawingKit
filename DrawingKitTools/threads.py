# SPDX-License-Identifier: LGPL-2.1-or-later
"""Thread lines: the conventional (cosmetic) representation of screw
threads, ISO 6410-1 / ASME Y14.6.

FreeCAD models a tapped hole as its tap drill (the thread's minor
diameter) and a threaded shaft as a plain cylinder, so TechDraw draws no
thread. DrawingKit adds the thin lines that say "threaded":

* a tapped hole (a PartDesign Hole with Threaded on, found by itself):
  thin lines at the major diameter beside the drill's thick ones where the
  hole is cut through in a section (dashed where it is hidden, on views
  that show hidden lines), a line across where a blind thread ends, and
  seen end-on a thin three-quarter circle at the major diameter (ASME: a
  dashed full circle);
* a threaded shaft or stud (picked by hand, as FreeCAD has nothing that
  says a cylinder is threaded): thin lines at the minor diameter along the
  thread, a line across where it ends, and end-on a thin three-quarter
  circle at the minor diameter (ASME: dashed).

The lines are cosmetic lines of the view, made again when the model
changes. Tapped holes from a Hole that models the thread's helix itself
get none (TechDraw draws the helix).
"""

import json
import math

import FreeCAD as App

from . import core

PROP = "DrawingKitThreadLines"     # on a view: JSON {"tags": [...], "keys": [...]}
PAGE_PROP = "DrawingKitThreads"    # on a page: JSON list of threads picked by hand
SOLID, DASHED = 1, 2               # TechDraw line styles
GAP = (0.0, 90.0)                  # the open quarter of the end-on arc (upper right)
EPS = 1e-6


class Thread:
    """One thread in model space: ``centre`` and unit ``axis``, the thin
    lines' radius ``r`` and the outer (major) radius ``R``; it runs from
    ``ta`` (where it starts, at a face) to ``tb`` along the axis; ``end``:
    a line across where it stops inside the material; ``opens``: the
    outward signs (along the axis) of its ends that are open faces."""

    def __init__(self, centre, axis, r, R, ta, tb, internal, end, opens, name=""):
        self.centre, self.axis = App.Vector(centre), App.Vector(axis)
        self.axis.normalize()
        self.r, self.R = float(r), float(R)
        self.ta, self.tb = float(ta), float(tb)
        self.internal, self.end, self.opens, self.name = internal, end, list(opens), name

    def __repr__(self):
        return "Thread(%s r=%.3f R=%.3f %s)" % (self.name, self.r, self.R,
                                                "internal" if self.internal else "external")


# ---------------------------------------------------------------------------
# Finding the threads
# ---------------------------------------------------------------------------
def _hole_threads(view, shape):
    from . import holes
    out = []
    try:
        found = holes.find_holes(shape, list(view.Source))
    except Exception:
        return out
    for h in found:
        if not h.thread or not h.thread_major or h.thread_modelled or h.thread_entry is None:
            continue
        R = h.thread_major / 2.0
        if R <= h.radius + EPS:
            continue
        _name, depth = h.thread
        sign = -1.0 if h.thread_entry == 0 else 1.0          # outward at the entry
        start = h.t0 if h.thread_entry == 0 else h.t1
        length = h.t1 - h.t0
        if depth is None or depth >= length - 1e-6:
            stop, end = (h.t1 if h.thread_entry == 0 else h.t0), False
        else:
            stop, end = start - sign * depth, True
        opens = []
        ends_open = h.ends_open or (h.through, h.through)
        if ends_open[h.thread_entry]:
            opens.append(sign)
        if not end and ends_open[1 - h.thread_entry]:
            opens.append(-sign)
        out.append(Thread(h.centre, h.axis, R, R, start, stop, True, end, opens, h.thread[0]))
    return out


def picked(page):
    """Threads given by hand on the page (shafts, studs): dicts."""
    try:
        return json.loads(getattr(page, PAGE_PROP, "") or "[]")
    except ValueError:
        return []


def _store_picked(page, items):
    if PAGE_PROP not in page.PropertiesList:
        page.addProperty("App::PropertyString", PAGE_PROP, "DrawingKit",
                         "Threads given by hand (shafts, studs) that DrawingKit draws")
        page.setEditorMode(PAGE_PROP, 2)
    setattr(page, PAGE_PROP, json.dumps(items))


def _has_cylinder(shape, c, a, R):
    for f in shape.Faces:
        s = f.Surface
        if s.TypeId != "Part::GeomCylinder" or abs(s.Radius - R) > 1e-4:
            continue
        ax = App.Vector(s.Axis)
        ax.normalize()
        if abs(abs(ax.dot(a)) - 1.0) > 1e-6:
            continue
        v = App.Vector(s.Center) - c
        if (v - a * v.dot(a)).Length < 1e-4:
            return True
    return False


def _picked_threads(view, shape):
    page = view.findParentPage() if hasattr(view, "findParentPage") else None
    if page is None:
        return []
    out = []
    for it in picked(page):
        try:
            c, a = App.Vector(*it["centre"]), App.Vector(*it["axis"])
            if not _has_cylinder(shape, c, a, float(it["R"])):
                continue                     # not this view's part
            out.append(Thread(c, a, it["r"], it["R"], it["ta"], it["tb"], False, it.get("end", True),
                              it.get("opens", []), it.get("name", "")))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def threads_of(view, shape=None):
    shape = shape or core.source_shape(view.Source)
    return _hole_threads(view, shape) + _picked_threads(view, shape)


# ---------------------------------------------------------------------------
# What to draw on a view
# ---------------------------------------------------------------------------
def _section(view):
    """(origin, normal) of a plain section's cutting plane, or None."""
    try:
        if view.isDerivedFrom("TechDraw::DrawViewSection") and \
                not view.isDerivedFrom("TechDraw::DrawComplexSection"):
            n = App.Vector(view.SectionNormal)
            n.normalize()
            return App.Vector(view.SectionOrigin), n
    except Exception:
        pass
    return None


def _shows_hidden(view):
    return bool(getattr(view, "HardHidden", False))


def plan(view, shape=None):
    """[('line', p, q, style, thick) | ('arc', c, r, a0, a1, style) |
    ('circle', c, r, style)] in the view's unscaled coordinates (Y up).
    ``thick``: the line across where a thread ends (drawn thick, as an
    outline is); everything else is thin."""
    from . import standards
    if not view.isDerivedFrom("TechDraw::DrawViewPart"):
        return []
    shape = shape or core.source_shape(view.Source)
    d, _right, _up = core.view_axes(view)
    cut = _section(view)
    hidden_ok = _shows_hidden(view)
    asme = standards.is_asme()
    out = []

    def loc(p):
        return core.model_to_local(view, p, shape)

    for th in threads_of(view, shape):
        a, c = th.axis, th.centre
        ad = a.dot(d)
        lo, hi = min(th.ta, th.tb), max(th.ta, th.tb)
        if abs(abs(ad) - 1.0) < 1e-6:
            # seen end-on
            visible = False
            if cut is not None and abs(abs(a.dot(cut[1])) - 1.0) < 1e-6:
                tc = (cut[0] - c).dot(a)
                if lo - EPS <= tc <= hi + EPS:
                    visible = True               # the cut goes across the thread
            if not visible:
                visible = any(s * ad > 0 for s in th.opens)
                if visible and cut is not None:
                    # the open end must be on the side the section keeps
                    t_end = hi if (ad > 0) else lo
                    visible = (c + a * t_end - cut[0]).dot(cut[1]) <= EPS
            if not visible and not hidden_ok:
                continue
            ctr = loc(c)
            if not visible:
                out.append(("circle", ctr, th.r, DASHED))
            elif asme:
                out.append(("circle", ctr, th.r, DASHED))
            else:
                out.append(("arc", ctr, th.r, GAP[1], GAP[0] + 360.0, SOLID))
            continue
        if abs(ad) > 1e-6:
            continue                              # seen at a slant: no thread lines
        across = a.cross(d)
        across.normalize()
        half, half_R = th.r, th.R
        if th.internal:
            visible = False
        else:
            visible = True
        if cut is not None:
            n = cut[1]
            dist = (c - cut[0]).dot(n)
            if abs(a.dot(n)) < 1e-6 and abs(dist) < th.R - EPS:
                # cut through: the lines where the plane meets the thread
                visible = True
                half = math.sqrt(max(th.r ** 2 - dist ** 2, 0.0))
                half_R = math.sqrt(max(th.R ** 2 - dist ** 2, 0.0))
            elif dist - th.R > EPS and abs(a.dot(n)) < 1e-6:
                continue                          # in the half the section takes away
        if not visible and not hidden_ok:
            continue
        style = SOLID if visible else DASHED
        if half > EPS:
            for sgn in (1.0, -1.0):
                p = c + a * lo + across * (sgn * half)
                q = c + a * hi + across * (sgn * half)
                out.append(("line", loc(p), loc(q), style, False))
        if th.end:
            p = c + a * th.tb + across * half_R
            q = c + a * th.tb - across * half_R
            out.append(("line", loc(p), loc(q), style, True))
    base, _anchor = core.detail_base(view)
    if base is not None:
        R = float(view.Radius)
        clipped = []
        for item in out:
            if item[0] == "line":
                seg = core.clip_to_circle((item[1], item[2]), R)
                if seg is not None:
                    clipped.append(("line", seg[0], seg[1], item[3], item[4]))
            elif math.hypot(*item[1]) + item[2] <= R + 1e-6:
                clipped.append(item)
        out = clipped
    return out


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------
def _state(view):
    try:
        return json.loads(getattr(view, PROP, "") or "{}")
    except ValueError:
        return {}


def _keys_of(view, tags):
    keys = []
    for t in tags:
        try:
            keys.append(core._mark_key(view.getCosmeticEdge(t)))
        except Exception:
            pass
    return keys


def clear(view):
    """Take DrawingKit's thread lines off the view."""
    st = _state(view)
    tags, keys = set(st.get("tags", [])), set(st.get("keys", []))
    if not tags and not keys:
        return 0
    n = 0
    for ce in list(getattr(view, "CosmeticEdges", []) or []):
        try:
            if ce.Tag in tags or core._mark_key(ce) in keys:
                view.removeCosmeticEdge(ce.Tag)
                n += 1
        except Exception:
            pass
    setattr(view, PROP, json.dumps({"tags": [], "keys": []}))
    return n


def _planned_keys(items):
    keys = []
    for it in items:
        if it[0] == "line":
            (x0, y0), (x1, y1) = it[1], it[2]
            a, b = sorted([(round(x0, 3), round(y0, 3)), (round(x1, 3), round(y1, 3))])
            keys.append("L %.3f %.3f %.3f %.3f" % (a[0] + 0.0, a[1] + 0.0, b[0] + 0.0, b[1] + 0.0))
        else:
            keys.append("C %.3f %.3f %.3f" % (it[1][0], it[1][1], it[2]))
    return sorted(keys)


def draw(view, shape=None):
    """(Re)draw the view's thread lines. Returns how many it has. Nothing
    is touched when they are already as planned."""
    from . import lineweights
    items = plan(view, shape)
    st = _state(view)
    have = {ce.Tag for ce in (getattr(view, "CosmeticEdges", []) or [])}
    if st.get("tags") and all(t in have for t in st["tags"]) and \
            sorted(st.get("keys", [])) == _planned_keys(items):
        return len(items)
    clear(view)
    if not items:
        if PROP in view.PropertiesList:
            setattr(view, PROP, json.dumps({"tags": [], "keys": []}))
        return 0
    w = lineweights.weights()
    thick, thin = (w[0], w[1]) if w else (0.5, 0.25)
    tags = []
    for it in items:
        tag = None
        if it[0] == "line":
            tag = view.makeCosmeticLine(App.Vector(it[1][0], it[1][1], 0),
                                        App.Vector(it[2][0], it[2][1], 0), it[3],
                                        thick if it[4] else thin)
        elif it[0] == "arc":
            tag = view.makeCosmeticCircleArc(App.Vector(it[1][0], it[1][1], 0), it[2],
                                             it[3], it[4], it[5], thin)
        else:
            tag = view.makeCosmeticCircle(App.Vector(it[1][0], it[1][1], 0), it[2], it[3], thin)
        if tag:
            tags.append(tag)
    remap = core.fix_line_types(view, tags)
    tags = [remap.get(t, t) for t in tags]
    if PROP not in view.PropertiesList:
        view.addProperty("App::PropertyString", PROP, "DrawingKit",
                         "Thread lines DrawingKit drew on this view")
        view.setEditorMode(PROP, 2)
    setattr(view, PROP, json.dumps({"tags": tags, "keys": _keys_of(view, tags)}))
    return len(tags)


def has_lines(view):
    return PROP in view.PropertiesList


def draw_page(page, views=None):
    """Thread lines on the page's part views (or ``views``). Returns how
    many lines in all."""
    n = 0
    for v in views or core.part_views(page):
        try:
            n += draw(v)
        except Exception as e:
            App.Console.PrintWarning("DrawingKit thread lines on %s: %s\n" % (v.Label, e))
    return n


def refresh_page(page):
    """Draw again on the views that have thread lines (the model changed)."""
    return draw_page(page, [v for v in core.part_views(page) if has_lines(v)])


# ---------------------------------------------------------------------------
# Threads picked by hand
# ---------------------------------------------------------------------------
_COARSE = None


def coarse_pitch(d):
    """ISO 261 coarse pitch for a nominal diameter in mm, or None."""
    from . import holes
    key = int(d) if float(d).is_integer() else d
    return holes._ISO_COARSE.get(key)


def minor_diameter(major, pitch):
    """External thread minor diameter, ISO 724 (d3 = d - 1.22687 P)."""
    return major - 1.22687 * pitch


def cylinder_of(view, edge_name, shape=None):
    """(centre, axis, radius, t_lo, t_hi) of the round face behind a view
    edge: its outline seen from the side or its circle seen end-on. None
    if the edge isn't one."""
    shape = shape or core.source_shape(view.Source)
    e = view.getEdgeByName(edge_name) if hasattr(view, "getEdgeByName") else \
        view.getEdgeByIndex(int(edge_name.replace("Edge", "")))
    d, _r, _u = core.view_axes(view)
    curve = getattr(e, "Curve", None)
    best = None
    for f in shape.Faces:
        s = f.Surface
        if s.TypeId != "Part::GeomCylinder":
            continue
        a = App.Vector(s.Axis)
        a.normalize()
        c = App.Vector(s.Center)
        R = s.Radius
        if "Circle" in type(curve).__name__ and abs(abs(a.dot(d)) - 1.0) < 1e-6:
            lx, ly = core.model_to_local(view, c, shape)
            ec = curve.Center
            # TechDraw's edges are Y down
            if abs(curve.Radius - R) < 1e-3 and (abs(ec.x - lx) < 1e-2 and
                                                 abs(-ec.y - ly) < 1e-2 or
                                                 abs(ec.x - lx) < 1e-2 and abs(ec.y - ly) < 1e-2):
                best = (c, a, R, f)
                break
        elif "Line" in type(curve).__name__ and abs(a.dot(d)) < 1e-6:
            p0, p1 = e.Vertexes[0].Point, e.Vertexes[-1].Point
            across = a.cross(d)
            across.normalize()
            ok = False
            for sgn in (1.0, -1.0):
                q0 = core.model_to_local(view, c + across * (sgn * R), shape)
                q1 = core.model_to_local(view, c + a + across * (sgn * R), shape)
                ux, uy = q1[0] - q0[0], q1[1] - q0[1]
                for y_sign in (-1.0, 1.0):
                    pts = [(p.x, y_sign * p.y) for p in (p0, p1)]
                    dist = [abs((x - q0[0]) * uy - (y - q0[1]) * ux) for x, y in pts]
                    if max(dist) < 1e-2:
                        ok = True
            if ok:
                best = (c, a, R, f)
                break
    if best is None:
        return None
    c, a, R, f = best
    ts = [(App.Vector(v.Point) - c).dot(a) for v in f.Vertexes] or [0.0]
    return c, a, R, min(ts), max(ts)


def add_picked(page, view, edge_name, name="", pitch=None, length=None, from_end=None):
    """A thread on the shaft behind ``edge_name`` of ``view``: ``name``
    ('M8x1.25'), ``pitch`` (mm; else from the name or ISO coarse),
    ``length`` (else the whole cylinder) from ``from_end`` ('lo' / 'hi':
    the end of the cylinder it starts from; else the end that is an open
    face, i.e. the shaft's end). Returns the thread's dict."""
    import re
    shape = core.source_shape(view.Source)
    cyl = cylinder_of(view, edge_name, shape)
    if cyl is None:
        raise ValueError("Pick the outline (from the side) or circle (end-on) of a round shaft")
    c, a, R, lo, hi = cyl
    m = re.match(r"\s*M\s*([\d.]+)\s*(?:[xX×]\s*([\d.]+))?", name or "")
    if pitch is None and m and m.group(2):
        pitch = float(m.group(2))
    if pitch is None:
        pitch = coarse_pitch(round(2 * R, 3)) or round(2 * R * 0.15, 3)
    if not name:
        name = "M%sx%s" % (_n(2 * R), _n(pitch))
    r = minor_diameter(2 * R, float(pitch)) / 2.0
    if r <= 0:
        raise ValueError("That pitch is too coarse for this diameter")
    # which end is the shaft's end: an open face just past it
    side = a.cross(App.Vector(1, 0, 0))
    if side.Length < 1e-6:
        side = a.cross(App.Vector(0, 1, 0))
    side.normalize()

    def open_at(t, sgn):
        p = c + side * (R * 0.5) + a * (t + sgn * 0.05)
        return not shape.isInside(p, 1e-6, True)
    open_lo, open_hi = open_at(lo, -1.0), open_at(hi, 1.0)
    if from_end is None:
        from_end = "lo" if open_lo or not open_hi else "hi"
    start = lo if from_end == "lo" else hi
    full = hi - lo
    length = full if length is None or length >= full - 1e-6 else float(length)
    stop = start + length if from_end == "lo" else start - length
    opens = []
    if (open_lo if from_end == "lo" else open_hi):
        opens.append(-1.0 if from_end == "lo" else 1.0)
    item = {"centre": [c.x, c.y, c.z], "axis": [a.x, a.y, a.z], "r": r, "R": R,
            "ta": start, "tb": stop, "end": length < full - 1e-6, "opens": opens, "name": name}
    items = [it for it in picked(page)
             if not (_same_cyl(it, c, a, R))]
    items.append(item)
    _store_picked(page, items)
    return item


def _same_cyl(it, c, a, R):
    try:
        c2, a2 = App.Vector(*it["centre"]), App.Vector(*it["axis"])
    except (KeyError, TypeError):
        return False
    if abs(float(it.get("R", -1)) - R) > 1e-4 or abs(abs(a2.dot(a)) - 1.0) > 1e-6:
        return False
    v = c2 - c
    return (v - a * v.dot(a)).Length < 1e-4


def remove_picked(page, view, edge_name):
    """Take back the thread given by hand on the shaft behind an edge."""
    cyl = cylinder_of(view, edge_name)
    if cyl is None:
        return False
    c, a, R, _lo, _hi = cyl
    items = picked(page)
    keep = [it for it in items if not _same_cyl(it, c, a, R)]
    _store_picked(page, keep)
    return len(keep) < len(items)


def _n(v):
    t = "%.3f" % v
    return t.rstrip("0").rstrip(".")
