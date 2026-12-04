# SPDX-License-Identifier: LGPL-2.1-or-later
"""Typing straight into the title block (GUI only).

A click on a title block field opens a small text box right over it, at the
field's size: Enter keeps what you typed, Esc drops it, Tab / Shift+Tab
keep it and go to the next / previous field, a click elsewhere keeps it.
A strip of drawing symbols (⌀ ± ° √ ⌴ ⌵ ↧ ... and the GD&T marks) sits
under the box, and the right-click menu has them too. A double-click opens
the full Title block form on that field. Each field typed is one Undo step.
"""

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

try:
    from PySide import QtWidgets
except ImportError:
    QtWidgets = QtGui

# characters for title block text: (symbol, what it is)
SYMBOLS = [("⌀", "Diameter"), ("±", "Plus/minus"), ("°", "Degree"), ("µ", "Micro (µm, µin)"),
           ("√", "Surface finish"), ("×", "By / times"), ("□", "Square"),
           ("⌴", "Counterbore"), ("⌵", "Countersink"), ("↧", "Depth"), ("≤", "At most"),
           ("≥", "At least"), ("℄", "Centre line")]
GDT = [("⌖", "Position"), ("⏥", "Flatness"), ("⏤", "Straightness"), ("○", "Circularity"),
       ("⌭", "Cylindricity"), ("⟂", "Perpendicularity"), ("∥", "Parallelism"),
       ("∠", "Angularity"), ("⌒", "Profile of a line"), ("⌓", "Profile of a surface"),
       ("◎", "Concentricity"), ("⌯", "Symmetry"), ("↗", "Circular runout"),
       ("⌰", "Total runout"), ("Ⓜ", "MMC"), ("Ⓛ", "LMC"), ("Ⓢ", "RFS"), ("Ⓟ", "Projected zone")]


def symbol_menu(menu, insert):
    """Add 'Symbol' and 'GD&T symbol' submenus to ``menu``; picking one calls
    insert(character)."""
    for title, items in (("Symbol", SYMBOLS), ("GD&T symbol", GDT)):
        sub = menu.addMenu(title)
        for ch, tip in items:
            act = sub.addAction("%s   %s" % (ch, tip))
            act.triggered.connect(lambda _c=False, c=ch: insert(c))
    return menu


def add_symbol_menu(edit):
    """Give a QLineEdit a right-click menu with the drawing symbols."""
    edit.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)

    def show(pos):
        m = edit.createStandardContextMenu()
        m.addSeparator()
        symbol_menu(m, edit.insert)
        m.exec_(edit.mapToGlobal(pos)) if hasattr(m, "exec_") else m.exec(edit.mapToGlobal(pos))
        m.deleteLater()
    edit.customContextMenuRequested.connect(show)
    return edit


# ---------------------------------------------------------------------------
# Where the fields are
# ---------------------------------------------------------------------------
_INFO = {}


def _sheet(page):
    """({field name: (x, y, font size, anchor, bold)}, [(x, y0, y1)]):
    page mm (y up) of each field's text start (baseline), its size in mm,
    its alignment and whether it is bold; and the title block's upright
    lines."""
    from . import core, fieldmap, textlayer
    tpl = page.Template
    path = getattr(tpl, "Template", "") or ""
    if path in _INFO:
        return _INFO[path]
    svg = fieldmap._svg(tpl)
    W, H = core.page_size(page)
    vb = textlayer._viewbox(svg) if svg else None
    kx = ky = 1.0
    x0 = y0 = 0.0
    if vb:
        (x0, y0, vw, vh), _w, _h = vb
        kx, ky = W / vw if vw else 1.0, H / vh if vh else 1.0
    out = {}
    for n, x, y, size, anchor, bold in (fieldmap.svg_field_info(svg, bold=True) if svg else []):
        out[n] = ((x - x0) * kx, H - (y - y0) * ky, size * ky, anchor, bold)
    lines = [((x - x0) * kx, H - (b - y0) * ky, H - (a - y0) * ky)
             for x, a, b in (fieldmap.svg_vertical_lines(svg) if svg else [])]
    _INFO[path] = (out, lines)
    return _INFO[path]


def field_info(page):
    """{field name: (x, y, font size, anchor, bold)}: page mm (y up) of
    each field's text start (baseline), its size in mm, its alignment and
    whether it is bold."""
    return _sheet(page)[0]


def field_order(page):
    """The fields in the order Tab goes through them, as the title block
    reads: split at the lines running right down it (the tolerance block
    beside the title, say), each part row by row from the top, left to
    right."""
    from . import fieldmap
    info, lines = _sheet(page)
    spots = [(k, x, y, size) for k, (x, y, size, _a, _b) in info.items()
             if not k.startswith("tolsize_")]      # edited with Tolerances by size
    return fieldmap.reading_order(spots, lines)


# ---------------------------------------------------------------------------
# The text box
# ---------------------------------------------------------------------------
class FieldEditor(QtWidgets.QLineEdit):
    current = None

    def __init__(self, page, gview, name):
        super().__init__(gview.viewport())
        self.page, self.gview, self.name = page, gview, name
        self.closing = False
        texts = dict(page.Template.EditableTexts)
        self.start = texts.get(name, "")
        self.setText(self.start)
        self.setFrame(False)
        self.setStyleSheet("QLineEdit { background: #fffbe6; border: 1px solid #3a7bd5; "
                           "color: black; padding: 0px 2px; }")
        try:
            from . import fieldmap, titleblock
            lab = dict((k, l) for k, l, _v in titleblock.fields(page)).get(name, name)
            role = fieldmap.role_of(page).get(name, name)
            tip = lab
            if role in titleblock.AUTO:
                tip += " (DrawingKit fills it; what you type stays. Clear it to have " \
                       "DrawingKit fill it again)"
            self.setToolTip(tip + "\nEnter: keep  Esc: drop  Tab: next field  "
                                  "double-click: the Title block form")
        except Exception:
            pass
        add_symbol_menu(self)
        self.strip = self._make_strip()
        self.textChanged.connect(lambda _t: self.place())
        self.place()
        self.show()
        self.strip.show()
        self.setFocus()
        self.selectAll()

    def _make_strip(self):
        w = QtWidgets.QFrame(self.gview.viewport())
        w.setStyleSheet("QFrame { background: #f4f4f4; border: 1px solid #b0b0b0; }"
                        "QToolButton { border: none; padding: 1px 3px; }"
                        "QToolButton:hover { background: #dde8f8; }")
        lay = QtWidgets.QHBoxLayout(w)
        lay.setContentsMargins(2, 0, 2, 0)
        lay.setSpacing(0)
        f = QtGui.QFont(w.font())
        f.setPixelSize(15)
        w.setFont(f)
        for ch, tip in SYMBOLS:
            b = QtWidgets.QToolButton(w)
            b.setText(ch)
            b.setFont(f)
            b.setMinimumWidth(22)
            b.setToolTip(tip)
            b.setFocusPolicy(QtCore.Qt.NoFocus)     # the text box keeps the cursor
            b.clicked.connect(lambda _c=False, c=ch: self.insert(c))
            lay.addWidget(b)
        more = QtWidgets.QToolButton(w)
        more.setText("GD&&T ▾")
        more.setFocusPolicy(QtCore.Qt.NoFocus)
        more.setFont(f)
        menu = QtWidgets.QMenu(more)
        for ch, tip in GDT:
            act = menu.addAction("%s   %s" % (ch, tip))
            act.triggered.connect(lambda _c=False, c=ch: self.insert(c))
        more.setMenu(menu)
        more.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        lay.addWidget(more)
        w.adjustSize()
        return w

    def place(self):
        """Over the field, at the field's size, on screen as zoomed now."""
        from . import interact
        info = field_info(self.page).get(self.name)
        if info is None:
            return
        fx, fy, size, anchor, bold = info
        zoom = abs(self.gview.transform().m11()) or 1.0
        px = max(7.0, size * interact.rez() * zoom)
        f = QtGui.QFont(self.font())
        f.setPixelSize(int(round(px)))
        f.setBold(bool(bold))
        self.setFont(f)
        fm = QtGui.QFontMetrics(f)
        adv = fm.horizontalAdvance if hasattr(fm, "horizontalAdvance") else fm.width
        w = int(max(adv(self.text() or " ") + px, adv("M") * 8))
        h = int(px * 1.45) + 2
        p = self.gview.mapFromScene(interact.to_scene(fx, fy))
        top = int(p.y() - px * 1.12)
        if anchor == "middle":
            left = int(p.x() - w / 2.0)
            self.setAlignment(QtCore.Qt.AlignHCenter | QtCore.Qt.AlignVCenter)
        elif anchor == "end":
            left = int(p.x() - w + px * 0.3)
            self.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        else:
            left = int(p.x() - px * 0.3)
            self.setAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)
        self.setGeometry(left, top, w, h)
        vw = self.gview.viewport().width()
        sw = self.strip.sizeHint().width()
        sx = max(0, min(left, vw - sw))
        self.strip.setGeometry(sx, top + h + 1, sw, self.strip.sizeHint().height())

    # -- keys and focus ------------------------------------------------------
    def keyPressEvent(self, event):
        k = event.key()
        if k in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter):
            self.finish(True)
            return
        if k == QtCore.Qt.Key_Escape:
            self.finish(False)
            return
        if k in (QtCore.Qt.Key_Tab, QtCore.Qt.Key_Backtab):
            back = k == QtCore.Qt.Key_Backtab or bool(event.modifiers() & QtCore.Qt.ShiftModifier)
            self.finish(True, step=-1 if back else 1)
            return
        super().keyPressEvent(event)

    def event(self, e):
        # Tab never leaves the box on its own: it goes to the next field
        if e.type() == QtCore.QEvent.KeyPress and e.key() in (QtCore.Qt.Key_Tab,
                                                               QtCore.Qt.Key_Backtab):
            self.keyPressEvent(e)
            return True
        return super().event(e)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        if self.closing:
            return
        # a menu (right-click, GD&T) taking the focus doesn't end typing
        if event.reason() == QtCore.Qt.PopupFocusReason:
            return
        QtCore.QTimer.singleShot(0, lambda: self.finish(True) if not self.closing
                                 and not self.hasFocus() else None)

    def mouseDoubleClickEvent(self, event):
        # double-click: the full form, on this field
        self.finish(False)
        from . import commands
        page, name = self.page, self.name
        QtCore.QTimer.singleShot(0, lambda: commands.edit_title_block(page, name))

    # -- done ----------------------------------------------------------------
    def finish(self, keep, step=0):
        if self.closing:
            return
        self.closing = True
        text = self.text()
        page, gview, name = self.page, self.gview, self.name
        try:
            if keep and text != self.start:
                commit(page, name, text)
        except Exception as e:
            App.Console.PrintError("DrawingKit title block: %s\n" % e)
        self.strip.hide()
        self.hide()
        self.strip.deleteLater()
        self.deleteLater()
        if FieldEditor.current is self:
            FieldEditor.current = None
        if step:
            order = field_order(page)
            if name in order and len(order) > 1:
                nxt = order[(order.index(name) + step) % len(order)]
                QtCore.QTimer.singleShot(0, lambda: open_editor(page, gview, nxt))
                return
        try:
            gview.setFocus()
        except Exception:
            pass


def commit(page, name, text):
    """Write one field as typed: one Undo step, the sheet redrawn."""
    from . import commands, titleblock
    doc = page.Document
    commands.run_in_transaction(doc, "DrawingKit title block field",
                                lambda: titleblock.write_by_hand(page, {name: text}))
    doc.recompute()
    commands.redraw_template(page)


def open_editor(page, gview, name):
    """The text box over field ``name`` (closing any other first)."""
    close_editor(keep=True)
    if name not in field_info(page):
        return None
    FieldEditor.current = FieldEditor(page, gview, name)
    return FieldEditor.current


def close_editor(keep=True):
    ed = FieldEditor.current
    if ed is not None:
        try:
            ed.finish(keep)
        except RuntimeError:
            FieldEditor.current = None


def follow_view():
    """Keep the box on its field after a zoom or pan."""
    ed = FieldEditor.current
    if ed is not None:
        try:
            ed.place()
        except RuntimeError:
            FieldEditor.current = None
