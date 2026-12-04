# SPDX-License-Identifier: LGPL-2.1-or-later
"""Inspection numbers (balloons) on the characteristics of a drawing.

Every dimension, hole callout, chamfer, note line, geometric tolerance,
surface symbol, special characteristic and title-block requirement
(material, hardness, finish...) gets a number in a small circle beside it,
in reading order (top-left to bottom-right) and on through the sheets.
A number belongs to its characteristic: it follows the dimension or
symbol when that moves, keeps its number when others are added (new ones
get the next free numbers) and goes when the characteristic is deleted.
"Renumber" puts them back in reading order.

The same list - number, sheet, zone, nominal, tolerance, lower and upper
limit - is written as an inspection report (CSV, opens in Excel) with
empty Measured / OK columns for the inspector, and the numbers go into
the characteristics file beside an exported PDF ("balloon").
"""

import csv
import json
import os
import re

import FreeCAD as App

from . import annot, core

KIND = "balloon"
GAP = 1.5            # paper mm between a balloon and what it numbers


# ---------------------------------------------------------------------------
# The balloon
# ---------------------------------------------------------------------------
def size(no, h=5.6):
    """(width, height) of a balloon ``h`` mm high with number ``no``: a
    circle for up to two digits, wider (a stadium) for more."""
    return max(h, len(str(no)) * h * 0.36 + h * 0.5), h


def draw(sk, centre, no, h):
    w, h = size(no, h)
    cx, cy = centre
    r = h / 2.0
    if w <= h + 1e-6:
        sk.circle((cx, cy), r)
    else:
        # two half circles joined by straight lines
        import math
        a, b = cx - w / 2.0 + r, cx + w / 2.0 - r
        pts = [(b + r * math.cos(t), cy + r * math.sin(t))
               for t in [math.radians(-90 + 15 * i) for i in range(13)]]
        pts += [(a + r * math.cos(t), cy + r * math.sin(t))
                for t in [math.radians(90 + 15 * i) for i in range(13)]]
        sk.poly(pts)
    # Sketch.text sizes are given at 3.5 mm lettering and scaled by k
    sk.text(cx, cy, str(no), size=h * 0.6 / sk.k)
    sk.body = (cx - w / 2.0, cy - h / 2.0, cx + w / 2.0, cy + h / 2.0)


def number_of(b):
    return int(annot._params(b).get("no", 0) or 0)


def source_of(b):
    return annot._params(b).get("source", "")


def is_balloon(obj):
    return getattr(obj, annot.KIND, "") == KIND


def balloons(page):
    return [v for v in page.Views if is_balloon(v)]


def all_balloons(doc):
    return [b for p in core_pages(doc) for b in balloons(p)]


def core_pages(doc):
    return [o for o in doc.Objects if o.isDerivedFrom("TechDraw::DrawPage")]


# ---------------------------------------------------------------------------
# Where a balloon goes
# ---------------------------------------------------------------------------
def height_for(text_size):
    """Balloon height for what it numbers: 1.6 x its lettering."""
    return max(4.5, min(7.0, 1.6 * float(text_size or 3.5)))


def _note_line(sym, part):
    from . import textlayer
    for t in textlayer._symbol_texts(sym):
        if (t.get("field") or "") == "line%d" % (part or 1):
            return t
    return None


def text_height(link, src, page=None):
    """Lettering height of what a balloon numbers."""
    from . import clearance
    if link is None:
        t = _field_text(page, src.split(":", 1)[1]) if page is not None and \
            src.startswith("title block:") else None
        return t["size"] if t else 3.5
    if link.isDerivedFrom("TechDraw::DrawViewDimension"):
        return clearance._dim_font(link)
    if getattr(link, annot.KIND, "") == "note":
        part = re.search(r"#(\d+)$", src)
        t = _note_line(link, int(part.group(1)) if part else 1)
        if t:
            return t["size"]
    return 3.5 * annot.text_scale(annot._params(link))


def _dimension_spots(dim, w, h):
    """Places by a dimension's text, best first: after it (past any
    flags), over its end, over its middle, before it, under it. Upright
    text (vertical ISO dimension): over it, beside its top, under it."""
    b = annot.dim_text_box(dim)
    if b is None:
        return []
    x0, y0, x1, y1 = b
    mx, my = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    if annot._text_upright(dim):
        top = y1
        for f in annot.flags_on(dim):
            fb = annot.body_box(f)
            if fb and abs((fb[0] + fb[2]) / 2.0 - mx) < w:
                top = max(top, fb[3])
        return [(mx, top + GAP + h / 2.0), (x1 + GAP + w / 2.0, y1 - h / 2.0),
                (x0 - GAP - w / 2.0, y1 - h / 2.0), (mx, y0 - GAP - h / 2.0)]
    right = x1
    for f in annot.flags_on(dim):
        fb = annot.body_box(f)
        if fb and abs((fb[1] + fb[3]) / 2.0 - my) < h:
            right = max(right, fb[2])
    return [(right + GAP + w / 2.0, my),
            # level with the text's bottom, off a dimension line under it (ISO)
            (right + GAP + w / 2.0, y0 + h / 2.0 + 0.3),
            (x1 + w / 2.0 - GAP, y1 + GAP * 0.5 + h / 2.0),
            (mx, y1 + GAP * 0.5 + h / 2.0),
            (x0 - GAP - w / 2.0, my),
            (mx, y0 - GAP * 0.5 - h / 2.0)]


def _symbol_spots(sym, part, w, h):
    """Places by a symbol: before a note's line ``part``; after a
    tolerance frame's row ``part`` (1, 2... in a composite frame), over
    its end or before it; after anything else, over it or before it."""
    b = annot.body_box(sym)
    if not b:
        return []
    kind = getattr(sym, annot.KIND, "")
    if kind == "note":
        t = _note_line(sym, part)
        # t["y"] is the line's baseline: the balloon on the middle of its capitals
        y = t["y"] + t["size"] * 0.35 if t else b[3] - h / 2.0
        # before the line, or in a column after the note's longest line
        return [(b[0] - GAP - w / 2.0, y), (b[2] + GAP + w / 2.0, y)]
    if kind == "frame":
        rh = annot.H * annot.text_scale(annot._params(sym))
        y = max(b[1] + rh / 2.0, b[3] - (max(1, part or 1) - 0.5) * rh)
        return [(b[2] + GAP + w / 2.0, y), (b[2] - w / 2.0, b[3] + GAP * 0.5 + h / 2.0),
                (b[0] - GAP - w / 2.0, y)]
    my = (b[1] + b[3]) / 2.0
    return [(b[2] + GAP + w / 2.0, my), ((b[0] + b[2]) / 2.0, b[3] + GAP * 0.5 + h / 2.0),
            (b[0] - GAP - w / 2.0, my)]


def _text_width(text, size):
    """Rough width (mm) of a line of DrawingKit text: spaces and stops are
    narrow."""
    from . import fonts
    wide = fonts.width_factor() * 0.95
    return sum(wide * 0.5 if c in fonts.NARROW else wide for c in text or "") * size


def _field_text(page, field):
    from . import textlayer, fieldmap
    role = fieldmap.role_of(page)
    for t in textlayer._template_texts(page):
        name = t.get("field")
        if name and role.get(name, name) == field:
            return t
    return None


def _beside_field(page, field, w, h):
    """Centre just left of a title block field's text."""
    t = _field_text(page, field)
    if t is None:
        return None
    tw = _text_width(t.get("text"), t["size"])
    x0 = t["x"] - (tw / 2.0 if t.get("anchor") == "middle" else
                   tw if t.get("anchor") == "end" else 0.0)
    return x0 - GAP * 0.6 - w / 2.0, t["y"] + t["size"] * 0.35


def spots(b):
    """The places balloon ``b`` may go, best first."""
    p = annot._params(b)
    w, h = size(p.get("no", 0), p.get("h", 5.6))
    link = getattr(b, annot.LINK, None)
    if link is None:
        return []
    if link.isDerivedFrom("TechDraw::DrawViewDimension"):
        return _dimension_spots(link, w, h)
    part = re.search(r"#(\d+)$", p.get("source", ""))
    return _symbol_spots(link, int(part.group(1)) if part else None, w, h)


def spot(b):
    """Where balloon ``b`` goes now, or None to leave it where it is
    (dragged off, or in the title block)."""
    p = annot._params(b)
    if not p.get("beside", True):
        return None
    s = spots(b)
    if not s:
        return None
    return s[min(int(p.get("slot", 0) or 0), len(s) - 1)]


def choose_spot(b, page):
    """Pick the first of the balloon's places that is clear of dimension
    texts and lines, symbols and other balloons."""
    from . import clearance
    p = annot._params(b)
    s = spots(b)
    if not s:
        return
    w, h = size(p.get("no", 0), p.get("h", 5.6))
    link = getattr(b, annot.LINK, None)
    others = balloons(page)
    obs = clearance.obstacles(page, exclude=others + ([link] if link is not None else []),
                              views=False)
    # balloons and what this one numbers by their drawn body: a symbol's box
    # takes in its leader, and the margin round a balloon would keep
    # balloons off the lines of a note next to each other
    for o in [x for x in others if x is not b] + ([link] if link is not None else []):
        bb = annot.body_box(o)
        if bb:
            obs.append(bb)
    if link is not None and link.isDerivedFrom("TechDraw::DrawViewDimension"):
        line = clearance.dimension_line_box(link)
        if line:
            obs.append(line)
    area = clearance.drawing_area(page)
    best = None
    for i, (x, y) in enumerate(s):
        box = (x - w / 2.0, y - h / 2.0, x + w / 2.0, y + h / 2.0)
        if not clearance._inside(box, area):
            continue
        if best is None:
            best = i                     # nothing clear: the first inside the frame
        if not clearance._hits(box, obs, gap=0.3):
            best = i
            break
    best = best or 0
    if p.get("slot", 0) != best:
        p["slot"] = best
        setattr(b, annot.PARAMS, json.dumps(p))
        annot.render(b)


def render(sk, b, box):
    """Drawn by annot.render: at its place beside what it numbers (or
    where it was dragged to)."""
    p = annot._params(b)
    at = spot(b)
    if at is not None:
        box = at
    draw(sk, box, p.get("no", 0), p.get("h", 5.6))


# ---------------------------------------------------------------------------
# Numbering
# ---------------------------------------------------------------------------
def _target(page, src):
    """The object a characteristic's source names ('Dimension003',
    'Note001#2', 'ToleranceFrame#2'), or None for title block fields."""
    if src.startswith("title block:"):
        return None
    return page.Document.getObject(src.split("#")[0])


def _add(page, item, no):
    src = item["source"]
    target = _target(page, src)
    h = height_for(text_height(target, src, page))
    p = {"no": no, "source": src, "text": item.get("text", ""), "h": round(h, 3)}
    if target is not None:
        b = annot._new(page, KIND, "Inspection %d" % no, p, "dimlabel"
                       if target.isDerivedFrom("TechDraw::DrawViewDimension") else "symbol",
                       target, (0, 0), (0, 0))
        choose_spot(b, page)
        return b
    w, _h = size(no, h)
    at = _beside_field(page, src.split(":", 1)[1], w, h) or (item["x"] - w, item["y"])
    p["beside"] = False
    return annot._new(page, KIND, "Inspection %d" % no, p, "free", None, at, (0, 0))


def _set_number(b, no):
    p = annot._params(b)
    if p.get("no") == no:
        return False
    p["no"] = no
    setattr(b, annot.PARAMS, json.dumps(p))
    b.Label = "Inspection %d" % no
    annot.render(b)
    return True


def _remove(b):
    annot._remove(b)


def _alive(page, b):
    """False for a balloon whose characteristic is gone."""
    src = source_of(b)
    if src.startswith("title block:"):
        from . import textlayer
        return any(it["source"] == src for it in textlayer.characteristics(page))
    return getattr(b, annot.LINK, None) is not None and _target(page, src) is not None


NUMBERED = re.compile(r"^\s*(\d+|[A-Z])[.)]\s")


# a note used as a view caption isn't something to inspect
CAPTION = re.compile(r"^\s*(SECTION|DETAIL|VIEW)\s+[A-Z]{1,3}(\s*-\s*[A-Z]{1,3})?\b"
                     r"|^\s*[A-Z]{1,2}\s*-\s*[A-Z]{1,2}\s*$", re.I)


def _wanted(items):
    """The items that get a number: not a second showing of a size
    already numbered in another view, and one per requirement in a note:
    in a numbered list (1. ... 2. ...) each item with the lines it runs
    on to, in a note without numbers the whole note."""
    notes = {}
    for it in items:
        if it["kind"] == "note" and "#" in it["source"]:
            notes.setdefault(it["source"].split("#")[0], []).append(it)
    merged = {}                     # source of a line -> the line it belongs to
    for name, lines in notes.items():
        lines = sorted(lines, key=lambda it: int(it["source"].split("#")[1]))
        listed = any(NUMBERED.match(it["text"]) for it in lines)
        head = None
        for it in lines:
            if head is None or (listed and NUMBERED.match(it["text"])):
                head = it
                continue
            merged[it["source"]] = head
    out, heads = [], {}
    for it in items:
        if it.get("duplicate_of") or CAPTION.match(it.get("text") or ""):
            continue
        if it["source"] in merged:
            h = heads.get(merged[it["source"]]["source"])
            if h is not None:
                h["text"] = (h["text"] + " " + it["text"]).strip()
            continue
        it = dict(it)
        heads[it["source"]] = it
        out.append(it)
    return out


def number(pages, renumber=False, only=None):
    """Number the characteristics of ``pages`` (in document order). Items
    already numbered keep their number unless ``renumber``; new ones get
    the next free numbers in reading order. ``only``: object names to
    number (a selection); others are left alone. Returns (added, changed,
    removed)."""
    from . import textlayer
    if not pages:
        return 0, 0, 0
    doc = pages[0].Document
    order = core_pages(doc)
    pages = sorted(pages, key=lambda p: order.index(p) if p in order else 0)
    removed = 0
    for page in pages:
        for b in balloons(page):
            if not _alive(page, b):
                _remove(b)
                removed += 1
    added = changed = 0
    if renumber:
        # every sheet of the drawing, in reading order, from 1
        n = 0
        for page in order:
            have = {source_of(b): b for b in balloons(page)}
            for it in _wanted(textlayer.characteristics(page)):
                b = have.pop(it["source"], None)
                if b is None and page in pages and (only is None or
                                                    it["source"].split("#")[0] in only):
                    n += 1
                    _add(page, it, n)
                    added += 1
                elif b is not None:
                    n += 1
                    changed += _set_number(b, n)
            for b in have.values():          # numbered, but no longer listed
                _remove(b)
                removed += 1
        return added, changed, removed
    used = [number_of(b) for b in all_balloons(doc)]
    n = max(used) if used else 0
    for page in pages:
        have = {source_of(b) for b in balloons(page)}
        for it in _wanted(textlayer.characteristics(page)):
            if it["source"] in have:
                continue
            if only is not None and it["source"].split("#")[0] not in only:
                continue
            n += 1
            _add(page, it, n)
            added += 1
    return added, changed, removed


def remove(pages):
    n = 0
    for page in pages:
        for b in balloons(page):
            _remove(b)
            n += 1
    return n


def numbers_by_source(page):
    return {source_of(b): number_of(b) for b in balloons(page)}


# ---------------------------------------------------------------------------
# The inspection report
# ---------------------------------------------------------------------------
COLUMNS = ["No.", "Sheet", "Zone", "View", "Characteristic", "Type", "Nominal",
           "Upper tol", "Lower tol", "Min", "Max", "Unit", "Qty", "Measured", "OK", "Remarks"]


def _num(s):
    if s is None:
        return None
    m = re.search(r"[-+]?(?:\d+\.?\d*|\.\d+)", str(s).replace("±", ""))
    return float(m.group(0)) if m else None


def _fmt(v, places):
    if v is None:
        return ""
    if places is None:
        return ("%.4f" % v).rstrip("0").rstrip(".")
    return "%.*f" % (max(0, places), v)


def limits_of(it):
    """(lower tol, upper tol, min, max) as printed text for one item."""
    if it.get("limits"):
        hi, lo = it["limits"]
        return "", "", lo, hi
    nominal = it.get("nominal_value")
    places = it.get("places")
    up, low = it.get("upper_tol"), it.get("lower_tol")
    if up is None and it.get("general_tol"):
        t = it["general_tol"].lstrip("±").rstrip("°")
        up, low = "+" + t, "-" + t
    if up is None or nominal is None or it.get("tolerance_type") in ("basic", "reference"):
        return low or "", up or "", "", ""
    u, l = _num(up), _num(low)
    if u is None or l is None:
        return low or "", up or "", "", ""
    if not str(up).lstrip().startswith("-") and u < 0:
        u = -u
    if str(low).lstrip().startswith("-") and l > 0:
        l = -l
    tol_places = max(len(s.split(".")[1]) if "." in s else 0
                     for s in (str(up), str(low)))
    pl = max(places or 0, tol_places)
    return low, up, _fmt(nominal + l, pl), _fmt(nominal + u, pl)


def report_rows(doc):
    """One row per numbered characteristic, in number order."""
    from . import textlayer
    rows = []
    for page in core_pages(doc):
        nums = numbers_by_source(page)
        if not nums:
            continue
        data = textlayer.characteristics_data(page, "")
        sheet = data.get("sheet_number") or page.Label
        unit = (data.get("units") or {}).get("drawing") or ""
        for it in _wanted(data["characteristics"]):
            no = nums.get(it["source"])
            if no is None:
                continue
            low, up, lo, hi = limits_of(it)
            if it["kind"] == "geometric tolerance":
                up, hi = it.get("tolerance_value") or "", it.get("tolerance_value") or ""
            remarks = []
            if it.get("tolerance_type") == "general":
                remarks.append("general tolerance" + (" (%s)" % it["general_tol_rule"]
                                                      if it.get("general_tol_rule") else ""))
            if it.get("tolerance_type") in ("basic", "reference"):
                remarks.append(it["tolerance_type"])
            if it.get("datum_refs"):
                remarks.append("datums " + " ".join(it["datum_refs"]))
            if it.get("dual"):
                remarks.append("[%s]" % it["dual"])
            rows.append({"No.": no, "Sheet": sheet, "Zone": it.get("zone", ""),
                         "View": it.get("view", ""), "Characteristic": it.get("text", ""),
                         "Type": it.get("subtype") or it["kind"],
                         "Nominal": it.get("nominal") or "",
                         "Upper tol": up or "", "Lower tol": low or "", "Min": lo, "Max": hi,
                         # the unit the drawing says it is in (what the inspector reads)
                         "Unit": unit if it.get("nominal") else "",
                         "Qty": it.get("count", 1) or 1, "Measured": "", "OK": "",
                         "Remarks": "; ".join(remarks)})
    rows.sort(key=lambda r: r["No."])
    return rows


def report_path(doc):
    """'Bracket inspection.csv' next to the FreeCAD file (or in the home
    folder for an unsaved one), named after the drawing number."""
    from . import textlayer
    folder = os.path.dirname(doc.FileName or "") or os.path.expanduser("~")
    name = ""
    for page in core_pages(doc):
        try:
            name = (textlayer._texts(page).get("drawing_number") or "").strip()
        except Exception:
            name = ""
        if name:
            break
    name = re.sub(r'[\\/:*?"<>|]+', "-", name or doc.Label or "Drawing")
    return os.path.join(folder, "%s inspection.csv" % name)


def write_report(doc, path=None):
    """Save the inspection report as CSV (UTF-8 with a BOM, so Excel shows
    ⌀ and ± right). Returns (path, rows)."""
    path = path or report_path(doc)
    rows = report_rows(doc)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow(r)
    return path, len(rows)
