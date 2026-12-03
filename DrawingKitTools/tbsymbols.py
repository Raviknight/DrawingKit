# SPDX-License-Identifier: LGPL-2.1-or-later
"""Drawn symbols in the title block, on any title block.

A surface texture symbol (√ with its Ra value, process, lay and method) can
go anywhere in the title block, DrawingKit's own blocks included, for the
general finish of the part. It is a DrawingKit symbol tied to the sheet
(not to a view), with no leader; double-click it to change it, drag it to
move it. A default set saves the title block's symbols with its values, by
their place from the title block's lower right corner, so a sheet that
takes the set gets them in the same place.
"""

import json

import FreeCAD as App

from . import annot, core

IN_BLOCK = "in_block"


def title_box(page):
    """Page box of the title block, or None."""
    try:
        _frame, title = core.drawing_area(page.Template.Template, *core.page_size(page))
        return title
    except Exception:
        return None


def symbols(page):
    """DrawingKit symbols placed in the page's title block."""
    out = []
    for o in page.Views:
        try:
            if annot.is_annotation(o) and annot._params(o).get(IN_BLOCK):
                out.append(o)
        except Exception:
            continue
    return out


def add_surface(page, x, y, params):
    """Surface texture symbol with its point at page (x, y), no leader."""
    p = dict(params)
    p["dir"] = [0.0, 1.0]
    p[IN_BLOCK] = True
    p.setdefault("tsize", 2.5)
    return annot._new(page, "surface", "Title block surface %s" % p.get("ra", ""), p, "free",
                      None, (x, y), (0.0, 0.0))


def _where(sym):
    a = getattr(sym, annot.ANCHOR)
    o = getattr(sym, annot.OFFSET)
    return a.x + o.x, a.y + o.y


def save_list(page):
    """[{'kind', 'dx', 'dy', 'params'}] of the title block's symbols, each
    placed from the block's lower right corner (for a default set)."""
    box = title_box(page)
    if box is None:
        return []
    out = []
    for s in symbols(page):
        x, y = _where(s)
        p = {k: v for k, v in annot._params(s).items() if k not in ("dir", "fields")}
        p.update({k: v for k, v in annot._values(s).items() if k in ("ra", "method")})
        out.append({"kind": getattr(s, annot.KIND), "dx": round(x - box[2], 3),
                    "dy": round(y - box[1], 3), "params": p})
    return out


def place_list(page, items, replace=True):
    """Put symbols saved by save_list into the page's title block (the
    ones there go first, if ``replace``). Returns the symbols made."""
    box = title_box(page)
    if box is None or not items:
        return []
    if replace:
        for s in symbols(page):
            page.removeView(s)
            page.Document.removeObject(s.Name)
    made = []
    for it in items:
        try:
            if it.get("kind") != "surface":
                continue
            made.append(add_surface(page, box[2] + float(it["dx"]), box[1] + float(it["dy"]),
                                    it.get("params") or {}))
        except Exception as e:
            App.Console.PrintWarning("DrawingKit title block symbol: %s\n" % e)
    return made


def apply_set(page, key):
    """The default set's title block symbols on the page (when it has any;
    a set without symbols leaves the page's as they are)."""
    from . import titleblock
    items = titleblock.read_set(key).get(titleblock.SYMBOLS) if key else None
    if not items:
        return []
    return place_list(page, items, replace=True)


def new_sheet(page):
    """A new sheet: its default set's symbols, if it has none yet."""
    from . import titleblock
    if symbols(page):
        return []
    key = titleblock.page_set(page)
    return apply_set(page, key) if key else []
