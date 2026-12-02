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
    return ("%.*f%s%s" % (dp, nominal + float(upper), unit, after),
            "%.*f%s" % (dp, nominal - float(lower), unit))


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
        over_text = dim.FormatSpecOverTolerance or ""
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
                  basic=False, reference=False, nominal=None):
    """Write the settings into the dimension (see _set_dimension). A
    dimension drawn with its text on a reference line keeps its dimension
    line where it was: the line sits at the end of that reference line,
    so a wider text would otherwise move it onto the next feature."""
    from . import standards
    line = _referencing_line_x(dim)
    _set_dimension(dim, before, after, decimals, tol, upper, lower, basic, reference, nominal)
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
                   basic=False, reference=False, nominal=None):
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
        hi, lo = _limits(dim, nominal, upper, lower, dp, after.rstrip())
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
        dim.FormatSpecOverTolerance = nz(hi)
        dim.FormatSpecUnderTolerance = nz(lo)
        return dim
    _set_nominal(dim, None)
    num = "%%.%df" % int(decimals)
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
        dim.FormatSpecOverTolerance = nz("%.*f" % (dp, u))
        dim.FormatSpecUnderTolerance = nz("%.*f" % (dp, -u))
    else:
        u, l_ = float(upper), -float(lower)
        dim.EqualTolerance = False
        dim.OverTolerance = u
        dim.UnderTolerance = l_
        dim.ArbitraryTolerances = True
        dim.FormatSpecOverTolerance = nz("%+.*f" % (dp, u))
        dim.FormatSpecUnderTolerance = nz("%+.*f" % (dp, l_))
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
    """ASME Y14.5 inch values have no zero before the point ('.500').
    TechDraw always writes one, so DrawingKit writes such values out."""
    from . import standards, textlayer
    return textlayer.values_unit() == "in" and standards.is_asme()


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
        return text.split(EQUAL_SIGN, 1)[0]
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
    own = FORMAT_PROP in dim.PropertiesList and bool(getattr(dim, FORMAT_PROP, ""))
    if own and dim.Arbitrary and not written_out(strip_equal_tolerance(dim, dim.FormatSpec),
                                                 getattr(dim, FORMAT_PROP)):
        # typed over by hand: the text is the user's now
        setattr(dim, FORMAT_PROP, "")
        return True
    if not own and (dim.Arbitrary or is_limits(dim)):
        return False
    spec = value_spec(dim)
    if "%" not in spec:
        return False
    if not no_leading_zero():
        if not own:
            return False
        dim.Arbitrary = False
        dim.FormatSpec = spec
        setattr(dim, FORMAT_PROP, "")
        return True
    from . import textlayer
    if value is None:
        value = _measured(dim)
        if value is None:
            return False          # not measured yet: '.000' would be wrong
    value = float(value) / 25.4
    text = drop_leading_zero(textlayer._fmt(spec, value))
    if not own and text == textlayer._fmt(spec, value):
        return False              # nothing to drop: TechDraw writes it as it is
    text += equal_tolerance_text(dim)
    if FORMAT_PROP not in dim.PropertiesList:
        dim.addProperty("App::PropertyString", FORMAT_PROP, "DrawingKit",
                        "Format of the value DrawingKit writes out (ASME inch: no "
                        "leading zero)")
        dim.setEditorMode(FORMAT_PROP, 2)
    changed = False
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
            hi, lo = _limits(d, shown_value(d) if nominal is None else nominal,
                             s["upper"], s["lower"], s["decimals"], s["after"])
            if no_leading_zero():
                hi, lo = drop_leading_zero(hi), drop_leading_zero(lo)
        except Exception:
            continue
        if d.FormatSpecOverTolerance != hi or d.FormatSpecUnderTolerance != lo:
            d.FormatSpecOverTolerance, d.FormatSpecUnderTolerance = hi, lo
            n += 1
    return n
