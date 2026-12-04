# SPDX-License-Identifier: LGPL-2.1-or-later
"""One drawing standard for the whole kit: ISO or ASME.

By default DrawingKit follows TechDraw's own dimension standard preference
(ISO Oriented/Referencing -> ISO, ASME Inlined/Referencing -> ASME), so
it never mixes conventions with TechDraw. The Drawing standard button sets
it explicitly. What follows it:

* section and detail captions: ASME "SECTION A-A", "DETAIL B SCALE 2 : 1";
  ISO "A-A", "B (2 : 1)"
* new sheets: ISO first-angle, ASME third-angle projection (when set
  explicitly; on Auto, TechDraw's own projection preference stays)
* dimension style of dimensions DrawingKit makes (when set explicitly)
* tolerance frames: only that standard's symbols and modifiers
  (ISO 1101: CZ, UZ; ASME Y14.5: Ⓤ, Ⓢ, ST, CF, dynamic profile, translation;
  ASME Y14.5-2018 has no symmetry or concentricity)
* weld symbols: ISO 2553's dashed identification line, none for AWS A2.4
"""

import FreeCAD as App

PREFS = "User parameter:BaseApp/Preferences/Mod/DrawingKit"
TD_DIMS = "User parameter:BaseApp/Preferences/Mod/TechDraw/Dimensions"
CHOICES = [("auto", "Auto (as TechDraw)"), ("ISO", "ISO"), ("ASME", "ASME")]
# the standard and its unit in one choice (DrawingKit's own title blocks
# follow both); "auto" leaves the unit as it is
UNIT_CHOICES = [("auto", "Auto (as TechDraw)"), ("ISO-mm", "ISO (mm)"),
                ("ASME-in", "ASME (inch)"), ("ASME-mm", "ASME (mm)")]
UNITS = "User parameter:BaseApp/Preferences/Units"
INCH_SCHEMAS = (2, 3, 5)          # FreeCAD's unit systems that write inches


def unit():
    """'in' or 'mm': the unit FreeCAD writes values in."""
    try:
        schema = App.ParamGet(UNITS).GetInt("UserSchema", 0)
    except Exception:
        schema = 0
    return "in" if schema in INCH_SCHEMAS else "mm"


def set_unit(u):
    """Make FreeCAD write values in ``u`` ('in' / 'mm'), if it doesn't yet:
    Imperial decimal for inches, Standard (mm, kg, s) for millimetres.
    Returns True if it changed."""
    if u not in ("in", "mm"):
        raise ValueError("Unit must be in or mm")
    if unit() == u:
        return False
    schema = 3 if u == "in" else 0
    App.ParamGet(UNITS).SetInt("UserSchema", schema)
    try:
        App.Units.setSchema(schema)          # now, not only after a restart
    except Exception:
        pass
    return True


def choice():
    """The standard and unit as one of UNIT_CHOICES."""
    s = setting()
    if s == "auto":
        return "auto"
    if s == "ISO":
        return "ISO-mm"
    return "ASME-in" if unit() == "in" else "ASME-mm"


def as_choice(value):
    """A stored 'ISO' / 'ASME' (DrawingKit before units were part of it)
    as one of UNIT_CHOICES, with the unit FreeCAD is set to now."""
    if value == "ISO":
        return "ISO-mm"
    if value == "ASME":
        return "ASME-in" if unit() == "in" else "ASME-mm"
    return value


def set_choice(value):
    """Set the standard (and the unit) from one of UNIT_CHOICES; plain
    'ISO' / 'ASME' set the standard only."""
    if value in ("auto", "ISO", "ASME"):
        set_setting(value)
        return
    std, _, u = str(value).partition("-")
    if std not in ("ISO", "ASME") or u not in ("in", "mm"):
        raise ValueError("Unknown standard %r" % value)
    set_setting(std)
    set_unit(u)


def setting():
    try:
        v = App.ParamGet(PREFS).GetString("Standard", "auto") or "auto"
    except Exception:
        v = "auto"
    return v if v in ("auto", "ISO", "ASME") else "auto"


def set_setting(value):
    if value not in ("auto", "ISO", "ASME"):
        raise ValueError("Standard must be auto, ISO or ASME")
    App.ParamGet(PREFS).SetString("Standard", value)


def techdraw_standard():
    """ISO or ASME from TechDraw's dimension standard preference."""
    try:
        i = App.ParamGet(TD_DIMS).GetInt("StandardAndStyle", 0)
    except Exception:
        i = 0
    return "ASME" if i >= 2 else "ISO"


def current():
    s = setting()
    return techdraw_standard() if s == "auto" else s


def is_asme():
    return current() == "ASME"


def explicit():
    """True if the user chose a standard (not Auto)."""
    return setting() != "auto"


# ---------------------------------------------------------------------------
# What follows the standard
# ---------------------------------------------------------------------------
def diameter_sign():
    """The diameter sign: TechDraw's own preference (Preferences > TechDraw >
    Dimensions > Diameter symbol), '⌀' unless set (e.g. to 'Ø')."""
    try:
        s = App.ParamGet("User parameter:BaseApp/Preferences/Mod/TechDraw/Dimensions") \
            .GetString("DiameterSymbol", "⌀").strip()
    except Exception:
        s = ""
    return s or "⌀"


DIAMETER_SIGNS = ("⌀", "Ø", "∅")


def section_caption(letter, std=None, scale_txt=None):
    """'SECTION A-A' (ASME) or 'A-A' (ISO); with ``scale_txt`` (a section
    drawn at its own scale) 'SECTION A-A SCALE 2 : 1' or 'A-A (2 : 1)'."""
    std = std or current()
    cap = ("SECTION %s-%s" if std == "ASME" else "%s-%s") % (letter, letter)
    if scale_txt:
        scale_txt = scale_txt.replace(":", " : ") if " : " not in scale_txt else scale_txt
        cap += (" SCALE %s" if std == "ASME" else " (%s)") % scale_txt
    return cap


DETAIL_FORMATS = {"detail_scale": "DETAIL %(l)s SCALE %(s)s",
                  "detail_paren": "DETAIL %(l)s (%(s)s)",
                  "letter_paren": "%(l)s (%(s)s)",
                  "detail": "DETAIL %(l)s",
                  "letter": "%(l)s"}


def detail_caption(letter, scale_txt, std=None, style=None):
    """'DETAIL B SCALE 2 : 1' (ASME) or 'B (2 : 1)' (ISO), unless the
    Drawing properties pick another label style."""
    std = std or current()
    scale_txt = scale_txt.replace(":", " : ") if " : " not in scale_txt else scale_txt
    if style is None:
        from . import props
        style = props.detail_label()
    if style not in DETAIL_FORMATS:
        style = "detail_scale" if std == "ASME" else "letter_paren"
    return DETAIL_FORMATS[style] % {"l": letter, "s": scale_txt}


def default_first_angle(std=None):
    return (std or current()) == "ISO"


def weld_dashed_line(std=None):
    """ISO 2553 system A draws the dashed identification line; AWS A2.4
    (used with ASME drawings) does not."""
    return (std or current()) == "ISO"


# frame symbols per standard
ASME_ONLY_ZONES = ("DP", "ST")
ISO_ONLY_ZONES = ("CZ",)
NOT_IN_ASME_2018 = ("symmetry", "concentricity")


def frame_zones(std=None):
    """Zone modifiers the frame pop-up offers."""
    std = std or current()
    base = ["U", "P", "F", "T"]
    return base + (list(ASME_ONLY_ZONES) if std == "ASME" else list(ISO_ONLY_ZONES))


def tolerance_modifiers(std=None):
    """Material-condition modifiers for the tolerance (ISO has no RFS)."""
    return ["", "MMC", "LMC"] + (["RFS"] if (std or current()) == "ASME" else [])


def datum_modifiers(std=None):
    return ["", "MMC", "LMC"] + (["RFS", "TR"] if (std or current()) == "ASME" else [])


def has_cf(std=None):
    return (std or current()) == "ASME"


def characteristic_note(name, std=None):
    """'' or a short note shown next to a characteristic in the pop-up."""
    if (std or current()) == "ASME" and name in NOT_IN_ASME_2018:
        return "not in ASME Y14.5-2018"
    return ""


def dimension_style(referencing=False, std=None):
    std = std or current()
    if std == "ASME":
        return "ASME Referencing" if referencing else "ASME Inlined"
    return "ISO Referencing" if referencing else "ISO Oriented"


def style_dimension(dim, referencing=False):
    """Give a DrawingKit-made dimension the chosen standard's style (only
    when the standard was set explicitly; on Auto TechDraw's default stays).
    GUI only (a display property)."""
    if not explicit():
        return False
    vo = getattr(dim, "ViewObject", None)
    if vo is None or "StandardAndStyle" not in vo.PropertiesList:
        return False
    vo.StandardAndStyle = dimension_style(referencing)
    return True


AUTO_STYLE = "DrawingKitAutoReferencing"


def text_outside(dim):
    """True if a straight dimension's text sits beyond its extension lines
    (along the dimension line), False if between them, None if unknown."""
    if dim.Type not in ("Distance", "DistanceX", "DistanceY") or not dim.References2D:
        return None
    from . import annot, core
    try:
        p0, p1, (ux, uy) = annot.dimension_ends(dim)
    except Exception:
        return None
    view = dim.References2D[0][0]
    cx, cy = core.view_center(view)
    lx, ly = cx + float(dim.X), cy + float(dim.Y)
    t0, t1 = p0[0] * ux + p0[1] * uy, p1[0] * ux + p1[1] * uy
    t = lx * ux + ly * uy
    lo, hi = min(t0, t1), max(t0, t1)
    return t < lo - 0.5 or t > hi + 0.5


ARROW_ROOM = 3.5     # paper mm an arrowhead and a little gap take on each side


def _estimated_parts(dim, gap, s):
    """(value text, stacked tolerance text or '') a straight dimension will
    print, worked out from its ends (it may not have been recomputed yet).
    A ± tolerance is part of the value's line; a +/- pair or limits are
    stacked, in smaller text."""
    from . import dims, textlayer
    spec = dims.value_spec(dim) or "%.2w"
    value = gap / s
    if textlayer.values_unit() == "in":
        value /= 25.4
    text = textlayer._fmt(spec, value) if "%" in spec else spec
    stacked = ""
    if dim.ArbitraryTolerances and not dim.TheoreticalExact:
        over, under = dim.FormatSpecOverTolerance or "", dim.FormatSpecUnderTolerance or ""
        if dim.EqualTolerance:
            text += " ±" + over.lstrip("+±")
        else:
            stacked = max(over, under, key=len)    # the stacked pair is one wide
    return text, stacked


def _estimated_text(dim, gap, s):
    text, stacked = _estimated_parts(dim, gap, s)
    return text + (" " + stacked if stacked else "")


def tolerance_size():
    """TechDraw's stacked tolerance text size over the dimension's
    (Preferences > TechDraw > Dimensions: tolerance text scale)."""
    import FreeCAD as App
    try:
        v = App.ParamGet("User parameter:BaseApp/Preferences/Mod/TechDraw/Dimensions") \
            .GetFloat("TolSizeAdjust", 0.5)
        return v if v > 0 else 0.5
    except Exception:
        return 0.5


_STYLES = ["ISO Oriented", "ISO Referencing", "ASME Inlined", "ASME Referencing"]


def text_style(dim):
    """The dimension's TechDraw style name: its own when shown, else what
    a new one gets (the chosen standard's, or TechDraw's preference)."""
    vo = getattr(dim, "ViewObject", None)
    try:
        if vo is not None and "StandardAndStyle" in vo.PropertiesList:
            return str(vo.StandardAndStyle)
    except Exception:
        pass
    if explicit():
        return dimension_style()
    import FreeCAD as App
    try:
        i = App.ParamGet("User parameter:BaseApp/Preferences/Mod/TechDraw/Dimensions") \
            .GetInt("StandardAndStyle", 0)
        return _STYLES[i] if 0 <= i < len(_STYLES) else _STYLES[0]
    except Exception:
        return _STYLES[0]


def keep_text_clear(dim):
    """A straight dimension too short for its text (with its tolerance)
    between the extension lines gets the text outside, beyond the nearer
    end, as small dimensions are drawn (and its style then follows, see
    fit_text_style). True if it moved."""
    if dim.Type not in ("Distance", "DistanceX", "DistanceY") or not dim.References2D:
        return False
    from . import annot, core, fonts, clearance
    try:
        p0, p1, (ux, uy) = annot.dimension_ends(dim)
    except Exception:
        return False
    view = dim.References2D[0][0]
    s = core.view_scale(view)
    cx, cy = core.view_center(view)
    t0, t1 = p0[0] * ux + p0[1] * uy, p1[0] * ux + p1[1] * uy
    lo, hi = min(t0, t1), max(t0, t1)
    gap = hi - lo
    lx, ly = cx + float(dim.X), cy + float(dim.Y)
    t = lx * ux + ly * uy
    try:
        fs = clearance._dim_font(dim)
        font = fonts.dimension_font(dim)
        text, stacked = _estimated_parts(dim, gap, s)
        adj = tolerance_size()
        width = fonts.dimension_text_width(text, fs, font)
        if stacked:
            width += fonts.dimension_text_width(stacked, fs * adj, font)
    except Exception:
        return False
    style = text_style(dim)
    # ISO Oriented turns the text along the line; the other styles keep it
    # level, so along an up-and-down line it takes only its height
    along = "Oriented" in style or abs(ux) >= abs(uy)
    height = fs * max(1.5, 2.4 * adj) if stacked else fs * 1.5
    size = width if along else height
    inline = along and "Oriented" not in style
    # level text on the line's own run, outside: clear of the arrow's tail
    # (TechDraw draws it across the text, over the gap it cuts for it)
    half = size / 2.0 + (tail_room(dim, fs) if inline else ARROW_ROOM)
    if t < lo - 0.5 or t > hi + 0.5:
        # outside already: only make sure the text clears the extension line
        # and the arrow's tail
        if inline:
            inner = half
            if lo - inner < t < lo - 0.5:
                new_t = lo - inner
            elif hi + 0.5 < t < hi + inner:
                new_t = hi + inner
            else:
                return False
            dim.X = float(dim.X) + ux * (new_t - t)
            dim.Y = float(dim.Y) + uy * (new_t - t)
            return True
        return False
    if "Oriented" in style:
        need = size + 1.0                  # above the line: the arrows don't meet it
    else:
        # on the line: TechDraw always draws each arrow with a tail twice
        # the arrow's length, across the text if it is in the way
        need = size + 0.4 * fs + 4.0 * _arrow_size(dim) + 1.0
    if need <= gap and (along or not _level_text_on_view(dim, view, lx, ly, width, height)):
        return False                       # it fits
    new_t = lo - half if t - lo <= hi - t else hi + half
    dim.X = float(dim.X) + ux * (new_t - t)
    dim.Y = float(dim.Y) + uy * (new_t - t)
    return True


def tail_room(dim, fs):
    """Paper mm from an extension line to text on the line's run outside
    it: the arrow's tail (twice its length), the label's padding and a gap."""
    return 2.0 * _arrow_size(dim) + 0.2 * fs + 1.0


def _arrow_size(dim):
    vo = getattr(dim, "ViewObject", None)
    try:
        return float(getattr(vo.Arrowsize, "Value", vo.Arrowsize))
    except Exception:
        pass
    import FreeCAD as App
    try:
        v = App.ParamGet("User parameter:BaseApp/Preferences/Mod/TechDraw/Dimensions") \
            .GetFloat("ArrowSize", 3.5)
        return v if v > 0 else 3.5
    except Exception:
        return 3.5


def _level_text_on_view(dim, view, lx, ly, width, height, gap=1.0):
    """True if level text centred on an up-and-down dimension line beside
    a view (the line itself off the view) would run onto that view."""
    from . import core
    page = view.findParentPage() if hasattr(view, "findParentPage") else None
    if page is None:
        return False
    box = (lx - width / 2.0 - gap, ly - height / 2.0, lx + width / 2.0 + gap, ly + height / 2.0)
    for v in core.part_views(page):
        try:
            b = core.view_box(v)
        except Exception:
            continue
        if b is None:
            continue
        if b[0] <= lx <= b[2] and b[1] <= ly <= b[3]:
            continue                       # placed inside this view on purpose
        if box[0] < b[2] and box[2] > b[0] and box[1] < b[3] and box[3] > b[1]:
            return True
    return False


def _level_line(dim):
    """True if a straight dimension's line runs more across than up and
    down (level text lies along it)."""
    from . import annot
    try:
        _p0, _p1, (ux, uy) = annot.dimension_ends(dim)
    except Exception:
        return False
    return abs(ux) >= abs(uy)


def fit_text_style(dim):
    """ASME Inlined runs a sloping or up-and-down dimension line through
    level text placed outside the extension lines; such a dimension is
    drawn ASME Referencing (the text on its own short line) instead, and
    back to Inlined when its text is between the extension lines again (or
    the line is level: Inlined cuts a level line round the text, while
    Referencing would run it through). Styles set by hand are left alone.
    GUI only. Returns True if the style changed."""
    vo = getattr(dim, "ViewObject", None)
    if vo is None or "StandardAndStyle" not in vo.PropertiesList:
        return False
    style = str(vo.StandardAndStyle)
    auto = AUTO_STYLE in dim.PropertiesList and getattr(dim, AUTO_STYLE)
    if style not in ("ASME Inlined", "ASME Referencing") or (style == "ASME Referencing" and not auto):
        return False
    out = text_outside(dim)
    if out is None:
        return False
    if out and _level_line(dim):
        # a level line: Referencing puts it at the text's mid-height and
        # never breaks it, so it runs through the text; Inlined cuts it
        out = False
    if out and style == "ASME Inlined":
        before = _line_x(dim)
        vo.StandardAndStyle = "ASME Referencing"
        if AUTO_STYLE not in dim.PropertiesList:
            dim.addProperty("App::PropertyBool", AUTO_STYLE, "DrawingKit",
                            "Drawn ASME Referencing by DrawingKit while its text is outside")
            dim.setEditorMode(AUTO_STYLE, 2)
        setattr(dim, AUTO_STYLE, True)
        _keep_line(dim, before)
        return True
    if not out and style == "ASME Referencing" and auto:
        before = _line_x(dim)
        vo.StandardAndStyle = "ASME Inlined"
        setattr(dim, AUTO_STYLE, False)
        _keep_line(dim, before)
        return True
    return False


def _line_x(dim):
    """Page x of an up-and-down dimension line (None for any other): in
    the Referencing style TechDraw draws it at the end of the text's short
    line, half the text's width from where Inlined has it."""
    from . import annot
    try:
        (x0, _), (x1, _), (ux, uy) = annot.dimension_ends(dim)
    except Exception:
        return None
    if abs(ux) > 1e-6:
        return None
    drawn = _drawn_line_x(dim)
    return drawn if drawn is not None else x0


def _drawn_line_x(dim):
    """Page x of the up-and-down dimension line as TechDraw last drew it
    (redrawn now; on screen only). None when it can't be read."""
    from . import core
    try:
        import FreeCAD as App
        if not App.GuiUp:
            return None
        dim.touch()
        dim.recompute()
        a = dim.getArrowPositions()
        if len(a) < 2 or abs(a[0].x - a[1].x) > 1e-6 or (a[0] - a[1]).Length < 1e-9:
            return None
        view = dim.References2D[0][0]
        cx, _cy = core.view_center(view)
        return cx + float(a[0].x) * core.view_scale(view)
    except Exception:
        return None


def _keep_line(dim, before):
    """Slide the text sideways so the dimension line stays where it was
    when the style changes (a datum or frame on it stays on it, and the
    line doesn't jump onto the part)."""
    for _ in range(2):          # the second pass corrects any estimate left over
        after = _line_x(dim)
        if before is None or after is None or abs(after - before) < 0.05:
            return
        dim.X = float(dim.X) + (before - after)


def apply_to_page(page):
    """Bring an existing sheet's DrawingKit-made items into line with the
    current standard: section/detail captions, weld lines and the dimension
    style. Returns how many items changed."""
    from . import annot, core, captions
    n = 0
    std = current()
    for v in page.Views:
        try:
            if v.isDerivedFrom("TechDraw::DrawViewDetail"):
                cap = detail_caption(v.Reference, core.scale_text(core.view_scale(v)), std)
                if captions.text(v) != cap:
                    captions.set_text(v, cap)
                    n += 1
            elif v.isDerivedFrom("TechDraw::DrawViewSection"):
                own = None
                if v.ScaleType == "Custom":          # drawn at its own scale: say so
                    group = core.page_content(page)[0]
                    if group is None or abs(core.view_scale(v) - core.view_scale(group)) > 1e-9:
                        own = core.scale_text(core.view_scale(v))
                cap = section_caption(v.SectionSymbol, std, own)
                if captions.text(v) != cap:
                    captions.set_text(v, cap)
                    n += 1
            elif getattr(v, annot.KIND, "") == "weld":
                p = annot._params(v)
                want = weld_dashed_line(std)
                if bool(p.get("iso_line", True)) != want:
                    import json
                    p["iso_line"] = want
                    setattr(v, annot.PARAMS, json.dumps(p))
                    annot.render(v)
                    n += 1
            elif v.isDerivedFrom("TechDraw::DrawViewDimension") and explicit():
                vo = getattr(v, "ViewObject", None)
                if vo is not None and "StandardAndStyle" in vo.PropertiesList:
                    ref = "Referencing" in str(vo.StandardAndStyle)
                    want = dimension_style(ref, std)
                    if str(vo.StandardAndStyle) != want:
                        vo.StandardAndStyle = want
                        n += 1
        except Exception as e:
            App.Console.PrintWarning("DrawingKit standard: %s: %s\n" % (v.Label, e))
    return n
