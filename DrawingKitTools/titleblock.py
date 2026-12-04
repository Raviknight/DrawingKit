# SPDX-License-Identifier: LGPL-2.1-or-later
"""Title block defaults: company name, tolerances, finish and the like.

Fields that are the same on every drawing (owner / company, general
tolerances, units, the X.X / X.XX / X.XXX and angle tolerances, finish,
who approves) come from, in order, each one overriding the last:

1. DrawingKit's built-in values (inch tolerances for ASME, ISO 2768-m for ISO)
2. a company file: a JSON file anyone can point DrawingKit at, e.g. on a
   shared drive, so the whole company starts from the same values
3. your own saved defaults (in FreeCAD's user data folder)

New sheets get them, and Fill title block puts them in fields that are
still empty. Fields that belong to one drawing (title, drawing number,
material, date, revision, sheet, scale) are never saved as defaults.
"""

import json
import os

import FreeCAD as App

from . import standards

PREFS = standards.PREFS
COMPANY_PREF = "CompanyTitleBlockFile"
TOL_ROW_PREF = "ToleranceRow"        # auto / on / off
STYLE_PREF = "TitleBlockStyle"       # auto / ISO / ANSI

# Fields worth saving as defaults: the same on every drawing
SHARED = ["legal_owner_1", "company_address", "creator", "checked_by", "approval_person",
          "general_tolerances", "units", "tol_0", "tol_1", "tol_2", "tol_3", "tol_4", "tol_angle",
          "finish", "surface_note", "edge_note", "general_profile"]
TOLERANCE_FIELDS = ["units", "tol_0", "tol_1", "tol_2", "tol_3", "tol_4", "tol_angle", "finish"]

LABELS = {
    "legal_owner_1": "Owner / company", "company_address": "Company address",
    "scale": "Scale", "title": "Title", "title_2": "Title, 2nd line",
    "creator": "Drawn / created by", "checked_by": "Checked by", "part_material": "Material",
    "general_tolerances": "General tolerances / interpret per",
    "approval_person": "Approved by",
    "drawing_number": "Drawing number", "date_of_issue": "Date",
    "revision_index": "Revision", "sheet_number": "Sheet", "sheet_size": "Sheet size",
    "units": "Dimensions in", "tol_0": "Tolerance X", "tol_1": "Tolerance X.X", "tol_2": "Tolerance X.XX",
    "tol_3": "Tolerance X.XXX", "tol_4": "Tolerance X.XXXX", "tol_angle": "Angles",
    "finish": "Finish", "surface_note": "Surface texture note", "edge_note": "Edges note",
    "general_profile": "General profile tolerance",
}
ORDER = ["title", "title_2", "drawing_number", "part_material", "revision_index",
         "date_of_issue", "legal_owner_1", "company_address", "creator", "checked_by",
         "approval_person", "general_tolerances", "units", "tol_0", "tol_1", "tol_2", "tol_3",
         "tol_4", "tol_angle", "finish", "general_profile", "surface_note", "edge_note",
         "scale", "sheet_number", "sheet_size"]


def builtin_defaults(asme=None, unit=None):
    """DrawingKit's own title block values for the standard and the unit
    ('in' / 'mm'; else the one FreeCAD is set to)."""
    asme = standards.is_asme() if asme is None else asme
    if unit is None:
        from . import textlayer
        unit = textlayer.values_unit()
    if asme and unit == "mm":
        return {"units": "MILLIMETERS", "tol_0": "±0.5", "tol_1": "±0.2", "tol_2": "±0.05",
                "tol_angle": "±0.5°", "finish": "Ra 3.2",
                "general_tolerances": "ASME Y14.5-2018",
                "surface_note": "SURFACE TEXTURE PER ASME Y14.36",
                "edge_note": "BREAK SHARP EDGES 0.1-0.4"}
    if asme:
        return {"units": "INCHES", "tol_1": "±.02", "tol_2": "±.01", "tol_3": "±.005",
                "tol_4": "±.0005", "tol_angle": "±0.5°", "finish": "125 µin Ra",
                "general_tolerances": "ASME Y14.5-2018",
                "surface_note": "SURFACE TEXTURE PER ASME Y14.36",
                "edge_note": "BREAK SHARP EDGES .005-.015"}
    return {"units": "INCHES" if unit == "in" else "MM", "general_tolerances": "ISO 2768-m"}


def style():
    """'ansi' (ASME Y14.1 style block with a tolerance block), 'iso' or
    'custom:<design>', from the 'TitleBlockStyle' preference; auto follows
    the drawing standard: ANSI for ASME, else DrawingKit's metric block
    (general tolerances by size inside the block)."""
    try:
        pref = App.ParamGet(PREFS).GetString(STYLE_PREF, "auto") or "auto"
    except Exception:
        pref = "auto"
    if pref.upper() == "ANSI":
        return "ansi"
    if pref.upper() == "ISO":
        from . import blocks
        return blocks.METRIC            # DrawingKit's ISO block
    if pref.startswith("custom:"):
        from . import templates
        if templates.custom_design(pref) is not None:
            return pref
    if standards.is_asme():
        return "ansi"
    from . import blocks
    return blocks.METRIC


def set_style_pref(value):
    if value not in ("auto", "ISO", "ANSI") and not str(value).startswith("custom:"):
        raise ValueError("Title block style must be auto, ISO, ANSI or custom:<design>")
    App.ParamGet(PREFS).SetString(STYLE_PREF, value)


def template_style(page):
    """'iso', 'ansi' or 'custom:<design>' from the page's template file
    ('' for a template that isn't DrawingKit's)."""
    from . import templates
    tpl = page.Template
    path = getattr(tpl, "Template", "") or "" if tpl is not None else ""
    if templates.parse_name(path) is None:
        return ""
    return templates.parse_style(path)


def is_custom(page):
    return template_style(page).startswith("custom:")


def is_ansi(page_or_texts):
    texts = page_or_texts
    if not isinstance(texts, dict):
        if is_custom(page_or_texts):
            return False
        tpl = page_or_texts.Template
        texts = dict(tpl.EditableTexts) if tpl is not None and \
            "EditableTexts" in tpl.PropertiesList else {}
    return "checked_by" in texts


def sheet_of(page, texts=None):
    """Sheet numbers as '1 OF 3' (ANSI, or a design that writes it so)
    rather than '1 / 3'?"""
    if texts is None:
        texts = _texts(page)
    if not template_style(page):
        # someone else's template: as its sheet field is written now, else
        # as the drawing standard writes it
        cur = (texts.get("sheet_number") or "").upper()
        if " OF " in cur:
            return True
        if "/" in cur:
            return False
        return standards.is_asme()
    if is_custom(page):
        cur = (texts.get("sheet_number") or "").upper()
        if cur.strip():
            return " OF " in cur
        from . import templates
        d = templates.custom_design(template_style(page))
        for c in (d or {}).get("cells", []):
            if c.get("field") == "sheet_number":
                return "OF" in (c.get("text") or "").upper()
        return False
    return is_ansi(texts)


def sheet_text(i, n, ansi=False):
    return ("%d OF %d" if ansi else "%d / %d") % (i, n)


def user_file():
    return os.path.join(App.getUserAppDataDir(), "DrawingKit", "title_block_defaults.json")


def company_file():
    try:
        return App.ParamGet(PREFS).GetString(COMPANY_PREF, "") or ""
    except Exception:
        return ""


def set_company_file(path):
    App.ParamGet(PREFS).SetString(COMPANY_PREF, path or "")


def read_file(path):
    """{field: value} from a defaults file ({} if missing or unreadable)."""
    if not path or not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        App.Console.PrintWarning("DrawingKit: can't read %s: %s\n" % (path, e))
        return {}
    fields = data.get("fields", data) if isinstance(data, dict) else {}
    out = {k: str(v) for k, v in fields.items() if k in SHARED}
    if isinstance(data, dict) and TOL_TABLE in data:
        out[TOL_TABLE] = _clean_table(data[TOL_TABLE])
    return out


TOL_TABLE = "tolerance_table"     # general tolerances by size range (or None)


def _clean_table(t):
    """{'preset', 'linear': [[over, up_to, tol]], 'angular': [...]} or None."""
    if not isinstance(t, dict):
        return None

    def rows(rs):
        out = []
        for r in rs or []:
            if isinstance(r, (list, tuple)) and len(r) == 3:
                out.append([str(x).strip() for x in r])
        return out
    return {"preset": str(t.get("preset", "")), "linear": rows(t.get("linear")),
            "angular": rows(t.get("angular")), "angle_all": str(t.get("angle_all", "") or "")}


def write_file(path, values):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    data = {"drawingkit": "title block defaults",
            "fields": {k: values.get(k, "") for k in SHARED if k in values}}
    if TOL_TABLE in values:
        data[TOL_TABLE] = _clean_table(values[TOL_TABLE])
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    return path


def load_defaults(asme=None, page=None, set_key=None, unit=None):
    """Built-in, then company file, then your own saved values, then the
    default set (``set_key``, else the one ``page`` uses), if any. Saved
    tolerances in the other unit than the sheet's (``unit``, else the
    page's, else FreeCAD's) are left out; a set is taken as it is."""
    unit = unit or _page_unit(page)
    if asme is None and page is not None and is_ansi(page):
        asme = True                       # an ASME block whatever the standard
    if asme is None:
        asme = standards.is_asme()
    vals = builtin_defaults(asme, unit)
    for path in (company_file(), user_file()):
        vals.update(_fits_sheet(read_file(path), unit, asme))
    if set_key is None and page is not None:
        set_key = page_set(page)
    if set_key:
        vals.update({k: v for k, v in read_set(set_key).items() if k != SYMBOLS})
    return vals


def _page_unit(page):
    """'mm' / 'in' the page's title block is in (as its units field says),
    else the unit FreeCAD is set to."""
    from . import textlayer
    if page is not None:
        try:
            if (_texts(page).get("units") or "").strip():
                return textlayer.drawing_unit(page)
        except Exception:
            pass
    return textlayer.values_unit()


def _fits_sheet(saved, unit, asme):
    """The saved defaults that suit the sheet: blank ones don't count (they
    would blank DrawingKit's own values); tolerances in the other unit
    stay out (an inch sheet doesn't get millimetre tolerances, nor the
    other way round), and so does a general tolerance standard of the
    other drawing standard ('ISO 2768-f' on an ASME sheet)."""
    out = {k: v for k, v in saved.items() if not (isinstance(v, str) and not v.strip())}
    if out.get("units") and units_label(out) != unit:
        out = {k: v for k, v in out.items() if k not in TOLERANCE_FIELDS}
    gen = (out.get("general_tolerances") or "").upper()
    if gen and ("ASME" in gen or "Y14" in gen) != bool(asme):
        out.pop("general_tolerances")
    return out


def save_user_defaults(values):
    return write_file(user_file(), values)


def save_company_defaults(values, path):
    write_file(path, values)
    set_company_file(path)
    return path


def wants_tolerance_row():
    """Should new sheets have the tolerance row (units, X.X / X.XX / X.XXX,
    angles, finish)? 'ToleranceRow' preference: on, off or auto (ASME, or
    saved defaults that fill any of those fields)."""
    try:
        pref = App.ParamGet(PREFS).GetString(TOL_ROW_PREF, "auto") or "auto"
    except Exception:
        pref = "auto"
    if pref in ("on", "off"):
        return pref == "on"
    if standards.is_asme():
        return True
    saved = {}
    for path in (company_file(), user_file()):
        saved.update(read_file(path))
    return any(saved.get(k) for k in TOLERANCE_FIELDS if k != "units")


def _template_defaults(key):
    """Values a field has in any DrawingKit template before anyone types."""
    from . import templates
    out = {""}
    for cell in templates.CELLS + templates.TOL_CELLS + templates.ANSI_CELLS:
        if cell[4] == key:
            out.add(cell[5])
    for line in templates.ANSI_TOL_LINES:
        for _, _, f, default in line:
            if f == key:
                out.add(default)
    return out


def units_label(vals):
    u = (vals.get("units") or "").strip().lower()
    return "in" if u.startswith("inch") or u in ("in", "in.") else "mm"


def apply_tolerance_table(page, values=None):
    """New sheets: the saved general tolerances by size go in the title
    block's own rows (DrawingKit's ISO block), if it has them."""
    from . import tables
    vals = load_defaults(page=page) if values is None else values
    data = vals.get(TOL_TABLE)
    if block_tolerance_rows(page):
        # the title block has its own rows: no table on the sheet
        if block_tolerance_data(page) is None:
            fill_block_tolerances(page, data or default_tolerances(page))
        return None
    # a block with tolerances by places (ASME) or none: no table on a new
    # sheet by itself; Tolerances by size... in the title block form adds one
    return None


def default_tolerances(page):
    """With no saved tolerance table: the ISO 2768 class the title block
    names ('ISO 2768-m' → medium), or None."""
    import re
    from . import tables
    m = re.search(r"2768\s*-?\s*1?\s*-?\s*([fmcv])[hkl]?\b", _texts(page).get("general_tolerances") or "",
                  re.I)
    return tables.iso2768(m.group(1).lower()) if m else None


def apply_defaults(page, values=None, only_blank=True):
    """Put the saved defaults in the page's title block: in fields still
    empty (or at the template's own value) unless ``only_blank`` is False.
    Returns the fields set."""
    tpl = page.Template
    if tpl is None or "EditableTexts" not in tpl.PropertiesList:
        return {}
    from . import fieldmap
    vals = load_defaults(page=page) if values is None else values
    texts = fieldmap.read(tpl)          # by role, whatever the template calls them
    changed = {}
    for k in SHARED:
        if k not in texts or k not in vals:
            continue
        cur = (texts[k] or "").strip()
        if only_blank and cur not in _template_defaults(k) | {fieldmap.template_default(tpl, k)}:
            continue
        if texts[k] != vals[k]:
            changed[k] = vals[k]
    if changed:
        fieldmap.write(tpl, changed)
    return changed


def fields(page):
    """[(key, label, value)] of the page's title block, in a sensible order."""
    tpl = page.Template
    if tpl is None or "EditableTexts" not in tpl.PropertiesList:
        return []
    texts = dict(tpl.EditableTexts)
    labels = dict(LABELS)
    order = list(ORDER)
    d = None
    if is_custom(page):
        from . import templates
        d = templates.custom_design(template_style(page))
    if d is not None:
        # a design of your own: its captions name the fields, in its order
        from . import blocks
        order = []
        for c in d["cells"]:
            cap = (c["label"].splitlines() or [""])[0].strip().capitalize()
            if c["kind"] == "field" and c["field"]:
                names = blocks.line_names(c)
                base = cap or LABELS.get(c["field"], c["field"].replace("_", " ").capitalize())
                for k, n in enumerate(names):
                    if len(names) > 1:
                        labels[n] = "%s (line %d)" % (base, k + 1)
                    elif n not in LABELS or cap:
                        labels[n] = base
                    order.append(n)
            elif c["kind"] == "surface":
                v, note = blocks.surface_names(c)
                labels[v], labels[note] = "Surface finish value", "Surface finish note"
                order += [v, note]
    # someone else's template: its fields go by the role DrawingKit found
    # for them (AuthorName shows as 'Drawn / created by', in that place)
    from . import fieldmap
    role = fieldmap.role_of(page) if d is None else {}
    for k, r in role.items():
        if k != r and k in texts:
            labels[k] = labels.get(r, k)
            if r in order:
                order[order.index(r)] = k
    keys = [k for k in order if k in texts] + sorted(k for k in texts if k not in order)
    out = [(k, labels.get(k, k.replace("_", " ").capitalize()), texts[k]) for k in keys]
    seen = [lab for _k, lab, _v in out]
    # two cells with the same caption (DATE, DATE): say which is which
    return [(k, lab if seen.count(lab) == 1 or k in LABELS and LABELS[k] == lab
             else "%s (%s)" % (lab, k.replace("_", " ")), v) for k, lab, v in out]


def set_fields(page, values):
    tpl = page.Template
    texts = dict(tpl.EditableTexts)
    changed = {k: v for k, v in values.items() if k in texts and texts[k] != v}
    if changed:
        texts.update(changed)
        tpl.EditableTexts = texts
    return changed


def _texts(page):
    """The title block's texts, fields with a role under the role's name."""
    from . import fieldmap
    return fieldmap.read(page)


def has_tolerance_row(page):
    """ISO title block with the row on top (units, tolerances, finish)."""
    t = _texts(page)
    return "units" in t and not is_ansi(t)


def tolerance_mode(page):
    """'table' when the title block points to a size table instead of
    having X.X / X.XX / X.XXX values, else 'places'."""
    t = _texts(page)
    return "table" if "units" in t and "tol_1" not in t else "places"


def page_style(page):
    st = template_style(page)
    if st.startswith("custom:"):
        return st
    return "ansi" if is_ansi(page) else "iso"


# ---------------------------------------------------------------------------
# tolerances by size inside a title block of your own
# ---------------------------------------------------------------------------
def block_tolerance_rows(page):
    """Number of tolerance-by-size rows in the page's title block (0: none)."""
    from . import blocks
    t = _texts(page)
    n = 0
    while (blocks.TOL_RANGE % (n + 1)) in t:
        n += 1
    return n


def fill_block_tolerances(page, data):
    """Write a tolerance table ({'linear', 'angular', 'angle_all'}) into the
    title block's own tolerance rows. True if the block has them."""
    from . import blocks
    n = block_tolerance_rows(page)
    if not n:
        return False
    set_fields(page, blocks.tolerance_values(data, n))
    return True


def block_tolerance_data(page):
    """The page's in-block tolerance rows as a tolerance table, or None."""
    from . import blocks
    t = _texts(page)
    n = block_tolerance_rows(page)
    lin, ang = [], ""
    for i in range(1, n + 1):
        r, v = (t.get(blocks.TOL_RANGE % i) or "").strip(), (t.get(blocks.TOL_VALUE % i) or "").strip()
        if not v:
            continue
        if r in ("∠", "ANGLES", "ANGULAR"):
            ang = v
            continue
        if r.startswith("<"):
            lin.append(["", r[1:], v])
        elif r.startswith(">"):
            lin.append([r[1:], "", v])
        elif "-" in r:
            a, b = r.split("-", 1)
            lin.append([a.strip(), b.strip(), v])
        else:
            lin.append(["", r, v])
    if not lin and not ang:
        return None
    return {"preset": "", "linear": lin, "angular": [], "angle_all": ang}


def match_tolerance_mode(page):
    """One way of giving general tolerances per sheet: with a size table
    on the sheet the title block drops its X.X / X.XX / X.XXX values (and
    gets them back when the table goes). Returns True if it switched."""
    from . import tables
    if is_custom(page):
        return False                 # your own block is as you drew it
    want = "table" if tables.tolerance_table(page) is not None else "places"
    t = _texts(page)
    if "units" not in t or tolerance_mode(page) == want:
        return False
    return set_template_variant(page, tol_mode=want)


def set_template_variant(page, tol_row=None, style_=None, tol_mode=None, units=None):
    """Swap a DrawingKit template for another variant (ISO block with or
    without the tolerance row, or the ANSI block), keeping what was typed
    in and filling new fields from the defaults. False if the page's
    template isn't a DrawingKit one (or the sheet is too narrow for ANSI)."""
    from . import core, templates
    tpl = page.Template
    path = getattr(tpl, "Template", "") or ""
    info = templates.parse_name(path)
    if info is None:
        return False
    size, orient, first = info
    style_ = style_ or page_style(page)
    if style_ != "iso" and not templates.fits(style_, size, orient):
        return False
    if style_ == "ansi" and units is None:
        units = templates.parse_units(path)       # as it is now, else FreeCAD's unit
    if tol_row is None:
        tol_row = has_tolerance_row(page)
    from . import tables
    if tol_mode is None:
        tol_mode = "table" if tables.tolerance_table(page) is not None else "places"
    keep = dict(tpl.EditableTexts)
    # the tolerances by size, wherever they are now (block rows or a table)
    tol_data = block_tolerance_data(page) or tables.tolerance_data(page)
    tpl.Template = templates.template_path(size, orient, first, tol_row=tol_row, style=style_,
                                           tol_mode=tol_mode, units=units)
    texts = dict(tpl.EditableTexts)
    # tolerances typed for the other unit stay behind (the new block's own
    # defaults come in for them)
    other_unit = units is not None and (keep.get("units") or "").strip() and         units_label(keep) != units
    for k, v in keep.items():
        if k in texts and k != "sheet_number" and not (other_unit and k in TOLERANCE_FIELDS):
            texts[k] = v
    if other_unit:
        # (FreeCAD itself keeps a field's text when the template changes)
        for k in TOLERANCE_FIELDS:
            if k in texts:
                texts[k] = ("INCHES" if units == "in" else "MILLIMETERS") if k == "units" else ""
    tpl.EditableTexts = texts
    if block_tolerance_rows(page):
        if tol_data:
            fill_block_tolerances(page, tol_data)
            if tables.tolerance_table(page) is not None:   # now in the block: table goes
                t = tables.tolerance_table(page)
                page.removeView(t)
                page.Document.removeObject(t.Name)
        elif block_tolerance_data(page) is None:
            fill_block_tolerances(page, default_tolerances(page))
    # a block without rows for them: the tolerances by size don't become a
    # table on the sheet by themselves (Tolerances by size... adds one)
    try:
        page.Document.recompute()
        core.move_tables_clear(page)      # off a taller title block
    except Exception:
        pass
    apply_defaults(page)
    try:
        core.set_title_block_scale(page, core.view_scale(core.page_content(page)[0]))
    except Exception:
        pass
    core.renumber_sheets(page.Document, force=True)
    return True


def refresh_design(key):
    """After a design is saved again: redraw the title block of every sheet
    using it in the open drawings (FreeCAD keeps its own copy of the
    template in each drawing). Returns the sheets updated."""
    style_ = "custom:" + key
    done = []
    for doc in App.listDocuments().values():
        for page in [o for o in doc.Objects if o.isDerivedFrom("TechDraw::DrawPage")]:
            try:
                if template_style(page) == style_ and set_template_variant(page, style_=style_):
                    done.append(page)
            except Exception as e:
                App.Console.PrintWarning("DrawingKit: %s: %s\n" % (page.Label, e))
        if any(p.Document is doc for p in done):
            doc.recompute()
    return done


def set_tolerance_row(page, on):
    """ISO block with or without the tolerance row (see set_template_variant)."""
    return set_template_variant(page, tol_row=on, style_="iso")


def layout_key(page):
    """'iso', 'iso_tol', 'ansi' or 'custom:<design>' of a page's title block."""
    st = page_style(page)
    if st.startswith("custom:"):
        return st
    return "ansi" if is_ansi(page) else ("iso_tol" if has_tolerance_row(page) else "iso")


# ---------------------------------------------------------------------------
# Fields typed by hand: DrawingKit stops filling them
# ---------------------------------------------------------------------------
TYPED = "DrawingKitTyped"          # on the template: roles typed by hand
AUTO = ("scale", "sheet_number")   # fields DrawingKit keeps up to date itself


def typed(page, role):
    """True if ``role`` (e.g. 'scale') was typed by hand on this sheet, so
    DrawingKit leaves it as typed."""
    tpl = page.Template if hasattr(page, "Template") else page
    return tpl is not None and role in list(getattr(tpl, TYPED, []) or [])


def set_typed(page, role, on=True):
    tpl = page.Template
    cur = list(getattr(tpl, TYPED, []) or [])
    if on == (role in cur):
        return
    if TYPED not in tpl.PropertiesList:
        tpl.addProperty("App::PropertyStringList", TYPED, "DrawingKit",
                        "Title block fields typed by hand: DrawingKit leaves them as typed")
        tpl.setEditorMode(TYPED, 2)
    setattr(tpl, TYPED, [r for r in cur if r != role] + ([role] if on else []))


def refill_auto(page, role):
    """Put DrawingKit's own value back in an automatic field."""
    from . import core
    if role == "scale":
        try:
            core.set_title_block_scale(page, core.view_scale(core.page_content(page)[0]))
        except Exception:
            pass
    elif role == "sheet_number":
        core.renumber_sheets(page.Document, force=True)


def write_by_hand(page, values):
    """Write fields as typed (keyed by the template's own names). A typed
    scale or sheet number stays as typed; cleared, DrawingKit fills it again.
    Returns {name: value} changed."""
    from . import fieldmap
    texts = dict(page.Template.EditableTexts)
    role = fieldmap.role_of(page)
    changed = {k: v for k, v in values.items() if k in texts and texts[k] != v}
    if changed:
        texts.update(changed)
        page.Template.EditableTexts = texts
    for k, v in changed.items():
        r = role.get(k, k)
        if r in AUTO:
            set_typed(page, r, bool(v.strip()))
            if not v.strip():
                refill_auto(page, r)
    return changed


# ---------------------------------------------------------------------------
# Named default sets ('Metric shop', 'Inch - Customer A'...)
# ---------------------------------------------------------------------------
SET_FOR_PREF = "TitleBlockDefaultSetFor_"  # + layout: the set new sheets of it start with
PAGE_SET = "DrawingKitDefaultSet"          # on the template: the set this sheet uses
SYMBOLS = "title_block_symbols"            # in a set: drawn symbols in the block


def user_sets_dir():
    return os.path.join(App.getUserAppDataDir(), "DrawingKit", "DefaultSets")


def company_sets_dir():
    """'DefaultSets' next to the company defaults file, if one is set."""
    f = company_file()
    return os.path.join(os.path.dirname(os.path.abspath(f)), "DefaultSets") if f else ""


def _slug(name):
    import re
    s = re.sub(r"[^A-Za-z0-9]+", "_", name.strip()).strip("_").lower()
    return s or "set"


def default_sets():
    """{key: (name, path, 'mine'|'company')}: the company's sets under
    'company:<slug>', yours under '<slug>'."""
    out = {}
    for where, folder in (("company", company_sets_dir()), ("mine", user_sets_dir())):
        if not folder or not os.path.isdir(folder):
            continue
        for fn in sorted(os.listdir(folder)):
            if not fn.lower().endswith(".json"):
                continue
            path = os.path.join(folder, fn)
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
                name = str(data.get("name") or fn[:-5])
            except (OSError, ValueError, AttributeError):
                continue
            key = ("company:" if where == "company" else "") + fn[:-5]
            out[key] = (name, path, where)
    return out


def set_name(key):
    hit = default_sets().get(key or "")
    return hit[0] if hit else ""


def read_set(key):
    """{field: value} of a default set ({} if there is none by that key),
    with its drawn title block symbols under SYMBOLS."""
    hit = default_sets().get(key or "")
    if not hit:
        return {}
    vals = read_file(hit[1])
    try:
        with open(hit[1], encoding="utf-8") as f:
            syms = json.load(f).get(SYMBOLS)
        if isinstance(syms, list):
            vals[SYMBOLS] = syms
    except (OSError, ValueError, AttributeError):
        pass
    return vals


def _rewrite(path, **extra):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    data.update(extra)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


def save_set(name, values, company=False, key=None):
    """Save ``values`` as the default set ``name`` (over the set ``key``
    if given). Returns the set's key."""
    name = (name or "").strip()
    if not name:
        raise ValueError("A default set needs a name")
    folder = company_sets_dir() if company else user_sets_dir()
    if not folder:
        raise ValueError("Set a company defaults file first: company default sets are "
                         "kept next to it")
    slug = key.split(":", 1)[-1] if key else _slug(name)
    path = os.path.join(folder, slug + ".json")
    write_file(path, values)
    extra = {"name": name}
    if values.get(SYMBOLS):
        extra[SYMBOLS] = values[SYMBOLS]
    _rewrite(path, **extra)
    return ("company:" if company else "") + slug


def rename_set(key, name):
    hit = default_sets().get(key)
    if not hit or not (name or "").strip():
        return False
    _rewrite(hit[1], name=name.strip())
    return True


def delete_set(key):
    hit = default_sets().get(key)
    if not hit:
        return False
    os.remove(hit[1])
    return True


def set_for_layout(layout):
    """The default set new sheets with this title block layout start with ('' none)."""
    try:
        return App.ParamGet(PREFS).GetString(SET_FOR_PREF + _slug(layout), "") or ""
    except Exception:
        return ""


def set_set_for_layout(layout, key):
    App.ParamGet(PREFS).SetString(SET_FOR_PREF + _slug(layout), key or "")


def page_set(page):
    """The default set a sheet uses: the one chosen for it, else its layout's."""
    tpl = page.Template
    if tpl is not None and PAGE_SET in tpl.PropertiesList:
        return getattr(tpl, PAGE_SET) or ""
    try:
        return set_for_layout(layout_key(page))
    except Exception:
        return ""


def set_page_set(page, key):
    tpl = page.Template
    if PAGE_SET not in tpl.PropertiesList:
        tpl.addProperty("App::PropertyString", PAGE_SET, "DrawingKit",
                        "The title block default set this sheet uses")
        tpl.setEditorMode(PAGE_SET, 2)
    setattr(tpl, PAGE_SET, key or "")
