# SPDX-License-Identifier: LGPL-2.1-or-later
"""Break views: a long part drawn with a stretch of its middle left out.

Click two points on a view; the length between them is taken out and the
two pieces drawn a small gap apart with break lines, the way a long shaft,
rail or extrusion is usually drawn. Dimensions across the break still give
the true length (TechDraw measures them in 3D).

This is TechDraw's own broken view (TechDraw::DrawBrokenView, FreeCAD 1.0
and up) with the fiddly part done for you: TechDraw wants the break given as
objects in 3D (a sketch with two lines across the part, in the view's
plane); DrawingKit makes that sketch from the two clicks and keeps it hidden.

A view that isn't a broken view yet is swapped for one in the same place,
taking its dimensions, notes and symbols along. A view of a projection group
can't be a broken view, so the group's views become views of their own (in
the same places); the other views of the group that run along the same
length (the top view of a long shaft drawn with the front view) are broken
in the same place, so they still line up.
"""

import FreeCAD as App

from . import core

GAP = 6.0                         # mm on paper between the pieces
LINES_OF = "DrawingKitBreakOf"    # on a break sketch: the view it breaks
TOL = 1e-3

# view settings copied onto the view that takes over
COPY = ("Source", "XSource", "Direction", "XDirection", "Rotation", "HardHidden",
        "SmoothVisible", "SeamVisible", "IsoVisible", "SmoothHidden", "SeamHidden", "IsoHidden",
        "IsoCount", "CoarseView", "Caption", "ScrubCount", "Perspective", "Focus")


def is_broken(view):
    return core.is_broken_view(view)


def can_break(view):
    """Only views of the part itself: not sections, details or other kinds."""
    if view is None or not view.isDerivedFrom("TechDraw::DrawViewPart"):
        return False
    for t in ("TechDraw::DrawViewSection", "TechDraw::DrawViewDetail"):
        if view.isDerivedFrom(t):
            return False
    return bool(list(getattr(view, "Source", []) or []) or list(getattr(view, "XSource", []) or []))


def _parallel(a, b):
    return abs(abs(App.Vector(a).normalize().dot(App.Vector(b).normalize())) - 1.0) < 1e-6


def removal(view, p1, p2):
    """(direction in 3D, t1, t2): what two clicks on the page take out. The
    break runs across whichever way the clicks are further apart."""
    a = core.page_to_model(view, p1[0], p1[1])
    b = core.page_to_model(view, p2[0], p2[1])
    _d, right, up = core.view_axes(view)
    r = right if abs(p2[0] - p1[0]) >= abs(p2[1] - p1[1]) else up
    t1, t2 = sorted((a.dot(r), b.dot(r)))
    return App.Vector(r), t1, t2


def breaks_along(view, r):
    """Is ``r`` (3D) one of the view's own across-the-page directions?"""
    _d, right, up = core.view_axes(view)
    return _parallel(r, right) or _parallel(r, up)


OVERHANG = 2.0     # mm on paper the break lines run past the part


def _corners(shape):
    bb = shape.BoundBox
    return [App.Vector(x, y, z) for x in (bb.XMin, bb.XMax) for y in (bb.YMin, bb.YMax)
            for z in (bb.ZMin, bb.ZMax)]


def _close_up(page, view, r, paper, done):
    """Views beside ``view`` along the break (an end view next to a broken
    front view) move in by half of what was taken out, as the broken view
    got shorter at both ends."""
    _d, right, up = core.view_axes(view)
    cx, cy = core.view_center(view)
    along_x = _parallel(r, right)
    src = set(o.Name for o in view.Source)
    for v in page.Views:
        if v in done or not v.isDerivedFrom("TechDraw::DrawViewPart") or \
                v.isDerivedFrom("TechDraw::DrawProjGroupItem"):
            continue
        if set(o.Name for o in getattr(v, "Source", [])) != src:
            continue
        vx, vy = core.view_center(v)
        if along_x and abs(vy - cy) < 1.0 and abs(vx - cx) > 1.0:
            v.X = vx - paper / 2.0 * (1 if vx > cx else -1)
        elif not along_x and abs(vx - cx) < 1.0 and abs(vy - cy) > 1.0:
            v.Y = vy - paper / 2.0 * (1 if vy > cy else -1)


def lined_up(page, view, r):
    """Views of their own showing the same part at the same scale, lined up
    with ``view`` along the break (a top view above a broken front view):
    they get the same break so they still line up."""
    out = []
    src = set(o.Name for o in view.Source)
    s = core.view_scale(view)
    cx, cy = core.view_center(view)
    _d, right, _up = core.view_axes(view)
    along_x = _parallel(r, right)
    for v in page.Views:
        if v is view or not can_break(v) or v.isDerivedFrom("TechDraw::DrawProjGroupItem"):
            continue
        if set(o.Name for o in v.Source) != src or abs(core.view_scale(v) - s) > 1e-9:
            continue
        _d2, r2, u2 = core.view_axes(v)
        vx, vy = core.view_center(v)
        if along_x and _parallel(r, r2) and abs(r.dot(r2) - r.dot(right)) < 1e-6 \
                and abs(vx - cx) < 1.0:
            out.append(v)
        elif not along_x and _parallel(r, u2) and abs(r.dot(u2) - r.dot(_up)) < 1e-6 \
                and abs(vy - cy) < 1.0:
            out.append(v)
    return out


def _sketch(view, r, t1, t2):
    """A hidden sketch in the view's plane with two lines across the part at
    t1 and t2 along r: how TechDraw is told where a break goes."""
    doc = view.Document
    d, right, up = core.view_axes(view)
    other = up if _parallel(r, right) else right
    shape = core.source_shape(list(view.Source))
    c = core.shape_centre(shape, d)
    # TechDraw draws the break lines as long as these: just past the part
    half = max(abs((p - c).dot(other)) for p in _corners(shape)) \
        + OVERHANG / core.view_scale(view)
    sk = doc.addObject("Sketcher::SketchObject", "BreakLines")
    sk.Placement = App.Placement(c, App.Rotation(right, up, d, "ZXY"))
    import Part
    base = c.dot(r)
    for t in (t1, t2):
        pts = []
        for k in (-half, half):
            p = r * (t - base) + other * k            # from the centre
            pts.append(App.Vector(p.dot(right), p.dot(up), 0))
        sk.addGeometry(Part.LineSegment(pts[0], pts[1]))
    sk.Label = "Break lines (%s)" % view.Label
    sk.addProperty("App::PropertyString", LINES_OF, "DrawingKit", "View this break belongs to")
    setattr(sk, LINES_OF, view.Name)
    try:
        sk.Visibility = False
        if App.GuiUp and sk.ViewObject is not None:
            sk.ViewObject.Visibility = False
    except Exception:
        pass
    return sk


# ---------------------------------------------------------------------------
# swapping a view for one that can be broken
# ---------------------------------------------------------------------------
def _new_view(page, old, broken):
    doc = page.Document
    new = doc.addObject("TechDraw::DrawBrokenView" if broken else "TechDraw::DrawViewPart",
                        "BrokenView" if broken else "View")
    for p in COPY:
        if p in old.PropertiesList and p in new.PropertiesList:
            try:
                setattr(new, p, getattr(old, p))
            except Exception:
                pass
    # DrawingKit's own settings (hatch, hidden lines...) go along; edge
    # formats don't (TechDraw numbers the edges afresh)
    for p in old.PropertiesList:
        if p in new.PropertiesList or old.getGroupOfProperty(p) != "DrawingKit":
            continue
        if p in ("DrawingKitSerrations", "DrawingKitGear"):
            continue
        try:
            new.addProperty(old.getTypeIdOfProperty(p), p, "DrawingKit",
                            old.getDocumentationOfProperty(p))
            setattr(new, p, getattr(old, p))
        except Exception:
            pass
    s = core.view_scale(old)
    cx, cy = core.view_center(old)
    page.addView(new)
    # how it is drawn: line widths, TechDraw's own centre marks (DrawingKit
    # draws its own) and the like
    ov, nv = getattr(old, "ViewObject", None), getattr(new, "ViewObject", None)
    if ov is not None and nv is not None:
        for p in ov.PropertiesList:
            if p in nv.PropertiesList and p not in ("Visibility", "ShowInTree", "OnTopWhenSelected"):
                try:
                    setattr(nv, p, getattr(ov, p))
                except Exception:
                    pass
    new.ScaleType = "Custom"
    new.Scale = s
    new.X, new.Y = cx, cy
    if broken:
        new.Gap = GAP / s
    return new


def _element_points(view, sub):
    """3D points standing for a view's vertex or edge (ends; centre and a
    point on it for a circle), and whether it's a straight edge."""
    s = core.view_scale(view)
    cx, cy = core.view_center(view)
    shp = None
    try:
        if sub.startswith("Vertex"):
            shp = view.getVertexByIndex(int(sub[6:]))
        elif sub.startswith("Edge"):
            shp = view.getEdgeByIndex(int(sub[4:]))
    except Exception:
        return None
    if shp is None:
        return None

    def to3d(p):
        return core.page_to_model(view, cx + p.x * s, cy + p.y * s)
    if shp.ShapeType == "Vertex":
        return {"kind": "V", "pts": [to3d(shp.Point)]}
    ends = [to3d(v.Point) for v in shp.Vertexes]
    curve = shp.Curve
    if "Circle" in curve.TypeId:
        return {"kind": "C", "pts": ends, "centre": to3d(curve.Center), "r": curve.Radius}
    straight = len(ends) == 2 and abs(shp.Vertexes[0].Point.distanceToPoint(
        shp.Vertexes[1].Point) - shp.Length) < TOL
    return {"kind": "L" if straight else "E", "pts": ends, "len": shp.Length}


NEAR = 0.05      # mm: DrawingKit's and TechDraw's centring can differ by hundredths


def _d(a, b):
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


def _vertex_at(view, p3d):
    """The new view's vertex where a 3D point is drawn (the nearest one
    within NEAR), or None."""
    from . import dimrefs
    lx, ly = core.model_to_local(view, p3d)
    best = None
    for i, v in dimrefs._all(view, "Vertex"):
        d = _d((v.Point.x, v.Point.y), (lx, ly))
        if d < NEAR and (best is None or d < best[0]):
            best = (d, i)
    return "Vertex%d" % best[1] if best else None


def _edge_like(view, info):
    """The new view's edge drawn where the old one was, or None."""
    from . import dimrefs
    ends = sorted(core.model_to_local(view, p) for p in info["pts"])
    centre = core.model_to_local(view, info["centre"]) if info["kind"] == "C" else None
    best = None
    for i, e in dimrefs._all(view, "Edge"):
        try:
            got = sorted((v.Point.x, v.Point.y) for v in e.Vertexes)
            circle = "Circle" in e.Curve.TypeId
        except Exception:
            continue
        if (info["kind"] == "C") != circle or len(got) != len(ends):
            continue
        if circle:
            c = (e.Curve.Center.x, e.Curve.Center.y)
            if abs(e.Curve.Radius - info["r"]) > NEAR or _d(c, centre) > NEAR:
                continue
        err = max([_d(a, b) for a, b in zip(got, ends)] or [0.0])
        if err < NEAR and (best is None or err < best[0]):
            best = (err, i)
    return "Edge%d" % best[1] if best else None


def _crosses_break(view, info):
    """A straight edge that the break shortens."""
    if info["kind"] != "L":
        return False
    a, b = [core.model_to_local(view, p) for p in info["pts"]]
    drawn = ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5
    return abs(drawn - info["len"]) > NEAR


def _plan_refs(old, dims):
    """What each dimension on the old view points at, in 3D."""
    out = []
    for dim in dims:
        refs = []
        for obj, subs in dim.References2D:
            for sub in (subs if isinstance(subs, (list, tuple)) else [subs]):
                if obj is old:
                    refs.append(("old", _element_points(old, sub)))
                else:
                    refs.append(("keep", (obj, sub)))
        out.append((dim, refs))
    return out


def _apply_refs(new, plan):
    """Point the dimensions at the new view. Returns the ones that couldn't
    be kept (what they measured is in the part taken out)."""
    lost = []
    for dim, refs in plan:
        out, ok = [], True
        olds = [r for k, r in refs if k == "old"]
        for kind, r in refs:
            if kind == "keep":
                out.append(r)
                continue
            if r is None:
                ok = False
                break
            if r["kind"] == "V":
                hit = _vertex_at(new, r["pts"][0])
                if hit is None:
                    ok = False
                    break
                out.append((new, hit))
            elif len(olds) == 1 and r["kind"] == "L" and _crosses_break(new, r):
                # one edge across the break: measure between its two ends
                hits = [_vertex_at(new, p) for p in r["pts"]]
                if None in hits:
                    ok = False
                    break
                out += [(new, h) for h in hits]
            else:
                hit = _edge_like(new, r)
                if hit is None:
                    ok = False
                    break
                out.append((new, hit))
        if ok:
            dim.References2D = out
        else:
            lost.append(dim)
    return lost


def _local_of(view, local):
    """3D point of an unscaled view-local point (y up)."""
    s = core.view_scale(view)
    cx, cy = core.view_center(view)
    return core.page_to_model(view, cx + local[0] * s, cy + local[1] * s)


def _relink(old, new, plan, anchors):
    """Everything that pointed at the old view points at the new one."""
    lost = _apply_refs(new, plan)
    dims = set(d.Name for d, _r in plan)
    for o in list(old.InList):
        if o.Name in dims or o.isDerivedFrom("TechDraw::DrawPage") or \
                o.isDerivedFrom("TechDraw::DrawProjGroup"):
            continue
        for p in o.PropertiesList:
            t = o.getTypeIdOfProperty(p)
            try:
                if t == "App::PropertyLink" and getattr(o, p) is old:
                    setattr(o, p, new)
                elif t == "App::PropertyLinkList" and old in getattr(o, p):
                    setattr(o, p, [new if x is old else x for x in getattr(o, p)])
            except Exception:
                pass
    # annotation anchors are points in the view: where they are drawn now
    from . import annot
    for name, p3d in anchors:
        sym = new.Document.getObject(name)
        if sym is None:
            continue
        lx, ly = core.model_to_local(new, p3d)
        setattr(sym, annot.ANCHOR, App.Vector(lx, ly, 0))
    return lost


def _anchors(old):
    from . import annot
    out = []
    for o in old.InList:
        if annot.KIND in o.PropertiesList and getattr(o, annot.LINK, None) is old and \
                getattr(o, annot.ANCHOR_KIND, "") == "view":
            a = getattr(o, annot.ANCHOR)
            out.append((o.Name, _local_of(old, (a.x, a.y))))
    return out


def _dims_of(view):
    return [o for o in view.InList if o.isDerivedFrom("TechDraw::DrawViewDimension")]


def _swap(page, old, broken):
    """A view of its own (broken or not) to take old's place."""
    plan = _plan_refs(old, _dims_of(old))
    anchors = _anchors(old)
    new = _new_view(page, old, broken)
    return new, (old, plan, anchors, old.Label)


def _keep(view):
    """An already broken view that gets another break: its dimensions are
    looked up again afterwards (TechDraw numbers the edges afresh)."""
    return view, (view, _plan_refs(view, _dims_of(view)), _anchors(view), view.Label)


def _drop(page, objs):
    doc = page.Document
    for d in objs:
        try:
            page.removeView(d)
        except Exception:
            pass
        try:
            doc.removeObject(d.Name)
        except Exception:
            pass


def _finish(page, new, pending, grouped):
    """Point everything at the new view; the old one goes (a group's views
    go with their group)."""
    old, plan, anchors, label = pending
    lost = _relink(old, new, plan, anchors) if old is not new else _apply_again(new, plan, anchors)
    if old is not new and not grouped:
        _drop(page, [old])
        new.Label = label
    _drop(page, lost)
    return lost


def _apply_again(view, plan, anchors):
    lost = _apply_refs(view, plan)
    from . import annot
    for name, p3d in anchors:
        sym = view.Document.getObject(name)
        if sym is not None:
            lx, ly = core.model_to_local(view, p3d)
            setattr(sym, annot.ANCHOR, App.Vector(lx, ly, 0))
    return lost


# ---------------------------------------------------------------------------
# the command's work
# ---------------------------------------------------------------------------
def add_break(page, view, p1, p2, gap=None):
    """Take out the stretch between page points p1 and p2 of ``view`` (and
    of the views lined up with it). Returns (broken views, dimensions that
    had to go, every view made or redrawn)."""
    if not can_break(view):
        raise ValueError("Pick a view of the part itself (not a section or detail)")
    doc = page.Document
    r, t1, t2 = removal(view, p1, p2)
    s = core.view_scale(view)
    if (t2 - t1) * s < 2.0:
        raise ValueError("Click two points further apart: that's what is taken out")
    shape = core.source_shape(list(view.Source))
    bb = shape.BoundBox
    lo = min(App.Vector(x, y, z).dot(r) for x in (bb.XMin, bb.XMax)
             for y in (bb.YMin, bb.YMax) for z in (bb.ZMin, bb.ZMax))
    hi = max(App.Vector(x, y, z).dot(r) for x in (bb.XMin, bb.XMax)
             for y in (bb.YMin, bb.YMax) for z in (bb.ZMin, bb.ZMax))
    t1, t2 = max(t1, lo + TOL), min(t2, hi - TOL)
    if t2 - t1 < TOL:
        raise ValueError("The break has to be across the part")
    # which views: this one, and the views of the same group lined up with it
    targets = [view]
    group = core.parent_group(view) if view.isDerivedFrom("TechDraw::DrawProjGroupItem") else None
    items = []
    if group is not None:
        items = [v for v in group.Views if v.isDerivedFrom("TechDraw::DrawViewPart")]
        targets += [v for v in items if v is not view and breaks_along(v, r)]
    else:
        targets += lined_up(page, view, r)
    broken, pending = [], []
    main = None
    if group is not None:
        # the group's views become views of their own, in the same places
        try:
            group.AutoDistribute = False
        except Exception:
            pass
        doc.recompute()
        for v in items:
            new, pend = _swap(page, v, v in targets)
            pending.append((new, pend))
            if v is view:
                main = new
            if v in targets:
                broken.append(new)
    else:
        for v in targets:
            if v.isDerivedFrom("TechDraw::DrawBrokenView"):
                pending.append(_keep(v))
                broken.append(v)
            else:
                new, pend = _swap(page, v, True)
                pending.append((new, pend))
                broken.append(new)
    from . import gears
    before = tuple(gears._edge_count(v) for v in broken)
    for bv in broken:
        sk = _sketch(bv, r, t1, t2)
        bv.Breaks = list(bv.Breaks) + [sk]
        if gap is not None:
            bv.Gap = gap / core.view_scale(bv)
    doc.recompute()
    # in the GUI TechDraw draws in the background: the dimensions can only
    # be found again on what it has drawn
    new_views = [new for new, _p in pending]
    gears._wait_drawn(new_views, None if group is not None or any(
        p[0] is not n for n, p in pending) else before)
    lost = []
    for new, pend in pending:
        lost += _finish(page, new, pend, group is not None)
    if group is not None:
        labels = [(new, pend[3]) for new, pend in pending]
        names = [pend[0].Name for _new, pend in pending]
        # the group first, then its views (TechDraw warns if the anchor
        # view goes while the group still points at it)
        _drop(page, [group])
        _drop(page, [doc.getObject(n) for n in names if doc.getObject(n) is not None])
        for new, label in labels:
            new.Label = label
    main = main or broken[0]
    _close_up(page, main, r, ((t2 - t1) - float(main.Gap)) * core.view_scale(main), broken)
    doc.recompute()
    return broken, lost, [n for n, _p in pending]


def remove_breaks(view):
    """Draw a broken view whole again (its break sketches go)."""
    doc = view.Document
    for sk in list(view.Breaks):
        view.Breaks = [b for b in view.Breaks if b is not sk]
        if LINES_OF in sk.PropertiesList:
            doc.removeObject(sk.Name)
    doc.recompute()
