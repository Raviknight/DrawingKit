"""Double-click editing: everything on the sheet opens DrawingKit's own box
for it (the box it was made with, filled in with what it says now), not
FreeCAD's plain text editor.

Notes, chamfer notes, tolerance frames, datums, datum targets, surface and
weld symbols, special characteristic flags, tables, dimensions, balloons
and TechDraw text annotations. Title block fields open the title block
form with the cursor in the field (see interact.DragAnywhere)."""

import json

import FreeCAD as App
import FreeCADGui as Gui

from . import annot

# the frame's own settings: replaced as a whole when it is edited
FRAME_KEYS = ("char", "tol", "dia", "mod", "datums", "datum_mods", "zones", "uval", "proj",
              "std", "count", "all_around", "cf", "between", "rows", "composite",
              "prefix", "suffix", "lower")


def owner(obj):
    """The object a double-click on ``obj`` edits: a leader edits its symbol."""
    if annot.LEADER_OF in getattr(obj, "PropertiesList", []):
        sym = obj.Document.getObject(getattr(obj, annot.LEADER_OF, "") or "")
        return sym if sym is not None else obj
    return obj


def can_edit(obj):
    """True if DrawingKit has its own box for this object."""
    from . import tables
    obj = owner(obj)
    kind = getattr(obj, annot.KIND, "") if annot.is_annotation(obj) else ""
    if kind:
        return kind in ("note", "frame", "datum", "flag", "target", "surface", "weld") \
            or tables.is_own_table(obj)
    return any(obj.isDerivedFrom(t) for t in ("TechDraw::DrawViewDimension",
                                              "TechDraw::DrawViewBalloon",
                                              "TechDraw::DrawViewAnnotation"))


def set_params(sym, changes, drop=(), label=None):
    """New settings for a DrawingKit symbol; it is drawn again from them.
    Texts typed into it with FreeCAD's editor are dropped: the box shows
    them and writes them back here."""
    p = annot._params(sym)
    for k in drop:
        p.pop(k, None)
    p.update(changes)
    p["fields"] = []
    setattr(sym, annot.PARAMS, json.dumps(p))
    if label and sym.Label != label:
        sym.Label = label
    annot.render(sym)
    return sym


def frame_start(sym):
    """(settings, segments) of a frame as it reads now: texts typed into it
    win over the stored ones."""
    p = annot._params(sym)
    v = annot._values(sym)
    segs = []
    for r, seg in enumerate(annot.frame_segments(p)):
        seg = dict(seg)
        seg["tol"] = v.get(annot._field("tolerance", r), seg.get("tol") or "")
        ds = (list(seg.get("datums") or []) + ["", "", ""])[:3]
        for n, i in enumerate([i for i, d in enumerate(ds) if d]):
            ds[i] = v.get(annot._field("datum%d" % (n + 1), r), ds[i])
        seg["datums"] = ds
        for k in ("prefix", "suffix"):
            t = v.get(annot._field(k, r), seg.get(k) or "")
            if t:
                seg[k] = t
        if r > 0:
            seg["composite"] = annot.row_composite(p, annot.frame_segments(p), r)
        segs.append(seg)
    start = dict(p)
    start.update(segs[0])
    start["count"] = v.get("count", p.get("count", ""))
    start["lower"] = v.get("lower", p.get("lower", ""))
    return start, segs


def _run(doc, name, func):
    from .commands import run_in_transaction
    out = run_in_transaction(doc, name, func)
    doc.recompute()
    return out


def edit_frame(sym):
    from .commands import FrameDialog
    start, segs = frame_start(sym)
    dlg = FrameDialog(Gui.getMainWindow(), start=start, rows=segs)
    if not dlg.run():
        return False
    c = dlg.choice()
    label = "GD&T %s %s" % (c.get("char", ""), c.get("tol", ""))
    _run(sym.Document, "DrawingKit edit tolerance frame",
         lambda: set_params(sym, c, drop=FRAME_KEYS, label=label))
    return True


def edit_datum(sym):
    from . import ui
    p, v = annot._params(sym), annot._values(sym)
    letter = ui.ask_text("Edit datum", "Letter", v.get("datum", p.get("letter", "A")), 34)
    if letter is None or not letter.strip():
        return False
    letter = letter.strip().upper()
    _run(sym.Document, "DrawingKit edit datum",
         lambda: set_params(sym, {"letter": letter}, label="Datum %s" % letter))
    return True


def edit_flag(sym):
    from . import ui
    p, v = annot._params(sym), annot._values(sym)
    text = ui.ask_text("Edit special characteristic", "Flag text",
                       v.get("flag", p.get("text", "SC")), 60)
    if text is None or not text.strip():
        return False
    text = text.strip()
    link = getattr(sym, annot.LINK, None)
    label = "Flag %s on %s" % (text, link.Label) if link is not None else "Flag %s" % text
    _run(sym.Document, "DrawingKit edit flag", lambda: set_params(sym, {"text": text}, label=label))
    return True


def edit_target(sym):
    from . import ui
    p, v = annot._params(sym), annot._values(sym)
    pop = ui.Popover("Edit datum target")
    lab_f = ui.field(v.get("target", p.get("label", "A1")), 40, tip="Target, e.g. A1")
    size_f = ui.field(v.get("size", p.get("size", "")), 60, "point",
                      "Target area size, e.g. ⌀3 (blank for a point)")
    pop.add_row(lab_f, "Area", size_f, stretch=True)
    if not pop.run() or not lab_f.text().strip():
        return False
    label = lab_f.text().strip().upper()
    _run(sym.Document, "DrawingKit edit datum target",
         lambda: set_params(sym, {"label": label, "size": size_f.text().strip()},
                            label="Datum target %s" % label))
    return True


def edit_surface(sym):
    from .commands import SurfaceDialog
    p, v = annot._params(sym), annot._values(sym)
    start = {k: p[k] for k in ("process", "ra", "lay", "method", "all_around") if k in p}
    start["ra"] = v.get("ra", start.get("ra", ""))
    start["method"] = v.get("method", start.get("method", ""))
    dlg = SurfaceDialog(start)
    if not dlg.run():
        return False
    c = dlg.choice()
    _run(sym.Document, "DrawingKit edit surface symbol",
         lambda: set_params(sym, c, label="Surface %s" % c.get("ra", "")))
    return True


def edit_weld(sym):
    from .commands import WeldDialog
    p, v = annot._params(sym), annot._values(sym)
    start = {k: p[k] for k in ("type", "side", "size", "length", "all_around", "field",
                               "process", "iso_line") if k in p}
    for k in ("size", "length", "process"):
        start[k] = v.get(k, start.get(k, ""))
    dlg = WeldDialog(start)
    if not dlg.run():
        return False
    c = dlg.choice()
    _run(sym.Document, "DrawingKit edit weld symbol",
         lambda: set_params(sym, c, label="Weld %s %s" % (c.get("type", ""), c.get("size", ""))))
    return True


def edit_balloon(b):
    from . import ui
    text = ui.ask_text("Edit balloon", "Text", str(b.Text), 50)
    if text is None or not text.strip():
        return False

    def work():
        b.Text = text.strip()
    _run(b.Document, "DrawingKit edit balloon", work)
    return True


def edit_annotation(a):
    """TechDraw's own text annotation, in the note box."""
    from .commands import NoteDialog
    size, font = annot.text_style(a)
    dlg = NoteDialog("\n".join(a.Text), size, font, editing=True)
    if not dlg.run():
        return False
    c = dlg.choice()

    def work():
        a.Text = c["text"].splitlines() or [""]
        annot.set_text_style(a, c["size"], c["font"])
    _run(a.Document, "DrawingKit edit text", work)
    return True


def edit(obj):
    """Open DrawingKit's box for ``obj``. True if it had one (whether or
    not the box was then cancelled)."""
    from . import commands, tables
    obj = owner(obj)
    if not can_edit(obj):
        return False
    try:
        if obj.isDerivedFrom("TechDraw::DrawViewDimension"):
            commands.edit_dimensions([obj])
        elif obj.isDerivedFrom("TechDraw::DrawViewBalloon"):
            edit_balloon(obj)
        elif obj.isDerivedFrom("TechDraw::DrawViewAnnotation"):
            edit_annotation(obj)
        elif tables.is_own_table(obj):
            commands.edit_own_table(obj)
        else:
            kind = getattr(obj, annot.KIND, "")
            {"note": commands.edit_note, "frame": edit_frame, "datum": edit_datum,
             "flag": edit_flag, "target": edit_target, "surface": edit_surface,
             "weld": edit_weld}[kind](obj)
    except Exception as e:
        App.Console.PrintWarning("DrawingKit edit %s: %s\n" % (obj.Label, e))
    return True


def picked(page):
    """The one object on ``page`` the first click of a double-click
    selected, if DrawingKit can edit it."""
    try:
        sel = Gui.Selection.getSelection(page.Document.Name)
    except Exception:
        return None
    sel = [o for o in sel if can_edit(o)]
    if len(sel) != 1:
        return None
    obj = sel[0]
    try:
        pg = obj.findParentPage()
    except Exception:
        pg = None
    if pg is not None and pg.Name != page.Name:
        return None
    return obj
