# SPDX-License-Identifier: LGPL-2.1-or-later
"""Edit a TechDraw dimension the Onshape way: prefix/suffix text (e.g. '3X'),
decimals, tolerance (none, symmetric ±, deviation +/-), basic (boxed) and
reference (in parentheses).

TechDraw keeps all of this in the dimension's own properties (FormatSpec,
TheoreticalExact, EqualTolerance, OverTolerance, UnderTolerance...); this
module only reads and writes them, so the result is a normal dimension.
"""

import re

NUM = re.compile(r"%[-+ #0]*\d*(?:\.(\d+))?[fgw]")
TOL_TYPES = ["none", "symmetric", "deviation", "limits"]


def _is_angle(dim):
    return "Angle" in (dim.Type or "")


def _limits(dim, nominal, upper, lower, dp, after=""):
    """('60.05', '59.95'): the largest and smallest size allowed. ``upper``
    is the upper deviation, ``lower`` how far the lower one is below the
    nominal (negative for a fit above it, like p6). Text after the size
    ('AF', 'p6') goes on the upper line: TechDraw writes nothing after the
    stacked limits."""
    unit = "°" if _is_angle(dim) else ""
    return (tidy("%.*f" % (dp, nominal + float(upper))) + unit + after,
            tidy("%.*f" % (dp, nominal - float(lower))) + unit)


def shown_value(dim):
    """The measured value in the unit the sheet's values are written in
    (inches when FreeCAD shows lengths in inches)."""
    v = float(dim.getRawValue())
    if not _is_angle(dim):
        from . import textlayer
        if textlayer.values_unit() == "in":
            v /= 25.4
    return v


def _mm(q):
    try:
        return float(q.Value)
    except AttributeError:
        return float(q)


def read_dimension(dim):
    """Current settings of a dimension as a plain dict."""
    spec = value_spec(dim) or "%.2w"
    if is_limits(dim):
        over_text = strip_dual(dim.FormatSpecOverTolerance or "")
        m_ = re.match(r"\s*[-+]?\d*(?:\.(\d+))?°?", over_text)
        return {"before": spec.strip(), "after": over_text[m_.end():] if m_ else "",
                "decimals": len(m_.group(1)) if m_ and m_.group(1) else 0,
                "tol": "limits", "upper": _mm(dim.OverTolerance),
                "lower": -_mm(dim.UnderTolerance), "basic": False, "reference": False}
    m = NUM.search(spec)
    if m is None:
        before, after, decimals = spec, "", 2
    else:
        before, after = spec[:m.start()], spec[m.end():]
        decimals = int(m.group(1)) if m.group(1) is not None else 2
    reference = before.endswith("(") and after.startswith(")")
    if reference:
        before, after = before[:-1], after[1:]
    over, under = _mm(dim.OverTolerance), _mm(dim.UnderTolerance)
    if abs(over) < 1e-12 and abs(under) < 1e-12:
        tol = "none"
    elif dim.EqualTolerance:
        tol = "symmetric"
    else:
        tol = "deviation"
    return {"before": before, "after": after, "decimals": decimals,
            "tol": tol, "upper": over, "lower": abs(under) if tol == "symmetric" else -under,
            "basic": bool(dim.TheoreticalExact), "reference": reference}


def is_limits(dim):
    """A limit dimension: no value of its own (only text before it, like
    '⌀' or '3X'), the largest and smallest size written out stacked."""
    spec = dim.FormatSpec or ""
    if getattr(dim, FORMAT_PROP, ""):
        return False              # a value DrawingKit writes out (ASME inch)
    return bool(dim.Arbitrary) and "%" not in spec and bool(dim.ArbitraryTolerances) and \
        not dim.EqualTolerance


def set_dimension(dim, before="", after="", decimals=2, tol="none", upper=0.0, lower=0.0,
                  basic=False, reference=False, nominal=None, letter=None):
    """Write the settings into the dimension (see _set_dimension). A
    dimension drawn with its text on a reference line keeps its dimension
    line where it was: the line sits at the end of that reference line,
    so a wider text would otherwise move it onto the next feature."""
    from . import standards
    line = _referencing_line_x(dim)
    _set_dimension(dim, before, after, decimals, tol, upper, lower, basic, reference, nominal,
                   letter)
    try:
        if line is not None and _referencing_line_x(dim) is not None:
            standards._keep_line(dim, line)
    except Exception:
        pass
    return dim


def _referencing_line_x(dim):
    vo = getattr(dim, "ViewObject", None)
    try:
        if vo is None or "Referencing" not in str(vo.StandardAndStyle):
            return None
        from . import standards
        return standards._line_x(dim)
    except Exception:
        return None


def _set_dimension(dim, before="", after="", decimals=2, tol="none", upper=0.0, lower=0.0,
                   basic=False, reference=False, nominal=None, letter=None):
    """Write the settings into the dimension. A basic dimension has no
    tolerance (it is the theoretically exact value), so ``basic`` wins.
    ``tol='limits'`` writes the largest and smallest size (from the
    measured value, or ``nominal``) stacked, as a limit dimension.
    ``upper`` is the upper deviation and ``lower`` how far the lower one
    lies below the size: 0.05 for -0.05, and negative when both lie above
    it (a p6 shaft: upper 0.024, lower -0.015). A g6 shaft has both below:
    upper -0.005, lower 0.014."""
    if tol not in TOL_TYPES:
        raise ValueError("Tolerance type must be one of %s" % ", ".join(TOL_TYPES))
    if tol != "none" and abs(float(upper)) < 1e-12 and abs(float(lower)) < 1e-12:
        tol = "none"   # a zero tolerance would print as '± 0.00'
    if getattr(dim, FORMAT_PROP, ""):
        setattr(dim, FORMAT_PROP, "")     # written again below from the new spec
    nz = drop_leading_zero if no_leading_zero() else (lambda s: s)
    if tol == "limits" and not basic:
        if nominal is not None:
            _set_nominal(dim, float(nominal))   # kept: refresh_limits must not measure
        else:
            nominal = stored_nominal(dim)
            if nominal is None:
                nominal = shown_value(dim)
        dp = int(decimals)
        hi, lo = limit_texts(dim, nominal, upper, lower, dp, after.rstrip())
        prefix = before.strip()
        from . import standards
        if dim.Type == "Diameter" and not any(s in prefix for s in standards.DIAMETER_SIGNS):
            prefix = (prefix + " " + standards.diameter_sign()).strip()
        elif dim.Type == "Radius" and not prefix.endswith("R"):
            prefix = (prefix + " R").strip()
        dim.TheoreticalExact = False
        dim.Arbitrary = True
        dim.FormatSpec = (prefix + " ") if prefix else " "
        dim.EqualTolerance = False
        dim.OverTolerance = float(upper)
        dim.UnderTolerance = -float(lower)
        dim.ArbitraryTolerances = True
        dim.FormatSpecOverTolerance = hi
        dim.FormatSpecUnderTolerance = lo
        return dim
    _set_nominal(dim, None)
    num = "%%.%d%s" % (int(decimals), _letter(letter or "f"))
    if reference:
        num = "(" + num + ")"
    dim.Arbitrary = False
    dim.FormatSpec = "%s%s%s" % (before, num, after)
    dim.TheoreticalExact = bool(basic)
    dp = int(decimals)
    # The tolerance text is written out literally (ArbitraryTolerances):
    # FreeCAD 1.1 prints small tolerances in the unit schema's sub-unit
    # without the unit (0.05 mm came out as "± 50").
    if basic or tol == "none":
        dim.ArbitraryTolerances = False
        dim.FormatSpecOverTolerance = "%%+.%dw" % dp
        dim.FormatSpecUnderTolerance = "%%+.%dw" % dp
        dim.EqualTolerance = True
        dim.OverTolerance = 0.0
        dim.UnderTolerance = 0.0
    elif tol == "symmetric":
        u = abs(float(upper))
        dim.EqualTolerance = True
        dim.OverTolerance = u
        dim.UnderTolerance = -u
        dim.ArbitraryTolerances = True
        dim.FormatSpecOverTolerance = nz(tidy("%.*f" % (dp, u)))
        dim.FormatSpecUnderTolerance = nz(tidy("%.*f" % (dp, -u)))
    else:
        u, l_ = float(upper), -float(lower)
        dim.EqualTolerance = False
        dim.OverTolerance = u
        dim.UnderTolerance = l_
        dim.ArbitraryTolerances = True
        dim.FormatSpecOverTolerance = nz(tidy("%+.*f" % (dp, u)))
        dim.FormatSpecUnderTolerance = nz(tidy("%+.*f" % (dp, l_)))
    style_value(dim)
    try:
        # a tolerance can make the text too wide for a short dimension
        from . import standards
        if standards.keep_text_clear(dim):
            standards.fit_text_style(dim)
    except Exception:
        pass
    return dim


NOMINAL_PROP = "DrawingKitNominal"   # a limit dimension's size given by hand


def stored_nominal(dim):
    """The size a limit dimension was given by hand (set_dimension's
    ``nominal``), or None when its limits follow what it measures."""
    if NOMINAL_PROP not in dim.PropertiesList:
        return None
    text = getattr(dim, NOMINAL_PROP, "") or ""
    try:
        return float(text) if text.strip() else None
    except ValueError:
        return None


def _set_nominal(dim, value):
    if value is None:
        if NOMINAL_PROP in dim.PropertiesList:
            setattr(dim, NOMINAL_PROP, "")
        return
    if NOMINAL_PROP not in dim.PropertiesList:
        dim.addProperty("App::PropertyString", NOMINAL_PROP, "DrawingKit",
                        "Size the limits are written from, given by hand (empty: "
                        "the measured size)")
    setattr(dim, NOMINAL_PROP, repr(float(value)))


FORMAT_PROP = "DrawingKitFormat"     # the format spec behind a value written out
_LEAD = re.compile(r"(?<![\d.])0(?=\.\d)")


def no_leading_zero():
    """No zero before the point ('.500'): ASME Y14.5 inch values, or always
    or never as the Drawing properties say. TechDraw always writes one, so
    DrawingKit writes such values out."""
    from . import props, standards, textlayer
    how = props.leading_zero()
    if how != "auto":
        return how == "drop"
    return textlayer.values_unit() == "in" and standards.is_asme()


def trailing_zeros():
    """'auto' (as made), 'keep' or 'drop' (Drawing properties)."""
    from . import props
    return props.trailing_zeros()


def tidy(text):
    """A number as the trailing-zeros setting writes it ('12.50' -> '12.5'
    when they are dropped; else as it is)."""
    if trailing_zeros() == "drop":
        from . import textlayer
        return textlayer._drop_zeros(text or "")
    return text


def _letter(default="f"):
    """The format letter for a value: 'f' keeps trailing zeros, 'w' drops
    them."""
    how = trailing_zeros()
    return {"keep": "f", "drop": "w"}.get(how, default)


def drop_leading_zero(text):
    """'0.500' -> '.500', '+0.005' -> '+.005', '-0.005' -> '-.005'."""
    return _LEAD.sub("", text or "")


EQUAL_SIGN = " ± "      # as TechDraw joins a ± tolerance to its value


def equal_tolerance_text(dim):
    """' ± .002' for a ± tolerance TechDraw would add to the value, else ''.
    A value DrawingKit writes out (Arbitrary) gets no tolerance from
    TechDraw, so it is written in with the value."""
    try:
        if not dim.EqualTolerance or dim.TheoreticalExact or not dim.ArbitraryTolerances:
            return ""
        if abs(_mm(dim.OverTolerance)) < 1e-12:
            return ""
    except Exception:
        return ""
    over = re.sub(r"^\s*[+±]\s*", "", dim.FormatSpecOverTolerance or "")
    return EQUAL_SIGN + over if over else ""


def strip_equal_tolerance(dim, text):
    """A written-out value without the ± tolerance written in with it."""
    if getattr(dim, FORMAT_PROP, "") and EQUAL_SIGN in (text or ""):
        head, rest = text.split(EQUAL_SIGN, 1)
        m = re.search(r"\s\[[^\[\]]*\]", rest)
        if m:                         # the dual value: '25.40 [1.000 ± .002]'
            return head + " [" + m.group(0).strip()[1:-1].split(EQUAL_SIGN)[0] + "]" + \
                rest[m.end():]
        return head
    return text


def value_spec(dim):
    """The format spec a dimension's value goes through, even when DrawingKit
    writes the value out itself."""
    return getattr(dim, FORMAT_PROP, "") or dim.FormatSpec or ""


_TOKEN = re.compile(r"%([+]?)\.?(\d*)([fwgeFWG])")


def written_out(text, spec):
    """True if ``text`` is ``spec`` with its value written in (as
    style_value writes it), not text typed over it by hand."""
    m = _TOKEN.search(spec or "")
    if not m:
        return text == spec
    pat = re.escape(spec[:m.start()]) + r"[-+]?\d*\.?\d*" + re.escape(spec[m.end():])
    return re.fullmatch(pat, text or "") is not None


def _measured(dim):
    """The dimension's measured value in mm, or None while it has not
    measured yet (a dimension made by script before its first recompute
    reads 0)."""
    try:
        value = float(dim.getRawValue())
    except Exception:
        value = 0.0
    if abs(value) > 1e-9:
        return value
    try:
        dim.recompute()
        value = float(dim.getRawValue())
    except Exception:
        return None
    if abs(value) > 1e-9:
        return value
    # a real 0 (DistanceX along a vertical edge) has measured two points
    try:
        import FreeCAD as App
        pts = dim.getLinearPoints()
        if pts and len(pts) >= 2 and (App.Vector(pts[0]) - App.Vector(pts[1])).Length > 1e-9:
            return 0.0
    except Exception:
        pass
    return None


def style_value(dim, value=None):
    """Write the value of a dimension on an ASME inch sheet without its
    leading zero ('.500'), keeping its format spec to write it again when
    the model changes; back to TechDraw's own value otherwise. Limits,
    angles and values typed by hand are left alone. ``value`` is the size
    in mm when the caller knows it (else it is measured; a dimension that
    has not measured yet is left to TechDraw until refresh_values). True if
    it changed."""
    if _is_angle(dim):
        return False
    dual_on = dual(dim)
    changed_tol = _dual_deviations(dim, dual_on)
    own = FORMAT_PROP in dim.PropertiesList and bool(getattr(dim, FORMAT_PROP, ""))
    if own and dim.Arbitrary and not written_out(
            strip_dual(strip_equal_tolerance(dim, dim.FormatSpec)), getattr(dim, FORMAT_PROP)):
        # typed over by hand: the text is the user's now
        setattr(dim, FORMAT_PROP, "")
        return True
    if not own and (dim.Arbitrary or is_limits(dim)):
        return changed_tol
    spec = value_spec(dim)
    if "%" not in spec:
        return changed_tol
    if not no_leading_zero() and not dual_on:
        if not own:
            return changed_tol
        dim.Arbitrary = False
        dim.FormatSpec = spec
        setattr(dim, FORMAT_PROP, "")
        return True
    from . import textlayer
    if value is None:
        value = _measured(dim)
        if value is None:
            return changed_tol    # not measured yet: '.000' would be wrong
    from . import props
    # as the standard, no leading zero means an ASME inch sheet; set by
    # hand it can be a millimetre one too
    inch = textlayer.values_unit() == "in" or \
        (props.leading_zero() == "auto" and no_leading_zero())
    value = float(value) / (25.4 if inch else 1.0)
    nz = drop_leading_zero if no_leading_zero() else (lambda t: t)
    if dual_on:
        m = _TOKEN.search(spec)
        dp = _places(spec)
        tol = equal_tolerance_text(dim)
        sec_tol = ""
        if tol:
            sec_tol = EQUAL_SIGN + secondary_text(abs(_mm(dim.OverTolerance)), dp)
        text = spec[:m.start()] + nz(textlayer._fmt(spec[m.start():m.end()], value)) + tol + \
            " [" + secondary_text(value, dp) + sec_tol + "]" + spec[m.end():]
    else:
        text = nz(textlayer._fmt(spec, value))
        if not own and text == textlayer._fmt(spec, value):
            return changed_tol    # nothing to drop: TechDraw writes it as it is
        text += equal_tolerance_text(dim)
    if FORMAT_PROP not in dim.PropertiesList:
        dim.addProperty("App::PropertyString", FORMAT_PROP, "DrawingKit",
                        "Format of the value DrawingKit writes out (ASME inch: no "
                        "leading zero; dual dimensions)")
        dim.setEditorMode(FORMAT_PROP, 2)
    changed = changed_tol
    if getattr(dim, FORMAT_PROP) != spec:
        setattr(dim, FORMAT_PROP, spec)
        changed = True
    if not dim.Arbitrary:
        dim.Arbitrary = True
        changed = True
    if dim.FormatSpec != text:
        dim.FormatSpec = text
        changed = True
    return changed


def restyle_numbers(dim):
    """Write a dimension's numbers again after the leading or trailing zero
    setting changed. A value typed over by hand is left alone. True if
    anything changed."""
    try:
        if dim.Arbitrary and not getattr(dim, FORMAT_PROP, "") and not is_limits(dim):
            return False
        props_ = ("FormatSpec", "FormatSpecOverTolerance", "FormatSpecUnderTolerance")
        before = tuple(getattr(dim, k) for k in props_)
        m = _TOKEN.search(value_spec(dim))
        letter = m.group(3).lower() if m and m.group(3) in "fwFW" else "f"
        set_dimension(dim, letter=letter, **read_dimension(dim))
        return before != tuple(getattr(dim, k) for k in props_)
    except Exception as e:
        import FreeCAD as App
        App.Console.PrintWarning("DrawingKit zeros: %s: %s\n" % (dim.Label, e))
        return False


def refresh_values(doc_or_page):
    """style_value on every dimension (after a model change). Returns how
    many changed."""
    objs = getattr(doc_or_page, "Views", None) or getattr(doc_or_page, "Objects", [])
    n = 0
    for d in objs:
        try:
            if d.isDerivedFrom("TechDraw::DrawViewDimension") and style_value(d):
                n += 1
        except Exception:
            continue
    return n


# ---------------------------------------------------------------------------
# Dual dimensions: the value in the other unit too, in brackets
# ---------------------------------------------------------------------------
DUAL_PROP = "DrawingKitDual"     # page: 'on' or ''; dimension: 'on', 'off' or '' (as the page)
_DUAL = re.compile(r"\s\[[^\[\]]*\]")


def page_of(dim):
    for o in getattr(dim, "InList", []) or []:
        try:
            if o.isDerivedFrom("TechDraw::DrawPage"):
                return o
        except Exception:
            continue
    return None


def dual(dim):
    """True if the dimension shows its value in the other unit as well
    ('25.40 [1.000]'): its own setting, else its sheet's. Never angles."""
    if _is_angle(dim):
        return False
    own = getattr(dim, DUAL_PROP, "") if DUAL_PROP in dim.PropertiesList else ""
    if own in ("on", "off"):
        return own == "on"
    page = page_of(dim)
    return page is not None and getattr(page, DUAL_PROP, "") == "on"


def set_dual(obj, value):
    """Dual dimensions on a sheet ('on' / '') or on one dimension ('on',
    'off', or '' to go with its sheet). Write the values again after it
    (refresh_dual)."""
    if DUAL_PROP not in obj.PropertiesList:
        obj.addProperty("App::PropertyString", DUAL_PROP, "DrawingKit",
                        "Dual dimensions: the value in the other unit too, in brackets")
        obj.setEditorMode(DUAL_PROP, 2)
    setattr(obj, DUAL_PROP, value or "")


def refresh_dual(page):
    """Write every dimension of the sheet again after a dual change."""
    return refresh_values(page) + refresh_limits(page)


def strip_dual(text):
    """Text without its bracketed dual value."""
    return _DUAL.sub("", text or "")


def secondary_unit():
    from . import textlayer
    return "mm" if textlayer.values_unit() == "in" else "in"


def _places(spec):
    m = _TOKEN.search(spec or "")
    return int(m.group(2)) if m and m.group(2) else 2


def secondary_text(v, dp, sign=False):
    """``v`` (in the sheet's unit, written with ``dp`` places) in the other
    unit: millimetres with one place fewer, inches with one more (25.40 mm
    is 1.000 in); inches on an ASME sheet without the leading zero."""
    from . import standards
    if secondary_unit() == "mm":
        t = "%+.*f" % (max(dp - 1, 0), v * 25.4) if sign else "%.*f" % (max(dp - 1, 0), v * 25.4)
        return t
    t = "%+.*f" % (max(dp + 1, 2), v / 25.4) if sign else "%.*f" % (max(dp + 1, 2), v / 25.4)
    return drop_leading_zero(t) if standards.is_asme() else t


def limit_texts(dim, nominal, upper, lower, dp, after=""):
    """The two lines of a limit dimension, as printed: no leading zero on
    an ASME inch sheet, the dual value after each."""
    hi, lo = _limits(dim, nominal, upper, lower, dp, after)
    if no_leading_zero():
        hi, lo = drop_leading_zero(hi), drop_leading_zero(lo)
    if dual(dim):
        hi += " [%s]" % secondary_text(nominal + float(upper), dp)
        lo += " [%s]" % secondary_text(nominal - float(lower), dp)
    return hi, lo


def _dual_deviations(dim, on):
    """The stacked + / - tolerances written by DrawingKit, with or without
    their dual value after them. True if they changed."""
    try:
        if not dim.ArbitraryTolerances or dim.EqualTolerance or is_limits(dim) or \
                dim.TheoreticalExact:
            return False
        over, under = _mm(dim.OverTolerance), _mm(dim.UnderTolerance)
        if abs(over) < 1e-12 and abs(under) < 1e-12:
            return False
        dp = _places(value_spec(dim))
        nz = drop_leading_zero if no_leading_zero() else (lambda t: t)
        changed = False
        for prop, v in (("FormatSpecOverTolerance", over), ("FormatSpecUnderTolerance", under)):
            cur = getattr(dim, prop) or ""
            plain = nz(tidy("%+.*f" % (dp, v)))
            if strip_dual(cur) != plain:
                continue              # typed by hand: left alone
            want = plain + (" [%s]" % secondary_text(v, dp, sign=True) if on else "")
            if cur != want:
                setattr(dim, prop, want)
                changed = True
        return changed
    except Exception:
        return False


def refresh_limits(page):
    """Write the limits of the page's limit dimensions again from what they
    measure now (the model may have changed). Returns how many changed."""
    n = 0
    for d in page.Views:
        try:
            if not d.isDerivedFrom("TechDraw::DrawViewDimension") or not is_limits(d):
                continue
            s = read_dimension(d)
            nominal = stored_nominal(d)
            hi, lo = limit_texts(d, shown_value(d) if nominal is None else nominal,
                                 s["upper"], s["lower"], s["decimals"], s["after"])
        except Exception:
            continue
        if d.FormatSpecOverTolerance != hi or d.FormatSpecUnderTolerance != lo:
            d.FormatSpecOverTolerance, d.FormatSpecUnderTolerance = hi, lo
            n += 1
    return n
