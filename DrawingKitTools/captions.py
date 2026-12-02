# SPDX-License-Identifier: LGPL-2.1-or-later
"""Section and detail captions that can move aside.

TechDraw writes a view's caption ('SECTION A-A', 'DETAIL B (2 : 1)')
centred under the view and gives no way to move it, so a dimension line
running down from a bore under the middle of a section goes through it.
DrawingKit can shift a caption sideways along the bottom of its view: the
caption is then a DrawingKit note attached to the view (TechDraw's own is
left empty) and its text is kept on the view, so the rest of DrawingKit
reads and writes it as before (text / set_text). clear_page slides each
caption off the dimension lines and texts crossing it, by as little as it
can, and back to the middle when nothing is in the way any more.
"""

import json

import FreeCAD as App

from . import core

TEXT = "DrawingKitCaption"          # on the view: the caption's text while it is moved
STATE = "DrawingKitCaptionShift"    # on the view: JSON {"dx": page mm, "by_hand": bool, "note": name}
STEP = 2.0                          # page mm between the places tried
GAP = 1.0                           # page mm kept between the caption and a line


def captioned(view):
    """A view whose caption DrawingKit may move (sections and details)."""
    try:
        return view.isDerivedFrom("TechDraw::DrawViewSection") or \
            view.isDerivedFrom("TechDraw::DrawViewDetail")
    except Exception:
        return False


def _state(view):
    try:
        return json.loads(getattr(view, STATE, "") or "{}")
    except ValueError:
        return {}


def _store(view, st):
    if STATE not in view.PropertiesList:
        view.addProperty("App::PropertyString", STATE, "DrawingKit",
                         "Where DrawingKit moved the caption to")
        view.setEditorMode(STATE, 2)
    setattr(view, STATE, json.dumps(st))


def _note(view):
    name = _state(view).get("note")
    o = view.Document.getObject(name) if name else None
    return o if o is not None and o.isValid() else None


def moved(view):
    """True while DrawingKit draws the caption (moved aside)."""
    return TEXT in view.PropertiesList and abs(float(_state(view).get("dx", 0.0))) > 1e-6


def text(view):
    """The caption's text, moved or not."""
    if moved(view):
        return getattr(view, TEXT, "") or ""
    return getattr(view, "Caption", "") or ""


def set_text(view, value):
    """Write the caption's text, moved or not."""
    if moved(view):
        if getattr(view, TEXT, "") != value:
            setattr(view, TEXT, value)
            place(view)
    elif getattr(view, "Caption", "") != value:
        view.Caption = value


def shift(view):
    """How far (page mm) the caption is moved from the middle, + right."""
    return float(_state(view).get("dx", 0.0)) if moved(view) else 0.0


def _size():
    """(note text size, font) that prints as TechDraw prints captions."""
    from . import fonts
    size, font = fonts.caption_style()
    return size * EM_OF_LABEL, font


EM_OF_LABEL = 4.0 / 3.0     # measured in the PDF: TechDraw's caption em is 4/3 its label size
CAP_OF_EM = 0.73            # capital height over em (fonts.dimension_text_width's size)


def box(view, dx=None):
    """Page box of the caption (moved by ``dx`` from the middle; default:
    where it is), or None."""
    t = text(view)
    if not t.strip():
        return None
    try:
        x0, y0, x1, y1 = core.view_box(view)
    except Exception:
        return None
    if dx is None:
        dx = shift(view)
    from . import fonts
    em, font = _size()
    # measured in the PDF: TechDraw's caption runs 0.94 of the estimate
    w = fonts.dimension_text_width(t, em * CAP_OF_EM, font) * 0.94 + 0.5
    h = em * 1.2
    cx = (x0 + x1) / 2.0 + dx
    top = y0 - 1.0
    return (cx - w / 2.0, top - h, cx + w / 2.0, top)


def move(view, dx, by_hand=True):
    """Shift the caption ``dx`` page mm from the middle (0: back to the
    middle, TechDraw's own). ``by_hand`` keeps clear_page from moving it."""
    if not captioned(view):
        raise ValueError("%s has no caption DrawingKit can move" % view.Label)
    st = _state(view)
    if abs(dx) < 1e-6:
        if moved(view):
            note = _note(view)
            if note is not None:
                view.Document.removeObject(note.Name)
            view.Caption = getattr(view, TEXT, "") or ""
        if STATE in view.PropertiesList:
            setattr(view, STATE, "")
        return view
    if not moved(view):
        t = view.Caption or ""
        if TEXT not in view.PropertiesList:
            view.addProperty("App::PropertyString", TEXT, "DrawingKit",
                             "The caption's text while DrawingKit draws it moved aside")
            view.setEditorMode(TEXT, 2)
        setattr(view, TEXT, t)
        st["note"] = None
    st["dx"] = float(dx)
    st["by_hand"] = bool(by_hand)
    _store(view, st)
    if place(view) is not None:
        view.Caption = ""            # TechDraw's own, once DrawingKit's is drawn
    else:
        setattr(view, STATE, "")     # couldn't draw it: TechDraw's stays
    return view


def place(view):
    """Draw the moved caption where it belongs (under the view, shifted)."""
    from . import annot
    st = _state(view)
    b = box(view)
    if b is None:
        return None
    page = view.findParentPage() if hasattr(view, "findParentPage") else None
    if page is None:
        return None
    size, font = _size()
    cx, cy = (b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0
    local = annot.page_to_local(view, cx, cy)
    note = _note(view)
    p = {"lines": [text(view)], "tsize": size, "font": font, "noleader": True,
         "align": "centre"}
    if note is None:
        note = annot._new(page, "note", "Caption %s" % view.Label, p, "view", view, local,
                          (0.0, 0.0))
        st["note"] = note.Name
        _store(view, st)
    else:
        setattr(note, annot.PARAMS, json.dumps(dict(annot._params(note), **p)))
        setattr(note, annot.ANCHOR, App.Vector(local[0], local[1], 0))
        setattr(note, annot.OFFSET, App.Vector(0, 0, 0))
        annot.render(note)
    return note


# ---------------------------------------------------------------------------
# Keeping captions off the dimensions
# ---------------------------------------------------------------------------
def _segments(page, view):
    """[(p, q)] page segments of the dimension lines on the page, each run
    on to its text when the text lies past an end, and [box] of their texts."""
    from . import annot, clearance
    segs, boxes = [], []
    for d in page.Views:
        try:
            if not d.isDerivedFrom("TechDraw::DrawViewDimension"):
                continue
            b = clearance.dimension_label_box(d)
            if b:
                boxes.append(b)
            if d.Type not in ("Distance", "DistanceX", "DistanceY") or not b:
                continue
            (x0, y0), (x1, y1), (ux, uy) = annot.dimension_ends(d)
            tx, ty = (b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0
            t0, t1 = x0 * ux + y0 * uy, x1 * ux + y1 * uy
            t = tx * ux + ty * uy
            lo, hi = min(t0, t1), max(t0, t1)
            if t < lo or t > hi:
                # the line runs on to the text, from the nearer end
                ax, ay = (x0, y0) if abs(t - t0) <= abs(t - t1) else (x1, y1)
                run = t - (ax * ux + ay * uy)
                segs.append(((ax, ay), (ax + ux * run, ay + uy * run)))
            segs.append(((x0, y0), (x1, y1)))
        except Exception:
            continue
    return segs, boxes


def _symbol_boxes(page, view):
    """Boxes of the balloons and symbols on the page: a DrawingKit symbol's
    body only (its box, letters, frame; not the whole drawing with its
    leader), a table or other symbol as drawn."""
    from . import annot, clearance
    mine = _state(view).get("note")
    try:
        vx0, vy0, vx1, vy1 = core.view_box(view)
        vc = ((vx0 + vx1) / 2.0, (vy0 + vy1) / 2.0)
    except Exception:
        vc = None
    out = []
    for o in page.Views:
        try:
            if o.Name == mine:
                continue
            if o.isDerivedFrom("TechDraw::DrawViewBalloon"):
                b = clearance.balloon_box(o)
            elif annot.is_annotation(o):
                b = annot.body_box(o)
            elif o.isDerivedFrom("TechDraw::DrawViewSymbol"):
                b = clearance.symbol_box(o)
            else:
                continue
            if b and vc is not None and b[0] <= vc[0] <= b[2] and b[1] <= vc[1] <= b[3]:
                continue        # laid over the view itself (a hatch): not in the caption's way
            if b:
                out.append(b)
        except Exception:
            continue
    return out


def blockers(view, page=None, dx=None):
    """What crosses the caption (where it is, or moved by ``dx``):
    [('line', (p, q)) | ('box', box)]."""
    page = page or view.findParentPage()
    b = box(view, dx)
    if b is None:
        return []
    segs, boxes = _segments(page, view)
    return [("line", s) for s in segs if _seg_hits(s[0], s[1], b)] + \
        [("box", o) for o in boxes + _symbol_boxes(page, view) if _box_hits(b, o)]


def _seg_hits(p, q, b, gap=GAP):
    """True if segment p-q passes through box b grown by ``gap``."""
    x0, y0, x1, y1 = b[0] - gap, b[1] - gap, b[2] + gap, b[3] + gap
    (px, py), (qx, qy) = p, q
    t0, t1 = 0.0, 1.0
    dx, dy = qx - px, qy - py
    for pv, qv in ((-dx, px - x0), (dx, x1 - px), (-dy, py - y0), (dy, y1 - py)):
        if abs(pv) < 1e-12:
            if qv < 0:
                return False
        else:
            r = qv / pv
            if pv < 0:
                t0 = max(t0, r)
            else:
                t1 = min(t1, r)
            if t0 > t1:
                return False
    return True


def _box_hits(a, b, gap=GAP):
    return a[0] < b[2] + gap and b[0] - gap < a[2] and a[1] < b[3] + gap and b[1] - gap < a[3]


def _clear(view, b, segs, boxes, others):
    return not any(_seg_hits(p, q, b) for p, q in segs) and \
        not any(_box_hits(b, o) for o in boxes) and not any(_box_hits(b, o, 0.5) for o in others)


def clear(view, page=None):
    """Slide the view's caption off the dimension lines and texts crossing
    it (the nearest free place along the bottom of the view), or back to
    the middle when that is free. A caption moved by hand stays. True if
    it moved."""
    if not captioned(view) or not text(view).strip():
        return False
    st = _state(view)
    if moved(view) and st.get("by_hand"):
        place(view)
        return False
    page = page or (view.findParentPage() if hasattr(view, "findParentPage") else None)
    if page is None:
        return False
    segs, boxes = _segments(page, view)
    boxes += _symbol_boxes(page, view)
    others = []
    for v in core.part_views(page):
        if core.same(v, view):
            continue
        try:
            others.append(core.view_box(v))
        except Exception:
            pass
    area = None
    try:
        frame, title = core.drawing_area(page.Template.Template, *core.page_size(page))
        area = frame
        if title:
            others.append(title)
    except Exception:
        pass
    now = shift(view)
    b0 = box(view, 0.0)
    if b0 is None:
        return False
    if _clear(view, b0, segs, boxes, others):
        if moved(view):
            move(view, 0.0)
            return True
        return False
    if moved(view) and _clear(view, box(view, now), segs, boxes, others):
        place(view)
        return False
    x0, _y0, x1, _y1 = core.view_box(view)
    w = b0[2] - b0[0]
    reach = (x1 - x0) / 2.0 + w / 2.0 + 30.0
    k = 1
    while k * STEP <= reach:
        for dx in (k * STEP, -k * STEP):
            b = box(view, dx)
            if area is not None and (b[0] < area[0] or b[2] > area[2]):
                continue
            if _clear(view, b, segs, boxes, others):
                move(view, dx, by_hand=False)
                return True
        k += 1
    return False


def clear_page(page):
    """clear() on every section and detail view of the page. Returns how
    many captions moved."""
    n = 0
    for v in core.part_views(page):
        try:
            if captioned(v) and clear(v, page):
                n += 1
        except Exception as e:
            App.Console.PrintWarning("DrawingKit caption of %s: %s\n" % (v.Label, e))
    return n
