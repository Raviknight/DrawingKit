# SPDX-License-Identifier: LGPL-2.1-or-later
"""Which title block field is which, on any template.

DrawingKit fills title blocks by role: the title, the drawing number, the
revision, the scale, the sheet number, who drew it... Its own templates name
their fields after those roles ('title', 'drawing_number', 'revision_index').
Other templates name them anything: 'Title', 'PARTNAME', 'DWG_NO', 'AuthorName',
'FC-SC', 'Номер'. This module works out, for each template, which of its
fields plays which role:

1. a field named after the role is that role;
2. a field whose name is a known spelling of the role ('AuthorName',
   'author_name', 'DRAWN_BY' are all 'creator');
3. a field whose printed caption beside it in the title block names the role
   ('DWG NO.', 'DRAWN BY', 'REV');
4. what you set yourself in "Fields DrawingKit fills", saved for that
   template (and in the company file, if you use one).

The rest of DrawingKit reads and writes the title block through read() and
write(), which rename the template's own fields to the roles and back, so it
never needs to know a template's names. Fields with no role are left as
they are.
"""

import hashlib
import json
import math
import os
import re
import xml.etree.ElementTree as ET

import FreeCAD as App

# role: (label, known spellings, caption words). Spellings and captions are
# compared without case, spaces, '_', '-', '.' or ':'.
ROLES = [
    ("title", "Title",
     ["title", "drawingtitle", "drawingtitle1", "dwgtitle", "parttitle", "partname",
      "fctitle", "titel", "titre", "titolo", "titulo", "título", "benennung", "designation",
      "название", "наименование"],
     ["title", "drawingtitle", "parttitle", "partname", "designation", "benennung",
      "titre", "titel", "titolo", "titulo", "título", "наименование", "название"]),
    ("title_2", "Title, 2nd line",
     ["title2", "subtitle", "drawingtitle2", "supplementarytitle1", "supplementarytitle",
      "soustitre", "sottotitolo", "subtitulo", "subtítulo", "untertitel"],
     ["subtitle", "supplementarytitle", "soustitre", "sottotitolo", "subtitulo"]),
    ("drawing_number", "Drawing number",
     ["drawingnumber", "drawingno", "dwgno", "dwgnumber", "documentnumber", "documentno",
      "docno", "docnumber", "partnumber", "partno", "partcode", "partcodename", "dn", "fcdn",
      "fcnumber", "zeichnungsnummer", "zeichnungsnr", "sachnummer", "numplano", "numeroplano",
      "numerodisegno", "номер", "обозначение", "itemno"],
     ["dwgno", "drawingno", "drawingnumber", "dwgnumber", "documentno", "documentnumber",
      "docno", "partno", "partnumber", "itemno", "zeichnungsnummer", "zeichnungsnr",
      "sachnummer", "n°plano", "nºplano", "обозначение"]),
    ("revision_index", "Revision",
     ["revisionindex", "revision", "rev", "revno", "revisionno", "fcrev", "version", "ver",
      "numerodiversione", "index", "änderung", "aenderung", "изм"],
     ["rev", "revision", "revno", "version", "numerodiversione", "index", "änderung", "изм"]),
    ("scale", "Scale",
     ["scale", "fcsc", "fcscale", "massstab", "maßstab", "échelle", "echelle", "scala",
      "escala", "масштаб"],
     ["scale", "massstab", "maßstab", "échelle", "echelle", "scala", "escala", "масштаб"]),
    ("sheet_number", "Sheet",
     ["sheetnumber", "sheet", "sheetno", "sheetof", "ofsheet", "fcsheet", "fcsh", "blatt",
      "feuille", "foglio", "hoja", "лист"],
     ["sheet", "sheetno", "blatt", "feuille", "foglio", "pagina", "hoja", "лист"]),
    ("date_of_issue", "Date",
     ["dateofissue", "date", "creationdate", "drawndate", "date1", "issuedate", "issuedate",
      "datum", "fcdate", "datedecreation", "datadicreazione", "fecha", "дата"],
     ["date", "dateofissue", "issued", "datum", "data", "fecha", "дата"]),
    ("creator", "Drawn / created by",
     ["creator", "author", "authorname", "drawnby", "drawn", "drawnname", "createdby",
      "draftsman", "drafter", "designer", "designedby", "designedbyname", "fcauthor",
      "nomauteur", "nomeprogettista", "gezeichnet", "erstellt", "разраб", "разработал"],
     ["drawn", "drawnby", "createdby", "author", "drafter", "draftsman", "designer",
      "designedby", "dessinateur", "nomeprogettista", "progettista", "dibujó", "dibujo",
      "gezeichnet", "erstellt", "разраб", "разработал"]),
    ("checked_by", "Checked by",
     ["checkedby", "checkedname", "checker", "checked", "checkername", "supervisorname",
      "nomsuperviseur", "supervisore", "geprüft", "geprueft", "пров", "проверил"],
     ["checked", "checkedby", "checker", "supervisor", "supervisore", "validépar",
      "revisó", "reviso", "geprüft", "пров", "проверил"]),
    ("approval_person", "Approved by",
     ["approvalperson", "approvedby", "approvername", "approved", "approved1", "approver",
      "approvedname", "genehmiger", "freigabe", "freigegeben", "утв", "утвердил"],
     ["approved", "approvedby", "approval", "approver", "genehmigtvon", "freigabe",
      "freigegeben", "aprobó", "aprobo", "approvato", "утв", "утвердил"]),
    ("legal_owner_1", "Owner / company",
     ["legalowner1", "legalowner", "owner1", "companyname", "company", "organization",
      "organisation", "owner", "firm", "firma", "societe", "société", "ditta", "empresa",
      "организация", "организация1"],
     ["company", "companyname", "owner", "organization", "organisation", "firm", "firma",
      "société", "societe", "ditta", "empresa", "eigentümer"]),
    ("company_address", "Company address",
     ["companyaddress", "companyaddr", "address", "adresse", "indirizzo", "direccion"],
     ["address", "companyaddress", "adresse", "indirizzo"]),
    ("part_material", "Material",
     ["partmaterial", "material", "materialmark", "materials", "werkstoff", "matériau",
      "materiale", "материал"],
     ["material", "partmaterial", "werkstoff", "matériau", "materiale", "материал"]),
    ("general_tolerances", "General tolerances / interpret per",
     ["generaltolerances", "generaltolerance", "tolerances", "tolerance",
      "allgemeintoleranzen", "tolerancias", "tolleranze"],
     ["generaltolerances", "generaltolerance", "tolerances", "allgemeintoleranzen",
      "interpretper", "interpretdimper"]),
    ("sheet_size", "Sheet size",
     ["sheetsize", "size", "papersize", "format", "formato", "формат"],
     ["size", "sheetsize", "format", "formato", "формат"]),
]
# vaguer names, taken only when nothing clearer gave the role a field
WEAK = {"drawing_number": ["number", "no", "num", "numero"],
        "date_of_issue": ["date1", "fecha1"]}
ROLE_NAMES = [r[0] for r in ROLES]
LABELS = {r[0]: r[1] for r in ROLES}
# what DrawingKit fills or reads: the window asks about a template that
# leaves any of these unknown
CORE = ["title", "drawing_number", "revision_index", "scale", "sheet_number",
        "date_of_issue", "creator"]


def norm(s):
    return re.sub(r"[\s_\-.:/#()\[\]]+", "", (s or "").lower())


_SPELLINGS = {r[0]: {norm(x) for x in r[2]} | {norm(r[0])} for r in ROLES}
_CAPTIONS = {r[0]: {norm(x) for x in r[3]} for r in ROLES}


# ---------------------------------------------------------------------------
# The template's fields and what is printed beside them
# ---------------------------------------------------------------------------
def _template(page_or_tpl):
    if page_or_tpl is None:
        return None
    if "EditableTexts" in getattr(page_or_tpl, "PropertiesList", []):
        return page_or_tpl
    tpl = getattr(page_or_tpl, "Template", None)
    if tpl is not None and "EditableTexts" in getattr(tpl, "PropertiesList", []):
        return tpl
    return None


def _svg(tpl):
    for prop in ("PageResult", "Template"):
        path = getattr(tpl, prop, "") or ""
        if path and os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as f:
                    return f.read()
            except (OSError, UnicodeDecodeError):
                continue
    return ""


def svg_fields(svg):
    """([(name, x, y)] of the editable fields, [(text, x, y)] of the fixed
    texts): SVG units, y down, transforms applied."""
    from .realtext import compose, parse_transform, _local
    try:
        root = ET.fromstring(svg.encode("utf-8") if isinstance(svg, str) else svg)
    except ET.ParseError:
        return [], []
    fields, fixed = [], []

    def pos(el):
        x, y = el.get("x"), el.get("y")
        if x is None or y is None:
            for ch in el:
                if _local(ch.tag) == "tspan" and ch.get("x") is not None:
                    x, y = x or ch.get("x"), y or ch.get("y")
                    break
        try:
            return float(str(x or 0).split()[0]), float(str(y or 0).split()[0])
        except ValueError:
            return None

    def walk(el, m):
        tag = _local(el.tag)
        if tag in ("defs", "symbol", "metadata", "title", "desc", "clipPath", "mask"):
            return
        try:
            m = compose(m, parse_transform(el.get("transform")))
        except ValueError:
            pass
        if tag == "text":
            p = pos(el)
            if p is None:
                return
            a, b, c, d, e, f = m
            x, y = a * p[0] + c * p[1] + e, b * p[0] + d * p[1] + f
            name = None
            for k, v in el.attrib.items():
                if k.endswith("editable"):
                    name = v
            if name:
                fields.append((name, x, y))
            else:
                txt = " ".join("".join(el.itertext()).split())
                if txt:
                    fixed.append((txt, x, y))
            return
        for ch in el:
            walk(ch, m)
    walk(root, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0))
    return fields, fixed


def _style_of(el, inherited):
    """(font size, text-anchor, bold) of an SVG element, from its attributes
    and style, else as inherited."""
    size, anchor, bold = inherited
    style = {}
    for part in (el.get("style") or "").split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            style[k.strip()] = v.strip()
    fs = el.get("font-size") or style.get("font-size")
    if fs:
        m = re.match(r"\s*([0-9.]+)", fs)
        if m:
            try:
                size = float(m.group(1))
            except ValueError:
                pass
    anchor = el.get("text-anchor") or style.get("text-anchor") or anchor
    w = (el.get("font-weight") or style.get("font-weight") or "").strip().lower()
    if w:
        bold = w in ("bold", "bolder") or (w.isdigit() and int(w) >= 600)
    return size, anchor, bold


def svg_vertical_lines(svg, tol=0.05):
    """[(x, y0, y1)] of the template's upright lines (SVG units, y down,
    transforms applied), pieces in line with each other joined: a divider
    drawn one row at a time comes out as one line."""
    from .realtext import compose, parse_transform, _local
    try:
        root = ET.fromstring(svg.encode("utf-8") if isinstance(svg, str) else svg)
    except ET.ParseError:
        return []
    segs = []

    def add(m, p, q):
        a, b, c, d, e, f = m
        x0, y0 = a * p[0] + c * p[1] + e, b * p[0] + d * p[1] + f
        x1, y1 = a * q[0] + c * q[1] + e, b * q[0] + d * q[1] + f
        if abs(x0 - x1) <= tol and abs(y1 - y0) > tol:
            segs.append(((x0 + x1) / 2.0, min(y0, y1), max(y0, y1)))

    def path(m, d):
        toks = re.findall(r"[MmLlHhVvZz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", d or "")
        cur = start = (0.0, 0.0)
        cmd, i = "M", 0
        while i < len(toks):
            t = toks[i]
            if t.isalpha():
                cmd = t
                i += 1
                if cmd in "Zz":
                    add(m, cur, start)
                    cur = start
                continue
            try:
                if cmd in "MmLl":
                    x, y = float(toks[i]), float(toks[i + 1])
                    i += 2
                    nxt = (cur[0] + x, cur[1] + y) if cmd.islower() else (x, y)
                    if cmd in "Mm":
                        start = nxt
                        cmd = "l" if cmd == "m" else "L"   # further pairs draw lines
                    else:
                        add(m, cur, nxt)
                    cur = nxt
                elif cmd in "Hh":
                    x = float(toks[i]); i += 1
                    cur = (cur[0] + x if cmd == "h" else x, cur[1])
                elif cmd in "Vv":
                    y = float(toks[i]); i += 1
                    nxt = (cur[0], cur[1] + y if cmd == "v" else y)
                    add(m, cur, nxt)
                    cur = nxt
                else:
                    i += 1
            except (IndexError, ValueError):
                break

    def num(el, k):
        try:
            return float(re.match(r"\s*([-+]?[0-9.eE]+)", el.get(k) or "0").group(1))
        except (AttributeError, ValueError):
            return 0.0

    def walk(el, m):
        tag = _local(el.tag)
        if tag in ("defs", "symbol", "metadata", "title", "desc", "clipPath", "mask", "text"):
            return
        try:
            m = compose(m, parse_transform(el.get("transform")))
        except ValueError:
            pass
        if tag == "path":
            path(m, el.get("d"))
        elif tag == "line":
            add(m, (num(el, "x1"), num(el, "y1")), (num(el, "x2"), num(el, "y2")))
        elif tag == "rect":
            x, y, w, h = num(el, "x"), num(el, "y"), num(el, "width"), num(el, "height")
            add(m, (x, y), (x, y + h))
            add(m, (x + w, y), (x + w, y + h))
        for ch in el:
            walk(ch, m)
    walk(root, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0))
    # join pieces on the same x that meet or overlap
    out = []
    for x, y0, y1 in sorted(segs):
        if out and abs(out[-1][0] - x) <= tol and y0 <= out[-1][2] + tol:
            out[-1] = (out[-1][0], out[-1][1], max(out[-1][2], y1))
        else:
            out.append((x, y0, y1))
    return out


def reading_order(spots, lines, row_gap=3.0):
    """Names of ``spots`` [(name, x, y, size)] (y up, y the baseline) in
    reading order: split at an upright line [(x, y0, y1)] that runs past
    every spot's text with spots on both sides, left part first (each
    split again the same way), then row by row from the top (baselines
    within ``row_gap``), left to right in a row."""
    if not spots:
        return []
    lo = min(y for _n, _x, y, _s in spots) - 0.5
    hi = max(y + s for _n, _x, y, s in spots) + 0.5
    for x, y0, y1 in sorted(lines):
        if y0 <= lo and y1 >= hi:
            left = [p for p in spots if p[1] < x]
            right = [p for p in spots if p[1] >= x]
            if left and right:
                return reading_order(left, lines, row_gap) + reading_order(right, lines, row_gap)
    rows = []
    for p in sorted(spots, key=lambda p: -p[2]):
        if rows and abs(rows[-1][0][2] - p[2]) <= row_gap:
            rows[-1].append(p)
        else:
            rows.append([p])
    out = []
    for r in rows:
        out += [p[0] for p in sorted(r, key=lambda p: p[1])]
    return out


def svg_field_info(svg, bold=False):
    """[(name, x, y, font size, anchor)] of the editable fields: SVG units,
    y down, transforms applied (the size scaled with them); anchor is
    'start', 'middle' or 'end'. With ``bold``, each also says whether the
    field is bold."""
    from .realtext import compose, parse_transform, _local
    try:
        root = ET.fromstring(svg.encode("utf-8") if isinstance(svg, str) else svg)
    except ET.ParseError:
        return []
    out = []

    def walk(el, m, st):
        tag = _local(el.tag)
        if tag in ("defs", "symbol", "metadata", "title", "desc", "clipPath", "mask"):
            return
        try:
            m = compose(m, parse_transform(el.get("transform")))
        except ValueError:
            pass
        st = _style_of(el, st)
        if tag == "text":
            name = None
            for k, v in el.attrib.items():
                if k.endswith("editable"):
                    name = v
            if not name:
                return
            x, y = el.get("x"), el.get("y")
            size, anchor, heavy = st
            for ch in el:
                if _local(ch.tag) == "tspan":
                    size, anchor, heavy = _style_of(ch, (size, anchor, heavy))
                    if x is None and ch.get("x") is not None:
                        x, y = ch.get("x"), ch.get("y")
                    break
            try:
                px, py = float(str(x or 0).split()[0]), float(str(y or 0).split()[0])
            except ValueError:
                return
            a, b, c, d, e, f = m
            k = math.sqrt(abs(a * d - b * c)) or 1.0
            row = (name, a * px + c * py + e, b * px + d * py + f, size * k,
                   anchor if anchor in ("start", "middle", "end") else "start")
            out.append(row + (heavy,) if bold else row)
            return
        for ch in el:
            walk(ch, m, st)
    walk(root, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), (3.5, "start", False))
    return out


def svg_defaults(svg):
    """{field name: the text the template file puts in it} (placeholders
    such as 'PART TITLE' that count as empty)."""
    from .realtext import _local
    try:
        root = ET.fromstring(svg.encode("utf-8") if isinstance(svg, str) else svg)
    except ET.ParseError:
        return {}
    out = {}
    for el in root.iter():
        if _local(el.tag) != "text":
            continue
        for k, v in el.attrib.items():
            if k.endswith("editable"):
                out[v] = " ".join("".join(el.itertext()).split())
    return out


_DEFAULTS = {}


def template_default(page_or_tpl, role):
    """What the template file itself has in a role's field ('' if none)."""
    tpl = _template(page_or_tpl)
    name = field_for(tpl, role) if tpl is not None else None
    if not name:
        return ""
    path = getattr(tpl, "Template", "") or ""
    if path not in _DEFAULTS:
        _DEFAULTS[path] = svg_defaults(_svg(tpl))
    return _DEFAULTS[path].get(name, "")


def caption_of(field_xy, fixed, reach=40.0):
    """The fixed text most likely to be a field's caption: just above it or
    to its left, close by."""
    fx, fy = field_xy
    best = None
    for txt, x, y in fixed:
        dy = fy - y                      # > 0: the text is above the field
        dx = fx - x                      # > 0: the text starts left of it
        if -1.0 <= dy <= 12.0 and -15.0 <= dx <= reach:
            d = math.hypot(dx * 0.5, dy * 1.5)     # rather the one above it
        elif -1.5 <= dy <= 1.5 and 0.0 < dx <= reach * 2:
            d = dx * 0.6                 # on the same line, to its left
        else:
            continue
        if best is None or d < best[0]:
            best = (d, txt)
    return best[1] if best else None


def _caption_role(text):
    t = norm(text)
    if not t:
        return None
    for role in ROLE_NAMES:
        if t in _CAPTIONS[role]:
            return role
    # 'DRAWN BY / DATE', 'DWG. NO. (PART)': a caption starting with the words
    for role in ROLE_NAMES:
        for c in sorted(_CAPTIONS[role], key=len, reverse=True):
            if len(c) >= 3 and t.startswith(c):
                return role
    return None


def _name_says_other(name, role):
    """The field's own name has a word of another role in it."""
    n = norm(name)
    for other in ROLE_NAMES:
        if other == role:
            continue
        for s in _SPELLINGS[other]:
            if len(s) >= 4 and s in n:
                return True
    return False


def guess(names, svg=""):
    """{role: field name} for a template with these editable names."""
    names = list(names)
    out, used = {}, set()
    # 1. named after the role
    for role in ROLE_NAMES:
        if role in names:
            out[role] = role
            used.add(role)
    # 2. a known spelling
    for role in ROLE_NAMES:
        if role in out:
            continue
        for n in names:
            if n not in used and n not in ROLE_NAMES and norm(n) in _SPELLINGS[role]:
                out[role] = n
                used.add(n)
                break
    # 3. the caption printed beside it; a caption beside several fields is a
    # row or column heading (a 'CHECKED' row with name and date): not used
    if svg:
        fields, fixed = svg_fields(svg)
        caps = [(n, caption_of((x, y), fixed)) for n, x, y in fields
                if n not in used and n not in ROLE_NAMES and n in names]
        count = {}
        for _n, c in caps:
            if c:
                count[c] = count.get(c, 0) + 1
        for n, c in caps:
            if not c or count[c] > 1 or n in used:
                continue
            role = _caption_role(c)
            if role and _name_says_other(n, role):
                continue                 # 'FECHA2' beside 'Dibujó' is a date, not a name
            if role and role not in out:
                out[role] = n
                used.add(n)
    # 4. vaguer names
    for role, spellings in WEAK.items():
        if role in out:
            continue
        for n in names:
            if n not in used and norm(n) in spellings:
                out[role] = n
                used.add(n)
                break
    return out


# ---------------------------------------------------------------------------
# Saved mappings: per template (its set of field names), yours and the company's
# ---------------------------------------------------------------------------
def signature(names):
    return hashlib.sha1("\n".join(sorted(names)).encode("utf-8")).hexdigest()[:16]


USER_FILE = None        # tests point this elsewhere


def user_file():
    return USER_FILE or os.path.join(App.getUserAppDataDir(), "DrawingKit",
                                     "title_block_fields.json")


def _read(path):
    if not path or not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    maps = data.get("field_maps", {}) if isinstance(data, dict) else {}
    return {k: v for k, v in maps.items() if isinstance(v, dict) and isinstance(v.get("map"), dict)}


def saved_maps():
    from . import titleblock
    maps = _read(titleblock.company_file())
    maps.update(_read(user_file()))          # yours on top
    return maps


def _write(path, sig, name, mapping):
    data = {}
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f) or {}
        except (OSError, ValueError):
            data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("field_maps", {})[sig] = {"template": name, "map": dict(mapping)}
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


def save(page, mapping, company=False):
    """Keep ``mapping`` ({role: field name, or '' for none}) for the page's
    template; with ``company`` also in the company file."""
    tpl = _template(page)
    names = list(dict(tpl.EditableTexts))
    sig = signature(names)
    name = os.path.basename(getattr(tpl, "Template", "") or "") or "template"
    _write(user_file(), sig, name, mapping)
    if company:
        from . import titleblock
        if titleblock.company_file():
            _write(titleblock.company_file(), sig, name, mapping)
    _CACHE.pop(sig, None)


_CACHE = {}


def mapping(page_or_tpl):
    """{role: field name} for the page's template."""
    tpl = _template(page_or_tpl)
    if tpl is None:
        return {}
    names = list(dict(tpl.EditableTexts))
    sig = signature(names)
    if sig in _CACHE:
        return dict(_CACHE[sig])
    saved = saved_maps().get(sig)
    if saved is not None:
        m = {r: n for r, n in saved["map"].items() if r in LABELS and n and n in names}
    else:
        m = guess(names, _svg(tpl))
    _CACHE[sig] = m
    return dict(m)


def is_saved(page):
    tpl = _template(page)
    return tpl is not None and signature(list(dict(tpl.EditableTexts))) in saved_maps()


def needs_review(page):
    """A template DrawingKit hasn't been told about, that leaves some of the
    fields it fills unknown while having fields it can't place."""
    tpl = _template(page)
    if tpl is None or is_saved(page):
        return False
    names = list(dict(tpl.EditableTexts))
    if all(r in names for r in CORE if r != "title_2"):
        return False                     # DrawingKit's own kind of template
    m = mapping(tpl)
    unknown = [n for n in names if n not in m.values()]
    return bool(unknown) and any(r not in m for r in CORE)


# ---------------------------------------------------------------------------
# Reading and writing by role
# ---------------------------------------------------------------------------
def role_of(page_or_tpl):
    """{field name: role} for the fields with a role."""
    return {n: r for r, n in mapping(page_or_tpl).items()}


def read(page_or_tpl):
    """The title block's texts with each field that has a role under the
    role's name ({} without a title block)."""
    tpl = _template(page_or_tpl)
    if tpl is None:
        return {}
    raw = dict(tpl.EditableTexts)
    rename = role_of(tpl)
    return {rename.get(k, k): v for k, v in raw.items()}


def write(page_or_tpl, texts):
    """Write texts keyed as read() gives them (roles, or the template's own
    names) back into the template. Returns {field name: value} changed."""
    tpl = _template(page_or_tpl)
    if tpl is None:
        return {}
    raw = dict(tpl.EditableTexts)
    m = mapping(tpl)
    changed = {}
    for k, v in texts.items():
        name = m.get(k, k)
        if name in raw and raw[name] != v:
            raw[name] = v
            changed[name] = v
    if changed:
        tpl.EditableTexts = raw
    return changed


def field_for(page_or_tpl, role):
    """The template's field for a role, or None."""
    tpl = _template(page_or_tpl)
    if tpl is None:
        return None
    name = mapping(tpl).get(role)
    return name if name in dict(tpl.EditableTexts) else None
