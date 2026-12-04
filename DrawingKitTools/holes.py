# SPDX-License-Identifier: LGPL-2.1-or-later
"""Holes: find them in the 3D part, group the same ones, and label them
with a TechDraw diameter dimension reading e.g. '3X ⌀6.4 THRU'.

No GUI needed (testable with freecadcmd).
"""

import math
import re

import FreeCAD as App

from . import core

TOL = 1e-4
DEPTH_SYMBOL = "↧"   # ↧  (ISO 129 / ASME depth symbol)
DIAMETER = "⌀"       # default; diameter_sign() follows TechDraw's preference


def diameter_sign():
    from . import standards
    return standards.diameter_sign()


COUNTERBORE = "⌴"   # ⌴  ASME Y14.5 / ISO 129-1
COUNTERSINK = "⌵"   # ⌵
SPOTFACE = "SF"
SPOTFACE_RATIO = 0.2       # a counterbore shallower than this x its diameter is a spotface
CBORE_MAX = 3.0            # a coaxial bore wider than this x the hole is a recess of its own
                           # (counterbores and spotfaces run to about 2.5 x the hole)
GALLERY_MAX = 2.0          # a blind passage up to this x a hole drilled into it is a gallery


class Hole:
    def __init__(self, centre, axis, radius, t0, t1, through):
        self.centre = centre      # point on the axis (3D)
        self.axis = axis          # unit vector
        self.radius = radius
        self.t0, self.t1 = t0, t1  # extent along the axis from centre
        self.through = through
        self.cbore = None         # (diameter, depth) of a counterbore / spotface
        self.spotface = False
        self.csink = None         # (diameter at the surface, included angle)
        self.thread = None        # (designation e.g. 'M6x1-6H', thread depth or None)
        self.thread_major = None  # the thread's major diameter (the drill is its minor)
        self.thread_modelled = False   # the Hole feature models the thread's helix itself
        self.thread_entry = None  # 0 or 1: the end (t0 / t1) the thread starts from
        self.ends_open = None     # (t0 end, t1 end) open to air (or a wider bore)
        self.lead = 0.0           # a step of a stepped bore: from the face it is reached from
        self.gallery = None       # the internal passage it is drilled into

    @property
    def shown_depth(self):
        """The depth a callout gives: from the face the hole is reached from."""
        return self.depth + self.lead

    def key(self):
        """What makes two holes 'the same' for counting (3X ...)."""
        return (round(self.radius * 2, 3), True if self.through else round(self.shown_depth, 3),
                tuple(round(x, 3) for x in self.cbore) if self.cbore else None, self.spotface,
                tuple(round(x, 2) for x in self.csink) if self.csink else None,
                self.thread)

    @property
    def depth(self):
        return self.t1 - self.t0

    def __repr__(self):
        return "Hole(r=%.3f, %s)" % (self.radius, "THRU" if self.through else "depth %.3f" % self.depth)


def _is_hole_face(face, partial=False):
    """True for a concave (inside) cylindrical face covering >= 180 deg
    (any part of the way round if ``partial``)."""
    surf = face.Surface
    if surf.TypeId != "Part::GeomCylinder":
        return False
    u0, u1, v0, v1 = face.ParameterRange
    if not partial and u1 - u0 < math.pi - 1e-3:
        return False
    u, v = (u0 + u1) / 2.0, (v0 + v1) / 2.0
    p = face.valueAt(u, v)
    n = face.normalAt(u, v)
    axis = App.Vector(surf.Axis)
    axis.normalize()
    c = surf.Center
    radial = (p - c) - axis * (p - c).dot(axis)
    return n.dot(radial) < 0  # normal points towards the axis: material outside


def find_holes(shape, objs=None):
    """All round holes in the shape (split cylinder halves merged). With
    ``objs`` (the view's sources), holes from a threaded Hole feature are
    marked before bores are merged, so a bore behind a thread is not
    taken for the thread's counterbore."""
    groups = {}
    for face in shape.Faces:
        if not _is_hole_face(face, partial=True):
            continue
        surf = face.Surface
        axis = App.Vector(surf.Axis)
        axis.normalize()
        if axis.x < -TOL or (abs(axis.x) < TOL and (axis.y < -TOL or (abs(axis.y) < TOL and axis.z < 0))):
            axis = -axis
        c = App.Vector(surf.Center)
        # canonical point on the axis: closest to the origin
        c = c - axis * c.dot(axis)
        ts = [(App.Vector(v.Point) - c).dot(axis) for v in face.Vertexes] or [0.0]
        key = (round(c.x, 3), round(c.y, 3), round(c.z, 3),
               round(axis.x, 4), round(axis.y, 4), round(axis.z, 4), round(surf.Radius, 4))
        lo, hi = min(ts), max(ts)
        u0, u1 = face.ParameterRange[:2]
        groups.setdefault(key, [c, axis, surf.Radius, []])[3].append([lo, hi, u1 - u0])
    cones = _countersinks(shape)
    holes, partials = [], []
    for c, axis, r, lo, hi, turn in _pieces(groups):
        if turn < math.pi + 0.05:
            # part of a cylinder: the round end of a slot, or a spotface cut
            # through by a flat narrower than it; only ever a counterbore
            partials.append(Hole(c, axis, r, lo, hi, False))
            continue

        eps = max(0.01, r * 0.05)
        # probe just past each end close inside the wall (not on the axis,
        # which may still be inside a narrower hole below a counterbore, nor
        # far from the wall, which may be inside a slightly narrower bore
        # the hole steps down to)
        side = axis.cross(App.Vector(1, 0, 0))
        if side.Length < 1e-6:
            side = axis.cross(App.Vector(0, 1, 0))
        side.normalize()
        w = side * (r - min(eps, r * 0.02 + 0.005))
        # a second probe further on: past a drill point's cone (blind holes)
        far = eps + r * 1.2

        def is_open(t, sgn):
            if _drill_point(cones, c, axis, r, t, sgn):
                return False    # ends in a drill point: blind, however thin the wall past it
            return not shape.isInside(c + w + axis * (t + sgn * eps), 1e-6, True) and \
                not shape.isInside(c + w + axis * (t + sgn * far), 1e-6, True)
        open0 = is_open(lo, -1)
        open1 = is_open(hi, 1)
        h = Hole(c, axis, r, lo, hi, open0 and open1)
        h.ends_open = (open0, open1)
        holes.append(h)
    _into_galleries(holes)
    if objs:
        try:
            attach_threads(holes, objs)
        except Exception as e:      # thread names are a bonus; never lose the holes
            App.Console.PrintWarning("DrawingKit threads: %s\n" % e)
    holes = _merge_coaxial(holes, cones, partials)
    _chain_depths(holes)
    return holes


def _pieces(groups):
    """(centre, axis, radius, t0, t1, turn) for each stretch of each
    cylinder: faces of one cylinder whose stretches along the axis meet
    (the halves of a split face) are one hole, apart they are two (tapped
    holes from opposite sides into a bore, on one axis)."""
    for c, axis, r, spans in groups.values():
        spans.sort()
        cur = None
        for lo, hi, turn in spans:
            if cur is not None and lo <= cur[1] + 1e-6:
                cur[1] = max(cur[1], hi)
                cur[2] += turn
                continue
            if cur is not None:
                yield (c, axis, r, cur[0], cur[1], cur[2])
            cur = [lo, hi, turn]
        if cur is not None:
            yield (c, axis, r, cur[0], cur[1], cur[2])


def _inside_hole(h, p, tol=1e-6):
    v = p - h.centre
    t = v.dot(h.axis)
    return h.t0 - tol <= t <= h.t1 + tol and (v - h.axis * t).Length < h.radius + tol


def _into_galleries(holes):
    """A hole that opens at one end into a drilled passage closed at both
    ends (a gallery inside the part) is not THRU: it is drilled to the
    gallery, and its depth runs to the gallery's axis."""
    for h in holes:
        if not h.through:
            continue
        for i, t in enumerate((h.t0, h.t1)):
            sgn = -1 if i == 0 else 1
            p = h.centre + h.axis * (t + sgn * max(0.01, h.radius * 0.05))
            g = next((g for g in holes if g is not h and abs(abs(g.axis.dot(h.axis)) - 1.0) > 1e-6
                      and _inside_hole(g, p) and _closed_passage(g, holes, h)), None)
            if g is None:
                continue
            # where the gallery's axis crosses this hole's axis
            w = h.centre - g.centre
            b = h.axis.dot(g.axis)
            den = 1.0 - b * b
            s = (b * w.dot(g.axis) - w.dot(h.axis)) / den if den > 1e-9 else t
            h.through = False
            if i == 0:
                h.t0 = min(h.t0, s)
            else:
                h.t1 = max(h.t1, s)
            h.gallery = g
            break


def _closed_passage(g, holes, h=None):
    """True if ``g`` is a piece of a drilled passage inside the part (pieces
    of one bore cut apart by holes crossing it count as one): closed at
    both ends, or, no more than GALLERY_MAX times as wide as the hole ``h``
    drilled into it, closed at one end (a gallery drilled from an end; a
    hole into a wide bore open at an end is THRU one wall)."""
    if getattr(g, "ends_open", None) is None:
        return False
    narrow = h is not None and g.radius <= GALLERY_MAX * h.radius
    same = [o for o in holes if getattr(o, "ends_open", None) is not None
            and abs(o.radius - g.radius) < 1e-4 and _same_line(g.centre, g.axis, o.centre, o.axis)]
    rows = []
    for o in same:
        off = (o.centre - g.centre).dot(g.axis)
        rows.append((o.t0 + off, o.ends_open[0]))
        rows.append((o.t1 + off, o.ends_open[1]))
    lo, hi = min(rows), max(rows)
    closed = (not lo[1]) + (not hi[1])
    return closed == 2 or (narrow and closed == 1)


def _chain_depths(holes):
    """Stepped bores (coaxial bores end to end) are machined from an end
    face: each step's depth is written from the face it is reached from
    (through steps no narrower than it), not its own length."""
    done = set()
    for h in holes:
        if id(h) in done:
            continue
        chain = [o for o in holes if _same_line(h.centre, h.axis, o.centre, o.axis)]
        if len(chain) < 2:
            continue
        # everything along h's axis as (t0, t1, hole)
        rows = []
        for o in chain:
            off = (o.centre - h.centre).dot(h.axis)
            a, b = sorted((o.t0 + off, o.t1 + off)) if o.axis.dot(h.axis) > 0 else \
                sorted((-o.t1 + off, -o.t0 + off))
            rows.append([a, b, o])
        rows.sort(key=lambda r: r[0])
        # split into runs that meet end to end
        runs, cur = [], [rows[0]]
        for r in rows[1:]:
            if abs(r[0] - cur[-1][1]) < 1e-3:
                cur.append(r)
            else:
                runs.append(cur)
                cur = [r]
        runs.append(cur)
        for run in runs:
            for r in run:
                done.add(id(r[2]))
            if len(run) < 2:
                continue
            first, last = run[0][2], run[-1][2]
            open_lo = _end_open(first, run[0][0], h)
            open_hi = _end_open(last, run[-1][1], h)
            for k, (a, b, o) in enumerate(run):
                if o.through:
                    continue
                best = None
                if open_lo and all(x[2].radius >= o.radius - TOL for x in run[:k]):
                    best = (b - run[0][0], a - run[0][0])
                if open_hi and all(x[2].radius >= o.radius - TOL for x in run[k + 1:]):
                    d = (run[-1][1] - a, run[-1][1] - b)
                    if best is None or d[0] < best[0]:
                        best = d
                if best is not None and best[1] > 1e-6:
                    o.lead = best[1]      # from the face to where this step starts


def _end_open(o, t_along_h, h):
    """True if the run's end at t (along h's axis) opens to the outside."""
    ends = getattr(o, "ends_open", None)
    if ends is None:
        return False
    off = (o.centre - h.centre).dot(h.axis)
    same = o.axis.dot(h.axis) > 0
    t0 = (o.t0 + off) if same else (-o.t1 + off)
    return bool(ends[0] if abs(t_along_h - t0) < 1e-3 else ends[1]) if same else \
        bool(ends[1] if abs(t_along_h - t0) < 1e-3 else ends[0])


def _drill_point(cones, c, axis, r, t, sgn):
    """True if a cone narrowing to a point carries on from the hole's end at
    t (sgn: the side it would lie on): the point a drill leaves in a blind
    hole."""
    end = c + axis * t
    for apex, cax, wide_c, wide_r, narrow_c, narrow_r, _ang in cones:
        if abs(wide_r - r) > 1e-3 or not _same_line(c, axis, apex, cax):
            continue
        if (wide_c - end).Length > 1e-3:
            continue
        if narrow_r > r * 0.5 and (narrow_c - wide_c).Length > 1e-6:
            continue            # a step down to a smaller hole, not a point
        if (apex - end).dot(axis) * sgn > 0:
            return True
    return False


def _same_line(c1, a1, c2, a2, tol=1e-3):
    if abs(abs(a1.dot(a2)) - 1.0) > 1e-6:
        return False
    d = c2 - c1
    return (d - a1 * d.dot(a1)).Length < tol


def _countersinks(shape):
    """Concave cones (countersinks): (point on axis, axis, t of wide end,
    wide radius, t of narrow end, included angle in degrees)."""
    out = []
    for face in shape.Faces:
        surf = face.Surface
        if surf.TypeId != "Part::GeomCone":
            continue
        axis = App.Vector(surf.Axis)
        axis.normalize()
        u0, u1, v0, v1 = face.ParameterRange
        if u1 - u0 < math.pi - 1e-3:
            continue
        u, v = (u0 + u1) / 2.0, (v0 + v1) / 2.0
        p, n = face.valueAt(u, v), face.normalAt(u, v)
        apex = App.Vector(surf.Apex)
        radial = (p - apex) - axis * (p - apex).dot(axis)
        if n.dot(radial) >= 0:
            continue          # convex: a chamfer on a pin, not a countersink
        circles = [(e.Curve.Radius, App.Vector(e.Curve.Center)) for e in face.Edges
                   if "Circle" in getattr(getattr(e, "Curve", None), "TypeId", "")]
        if not circles:
            continue
        wide = max(circles, key=lambda t: t[0])
        narrow = min(circles, key=lambda t: t[0])
        out.append((apex, axis, wide[1], wide[0], narrow[1], narrow[0],
                    2.0 * math.degrees(abs(surf.SemiAngle))))
    return out


def _ends_on(hole, point, tol=1e-3):
    """True if one end of ``hole`` lies at ``point`` (on its axis)."""
    return any((hole.centre + hole.axis * t - point).Length < tol for t in (hole.t0, hole.t1))


def _end_touching(h, other):
    """'t0' or 't1': the end of ``h`` the coaxial ``other`` meets (or
    covers, for a bore sunk over its end), or None."""
    if not _same_line(h.centre, h.axis, other.centre, other.axis):
        return None
    off = (other.centre - h.centre).dot(h.axis)
    o0, o1 = sorted((other.t0 + off, other.t1 + off))
    if abs(o1 - h.t0) < 1e-3 or (abs(o0 - h.t0) < 1e-3 and o1 <= h.t1 + 1e-3):
        return "t0"
    if abs(o0 - h.t1) < 1e-3 or (abs(o1 - h.t1) < 1e-3 and o0 >= h.t0 - 1e-3):
        return "t1"
    return None


def _merge_coaxial(holes, cones, partials=()):
    """A hole with a wider, blind, coaxial bore at one end is a counterbore
    (or a spotface if shallow); a cone at one end is a countersink. The
    wider bore is folded into the hole instead of being a hole of its own.
    A spotface a flat cuts through (only part of a cylinder) counts too.

    Not folded: a bore more than CBORE_MAX times the hole's diameter (a
    recess with a port at its centre, not a counterbore); a threaded bore
    (a thread with a smaller bore behind it, not a counterbore); a bore on
    a hole whose other end runs on into a further bore (stepped turned
    bores, each one its own); and a cone whose wide end runs into a bore of
    its own size (the drill point of a deeper hole breaking into a smaller
    one, not a countersink)."""
    used = set()
    everything = list(holes) + list(partials)
    for h in sorted(holes, key=lambda x: x.radius):
        if id(h) in used:
            continue
        for big in sorted(everything, key=lambda b: b in partials):
            if big is h or id(big) in used or big.radius <= h.radius + TOL or big.through:
                continue
            if big.radius > CBORE_MAX * h.radius or big.thread:
                continue
            end = _end_touching(h, big)
            if end is None:
                continue
            other = "t1" if end == "t0" else "t0"
            if any(o is not h and o is not big and _end_touching(h, o) == other
                   for o in holes):
                continue        # a chain of bores: turned, not a counterbore
            depth = abs(big.t1 - big.t0)
            h.cbore = (big.radius * 2, depth)
            h.spotface = depth < SPOTFACE_RATIO * big.radius * 2
            used.add(id(big))
            break
        for apex, axis, wide_c, wide_r, narrow_c, narrow_r, ang in cones:
            if wide_r <= h.radius + TOL or not _same_line(h.centre, h.axis, apex, axis):
                continue
            if abs(narrow_r - h.radius) > 1e-3:
                continue
            if any(o is not h and abs(o.radius - wide_r) < 1e-3
                   and _same_line(o.centre, o.axis, apex, axis) and _ends_on(o, wide_c)
                   for o in holes):
                continue        # the wide end opens into a bore: a drill point, not a countersink
            h.csink = (wide_r * 2, ang)
            break
    return [h for h in holes if id(h) not in used]


def holes_seen_end_on(view, shape=None):
    """Holes whose axis points along the view direction (drawn as circles)."""
    shape = shape or core.source_shape(view.Source)
    d, _, _ = core.view_axes(view)
    return [h for h in find_holes(shape, view.Source) if abs(abs(h.axis.dot(d)) - 1.0) < 1e-6]


def group_holes(holes):
    """Same diameter and same depth (or both through) -> one group."""
    groups = {}
    for h in holes:
        groups.setdefault(h.key(), []).append(h)
    return list(groups.values())


# ---------------------------------------------------------------------------
# Threads (FreeCAD models them as plain tap-drill holes; the PartDesign Hole
# feature knows the thread)
# ---------------------------------------------------------------------------
def _hole_features(objs):
    """PartDesign::Hole features behind the given source objects."""
    seen, out = set(), []

    def visit(o):
        if o is None or o.Name in seen:
            return
        seen.add(o.Name)
        if o.isDerivedFrom("PartDesign::Hole"):
            out.append(o)
        if hasattr(o, "getLinkedObject"):
            lo = o.getLinkedObject(True)
            if lo is not None and lo is not o:
                visit(lo)
        for c in (getattr(o, "Group", None) or []):
            visit(c)
        body = getattr(o, "_Body", None)
        if body is not None:
            visit(body)

    for o in objs:
        visit(o)
    return out


def thread_designation(feat):
    """'M6x1-6H', 'M5x0.8-6H', 'M8x1-6H' (ISO 965-1 / ASME Y14.6: the pitch
    written for coarse threads too, the tolerance class joined by a
    hyphen), '1/4-20 UNC-2B' (ASME B1.1)..."""
    size = str(feat.ThreadSize)
    ttype = str(feat.ThreadType)
    if ttype in ("ISOMetricProfile", "ISOMetricFineProfile"):
        size = _metric_size(feat, size)
    elif ttype in ("UNC", "UNF", "UNEF"):
        # ASME B1.1: size, threads per inch, series and class: '1/4-20 UNC-2B'
        tpi = _threads_per_inch(feat, size, ttype)
        size = "%s-%d %s" % (size, tpi, ttype) if tpi else "%s %s" % (size, ttype)
        cls = str(getattr(feat, "ThreadClass", "") or "")
        return "%s-%s" % (size, cls) if cls and cls != "None" else size
    elif ttype == "BSP":
        return "G%s" % size.strip()          # ISO 228-1 parallel pipe thread: 'G1/4'
    elif ttype in ("BSPT", "BSPTr"):
        return "Rc%s" % size.strip()         # ISO 7-1 taper, internal: 'Rc1/4'
    elif ttype in ("NPT", "NPTF", "NPS"):
        # ASME B1.20.1: '1/4-18 NPT'
        tpi = _PIPE_TPI.get(size.strip())
        return ("%s-%s %s" % (size.strip(), _n(tpi, 1), ttype)) if tpi else \
            "%s %s" % (size.strip(), ttype)
    elif ttype not in ("None", ""):
        size = "%s %s" % (ttype, size)
    cls = str(getattr(feat, "ThreadClass", "") or "")
    if cls and cls != "None":
        size = "%s-%s" % (size, cls)
    return size


# threads per inch of American pipe threads (ASME B1.20.1)
_PIPE_TPI = {"1/16": 27, "1/8": 27, "1/4": 18, "3/8": 18, "1/2": 14, "3/4": 14, "1": 11.5,
             "1 1/4": 11.5, "1 1/2": 11.5, "2": 11.5, "2 1/2": 8, "3": 8, "4": 8}


# ISO 261 coarse pitches, for when the Hole feature doesn't say
_ISO_COARSE = {1: 0.25, 1.2: 0.25, 1.4: 0.3, 1.6: 0.35, 1.8: 0.35, 2: 0.4, 2.5: 0.45, 3: 0.5,
               3.5: 0.6, 4: 0.7, 5: 0.8, 6: 1.0, 7: 1.0, 8: 1.25, 10: 1.5, 12: 1.75, 14: 2.0,
               16: 2.0, 18: 2.5, 20: 2.5, 22: 2.5, 24: 3.0, 27: 3.0, 30: 3.5, 33: 3.5, 36: 4.0,
               39: 4.0, 42: 4.5, 45: 4.5, 48: 5.0, 52: 5.0, 56: 5.5, 60: 5.5, 64: 6.0}


def _metric_size(feat, size):
    """'M5x0.8' from a Hole feature's size ('M5', 'M5x0.8', 'M8x1.0'):
    the pitch from the feature, its size name or the ISO coarse series."""
    m = re.match(r"\s*M\s*([\d.]+)\s*(?:[xX×]\s*([\d.]+))?", size)
    if not m:
        return size
    nominal = float(m.group(1))
    pitch = float(m.group(2)) if m.group(2) else 0.0
    if pitch <= 0:
        try:
            tp = getattr(feat, "ThreadPitch", 0.0)
            pitch = float(getattr(tp, "Value", tp))
        except Exception:
            pitch = 0.0
    if pitch <= 0:
        pitch = _ISO_COARSE.get(nominal if not nominal.is_integer() else int(nominal), 0.0)
    if pitch <= 0:
        return "M%s" % _n(nominal, 2)
    return "M%sx%s" % (_n(nominal, 2), _n(pitch, 3))


# threads per inch, ASME B1.1, for when the Hole feature doesn't say
_UN_TPI = {
    "UNC": {"#1": 64, "#2": 56, "#3": 48, "#4": 40, "#5": 40, "#6": 32, "#8": 32, "#10": 24,
            "#12": 24, "1/4": 20, "5/16": 18, "3/8": 16, "7/16": 14, "1/2": 13, "9/16": 12,
            "5/8": 11, "3/4": 10, "7/8": 9, "1": 8, "1 1/8": 7, "1 1/4": 7, "1 3/8": 6,
            "1 1/2": 6, "1 3/4": 5, "2": 4.5},
    "UNF": {"#0": 80, "#1": 72, "#2": 64, "#3": 56, "#4": 48, "#5": 44, "#6": 40, "#8": 36,
            "#10": 32, "#12": 28, "1/4": 28, "5/16": 24, "3/8": 24, "7/16": 20, "1/2": 20,
            "9/16": 18, "5/8": 18, "3/4": 16, "7/8": 14, "1": 12, "1 1/8": 12, "1 1/4": 12,
            "1 3/8": 12, "1 1/2": 12},
    "UNEF": {"#12": 32, "1/4": 32, "5/16": 32, "3/8": 32, "7/16": 28, "1/2": 28, "9/16": 24,
             "5/8": 24, "11/16": 24, "3/4": 20, "13/16": 20, "7/8": 20, "15/16": 20, "1": 20},
}


def _threads_per_inch(feat, size, series):
    """Threads per inch of a UN thread: from the Hole feature's pitch, or
    the standard series."""
    try:
        pitch = float(getattr(getattr(feat, "ThreadPitch", 0.0), "Value",
                              getattr(feat, "ThreadPitch", 0.0)))
    except Exception:
        pitch = 0.0
    if pitch > 1e-6:
        tpi = 25.4 / pitch
        if abs(tpi - round(tpi)) < 0.05:
            return int(round(tpi))
    tpi = _UN_TPI.get(series, {}).get(size.strip())
    return int(tpi) if tpi and float(tpi).is_integer() else None


def _profile_centres(feat):
    """Global centres and axis of the circles a Hole feature was made from."""
    prof = feat.Profile
    sk = prof[0] if isinstance(prof, (tuple, list)) else prof
    if sk is None:
        return [], None
    pl = sk.getGlobalPlacement() if hasattr(sk, "getGlobalPlacement") else sk.Placement
    axis = pl.Rotation.multVec(App.Vector(0, 0, 1))
    pts = []
    for g in getattr(sk, "Geometry", []):
        if "Circle" in type(g).__name__ and not getattr(g, "Construction", False):
            pts.append(pl.multVec(App.Vector(g.Center)))
    return pts, axis


def attach_threads(holes, objs):
    """Mark the holes that come from a threaded PartDesign Hole feature."""
    for feat in _hole_features(objs):
        if not getattr(feat, "Threaded", False):
            continue
        try:
            centres, axis = _profile_centres(feat)
            drill_r = float(feat.Diameter) / 2.0
        except Exception:
            continue
        if axis is None:
            continue
        through = str(feat.DepthType) == "ThroughAll"
        tdepth = None
        if not through:
            tdt = str(getattr(feat, "ThreadDepthType", "Hole Depth"))
            tdepth = float(feat.Depth) if tdt == "Hole Depth" else float(feat.ThreadDepth)
        info = (thread_designation(feat), tdepth)
        for h in holes:
            if abs(h.radius - drill_r) > 1e-3:
                continue
            hit = [c for c in centres if _same_line(h.centre, h.axis, c, axis)]
            if hit:
                h.thread = info
                ts = (hit[0] - h.centre).dot(h.axis)      # the sketch: where it is drilled from
                h.thread_entry = 0 if abs(ts - h.t0) <= abs(ts - h.t1) else 1
                try:
                    h.thread_major = float(getattr(feat.ThreadDiameter, "Value",
                                                   feat.ThreadDiameter))
                except Exception:
                    h.thread_major = None
                h.thread_modelled = bool(getattr(feat, "ModelThread", False))
    return holes


def _n(v, decimals=2):
    """A number as drawings write it: no trailing zeros ('6.4', '11', '90')."""
    t = "%.*f" % (decimals, v)
    return t.rstrip("0").rstrip(".") if "." in t else t


def value_spec(decimals=None):
    """TechDraw format for the measured diameter: '%.2w' drops trailing
    zeros like TechDraw's own dimensions, so a sheet reads consistently.
    In inches it is '%.3f': three places, as inch drawings write them
    (``decimals`` sets the places in either unit)."""
    from . import dims
    if _inch():
        return "%%.%d%s" % (3 if decimals is None else decimals, dims._letter("f"))
    return "%%.%d%s" % (2 if decimals is None else decimals, dims._letter("w"))


def _inch():
    """True when TechDraw writes dimension values in inches (FreeCAD's unit
    system): the numbers DrawingKit types into a callout must match."""
    from . import textlayer
    return textlayer.values_unit() == "in"


def _len(v, decimals=None):
    """A length typed into a callout (depth, counterbore or countersink
    size), in the unit TechDraw writes the measured value in: three
    places in inches, up to two in mm, unless ``decimals`` says."""
    from . import dims
    if _inch():
        t = dims.tidy("%.*f" % (3 if decimals is None else decimals, v / 25.4))
    elif dims.trailing_zeros() == "keep":
        t = "%.*f" % (2 if decimals is None else decimals, v)
    else:
        t = _n(v, 2 if decimals is None else decimals)
    return dims.drop_leading_zero(t) if dims.no_leading_zero() else t


def fill_value(spec, value, decimals=None):
    """The callout as printed: the measured value put into its format
    (to the places the format asks for, unless ``decimals`` says)."""
    m = re.search(r"%\.(\d+)[wf]", spec)
    if m is None:
        return spec
    if decimals is None:
        decimals = int(m.group(1))
    return spec[:m.start()] + _len(value, decimals) + spec[m.end():]


def callout_text(group, decimals=None, depth_decimals=None):
    """FormatSpec for TechDraw, ASME / ISO 129-1 style:
    '3X ⌀6.6 THRU', '⌀5 ↧ 10',
    '4X ⌀6.6 THRU ⌴ ⌀11 ↧ 6.4'  (counterbore),
    '⌀6.6 THRU SF ⌀16 ↧ 1'         (spotface),
    '⌀6.6 THRU ⌵ ⌀12.4 X 90°'      (countersink).
    ``decimals``: places for the diameters (default 2 in mm, dropping
    trailing zeros, 3 in inches); ``depth_decimals`` the same for depths."""
    dd = depth_decimals
    h = group[0]
    count = ("%dX " % len(group)) if len(group) > 1 else ""
    if h.thread:
        # tapped: 'M6x1-6H THRU', or for a blind hole the thread and its
        # depth first, then the tap drill: 'M5x0.8-6H ↧ 12 ⌀4.2 ↧ 14'
        name, tdepth = h.thread
        if h.through:
            spec = "%s%s THRU" % (count, name)
        else:
            spec = "%s%s %s %s %s%s %s %s" % (
                count, name, DEPTH_SYMBOL,
                _len((tdepth + h.lead) if tdepth is not None else h.shown_depth, dd),
                diameter_sign(), value_spec(decimals), DEPTH_SYMBOL, _len(h.shown_depth, dd))
    else:
        spec = "%s%s%s" % (count, diameter_sign(), value_spec(decimals))
        if h.through:
            spec += " THRU"
        else:
            spec += " %s %s" % (DEPTH_SYMBOL, _len(h.shown_depth, dd))
    if h.cbore:
        dia, depth = h.cbore
        spec += " %s %s%s %s %s" % (SPOTFACE if h.spotface else COUNTERBORE, diameter_sign(),
                                    _len(dia, decimals), DEPTH_SYMBOL, _len(depth, dd))
    if h.csink:
        dia, ang = h.csink
        spec += " %s %s%s X %g°" % (COUNTERSINK, diameter_sign(), _len(dia, decimals), round(ang, 1))
    return spec


def circle_edge_name(view, hole, shape=None):
    """'EdgeN' of the circle TechDraw drew for this hole, or None."""
    shape = shape or core.source_shape(view.Source)
    lx, ly = core.model_to_local(view, hole.centre, shape)
    best, best_d = None, match_tolerance(hole.radius)
    for i, c in _view_circles(view):
        if abs(c.Radius - hole.radius) > 1e-3:
            continue
        d = math.hypot(c.Center.x - lx, c.Center.y - ly)
        if d < best_d:
            best, best_d = "Edge%d" % i, d
    return best


def match_tolerance(radius):
    """How far a drawn circle's centre may sit from where DrawingKit works
    out the hole to be (view-local mm). TechDraw and the model's bounding
    box can disagree by a few hundredths on round parts; a hole of the same
    size is never that close to another."""
    return max(0.25, min(radius * 0.5, 2.0))


def _view_circles(view):
    out = []
    i = 0
    while i < 10000:
        try:
            e = view.getEdgeByIndex(i)   # unscaled, Y up
        except Exception:
            break
        c = getattr(e, "Curve", None)
        if c is not None and "Circle" in c.TypeId:
            out.append((i, c))
        i += 1
    return out


PREFERRED_ANGLES = [45, 135, 315, 225, 90, 0, 180, 270]


def _angle_gap(a, b):
    d = abs(a - b) % 360
    return min(d, 360 - d)


def _label_offset(view, hole, ang, shape, clearance):
    """Label position for a callout, relative to the view centre (page mm):
    out from the hole along ``ang`` until clear of the view's outline."""
    s = core.view_scale(view)
    lx, ly = core.model_to_local(view, hole.centre, shape)
    w, h = core.projected_extent(shape, view.Direction, view.XDirection)
    hw, hh = w * s / 2.0, h * s / 2.0
    ux, uy = math.cos(math.radians(ang)), math.sin(math.radians(ang))
    px, py = lx * s, ly * s
    ts = []
    if abs(ux) > 1e-9:
        ts.append(((hw if ux > 0 else -hw) - px) / ux)
    if abs(uy) > 1e-9:
        ts.append(((hh if uy > 0 else -hh) - py) / uy)
    pos = [t for t in ts if t >= 0]
    t = max(min(pos) if pos else 0.0, hole.radius * s)
    return px + ux * (t + clearance), py + uy * (t + clearance)


def _inside(regions, x, y):
    return any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in regions)


LABEL_FONT = 5.0     # TechDraw's default dimension text height here (mm)


def label_width(group):
    txt = fill_value(callout_text(group), group[0].radius * 2)
    return len(txt) * LABEL_FONT * 0.58


def _label_box(x, y, w):
    """Page rectangle of a horizontal callout label centred at (x, y)."""
    return (x - w / 2.0 - 1.0, y - 1.5, x + w / 2.0 + 1.0, y + LABEL_FONT + 1.0)


def _overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _place_callout(page, view, group, shape, used, clearance=10.0, min_gap=35.0,
                   text_len=25.0, boxes=None):
    """Pick (hole, angle, (x, y) relative to view): preferred directions in
    order, clear of other callouts' labels (``boxes``, page rectangles),
    label on the drawing area (not off the frame, not on the title block)."""
    cx, cy = core.view_center(view)
    regions = core.page_regions(page)
    boxes = boxes if boxes is not None else []
    text_len = max(text_len, label_width(group))
    located = []
    for h in group:
        lx, ly = core.model_to_local(view, h.centre, shape)
        ang = math.degrees(math.atan2(ly, lx)) % 360 if math.hypot(lx, ly) > 1e-6 else None
        located.append((h, ang))
    fallback = None
    for pref in PREFERRED_ANGLES:
        if any(_angle_gap(pref, u) < min_gap for u in used):
            continue
        # the hole lying closest to this direction (any hole if centred)
        hole, _ = min(located, key=lambda o: _angle_gap(o[1], pref) if o[1] is not None else 0)
        for extra in (0.0, 8.0, 16.0, 24.0):
            rel = _label_offset(view, hole, pref, shape, clearance + extra)
            box = _label_box(cx + rel[0], cy + rel[1], text_len)
            if any(_overlap(box, b) for b in boxes):
                continue        # would sit on another label: try further out
            if _inside(regions, box[0], box[1]) and _inside(regions, box[2], box[3]):
                boxes.append(box)
                return hole, float(pref), rel
            break
        if fallback is None:
            fallback = (hole, float(pref), _label_offset(view, hole, pref, shape, clearance))
    if fallback:
        return fallback
    hole = located[0][0]
    return hole, 45.0, _label_offset(view, hole, 45.0, shape, clearance)


def add_callout(page, view, group, shape=None, used_angles=None, clearance=10.0, boxes=None,
                decimals=None, depth_decimals=None):
    """Diameter dimension on one hole of the group, labelled for all of it.

    The label sits just outside the view's outline, in a direction no other
    callout on this view uses, and on the drawing area."""
    shape = shape or core.source_shape(view.Source)
    used_angles = used_angles if used_angles is not None else []
    hole, ang, rel = _place_callout(page, view, group, shape, used_angles, clearance, boxes=boxes)
    edge = circle_edge_name(view, hole, shape)
    if edge is None:
        raise ValueError("Could not find that hole's circle in %s" % view.Label)
    used_angles.append(ang)
    doc = page.Document
    dim = doc.addObject("TechDraw::DrawViewDimension", "HoleCallout")
    dim.Type = "Diameter"
    dim.MeasureType = "Projected"
    dim.References2D = [(view, edge)]
    dim.FormatSpec = callout_text(group, decimals, depth_decimals)
    if "%" not in dim.FormatSpec:
        dim.Arbitrary = True        # e.g. 'M6x1-6H THRU': text as written
    page.addView(dim)
    from . import fonts
    fonts.style_dimension(dim)
    dim.X, dim.Y = rel   # relative to the view centre, page mm
    set_horizontal_text(dim)
    dim.Label = "Hole %s" % fill_value(dim.FormatSpec, hole.radius * 2)
    try:
        from . import dims
        dims.style_value(dim, hole.radius * 2)    # ASME inch: '.201', no leading zero
    except Exception:
        pass
    return dim


def set_horizontal_text(dim):
    """Callout text reads horizontally on a shoulder ('Referencing' style)
    instead of running along the leader. GUI only (it is a display
    property); keeps the ISO/ASME family the user has chosen."""
    vo = getattr(dim, "ViewObject", None)
    if vo is None or "StandardAndStyle" not in vo.PropertiesList:
        return False
    from . import standards
    if standards.explicit():
        vo.StandardAndStyle = standards.dimension_style(referencing=True)
    else:
        current = str(vo.StandardAndStyle)
        vo.StandardAndStyle = "ASME Referencing" if current.startswith("ASME") else "ISO Referencing"
    if dim.Type in ("Diameter", "Radius") and "RenderingExtent" in vo.PropertiesList:
        # one arrow on the circle, its leader pointing at the centre; no line
        # across the circle nor a second arrow on the far side
        try:
            vo.RenderingExtent = "Minimal"
        except Exception:
            pass
    return True


def _inside_view(view, local):
    """True if a point (the view's unscaled coordinates) is drawn in the
    view: inside a detail's circle, or inside the view's box."""
    if view.isDerivedFrom("TechDraw::DrawViewDetail"):
        return (local[0] ** 2 + local[1] ** 2) ** 0.5 <= float(view.Radius) + 1e-6
    s = core.view_scale(view)
    cx, cy = core.view_center(view)
    x0, y0, x1, y1 = core.view_box(view)
    px, py = cx + local[0] * s, cy + local[1] * s
    return x0 - 1e-6 <= px <= x1 + 1e-6 and y0 - 1e-6 <= py <= y1 + 1e-6


def _mouth(hole, shape):
    """Where the hole opens on the outside: the centre of its end further
    from the part's middle (a radial hole's outer end)."""
    mid = App.Vector(shape.BoundBox.Center)
    ends = [hole.centre + hole.axis * t for t in (hole.t0, hole.t1)]
    return max(ends, key=lambda p: (p - mid).Length)


def side_callouts(page, view, shape=None, gap=16.0, decimals=None, depth_decimals=None):
    """Leader notes for the holes the view sees from the side or at a
    slant (radial holes in a turned part): one per group of identical
    holes none of which is seen end-on here, pointing at the opening of
    the one most square to the view, e.g. '3X ⌀2.4 THRU'. Only groups with
    a hole drawn in the view (inside a detail's circle). Returns the notes."""
    from . import annot
    shape = shape or core.source_shape(view.Source)
    d, _r, _u = core.view_axes(view)
    every = find_holes(shape, view.Source)
    end_on = {h.key() for h in every if abs(abs(h.axis.dot(d)) - 1.0) < 1e-6}
    # the bore down a turned part's axis is dimensioned, not called out
    try:
        from . import hatching
        pa = hatching.part_axis(shape)
    except Exception:
        pa = None
    if pa is not None:
        mid = App.Vector(shape.BoundBox.Center)
        every = [h for h in every if not _same_line(h.centre, h.axis, mid, pa, tol=0.01 * shape.BoundBox.DiagonalLength)]
    cx, cy = core.view_center(view)
    s = core.view_scale(view)
    out = []
    taken = []
    for g in sorted(group_holes([h for h in every if h.key() not in end_on]),
                    key=lambda g: -g[0].radius):
        seen = []
        for h in g:
            p = _mouth(h, shape)
            try:
                local = core.model_to_local(view, p, shape)
            except Exception:
                continue
            if _inside_view(view, local):
                # the one opening towards the viewer, squarest to them, is
                # the one seen best; one seen edge-on is a last choice
                facing = (p - App.Vector(shape.BoundBox.Center)).dot(d) > 1e-6
                seen.append(((0 if facing else 1), -abs(h.axis.dot(d)), local))
        if not seen:
            continue
        _f, _s, local = min(seen, key=lambda t: (t[0], t[1]))
        ax, ay = cx + local[0] * s, cy + local[1] * s
        # the note out from the view's middle, past the others already placed
        vx, vy = local[0], local[1]
        n = (vx * vx + vy * vy) ** 0.5
        ux, uy = (vx / n, vy / n) if n > 1e-9 else (0.7071, 0.7071)
        # outside the view: past a detail's circle, or the view's box
        if view.isDerivedFrom("TechDraw::DrawViewDetail"):
            reach = float(view.Radius) * s
        else:
            x0, y0, x1, y1 = core.view_box(view)
            reach = max(abs(x1 - cx), abs(x0 - cx), abs(y1 - cy), abs(y0 - cy))
        # beside the view, level with the hole, on the hole's side (above
        # and below are where captions and the other views are)
        side = 1.0 if ux >= -1e-9 else -1.0
        bx = cx + side * (reach + gap + 12.0)
        by = ay
        for t in taken:
            if abs(bx - t[0]) < 30.0 and abs(by - t[1]) < 7.0:
                by = t[1] + (7.0 if uy >= 0 else -7.0)
        taken.append((bx, by))
        text = fill_value(callout_text(g, decimals, depth_decimals), g[0].radius * 2)
        note = annot.add_note(page, (bx, by), [text], anchor=(ax, ay))
        try:
            annot.keep_clear(note, page)     # off the notes and dimensions there
        except Exception:
            pass
        out.append(note)
    return out


def add_callouts(page, view, holes=None, side=False, decimals=None, depth_decimals=None):
    """One callout per group of identical holes seen end-on in the view;
    with ``side``, also leader notes for the holes seen from the side or
    at a slant (side_callouts). ``decimals`` / ``depth_decimals``: places
    for the diameters / depths (see callout_text)."""
    shape = core.source_shape(view.Source)
    if side and holes is None:
        notes = side_callouts(page, view, shape, decimals=decimals, depth_decimals=depth_decimals)
    else:
        notes = []
    holes = holes if holes is not None else holes_seen_end_on(view, shape)
    out = notes
    used = []
    # labels must not land on other views (they would be hidden under them)
    boxes = []
    for v in core.part_views(page):
        if not core.same(v, view):
            try:
                boxes.append(core.view_box(v))
            except Exception:
                pass
    # and the texts already there: dimensions, captions, symbols, balloons
    try:
        from . import clearance
        boxes.extend(clearance.obstacles(page, views=False))
    except Exception:
        pass
    # bigger holes first: they usually sit in the middle and need the space
    for g in sorted(group_holes(holes), key=lambda g: -g[0].radius):
        try:
            out.append(add_callout(page, view, g, shape, used, boxes=boxes,
                                   decimals=decimals, depth_decimals=depth_decimals))
        except ValueError:
            continue  # hidden in this view (no circle drawn)
    return out


def holes_for_edges(view, edge_names, shape=None):
    """Holes (seen end-on) matching selected circle edges 'EdgeN'."""
    shape = shape or core.source_shape(view.Source)
    picked = []
    for name in edge_names:
        try:
            e = view.getEdgeByIndex(int(name.replace("Edge", "")))
        except Exception:
            continue
        c = getattr(e, "Curve", None)
        if c is None or "Circle" not in c.TypeId:
            continue
        for h in holes_seen_end_on(view, shape):
            lx, ly = core.model_to_local(view, h.centre, shape)
            if abs(c.Radius - h.radius) < 1e-3 and \
                    math.hypot(c.Center.x - lx, c.Center.y - ly) < match_tolerance(h.radius):
                picked.append(h)
    if not picked:
        return []
    # expand to every hole identical to a picked one (for the 3X count)
    all_holes = holes_seen_end_on(view, shape)
    keys = {h.key() for h in picked}
    return [h for h in all_holes if h.key() in keys]


# ---------------------------------------------------------------------------
# Bolt circles
# ---------------------------------------------------------------------------
def bolt_circles(points, min_count=3, tol=1e-3, centre_marked=None):
    """Find sets of >= 3 points (same-size holes) lying on a common circle
    centred on their centroid. ``points`` is [(x, y)]. Returns
    [((cx, cy), R, [indices])]. ``centre_marked(cx, cy)`` tells whether a
    round feature (bore, boss) sits at the pattern centre: then four holes
    on a square are a bolt circle too, otherwise a rectangular pattern."""
    out = []
    if len(points) < min_count:
        return out
    cx = sum(p[0] for p in points) / len(points)
    cy = sum(p[1] for p in points) / len(points)
    rs = [math.hypot(p[0] - cx, p[1] - cy) for p in points]
    R = sum(rs) / len(rs)
    if R <= tol or not all(abs(r - R) < max(tol, R * 1e-4) for r in rs):
        return out
    # evenly spaced round the circle (a rectangle's corners are not)
    angles = sorted(math.atan2(p[1] - cy, p[0] - cx) for p in points)
    n = len(angles)
    gaps = [(angles[(i + 1) % n] - angles[i]) % (2 * math.pi) for i in range(n)]
    if any(abs(g - 2 * math.pi / n) > 1e-3 for g in gaps):
        return out
    # four holes on an axis-aligned square read as a rectangular pattern,
    # unless they surround a round feature (a flange)
    if n == 4 and all(abs(abs(math.cos(a)) - abs(math.sin(a))) < 1e-3 for a in angles) \
            and not (centre_marked and centre_marked(cx, cy)):
        return out
    out.append(((cx, cy), R, list(range(n))))
    return out
