# SPDX-License-Identifier: LGPL-2.1-or-later
"""Drawing properties: one set of drawing settings, as Onshape's Drawing
properties panel.

The settings are DrawingKit's and TechDraw's own: the drawing standard,
the projection, dimension precision, text, arrows and line weights,
captions, and what new views get. Applying them changes everything already
on a sheet and makes them the defaults new items are made with (TechDraw's
own dimensions follow its preferences, which are set too). A copy is kept
with the sheet, and they can be saved to a file and loaded from one, e.g. a
company file on a shared drive.
"""

import json

import FreeCAD as App

PREFS = "User parameter:BaseApp/Preferences/Mod/DrawingKit"
TD_DIMS = "User parameter:BaseApp/Preferences/Mod/TechDraw/Dimensions"
PAGE_PROP = "DrawingKitProperties"

# TechDraw's arrowhead styles, in the order of its ArrowStyle setting
ARROW_STYLES = ["Filled arrow", "Open arrow", "Tick", "Dot", "Open circle", "Fork",
                "Filled triangle", "None"]

KEYS = ("standard", "projection", "decimals", "show_units",
        "leading_zero", "trailing_zeros",
        "dim_size", "arrow_size", "arrow_style", "dim_colour",
        "text_size", "font", "note_colour", "caption_size", "caption_font",
        "detail_label",
        "thick", "thin", "centre_colour", "hidden_new", "marks_new", "gears_simplified")

# zero before the point: as the standard (ASME inch drops it), always, never
LEAD_PREF = "LeadingZero"
LEADING = [("auto", "As the standard"), ("keep", "Always (0.50)"),
           ("drop", "Never (.50)")]
# zeros at the end: as made (TechDraw drops them, DrawingKit's edits keep
# them), always kept, always dropped
TRAIL_PREF = "TrailingZeros"
TRAILING = [("auto", "As made"), ("keep", "Keep (12.50)"), ("drop", "Drop (12.5)")]
# the caption of a detail view
DETAIL_PREF = "DetailLabel"
DETAIL_LABELS = [("auto", "As the standard"),
                 ("detail_scale", "DETAIL B SCALE 2 : 1"),
                 ("detail_paren", "DETAIL B (2 : 1)"),
                 ("letter_paren", "B (2 : 1)"),
                 ("detail", "DETAIL B"),
                 ("letter", "B")]
# colour per kind of annotation (#rrggbb)
COLOUR_PREFS = {"dim_colour": "DimensionColour", "note_colour": "NoteColour",
                "centre_colour": "CentreColour"}
BLACK = "#000000"
TD_DIM_COLOUR = ("User parameter:BaseApp/Preferences/Mod/TechDraw/Dimensions", "Color")
LOCK_PROP = "DrawingKitPropertiesLocked"


def _pref(name, default, choices):
    try:
        v = App.ParamGet(PREFS).GetString(name, default) or default
    except Exception:
        v = default
    return v if v in [c for c, _ in choices] else default


def leading_zero():
    return _pref(LEAD_PREF, "auto", LEADING)


def trailing_zeros():
    return _pref(TRAIL_PREF, "auto", TRAILING)


def detail_label():
    return _pref(DETAIL_PREF, "auto", DETAIL_LABELS)


def _hex(v):
    v = str(v or "").strip()
    if len(v) == 7 and v.startswith("#"):
        try:
            int(v[1:], 16)
            return v.lower()
        except ValueError:
            pass
    return BLACK


def colour(key):
    """'#rrggbb' for 'dim_colour', 'note_colour' or 'centre_colour'."""
    try:
        return _hex(App.ParamGet(PREFS).GetString(COLOUR_PREFS[key], BLACK))
    except Exception:
        return BLACK


def rgb(hexs):
    """'#ff8000' -> (1.0, 0.502, 0.0)"""
    h = _hex(hexs)
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (1, 3, 5))


def is_locked(page):
    return bool(getattr(page, LOCK_PROP, False))


def set_locked(page, on):
    if LOCK_PROP not in page.PropertiesList:
        page.addProperty("App::PropertyBool", LOCK_PROP, "DrawingKit",
                         "Drawing properties come from the company file and are not changed by hand")
        page.setEditorMode(LOCK_PROP, 2)
    setattr(page, LOCK_PROP, bool(on))


def company():
    """The drawing properties in the company file (the title block's), or {}."""
    from . import titleblock
    path = titleblock.company_file()
    if not path:
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return clean(data.get(FILE_KEY, {})) if isinstance(data, dict) else {}


def save_company(s, path=None):
    """Write the drawing properties into the company file, keeping what else
    it holds (the title block defaults)."""
    from . import titleblock
    path = path or titleblock.company_file()
    if not path:
        raise ValueError("No company file chosen")
    data = {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        pass
    if not isinstance(data, dict):
        data = {}
    data[FILE_KEY] = clean(s)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2, ensure_ascii=False, sort_keys=True)
        f.write("\n")
    return path


FILE_KEY = "drawingkit_properties"


def current(page=None):
    """The settings as they stand now (the page's projection if given)."""
    from . import annot, fonts, lineweights, standards
    td = App.ParamGet(TD_DIMS)
    dk = App.ParamGet(PREFS)
    thick, thin = lineweights.weights() or lineweights.PRESETS[0][1:]
    csize, cfont = fonts.caption_style()
    if td.GetBool("UseGlobalDecimals", True):
        dec = App.ParamGet("User parameter:BaseApp/Preferences/Units").GetInt("Decimals", 2)
    else:
        dec = td.GetInt("AltDecimals", 2)
    proj = str(page.ProjectionType) if page is not None else \
        ("First angle" if standards.default_first_angle() else "Third angle")
    return {"standard": standards.choice(),
            "projection": proj,
            "decimals": int(dec),
            "show_units": td.GetBool("ShowUnits", False),
            "dim_size": td.GetFloat("FontSize", 3.5) or 3.5,
            "arrow_size": td.GetFloat("ArrowSize", 3.5) or 3.5,
            "arrow_style": max(0, min(len(ARROW_STYLES) - 1, td.GetInt("ArrowStyle", 0))),
            "text_size": annot.default_size(),
            "font": annot.default_font(),
            "caption_size": csize, "caption_font": cfont,
            "thick": thick, "thin": thin,
            "hidden_new": dk.GetBool("HiddenOnNewViews", False),
            "marks_new": dk.GetBool("MarksOnNewViews", False),
            "gears_simplified": dk.GetBool("SimplifiedGears", True),
            "leading_zero": leading_zero(), "trailing_zeros": trailing_zeros(),
            "detail_label": detail_label(),
            "dim_colour": colour("dim_colour"), "note_colour": colour("note_colour"),
            "centre_colour": colour("centre_colour")}


def stored(page):
    """The settings kept with a sheet when they were last applied, or {}."""
    try:
        return json.loads(getattr(page, PAGE_PROP, "") or "{}")
    except ValueError:
        return {}


def clean(s, base=None):
    """``s`` with only known keys, missing ones from ``base``."""
    out = dict(base or {})
    out.update({k: v for k, v in (s or {}).items() if k in KEYS})
    return out


def set_defaults(s):
    """Make the settings the defaults new items are made with."""
    from . import annot, fonts, lineweights, standards
    td = App.ParamGet(TD_DIMS)
    dk = App.ParamGet(PREFS)
    if "standard" in s:
        standards.set_choice(s["standard"])
    if "decimals" in s:
        td.SetBool("UseGlobalDecimals", False)
        td.SetInt("AltDecimals", int(s["decimals"]))
    if "show_units" in s:
        td.SetBool("ShowUnits", bool(s["show_units"]))
    if s.get("dim_size"):
        td.SetFloat("FontSize", float(s["dim_size"]))
    if s.get("arrow_size"):
        td.SetFloat("ArrowSize", float(s["arrow_size"]))
    if "arrow_style" in s:
        td.SetInt("ArrowStyle", int(s["arrow_style"]))
    annot.set_defaults(s.get("text_size"), s.get("font"))
    if s.get("caption_size") or s.get("caption_font"):
        if (s.get("caption_size"), s.get("caption_font")) != fonts.caption_style():
            fonts.set_caption_style(s.get("caption_size"), s.get("caption_font"))
    if s.get("thick") and s.get("thin"):
        lineweights.set_weights(s["thick"], s["thin"])
    dk.SetBool("HiddenOnNewViews", bool(s.get("hidden_new")))
    dk.SetBool("MarksOnNewViews", bool(s.get("marks_new")))
    if "gears_simplified" in s:
        dk.SetBool("SimplifiedGears", bool(s["gears_simplified"]))
    for key, name, choices in (("leading_zero", LEAD_PREF, LEADING),
                               ("trailing_zeros", TRAIL_PREF, TRAILING),
                               ("detail_label", DETAIL_PREF, DETAIL_LABELS)):
        if s.get(key) in [c for c, _ in choices]:
            dk.SetString(name, s[key])
    for key, name in COLOUR_PREFS.items():
        if key in s:
            dk.SetString(name, _hex(s[key]))
    if "dim_colour" in s:
        # TechDraw's own new dimensions and balloons: 0xRRGGBBAA
        r, g, b = (int(round(c * 255)) for c in rgb(s["dim_colour"]))
        App.ParamGet(TD_DIM_COLOUR[0]).SetUnsigned(TD_DIM_COLOUR[1],
                                                   (r << 24) | (g << 16) | (b << 8))
    # new dimensions get the places and the trailing zeros (TechDraw's own
    # format preference wins over its decimals one when set)
    if "decimals" in s:
        letter = "f" if trailing_zeros() == "keep" else "w"
        if trailing_zeros() == "auto":
            cur = td.GetString("formatSpec", "")
            letter = "w" if cur.endswith("w") or not cur else "f"
        td.SetString("formatSpec", "%%.%d%s" % (int(s["decimals"]), letter))


def style_dimension(obj, s=None):
    """A dimension or balloon in the settings' text size, arrowheads and
    units. Returns True if anything was set."""
    s = s or current()
    vo = getattr(obj, "ViewObject", None)
    done = False
    if vo is not None:
        for prop, key in (("Fontsize", "dim_size"), ("Arrowsize", "arrow_size")):
            if prop in vo.PropertiesList and s.get(key):
                try:
                    old = getattr(vo, prop)
                    if abs(float(getattr(old, "Value", old)) - float(s[key])) > 1e-9:
                        setattr(vo, prop, float(s[key]))
                        done = True
                except Exception:
                    pass
        if "ArrowStyle" in vo.PropertiesList and "arrow_style" in s:
            try:
                name = ARROW_STYLES[int(s["arrow_style"])]
                if vo.ArrowStyle != name:
                    vo.ArrowStyle = name
                    done = True
            except Exception:
                pass
        if "Font" in vo.PropertiesList and s.get("font") and vo.Font != s["font"]:
            vo.Font = s["font"]
            done = True
        if "Color" in vo.PropertiesList and s.get("dim_colour"):
            want = rgb(s["dim_colour"])
            try:
                have = tuple(vo.Color)[:3]
            except Exception:
                have = None
            if have is None or any(abs(a - b) > 0.003 for a, b in zip(have, want)):
                vo.Color = want
                done = True
    if obj.isDerivedFrom("TechDraw::DrawViewDimension") and "show_units" in s \
            and "ShowUnits" in obj.PropertiesList and bool(obj.ShowUnits) != bool(s["show_units"]):
        obj.ShowUnits = bool(s["show_units"])
        done = True
    return done


def apply_page(page, s):
    """Apply the settings to everything on ``page`` and keep them as the
    defaults for new items. Returns the number of items changed."""
    from . import annot, core, lineweights, standards
    was = clean(stored(page), current(page))
    s = clean(s, was)
    set_defaults(s)
    n = 0
    proj = s.get("projection")
    # only when it was changed: views are laid out again (a group may also
    # have a projection of its own, which is then left alone)
    if proj in ("First angle", "Third angle") and str(page.ProjectionType) != proj:
        page.ProjectionType = proj
        for v in page.Views:
            if v.isDerivedFrom("TechDraw::DrawProjGroup") and str(v.ProjectionType) != "Default":
                v.ProjectionType = proj
        n += 1
    if s.get("standard") != was.get("standard") or \
            s.get("detail_label") != was.get("detail_label"):
        # captions, weld lines and dimension style follow a changed standard
        # (not otherwise: a sheet drawn to another standard keeps its own)
        try:
            n += standards.apply_to_page(page) or 0
        except Exception as e:
            App.Console.PrintWarning("DrawingKit properties: standard: %s\n" % e)
    zeros = any(s.get(k) != was.get(k) for k in ("leading_zero", "trailing_zeros"))
    every = page.getAllViews() if hasattr(page, "getAllViews") else page.Views
    for v in every:
        try:
            if v.isDerivedFrom("TechDraw::DrawViewDimension") or \
                    v.isDerivedFrom("TechDraw::DrawViewBalloon"):
                if style_dimension(v, s):
                    n += 1
                if zeros and v.isDerivedFrom("TechDraw::DrawViewDimension"):
                    from . import dims
                    if dims.restyle_numbers(v):
                        n += 1
            elif annot.is_annotation(v) and getattr(v, annot.KIND, "") != "hatch":
                before = annot.text_style(v)
                if before == (s.get("text_size") or before[0], s.get("font") or before[1]):
                    continue                      # already so: not drawn again
                if annot.set_text_style(v, s.get("text_size"), s.get("font")):
                    n += 1
                    if annot.is_note(v):
                        annot.keep_in_frame(page, v)    # grown: still on the sheet
        except Exception as e:
            App.Console.PrintWarning("DrawingKit properties: %s: %s\n" % (v.Label, e))
    if s.get("thick") and s.get("thin"):
        n += lineweights.apply_page(page, float(s["thick"]), float(s["thin"]))
    elif s.get("centre_colour") != was.get("centre_colour"):
        n += core.refresh_center_marks(core.part_views(page))
    if PAGE_PROP not in page.PropertiesList:
        page.addProperty("App::PropertyString", PAGE_PROP, "DrawingKit",
                         "Drawing properties last applied to this sheet")
        page.setEditorMode(PAGE_PROP, 2)
    setattr(page, PAGE_PROP, json.dumps(s, sort_keys=True))
    return n


def save_file(s, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump({FILE_KEY: clean(s)}, f, indent=2, sort_keys=True)


def load_file(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("Not a DrawingKit properties file")
    return clean(data.get(FILE_KEY, data))


def new_views(views):
    """What new views get from the settings: hidden lines now (a property);
    centre marks are left to the caller, once the views are drawn."""
    from . import core
    if App.ParamGet(PREFS).GetBool("HiddenOnNewViews", False):
        core.set_hidden_lines(list(views), True)
    return App.ParamGet(PREFS).GetBool("MarksOnNewViews", False)
