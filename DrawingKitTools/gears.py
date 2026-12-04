# SPDX-License-Identifier: LGPL-2.1-or-later
"""Simplified gear views (ISO 2203 / ASME Y14.7.1 practice).

A gear seen from the side drew every tooth flank: correct, but a dense
block of lines. Drawn the usual way, its views show the outline at the tip
diameter with the pitch line (side views) or pitch circle (end views) as a
thin chain line; the teeth are left to the gear data table.

The view draws a stand-in of the part with the tooth spaces filled to the
tip diameter (a hidden object kept beside it, made again when the gear
changes); the pitch lines are cosmetic lines. ``simplify(view, False)``
puts the full teeth back.
"""

import math

import FreeCAD as App

GEAR_OF = "DrawingKitGearOf"        # on the stand-in: the gear it stands for
LINES = "DrawingKitGearLines"       # on a view: its pitch line tags
LINE_KEYS = "DrawingKitGearLineKeys"
MIN_FLANKS = 12                     # faces round the axis before it counts as a gear


def _gear_feature(obj):
    """The involute gear profile behind ``obj`` (FreeCAD's PartDesign
    InvoluteGear and the like: NumberOfTeeth and Modules), or None."""
    seen = set()
    todo = [obj]
    while todo:
        o = todo.pop()
        if o is None or o.Name in seen:
            continue
        seen.add(o.Name)
        if "NumberOfTeeth" in o.PropertiesList and "Modules" in o.PropertiesList:
            return o
        todo.extend(getattr(o, "OutList", []) or [])
        todo.extend(getattr(o, "Group", []) or [])
    return None


def gear_info(obj):
    """{centre, axis, tip_r, root_r, pitch_r, t0, t1, teeth} of a spur or
    helical gear (``obj`` a part or a shape), or None if it isn't one.

    The axis is the normal of the biggest flat faces, through the centre of
    mass; the teeth are the faces neither flat nor round about the axis."""
    shape = obj if hasattr(obj, "Faces") else getattr(obj, "Shape", None)
    if shape is None or shape.isNull() or len(shape.Solids) != 1:
        return None             # one part (an assembly is drawn as it is)
    area = {}
    for f in shape.Faces:
        if f.Surface.TypeId == "Part::GeomPlane":
            n = App.Vector(f.Surface.Axis)
            n.normalize()
            if n.x < -1e-9 or (abs(n.x) < 1e-9 and (n.y < -1e-9 or (abs(n.y) < 1e-9 and n.z < 0))):
                n = -n
            key = (round(n.x, 4), round(n.y, 4), round(n.z, 4))
            area[key] = area.get(key, 0.0) + f.Area
    if not area:
        return None
    axis = App.Vector(*max(area, key=area.get))
    axis.normalize()

    def along(f):
        # cylinders about a line parallel to the axis: bore, tooth tips and
        # roots, a keyway's corners - not the flanks; and cones, spheres and
        # tori turned about it: the chamfers and fillets of a shaft the
        # teeth were cut on
        s = f.Surface
        if s.TypeId not in ("Part::GeomCylinder", "Part::GeomCone", "Part::GeomSphere",
                            "Part::GeomToroid"):
            return False
        if s.TypeId == "Part::GeomSphere":
            return True
        a = App.Vector(s.Axis)
        a.normalize()
        return abs(abs(a.dot(axis)) - 1.0) < 1e-6

    flanks = [f for f in shape.Faces if f.Surface.TypeId != "Part::GeomPlane" and not along(f)]
    if len(flanks) < MIN_FLANKS:
        return None
    pts = [v.Point for f in flanks for v in f.Vertexes]
    if not pts:
        return None
    # the teeth sit evenly round the axis: their middle is on it (a keyway
    # would pull the centre of mass off)
    centre = App.Vector()
    for p in pts:
        centre += App.Vector(p)
    centre = centre * (1.0 / len(pts))

    def radial(p):
        v = App.Vector(p) - centre
        return (v - axis * v.dot(axis)).Length
    rs = [radial(p) for p in pts]
    root_r = min(rs)
    ts = [(App.Vector(p) - centre).dot(axis) for p in pts]
    t0, t1 = min(ts), max(ts)
    # the tips along the teeth only: a collar on the shaft may be bigger
    tip_r = max([radial(v.Point) for v in shape.Vertexes
                 if t0 - 1e-6 <= (App.Vector(v.Point) - centre).dot(axis) <= t1 + 1e-6] or [0.0])
    # the root arcs between the teeth (round about the axis) can lie below
    # the flanks' lowest points
    depth = tip_r - root_r
    for f in shape.Faces:
        s = f.Surface
        if s.TypeId != "Part::GeomCylinder" or not along(f):
            continue
        if radial(s.Center) > 1e-3 or not (root_r - depth < s.Radius < root_r):
            continue
        if any(t0 - 1e-6 <= (App.Vector(v.Point) - centre).dot(axis) <= t1 + 1e-6 for v in f.Vertexes):
            root_r = s.Radius
    if tip_r - root_r < 1e-3 or t1 - t0 < 1e-3 or root_r < 0.5 * tip_r:
        return None             # teeth are a thin ring round the axis
    # and they go all the way round: as many flank points on each side
    side = axis.cross(App.Vector(1, 0, 0))
    if side.Length < 1e-6:
        side = axis.cross(App.Vector(0, 1, 0))
    side.normalize()
    pos = sum(1 for p in pts if (App.Vector(p) - centre).dot(side) > 0)
    if abs(pos - (len(pts) - pos)) > 0.2 * len(pts):
        return None
    teeth = None
    feat = _gear_feature(obj) if not hasattr(obj, "Faces") else None
    pitch_r = None
    if feat is not None:
        try:
            m = float(getattr(feat.Modules, "Value", feat.Modules))
            teeth = int(feat.NumberOfTeeth)
            pitch_r = m * teeth / 2.0
        except Exception:
            pitch_r = None
    if pitch_r is None or not (root_r < pitch_r < tip_r):
        # standard proportions: addendum m, dedendum 1.25 m
        m = (tip_r - root_r) / 2.25
        pitch_r = tip_r - m
    return {"centre": centre, "axis": axis, "tip_r": tip_r, "root_r": root_r,
            "pitch_r": pitch_r, "t0": t0, "t1": t1, "teeth": teeth}


def simplified_shape(obj, info=None):
    """The part with its tooth spaces filled to the tip diameter."""
    import Part
    info = info or gear_info(obj)
    shape = obj.Shape
    c = info["centre"] + info["axis"] * info["t0"]
    h = info["t1"] - info["t0"]
    # a ring over the teeth only, from a little inside the root circle (the
    # flanks' lowest points sit a little above it): the bore, hub and the
    # like stay as they are
    inner = info["root_r"] - 0.5 * (info["tip_r"] - info["root_r"])
    ring = Part.makeCylinder(info["tip_r"], h, c, info["axis"]).cut(
        Part.makeCylinder(inner, h, c, info["axis"]))
    out = shape.fuse(ring)
    try:
        out = out.removeSplitter()
    except Exception:
        pass
    return out


def _view_owner(view):
    """The object whose Source the view uses: its projection group, or itself."""
    if view.isDerivedFrom("TechDraw::DrawProjGroupItem"):
        from . import core
        g = core.parent_group(view)
        if g is not None:
            return g
    return view


def _stand_in(doc, gear):
    from . import core
    for o in doc.Objects:
        if GEAR_OF in o.PropertiesList and core.same(getattr(o, GEAR_OF, None), gear):
            return o
    return None


def is_simplified(view):
    src = list(getattr(_view_owner(view), "Source", []) or [])
    return any(GEAR_OF in getattr(o, "PropertiesList", []) for o in src)


def simplify(view, on=True):
    """Draw the gear in ``view`` (and the views of its projection group)
    simplified, or with its teeth again (``on=False``). Returns the views
    changed (each gets its pitch line or circle)."""
    from . import core, dimrefs
    owner = _view_owner(view)
    doc = view.Document
    src = list(owner.Source)
    # the views' edges are numbered afresh: note what each dimension on
    # them points at, to put it back on the same edge afterwards
    names = {v.Name for v in _views_of(owner)}
    dims = [d for d in doc.Objects if d.isDerivedFrom("TechDraw::DrawViewDimension")
            and any(r[0] is not None and r[0].Name in names for r in (d.References2D or []))]
    views = _views_of(owner)
    _wait_drawn(views)                     # what the dimensions point at, as drawn now
    for d in dims:
        try:
            dimrefs.remember(d)
        except Exception:
            pass
    before = tuple(_edge_count(v) for v in views)
    if on:
        if is_simplified(view):
            return _views_of(owner)
        gears = [(o, gear_info(o)) for o in src]
        gears = [(o, i) for o, i in gears if i is not None]
        if not gears:
            raise ValueError("No gear in %s" % view.Label)
        new = []
        for o in src:
            hit = [i for g, i in gears if core.same(g, o)]
            if not hit:
                new.append(o)
                continue
            s = _stand_in(doc, o)
            if s is None:
                s = doc.addObject("Part::Feature", "GearSimplified")
                s.addProperty("App::PropertyLink", GEAR_OF, "DrawingKit",
                              "The gear this simplified shape stands for in drawings")
                setattr(s, GEAR_OF, o)
                s.Label = "%s (simplified)" % o.Label
            s.Shape = simplified_shape(o, hit[0])
            if App.GuiUp and getattr(s, "ViewObject", None) is not None:
                s.ViewObject.Visibility = False
            new.append(s)
        owner.Source = new
    else:
        owner.Source = [getattr(o, GEAR_OF, None) or o if GEAR_OF in getattr(o, "PropertiesList", [])
                        else o for o in src]
    doc.recompute()
    _wait_drawn(views, before)             # TechDraw draws in the background in the GUI
    try:
        dimrefs.repair(doc)
    except Exception as e:
        App.Console.PrintWarning("DrawingKit gear dimensions: %s\n" % e)
    for v in views:
        clear_lines(v)
        if on:
            add_pitch_lines(v)
    return views


def _edge_count(view):
    try:
        return len(view.getVisibleEdges()) + len(view.getHiddenEdges())
    except Exception:
        return 0


def _wait_drawn(views, before=None, timeout=20.0):
    """In the GUI TechDraw draws views in the background after a recompute:
    wait (handling events) until each is drawn - changed from ``before``
    if given - and has stayed the same a moment. Nothing to wait for
    without the GUI."""
    if not App.GuiUp or not views:
        return
    import time
    try:
        from PySide import QtWidgets
    except ImportError:
        return
    end = time.time() + timeout
    last, steady = None, 0
    while time.time() < end:
        QtWidgets.QApplication.processEvents()
        time.sleep(0.05)
        counts = tuple(_edge_count(v) for v in views)
        ready = all(counts) and (before is None or counts != before)
        steady = steady + 1 if (ready and counts == last) else 0
        last = counts
        if steady >= 4:
            return


def _views_of(owner):
    if owner.isDerivedFrom("TechDraw::DrawProjGroup"):
        return list(owner.Views)
    return [owner]


def refresh(view):
    """After the gear changed: its stand-in made again, pitch lines redrawn."""
    owner = _view_owner(view)
    for o in owner.Source:
        g = getattr(o, GEAR_OF, None) if GEAR_OF in getattr(o, "PropertiesList", []) else None
        if g is not None:
            info = gear_info(g)
            if info is not None:
                o.Shape = simplified_shape(g, info)
    view.Document.recompute()
    for v in _views_of(owner):
        clear_lines(v)
        add_pitch_lines(v)


def clear_lines(view):
    tags = list(getattr(view, LINES, []) or [])
    keys = set(getattr(view, LINE_KEYS, []) or [])
    from . import core
    for ce in list(getattr(view, "CosmeticEdges", []) or []):
        try:
            if ce.Tag in tags or core._mark_key(ce) in keys:
                view.removeCosmeticEdge(ce.Tag)
        except Exception:
            pass
    for p in (LINES, LINE_KEYS):
        if p in view.PropertiesList:
            setattr(view, p, [])


def pitch_geometry(view):
    """[('circle', (x, y), r)] or [('line', (x0, y0), (x1, y1)), ...] in
    the view's unscaled coordinates: the pitch circle seen end-on, the
    pitch lines seen from the side (a little past the face width)."""
    from . import core
    out = []
    shape = core.source_shape(view.Source)
    d, right, up = core.view_axes(view)
    s = core.view_scale(view)
    for o in view.Source:
        g = getattr(o, GEAR_OF, None) if GEAR_OF in getattr(o, "PropertiesList", []) else None
        if g is None:
            continue
        info = gear_info(g)
        if info is None:
            continue
        a, c, rp = info["axis"], info["centre"], info["pitch_r"]
        if abs(abs(a.dot(d)) - 1.0) < 1e-6:
            out.append(("circle", core.model_to_local(view, c, shape), rp))
        elif abs(a.dot(d)) < 1e-6:
            across = a.cross(d)
            across.normalize()
            over = core.OVERSHOOT / s
            for sign in (1, -1):
                p0 = c + a * (info["t0"] - over) + across * (sign * rp)
                p1 = c + a * (info["t1"] + over) + across * (sign * rp)
                out.append(("line", core.model_to_local(view, p0, shape),
                            core.model_to_local(view, p1, shape)))
    return out


def add_pitch_lines(view):
    """Pitch circle / lines as thin chain lines. Returns how many."""
    from . import core, lineweights
    weight = lineweights.centre_line()
    tags = []
    for item in pitch_geometry(view):
        if item[0] == "circle":
            (x, y), r = item[1], item[2]
            tag = view.makeCosmeticCircle(App.Vector(x, y, 0), r, core.CENTER_LINE_STYLE, weight)
        else:
            (x0, y0), (x1, y1) = item[1], item[2]
            tag = view.makeCosmeticLine(App.Vector(x0, y0, 0), App.Vector(x1, y1, 0),
                                        core.CENTER_LINE_STYLE, weight)
        if tag:
            tags.append(tag)
    remap = core.fix_line_types(view, tags)
    tags = [remap.get(t, t) for t in tags]
    for p, doc in ((LINES, "Pitch lines DrawingKit drew on this simplified gear"),
                   (LINE_KEYS, "Where they are (tags change on reopening)")):
        if p not in view.PropertiesList:
            view.addProperty("App::PropertyStringList", p, "DrawingKit", doc)
            view.setEditorMode(p, 2)
    keys = []
    for t in tags:
        try:
            keys.append(core._mark_key(view.getCosmeticEdge(t)))
        except Exception:
            pass
    setattr(view, LINES, tags)
    setattr(view, LINE_KEYS, keys)
    return len(tags)


def simplify_page(page, on=True):
    """Every view of a gear on the page. Returns the views changed."""
    from . import core
    done, owners = [], set()
    for v in core.part_views(page):
        owner = _view_owner(v)
        if owner.Name in owners:
            continue
        owners.add(owner.Name)
        try:
            if on and not any(gear_info(o) for o in owner.Source):
                continue
            if not on and not is_simplified(v):
                continue
            done += simplify(v, on)
        except Exception as e:
            App.Console.PrintWarning("DrawingKit gear %s: %s\n" % (v.Label, e))
    return done
