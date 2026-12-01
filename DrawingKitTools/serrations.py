# SPDX-License-Identifier: LGPL-2.1-or-later
"""Simplified serrations (as drawings show knurls and serrations).

A row of V-teeth seen from its face drew every crest and root as a line:
sixty of them a millimetre apart on paper print as a black band. Drawn the
usual way, the face shows its outline, a few teeth at one end as thin
lines, and a note giving the count, angle, pitch and depth; the view that
looks along the teeth still shows their true profile (and a detail of it
stays as it is).

TechDraw draws the part as it is; DrawingKit hides the other crest and root
lines with TechDraw's own line formats (Change appearance), found again
from the model whenever the view is drawn afresh. ``simplify(view, False)``
shows every tooth again.
"""

import json
import math

import FreeCAD as App

PROP = "DrawingKitSerrations"       # on a view: what DrawingKit formatted (JSON)
MIN_TEETH = 10                      # flank faces each way before it counts
KEEP = 6                            # crest and root lines drawn at one end
TOL = 0.01                          # mm on the view (unscaled), matching drawn edges
BLACK = (0.0, 0.0, 0.0, 1.0)        # opaque (FreeCAD 1.x colours carry alpha)


def _key(n):
    return (round(n.x, 3), round(n.y, 3), round(n.z, 3))


def _straight(e):
    try:
        if len(e.Vertexes) < 2:
            return None
        a, b = App.Vector(e.Vertexes[0].Point), App.Vector(e.Vertexes[-1].Point)
        if (b - a).Length < 1e-6 or abs(e.Length - (b - a).Length) > 1e-6 * max(1.0, e.Length):
            return None
        return a, b
    except Exception:
        return None


def zones(obj):
    """[{t, n, p, crest, root, lines, t0, t1, pitch, angle, depth, teeth}]:
    each row of V-teeth (two sets of equal flat flanks meeting along
    parallel crests) of a part or shape. ``t`` runs along the teeth, ``n``
    out of the face, ``p`` across the teeth; ``lines`` the (p, n) of each
    crest and root line."""
    shape = obj if hasattr(obj, "Faces") else getattr(obj, "Shape", None)
    if shape is None or shape.isNull():
        return []
    groups = {}
    for f in shape.Faces:
        if f.Surface.TypeId != "Part::GeomPlane":
            continue
        n = f.normalAt(0, 0)
        groups.setdefault(_key(n), []).append(f)
    keys = [k for k, fs in groups.items() if len(fs) >= MIN_TEETH]
    out, used = [], set()
    for i, ka in enumerate(keys):
        for kb in keys[i + 1:]:
            if ka in used or kb in used:
                continue
            na, nb = App.Vector(*ka), App.Vector(*kb)
            t = na.cross(nb)
            if t.Length < 0.1:
                continue
            t.normalize()
            n = na + nb
            if n.Length < 1e-6:
                continue
            n.normalize()
            p = t.cross(n)
            faces = groups[ka] + groups[kb]       # flanks (holes may split some)
            pos, ts = {}, []
            for f in faces:
                for e in f.Edges:
                    ab = _straight(e)
                    if ab is None:
                        continue
                    a, b = ab
                    u = b - a
                    u.normalize()
                    if abs(abs(u.dot(t)) - 1.0) > 1e-6:
                        continue
                    key = (round(a.dot(p), 4), round(a.dot(n), 4))
                    pos[key] = pos.get(key, 0) + 1
                    ts += [a.dot(t), b.dot(t)]
            if not pos or not ts:
                continue
            # crests and roots: the two levels most lines lie on (a chamfer
            # facing the same way as a flank adds a line or two elsewhere)
            count = {}
            for k in pos:
                count[k[1]] = count.get(k[1], 0) + 1
            levels = sorted(count, key=lambda lv: -count[lv])[:2]
            if len(levels) < 2:
                continue
            top, bottom = max(levels), min(levels)
            depth = top - bottom
            if depth < 1e-4:
                continue
            crest = sorted(k[0] for k in pos if abs(k[1] - top) < 1e-3)
            root = sorted(k[0] for k in pos if abs(k[1] - bottom) < 1e-3)
            if len(crest) < MIN_TEETH:
                continue
            steps = sorted(b - a for a, b in zip(crest, crest[1:]))
            pitch = steps[len(steps) // 2]
            angle = 180.0 - math.degrees(math.acos(max(-1.0, min(1.0, na.dot(nb)))))
            lines = sorted([(c, top) for c in crest] + [(r, bottom) for r in root])
            out.append({"t": t, "n": n, "p": p, "lines": lines, "t0": min(ts), "t1": max(ts),
                        "pitch": pitch, "angle": angle, "depth": depth, "teeth": len(crest)})
            used.update((ka, kb))
    return out


def note_text(z):
    """'60 SERRATIONS 90° PITCH 0.5 DEPTH 0.25' (in the sheet's length unit)."""
    from . import holes
    return "%d SERRATIONS %g° PITCH %s DEPTH %s" % (
        z["teeth"], round(z["angle"], 1), holes._len(z["pitch"], 3), holes._len(z["depth"], 3))


def _sources(view):
    return list(getattr(view, "Source", []) or [])


def _faces_on(view, z):
    """True if the view shows the teeth as lines (not end-on)."""
    from . import core
    d, _, _ = core.view_axes(view)
    return abs(z["t"].dot(d)) < 0.99


def _drawn(view):
    out = []
    i = 0
    while i < 20000:
        try:
            e = view.getEdgeByIndex(i)
        except Exception:
            break
        out.append((i, e))
        i += 1
    return out


def _on_line(pt, a, b, tol=TOL):
    ux, uy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(ux, uy)
    if L < 1e-9:
        return False
    return abs((pt[0] - a[0]) * uy - (pt[1] - a[1]) * ux) / L < tol


def plan(view):
    """([(edge index, 'thin' | 'hide')], [(zone, page point for a note)])
    for the view as TechDraw has drawn it."""
    from . import core
    shape = core.source_shape(_sources(view))
    todo, notes = [], []
    drawn = None
    for z in zones(shape):
        if not _faces_on(view, z):
            continue
        if drawn is None:
            drawn = [(i, e, _straight(e)) for i, e in _drawn(view)]
        t, n, p = z["t"], z["n"], z["p"]
        lines = []
        for pp, nn in z["lines"]:
            base = p * pp + n * nn
            a = core.model_to_local(view, base + t * z["t0"], shape)
            b = core.model_to_local(view, base + t * z["t1"], shape)
            lines.append((pp, a, b))
        lines.sort(key=lambda q: q[0])
        if len(lines) < 2:
            continue
        # outermost lines stay as they are (often the part's outline); the
        # first few at one end thin; the rest hidden
        for k, (pp, a, b) in enumerate(lines):
            if k == 0 or k == len(lines) - 1:
                continue
            what = "thin" if k <= KEEP else "hide"
            for i, e, ab in drawn:
                if ab is None:
                    continue
                q0 = (ab[0].x, ab[0].y)
                q1 = (ab[1].x, ab[1].y)
                if _on_line(q0, a, b) and _on_line(q1, a, b):
                    todo.append((i, what))
        # the leader points at the teeth drawn, a third of the way along them
        mid = lines[max(1, KEEP // 2)]
        ma = (mid[1][0] + (mid[2][0] - mid[1][0]) / 3.0, mid[1][1] + (mid[2][1] - mid[1][1]) / 3.0)
        cx, cy = core.view_center(view)
        s = core.view_scale(view)
        notes.append((z, (cx + ma[0] * s, cy + ma[1] * s)))
    return todo, notes


def _page_of(view):
    try:
        page = view.findParentPage()
        if page:
            return page
    except Exception:
        pass
    for o in getattr(view, "InListRecursive", []) or []:
        if o.isDerivedFrom("TechDraw::DrawPage"):
            return o
    return None


def _state(view):
    try:
        return json.loads(getattr(view, PROP, "") or "{}")
    except ValueError:
        return {}


def _save(view, st):
    if PROP not in view.PropertiesList:
        view.addProperty("App::PropertyString", PROP, "DrawingKit",
                         "Serration lines DrawingKit hid or thinned (simplified serrations)")
        view.setEditorMode(PROP, 2)
    setattr(view, PROP, json.dumps(st))


def is_simplified(view):
    return bool(_state(view).get("on"))


def _hidden_keys(view):
    """Ends of the view's hidden-line edges (to give one back its dashes)."""
    keys = set()
    try:
        for e in view.getHiddenEdges():
            ab = _straight(e)
            if ab:
                keys.add(tuple(sorted((round(p.x, 3), round(p.y, 3)) for p in ab)))
    except Exception:
        pass
    return keys


def _unformat(view, indices):
    """Give edges their usual look again. (TechDraw's line formats are never
    removed from a drawn view: clearing or rewriting the list crashes
    FreeCAD 1.1, so each edge's format is set back to the view's own
    visible or hidden line.)"""
    if not indices:
        return
    from . import lineweights
    vo = getattr(view, "ViewObject", None)
    w = lineweights.weights()
    thick = float(getattr(vo, "LineWidth", 0) or 0) or (w[0] if w else 0.5)
    hidden_w = float(getattr(vo, "HiddenWidth", 0) or 0) or (w[1] if w else 0.25)
    hidden = _hidden_keys(view)
    for i in indices:
        try:
            ab = _straight(view.getEdgeByIndex(int(i)))
            key = tuple(sorted((round(p.x, 3), round(p.y, 3)) for p in ab)) if ab else None
            if key in hidden:
                view.formatGeometricEdge(int(i), 2, hidden_w, BLACK, True)
            else:
                view.formatGeometricEdge(int(i), 1, thick, BLACK, True)
        except Exception:
            pass


def apply(view):
    """Hide and thin the serration lines as TechDraw has drawn the view now.
    Returns (how many edges are formatted, [(zone, page point)])."""
    from . import lineweights
    st = _state(view)
    todo, notes = plan(view)
    old = [tuple(x) for x in (st.get("edges") or [])]
    if st.get("on") and sorted(old) == sorted(todo):
        return len(todo), notes                 # as formatted already
    now = {i for i, _ in todo}
    _unformat(view, [i for i, _ in old if i not in now])
    thin = lineweights.centre_line()
    for i, what in todo:
        try:
            if what == "hide":
                view.formatGeometricEdge(i, 1, thin, BLACK, False)
            else:
                view.formatGeometricEdge(i, 1, thin, BLACK, True)
        except Exception as e:
            App.Console.PrintWarning("DrawingKit serrations: %s\n" % e)
            break
    st["on"] = True
    st["edges"] = todo
    _save(view, st)
    return len(todo), notes


def simplify(view, on=True, note=True):
    """Serrations in ``view`` drawn simplified (a few teeth and a note), or
    every tooth again (``on=False``). Returns True if anything changed."""
    from . import annot, core, gears
    page = _page_of(view)
    gears._wait_drawn([view])
    st = _state(view)
    if not on:
        if not st.get("on"):
            return False
        _unformat(view, [i for i, _ in (st.get("edges") or [])])
        sym = view.Document.getObject(st.get("note", "")) if st.get("note") else None
        if sym is not None:
            view.Document.removeObject(sym.Name)
        _save(view, {})
        view.touch()
        return True
    n, notes = apply(view)
    if not n:
        _save(view, {})
        return False
    st = _state(view)
    if note and notes and not st.get("note") and page is not None:
        z, at = notes[0]
        x0, y0, x1, y1 = core.view_box(view)
        box = (x1 + 20.0, y0 - 6.0)      # below and right of the view, then moved clear
        try:
            sym = _note(page, view, at, box, note_text(z))
            st["note"] = sym.Name
            _save(view, st)
        except Exception as e:
            App.Console.PrintWarning("DrawingKit serration note: %s\n" % e)
    view.touch()
    return True


def _note(page, view, at, box, text):
    """A note with a leader to page point ``at`` on ``view``, put where it
    clashes with nothing (as a new weld symbol is)."""
    from . import annot
    kind, v, local, _ = annot.attach_point(page, at[0], at[1])
    return annot._new(page, "note", ("Note " + text[:20]).strip(), {"lines": [text]}, kind, v,
                      local if kind == "view" else at, (box[0] - at[0], box[1] - at[1]),
                      avoid="default")


def candidates(page):
    """Part views on the page that show serrations as lines (not details)."""
    from . import core
    out = []
    for v in core.part_views(page):
        if v.isDerivedFrom("TechDraw::DrawViewDetail"):
            continue
        try:
            shape = core.source_shape(_sources(v))
        except Exception:
            continue
        if any(_faces_on(v, z) for z in zones(shape)):
            out.append(v)
    return out


def simplify_page(page, on=True):
    """Every view showing serrations as lines. Returns the views changed."""
    from . import core
    views = candidates(page) if on else [v for v in core.part_views(page) if is_simplified(v)]
    done = []
    for v in views:
        try:
            if simplify(v, on):
                done.append(v)
        except Exception as e:
            App.Console.PrintWarning("DrawingKit serrations %s: %s\n" % (v.Label, e))
    return done


def refresh_page(page):
    """After the views were drawn afresh (model changed, file reopened): the
    formats put on the edges as they are numbered now."""
    from . import core
    n = 0
    for v in core.part_views(page):
        if is_simplified(v):
            try:
                n += apply(v)[0]
            except Exception as e:
                App.Console.PrintWarning("DrawingKit serrations %s: %s\n" % (v.Label, e))
    return n
