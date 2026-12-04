# SPDX-License-Identifier: LGPL-2.1-or-later
"""Exploded views of an assembly (ISO 128 / ASME Y14.24 practice).

The parts are moved apart along one axis, in the order they go together:
a part sitting over another is lifted clear of it, the nearest first, so a
washer comes off before the bolt through it and a nut drops below the
plate. The view draws a hidden container of links to the assembly's parts
(one per parts-list item; a sub-assembly with a part number moves as one),
each placed where it is moved to, so the view follows the model, and its
balloons give the same item numbers as the parts list. Thin chain lines
(trail lines) show the way each part goes.
"""

import json

import FreeCAD as App

from . import core

EXPLODED_OF = "DrawingKitExplodedOf"   # on a link: the part it stands for
SETTINGS = "DrawingKitExplode"          # on the container: axis, spread, moves by hand
FROM = "DrawingKitExplodedFrom"         # on the container: the assembly
TRAILS = "DrawingKitTrails"             # on the view: the trail lines' tags
TRAIL_STYLE = 4                         # dash-dot, as centre lines
TRAIL_WEIGHT = 0.18
ISO_DIRECTION = (App.Vector(1, -1, 1), App.Vector(1, 1, 0))


def parts_of(asm):
    """The assembly's parts as its parts list counts them (a sub-assembly
    with a part number is one)."""
    from . import drafting
    return drafting._leaf_parts([asm])


def _frame(axis):
    """Rotation taking ``axis`` to +Z (for measuring along and across it)."""
    return App.Rotation(App.Vector(axis), App.Vector(0, 0, 1))


def _boxes(shapes, axis):
    """[(lo, hi, (x0, y0, x1, y1))]: each shape along the axis and its
    footprint across it."""
    m = _frame(axis).toMatrix()
    out = []
    for s in shapes:
        c = s.copy()
        c.transformShape(m)
        bb = c.BoundBox
        out.append((bb.ZMin, bb.ZMax, (bb.XMin, bb.YMin, bb.XMax, bb.YMax)))
    return out


def _quantize(v):
    v = App.Vector(v)
    v.normalize()
    for a in (App.Vector(1, 0, 0), App.Vector(0, 1, 0), App.Vector(0, 0, 1)):
        if abs(abs(v.dot(a)) - 1.0) < 1e-3:
            return a
    if v.x < -1e-9 or (abs(v.x) < 1e-9 and (v.y < -1e-9 or (abs(v.y) < 1e-9 and v.z < 0))):
        v = -v
    return v


def auto_axis(shapes):
    """The way to pull the parts apart: the axis most of the round parts
    (bolts, pins, shafts, bushes) share; else the assembly's thinnest
    direction (parts stacked on a plate)."""
    from . import hatching
    votes = []
    for s in shapes:
        try:
            ax = hatching.part_axis(s)
        except Exception:
            ax = None
        if ax is None or not any(f.Surface.TypeId == "Part::GeomCylinder" for f in s.Faces):
            continue
        ax = _quantize(ax)
        for v in votes:
            if abs(abs(v[0].dot(ax)) - 1.0) < 1e-3:
                v[1] += 1
                break
        else:
            votes.append([ax, 1])
    if votes:
        return max(votes, key=lambda v: v[1])[0]
    import Part
    bb = Part.makeCompound(list(shapes)).BoundBox
    dims = [(bb.XLength, App.Vector(1, 0, 0)), (bb.YLength, App.Vector(0, 1, 0)),
            (bb.ZLength, App.Vector(0, 0, 1))]
    return min(dims, key=lambda t: t[0])[1]


def _mass_centre(shape):
    total, acc = 0.0, App.Vector()
    for s in shape.Solids:
        v = s.Volume
        total += v
        acc += App.Vector(s.CenterOfMass) * v
    return acc * (1.0 / total) if total > 1e-12 else App.Vector(shape.BoundBox.Center)


def _overlap(a, b, tol):
    return a[0] < b[2] - tol and b[0] < a[2] - tol and a[1] < b[3] - tol and b[1] < a[3] - tol


def plan(shapes, axis, spread=1.0, base=None):
    """How far along ``axis`` each shape moves: [distance]. The biggest
    part (or ``base``, an index) stays; the parts on each side of it are
    lifted clear of the ones they sit over, the nearest first, with a gap
    of ``spread`` times a fifth of the assembly's length between them."""
    boxes = _boxes(shapes, axis)
    n = len(shapes)
    if n == 0:
        return []
    if base is None:
        base = max(range(n), key=lambda i: shapes[i].Volume)
    length = max(b[1] for b in boxes) - min(b[0] for b in boxes)
    width = max(max(b[2][2] - b[2][0], b[2][3] - b[2][1]) for b in boxes)
    gap = max(spread * 0.2 * max(length, 0.25 * width), 1e-3)
    tol = 1e-3 * max(width, 1.0)
    # which side a part comes off: where its weight is (a bolt's head side,
    # though its box's middle may lie below the plate's)
    cms = [_mass_centre(s).dot(axis) for s in shapes]
    bc = cms[base]
    out = [0.0] * n
    up = [i for i in range(n) if i != base and cms[i] >= bc - 1e-9]
    down = [i for i in range(n) if i != base and i not in up]
    # upwards: the lowest-topped first (a washer before the bolt through it)
    placed = [(boxes[base][2], boxes[base][1])]
    for i in sorted(up, key=lambda i: (boxes[i][1], boxes[i][0])):
        lo, hi, fp = boxes[i]
        need = 0.0
        for q, top in placed:
            if _overlap(fp, q, tol):
                need = max(need, top + gap - lo)
        out[i] = need
        placed.append((fp, hi + need))
    placed = [(boxes[base][2], boxes[base][0])]
    for i in sorted(down, key=lambda i: (-boxes[i][0], -boxes[i][1])):
        lo, hi, fp = boxes[i]
        need = 0.0
        for q, bottom in placed:
            if _overlap(fp, q, tol):
                need = max(need, hi - (bottom - gap))
        out[i] = -need
        placed.append((fp, lo - need))
    return out


# ---------------------------------------------------------------------------
# The container of moved parts
# ---------------------------------------------------------------------------
def settings(container):
    try:
        return json.loads(getattr(container, SETTINGS, "") or "{}")
    except ValueError:
        return {}


def _store(container, st):
    setattr(container, SETTINGS, json.dumps(st))


GROUP = "DrawingKitExplodedGroup"       # on the view: the container


def is_exploded(view):
    return container_of(view) is not None


def container_of(view):
    c = getattr(view, GROUP, None)
    return c if c is not None and SETTINGS in getattr(c, "PropertiesList", []) else None


def original(obj):
    """The part a link of an exploded view stands for (itself otherwise)."""
    return getattr(obj, EXPLODED_OF, None) or obj


def _place_link(link, part, offset):
    """Put the link where the part is, moved by ``offset``."""
    import Part
    want = core.shape_of(part)
    target = want.BoundBox.Center + offset
    try:
        link.Placement = App.Placement(offset, App.Rotation()).multiply(part.getGlobalPlacement())
    except Exception:
        link.Placement = App.Placement(offset, App.Rotation())
    link.recompute()
    try:
        got = Part.getShape(link).BoundBox.Center
    except Exception:
        return
    miss = target - got
    if miss.Length > 1e-7:
        pl = link.Placement
        link.Placement = App.Placement(pl.Base + miss, pl.Rotation)
        link.recompute()


def build(asm, axis=None, spread=1.0, moves=None, container=None):
    """The hidden container of moved parts for ``asm`` (made, or brought up
    to date when given). ``axis`` None picks one (auto_axis); ``moves``
    {part name: (x, y, z)} adds a move by hand to a part. Returns it."""
    doc = asm.Document
    parts = parts_of(asm)
    if len(parts) < 2:
        raise ValueError("%s has fewer than two parts: nothing to explode" % asm.Label)
    shapes = [core.shape_of(p) for p in parts]
    if axis is None:
        axis = auto_axis(shapes)
    axis = App.Vector(axis)
    axis.normalize()
    dists = plan(shapes, axis, spread)
    moves = dict(moves or {})
    if container is None:
        # a plain group: an App::Part pulls whatever its links point at
        # into itself, out of the assembly
        container = doc.addObject("App::DocumentObjectGroup", "Exploded")
        container.Label = "Exploded %s" % asm.Label
        container.addProperty("App::PropertyLinkGlobal", FROM, "DrawingKit",
                              "The assembly this exploded view is of")
        container.addProperty("App::PropertyString", SETTINGS, "DrawingKit",
                              "How the parts are moved apart")
        container.setEditorMode(SETTINGS, 2)
        setattr(container, FROM, asm)
    links = {getattr(l, EXPLODED_OF).Name: l for l in container.Group
             if getattr(l, EXPLODED_OF, None) is not None}
    keep = []
    for p, dist in zip(parts, dists):
        link = links.pop(p.Name, None)
        if link is None:
            link = doc.addObject("App::Link", "ExplodedPart")
            link.addProperty("App::PropertyLinkGlobal", EXPLODED_OF, "DrawingKit",
                             "The part this stands for in the exploded view")
            setattr(link, EXPLODED_OF, p)
            link.LinkedObject = p
            container.addObject(link)
        link.Label = p.Label
        extra = App.Vector(*moves.get(p.Name, (0.0, 0.0, 0.0)))
        _place_link(link, p, axis * dist + extra)
        keep.append(link)
    for gone in links.values():          # parts taken out of the assembly
        try:
            container.removeObject(gone)
            doc.removeObject(gone.Name)
        except Exception:
            pass
    # the parts list's order: links in the assembly's order
    try:
        container.Group = keep
    except Exception:
        pass
    _store(container, {"axis": [axis.x, axis.y, axis.z], "spread": float(spread),
                       "moves": {k: list(v) for k, v in moves.items()},
                       "dists": {p.Name: d for p, d in zip(parts, dists)}})
    _hide(container)
    return container


def _hide(container):
    for o in [container] + list(container.Group):
        vo = getattr(o, "ViewObject", None)
        if vo is not None:
            try:
                vo.Visibility = False
            except Exception:
                pass


def offsets(container):
    """{part name: total move (Vector)} as the container holds them."""
    st = settings(container)
    ax = App.Vector(*st.get("axis", (0, 0, 1)))
    out = {}
    for name, d in st.get("dists", {}).items():
        out[name] = ax * d + App.Vector(*st.get("moves", {}).get(name, (0, 0, 0)))
    return out


# ---------------------------------------------------------------------------
# The view
# ---------------------------------------------------------------------------
def view_scale_for(page, shape, direction, xdirection):
    """The largest standard scale (not above the sheet's) at which the
    exploded view fits the biggest free space left on the sheet; with the
    sheet empty, the scale for a first view."""
    w, h = core.projected_extent(shape, direction, xdirection)
    room = free_space(page)
    share = 1.0
    if room is None:
        # alone on the sheet: most of the biggest free area, leaving room
        # for the balloons round it
        regs = core.page_regions(page)
        if not regs:
            return float(page.Scale) or 1.0
        room = max(regs, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))
        share = 0.75
    rw, rh = (room[2] - room[0]) * share, (room[3] - room[1]) * share
    group, extras = core.page_content(page)
    top = float(page.Scale) if (group is not None or extras) else max(
        core.scale_value(r) for r in core.STANDARD_SCALES)
    best = None
    for r in core.STANDARD_SCALES:
        s = core.scale_value(r)
        if s <= top + 1e-12 and w * s <= rw and h * s <= rh and (best is None or s > best):
            best = s
    return best or min(core.scale_value(r) for r in core.STANDARD_SCALES)


def free_space(page, pad=8.0):
    """The biggest rectangle of the drawing area clear of the views, tables
    and title block, or None on an empty sheet."""
    blockers = []
    for v in core.part_views(page):
        try:
            blockers.append(core.view_box(v))
        except Exception:
            pass
    if not blockers:
        return None
    w, h = core.page_size(page)
    frame, title = core.drawing_area(getattr(page.Template, "Template", "") or "", w, h)
    blockers = [(b[0] - pad, b[1] - pad, b[2] + pad, b[3] + pad) for b in blockers]
    blockers += core.table_boxes(page) + ([title] if title else [])
    rects = core.empty_rects(frame, blockers)
    return rects[0] if rects else None


def add_exploded_view(page, asm, at=None, scale=None, axis=None, spread=1.0, trails=True,
                      direction=None):
    """An isometric (or ``direction`` = (view direction, x direction))
    view of ``asm`` exploded: its parts moved apart along ``axis`` (None:
    picked). Placed at page point ``at`` (default: the biggest free space)
    at ``scale`` (default: the largest standard scale that fits there).
    Returns the view."""
    container = build(asm, axis=axis, spread=spread)
    page.Document.recompute()
    d, x = direction or ISO_DIRECTION
    links = list(container.Group)
    shape = core.source_shape(links)
    group, extras = core.page_content(page)
    alone = group is None and not extras
    if scale is None:
        scale = view_scale_for(page, shape, d, x)
    if at is None:
        room = free_space(page)
        if room is None:
            regs = core.page_regions(page)
            room = max(regs, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))
        at = ((room[0] + room[2]) / 2.0, (room[1] + room[3]) / 2.0)
    doc = page.Document
    # a view of its own (never the start of a projection group)
    view = doc.addObject("TechDraw::DrawViewPart", "Exploded")
    page.addView(view)
    view.Source = links
    view.Direction = d
    view.XDirection = x
    if alone:
        # the sheet's scale is this view's
        page.Scale = scale
        view.ScaleType = "Page"
        core.set_title_block_scale(page, scale)
        try:
            core.fill_title_block(page, asm)
        except Exception:
            pass
    else:
        view.ScaleType = "Custom"
    view.Scale = scale
    view.X, view.Y = float(at[0]), float(at[1])
    view.Label = "Exploded view"
    if not alone and abs(scale - float(page.Scale)) > 1e-9:
        try:
            st = core.scale_text(scale).replace(":", " : ")
            from . import standards
            view.Caption = ("SCALE %s" if standards.current() == "ASME" else "(%s)") % st
        except Exception:
            pass
    view.addProperty("App::PropertyLink", GROUP, "DrawingKit",
                     "The hidden group of moved parts this exploded view draws")
    view.setEditorMode(GROUP, 2)
    setattr(view, GROUP, container)
    if trails:
        view.addProperty("App::PropertyString", TRAILS, "DrawingKit",
                         "Trail lines DrawingKit draws (the way each part goes)")
        view.setEditorMode(TRAILS, 2)
        setattr(view, TRAILS, "[]")
        page.Document.recompute()
        draw_trails(view)
    return view


def trail_segments(view):
    """[((x0, y0), (x1, y1))] in the view's unscaled coordinates (Y up):
    for each part moved, a line from where it sat to where it went, along
    the middle of its footprint, from its leading end."""
    container = container_of(view)
    if container is None:
        return []
    st = settings(container)
    ax = App.Vector(*st.get("axis", (0, 0, 1)))
    shape = core.source_shape(view.Source)
    rot = _frame(ax)
    inv = rot.inverted()
    segs = []
    moved = offsets(container)
    for link in container.Group:
        part = getattr(link, EXPLODED_OF, None)
        if part is None:
            continue
        total = moved.get(part.Name, App.Vector())
        if total.Length < 1e-6:
            continue
        d = total.dot(ax)
        s = core.shape_of(part)
        if s is None:
            continue
        (lo, hi, fp), = _boxes([s], ax)
        cx, cy = (fp[0] + fp[2]) / 2.0, (fp[1] + fp[3]) / 2.0
        # from its leading end where it sat (its middle for a move across)
        z = lo if d > 1e-6 else (hi if d < -1e-6 else (lo + hi) / 2.0)
        start = inv.multVec(App.Vector(cx, cy, z))
        end = start + total
        a = core.model_to_local(view, start, shape)
        b = core.model_to_local(view, end, shape)
        if abs(a[0] - b[0]) > 1e-6 or abs(a[1] - b[1]) > 1e-6:
            segs.append((a, b))
    return segs


def draw_trails(view):
    """Draw (again) the view's trail lines. Returns how many."""
    if TRAILS not in view.PropertiesList:
        return 0
    for tag in json.loads(getattr(view, TRAILS, "") or "[]"):
        try:
            view.removeCosmeticEdge(tag)
        except Exception:
            pass
    tags = []
    for (x0, y0), (x1, y1) in trail_segments(view):
        tag = view.makeCosmeticLine(App.Vector(x0, y0, 0), App.Vector(x1, y1, 0),
                                    TRAIL_STYLE, TRAIL_WEIGHT)
        if tag:
            tags.append(tag)
    remap = core.fix_line_types(view, tags)
    tags = [remap.get(t, t) for t in tags]
    setattr(view, TRAILS, json.dumps(tags))
    view.touch()
    return len(tags)


def update(view, axis=None, spread=None, moves=None):
    """Explode the view's assembly again (after the model changed, or with
    a new axis, spread or moves). Returns the view."""
    container = container_of(view)
    if container is None:
        raise ValueError("%s is not an exploded view" % view.Label)
    st = settings(container)
    asm = getattr(container, FROM, None)
    if asm is None:
        raise ValueError("The assembly of %s is gone" % view.Label)
    build(asm, axis=axis if axis is not None else App.Vector(*st.get("axis", (0, 0, 1))),
          spread=spread if spread is not None else st.get("spread", 1.0),
          moves=moves if moves is not None else st.get("moves", {}), container=container)
    view.Source = list(container.Group)
    view.touch()
    view.Document.recompute()
    draw_trails(view)
    return view


def move_part(view, part, delta):
    """Move one part of an exploded view by hand by ``delta`` (3D vector,
    added to any move it had)."""
    container = container_of(view)
    if container is None:
        raise ValueError("%s is not an exploded view" % view.Label)
    part = original(part)
    moves = settings(container).get("moves", {})
    old = App.Vector(*moves.get(part.Name, (0, 0, 0)))
    new = old + App.Vector(delta)
    moves[part.Name] = [new.x, new.y, new.z]
    return update(view, moves=moves)


# ---------------------------------------------------------------------------
# Moving a part with the mouse
# ---------------------------------------------------------------------------
PICK_TOL = 2.5          # paper mm the line of sight may pass from a part


def part_under(view, x, y):
    """The part (its link in the hidden container) of an exploded view under
    page point (x, y), the one nearest the viewer; None if none."""
    from . import drafting
    if container_of(view) is None:
        return None
    try:
        _item, obj = drafting.part_at(view, x, y, tol=PICK_TOL / core.view_scale(view))
    except Exception:
        return None
    return obj if obj is not None and getattr(obj, EXPLODED_OF, None) is not None else None


def drag_move(view, dx, dy):
    """The 3D move for a drag of (dx, dy) page mm: along the explode axis
    by as much as the drag goes along it as drawn; in the paper's plane
    when the axis points (nearly) at the viewer."""
    st = settings(container_of(view))
    ax = App.Vector(*st.get("axis", (0, 0, 1)))
    ax.normalize()
    _d, right, up = core.view_axes(view)
    s = core.view_scale(view)
    a0, a1 = ax.dot(right) * s, ax.dot(up) * s
    n2 = a0 * a0 + a1 * a1
    if n2 > (0.3 * s) ** 2:
        return ax * ((dx * a0 + dy * a1) / n2)
    return (right * dx + up * dy) * (1.0 / s)


def drawn_move(view, move):
    """(dx, dy) page mm a 3D move shows as in the view."""
    _d, right, up = core.view_axes(view)
    s = core.view_scale(view)
    return move.dot(right) * s, move.dot(up) * s


def part_outline(view, link):
    """Page box (x0, y0, x1, y1) round a part of an exploded view as drawn."""
    import Part
    from . import annot
    shape = core.source_shape(view.Source)
    bb = Part.getShape(link).BoundBox
    pts = [annot.view_point(view, core.model_to_local(view, App.Vector(x, y, z), shape))
           for x in (bb.XMin, bb.XMax) for y in (bb.YMin, bb.YMax) for z in (bb.ZMin, bb.ZMax)]
    return (min(p[0] for p in pts), min(p[1] for p in pts),
            max(p[0] for p in pts), max(p[1] for p in pts))


def drag_part(view, link, move):
    """Move one part of an exploded view by ``move`` (3D) as a drag does:
    the rest of the sheet stays where it was. TechDraw centres a view on
    its parts' box, so moving one part would shift the whole drawing: the
    view is put back, and the balloons, dimension texts and DrawingKit
    symbols on it with it. Balloons and symbols pointing at the part go
    with the part. Returns the view."""
    import Part
    from . import annot, drafting
    container = container_of(view)
    if container is None:
        raise ValueError("%s is not an exploded view" % view.Label)
    page = view.findParentPage() if hasattr(view, "findParentPage") else None
    fixed = next((l for l in container.Group if not core.same(l, link)), None)
    if fixed is None:
        return move_part(view, link, move)
    q = Part.getShape(fixed).BoundBox.Center
    before = annot.view_point(view, core.model_to_local(view, q))
    s = core.view_scale(view)
    cx, cy = core.view_center(view)
    views = list(page.Views) if page is not None else []
    items = drafting.bom_items(view.Source)
    shapes = drafting.seen_shapes(view, items)

    def on_part(px, py):
        try:
            _it, o = drafting.part_at(view, px, py, items, shapes)
        except Exception:
            return False
        return o is not None and core.same(o, link)

    balloons = [b for b in views if b.isDerivedFrom("TechDraw::DrawViewBalloon")
                and core.same(getattr(b, "SourceView", None), view)]
    with_part = set(b.Name for b in balloons
                    if on_part(cx + float(b.OriginX) * s, cy + float(b.OriginY) * s))
    symbols = [o for o in views if annot.is_annotation(o)
               and getattr(o, annot.ANCHOR_KIND, "") == "view"
               and core.same(getattr(o, annot.LINK, None), view)]
    for o in symbols:
        a = getattr(o, annot.ANCHOR)
        if on_part(*annot.view_point(view, (a.x, a.y))):
            with_part.add(o.Name)
    dimensions = [d for d in views if d.isDerivedFrom("TechDraw::DrawViewDimension")
                  and d.References2D and core.same(d.References2D[0][0], view)]

    move_part(view, link, move)

    after = annot.view_point(view, core.model_to_local(view, q))
    hx, hy = after[0] - before[0], after[1] - before[1]
    view.X, view.Y = float(view.X) - hx, float(view.Y) - hy
    mx, my = drawn_move(view, move)
    for b in balloons:
        fx, fy = (hx + mx, hy + my) if b.Name in with_part else (hx, hy)
        b.OriginX, b.OriginY = float(b.OriginX) + fx / s, float(b.OriginY) + fy / s
        b.X, b.Y = float(b.X) + fx / s, float(b.Y) + fy / s
    for o in symbols:
        fx, fy = (hx + mx, hy + my) if o.Name in with_part else (hx, hy)
        a = getattr(o, annot.ANCHOR)
        setattr(o, annot.ANCHOR, App.Vector(a.x + fx / s, a.y + fy / s, a.z))
    for d in dimensions:
        d.X, d.Y = float(d.X) + hx, float(d.Y) + hy
    view.Document.recompute()
    if page is not None:
        try:
            annot.refresh_page(page)        # symbols to their anchors, trail lines
        except Exception as e:
            App.Console.PrintWarning("DrawingKit exploded view: %s\n" % e)
    return view


def remove(view):
    """Delete an exploded view and its hidden container."""
    doc = view.Document
    container = container_of(view)
    doc.removeObject(view.Name)
    if container is not None:
        for o in list(container.Group):
            doc.removeObject(o.Name)
        doc.removeObject(container.Name)


def refresh_page(page):
    """Trail lines drawn again on the page's exploded views."""
    n = 0
    for v in core.part_views(page):
        if is_exploded(v) and TRAILS in v.PropertiesList:
            try:
                n += draw_trails(v)
            except Exception as e:
                App.Console.PrintWarning("DrawingKit trail lines: %s\n" % e)
    return n
