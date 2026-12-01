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
        "dim_size", "arrow_size", "arrow_style",
        "text_size", "font", "caption_size", "caption_font",
        "thick", "thin", "hidden_new", "marks_new", "gears_simplified")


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
    return {"standard": standards.setting(),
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
            "gears_simplified": dk.GetBool("SimplifiedGears", True)}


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
        standards.set_setting(s["standard"])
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
    if s.get("standard") != was.get("standard"):
        # captions, weld lines and dimension style follow a changed standard
        # (not otherwise: a sheet drawn to another standard keeps its own)
        try:
            n += standards.apply_to_page(page) or 0
        except Exception as e:
            App.Console.PrintWarning("DrawingKit properties: standard: %s\n" % e)
    every = page.getAllViews() if hasattr(page, "getAllViews") else page.Views
    for v in every:
        try:
            if v.isDerivedFrom("TechDraw::DrawViewDimension") or \
                    v.isDerivedFrom("TechDraw::DrawViewBalloon"):
                if style_dimension(v, s):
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
    if PAGE_PROP not in page.PropertiesList:
        page.addProperty("App::PropertyString", PAGE_PROP, "DrawingKit",
                         "Drawing properties last applied to this sheet")
        page.setEditorMode(PAGE_PROP, 2)
    setattr(page, PAGE_PROP, json.dumps(s, sort_keys=True))
    return n


def save_file(s, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"drawingkit_properties": clean(s)}, f, indent=2, sort_keys=True)


def load_file(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("Not a DrawingKit properties file")
    return clean(data.get("drawingkit_properties", data))


def new_views(views):
    """What new views get from the settings: hidden lines now (a property);
    centre marks are left to the caller, once the views are drawn."""
    from . import core
    if App.ParamGet(PREFS).GetBool("HiddenOnNewViews", False):
        core.set_hidden_lines(list(views), True)
    return App.ParamGet(PREFS).GetBool("MarksOnNewViews", False)
