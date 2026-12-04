# SPDX-License-Identifier: LGPL-2.1-or-later
"""Headless tests for DrawingKit. Run with: freecadcmd tests/run_tests.py"""

import math
import os
import re
import unittest

import FreeCAD as App

from DrawingKitTools import core
from DrawingKitTools import titleblock as _titleblock

# Keep the tests off the user's own title block defaults, company file and
# title block preferences (they would change every sheet the tests make).
import tempfile as _tempfile
_NO_DEFAULTS = os.path.join(_tempfile.mkdtemp(), "no_defaults.json")
_titleblock.user_file = lambda: _NO_DEFAULTS
_titleblock.company_file = lambda: ""
_REAL_STYLE = _titleblock.style
_titleblock.style = lambda: "iso"
from DrawingKitTools import blocks as _blocks
_blocks.user_dir = lambda: os.path.join(os.path.dirname(_NO_DEFAULTS), "TitleBlocks")

# the model's own front view (most tests are written against it)
FRONT = core.STANDARD_DIRECTIONS["Front"]


def make_box(doc, length=400, width=300, height=50):
    box = doc.addObject("Part::Box", "Box")
    box.Length, box.Width, box.Height = length, width, height
    doc.recompute()
    return box


class TestScales(unittest.TestCase):
    def test_scale_text(self):
        self.assertEqual(core.scale_text(1.0), "1:1")
        self.assertEqual(core.scale_text(0.5), "1:2")
        self.assertEqual(core.scale_text(0.1), "1:10")
        self.assertEqual(core.scale_text(2.0), "2:1")

    def test_pick_largest_fitting(self):
        # 700 x 350 model mm into 380 x 231 paper mm with 15 mm gaps -> 1:2
        self.assertEqual(core.pick_scale_for_box(700, 350, 380, 231, 15, 15), 0.5)
        # tiny part gets enlarged
        self.assertEqual(core.pick_scale_for_box(10, 10, 380, 231), 20.0)
        # exact fit counts as fitting
        self.assertEqual(core.pick_scale_for_box(200, 100, 200, 100), 1.0)

    def test_nothing_fits_gives_smallest(self):
        self.assertEqual(core.pick_scale_for_box(1e9, 1e9, 10, 10), 0.001)

    def test_scales_are_standard_and_sorted(self):
        values = [core.scale_value(r) for r in core.STANDARD_SCALES]
        self.assertEqual(values, sorted(values, reverse=True))
        for v in (1.0, 0.5, 0.2, 0.1, 2.0, 5.0):
            self.assertIn(v, values)


class TestLetters(unittest.TestCase):
    def test_first_letters(self):
        self.assertEqual(core.next_free_letter([]), "A")
        self.assertEqual(core.next_free_letter(["A"]), "B")
        self.assertEqual(core.next_free_letter(["A", "C"]), "B")
        self.assertEqual(core.next_free_letter(["a", " b "]), "C")

    def test_skips_i_o_q(self):
        self.assertEqual(core.next_free_letter(list("ABCDEFGH")), "J")
        self.assertNotIn("I", core.LETTERS)
        self.assertNotIn("O", core.LETTERS)
        self.assertNotIn("Q", core.LETTERS)

    def test_doubles_after_z(self):
        self.assertEqual(core.next_free_letter(core.LETTERS), "AA")
        self.assertEqual(core.next_free_letter(core.LETTERS + ["AA"]), "BB")


class TestTemplates(unittest.TestCase):
    def test_bundled_sizes_found(self):
        t = core.available_templates()
        for size in core.ISO_SIZES:
            self.assertIn((size, "Landscape"), t)
        self.assertIn(("A4", "Portrait"), t)
        for size in ("ANSI A", "ANSI B", "ANSI C", "ANSI D"):
            self.assertIn((size, "Landscape"), t)
            self.assertIn((size, "Portrait"), t)

    def test_prefers_title_block(self):
        t = core.available_templates()
        self.assertTrue(t[("A3", "Landscape")].endswith("A3_Landscape_ISO5457_minimal.svg"))

    def test_iso_drawing_area(self):
        path = core.available_templates()[("A3", "Landscape")]
        frame, title = core.drawing_area(path, 420, 297)
        self.assertEqual(frame, (20, 10, 410, 287))
        # title block frame is 230..410 x 10..46; the material/scale row
        # above it (up to y=58) must count as title block too
        self.assertEqual(title[:3], (230, 10, 410))
        self.assertGreaterEqual(title[3], 58)

    def test_title_block_measured_without_iso_ids(self):
        import tempfile
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" '
               'xmlns:freecad="http://www.freecad.org/wiki/index.php?title=Svg_Namespace" '
               'width="420mm" height="297mm" viewBox="0 0 420 297">'
               '<rect x="10" y="10" width="400" height="277"/>'
               # zone letters and numbers round the border
               '<text x="5" y="150">C</text><text x="415" y="150">C</text>'
               '<text x="100" y="292">2</text><text x="100" y="292">3</text>'
               # a 120 x 30 block in the corner: captions and fields
               '<text x="292" y="262">Title</text>'
               '<text freecad:editable="PartName" x="292" y="270">X</text>'
               '<text x="350" y="280">Scale</text>'
               '<text freecad:editable="Masstab" x="350" y="285">1:1</text>'
               '<text x="395" y="285">A3</text></svg>')
        path = os.path.join(tempfile.mkdtemp(), "company.svg")
        with open(path, "w", encoding="utf-8") as f:
            f.write(svg)
        frame, title = core.drawing_area(path, 420, 297)
        self.assertEqual(frame, (10, 10, 410, 287))
        self.assertAlmostEqual(title[0], 289.0)          # 3 mm left of its texts
        self.assertEqual((title[1], title[2]), (10, 410))
        self.assertAlmostEqual(title[3], 297 - 262 + 6.0)  # just over the top caption
        # a template with no texts low down keeps the 180 x 60 guess
        with open(path, "w", encoding="utf-8") as f:
            f.write(svg.split("<text")[0] + "</svg>")
        self.assertEqual(core.drawing_area(path, 420, 297)[1], (230, 10, 410, 70))

    def test_drawingkit_template_every_size_both_ways(self):
        import tempfile
        import xml.etree.ElementTree as ET
        from DrawingKitTools import templates as d2t
        out = tempfile.mkdtemp()
        for size in d2t.SIZES:
            for orient in d2t.ORIENTATIONS:
                for first in (True, False):
                    path = d2t.template_path(size, orient, first, out)
                    ET.parse(path)  # valid XML
                    w, h = d2t.page_size(size, orient)
                    frame, title = core.drawing_area(path, w, h)
                    self.assertEqual(frame, (20, 10, w - 10, h - 10), (size, orient))
                    self.assertAlmostEqual(title[0], w - 10 - 180, places=6)
                    self.assertAlmostEqual(title[3], 10 + 36, places=6)
                    # A4 portrait: the title block is as wide as the frame
                    self.assertGreaterEqual(len(core.free_regions(frame, title)), 1)

    def test_drawingkit_template_fields(self):
        from DrawingKitTools import templates as d2t
        text = d2t.make_svg("A3", "Landscape", True)
        for name in ("title", "scale", "drawing_number", "part_material", "creator",
                     "date_of_issue", "sheet_number", "revision_index"):
            self.assertIn('freecad:editable="%s"' % name, text)
        self.assertIn('id="projection_symbol"', text)
        self.assertNotEqual(d2t.make_svg("A3", "Landscape", False), text)
        with self.assertRaises(ValueError):
            d2t.page_size("A3", "Sideways")


class DocTest(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("DrawingKitTest")
        self.box = make_box(self.doc)

    def tearDown(self):
        App.closeDocument(self.doc.Name)


class TestPages(DocTest):
    def test_create_every_page_size(self):
        from DrawingKitTools import templates as d2t
        for size in d2t.SIZES:
            for orient in d2t.ORIENTATIONS:
                page = core.create_page(self.doc, size, orient)
                self.doc.recompute()
                w, h = core.page_size(page)
                self.assertEqual((w, h), d2t.page_size(size, orient))
                self.assertIn("DrawingKit_", page.Template.Template)
                self.assertIn("scale", page.Template.EditableTexts)

    def test_projection_symbol_follows_page(self):
        page = core.create_page(self.doc, "A3", "Landscape")
        want = "_1st.svg" if core.page_first_angle(page) else "_3rd.svg"
        self.assertTrue(page.Template.Template.endswith(want))

    def test_freecad_template_still_available(self):
        page = core.create_page(self.doc, "A3", "Landscape", drawingkit_template=False)
        self.assertTrue(page.Template.Template.endswith("A3_Landscape_ISO5457_minimal.svg"))

    def test_missing_template_raises(self):
        with self.assertRaises(ValueError):
            core.create_page(self.doc, "A0", "Sideways")


class TestViews(DocTest):
    def test_400x300_part_fits_a3_at_1_2(self):
        page = core.create_page(self.doc, "A3", "Landscape")
        group = core.add_standard_views(page, [self.box], isometric=False, front=FRONT)
        self.doc.recompute()
        self.assertEqual(page.Scale, 0.5)
        self.assertEqual(sorted(v.Type for v in group.Views), ["Front", "Right", "Top"])
        for v in group.Views:
            self.assertIn("Up-to-date", v.State)
        self.assertInsideFrame(page, group)

    def test_isometric_added_and_smaller_scale(self):
        page = core.create_page(self.doc, "A3", "Landscape")
        group = core.add_standard_views(page, [self.box], isometric=True, front=FRONT)
        self.doc.recompute()
        self.assertIn("FrontTopRight", [v.Type for v in group.Views])
        self.assertLess(page.Scale, 0.5)
        self.assertInsideFrame(page, group)

    def test_small_part_on_a4_is_enlarged(self):
        small = make_box(self.doc, 20, 10, 5)
        page = core.create_page(self.doc, "A4", "Portrait")
        core.add_standard_views(page, [small], front=FRONT)
        self.assertGreaterEqual(page.Scale, 2.0)

    def test_layout_matches_techdraw_placement(self):
        # With TechDraw's own AutoDistribute on, it must place every view
        # exactly where DrawingKit's layout puts them when it is off.
        page = core.create_page(self.doc, "A3", "Landscape")
        group = core.add_standard_views(page, [self.box], isometric=True, front=FRONT)
        ours = {v.Name: (float(v.X), float(v.Y)) for v in group.Views}
        core.make_aligned(group, False)
        self.doc.recompute()
        for v in group.Views:
            self.assertAlmostEqual(float(v.X), ours[v.Name][0], places=3, msg=v.Type)
            self.assertAlmostEqual(float(v.Y), ours[v.Name][1], places=3, msg=v.Type)

    def test_every_view_drawn_at_page_scale(self):
        # The bug Ravi saw: views kept their first (1:1) drawing.
        page = core.create_page(self.doc, "A3", "Landscape")
        group = core.add_standard_views(page, [self.box], front=FRONT)
        self.doc.recompute()
        import Part
        s = page.Scale
        expect = {"Front": (400, 50), "Top": (400, 300), "Right": (300, 50)}
        for v in group.Views:
            bb = Part.makeCompound(v.getVisibleEdges()).BoundBox
            w, h = expect[v.Type]
            self.assertAlmostEqual(bb.XLength, w * s, places=2, msg=v.Type)
            self.assertAlmostEqual(bb.YLength, h * s, places=2, msg=v.Type)

    def test_standard_directions_match_techdraw(self):
        page = core.create_page(self.doc, "A3", "Landscape")
        group = core.add_standard_views(page, [self.box], isometric=True, front=FRONT)
        self.doc.recompute()
        for v in group.Views:
            d, x = core.STANDARD_DIRECTIONS[v.Type]
            d, x = App.Vector(d).normalize(), App.Vector(x).normalize()
            self.assertTrue(App.Vector(v.Direction).normalize().isEqual(d, 1e-9), v.Type)
            self.assertTrue(App.Vector(v.XDirection).normalize().isEqual(x, 1e-9), v.Type)

    def test_stale_drawings_detected(self):
        import Part
        part = self.doc.addObject("Part::Feature", "Plain")
        part.Shape = Part.makeBox(100, 80, 60)
        page = core.create_page(self.doc, "A3", "Landscape")
        group = core.add_standard_views(page, [part], front=FRONT)
        self.doc.recompute()
        views = core.part_views(page)
        self.assertEqual(core.stale_views(views), [])
        # Headless FreeCAD redraws synchronously, so make the drawings stale
        # by growing the part 3x without recomputing the views.
        part.Shape = Part.makeBox(300, 240, 180)
        self.assertEqual(len(core.stale_views(views)), 3)
        core.redraw([group] + list(group.Views))
        self.assertEqual(core.stale_views(views), [])

    def test_title_block_shows_scale(self):
        page = core.create_page(self.doc, "A3", "Landscape")
        core.add_standard_views(page, [self.box], front=FRONT)
        self.assertEqual(page.Template.EditableTexts["scale"], "1 : 2")

    def test_views_slide_on_one_axis_only(self):
        page = core.create_page(self.doc, "A3", "Landscape")
        group = core.add_standard_views(page, [self.box], isometric=True, front=FRONT)
        self.doc.recompute()
        self.assertTrue(core.is_aligned(group))
        self.assertFalse(group.AutoDistribute)
        right, top = group.getItemByLabel("Right"), group.getItemByLabel("Top")
        iso = group.getItemByLabel("FrontTopRight")
        front = group.Anchor
        # side view dragged diagonally: keeps the new X, snaps Y back
        right.X, right.Y = float(right.X) - 20, 33.0
        self.assertTrue(core.enforce_alignment(right))
        self.assertEqual(float(right.Y), 0.0)
        # top view dragged diagonally: keeps the new Y, snaps X back
        top.X, top.Y = 12.0, float(top.Y) - 10
        self.assertTrue(core.enforce_alignment(top))
        self.assertEqual(float(top.X), 0.0)
        # isometric is free
        iso.X, iso.Y = 1.0, 2.0
        self.assertFalse(core.enforce_alignment(iso))
        self.assertEqual((float(iso.X), float(iso.Y)), (1.0, 2.0))
        # front view drags the whole group
        gx, gy = float(group.X), float(group.Y)
        front.X, front.Y = 5.0, 7.0
        self.assertTrue(core.enforce_alignment(front))
        self.assertEqual((float(group.X), float(group.Y)), (gx + 5.0, gy + 7.0))
        self.assertEqual((float(front.X), float(front.Y)), (0.0, 0.0))

    def test_alignment_off_leaves_views_alone(self):
        page = core.create_page(self.doc, "A3", "Landscape")
        group = core.add_standard_views(page, [self.box], front=FRONT)
        core.make_aligned(group, False)
        right = group.getItemByLabel("Right")
        right.Y = 40.0
        self.assertFalse(core.enforce_alignment(right))

    def test_first_angle_detected(self):
        page = core.create_page(self.doc, "A3", "Landscape")
        group = core.add_standard_views(page, [self.box], front=FRONT)
        self.doc.recompute()
        right = group.getItemByLabel("Right")
        # First angle puts the right view on the left of the front view.
        self.assertEqual(core.is_first_angle(group), float(right.X) < 0)

    def assertInsideFrame(self, page, group):
        frame, _ = core.drawing_area(page.Template.Template, *core.page_size(page))
        for item in group.Views:
            x0, y0, x1, y1 = core.view_box(item)
            self.assertGreaterEqual(x0, frame[0] - 0.01, item.Type)
            self.assertGreaterEqual(y0, frame[1] - 0.01, item.Type)
            self.assertLessEqual(x1, frame[2] + 0.01, item.Type)
            self.assertLessEqual(y1, frame[3] + 0.01, item.Type)


class TestSectionsAndFit(DocTest):
    def setUp(self):
        super().setUp()
        self.page = core.create_page(self.doc, "A3", "Landscape")
        self.group = core.add_standard_views(self.page, [self.box], front=FRONT)
        self.doc.recompute()
        self.front = self.group.getItemByLabel("Front")

    def test_sections_get_next_letters(self):
        a = core.add_section(self.page, self.front)
        b = core.add_section(self.page, self.front, direction="Down")
        self.doc.recompute()
        self.assertEqual((a.SectionSymbol, b.SectionSymbol), ("A", "B"))
        self.assertEqual(a.Label, "Section A-A")
        self.assertIn("Up-to-date", a.State)
        self.assertIn("Up-to-date", b.State)
        self.assertGreater(len(a.getVisibleEdges()), 0)

    def test_caption_slides_off_a_line_and_back(self):
        from DrawingKitTools import captions, clearance
        sec = core.add_section(self.page, self.front)
        self.doc.recompute()
        cap = sec.Caption
        self.assertTrue(cap.strip())
        self.assertEqual(captions.text(sec), cap)
        b0 = captions.box(sec, 0.0)
        mid = (b0[0] + b0[2]) / 2.0
        real = captions._segments
        try:
            # a dimension line running down through the caption's middle
            captions._segments = lambda page, view: ([((mid, b0[3] + 20.0), (mid, b0[1] - 20.0))], [])
            self.assertTrue(captions.clear(sec))
            self.assertTrue(captions.moved(sec))
            self.assertEqual(sec.Caption, "")                  # TechDraw's own is empty
            self.assertEqual(captions.text(sec), cap)          # the text is kept
            b = captions.box(sec)
            self.assertTrue(b[2] < mid - 0.9 or b[0] > mid + 0.9, b)   # clear of the line
            self.assertEqual(clearance.caption_box(sec), b)
            note_name = captions._state(sec)["note"]
            self.assertIsNotNone(self.doc.getObject(note_name))
            # a new text goes to the moved caption
            captions.set_text(sec, cap + " SCALE 2 : 1")
            self.assertEqual(sec.Caption, "")
            self.assertEqual(captions.text(sec), cap + " SCALE 2 : 1")
            captions.set_text(sec, cap)
            # the line gone: back to the middle, TechDraw's own again
            captions._segments = lambda page, view: ([], [])
            self.assertTrue(captions.clear(sec))
            self.assertFalse(captions.moved(sec))
            self.assertEqual(sec.Caption, cap)
            self.assertIsNone(self.doc.getObject(note_name))
            # moved by hand: clear leaves it
            captions.move(sec, 30.0)
            self.assertFalse(captions.clear(sec))
            self.assertAlmostEqual(captions.shift(sec), 30.0)
            captions.move(sec, 0.0)
            self.assertEqual(sec.Caption, cap)
        finally:
            captions._segments = real

    def test_section_matches_techdraw_direction_rules(self):
        sec = core.add_section(self.page, self.front, direction="Right")
        # TechDraw "Right": normal = -base X direction, X dir = base direction
        self.assertTrue(sec.SectionNormal.isEqual(App.Vector(-1, 0, 0), 1e-9))
        self.assertTrue(sec.XDirection.isEqual(App.Vector(0, -1, 0), 1e-9))

    def test_letters_skip_detail_reference(self):
        detail = self.doc.addObject("TechDraw::DrawViewDetail", "Detail")
        self.page.addView(detail)
        detail.Reference = "A"
        sec = core.add_section(self.page, self.front)
        self.assertEqual(sec.SectionSymbol, "B")

    def test_letters_skip_datum_letters(self):
        from DrawingKitTools import annot
        x0, y0, x1, y1 = core.view_box(self.front)
        annot.add_datum(self.page, (x0 + x1) / 2, y1)            # datum A
        sec = core.add_section(self.page, self.front)
        self.assertEqual(sec.SectionSymbol, "B")
        self.assertEqual(annot.next_datum_letter(self.doc), "C")

    def test_section_at_its_own_scale(self):
        from DrawingKitTools import standards
        sec = core.add_section(self.page, self.front)
        self.doc.recompute()
        page_scale = core.view_scale(self.group)
        core.set_view_scale(sec, page_scale * 2)
        self.assertAlmostEqual(core.view_scale(sec), page_scale * 2, places=9)
        self.assertEqual(sec.Caption, standards.section_caption(
            "A", None, core.scale_text(page_scale * 2)))
        # the page changes scale: the section keeps its zoom over it
        new = core.step_page_scale(self.page, -1)
        self.assertAlmostEqual(core.view_scale(sec), new * 2, places=9)
        # back to the page's scale: the caption drops the scale
        core.set_view_scale(sec, new)
        self.assertEqual(sec.Caption, standards.section_caption("A"))
        # a projection group's view follows the page
        with self.assertRaises(ValueError):
            core.set_view_scale(self.front, 1.0)

    def test_fit_page_after_section_keeps_everything_inside(self):
        core.add_section(self.page, self.front)
        self.page.Scale = 5.0  # deliberately wrong
        scale = core.fit_page(self.page)
        self.doc.recompute()
        self.assertLess(scale, 0.5 + 1e-9)
        frame, _ = core.drawing_area(self.page.Template.Template, *core.page_size(self.page))
        for v in core.part_views(self.page):
            x0, y0, x1, y1 = core.view_box(v)
            self.assertGreaterEqual(x0, frame[0] - 0.01, v.Label)
            self.assertLessEqual(x1, frame[2] + 0.01, v.Label)
            self.assertGreaterEqual(y0, frame[1] - 0.01, v.Label)
            self.assertLessEqual(y1, frame[3] + 0.01, v.Label)

    def test_fit_page_without_group_raises(self):
        empty = core.create_page(self.doc, "A4", "Landscape")
        with self.assertRaises(ValueError):
            core.fit_page(empty)

    def _title_scale(self):
        texts = dict(self.page.Template.EditableTexts)
        keys = [k for k in texts if k.lower() == "scale"]
        return texts[keys[0]] if keys else None

    def test_scale_down_then_up_steps_one_standard_scale(self):
        fitted = core.fit_page(self.page)
        down = core.step_page_scale(self.page, -1)
        self.assertAlmostEqual(down, core.next_standard_scale(fitted, -1))
        self.assertAlmostEqual(core.view_scale(self.group), down)
        up = core.step_page_scale(self.page, +1)
        self.assertAlmostEqual(up, fitted)

    def test_scale_up_past_fit_refuses(self):
        core.fit_page(self.page)
        with self.assertRaises(ValueError):
            core.step_page_scale(self.page, +1)

    def test_detail_keeps_its_zoom_over_the_page(self):
        core.fit_page(self.page)
        s = core.view_scale(self.front)
        cx, cy = core.view_center(self.front)
        det = core.add_detail(self.page, self.front, (cx, cy), 10.0, (60, 60))
        ratio = core.view_scale(det) / s
        core.step_page_scale(self.page, -1)
        # same zoom over its view, on the nearest standard scale
        want = core.nearest_standard_scale(ratio * core.view_scale(self.front))
        self.assertAlmostEqual(core.view_scale(det), want)
        self.assertGreater(core.view_scale(det), core.view_scale(self.front))
        from DrawingKitTools import standards
        self.assertEqual(det.Caption, standards.detail_caption(
            det.Reference, core.scale_text(core.view_scale(det))))

    def test_detail_step_stays_larger_than_its_view(self):
        core.fit_page(self.page)
        s = core.view_scale(self.front)
        cx, cy = core.view_center(self.front)
        det = core.add_detail(self.page, self.front, (cx, cy), 10.0, (60, 60), scale=2 * s)
        with self.assertRaises(ValueError):
            core.step_view_scale(det, -1)
        up = core.step_view_scale(det, +1)
        self.assertGreater(up, 2 * s)
        with self.assertRaises(ValueError):
            core.step_view_scale(self.front, +1)

    def test_any_scale_goes_in_title_block_as_typed(self):
        value, label = core.parse_scale("1:7")
        scale = core.set_page_scale(self.page, value, label)
        self.assertAlmostEqual(scale, 1 / 7.0)
        self.assertAlmostEqual(core.view_scale(self.front), 1 / 7.0)
        if self._title_scale() is not None:
            self.assertEqual(self._title_scale(), "1 : 7")
        with self.assertRaises(ValueError):
            core.set_page_scale(self.page, 50.0, "50 : 1")

    def test_isometric_set_apart_when_the_grid_does_not_fit(self):
        # a tall plate: in the grid its isometric makes the top row and the
        # right column as big as itself, though the sheet has room for it
        # beside the views
        import Part
        obj = self.doc.addObject("Part::Feature", "Leaf")
        obj.Shape = Part.makeBox(51, 18, 67)
        self.doc.recompute()
        page = core.create_page(self.doc, "A3", "Landscape")
        group = core.add_standard_views(page, [obj], isometric=True)
        self.doc.recompute()
        real = core._free_corner_plan
        try:
            core._free_corner_plan = lambda *a, **k: None
            grid = [s / 20.0 for s in range(20, 80) if not core.fits_at(page, group, [], s / 20.0)]
        finally:
            core._free_corner_plan = real
        s = grid[0]
        self.assertTrue(core.fits_at(page, group, [], s))
        core.set_page_scale(page, s)
        self.doc.recompute()
        boxes = [core.view_box(v) for v in core.part_views(page)]
        frame, title = core.drawing_area(page.Template.Template, *core.page_size(page))
        for i, b in enumerate(boxes):
            self.assertTrue(frame[0] - 0.01 <= b[0] and b[2] <= frame[2] + 0.01
                            and frame[1] - 0.01 <= b[1] and b[3] <= frame[3] + 0.01)
            self.assertFalse(title and b[0] < title[2] and title[0] < b[2]
                             and b[1] < title[3] and title[1] < b[3])
            for o in boxes[i + 1:]:
                self.assertFalse(b[0] < o[2] and o[0] < b[2] and b[1] < o[3] and o[1] < b[3])

    def test_fill_sheet_is_non_standard_and_nts(self):
        fitted = core.fit_page(self.page)
        scale = core.fill_page(self.page)
        self.assertGreaterEqual(scale, fitted - 1e-12)
        group, extras = core.page_content(self.page)
        self.assertTrue(core.fits_at(self.page, group, extras, scale))
        self.assertFalse(core.fits_at(self.page, group, extras, scale * 1.1))
        if self._title_scale() is not None:
            self.assertEqual(self._title_scale(), "NTS")

    def test_details_moved_clear_after_fill(self):
        core.fit_page(self.page)
        s = core.view_scale(self.front)
        cx, cy = core.view_center(self.front)
        det = core.add_detail(self.page, self.front, (cx, cy), 10.0, (60, 60))
        core.fill_page(self.page)
        box = core._detail_footprint(det, float(det.X), float(det.Y))
        frame, title = core.drawing_area(self.page.Template.Template, *core.page_size(self.page))
        self.assertTrue(frame[0] <= box[0] and box[2] <= frame[2] and
                        frame[1] <= box[1] and box[3] <= frame[3])
        for v in core.part_views(self.page):
            if v.isDerivedFrom("TechDraw::DrawViewDetail"):
                continue
            self.assertFalse(core._overlaps(box, core.view_box(v), 0.0), v.Label)
        if title:
            self.assertFalse(core._overlaps(box, title, 0.0))
        self.assertGreater(core.view_scale(det), core.view_scale(self.front))


class TestParseScale(unittest.TestCase):
    def test_forms(self):
        self.assertEqual(core.parse_scale("1:3"), (1 / 3.0, "1 : 3"))
        self.assertEqual(core.parse_scale(" 3 : 4 "), (0.75, "3 : 4"))
        self.assertEqual(core.parse_scale("1/2.5")[0], 0.4)
        self.assertEqual(core.parse_scale("0,8")[0], 0.8)
        self.assertEqual(core.parse_scale("150%")[0], 1.5)

    def test_bad(self):
        for t in ("", "abc", "1:0", "-2", "1:1e9"):
            with self.assertRaises(ValueError, msg=t):
                core.parse_scale(t)

    def test_steps(self):
        self.assertEqual(core.next_standard_scale(1.0, +1), 2.0)
        self.assertEqual(core.next_standard_scale(1 / 3.0, +1), 0.5)
        self.assertEqual(core.next_standard_scale(1 / 3.0, -1), 0.2)
        self.assertIsNone(core.next_standard_scale(50.0, +1))
        self.assertIsNone(core.next_standard_scale(0.001, -1))


def block_with_hole(doc):
    """100 x 60 x 40 block, off-centre vertical hole r=8 at (30, 20)."""
    import Part
    shp = Part.makeBox(100, 60, 40).cut(
        Part.makeCylinder(8, 60, App.Vector(30, 20, -10)))
    obj = doc.addObject("Part::Feature", "Block")
    obj.Shape = shp
    doc.recompute()
    return obj


class TestProjectedViews(DocTest):
    def setUp(self):
        super().setUp()
        self.page = core.create_page(self.doc, "A3", "Landscape")
        self.group = core.add_standard_views(self.page, [self.box], front=FRONT)
        self.doc.recompute()
        self.front = self.group.Anchor

    def test_directions_match_techdraw_for_all_eight(self):
        names = {v: k for k, v in core._TYPE_FOR_SIDE.items()}
        for t in names:
            if not any(v.Type == t for v in self.group.Views):
                self.group.addProjection(t)
        self.doc.recompute()
        for item in self.group.Views:
            if item.Type == "Front":
                continue
            d, x = core.projected_directions(self.front.Direction, self.front.XDirection,
                                             names[item.Type])
            self.assertTrue(App.Vector(item.Direction).normalize().isEqual(d, 1e-9), item.Type)
            self.assertTrue(App.Vector(item.XDirection).normalize().isEqual(x, 1e-9), item.Type)

    def test_placement_side_sectors(self):
        self.assertEqual(core.placement_side((0, 0), (10, 1)), (1, 0))
        self.assertEqual(core.placement_side((0, 0), (-1, -10)), (0, -1))
        self.assertEqual(core.placement_side((0, 0), (10, 9)), (1, 1))
        self.assertEqual(core.placement_side((0, 0), (-10, 8)), (-1, 1))

    def test_from_front_joins_group_first_angle(self):
        # First angle: a view placed LEFT of Front shows the right side.
        fx, fy = core.view_center(self.front)
        item = core.add_projected_view(self.page, self.front, (fx + 150, fy + 7))
        self.assertEqual(item.Type, "Left")      # placed right -> Left view
        self.assertIn(item.Name, [v.Name for v in self.group.Views])
        self.assertEqual(core.view_center(item), (fx + 150, fy))  # snapped level
        with self.assertRaises(ValueError):
            core.add_projected_view(self.page, self.front, (fx + 140, fy))

    def test_from_other_view_is_linked_and_follows(self):
        top = self.group.getItemByLabel("Top")
        tx, ty = core.view_center(top)
        view = core.add_projected_view(self.page, top, (tx + 120, ty - 3))
        self.doc.recompute()
        self.assertEqual(view.TypeId, "TechDraw::DrawViewPart")
        self.assertTrue(core.same(getattr(view, core.PARENT_PROP), top))
        self.assertEqual([c.Name for c in core.linked_children(top)], [view.Name])
        self.assertEqual(getattr(view, core.AXIS_PROP), "H")
        self.assertEqual(float(view.Y), ty)
        self.assertIn("Up-to-date", view.State)
        # drag the projected view off its line: it snaps back level
        view.Y = ty + 30
        self.assertTrue(core.enforce_alignment(view))
        self.assertEqual(float(view.Y), ty)
        # move the whole group: the linked view follows on its axis
        self.group.Y = float(self.group.Y) + 20
        self.assertTrue(core.enforce_alignment(self.group))
        self.assertAlmostEqual(float(view.Y), core.view_center(top)[1], places=6)

    def test_page_model_round_trip(self):
        top = self.group.getItemByLabel("Top")
        p = App.Vector(123.0, 45.0, 25.0)   # z is the depth for the top view
        px, py = core.model_to_page(top, p)
        back = core.page_to_model(top, px, py)
        self.assertAlmostEqual(back.x, p.x, places=6)
        self.assertAlmostEqual(back.y, p.y, places=6)


class TestInsertView(DocTest):
    def setUp(self):
        super().setUp()
        self.page = core.create_page(self.doc, "A3", "Landscape")

    def test_orientations_are_square_on(self):
        for name, d, x in core.ORIENTATIONS_3D:
            self.assertAlmostEqual(d.dot(x), 0.0, places=9, msg=name)
        d, x = core.orientation("Front")
        self.assertTrue(d.isEqual(core.STANDARD_DIRECTIONS["Front"][0], 1e-9))
        with self.assertRaises(ValueError):
            core.orientation("Sideways")

    def test_first_view_starts_a_group_and_sets_the_scale(self):
        d, x = core.orientation("Top")
        w, h, s = core.inserted_view_size(self.page, [self.box], d, x)
        view = core.insert_view(self.page, [self.box], d, x, (150, 150), name="Top", hidden=True)
        self.doc.recompute()
        group = core.parent_group(view)
        self.assertIsNotNone(group)
        self.assertTrue(core.same(group.Anchor, view))
        self.assertTrue(App.Vector(view.Direction).normalize().isEqual(d, 1e-9))
        self.assertAlmostEqual(float(self.page.Scale), s)
        self.assertEqual((float(group.X), float(group.Y)), (150.0, 150.0))
        self.assertEqual(group.Label, "Top view")
        self.assertTrue(core.has_hidden_lines([view]))
        # the sheet's scale is a standard one leaving room round the view
        self.assertIn(s, [core.scale_value(r) for r in core.STANDARD_SCALES])
        # views projected from it join its group
        fx, fy = core.view_center(view)
        item = core.add_projected_view(self.page, view, (fx, fy - 120))
        self.assertIn(item.Name, [v.Name for v in group.Views])

    def test_later_views_are_their_own(self):
        d, x = core.orientation("Front")
        core.insert_view(self.page, [self.box], d, x, (120, 180))
        page_scale = float(self.page.Scale)
        d2, x2 = core.orientation("Isometric")
        iso = core.insert_view(self.page, [self.box], d2, x2, (300, 180), name="Isometric")
        own = core.insert_view(self.page, [self.box], d, x, (300, 80), scale=2.0)
        self.doc.recompute()
        self.assertEqual(iso.TypeId, "TechDraw::DrawViewPart")
        self.assertEqual((iso.ScaleType, float(iso.Scale)), ("Page", page_scale))
        self.assertEqual(iso.Label, "Isometric view")
        self.assertEqual((own.ScaleType, float(own.Scale)), ("Custom", 2.0))
        self.assertEqual(float(self.page.Scale), page_scale)      # sheet scale unchanged
        group, extras = core.page_content(self.page)
        self.assertEqual(sorted(v.Name for v in extras), sorted([iso.Name, own.Name]))


class TestThreadLines(DocTest):
    def _tapped_block(self):
        """60 x 40 x 20 block: a blind M6 (drill 14 deep, thread 8) at x=15
        and a through M8 at x=45, both at y=20, from the top face."""
        import Part
        doc = self.doc
        body = doc.addObject("PartDesign::Body", "Body")
        box = doc.addObject("PartDesign::AdditiveBox", "Box")
        body.addObject(box)
        box.Length, box.Width, box.Height = 60, 40, 20
        doc.recompute()
        for name, x, depth, tdepth in (("M6", 15, 14, 8), ("M8", 45, None, None)):
            sk = doc.addObject("Sketcher::SketchObject", "Sk" + name)
            body.addObject(sk)
            sk.AttachmentSupport = [(box, "Face6")]
            sk.MapMode = "FlatFace"
            sk.addGeometry(Part.Circle(App.Vector(x, 20, 0), App.Vector(0, 0, 1), 3), False)
            doc.recompute()
            h = doc.addObject("PartDesign::Hole", "Hole" + name)
            body.addObject(h)
            h.Profile = sk
            h.Threaded = True
            h.ThreadType = "ISOMetricProfile"
            h.ThreadSize = [s for s in h.getEnumerationsOfProperty("ThreadSize")
                            if s.startswith(name + "x")][0]
            if depth is None:
                h.DepthType = "ThroughAll"
            else:
                h.DepthType = "Dimension"
                h.Depth = depth
                h.ThreadDepthType = "Dimension"
                h.ThreadDepth = tdepth
            doc.recompute()
        return body

    def _view(self, page, src, d, name="V"):
        v = self.doc.addObject("TechDraw::DrawViewPart", name)
        page.addView(v)
        v.Source = [src]
        v.Direction, v.XDirection = d, App.Vector(1, 0, 0)
        self.doc.recompute()
        return v

    def _line_numbers(self, view):
        import io
        import re
        import zipfile
        x = zipfile.ZipFile(io.BytesIO(bytes(view.dumpPropertyContent("CosmeticEdges")))) \
            .read("Persistence.xml").decode()
        return list(zip(re.findall(r'<Style value="(\d+)"', x), re.findall(r'<LineNumber value="(\d+)"', x)))

    def test_tapped_holes(self):
        from DrawingKitTools import standards, threads
        body = self._tapped_block()
        page = core.create_page(self.doc, "A3", "Landscape")
        top = self._view(page, body, App.Vector(0, 0, 1), "Top")
        # end-on: a thin three-quarter circle at the major diameter, open
        # in the upper right quarter
        self.assertEqual(sorted(threads.plan(top)),
                         [("arc", (-15.0, 0.0), 3.0, 90.0, 360.0, threads.SOLID),
                          ("arc", (15.0, 0.0), 4.0, 90.0, 360.0, threads.SOLID)])
        old = standards.setting()
        standards.set_setting("ASME")
        try:
            self.assertEqual(sorted(i[0] for i in threads.plan(top)), ["circle", "circle"])
            self.assertTrue(all(i[3] == threads.DASHED for i in threads.plan(top)))
        finally:
            standards.set_setting(old)
        # from the side the threads are hidden: nothing unless hidden lines show
        front = self._view(page, body, App.Vector(0, -1, 0), "Front")
        self.assertEqual(threads.plan(front), [])
        # a section through the holes: thin lines at the major diameter, a
        # thick one across where the blind thread stops (8 deep from z=20)
        sec = self.doc.addObject("TechDraw::DrawViewSection", "Sec")
        page.addView(sec)
        sec.BaseView, sec.Source = front, [body]
        sec.SectionNormal = sec.Direction = App.Vector(0, -1, 0)
        sec.XDirection = App.Vector(1, 0, 0)
        sec.SectionOrigin = App.Vector(30, 20, 10)
        self.doc.recompute()
        items = threads.plan(sec)
        thin = sorted((round(i[1][0], 3), round(i[1][1], 3), round(i[2][0], 3), round(i[2][1], 3))
                      for i in items if not i[4])
        self.assertEqual(thin, [(-18.0, 2.0, -18.0, 10.0), (-12.0, 2.0, -12.0, 10.0),
                                (11.0, -10.0, 11.0, 10.0), (19.0, -10.0, 19.0, 10.0)])
        thick = [i for i in items if i[4]]
        self.assertEqual(len(thick), 1)
        self.assertAlmostEqual(thick[0][1][1], 2.0, places=6)
        self.assertTrue(all(i[3] == threads.SOLID for i in items))
        # the cut behind the holes keeps them, hidden; in front, they are gone
        sec.HardHidden = True
        sec.SectionOrigin = App.Vector(30, 10, 10)
        self.doc.recompute()
        self.assertEqual(len(threads.plan(sec)), 5)
        self.assertTrue(all(i[3] == threads.DASHED for i in threads.plan(sec)))
        sec.SectionOrigin = App.Vector(30, 30, 10)
        self.doc.recompute()
        self.assertEqual(threads.plan(sec), [])
        # drawn once, in the style asked for (TechDraw would dash them all)
        self.assertEqual(threads.draw(top), 2)
        self.assertEqual(len(top.CosmeticEdges), 2)
        self.assertEqual(threads.draw(top), 2)
        self.assertEqual(len(top.CosmeticEdges), 2)
        self.assertEqual(self._line_numbers(top), [("1", "1"), ("1", "1")])
        st = threads._state(top)
        self.assertEqual(sorted(st["tags"]), sorted(ce.Tag for ce in top.CosmeticEdges))
        # the thread made deeper: drawn again where it now stops
        sec.SectionOrigin = App.Vector(30, 20, 10)
        sec.HardHidden = False
        self.doc.recompute()
        threads.draw(sec)
        self.doc.getObject("HoleM6").ThreadDepth = 10
        self.doc.recompute()
        threads.refresh_page(page)
        thick = [i for i in threads.plan(sec) if i[4]]
        self.assertAlmostEqual(thick[0][1][1], 0.0, places=6)
        self.assertEqual(len(sec.CosmeticEdges), 5)
        self.assertEqual(threads.clear(top), 2)
        self.assertEqual(len(top.CosmeticEdges), 0)

    def test_thread_on_a_shaft(self):
        from DrawingKitTools import threads
        shaft = self.doc.addObject("Part::Cylinder", "Shaft")
        shaft.Radius, shaft.Height = 5, 30
        self.doc.recompute()
        page = core.create_page(self.doc, "A3", "Landscape")
        side = self._view(page, shaft, App.Vector(0, -1, 0), "Side")
        end = self._view(page, shaft, App.Vector(0, 0, 1), "End")
        names = []
        for i in range(8):
            try:
                e = side.getEdgeByIndex(i)
            except Exception:
                break
            if "Line" in type(e.Curve).__name__:
                names.append("Edge%d" % i)
        self.assertTrue(names)
        it = threads.add_picked(page, side, names[0], "", length=12)
        self.assertEqual(it["name"], "M10x1.5")                    # ISO coarse pitch
        self.assertAlmostEqual(2 * it["r"], 10 - 1.22687 * 1.5, places=6)   # minor diameter
        items = threads.plan(side)
        thin = [i for i in items if not i[4]]
        self.assertEqual(sorted(round(i[1][0], 3) for i in thin), [-4.08, 4.08])
        ys = sorted({round(y, 3) for i in thin for y in (i[1][1], i[2][1])})
        self.assertEqual(len(ys), 2)
        self.assertAlmostEqual(ys[1] - ys[0], 12.0, places=6)
        self.assertEqual(len([i for i in items if i[4]]), 1)          # where it stops
        # end-on from the end it starts at: the three-quarter circle at the minor diameter
        self.assertEqual([(i[0], round(i[2], 3)) for i in threads.plan(end)], [("arc", 4.08)])
        threads.draw_page(page)
        self.assertEqual(len(side.CosmeticEdges), 3)
        # given again: replaced, not added
        threads.add_picked(page, side, names[0], "M10x1.25")
        self.assertEqual(len(threads.picked(page)), 1)
        self.assertTrue(threads.remove_picked(page, side, names[0]))
        self.assertEqual(threads.picked(page), [])
        threads.draw_page(page)
        self.assertEqual(len(side.CosmeticEdges), 0)

    def test_centre_marks_draw_as_chain_lines(self):
        from DrawingKitTools import threads
        body = self._tapped_block()
        page = core.create_page(self.doc, "A3", "Landscape")
        top = self._view(page, body, App.Vector(0, 0, 1), "Top")
        self.assertGreater(core.add_center_marks(top), 0)
        nums = self._line_numbers(top)
        self.assertTrue(nums and all(s == n == str(core.CENTER_LINE_STYLE) for s, n in nums))
        marks = list(getattr(top, core.MARKS_PROP))
        threads.draw(top)          # tags change: the marks' list follows
        have = {ce.Tag for ce in top.CosmeticEdges}
        self.assertTrue(set(getattr(top, core.MARKS_PROP)) <= have)
        self.assertEqual(len(getattr(top, core.MARKS_PROP)), len(marks))


class TestSimplifiedGear(DocTest):
    def _gear(self):
        from PartDesign import InvoluteGearFeature
        body = self.doc.addObject("PartDesign::Body", "GearBody")
        g = InvoluteGearFeature.makeInvoluteGear("GearProfile")
        body.addObject(g)
        g.NumberOfTeeth = 30
        g.Modules = 1.0
        self.doc.recompute()
        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile = g
        pad.Length = 8
        self.doc.recompute()
        return body

    def test_detects_gears_only(self):
        import Part
        from DrawingKitTools import gears
        info = gears.gear_info(self._gear())
        self.assertAlmostEqual(info["pitch_r"], 15.0, places=6)      # m z / 2 from the profile
        self.assertEqual(info["teeth"], 30)
        self.assertAlmostEqual(info["tip_r"], 16.0, places=2)
        self.assertIsNone(gears.gear_info(Part.makeBox(10, 10, 10)))
        self.assertIsNone(gears.gear_info(Part.makeCylinder(10, 5)))
        self.assertIsNone(gears.gear_info(self.box))

    def test_simplify_and_back(self):
        from DrawingKitTools import gears
        body = self._gear()
        page = core.create_page(self.doc, "A3", "Landscape")
        group = core.add_standard_views(page, [body])
        self.doc.recompute()
        views = gears.simplify(group.Anchor)
        self.doc.recompute()
        self.assertTrue(gears.is_simplified(group.Anchor))
        stand_in = group.Source[0]
        self.assertTrue(core.same(getattr(stand_in, gears.GEAR_OF), body))
        kinds = sorted(k for v in views for k, *_ in gears.pitch_geometry(v))
        self.assertIn("circle", kinds)          # end-on: pitch circle
        self.assertIn("line", kinds)            # from the side: pitch lines
        self.assertTrue(all(getattr(v, gears.LINES) for v in views))
        gears.simplify(group.Anchor, False)
        self.doc.recompute()
        self.assertTrue(core.same(group.Source[0], body))
        self.assertFalse(any(getattr(v, gears.LINES, []) for v in group.Views))


class TestDrawingProperties(DocTest):
    def setUp(self):
        super().setUp()
        from DrawingKitTools import props
        self.props = props
        self.groups = [props.PREFS, props.TD_DIMS, "User parameter:BaseApp/Preferences/Mod/TechDraw/Labels"]
        self.saved = [self._snap(g) for g in self.groups]

    @staticmethod
    def _snap(path):
        g = App.ParamGet(path)
        return {kind: {k: getattr(g, "Get" + kind)(k) for k in getattr(g, "Get%ss" % kind)()}
                for kind in ("Float", "Int", "Bool", "String")}

    def tearDown(self):
        # the preferences exactly as they were (other tests read them)
        for path, snap in zip(self.groups, self.saved):
            g = App.ParamGet(path)
            for kind, vals in snap.items():
                for k in getattr(g, "Get%ss" % kind)():
                    if k not in vals:
                        getattr(g, "Rem" + kind)(k)
                for k, v in vals.items():
                    getattr(g, "Set" + kind)(k, v)
        super().tearDown()

    def test_apply_to_a_sheet_and_keep_for_new_items(self):
        from DrawingKitTools import annot, lineweights
        page = core.create_page(self.doc, "A3", "Landscape")
        note = annot.add_note(page, (60, 60), ["NOTE"])
        s = dict(self.props.current(page), projection="Third angle", decimals=3, text_size=5.0,
                 thick=0.7, thin=0.35, dim_size=5.0, arrow_style=1, hidden_new=True)
        self.props.apply_page(page, s)
        self.assertEqual(page.ProjectionType, "Third angle")
        self.assertEqual(annot.text_style(note)[0], 5.0)
        self.assertEqual(lineweights.weights(), (0.7, 0.35))
        td = App.ParamGet(self.props.TD_DIMS)
        self.assertEqual((td.GetBool("UseGlobalDecimals", True), td.GetInt("AltDecimals", 0)), (False, 3))
        self.assertEqual(td.GetInt("ArrowStyle", 0), 1)
        self.assertEqual(annot.default_size(), 5.0)
        kept = self.props.stored(page)
        self.assertEqual((kept["decimals"], kept["projection"]), (3, "Third angle"))
        # a new view gets hidden lines
        d, x = core.orientation("Front")
        v = core.insert_view(page, [self.box], d, x, (150, 150))
        self.props.new_views([v])
        self.assertTrue(core.has_hidden_lines([v]))

    def test_file_round_trip(self):
        import tempfile
        s = dict(self.props.current(), decimals=1, font="osifont", bogus=1)
        path = os.path.join(tempfile.mkdtemp(), "p.json")
        self.props.save_file(s, path)
        back = self.props.load_file(path)
        self.assertEqual((back["decimals"], back["font"]), (1, "osifont"))
        self.assertNotIn("bogus", back)

    def _page_dim(self):
        page = core.create_page(self.doc, "A4", "Landscape")
        g = core.add_standard_views(page, [self.box], front=FRONT)
        self.doc.recompute()
        dim = self.doc.addObject("TechDraw::DrawViewDimension", "Dim")
        dim.Type = "DistanceX"
        dim.References2D = [(g.Anchor, "Edge0")]
        page.addView(dim)
        self.doc.recompute()
        return page, dim

    def test_zero_switches(self):
        from DrawingKitTools import dims
        page, dim = self._page_dim()
        dims.set_dimension(dim, decimals=2, tol="symmetric", upper=0.1)
        self.assertEqual((dim.FormatSpec, dim.FormatSpecOverTolerance), ("%.2f", "0.10"))
        # trailing zeros dropped: the value's format and the tolerance
        self.props.apply_page(page, dict(self.props.current(page), trailing_zeros="drop"))
        self.assertEqual((dim.FormatSpec, dim.FormatSpecOverTolerance), ("%.2w", "0.1"))
        self.assertEqual(App.ParamGet(self.props.TD_DIMS).GetString("formatSpec", ""), "%.2w")
        # no zero before the point either (a mm sheet): written out
        self.props.apply_page(page, dict(self.props.current(page), leading_zero="drop"))
        self.assertEqual(dim.FormatSpecOverTolerance, ".1")
        # both kept again
        self.props.apply_page(page, dict(self.props.current(page), leading_zero="keep",
                                         trailing_zeros="keep"))
        self.assertEqual((dim.FormatSpec, dim.FormatSpecOverTolerance), ("%.2f", "0.10"))
        self.assertEqual(App.ParamGet(self.props.TD_DIMS).GetString("formatSpec", ""), "%.2f")
        # typed over by hand: left alone
        dim.Arbitrary, dim.FormatSpec = True, "SEE NOTE"
        self.props.apply_page(page, dict(self.props.current(page), trailing_zeros="drop"))
        self.assertEqual(dim.FormatSpec, "SEE NOTE")

    def test_detail_label_style(self):
        from DrawingKitTools import standards
        self.assertEqual(standards.detail_caption("B", "2:1", "ASME", style="auto"),
                         "DETAIL B SCALE 2 : 1")
        self.assertEqual(standards.detail_caption("B", "2:1", "ISO", style="auto"), "B (2 : 1)")
        App.ParamGet(self.props.PREFS).SetString(self.props.DETAIL_PREF, "detail_paren")
        self.assertEqual(standards.detail_caption("B", "2:1", "ISO"), "DETAIL B (2 : 1)")
        self.assertEqual(standards.detail_caption("C", "5 : 1", "ASME", style="letter"), "C")

    def test_colours(self):
        from DrawingKitTools import annot
        page, dim = self._page_dim()
        note = annot.add_note(page, (60, 60), ["NOTE"])
        self.assertNotIn("#c00000", note.Symbol)
        self.props.apply_page(page, dict(self.props.current(page), dim_colour="#0000FF",
                                         note_colour="#c00000", centre_colour="#00a000"))
        self.assertIn("#c00000", note.Symbol)
        self.assertNotIn("#000000", note.Symbol)
        if dim.ViewObject is not None:
            self.assertEqual(tuple(round(c, 3) for c in dim.ViewObject.Color)[:3], (0.0, 0.0, 1.0))
        self.assertEqual(self.props.colour("centre_colour"), "#00a000")
        td = App.ParamGet(self.props.TD_DIM_COLOUR[0]).GetUnsigned(self.props.TD_DIM_COLOUR[1])
        self.assertEqual(td, 0x0000FF00)
        App.ParamGet(self.props.TD_DIM_COLOUR[0]).RemUnsigned(self.props.TD_DIM_COLOUR[1])
        # centre marks drawn in their colour
        view = [v for v in core.part_views(page)][0]
        core.add_center_marks(view)
        for tag in getattr(view, core.MARKS_PROP, []):
            self.assertEqual(tuple(round(c, 3) for c in view.getCosmeticEdge(tag).Format["color"])[:3],
                             (0.0, 0.627, 0.0))
        # a bad colour is black
        self.assertEqual(self.props._hex("red"), "#000000")

    def test_company_file_and_lock(self):
        import tempfile
        from DrawingKitTools import titleblock
        path = os.path.join(tempfile.mkdtemp(), "company.json")
        titleblock.write_file(path, {"legal_owner_1": "ACME"})
        old = titleblock.company_file
        titleblock.company_file = lambda: path
        try:
            self.assertEqual(self.props.company(), {})
            self.props.save_company(dict(self.props.current(), decimals=1, detail_label="letter"))
            # the title block defaults are kept beside them
            self.assertEqual(titleblock.read_file(path).get("legal_owner_1"), "ACME")
            self.assertEqual(self.props.company()["decimals"], 1)
            # a new sheet takes them, as from a template
            page = core.create_page(self.doc, "A3", "Landscape")
            self.assertEqual(self.props.stored(page)["detail_label"], "letter")
            self.assertEqual(self.props.detail_label(), "letter")
            self.assertFalse(self.props.is_locked(page))
            self.props.set_locked(page, True)
            # the next sheet of a locked drawing is locked too
            page2 = core.create_page(self.doc, "A3", "Landscape")
            self.assertTrue(self.props.is_locked(page2))
        finally:
            titleblock.company_file = old


class TestSectionProjection(DocTest):
    """A section is oriented like the projected view on its side: first angle
    as TechDraw does it, third angle (ASME) seen from the side it sits on."""

    def _plan_and_cut(self, proj):
        page = core.create_page(self.doc, "A3", "Landscape")
        page.ProjectionType = proj
        d, x = core.orientation("Top")
        top = core.insert_view(page, [self.box], d, x, (130, 200), scale=1.0)
        core.parent_group(top).ProjectionType = proj
        self.doc.recompute()
        cx, cy = core.view_center(top)
        sec = core.add_cut_section(page, top, [(cx - 80, cy), (cx + 80, cy)], (cx, cy - 90))
        self.doc.recompute()
        return sec

    def test_third_angle_section_under_a_plan_reads_like_the_front(self):
        sec = self._plan_and_cut("Third angle")
        d, x, up = core.view_axes(sec)
        self.assertTrue(d.isEqual(App.Vector(0, -1, 0), 1e-9), d)    # looking as the front view
        self.assertTrue(up.isEqual(App.Vector(0, 0, 1), 1e-9), up)   # top up, not upside down
        self.assertEqual(core.section_side(sec), "Down")

    def test_first_angle_unchanged(self):
        sec = self._plan_and_cut("First angle")
        d, x, up = core.view_axes(sec)
        self.assertTrue(d.isEqual(App.Vector(0, 1, 0), 1e-9), d)     # TechDraw's own rule
        self.assertEqual(core.section_side(sec), "Down")

    def test_weld_line_follows_the_standard(self):
        from DrawingKitTools import drafting, standards
        page = core.create_page(self.doc, "A3", "Landscape")
        old = standards.setting()
        try:
            for std, dashed in (("ASME", False), ("ISO", True)):
                standards.set_setting(std)
                w = drafting.add_weld(page, 100, 100, {"type": "fillet", "side": "arrow",
                                                       "size": "5", "length": ""})
                self.assertEqual(w.DrawingKitParams.count('"iso_line": %s' % str(dashed).lower()),
                                 1, std)
        finally:
            standards.set_setting(old)


class TestCenterMarks(DocTest):
    def setUp(self):
        super().setUp()
        self.block = block_with_hole(self.doc)
        self.page = core.create_page(self.doc, "A3", "Landscape")
        self.group = core.add_standard_views(self.page, [self.block], front=FRONT)
        self.doc.recompute()

    def test_hole_gets_cross_in_top_and_axis_in_front(self):
        top = self.group.getItemByLabel("Top")
        front = self.group.Anchor
        marks, lines = core.center_features(top)
        self.assertEqual(len(marks), 1)
        lx, ly, half = marks[0]
        self.assertAlmostEqual(lx, 30 - 50, places=6)   # hole x minus block middle
        self.assertAlmostEqual(ly, 20 - 30, places=6)
        self.assertGreater(half, 8)
        self.assertEqual(lines, [])
        fm, fl = core.center_features(front)
        self.assertEqual(fm, [])
        self.assertEqual(len(fl), 1)
        (x0, y0), (x1, y1) = fl[0]
        self.assertAlmostEqual(x0, x1, places=6)   # vertical axis line
        self.assertAlmostEqual(x0, 30 - 50, places=6)
        self.assertGreater(abs(y1 - y0), 40)        # through the whole block + overshoot

    def test_cosmetic_lines_added_and_replaced(self):
        top = self.group.getItemByLabel("Top")
        self.assertEqual(core.add_center_marks(top), 2)
        first = list(getattr(top, core.MARKS_PROP))
        self.assertEqual(core.add_center_marks(top), 2)    # rerun replaces, no duplicates
        second = list(getattr(top, core.MARKS_PROP))
        self.assertEqual(len(set(first) & set(second)), 0)
        for tag in second:
            self.assertIsNotNone(top.getCosmeticEdge(tag))
        right = self.group.getItemByLabel("Right")
        self.assertEqual(core.add_center_marks(right), 1)   # hole seen from the side

    def test_marks_replaced_after_reopening(self):
        # TechDraw gives cosmetic lines new tags when the file is opened again
        top = self.group.getItemByLabel("Top")
        core.add_center_marks(top)
        n = len(top.CosmeticEdges)
        setattr(top, core.MARKS_PROP, ["stale-1", "stale-2"])
        core.add_center_marks(top)
        self.assertEqual(len(top.CosmeticEdges), n)         # found by position
        # a drawing from before positions were kept: found by style and count
        setattr(top, core.MARKS_PROP, ["stale-1", "stale-2"])
        setattr(top, core.MARKS_GEOM_PROP, [])
        core.add_center_marks(top)
        self.assertEqual(len(top.CosmeticEdges), n)

    def test_marks_follow_scale_change(self):
        top = self.group.getItemByLabel("Top")
        front = self.group.Anchor
        core.add_center_marks(top)
        core.add_center_marks(front)

        def arm(view):
            # half the length of the cross's horizontal arm (unscaled)
            for ce in view.CosmeticEdges:
                if abs(ce.Start.y - ce.End.y) < 1e-6 and abs(ce.Start.x - ce.End.x) > 1e-6:
                    return abs(ce.End.x - ce.Start.x) / 2.0, ((ce.Start.x + ce.End.x) / 2.0,
                                                              ce.Start.y)
            return None

        self.assertEqual(core._marked_centres(top), [(-20.0, -10.0), (-20.0, -10.0)])
        before, centre = arm(top)
        s0 = core.view_scale(top)
        ce = front.CosmeticEdges[0]
        axis0 = abs(ce.End.y - ce.Start.y)
        self.assertEqual(core.rescale_center_marks([top, front]), [])   # nothing changed
        target = core.next_standard_scale(s0, -1)
        core.fit_page(self.page, exact=target)
        s1 = core.view_scale(top)
        self.assertAlmostEqual(s1, target)
        after, centre1 = arm(top)
        r = before - core.OVERSHOOT / s0               # hole radius
        self.assertAlmostEqual(after, r + core.OVERSHOOT / s1, places=3)
        self.assertAlmostEqual(centre1[0], centre[0], places=3)
        self.assertEqual(len(top.CosmeticEdges), 2)    # replaced, not added
        self.assertEqual(len(front.CosmeticEdges), 1)
        # the axis line in the front view sticks out by the new overshoot too
        ce = front.CosmeticEdges[0]
        self.assertAlmostEqual(abs(ce.End.y - ce.Start.y) - axis0,
                               2 * core.OVERSHOOT * (1 / s1 - 1 / s0), places=3)

    def test_fillets_get_no_marks(self):
        import Part
        box = Part.makeBox(50, 40, 20)
        edge = [e for e in box.Edges if abs(e.BoundBox.ZLength - 20) < 1e-6][0]
        filleted = box.makeFillet(5, [edge])
        obj = self.doc.addObject("Part::Feature", "Fillet")
        obj.Shape = filleted
        page = core.create_page(self.doc, "A4", "Landscape")
        g = core.add_standard_views(page, [obj], front=FRONT)
        self.doc.recompute()
        self.assertEqual(core.center_features(g.getItemByLabel("Top")), ([], []))

    def test_lobe_gets_no_mark_slot_end_does(self):
        import Part
        box = Part.makeBox(50, 40, 20)
        # a 240-degree scallop in the edge (a lobe), and a slot with round ends
        lobe = Part.makeCylinder(6, 20, App.Vector(3, 20, 0))
        slot = Part.makeBox(16, 8, 20, App.Vector(25, 16, 0)).fuse(
            [Part.makeCylinder(4, 20, App.Vector(25, 20, 0)),
             Part.makeCylinder(4, 20, App.Vector(41, 20, 0))]).removeSplitter()
        obj = self.doc.addObject("Part::Feature", "Lobed")
        obj.Shape = box.cut(lobe).cut(slot)
        page = core.create_page(self.doc, "A4", "Landscape")
        g = core.add_standard_views(page, [obj], front=FRONT)
        self.doc.recompute()
        marks, _lines = core.center_features(g.getItemByLabel("Top"))
        xs = sorted(round(m[0] + 25, 3) for m in marks)       # back to model x
        self.assertEqual(xs, [25.0, 41.0])                     # slot ends only


class TestCutSections(DocTest):
    def setUp(self):
        super().setUp()
        self.block = block_with_hole(self.doc)
        self.page = core.create_page(self.doc, "A3", "Landscape")
        self.group = core.add_standard_views(self.page, [self.block], front=FRONT)
        self.doc.recompute()
        self.top = self.group.getItemByLabel("Top")

    def test_snap_points(self):
        self.assertEqual(core.snap_cut_points([(0, 0), (1, 10), (9, 12), (10, 30)]),
                         [(0, 0), (0, 10), (9, 10), (9, 30)])

    def test_one_click_cut_through_the_hole(self):
        hx, hy = core.model_to_page(self.top, App.Vector(30, 20, 40))
        tx, ty = core.view_center(self.top)
        sec = core.add_cut_section(self.page, self.top, [(hx, hy + 3)], (tx + 120, ty + 9))
        self.doc.recompute()
        self.assertEqual(sec.SectionDirection, "Right")
        self.assertAlmostEqual(sec.SectionOrigin.x, 30, places=6)   # through the hole
        self.assertEqual((float(sec.X), float(sec.Y)), (tx + 120, ty))  # level with base
        self.assertIn("Up-to-date", sec.State)
        self.assertGreater(len(sec.getVisibleEdges()), 0)
        # TechDraw centres the drawn cutting line on the origin: it sits
        # level with the part's middle, not where the click was
        mid = core.source_shape(self.top.Source).BoundBox.Center
        n = App.Vector(sec.SectionNormal)
        o = App.Vector(sec.SectionOrigin)
        self.assertAlmostEqual(((o - mid) - n * (o - mid).dot(n)).Length, 0.0, places=6)

    def test_horizontal_cut_placed_below(self):
        tx, ty = core.view_center(self.top)
        sec = core.add_cut_section(self.page, self.top, [(tx - 30, ty), (tx + 30, ty + 2)],
                                   (tx + 5, ty - 90))
        self.assertEqual(sec.SectionDirection, "Down")
        self.assertEqual(float(sec.X), tx)

    def test_stepped_cut_makes_complex_section(self):
        hx, hy = core.model_to_page(self.top, App.Vector(30, 20, 40))
        tx, ty = core.view_center(self.top)
        # vertical through the hole, step right, vertical again near the end
        pts = [(hx, hy + 30), (hx, hy), (tx + 30, hy), (tx + 30, hy - 30)]
        sec = core.add_cut_section(self.page, self.top, pts, (tx + 150, ty))
        self.doc.recompute()
        self.assertEqual(sec.TypeId, "TechDraw::DrawComplexSection")
        self.assertEqual(sec.ProjectionStrategy, "Offset")
        wire = sec.CuttingToolWireObject.Shape
        self.assertEqual(wire.ShapeType, "Wire")
        self.assertIn("Up-to-date", sec.State)
        self.assertGreater(len(sec.getVisibleEdges()), 0)
        # ends stop just past the part (60 mm deep block, 5 mm paper margin)
        ys = [v.Point.y for v in wire.Vertexes]
        s = core.view_scale(self.top)
        self.assertAlmostEqual(max(ys), 60 + 5.0 / s, places=6)
        self.assertAlmostEqual(min(ys), 0 - 5.0 / s, places=6)

    def test_u_shaped_cut_is_refused_with_a_reason(self):
        tx, ty = core.view_center(self.top)
        pts = [(tx - 20, ty + 20), (tx - 20, ty), (tx + 20, ty), (tx + 20, ty + 20)]
        with self.assertRaises(ValueError) as cm:
            core.add_cut_section(self.page, self.top, pts, (tx + 150, ty))
        self.assertIn("across the part", str(cm.exception))


def coupon(doc):
    """Disc r25 x 6 thick: centre bore r8 THRU, 3 x r3.2 THRU on a 17 mm
    pitch circle, one blind hole r2 x 4 deep at (-17, 0)."""
    import math
    import Part
    shp = Part.makeCylinder(25, 6).cut(Part.makeCylinder(8, 20, App.Vector(0, 0, -5)))
    for k in range(3):
        a = math.radians(90 + 120 * k)
        shp = shp.cut(Part.makeCylinder(3.2, 20, App.Vector(17 * math.cos(a), 17 * math.sin(a), -5)))
    shp = shp.cut(Part.makeCylinder(2, 4.01, App.Vector(0, -20, 2)))  # blind from the top
    obj = doc.addObject("Part::Feature", "Coupon")
    obj.Shape = shp
    doc.recompute()
    return obj


class TestHoles(DocTest):
    def setUp(self):
        super().setUp()
        from DrawingKitTools import holes
        self.holes = holes
        self.part = coupon(self.doc)
        self.page = core.create_page(self.doc, "A3", "Landscape")
        self.group = core.add_standard_views(self.page, [self.part], front=FRONT)
        self.doc.recompute()
        self.top = self.group.getItemByLabel("Top")

    def test_finds_through_and_blind_holes(self):
        hs = self.holes.find_holes(self.part.Shape)
        self.assertEqual(len(hs), 5)
        bolt = [h for h in hs if abs(h.radius - 3.2) < 1e-6]
        self.assertEqual(len(bolt), 3)
        self.assertTrue(all(h.through for h in bolt))
        blind = [h for h in hs if abs(h.radius - 2) < 1e-6][0]
        self.assertFalse(blind.through)
        self.assertAlmostEqual(blind.depth, 4.0, places=2)

    def test_callout_texts(self):
        groups = self.holes.group_holes(self.holes.find_holes(self.part.Shape))
        texts = sorted(self.holes.callout_text(g) for g in groups)
        self.assertIn("3X ⌀%.2w THRU", texts)
        self.assertIn("⌀%.2w THRU", texts)
        self.assertTrue(any(t.startswith("⌀%.2w ↧ 4") for t in texts), texts)

    def test_drill_point_into_a_smaller_hole_is_no_countersink(self):
        import Part
        # a Ø3 through hole; from the top a Ø4.2 tap drill 14 deep whose
        # 118° point runs into it
        blk = Part.makeBox(20, 20, 20)
        r, depth = 2.1, 14.0
        cone_h = (r - 1.5) / math.tan(math.radians(59))
        tool = Part.makeCylinder(1.5, 30, App.Vector(10, 10, -5))
        tool = tool.fuse(Part.makeCylinder(r, depth, App.Vector(10, 10, 20 - depth)))
        tool = tool.fuse(Part.makeCone(1.5, r, cone_h, App.Vector(10, 10, 20 - depth - cone_h)))
        hs = self.holes.find_holes(blk.cut(tool))
        texts = sorted(self.holes.callout_text([h]) for h in hs)
        self.assertFalse(any("⌵" in t for t in texts), texts)
        self.assertIn("⌀%.2w THRU", texts)
        self.assertTrue(any(t.startswith("⌀%.2w ↧ 14") for t in texts), texts)

    def test_recess_with_a_port_is_no_spotface(self):
        import Part
        # a Ø8 recess 1 deep with a Ø1 port through its centre
        blk = Part.makeBox(20, 20, 10)
        tool = Part.makeCylinder(4, 2, App.Vector(10, 10, 9)).fuse(
            Part.makeCylinder(0.5, 20, App.Vector(10, 10, -5)))
        hs = self.holes.find_holes(blk.cut(tool))
        texts = sorted(self.holes.callout_text([h]) for h in hs)
        self.assertEqual(texts, ["⌀%.2w THRU", "⌀%.2w ↧ 1"])
        # a real spotface (2.4 x the hole) is still one
        tool = Part.makeCylinder(8, 2, App.Vector(10, 10, 9)).fuse(
            Part.makeCylinder(3.3, 20, App.Vector(10, 10, -5)))
        hs = self.holes.find_holes(blk.cut(tool))
        self.assertEqual(len(hs), 1)
        self.assertTrue(hs[0].spotface)

    def test_callouts_on_top_view(self):
        dims = self.holes.add_callouts(self.page, self.top)
        self.doc.recompute()
        self.assertEqual(len(dims), 3)          # bolt holes, bore, blind hole
        texts = [d.FormatSpec for d in dims]
        self.assertIn("3X ⌀%.2w THRU", texts)
        for d in dims:
            self.assertEqual(d.Type, "Diameter")
            self.assertIn("Up-to-date", d.State)
        bolt = [d for d in dims if d.FormatSpec.startswith("3X")][0]
        self.assertAlmostEqual(bolt.getRawValue(), 6.4, places=6)

    def test_callout_labels_stay_on_the_drawing_area(self):
        dims = self.holes.add_callouts(self.page, self.top)
        cx, cy = core.view_center(self.top)
        regions = core.page_regions(self.page)
        spots = []
        for d in dims:
            x, y = cx + float(d.X), cy + float(d.Y)
            self.assertTrue(any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in regions),
                            d.FormatSpec)
            spots.append((x, y))
        # no two labels on top of each other
        for i in range(len(spots)):
            for j in range(i + 1, len(spots)):
                self.assertGreater(abs(spots[i][0] - spots[j][0]) + abs(spots[i][1] - spots[j][1]), 10)

    def test_selected_edge_expands_to_its_group(self):
        h = [h for h in self.holes.holes_seen_end_on(self.top) if abs(h.radius - 3.2) < 1e-6][0]
        edge = self.holes.circle_edge_name(self.top, h)
        self.assertIsNotNone(edge)
        self.assertEqual(len(self.holes.holes_for_edges(self.top, [edge])), 3)

    def test_bolt_circle_detection(self):
        import math
        bc = self.holes.bolt_circles
        tri = [(10 * math.cos(math.radians(90 + 120 * k)), 10 * math.sin(math.radians(90 + 120 * k)))
               for k in range(3)]
        found = bc(tri)
        self.assertEqual(len(found), 1)
        self.assertAlmostEqual(found[0][1], 10, places=6)
        self.assertEqual(bc([(-20, -10), (20, -10), (20, 10), (-20, 10)]), [])   # rectangle
        self.assertEqual(bc([(-10, -10), (10, -10), (10, 10), (-10, 10)]), [])   # square grid
        self.assertEqual(len(bc([(10, 0), (0, 10), (-10, 0), (0, -10)])), 1)     # on axes

    def test_centre_marks_draw_pitch_circle(self):
        marks, _ = core.center_features(self.top, with_radius=True)
        segs, circles = core.plan_center_marks(marks, 1.0)
        self.assertEqual(len(circles), 1)
        self.assertAlmostEqual(circles[0][2], 17, places=3)
        # 3 radial lines + centre cross (2) + blind hole cross (2)
        self.assertEqual(len(segs), 3 + 2 + 2)
        self.assertGreater(core.add_center_marks(self.top), len(segs))  # lines + circle


class TestGdt(DocTest):
    def setUp(self):
        super().setUp()
        from DrawingKitTools import gdt
        self.gdt = gdt
        self.page = core.create_page(self.doc, "A3", "Landscape")

    def test_every_characteristic_draws(self):
        import xml.etree.ElementTree as ET
        for key, _ in self.gdt.CHARACTERISTICS:
            svg, w, h = self.gdt.frame_svg(key, "0.05", key == "position", "MMC", ["A", "B"])
            ET.fromstring(svg)
            self.assertEqual(h, 7.0)
            self.assertAlmostEqual(w, 7 + (4 * 2.2 + 3 + (3.4 if key == "position" else 0) + 4.2) + 14)

    def test_frame_and_datum_symbols(self):
        f = self.gdt.add_frame(self.page, 200, 150, "position", "0.05", True, "", ["A", "B"])
        a = self.gdt.add_datum(self.page, 100, 100)
        b = self.gdt.add_datum(self.page, 120, 100)
        self.doc.recompute()
        self.assertIn("Up-to-date", f.State)
        self.assertEqual((a.Label, b.Label), ("Datum A", "Datum B"))
        self.assertEqual(self.gdt.next_datum_letter(self.doc), "C")
        self.assertIn("0.05", list(f.EditableTexts))
        # no view near (100, 100): flag stands up, triangle base on the point
        self.assertAlmostEqual(float(a.Y) - a_half_height(a), 100.0, places=6)

    def test_datum_points_away_from_the_view(self):
        g = self.gdt
        box = (100, 100, 200, 150)
        self.assertEqual(g.datum_side(box, 150, 100.5), "down")   # bottom edge
        self.assertEqual(g.datum_side(box, 150, 149.5), "up")
        self.assertEqual(g.datum_side(box, 100.5, 120), "left")
        self.assertEqual(g.datum_side(box, 199.5, 120), "right")
        for side in ("up", "down", "left", "right"):
            svg, w, h, (dx, dy) = g.datum_svg("A", side)
            # the triangle base is on the symbol's outer edge on the feature side
            if side == "up":
                self.assertAlmostEqual(dy, -h / 2.0)
            if side == "down":
                self.assertAlmostEqual(dy, h / 2.0)
            if side == "left":
                self.assertAlmostEqual(dx, w / 2.0)
            if side == "right":
                self.assertAlmostEqual(dx, -w / 2.0)


def spin_event_loop(seconds):
    """Give TechDraw's worker threads time to finish (headless FreeCAD has
    no running Qt event loop, so just wait)."""
    import time
    time.sleep(seconds)


def a_half_height(sym):
    import re
    m = re.search(r'height="([\d.]+)mm"', sym.Symbol)
    return float(m.group(1)) / 2.0


class TestDetail(DocTest):
    def test_scale_choice(self):
        self.assertEqual(core.detail_scale(1.0, 5), 5.0)     # 10 mm circle -> 5:1 (50 mm)
        self.assertEqual(core.detail_scale(1.0, 50), 2.0)    # big area: at least 2x
        self.assertEqual(core.detail_scale(0.5, 10), 2.0)    # 20 mm circle -> 2:1 (40 mm)

    def test_detail_of_a_hole(self):
        part = coupon(self.doc)
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [part], front=FRONT)
        self.doc.recompute()
        top = g.getItemByLabel("Top")
        hx, hy = core.model_to_page(top, App.Vector(0, 17, 6))   # top bolt hole
        r = 6 * core.view_scale(top)
        det = core.add_detail(page, top, (hx, hy), r, (300, 200))
        self.doc.recompute()
        spin_event_loop(3.0)   # detail cut runs in a thread, finished via Qt signals
        self.assertEqual(det.Reference, "A")
        self.assertAlmostEqual(det.Radius, 6, places=6)
        self.assertAlmostEqual(det.AnchorPoint.y, 17, places=6)
        self.assertIn("Up-to-date", det.State)
        circles = [e for e in det.getVisibleEdges() if "Circle" in e.Curve.TypeId]
        hole = [c for c in circles if abs(c.Curve.Radius - 3.2 * det.Scale) < 1e-3]
        self.assertEqual(len(hole), 1)
        self.assertLess(hole[0].Curve.Center.Length, 1e-3)    # hole in the middle
        # the next section/detail letter skips A
        self.assertEqual(core.next_free_letter(core.used_letters(self.doc)), "B")
        # model points map onto the detail round its anchor (the hole is its centre)
        lx, ly = core.model_to_local(det, App.Vector(0, 17, 6))
        self.assertAlmostEqual(lx, 0.0, places=2)
        self.assertAlmostEqual(ly, 0.0, places=2)
        px, py = core.model_to_page(det, App.Vector(0, 17, 6))
        self.assertAlmostEqual(px, float(det.X), places=2)
        self.assertAlmostEqual(py, float(det.Y), places=2)
        back = core.page_to_model(det, float(det.X) + 2.0 * det.Scale, float(det.Y))
        self.assertAlmostEqual(back.x, 2.0, places=2)
        self.assertAlmostEqual(back.y, 17.0, places=2)

    def test_detail_callouts_and_clipped_centre_marks(self):
        from DrawingKitTools import holes
        part = coupon(self.doc)
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [part], front=FRONT)
        self.doc.recompute()
        top = g.getItemByLabel("Top")
        hx, hy = core.model_to_page(top, App.Vector(0, 17, 6))
        det = core.add_detail(page, top, (hx, hy), 6 * core.view_scale(top), (300, 200))
        self.doc.recompute()
        spin_event_loop(3.0)
        made = holes.add_callouts(page, det)
        self.assertEqual(len(made), 1)
        self.assertTrue(made[0].FormatSpec.startswith("3X"), made[0].FormatSpec)
        n = core.add_center_marks(det)
        self.assertGreater(n, 0)
        R = float(det.Radius)
        for tag in det.DrawingKitCenterMarks:
            ce = det.getCosmeticEdge(tag)
            for p in (ce.Start, ce.End):
                self.assertLessEqual(math.hypot(p.x, p.y), R + 1e-6)

    def test_clip_to_circle(self):
        self.assertIsNone(core.clip_to_circle(((5, 5), (6, 6)), 1.0))
        (a, b) = core.clip_to_circle(((-5, 0), (5, 0)), 2.0)
        self.assertAlmostEqual(a[0], -2.0)
        self.assertAlmostEqual(b[0], 2.0)
        self.assertEqual(core.clip_to_circle(((-0.5, 0), (0.5, 0)), 2.0), ((-0.5, 0.0), (0.5, 0.0)))

    def test_detail_follows_fit_to_page(self):
        part = coupon(self.doc)
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [part], front=FRONT)
        self.doc.recompute()
        top = g.getItemByLabel("Top")
        hx, hy = core.model_to_page(top, App.Vector(0, 17, 6))
        det = core.add_detail(page, top, (hx, hy), 6 * core.view_scale(top), (300, 200))
        self.doc.recompute()
        ratio = core.view_scale(det) / core.view_scale(top)
        # the page put down a step: Fit to page brings it back up, detail too
        core.set_page_scale(page, core.next_standard_scale(core.view_scale(top), -1))
        before = core.view_scale(top)
        self.assertAlmostEqual(core.view_scale(det) / before, ratio, places=6)
        s = core.fit_to_page(page)
        self.assertGreater(s, before)
        self.assertIn(round(core.view_scale(det), 6),
                      {round(ratio * s, 6), round(core.nearest_standard_scale(ratio * s), 6)})
        # nothing to do: a second fit leaves it alone
        d0 = core.view_scale(det)
        core.fit_to_page(page)
        self.assertAlmostEqual(core.view_scale(det), d0)


class TestBestFront(DocTest):
    def test_flat_flange_shows_its_round_face(self):
        import Part
        flange = self.doc.addObject("Part::Feature", "Flange")
        flange.Shape = Part.makeCylinder(40, 10)
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [flange])
        self.doc.recompute()
        self.assertTrue(App.Vector(g.Anchor.Direction).normalize().isEqual(App.Vector(0, 0, 1), 1e-9))
        import Part as P
        front = P.makeCompound(g.Anchor.getVisibleEdges()).BoundBox
        self.assertAlmostEqual(front.XLength, front.YLength, places=3)   # a circle
        # the side view stands upright next to it (thin and tall)
        right = g.getItemByLabel("Right")
        rb = P.makeCompound(right.getVisibleEdges()).BoundBox
        self.assertLess(rb.XLength, rb.YLength)
        self.assertAlmostEqual(float(right.Y), 0.0)            # level with the front view

    def test_plate_front_is_its_big_face_longest_side_across(self):
        d, x = core.best_front(self.box.Shape)                   # 400 x 300 x 50
        w, h = core.projected_extent(self.box.Shape, d, x)
        self.assertEqual((round(w), round(h)), (400, 300))

    def test_tall_part_is_turned_upright(self):
        import Part
        post = Part.makeBox(20, 30, 200)       # tallest along Z
        d, x = core.best_front(post)
        w, h = core.projected_extent(post, d, x)
        self.assertGreaterEqual(w, h)          # longest side across the page
        self.assertEqual(round(w), 200)

    def test_group_directions_match_techdraw_for_any_front(self):
        import Part
        flange = self.doc.addObject("Part::Feature", "Flange")
        flange.Shape = Part.makeCylinder(40, 10)
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [flange], isometric=True)
        self.doc.recompute()
        d, x = g.Anchor.Direction, g.Anchor.XDirection
        for v in g.Views:
            if v.Type == "Front":
                continue
            ed, ex = core.projected_directions(d, x, core._GRID[v.Type])
            self.assertTrue(App.Vector(v.Direction).normalize().isEqual(ed, 1e-9), v.Type)
            self.assertTrue(App.Vector(v.XDirection).normalize().isEqual(ex, 1e-9), v.Type)


def flange(doc, bolt_r=2.0, n=6):
    """Disc r40 x 10 with a boss r20 up to z=25, bore r6, n holes on r30."""
    import math
    import Part
    shp = Part.makeCylinder(40, 10).fuse(Part.makeCylinder(20, 25)).cut(
        Part.makeCylinder(6, 40, App.Vector(0, 0, -5)))
    for k in range(n):
        a = math.radians(360.0 / n * k)
        shp = shp.cut(Part.makeCylinder(bolt_r, 40, App.Vector(30 * math.cos(a), 30 * math.sin(a), -5)))
    obj = doc.addObject("Part::Feature", "Flange")
    obj.Shape = shp.removeSplitter()
    doc.recompute()
    return obj


class TestAnnotations(DocTest):
    def setUp(self):
        super().setUp()
        from DrawingKitTools import annot
        self.annot = annot
        self.part = flange(self.doc)
        self.page = core.create_page(self.doc, "A3", "Landscape")
        self.group = core.add_standard_views(self.page, [self.part])
        self.doc.recompute()
        self.front = self.group.Anchor
        self.right = self.group.getItemByLabel("Right")

    def test_datum_sticks_to_the_view(self):
        import xml.etree.ElementTree as ET
        x0, y0, x1, y1 = core.view_box(self.right)
        d = self.annot.add_datum(self.page, (x0 + x1) / 2, y0)
        ET.fromstring(d.Symbol)
        self.assertEqual(d.DrawingKitAnchorKind, "view")
        self.assertEqual(list(d.EditableTexts), ["A"])
        before = (float(d.X), float(d.Y))
        self.group.X = float(self.group.X) + 12
        self.annot.refresh(self.annot.attached_to(self.group))
        self.assertAlmostEqual(float(d.X) - before[0], 12.0, places=6)
        self.assertAlmostEqual(float(d.Y) - before[1], 0.0, places=6)

    def test_dragging_moves_the_box_not_the_anchor(self):
        x0, y0, x1, y1 = core.view_box(self.right)
        d = self.annot.add_datum(self.page, (x0 + x1) / 2, y0)
        anchor_before = self.annot.anchor_page(d)[0]
        d.X = float(d.X) + 15
        self.assertTrue(self.annot.dragged(d))
        self.assertAlmostEqual(d.DrawingKitOffset.x, 15.0, places=6)
        self.assertEqual(self.annot.anchor_page(d)[0], anchor_before)

    def test_frame_with_count_and_datum_modifiers(self):
        fr = self.annot.add_frame(
            self.page, (300, 230),
            {"char": "position", "tol": "0.05", "dia": True, "mod": "MMC",
             "datums": ["A", "B", ""], "datum_mods": ["", "MMC", ""], "count": "6X"},
            anchor=core.model_to_page(self.front, App.Vector(30, 0, 10)))
        self.assertEqual(list(fr.EditableTexts), ["0.05", "A", "B", "6X"])
        self.assertEqual(fr.DrawingKitAnchorKind, "view")
        self.assertIn("<circle", fr.Symbol)   # the Ⓜ circles

    def test_datum_on_a_diameter_dimension(self):
        from DrawingKitTools import holes
        h = [x for x in holes.holes_seen_end_on(self.front) if abs(x.radius - 6) < 1e-6][0]
        dim = self.doc.addObject("TechDraw::DrawViewDimension", "Dim")
        dim.Type = "Diameter"
        dim.MeasureType = "Projected"
        dim.References2D = [(self.front, holes.circle_edge_name(self.front, h))]
        self.page.addView(dim)
        dim.X, dim.Y = 40, 30
        self.doc.recompute()
        (a0, a1, u) = self.annot.dimension_ends(dim)
        s = core.view_scale(self.front)
        self.assertAlmostEqual(math_dist(a0, a1), 12 * s, places=6)   # Ø12 bore
        d = self.annot.add_datum(self.page, 0, 0, "B", dimension=dim)
        self.assertEqual(d.DrawingKitAnchorKind, "dim")
        self.assertEqual(self.annot.next_datum_letter(self.doc), "A")

    def _two_rows(self, composite):
        row1 = {"char": "position", "tol": "0.25", "dia": True, "mod": "MMC",
                "datums": ["A", "B", "C"], "datum_mods": ["", "", ""]}
        row2 = {"char": "position" if composite else "perpendicularity", "tol": "0.05",
                "dia": True, "mod": "MMC", "datums": ["A", "", ""], "datum_mods": ["", "", ""]}
        return {"char": "position", "rows": [row1, row2], "composite": composite, "count": "6X"}

    def test_composite_frame_shares_one_symbol(self):
        import re
        fr = self.annot.add_frame(self.page, (300, 230), self._two_rows(True))
        texts = list(fr.EditableTexts)
        self.assertEqual(texts, ["0.25", "A", "B", "C", "0.05", "A", "6X"])
        # one characteristic symbol drawn (a single position circle+cross group)
        self.assertEqual(fr.Symbol.count("transform=\"translate"), 1)
        h = float(re.search(r'height="([\d.]+)mm"', fr.Symbol).group(1))
        self.assertGreater(h, 2 * 7.0)        # two rows tall

    def test_rows_choose_composite_each(self):
        # Onshape-style: row 2 Composite (shares row 1's symbol), row 3 its own
        rows = self._two_rows(True)["rows"]
        rows[1]["composite"] = True
        rows.append({"char": "perpendicularity", "tol": "0.01", "dia": False, "mod": "",
                     "datums": ["A", "", ""], "datum_mods": ["", "", ""], "composite": False,
                     "prefix": "2X", "suffix": "MAX"})
        fr = self.annot.add_frame(self.page, (300, 230), {"char": "position", "rows": rows,
                                                          "lower": "BOUNDARY"})
        self.assertEqual(fr.Symbol.count("transform=\"translate"), 2)   # position, perpendicularity
        texts = list(fr.EditableTexts)
        for t in ("2X", "MAX", "BOUNDARY", "0.01"):
            self.assertIn(t, texts)
        from DrawingKitTools import editing
        start, segs = editing.frame_start(fr)
        self.assertEqual([s.get("composite") for s in segs[1:]], [True, False])
        self.assertEqual((segs[2]["prefix"], segs[2]["suffix"], start["lower"]), ("2X", "MAX", "BOUNDARY"))

    def test_stacked_frame_has_a_symbol_per_row(self):
        fr = self.annot.add_frame(self.page, (300, 230), self._two_rows(False))
        self.assertEqual(fr.Symbol.count("transform=\"translate"), 2)

    def test_datum_target(self):
        x0, y0, x1, y1 = core.view_box(self.right)
        t = self.annot.add_target(self.page, (x0 + x1) / 2, y1, "A1", "⌀3")
        self.assertEqual(sorted(t.EditableTexts), ["A1", "⌀3"])

    def test_double_click_edits_a_frame_as_it_reads(self):
        from DrawingKitTools import editing
        fr = self.annot.add_frame(
            self.page, (300, 230),
            {"char": "position", "tol": "0.05", "dia": True, "mod": "MMC",
             "datums": ["A", "B", ""], "datum_mods": ["", "", ""], "count": "6X", "tsize": 5.0})
        self.assertTrue(editing.can_edit(fr))
        # typed into with FreeCAD's editor: the box starts from what it reads
        fr.EditableTexts = ["0.08", "A", "C", "4X"]
        start, segs = editing.frame_start(fr)
        self.assertEqual((start["tol"], start["datums"], start["count"]), ("0.08", ["A", "C", ""], "4X"))
        self.assertEqual(len(segs), 1)
        c = dict(start, tol="0.2", datums=["A", "B", "C"], count="")
        c.pop("tsize")
        editing.set_params(fr, c, drop=editing.FRAME_KEYS, label="GD&T position 0.2")
        self.assertEqual(list(fr.EditableTexts), ["0.2", "A", "B", "C"])
        self.assertEqual(fr.Label, "GD&T position 0.2")
        self.assertEqual(self.annot._params(fr)["tsize"], 5.0)    # its text size kept

    def test_double_click_frame_two_rows_to_one(self):
        from DrawingKitTools import editing
        fr = self.annot.add_frame(self.page, (300, 230), self._two_rows(True))
        start, segs = editing.frame_start(fr)
        self.assertEqual([s["tol"] for s in segs], ["0.25", "0.05"])
        one = {"char": "flatness", "tol": "0.1", "dia": False, "mod": "",
               "datums": ["", "", ""], "datum_mods": ["", "", ""], "count": ""}
        editing.set_params(fr, one, drop=editing.FRAME_KEYS)
        self.assertEqual(list(fr.EditableTexts), ["0.1"])
        self.assertNotIn("rows", self.annot._params(fr))

    def test_double_click_edits_datum_and_target(self):
        from DrawingKitTools import editing
        x0, y0, x1, y1 = core.view_box(self.right)
        d = self.annot.add_datum(self.page, (x0 + x1) / 2, y0)
        editing.set_params(d, {"letter": "D"}, label="Datum D")
        self.assertEqual(list(d.EditableTexts), ["D"])
        t = self.annot.add_target(self.page, (x0 + x1) / 2, y1, "A1", "")
        editing.set_params(t, {"label": "B2", "size": "⌀4"})
        self.assertEqual(sorted(t.EditableTexts), ["B2", "⌀4"])

    def test_what_double_click_edits(self):
        from DrawingKitTools import editing, hatching
        x0, y0, x1, y1 = core.view_box(self.right)
        n = self.annot.add_note(self.page, (60, 60), ["NOTE"])
        d = self.annot.add_datum(self.page, (x0 + x1) / 2, y0)
        self.assertTrue(editing.can_edit(n))
        self.assertTrue(editing.can_edit(d))
        self.assertFalse(editing.can_edit(self.front))          # views: TechDraw's own
        lead = self.annot.leader_of(d)
        if lead is not None:                                     # a leader edits its symbol
            self.assertIs(editing.owner(lead), d)

    def test_hole_callout_count_for_frames(self):
        from DrawingKitTools import holes
        hs = holes.holes_seen_end_on(self.front)
        groups = holes.group_holes(hs)
        self.assertIn(6, [len(g) for g in groups])

    @staticmethod
    def _svg_size(sym):
        import re
        w = float(re.search(r'width="([\d.]+)mm"', sym.Symbol).group(1))
        h = float(re.search(r'height="([\d.]+)mm"', sym.Symbol).group(1))
        return w, h

    def test_zone_modifiers_widen_the_frame(self):
        import xml.etree.ElementTree as ET
        base = {"char": "position", "tol": "0.1", "dia": True, "mod": "MMC",
                "datums": ["A", "B", ""], "tsize": 3.5}
        plain = self.annot.add_frame(self.page, (300, 230), base)
        full = self.annot.add_frame(self.page, (300, 200), dict(
            base, zones=["CZ", "P", "F", "T"], proj="15"))
        ET.fromstring(full.Symbol)
        self.assertGreater(self._svg_size(full)[0], self._svg_size(plain)[0] + 4 * 4.2)
        for t in (">CZ<", ">15<"):
            self.assertIn(t, full.Symbol)
        # Ⓜ Ⓟ Ⓕ Ⓣ: four circles more than the plain frame's Ⓜ
        self.assertEqual(full.Symbol.count("<circle") - plain.Symbol.count("<circle"), 3)
        prof = self.annot.add_frame(self.page, (300, 170), {
            "char": "profile_surface", "tol": "0.2", "zones": ["U"], "uval": "0.05",
            "datums": ["A", "", ""], "tsize": 3.5})
        self.assertEqual(prof.Symbol.count("<circle"), 1)   # Ⓤ
        self.assertIn(">0.05<", prof.Symbol)

    def test_circled_letters_are_centred(self):
        sk = self.annot.Sketch()
        for letter in "MLPFTUES":
            sk.items, sk.extents = [], []
            self.annot.circled(sk, (10.0, 20.0), 1.8, letter)
            lines = [it for it in sk.items if it[0] == "line"]
            self.assertTrue(lines, letter)
            xs = [p[0] for it in lines for p in it[1:3]]
            ys = [p[1] for it in lines for p in it[1:3]]
            self.assertAlmostEqual((min(xs) + max(xs)) / 2, 10.0, delta=0.15, msg=letter)
            self.assertAlmostEqual((min(ys) + max(ys)) / 2, 20.0, delta=0.15, msg=letter)

    def test_all_around_and_between(self):
        x0, y0, x1, y1 = core.view_box(self.front)
        p = {"char": "profile_surface", "tol": "0.1", "datums": ["A", "", ""],
             "all_around": True, "between": ["J", "K"], "tsize": 3.5}
        fr = self.annot.add_frame(self.page, (x1 + 30, y1 + 10), p, anchor=(x1, (y0 + y1) / 2))
        # the all-around circle sits at the leader's bend: drawn with the leader
        lead = self.annot.leader_of(fr)
        self.assertIsNotNone(lead)
        self.assertIn("<circle", lead.Symbol)
        texts = list(fr.EditableTexts)
        self.assertIn("J", texts)
        self.assertIn("K", texts)

    def test_datum_hangs_from_a_frame(self):
        p = {"char": "flatness", "tol": "0.05", "datums": ["", "", ""], "tsize": 3.5}
        fr = self.annot.add_frame(self.page, (200, 150), p)
        d = self.annot.add_datum(self.page, 0, 0, "A", frame=fr)
        self.assertEqual(getattr(d, self.annot.ANCHOR_KIND), "frame")
        fb, db = self.annot.body_box(fr), self.annot.body_box(d)
        self.assertLess(db[3], fb[1])                              # under the frame
        self.assertAlmostEqual((db[0] + db[2]) / 2, (fb[0] + fb[2]) / 2, places=6)
        (ax, ay), sdir = self.annot.anchor_page(d)
        self.assertAlmostEqual(ay, fb[1], places=6)                # triangle on its edge
        self.assertEqual(sdir, (0, -1))
        # the frame grows (bigger text) or moves: the datum follows
        self.annot.set_text_style(fr, 5.0)
        fb2, db2 = self.annot.body_box(fr), self.annot.body_box(d)
        self.assertNotEqual(fb, fb2)
        self.assertLess(db2[3], fb2[1])
        self.assertAlmostEqual(self.annot.anchor_page(d)[0][1], fb2[1], places=6)

    def test_datum_clicked_on_a_frame_edge_hangs_from_it(self):
        p = {"char": "position", "tol": "0.1", "datums": ["A", "", ""], "tsize": 3.5}
        fr = self.annot.add_frame(self.page, (60, 250), p)
        fb = self.annot.body_box(fr)
        x = fb[0] + 4.0
        d = self.annot.add_datum(self.page, x, fb[1] + 0.3, "D", box=(x, fb[1] - 9))
        self.assertEqual(getattr(d, self.annot.ANCHOR_KIND), "frame")
        self.assertAlmostEqual(self.annot.anchor_page(d)[0][0], x, places=6)   # where clicked

    def test_loose_datum_on_a_frame_is_adopted(self):
        p = {"char": "position", "tol": "0.1", "datums": ["A", "", ""], "tsize": 3.5}
        fr = self.annot.add_frame(self.page, (60, 250), p)
        fb = self.annot.body_box(fr)
        x = fb[0] + 5.0
        # as made before datums could hang from frames: loose on the page
        d = self.annot._new(self.page, "datum", "Datum D", {"letter": "D", "dir": [0, -1]},
                            "free", None, (x, fb[1] + 0.35), (0, -8.5))
        b0 = self.annot.body_box(d)
        self.assertEqual(self.annot.adopt_datums(self.doc), [d])
        self.assertEqual(getattr(d, self.annot.ANCHOR_KIND), "frame")
        b1 = self.annot.body_box(d)
        self.assertAlmostEqual(b0[0], b1[0], places=3)             # kept its place
        self.assertAlmostEqual(b0[1], b1[1], delta=0.4)
        off = getattr(fr, self.annot.OFFSET)
        setattr(fr, self.annot.OFFSET, App.Vector(off.x + 10, off.y + 5, 0))
        self.annot.render(fr)
        b2 = self.annot.body_box(d)
        self.assertAlmostEqual(b2[0] - b1[0], 10, places=3)        # moves with the frame
        self.assertAlmostEqual(b2[1] - b1[1], 5, places=3)
        # a datum elsewhere stays loose
        e = self.annot._new(self.page, "datum", "Datum E", {"letter": "E", "dir": [0, -1]},
                            "free", None, (fb[0] + 5, fb[1] - 30), (0, -8.5))
        self.assertEqual(self.annot.adopt_datums(self.doc), [])
        self.assertEqual(getattr(e, self.annot.ANCHOR_KIND), "free")

    def test_symbol_svg_margin_is_tight(self):
        p = {"char": "flatness", "tol": "0.05", "datums": ["", "", ""], "tsize": 3.5}
        fr = self.annot.add_frame(self.page, (200, 150), p)
        self.assertIn(self.annot.SVG_MARK, fr.Symbol)
        w = float(re.search(r'width="([\d.]+)mm"', fr.Symbol).group(1))
        fb = self.annot.body_box(fr)
        self.assertAlmostEqual(w, fb[2] - fb[0] + 1.0, delta=0.05)   # 0.5 mm each side

    def test_leader_drawn_apart_from_the_frame(self):
        from DrawingKitTools import clearance
        x0, y0, x1, y1 = core.view_box(self.front)
        p = {"char": "flatness", "tol": "0.05", "datums": ["", "", ""], "tsize": 3.5}
        fr = self.annot.add_frame(self.page, (x1 + 40, y1 + 30), p, anchor=(x1, (y0 + y1) / 2))
        lead = self.annot.leader_of(fr)
        self.assertIsNotNone(lead)
        self.assertTrue(lead.LockPosition)
        self.assertEqual(lead.Label, "%s (leader)" % fr.Label)
        # the frame's own box is just the frame: it no longer reaches the view
        box = clearance.symbol_box(fr)
        self.assertGreater(box[0], x1)
        self.assertGreater(box[1], (y0 + y1) / 2)
        # the leader goes from the frame to the feature
        lb = clearance.symbol_box(lead)
        self.assertLess(lb[0], x1 + 1.5)
        # moved close to the view, no leader is needed: the leader goes
        n = len(self.doc.Objects)
        self.annot.set_text_style(fr, 3.5)
        self.assertEqual(len(self.doc.Objects), n)            # redrawn, not doubled
        # a free frame has no leader
        free = self.annot.add_frame(self.page, (60, 60), p)
        self.assertIsNone(self.annot.leader_of(free))
        # a symbol drawn before leaders were split off gets one when tidied
        fr.removeProperty(self.annot.LEADER)
        self.annot._remove(lead)
        self.annot.tidy_leaders(self.doc)
        self.assertIsNotNone(self.annot.leader_of(fr))

    def test_frame_under_a_dimension_moves_with_it(self):
        from DrawingKitTools import holes
        h = [x for x in holes.holes_seen_end_on(self.front) if abs(x.radius - 6) < 1e-6][0]
        dim = self.doc.addObject("TechDraw::DrawViewDimension", "Dim")
        dim.Type = "Diameter"
        dim.MeasureType = "Projected"
        dim.References2D = [(self.front, holes.circle_edge_name(self.front, h))]
        self.page.addView(dim)
        dim.X, dim.Y = 40, 30
        self.doc.recompute()
        fr = self.annot.add_frame(self.page, None, {"char": "position", "tol": "0.1", "dia": True,
                                                   "datums": ["A", "", ""]}, dimension=dim)
        self.assertEqual(fr.DrawingKitAnchorKind, "dimlabel")
        self.assertNotIn("fill:#000000\" d", fr.Symbol)
        cx, cy = core.view_center(self.front)
        self.assertLess(float(fr.Y), cy + 30)       # below the value
        bx = float(fr.X)
        dim.X = 55
        self.annot.refresh([fr])
        self.assertAlmostEqual(float(fr.X) - bx, 15.0, places=6)

    def test_plain_note_with_several_lines(self):
        import xml.etree.ElementTree as ET
        n = self.annot.add_note(self.page, (60, 60), ["ALL FILLETS R1", "BREAK SHARP EDGES"])
        ET.fromstring(n.Symbol)
        self.assertEqual(list(n.EditableTexts), ["ALL FILLETS R1", "BREAK SHARP EDGES"])
        self.assertEqual(n.DrawingKitAnchorKind, "free")
        self.assertNotIn("<path", n.Symbol)              # no leader
        self.assertAlmostEqual(float(n.X), 60.0, delta=6)
        self.assertTrue(self.annot.is_note(n))

    def test_note_with_leader_follows_the_view(self):
        x0, y0, x1, y1 = core.view_box(self.right)
        n = self.annot.add_note(self.page, (x1 + 30, y1 + 10), ["CHAMFER 1X45°"],
                                anchor=((x0 + x1) / 2, y1))
        self.assertEqual(n.DrawingKitAnchorKind, "view")
        self.assertIn("fill:#000000", n.Symbol)        # the arrow head
        before = float(n.X)
        self.group.X = float(self.group.X) + 10
        self.annot.refresh(self.annot.attached_to(self.group))
        self.assertAlmostEqual(float(n.X) - before, 10.0, places=6)

    def test_edit_note_text(self):
        n = self.annot.add_note(self.page, (60, 60), ["ONE"])
        self.annot.set_note_text(n, "FIRST LINE\nSECOND LINE\nTHIRD")
        self.assertEqual(list(n.EditableTexts), ["FIRST LINE", "SECOND LINE", "THIRD"])
        self.assertEqual(self.annot.note_text(n), "FIRST LINE\nSECOND LINE\nTHIRD")

    def test_note_size_and_font(self):
        n = self.annot.add_note(self.page, (60, 60), ["NOTE"], size=7, font="DejaVu Sans")
        self.assertEqual(self.annot.text_style(n), (7.0, "DejaVu Sans"))
        self.assertIn("font-size:7px", n.Symbol)
        self.assertIn("DejaVu Sans", n.Symbol)

    def test_frame_grows_with_its_text(self):
        fr = self.annot.add_frame(self.page, (300, 230),
                                  {"char": "flatness", "tol": "0.05", "datums": ["", "", ""]})
        self.annot.set_text_style(fr, size=3.5)
        w1, h1 = self._svg_size(fr)
        self.assertTrue(self.annot.set_text_style(fr, size=7.0, font="Arial"))
        w2, h2 = self._svg_size(fr)
        self.assertAlmostEqual((w2 - 1) / (w1 - 1), 2.0, delta=0.05)   # 0.5 mm margins
        self.assertAlmostEqual((h2 - 1) / (h1 - 1), 2.0, delta=0.05)
        self.assertIn("Arial", fr.Symbol)
        self.assertEqual(list(fr.EditableTexts), ["0.05"])

    def test_datum_and_target_scale(self):
        x0, y0, x1, y1 = core.view_box(self.right)
        d = self.annot.add_datum(self.page, (x0 + x1) / 2, y0)
        self.annot.set_text_style(d, size=5.0)
        self.assertIn("font-size:5px", d.Symbol)
        self.assertEqual(list(d.EditableTexts), ["A"])
        t = self.annot.add_target(self.page, (x0 + x1) / 2, y1, "A1", "⌀3")
        self.annot.set_text_style(t, size=2.5)
        self.assertEqual(sorted(t.EditableTexts), ["A1", "⌀3"])

    def test_defaults_for_new_symbols(self):
        g = App.ParamGet(self.annot.PREFS)
        old = (g.GetFloat("TextSize", 0.0), g.GetString("Font", ""))
        try:
            self.annot.set_defaults(6.0, "DejaVu Sans")
            n = self.annot.add_note(self.page, (60, 60), ["X"])
            self.assertEqual(self.annot.text_style(n), (6.0, "DejaVu Sans"))
        finally:
            g.RemFloat("TextSize")
            g.RemString("Font")
            if old[0]:
                g.SetFloat("TextSize", old[0])
            if old[1]:
                g.SetString("Font", old[1])

    def test_techdraw_annotation_style(self):
        a = self.doc.addObject("TechDraw::DrawViewAnnotation", "Anno")
        self.page.addView(a)
        a.Text = ["HELLO"]
        self.assertTrue(self.annot.set_text_style(a, 6.0, "DejaVu Sans"))
        self.assertEqual(self.annot.text_style(a), (6.0, "DejaVu Sans"))


def math_dist(a, b):
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


class TestDimensionRefs(DocTest):
    """Dimensions FreeCAD left on the wrong edges after reopening go back."""

    def setUp(self):
        super().setUp()
        from DrawingKitTools import dimrefs
        dimrefs.forget_document(self.doc.Name)  # as the observer does on closing
        self.page = core.create_page(self.doc, "A3", "Landscape")
        self.g = core.add_standard_views(self.page, [self.box], front=FRONT)
        self.doc.recompute()
        self.v = self.g.Anchor
        flat = []
        i = 0
        while i < 200:
            try:
                e = self.v.getEdgeByIndex(i)
            except Exception:
                break
            if len(e.Vertexes) == 2 and abs(e.Vertexes[0].Point.y - e.Vertexes[1].Point.y) < 1e-6:
                flat.append((e.Vertexes[0].Point.y, i))
            i += 1
        self.low, self.high = "Edge%d" % min(flat)[1], "Edge%d" % max(flat)[1]
        self.n_edges = i
        self.dim = self.doc.addObject("TechDraw::DrawViewDimension", "Dimension")
        self.dim.Type = "DistanceY"
        self.dim.References2D = [(self.v, [self.low, self.high])]
        self.page.addView(self.dim)
        self.doc.recompute()
        self.value = self.dim.getRawValue()

    def renumbered(self, subs):
        """As after reopening: the references now name other edges, the
        saved copies still describe the right ones."""
        saved = list(self.dim.SavedGeometry)
        self.dim.References2D = [(self.v, subs)]
        self.dim.SavedGeometry = saved

    def test_value_and_saved_copies(self):
        self.assertAlmostEqual(self.value, 50.0, places=6)
        self.assertEqual(len(self.dim.SavedGeometry), 2)

    def test_matching_references_are_left_alone(self):
        from DrawingKitTools import dimrefs
        self.assertIsNone(dimrefs.check(self.dim))
        self.assertEqual(dimrefs.repair(self.doc), [])

    def test_moved_reference_goes_back(self):
        from DrawingKitTools import dimrefs
        self.renumbered([self.low, self.low])
        self.assertEqual(dimrefs.repair(self.doc), [self.dim.Label])
        self.assertEqual(list(self.dim.References2D[0][1]), [self.low, self.high])
        self.assertAlmostEqual(self.dim.getRawValue(), self.value, places=6)

    def test_reference_past_the_last_edge_goes_back(self):
        from DrawingKitTools import dimrefs
        self.renumbered([self.low, "Edge%d" % (self.n_edges + 5)])
        self.assertEqual(dimrefs.repair(self.doc), [self.dim.Label])
        self.assertEqual(list(self.dim.References2D[0][1]), [self.low, self.high])

    def test_split_edge_is_found_along_its_line(self):
        from DrawingKitTools import dimrefs
        e = self.v.getEdgeByIndex(int(self.high[4:]))
        want = dimrefs.describe(e)
        (ax, ay), (bx, by) = want[1]
        half = ("L", [(ax, ay), ((ax + bx) / 2, ay)], abs(bx - ax) / 2)
        self.assertGreater(dimrefs._overlap(want, half), 1.0)
        # the whole edge is found from a description of half of it
        self.assertEqual(dimrefs.find(self.v, half), self.high)

    def test_saved_copy_is_flipped(self):
        from DrawingKitTools import dimrefs
        saved = dimrefs.describe(self.dim.SavedGeometry[1], flip=True)
        self.assertTrue(dimrefs.same(saved, dimrefs.describe(self.v.getEdgeByIndex(int(self.high[4:])))))

    def test_nothing_matching_leaves_it_alone(self):
        from DrawingKitTools import dimrefs
        import Part
        far = Part.makeLine(App.Vector(1e4, 1e4, 0), App.Vector(1e4 + 1, 1e4, 0))
        saved = list(self.dim.SavedGeometry)
        self.dim.References2D = [(self.v, [self.low, self.low])]
        self.dim.SavedGeometry = [saved[0], far]
        self.assertIsNone(dimrefs.check(self.dim))

    def sabotage(self, subs):
        from DrawingKitTools import dimrefs
        dimrefs.BUSY[0] = True                  # as TechDraw would leave it
        try:
            self.dim.References2D = [(self.v, subs)]
        finally:
            dimrefs.BUSY[0] = False

    def test_edge_of_a_resized_feature_is_followed(self):
        from DrawingKitTools import dimrefs
        dimrefs.remember(self.dim)
        self.box.Height = 60                    # both edges move 5 mm apart
        self.doc.recompute()
        self.sabotage([self.low, self.low])
        self.assertEqual(dimrefs.repair(self.doc), [self.dim.Label])
        self.assertAlmostEqual(self.dim.getRawValue(), 60.0, places=6)

    def test_view_shift_is_measured(self):
        from DrawingKitTools import dimrefs
        a = dimrefs.anchor(self.v)
        self.box.Length = 500                   # view centred 50 mm further right
        self.doc.recompute()
        b = dimrefs.anchor(self.v)
        self.assertAlmostEqual(b[0] - a[0], -50.0, places=3)
        self.assertAlmostEqual(b[1] - a[1], 0.0, places=3)

    def test_shifted_edge_found_exactly(self):
        from DrawingKitTools import dimrefs
        want = ("L", [(0.0, 0.0), (10.0, 0.0)], 10.0)
        self.assertEqual(dimrefs._shifted(want, 2.0, 1.0), ("L", [(2.0, 1.0), (12.0, 1.0)], 10.0))
        dimrefs.remember(self.dim)
        self.box.Length = 500
        self.doc.recompute()
        self.sabotage([self.high, self.high])
        dimrefs.repair(self.doc)
        self.assertAlmostEqual(self.dim.getRawValue(), 50.0, places=6)

    def test_user_repointing_is_kept(self):
        from DrawingKitTools import dimrefs
        dimrefs.remember(self.dim)
        self.dim.References2D = [(self.v, [self.low, self.low])]   # the user's choice
        dimrefs.forget(self.dim)                # what the document observer does
        self.dim.SavedGeometry = []             # TechDraw would note the new edges
        self.assertIsNone(dimrefs.check(self.dim))

    def test_detail_keeps_looking_at_the_same_spot(self):
        from DrawingKitTools import dimrefs
        cx, cy = core.view_center(self.v)
        s = core.view_scale(self.v)
        det = core.add_detail(self.page, self.v, (cx - 150 * s, cy), 10.0, (60, 60))
        self.doc.recompute()
        self.assertFalse(dimrefs.update_views(self.doc))     # first look: nothing to do
        x0 = det.AnchorPoint.x                  # model x = 50 from the box's left end
        self.box.Length = 500                   # the box grows to the right
        self.doc.recompute()
        self.assertTrue(dimrefs.update_views(self.doc))
        self.assertAlmostEqual(det.AnchorPoint.x, x0 - 50.0, places=3)
        self.assertFalse(dimrefs.update_views(self.doc))     # and stays

    def test_centre_marks_redrawn_when_the_part_changes(self):
        from DrawingKitTools import dimrefs
        import Part
        part = self.doc.addObject("Part::Feature", "Plate")
        part.Shape = Part.makeBox(100, 60, 10).cut(
            Part.makeCylinder(5, 10, App.Vector(30, 30, 0)))
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [part], front=FRONT)
        self.doc.recompute()
        top = [v for v in g.Views if "Top" in v.Type][0]
        self.assertGreater(core.add_center_marks(top), 0)
        dimrefs.update_views(self.doc)
        before = list(getattr(top, core.MARKS_PROP))
        part.Shape = Part.makeBox(140, 60, 10).cut(
            Part.makeCylinder(5, 10, App.Vector(30, 30, 0)))
        self.doc.recompute()
        self.assertTrue(dimrefs.update_views(self.doc))
        self.assertNotEqual(list(getattr(top, core.MARKS_PROP)), before)

    def test_cut_keeps_its_distance_from_the_end_face(self):
        from DrawingKitTools import cutfollow
        cutfollow.forget_document(self.doc.Name)
        sec = core.add_section(self.page, self.v, direction="Right",
                               origin=App.Vector(350, 150, 25))
        self.doc.recompute()
        self.assertEqual(cutfollow.update(self.doc), [])     # first look
        self.assertEqual(cutfollow.anchor_of(sec)["kind"], "face")
        self.box.Length = 500                   # the end face moves 100 mm
        self.doc.recompute()
        self.assertEqual(len(cutfollow.update(self.doc)), 1)
        self.assertAlmostEqual(sec.SectionOrigin.x, 450.0, places=6)
        self.assertEqual(cutfollow.update(self.doc), [])     # and stays

    def test_cut_through_a_hole_follows_the_hole(self):
        from DrawingKitTools import cutfollow
        import Part
        cutfollow.forget_document(self.doc.Name)

        def plate(length, hole_x):
            return Part.makeBox(length, 60, 10).cut(
                Part.makeCylinder(4, 10, App.Vector(hole_x, 30, 0)))
        part = self.doc.addObject("Part::Feature", "Plate")
        part.Shape = plate(100, 30)
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [part], front=FRONT)
        self.doc.recompute()
        sec = core.add_section(page, g.Anchor, direction="Right", origin=App.Vector(30, 30, 5))
        self.doc.recompute()
        cutfollow.update(self.doc)
        self.assertEqual(cutfollow.anchor_of(sec)["kind"], "axis")
        part.Shape = plate(140, 45)             # hole moved; ends moved further
        self.doc.recompute()
        cutfollow.update(self.doc)
        self.assertAlmostEqual(sec.SectionOrigin.x, 45.0, places=6)

    def test_cut_through_a_slot_stays_in_its_middle(self):
        from DrawingKitTools import cutfollow
        import Part
        cutfollow.forget_document(self.doc.Name)

        def plate(length, a, b):
            slot = Part.makeBox(b - a, 8, 10, App.Vector(a, 26, 0)).fuse(
                [Part.makeCylinder(4, 10, App.Vector(a, 30, 0)),
                 Part.makeCylinder(4, 10, App.Vector(b, 30, 0))])
            return Part.makeBox(length, 60, 10).cut(slot)
        part = self.doc.addObject("Part::Feature", "Plate")
        part.Shape = plate(100, 40, 60)
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [part], front=FRONT)
        self.doc.recompute()
        sec = core.add_section(page, g.Anchor, direction="Right", origin=App.Vector(50, 30, 5))
        self.doc.recompute()
        cutfollow.update(self.doc)
        self.assertEqual(cutfollow.anchor_of(sec)["kind"], "mid")
        part.Shape = plate(140, 70, 96)         # slot moved and longer
        self.doc.recompute()
        cutfollow.update(self.doc)
        self.assertAlmostEqual(sec.SectionOrigin.x, 83.0, places=6)

    def test_cut_driven_by_an_expression_is_left_alone(self):
        from DrawingKitTools import cutfollow
        cutfollow.forget_document(self.doc.Name)
        sec = core.add_section(self.page, self.v, direction="Right",
                               origin=App.Vector(350, 150, 25))
        sec.setExpression(".SectionOrigin.x", "Box.Length - 60 mm")
        self.doc.recompute()
        cutfollow.update(self.doc)
        self.box.Length = 500
        self.doc.recompute()
        self.assertEqual(cutfollow.update(self.doc), [])
        self.assertAlmostEqual(sec.SectionOrigin.x, 440.0, places=6)

    def test_line_far_off_its_stretch_is_not_taken(self):
        from DrawingKitTools import dimrefs
        want = ("L", [(-1000.0, 9000.0), (-990.0, 9000.0)], 10.0)
        self.assertIsNone(dimrefs.moved_to(self.v, want))

    def _vertices(self, view):
        from DrawingKitTools import dimrefs
        return [(i, (s.Point.x, s.Point.y)) for i, s in dimrefs._all(view, "Vertex")]

    def test_corner_point_follows_a_resized_feature(self):
        from DrawingKitTools import dimrefs
        pts = self._vertices(self.v)
        xmin = min(p[0] for _, p in pts)
        left = sorted((p[1], i) for i, p in pts if abs(p[0] - xmin) < 1e-6)
        lo, hi = "Vertex%d" % left[0][1], "Vertex%d" % left[-1][1]
        self.dim.References2D = [(self.v, [lo, hi])]
        self.doc.recompute()
        self.assertAlmostEqual(self.dim.getRawValue(), 50.0, places=6)
        dimrefs.remember(self.dim)
        self.assertGreater(len(dimrefs._KNOWN[dimrefs._key(self.dim)]["want"][1][2]), 1)
        self.box.Height = 60                    # the top corner moves up
        self.doc.recompute()
        self.sabotage([lo, lo])
        self.assertEqual(dimrefs.repair(self.doc), [self.dim.Label])
        self.assertAlmostEqual(self.dim.getRawValue(), 60.0, places=6)

    def test_hole_centre_point_follows_the_hole(self):
        from DrawingKitTools import dimrefs
        import Part

        def plate(length, hole_x):
            return Part.makeBox(length, 60, 10).cut(
                Part.makeCylinder(4, 10, App.Vector(hole_x, 30, 0)))
        part = self.doc.addObject("Part::Feature", "Plate")
        part.Shape = plate(100, 30)
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [part], front=FRONT)
        self.doc.recompute()
        top = [v for v in g.Views if "Top" in v.Type][0]
        circle = [d for _, s in dimrefs._all(top, "Edge")
                  for d in [dimrefs.describe(s)] if d[0] == "C"][0]
        centre = dimrefs.find(top, ("V", circle[2]))
        self.assertIsNotNone(centre)
        pts = self._vertices(top)
        corner = "Vertex%d" % min((p[0], p[1], i) for i, p in pts)[2]
        dim = self.doc.addObject("TechDraw::DrawViewDimension", "Dimension")
        dim.Type = "DistanceX"
        dim.References2D = [(top, [corner, centre])]
        page.addView(dim)
        self.doc.recompute()
        self.assertAlmostEqual(dim.getRawValue(), 30.0, places=6)
        dimrefs.remember(dim)
        part.Shape = plate(140, 45)             # hole moved; the part grew too
        self.doc.recompute()
        dimrefs.BUSY[0] = True
        try:
            dim.References2D = [(top, [corner, corner])]   # as if renumbered
        finally:
            dimrefs.BUSY[0] = False
        self.assertIn(dim.Label, dimrefs.repair(self.doc))
        self.assertAlmostEqual(dim.getRawValue(), 45.0, places=6)

    def test_moved_hole_found_by_its_size(self):
        from DrawingKitTools import dimrefs
        import Part
        part = self.doc.addObject("Part::Feature", "Plate")
        part.Shape = Part.makeBox(100, 60, 10).cut(
            Part.makeCylinder(4, 10, App.Vector(40, 30, 0)))
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [part], front=FRONT)
        self.doc.recompute()
        top = [v for v in g.Views if "Top" in v.Type][0]
        circle = [d for _, s in dimrefs._all(top, "Edge")
                  for d in [dimrefs.describe(s)] if d[0] == "C"][0]
        (cx, cy) = circle[2]
        near = ("C", circle[1], (cx + 3.0, cy), circle[3])   # 3 mm off: taken
        far = ("C", circle[1], (cx + 300.0, cy), circle[3])  # far off: not
        self.assertIsNotNone(dimrefs.moved_to(top, near))
        self.assertIsNone(dimrefs.moved_to(top, far))


class TestAuxiliaryView(DocTest):
    def test_looks_square_on_at_the_slanted_face(self):
        import Part
        blk = Part.makeBox(60, 40, 30)
        cutter = Part.makeBox(40, 60, 40)
        cutter.rotate(App.Vector(0, 0, 0), App.Vector(0, 1, 0), 45)
        cutter.translate(App.Vector(40, -10, 30))
        obj = self.doc.addObject("Part::Feature", "Wedge")
        obj.Shape = blk.cut(cutter)
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [obj], front=FRONT)
        self.doc.recompute()
        front = g.Anchor
        slanted = None
        i = 0
        while i < 100:
            try:
                e = front.getEdgeByIndex(i)
            except Exception:
                break
            if len(e.Vertexes) == 2:
                p0, p1 = e.Vertexes[0].Point, e.Vertexes[1].Point
                if abs(abs(p1.x - p0.x) - abs(p1.y - p0.y)) < 1e-6 and abs(p1.x - p0.x) > 1:
                    slanted = "Edge%d" % i
            i += 1
        self.assertIsNotNone(slanted)
        cx, cy = core.view_center(front)
        aux = core.add_auxiliary_view(page, front, slanted, (cx + 80, cy + 80))
        self.doc.recompute()
        # the chamfer face's outward normal is (1, 0, 1)/sqrt2: we look straight at it
        n = App.Vector(1, 0, 1).normalize()
        self.assertTrue(App.Vector(aux.Direction).normalize().isEqual(n, 1e-6))
        self.assertLessEqual(abs(float(aux.Rotation)), 90.0)
        self.assertIn("Up-to-date", aux.State)
        aux.X = float(aux.X) + 10           # dragged off its line...
        self.assertTrue(core.follow_parent(aux))   # ...comes back onto it
        ang = math_angle(aux, front)
        self.assertAlmostEqual(ang, 45.0, places=3)


def math_angle(view, parent):
    import math
    (x, y), (px, py) = core.view_center(view), core.view_center(parent)
    return math.degrees(math.atan2(y - py, x - px))


class TestAlignedSection(DocTest):
    def test_makes_an_aligned_complex_section(self):
        import math
        part = flange(self.doc)
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [part])
        self.doc.recompute()
        f = g.Anchor
        P = lambda x, y: core.model_to_page(f, App.Vector(x, y, 10))
        a60 = math.radians(60)
        pts = [P(30 * math.cos(a60), 30 * math.sin(a60)), P(0, 0), P(0.5, -30)]
        fx, fy = core.view_center(f)
        sec = core.add_aligned_section(page, f, pts, (fx + 120, fy))
        self.assertEqual(sec.TypeId, "TechDraw::DrawComplexSection")
        self.assertEqual(sec.ProjectionStrategy, "Aligned")
        wire = sec.CuttingToolWireObject.Shape
        self.assertEqual(len(wire.Edges), 2)
        with self.assertRaises(ValueError):
            core.add_aligned_section(page, f, pts[:2], (fx + 120, fy))


class TestTitleAndTables(DocTest):
    def test_title_block_from_part_and_sheet_numbers(self):
        part = flange(self.doc)
        p1 = core.create_page(self.doc, "A3", "Landscape")
        core.add_standard_views(p1, [part])
        p2 = core.create_page(self.doc, "A4", "Landscape")
        t1, t2 = dict(p1.Template.EditableTexts), dict(p2.Template.EditableTexts)
        self.assertEqual(t1["title"], "Flange")
        self.assertEqual(t1["drawing_number"], "FLANGE")
        self.assertEqual((t1["sheet_number"], t2["sheet_number"]), ("1 / 2", "2 / 2"))
        # a field the user typed in is kept
        texts = dict(p1.Template.EditableTexts)
        texts["title"] = "My flange"
        p1.Template.EditableTexts = texts
        core.fill_title_block(p1, part)
        self.assertEqual(dict(p1.Template.EditableTexts)["title"], "My flange")

    def test_hole_table(self):
        from DrawingKitTools import tables
        part = coupon(self.doc)
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [part], front=FRONT)
        self.doc.recompute()
        top = g.getItemByLabel("Top")
        rows = tables.hole_rows(top)
        self.assertEqual([r[0] for r in rows], ["A1", "B1", "B2", "B3", "C1"])
        bore = rows[0]
        self.assertAlmostEqual(bore[1], 25.0, places=3)   # disc r25: centre is 25 from lower-left
        self.assertAlmostEqual(bore[2], 25.0, places=3)
        self.assertEqual(bore[3], "⌀16 THRU")
        table, tags = tables.add_hole_table(page, top)
        self.assertEqual(len(tags), 5)
        self.assertIn("HOLE TABLE", table.Symbol)

    def test_revisions(self):
        from DrawingKitTools import tables
        page = core.create_page(self.doc, "A3", "Landscape")
        t = tables.add_revision(page, "Initial release", "RS", "2026-11-22")
        t = tables.add_revision(page, "Holes enlarged", "RS", "2026-12-01")
        p = __import__("json").loads(t.DrawingKitParams)
        self.assertEqual([r[0] for r in p["rows"]], ["A", "B"])
        self.assertEqual(dict(page.Template.EditableTexts)["revision_index"], "B")
        self.assertEqual(len([v for v in page.Views if getattr(v, "DrawingKitAnnot", "") == "revtable"]), 1)

    def test_revision_table_edited_in_the_grid(self):
        from DrawingKitTools import tables
        page = core.create_page(self.doc, "A3", "Landscape")
        t = tables.add_revision(page, "Initial release", "RS", "2026-11-22", eco="ECO-1")
        self.doc.recompute()
        self.assertTrue(tables.is_own_table(t))
        _title, headers, rows = tables.table_contents(t)
        rows[0][2] = "FIRST ISSUE"
        rows.append(["B", "ECO-2", "Holes enlarged", "2026-12-01", "RS"])
        tables.edit_table(t, headers, rows)
        self.doc.recompute()
        self.assertEqual(getattr(t, "DrawingKitAnnot"), "revtable")       # still the revision table
        self.assertEqual(t.Label, "Revision table")
        self.assertEqual(tables.table_contents(t)[2][0][2], "FIRST ISSUE")
        self.assertEqual(dict(page.Template.EditableTexts)["revision_index"], "B")
        # it still hangs from the frame's top-right corner, and the next
        # revision carries on from the edited rows
        frame, _ = core.drawing_area(page.Template.Template, *core.page_size(page))
        W, Ht = tables.table_size(__import__("json").loads(t.DrawingKitParams))
        a = getattr(t, "DrawingKitAnchor")
        self.assertAlmostEqual(a.x + W / 2.0, frame[2], places=6)
        self.assertAlmostEqual(a.y + Ht / 2.0, frame[3], places=6)
        tables.add_revision(page, "Thread changed", "RS", "2026-12-05")
        self.assertEqual([r[0] for r in tables.table_contents(t)[2]], ["A", "B", "C"])
        self.assertEqual(tables.table_contents(t)[2][0][2], "FIRST ISSUE")

    def test_revision_eco_column_and_old_tables(self):
        import json
        from DrawingKitTools import tables, annot
        page = core.create_page(self.doc, "A3", "Landscape")
        t = tables.add_revision(page, "Initial release", "TH", "2026-03-02", eco="26-0110")
        p = json.loads(t.DrawingKitParams)
        self.assertEqual(p["headers"], ["REV", "ECO", "DESCRIPTION", "DATE", "APPROVED"])
        self.assertEqual(p["rows"][0], ["A", "26-0110", "Initial release", "2026-03-02", "TH"])
        self.assertIn(">26-0110<", t.Symbol)
        # a table made before the ECO column gets one
        p = {"title": "", "headers": ["REV", "DESCRIPTION", "DATE", "APPROVED"],
             "rows": [["A", "First", "2026-01-01", "RS"]], "widths": [12.0, 70.0, 24.0, 24.0],
             "editable": True, "tsize": 3.5}
        setattr(t, annot.PARAMS, json.dumps(p))
        t.EditableTexts = []
        annot.render(t)
        t = tables.add_revision(page, "Second", "RS", "2026-02-01", eco="E-2")
        p = json.loads(t.DrawingKitParams)
        self.assertEqual(p["headers"][1], "ECO")
        self.assertEqual(p["rows"], [["A", "", "First", "2026-01-01", "RS"],
                                     ["B", "E-2", "Second", "2026-02-01", "RS"]])


class TestEditDimension(DocTest):
    def setUp(self):
        super().setUp()
        from DrawingKitTools import dims
        self.dims = dims
        page = core.create_page(self.doc, "A4", "Landscape")
        g = core.add_standard_views(page, [self.box], front=FRONT)
        self.doc.recompute()
        self.dim = self.doc.addObject("TechDraw::DrawViewDimension", "Dim")
        self.dim.Type = "DistanceX"
        self.dim.References2D = [(g.Anchor, "Edge0")]
        page.addView(self.dim)
        self.doc.recompute()

    def test_round_trip_and_text(self):
        d = self.dim
        self.dims.set_dimension(d, before="3X ", after=" H7", decimals=3, tol="deviation",
                                upper=0.02, lower=0.01)
        s = self.dims.read_dimension(d)
        self.assertEqual((s["before"], s["after"], s["decimals"], s["tol"]),
                         ("3X ", " H7", 3, "deviation"))
        self.assertAlmostEqual(s["upper"], 0.02)
        self.assertAlmostEqual(s["lower"], 0.01)
        self.assertFalse(d.EqualTolerance)

    def test_basic_drops_the_tolerance(self):
        d = self.dim
        self.dims.set_dimension(d, tol="symmetric", upper=0.1, basic=True)
        self.assertTrue(d.TheoreticalExact)
        self.assertEqual(self.dims.read_dimension(d)["tol"], "none")

    def test_reference_and_symmetric(self):
        d = self.dim
        self.dims.set_dimension(d, decimals=1, tol="symmetric", upper=0.05, reference=True)
        s = self.dims.read_dimension(d)
        self.assertTrue(s["reference"])
        self.assertEqual(s["tol"], "symmetric")
        self.assertEqual(d.FormatSpec, "(%.1f)")

    def test_limits(self):
        d = self.dim
        nominal = float(d.getRawValue())
        self.dims.set_dimension(d, decimals=3, tol="limits", upper=0.002, lower=0.001)
        self.assertTrue(self.dims.is_limits(d))
        self.assertEqual(d.FormatSpecOverTolerance, "%.3f" % (nominal + 0.002))
        self.assertEqual(d.FormatSpecUnderTolerance, "%.3f" % (nominal - 0.001))
        s = self.dims.read_dimension(d)
        self.assertEqual((s["tol"], s["decimals"]), ("limits", 3))
        self.assertAlmostEqual(s["upper"], 0.002)
        self.assertAlmostEqual(s["lower"], 0.001)
        # the model changes size: the limits follow
        d.FormatSpecOverTolerance = "0.000"
        page = d.findParentPage() if hasattr(d, "findParentPage") else d.InList[0]
        self.assertEqual(self.dims.refresh_limits(page), 1)
        self.assertEqual(d.FormatSpecOverTolerance, "%.3f" % (nominal + 0.002))
        # back to a plain dimension
        self.dims.set_dimension(d, decimals=2)
        self.assertFalse(self.dims.is_limits(d))
        self.assertFalse(d.Arbitrary)

    def test_special_characteristic_flag(self):
        from DrawingKitTools import annot, clearance
        d = self.dim
        page = d.InList[0] if not hasattr(d, "findParentPage") else d.findParentPage()
        f = annot.add_flag(page, "SC", dimension=d)
        self.assertEqual(f.DrawingKitAnnot, "flag")
        self.assertIn(">SC<", f.Symbol)
        self.assertEqual(annot.flags_on(d), [f])
        text = clearance.dimension_label_box(d)
        body = annot.body_box(f)
        self.assertGreater(body[0], text[2])                 # just after the value
        self.assertLess(body[0] - text[2], 5.0)
        # the dimension moves: the flag follows
        x = float(f.X)
        d.X = float(d.X) + 10.0
        annot.refresh(annot.attached_to(d))
        self.assertAlmostEqual(float(f.X) - x, 10.0, places=3)
        # a tolerance makes the text longer: the flag moves out past it
        x = float(f.X)
        self.dims.set_dimension(d, decimals=2, tol="symmetric", upper=0.02)
        annot.refresh(annot.attached_to(d))
        self.assertGreater(float(f.X), x + 1.0)
        # a flag on its own, e.g. in the notes
        g = annot.add_flag(page, "CC", at=(100.0, 50.0))
        self.assertIn(">CC<", g.Symbol)
        b = annot.body_box(g)
        self.assertAlmostEqual((b[0] + b[2]) / 2.0, 100.0, places=3)

    def test_limits_on_a_diameter_keep_the_symbol(self):
        d = self.dim
        d.Type = "Diameter"
        self.dims.set_dimension(d, decimals=2, tol="limits", upper=0.1, lower=0.1, nominal=10.0)
        self.assertEqual(d.FormatSpec, "⌀ ")
        self.assertEqual((d.FormatSpecOverTolerance, d.FormatSpecUnderTolerance), ("10.10", "9.90"))
        self.dims.set_dimension(d, before="⌀", decimals=2, tol="limits", upper=0.1, lower=0.1,
                                nominal=10.0)
        self.assertEqual(d.FormatSpec, "⌀ ")

    def test_short_dimension_puts_its_text_outside(self):
        import Part
        from DrawingKitTools import standards
        plate = self.doc.addObject("Part::Feature", "Thin")
        plate.Shape = Part.makeBox(60, 30, 2)
        self.doc.recompute()
        page = core.create_page(self.doc, "A4", "Landscape")
        g = core.add_standard_views(page, [plate], front=FRONT)
        self.doc.recompute()
        front = g.Anchor
        edge = None
        i = 0
        while edge is None:
            e = front.getEdgeByIndex(i)
            p, q = e.Vertexes[0].Point, e.Vertexes[-1].Point
            if abs(p.x - q.x) < 1e-6 and abs(abs(p.y - q.y) - 2.0) < 1e-6:
                edge = "Edge%d" % i
            i += 1
        d = self.doc.addObject("TechDraw::DrawViewDimension", "Thick")
        d.Type = "DistanceY"
        d.References2D = [(front, edge)]
        page.addView(d)
        d.X, d.Y = -40.0, 0.0
        self.doc.recompute()
        self.assertFalse(standards.text_outside(d))
        # 2 mm on paper is too short for '2.0 +0.1 -0.0': the text goes outside
        self.dims.set_dimension(d, decimals=1, tol="deviation", upper=0.1, lower=0.0)
        self.assertTrue(standards.text_outside(d))
        self.assertAlmostEqual(float(d.X), -40.0, places=6)      # beside the same line

    def test_asme_inch_values_have_no_leading_zero(self):
        from DrawingKitTools import standards, textlayer
        d = self.dim
        units = App.ParamGet("User parameter:BaseApp/Preferences/Units")
        old_units, old_std = units.GetInt("UserSchema", 0), standards.setting()
        units.SetInt("UserSchema", 3)
        standards.set_setting("ASME")
        try:
            # a length under an inch: written out as '.xxx', following the model
            raw = float(d.getRawValue())
            self.dims.set_dimension(d, decimals=3, tol="symmetric", upper=0.005)
            want = ("%.3f" % (raw / 25.4))
            want = want[1:] if want.startswith("0.") else want
            # TechDraw adds no ± to a written-out value: it is written in
            self.assertEqual(d.FormatSpec, want + " ± .005")
            self.assertEqual(d.FormatSpecOverTolerance, ".005")
            self.assertEqual(self.dims.read_dimension(d)["decimals"], 3)
            self.assertFalse(self.dims.is_limits(d))
            self.assertEqual(textlayer.printed_text(d), want)
            self.assertEqual(self.dims.drop_leading_zero("-0.014 +0.024 10.05"), "-.014 +.024 10.05")
            # back to millimetres: TechDraw writes the value again
            units.SetInt("UserSchema", 0)
            self.dims.refresh_values(d.InList[0])
            self.assertFalse(d.Arbitrary)
            self.assertEqual(d.FormatSpec, "%.3f")
        finally:
            units.SetInt("UserSchema", old_units)
            standards.set_setting(old_std)

    def test_dual_dimensions(self):
        from DrawingKitTools import standards, textlayer
        d = self.dim
        page = self.dims.page_of(d)
        raw = float(d.getRawValue())
        old_std = standards.setting()
        standards.set_setting("ISO")
        try:
            self.dims.set_dimension(d, decimals=2)
            self.dims.set_dual(page, "on")
            self.dims.refresh_dual(page)
            self.assertEqual(d.FormatSpec, "%.2f [%.3f]" % (raw, raw / 25.4))
            self.assertFalse(self.dims.style_value(d))           # written once, stays
            rec = textlayer.dimension_record(d)
            self.assertEqual((rec["value_text"], rec["dual"]), ("%.2f" % raw, "%.3f" % (raw / 25.4)))
            self.assertEqual(self.dims.read_dimension(d)["decimals"], 2)
            # a ± tolerance converted too, the dual value after the first one's
            self.dims.set_dimension(d, decimals=2, tol="symmetric", upper=0.05)
            self.assertEqual(d.FormatSpec, "%.2f ± 0.05 [%.3f ± 0.002]" % (raw, raw / 25.4))
            self.assertEqual(textlayer.printed_text(d), "%.2f [%.3f]" % (raw, raw / 25.4))
            self.assertEqual(textlayer.dimension_record(d)["type"], "bilateral")
            # stacked + / - tolerances
            self.dims.set_dimension(d, decimals=2, tol="deviation", upper=0.1, lower=0.05)
            self.assertEqual(d.FormatSpecOverTolerance, "+0.10 [+0.004]")
            self.assertEqual(d.FormatSpecUnderTolerance, "-0.05 [-0.002]")
            self.assertEqual(textlayer.dimension_record(d)["upper"], "+0.10")
            s = self.dims.read_dimension(d)
            self.assertEqual((s["tol"], s["decimals"]), ("deviation", 2))
            # limits: each line
            self.dims.set_dimension(d, decimals=2, tol="limits", upper=0.1, lower=0.1)
            self.assertEqual(d.FormatSpecOverTolerance,
                             "%.2f [%.3f]" % (raw + 0.1, (raw + 0.1) / 25.4))
            self.assertEqual(self.dims.refresh_limits(page), 0)
            self.assertEqual(self.dims.read_dimension(d)["after"], "")
            self.assertEqual(textlayer.dimension_record(d)["limits"],
                             ["%.2f" % (raw + 0.1), "%.2f" % (raw - 0.1)])
            # this one off, the sheet still on
            self.dims.set_dimension(d, decimals=2, tol="deviation", upper=0.1, lower=0.05)
            self.dims.set_dual(d, "off")
            self.dims.refresh_dual(page)
            self.assertFalse(d.Arbitrary)
            self.assertEqual(d.FormatSpec, "%.2f")
            self.assertEqual(d.FormatSpecOverTolerance, "+0.10")
            # back on with the sheet; then the sheet off
            self.dims.set_dual(d, "")
            self.dims.refresh_dual(page)
            self.assertIn("[", d.FormatSpec)
            self.dims.set_dual(page, "")
            self.dims.refresh_dual(page)
            self.assertEqual((d.FormatSpec, d.Arbitrary), ("%.2f", False))
            self.assertEqual(d.FormatSpecUnderTolerance, "-0.05")
        finally:
            standards.set_setting(old_std)

    def test_dual_on_an_asme_inch_sheet(self):
        from DrawingKitTools import standards
        d = self.dim
        page = self.dims.page_of(d)
        raw = float(d.getRawValue())
        units = App.ParamGet("User parameter:BaseApp/Preferences/Units")
        old_units, old_std = units.GetInt("UserSchema", 0), standards.setting()
        units.SetInt("UserSchema", 3)
        standards.set_setting("ASME")
        try:
            self.dims.set_dual(page, "on")
            self.dims.set_dimension(d, decimals=3, tol="symmetric", upper=0.005)
            v = "%.3f" % (raw / 25.4)
            v = v[1:] if v.startswith("0.") else v
            self.assertEqual(d.FormatSpec, "%s ± .005 [%.2f ± 0.13]" % (v, raw))
        finally:
            units.SetInt("UserSchema", old_units)
            standards.set_setting(old_std)

    def test_fits_with_both_limits_on_one_side(self):
        d = self.dim
        # p6: both above the size
        self.dims.set_dimension(d, before="⌀", after=" p6", decimals=3, tol="deviation",
                                upper=0.024, lower=-0.015)
        self.assertEqual((d.FormatSpecOverTolerance, d.FormatSpecUnderTolerance),
                         ("+0.024", "+0.015"))
        s = self.dims.read_dimension(d)
        self.assertAlmostEqual(s["upper"], 0.024)
        self.assertAlmostEqual(s["lower"], -0.015)
        self.assertEqual(s["after"], " p6")
        # g6: both below
        self.dims.set_dimension(d, decimals=3, tol="deviation", upper=-0.005, lower=0.014)
        self.assertEqual((d.FormatSpecOverTolerance, d.FormatSpecUnderTolerance),
                         ("-0.005", "-0.014"))
        # as limits, with the text after the size kept
        self.dims.set_dimension(d, after=" p6", decimals=3, tol="limits", upper=0.024,
                                lower=-0.015, nominal=8.0)
        self.assertEqual((d.FormatSpecOverTolerance, d.FormatSpecUnderTolerance),
                         ("8.024 p6", "8.015"))
        s = self.dims.read_dimension(d)
        self.assertEqual((s["after"], s["decimals"]), (" p6", 3))
        self.assertAlmostEqual(s["lower"], -0.015)
        from DrawingKitTools import textlayer
        r = textlayer.dimension_record(d)
        self.assertEqual(r["limits"], ["8.024", "8.015"])
        self.assertTrue(r["text"].endswith("p6"))


def plate_two_holes(doc):
    """80 x 50 x 10 plate, holes r5 at (20, 25) and (60, 25)."""
    import Part
    shp = Part.makeBox(80, 50, 10).cut(Part.makeCylinder(5, 30, App.Vector(20, 25, -5))) \
        .cut(Part.makeCylinder(5, 30, App.Vector(60, 25, -5)))
    obj = doc.addObject("Part::Feature", "Plate")
    obj.Shape = shp
    doc.recompute()
    return obj


class TestSmartDimension(DocTest):
    def setUp(self):
        super().setUp()
        from DrawingKitTools import smartdim
        self.sd = smartdim
        self.part = plate_two_holes(self.doc)
        self.page = core.create_page(self.doc, "A4", "Landscape")
        self.g = core.add_standard_views(self.page, [self.part])
        self.doc.recompute()
        self.v = self.g.Anchor            # looks at the 80 x 50 face (best front)
        self.ents = self.sd.entities(self.v)

    def find(self, kind, near):
        return self.sd.pick(self.v, near, [e for e in self.ents if e.kind == kind], tol=1.0)

    def test_two_circles_centre_to_centre(self):
        a = self.find("circle", (-20 + 5, 0))     # hole edges (view centre is the plate middle)
        b = self.find("circle", (20 + 5, 0))
        self.assertIsNotNone(a)
        self.assertIsNotNone(b)
        t, ents, _ = self.sd.plan([a, b], (0, 10))
        self.assertEqual(t, "DistanceX")
        self.assertEqual(self.sd.preview_value([a, b], (0, 10)), "40.00")
        d = self.sd.add_dimension(self.page, self.v, [a, b], (0, 10))
        self.doc.recompute()
        self.assertAlmostEqual(d.getRawValue(), 40.0, places=6)
        self.assertIn("Up-to-date", d.State)

    def test_circle_gives_diameter(self):
        a = self.find("circle", (-15, 0))
        d = self.sd.add_dimension(self.page, self.v, [a], (-30, 20))
        self.doc.recompute()
        self.assertEqual(d.Type, "Diameter")
        self.assertAlmostEqual(d.getRawValue(), 10.0, places=6)

    def test_across_a_cylinder_is_a_diameter(self):
        import Part
        hub = self.doc.addObject("Part::Feature", "Hub")
        hub.Shape = Part.makeCylinder(20, 35).fuse(Part.makeCylinder(40, 10))
        self.doc.recompute()
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [hub])
        self.doc.recompute()
        side = [v for v in g.Views if not any(e.kind == "circle" for e in self.sd.entities(v))][0]
        ents = self.sd.entities(side)
        lines = [e for e in ents if e.kind == "line"]
        d, right, up = core.view_axes(side)

        def outline(r):
            # the two lines along the axis at +-r (axis is model Z)
            ax = core.model_to_local(side, App.Vector(0, 0, 0))
            ay = core.model_to_local(side, App.Vector(0, 0, 1))
            out = []
            for e in lines:
                (p, q) = e.pts
                if abs(abs((q[0] - p[0]) * (ay[0] - ax[0]) + (q[1] - p[1]) * (ay[1] - ax[1]))
                       - math.hypot(q[0] - p[0], q[1] - p[1])) > 1e-6:
                    continue
                off = abs((p[0] - ax[0]) * (ay[1] - ax[1]) - (p[1] - ax[1]) * (ay[0] - ax[0]))
                if abs(off - r) < 1e-3:
                    out.append(e)
            return out
        hub_lines = outline(20.0)
        self.assertGreaterEqual(len(hub_lines), 2)
        pair = [hub_lines[0], [e for e in hub_lines[1:] if e.pts[0] != hub_lines[0].pts[0]][0]]
        self.assertAlmostEqual(self.sd.diameter_across(side, pair), 20.0)
        dim = self.sd.add_dimension(page, side, pair, (0, -40))
        self.assertTrue(dim.FormatSpec.startswith("⌀"))
        self.assertIsNone(self.sd.diameter_across(side, [pair[0], pair[0]]))

    def test_dimension_between_views_gets_room(self):
        from DrawingKitTools import annot, clearance
        # a long dimension on the front view, its text pushed into the next view
        top = self.find("line", (0, 25))
        views = list(self.g.Views)
        others = [v for v in views if v is not self.v]
        tgt = others[0]
        tx, ty = core.view_center(tgt)
        cx, cy = core.view_center(self.v)
        s = core.view_scale(self.v)
        self.sd.add_dimension(self.page, self.v, [top], ((tx - cx) / s, (ty - cy) / s))
        self.doc.recompute()
        self.assertTrue(any(c > 0 for c in core.view_crowding(self.page)))
        core.make_room_for_tables(self.page)
        self.doc.recompute()
        self.assertEqual(core.view_crowding(self.page), (0.0, 0.0))
        # a note asked for off the frame's left edge lands inside it
        note = annot.add_note(self.page, (5.0, 60.0), ["NOTES:", "1. A LONG LINE OF NOTE TEXT HERE"])
        self.doc.recompute()
        b = clearance.symbol_box(note)
        frame, title = core.drawing_area(self.page.Template.Template, *core.page_size(self.page))
        self.assertGreaterEqual(b[0], frame[0])
        self.assertLessEqual(b[2], frame[2])

    def test_line_length_and_mouse_choice(self):
        top = self.find("line", (0, 25))
        self.assertEqual(self.sd.plan([top], (0, 40))[0], "DistanceX")
        d = self.sd.add_dimension(self.page, self.v, [top], (0, 40))
        self.doc.recompute()
        self.assertAlmostEqual(d.getRawValue(), 80.0, places=6)

    def test_points_horizontal_vertical_true(self):
        p = self.sd.Ent("vertex", 0, [(0.0, 0.0)])
        q = self.sd.Ent("vertex", 1, [(30.0, 40.0)])
        self.assertEqual(self.sd.plan([p, q], (15, 60))[0], "DistanceX")   # above
        self.assertEqual(self.sd.plan([p, q], (50, 20))[0], "DistanceY")   # right
        self.assertEqual(self.sd.plan([p, q], (50, 60))[0], "Distance")    # diagonal
        self.assertEqual(self.sd.preview_value([p, q], (50, 60)), "50.00")

    def test_circle_to_line_and_parallel_lines_and_angle(self):
        hole = self.find("circle", (-15, 0))
        top = self.find("line", (0, 25))
        bottom = self.find("line", (0, -25))
        left = self.find("line", (-40, 0))
        d = self.sd.add_dimension(self.page, self.v, [hole, top], (-30, 10))
        self.doc.recompute()
        self.assertAlmostEqual(d.getRawValue(), 25.0, places=6)
        d2 = self.sd.add_dimension(self.page, self.v, [top, bottom], (45, 0))
        self.doc.recompute()
        self.assertAlmostEqual(d2.getRawValue(), 50.0, places=6)
        self.assertEqual(self.sd.plan([top, left], (0, 0))[0], "Angle")
        self.assertEqual(self.sd.preview_value([top, left], (0, 0)), "90.0°")

    def test_hovering_a_circle_edge_picks_the_circle(self):
        # the circle's seam point sits on its edge; it must not be picked
        e = self.sd.pick(self.v, (-15.0, 0.0), self.ents)
        self.assertEqual(e.kind, "circle")

    def test_points_beat_edges_when_picking(self):
        # right at a hole's centre: the centre is picked, not the circle edge
        e = self.sd.pick(self.v, (-20, 0), self.ents, tol=6.0)
        self.assertTrue(e.is_point())


class TestSpeed(DocTest):
    def test_toggle(self):
        page = core.create_page(self.doc, "A3", "Landscape")
        core.add_standard_views(page, [self.box], front=FRONT)
        self.doc.recompute()
        self.assertFalse(core.is_fast(page))
        core.set_fast(page, True)
        self.assertTrue(core.is_fast(page))
        self.assertTrue(all(v.CoarseView for v in core.part_views(page)))
        core.set_fast(page, False)
        self.doc.recompute()
        self.assertFalse(core.is_fast(page))
        self.assertFalse(any(v.CoarseView for v in core.part_views(page)))
        self.assertTrue(all("Up-to-date" in v.State for v in core.part_views(page)))


class TestDrafting(DocTest):
    """Ordinate/baseline/chain, centerlines, chamfers, surface, weld, parts list."""

    def setUp(self):
        super().setUp()
        from DrawingKitTools import drafting, smartdim, annot
        self.dr, self.sd, self.annot = drafting, smartdim, annot
        self.part = plate_two_holes(self.doc)
        self.page = core.create_page(self.doc, "A3", "Landscape")
        self.g = core.add_standard_views(self.page, [self.part])
        self.doc.recompute()
        self.v = self.g.Anchor            # 80 x 50 face, centre at the plate middle
        self.ents = self.sd.entities(self.v)

    def find(self, kind, near):
        return self.sd.pick(self.v, near, [e for e in self.ents if e.kind == kind], tol=1.0)

    def test_baseline_dimensions_stack(self):
        left = self.find("line", (-40, 0))
        holes = [self.find("circle", (-15, 0)), self.find("circle", (25, 0))]
        right = self.find("line", (40, 0))
        dims = self.dr.add_baseline(self.page, self.v, left, holes + [right], "x")
        self.doc.recompute()
        self.assertEqual([round(d.getRawValue(), 3) for d in dims], [20.0, 60.0, 80.0])
        self.assertEqual(len({round(float(d.Y), 3) for d in dims}), 3)   # three rows

    def test_chain_dimensions_one_row(self):
        left = self.find("line", (-40, 0))
        holes = [self.find("circle", (25, 0)), self.find("circle", (-15, 0))]
        dims = self.dr.add_baseline(self.page, self.v, left, holes, "x", chain=True)
        self.doc.recompute()
        self.assertEqual([round(d.getRawValue(), 3) for d in dims], [20.0, 40.0])
        self.assertEqual(len({round(float(d.Y), 3) for d in dims}), 1)

    def test_vertical_baseline(self):
        bottom = self.find("line", (0, -25))
        hole = self.find("circle", (-15, 0))
        dims = self.dr.add_baseline(self.page, self.v, bottom, [hole], "y")
        self.doc.recompute()
        self.assertEqual(dims[0].Type, "DistanceY")
        self.assertAlmostEqual(dims[0].getRawValue(), 25.0, places=6)

    def test_ordinate_follows_view(self):
        import xml.etree.ElementTree as ET
        left = self.find("line", (-40, 0))
        holes = [self.find("circle", (-15, 0)), self.find("circle", (25, 0)), self.find("line", (40, 0))]
        o = self.dr.add_ordinate(self.page, self.v, left, holes, "x")
        ET.fromstring(o.Symbol)
        for t in (">0<", ">20<", ">60<", ">80<"):
            self.assertIn(t, o.Symbol)
        self.assertIn("rotate(-90", o.Symbol)
        x = float(o.X)
        self.g.X = float(self.g.X) + 10
        self.annot.refresh(self.annot.attached_to(self.g))
        self.assertAlmostEqual(float(o.X) - x, 10.0, places=6)

    def test_dimension_keeps_its_gap_when_the_scale_changes(self):
        left = self.find("line", (-40, 0))
        hole = self.find("circle", (-15, 0))
        dim = self.dr.add_baseline(self.page, self.v, left, [hole], "x")[0]
        top = core.view_box(self.v)[3]
        cy = core.view_center(self.v)[1]
        gap = cy + float(dim.Y) - top          # text above the view's top edge
        mid = float(dim.X)                     # over the view: scales with it
        s0 = core.view_scale(self.v)
        core.step_page_scale(self.page, -1)
        k = core.view_scale(self.v) / s0
        top = core.view_box(self.v)[3]
        cy = core.view_center(self.v)[1]
        self.assertAlmostEqual(cy + float(dim.Y) - top, gap, places=6)
        self.assertAlmostEqual(float(dim.X), mid * k, places=6)

    def test_remap(self):
        self.assertAlmostEqual(core._remap(30.0, 20.0, 20.0, 0.5), 20.0)   # 10 past the edge
        self.assertAlmostEqual(core._remap(-30.0, 20.0, 20.0, 0.5), -20.0)
        self.assertAlmostEqual(core._remap(8.0, 20.0, 20.0, 0.5), 4.0)

    def test_callouts_move_outside_the_dimension_rows(self):
        from DrawingKitTools import clearance
        circ = self.find("circle", (-15, 0))
        dim = self.doc.addObject("TechDraw::DrawViewDimension", "Dimension")
        dim.Type = "Diameter"
        dim.References2D = [(self.v, ["Edge%d" % circ.index])]
        self.page.addView(dim)
        top = core.view_box(self.v)[3]
        cy = core.view_center(self.v)[1]
        dim.X, dim.Y = -15.0 * core.view_scale(self.v), top - cy + 9.0   # where a row goes
        left = self.find("line", (-40, 0))
        holes = [circ, self.find("circle", (25, 0)), self.find("line", (40, 0))]
        o = self.dr.add_ordinate(self.page, self.v, left, holes, "x")
        row = clearance.symbol_box(o)[3]
        self.assertGreater(clearance.dimension_label_box(dim)[1], row - 1e-6)

    def test_ordinate_spreads_close_values(self):
        left = self.find("line", (-40, 0))
        o = self.dr.add_ordinate(self.page, self.v, left, [self.find("line", (-40, 0))], "y")
        self.assertIn(">0<", o.Symbol)

    def test_centerline_between_two_lines(self):
        top = self.find("line", (0, 25))
        bottom = self.find("line", (0, -25))
        before = len(self.v.CenterLines)
        self.dr.add_centerline(self.v, top, bottom)
        self.assertEqual(len(self.v.CenterLines), before + 1)

    def test_chamfer_text(self):
        E = self.sd.Ent
        self.assertEqual(self.dr.chamfer_text(E("line", 0, [(0, 0), (1, 1)])), "1 x 45°")
        self.assertEqual(self.dr.chamfer_text(E("line", 0, [(0, 0), (1.5, 1.5)]), "c"), "C1.5")
        self.assertEqual(self.dr.chamfer_text(E("line", 0, [(0, 0), (2, 1.1547)])), "2 x 30°")
        with self.assertRaises(ValueError):
            self.dr.chamfer_text(E("line", 0, [(0, 0), (5, 0)]))

    def test_surface_symbol_on_top_edge(self):
        import xml.etree.ElementTree as ET
        x0, y0, x1, y1 = core.view_box(self.v)
        s = self.dr.add_surface(self.page, (x0 + x1) / 2 + 10, y1,
                                {"ra": "Ra 1.6", "process": "remove", "lay": "="})
        ET.fromstring(s.Symbol)
        self.assertEqual(s.DrawingKitAnchorKind, "view")
        self.assertEqual(list(s.EditableTexts), ["Ra 1.6"])
        self.assertEqual(tuple(s.DrawingKitOffset)[:2], (0.0, 0.0))   # sits on the top face
        # on the right edge it stands off on a leader with an arrow
        s2 = self.dr.add_surface(self.page, x1, (y0 + y1) / 2,
                                 {"ra": "Ra 3.2", "process": "noremove", "method": "ground"})
        self.assertNotEqual(tuple(s2.DrawingKitOffset)[:2], (0.0, 0.0))
        self.assertEqual(sorted(s2.EditableTexts), ["Ra 3.2", "ground"])

    def test_weld_symbol(self):
        import xml.etree.ElementTree as ET
        x0, y0, x1, y1 = core.view_box(self.v)
        w = self.dr.add_weld(self.page, x1, y1, {"type": "fillet", "size": "a5", "length": "50",
                                                  "side": "arrow", "all_around": True, "field": True})
        ET.fromstring(w.Symbol)
        self.assertIn("stroke-dasharray", w.Symbol)   # ISO identification line
        self.assertEqual(sorted(w.EditableTexts), ["50", "a5"])
        for kind, _ in self.dr.WELDS:
            for side in ("arrow", "other", "both"):
                w2 = self.dr.add_weld(self.page, x1, y0, {"type": kind, "size": "5", "side": side})
                ET.fromstring(w2.Symbol)


class TestPartsList(DocTest):
    def setUp(self):
        super().setUp()
        import Part
        from DrawingKitTools import drafting
        self.dr = drafting
        asm = self.doc.addObject("App::Part", "Assembly")
        base = self.doc.addObject("Part::Feature", "Base")
        base.Shape = Part.makeBox(100, 60, 10)
        p1 = self.doc.addObject("Part::Feature", "Pin001")
        p1.Shape = Part.makeCylinder(4, 20, App.Vector(20, 30, 10))
        p2 = self.doc.addObject("Part::Feature", "Pin002")
        p2.Shape = Part.makeCylinder(4, 20, App.Vector(80, 30, 10))
        for o in (base, p1, p2):
            asm.addObject(o)
        self.doc.recompute()
        self.asm = asm
        self.page = core.create_page(self.doc, "A3", "Landscape")
        view = self.doc.addObject("TechDraw::DrawViewPart", "View")
        self.page.addView(view)
        view.Source = [asm]
        view.Direction = App.Vector(0, -1, 0)
        view.XDirection = App.Vector(1, 0, 0)
        view.Scale = 1.0
        view.X, view.Y = 150, 150
        self.doc.recompute()
        self.view = view

    def test_identical_parts_counted(self):
        items = self.dr.bom_items([self.asm])
        self.assertEqual([(i["name"], i["qty"]) for i in items], [("Base", 1), ("Pin", 2)])

    def test_parts_list_table(self):
        table, items = self.dr.add_parts_list(self.page, self.view)
        self.assertIn("PARTS LIST", table.Symbol)
        self.assertIn(">Pin<", table.Symbol)
        self.assertEqual(table.DrawingKitAnnot, "bom")

    def test_copy_numbers_dropped_but_part_numbers_kept(self):
        b = self.dr._base_name
        self.assertEqual([b("Pin001"), b("Bolt_2"), b("Bolt 12")], ["Pin", "Bolt", "Bolt"])
        self.assertEqual([b("PRT-1001"), b("SHCS 10-32 X 3-8"), b("M6"), b("Rail")],
                         ["PRT-1001", "SHCS 10-32 X 3-8", "M6", "Rail"])

    def test_parts_list_part_number_and_description(self):
        import json
        base = [o for o in self.dr._leaf_parts([self.asm]) if o.Label.startswith("Base")][0]
        base.addProperty("App::PropertyString", "PartNumber", "Part")
        base.PartNumber = "PRT-1001"
        base.Label2 = "GUIDE BODY"
        table, items = self.dr.add_parts_list(self.page, self.view, asme=True)
        p = json.loads(table.DrawingKitParams)
        self.assertEqual(p["headers"], ["ITEM", "PART NO.", "DESCRIPTION", "MATERIAL", "QTY"])
        row = [r for r in p["rows"] if r[1] == "PRT-1001"][0]
        self.assertEqual((row[2], row[4]), ("GUIDE BODY", "1"))
        pin = [r for r in p["rows"] if r[1] == "Pin"][0]
        self.assertEqual(pin[4], "2")
        table2, _ = self.dr.add_parts_list(self.page, self.view, asme=False)
        self.assertEqual(json.loads(table2.DrawingKitParams)["headers"][:2], ["ITEM", "QTY"])

    def test_part_under_a_point_and_balloons(self):
        from DrawingKitTools import core as c
        items = self.dr.bom_items([self.asm])
        # the pin seen from the front, above the base
        px, py = c.model_to_page(self.view, App.Vector(20, 30, 25))
        it, obj = self.dr.part_at(self.view, px, py, items)
        self.assertEqual(it["name"], "Pin")
        px, py = c.model_to_page(self.view, App.Vector(50, 30, 5))
        it, obj = self.dr.part_at(self.view, px, py, items)
        self.assertEqual(it["name"], "Base")
        balloons = self.dr.auto_balloons(self.page, self.view)
        self.assertEqual(sorted(b.Text for b in balloons), ["1", "2"])
        # stored in view units (page offset / scale); bubbles outside the view
        s = c.view_scale(self.view)
        cx, cy = c.view_center(self.view)
        x0, y0, x1, y1 = c.view_box(self.view)
        for b in balloons:
            bx, by = cx + float(b.X) * s, cy + float(b.Y) * s
            self.assertFalse(x0 < bx < x1 and y0 < by < y1, b.Text)

    def test_balloon_finds_a_thin_washer_and_keeps_off_captions(self):
        import Part
        from DrawingKitTools import core as c
        base = self.doc.addObject("Part::Feature", "Block")
        base.Shape = Part.makeBox(40, 40, 20)
        washer = self.doc.addObject("Part::Feature", "Washer")
        washer.Shape = Part.makeCylinder(8, 0.8, App.Vector(20, 20, 20)).cut(
            Part.makeCylinder(4, 0.8, App.Vector(20, 20, 20)))
        top = self.doc.addObject("Part::Feature", "Cap")
        top.Shape = Part.makeBox(40, 40, 10, App.Vector(0, 0, 20.8))
        asm = self.doc.addObject("App::Part", "Stack")
        asm.addObjects([base, washer, top])
        self.doc.recompute()
        page = c.create_page(self.doc, "A3", "Landscape")
        g = c.add_standard_views(page, [asm], front=FRONT)
        self.doc.recompute()
        items = self.dr.bom_items([asm])
        # seen from the front the washer is a 0.8 mm strip between two blocks
        pt = self.dr.visible_point(g.Anchor, washer, None, items)
        self.assertIsNotNone(pt)
        self.assertIs(self.dr.part_at(g.Anchor, pt[0], pt[1], items, tol=1e-3)[1], washer)
        # a leader never runs over a caption if there is another way
        cap = (40.0, 0.0, 60.0, 5.0)
        place = self.dr.balloon_place((50, 20), (30, 10, 70, 60), [], texts=[cap])
        self.assertFalse(self.dr._crosses_box((50, 20), place, cap))

    def test_balloon_places_do_not_overlap(self):
        taken = []
        for _ in range(5):
            taken.append(self.dr.balloon_place((10, 50), (0, 0, 100, 100), taken))
        for i, a in enumerate(taken):
            self.assertLess(a[0], 0)                      # left of the box
            for b in taken[i + 1:]:
                self.assertGreaterEqual(math_dist(a, b), 10.0 - 1e-9)


def hole_block(doc):
    """60 x 40 x 20 block (top at z=20) with, seen from the top:
    a counterbored through hole (x=10), a countersunk through hole (x=30),
    a spotfaced through hole (x=50) and a plain through hole (x=50, y=30)."""
    import Part
    s = Part.makeBox(60, 40, 20)
    z = App.Vector(0, 0, 1)
    for x, y in ((10, 10), (30, 10), (50, 10), (50, 30)):
        s = s.cut(Part.makeCylinder(3.3, 30, App.Vector(x, y, -5), z))
    s = s.cut(Part.makeCylinder(5.5, 6.4, App.Vector(10, 10, 20 - 6.4), z))       # counterbore
    s = s.cut(Part.makeCone(3.3, 6.2, 2.9, App.Vector(30, 10, 20 - 2.9), z))      # 90° countersink
    s = s.cut(Part.makeCylinder(8.0, 1.0, App.Vector(50, 10, 19.0), z))          # spotface
    obj = doc.addObject("Part::Feature", "HoleBlock")
    obj.Shape = s
    doc.recompute()
    return obj


class TestAsmeHoles(DocTest):
    def setUp(self):
        super().setUp()
        from DrawingKitTools import holes
        self.h = holes
        self.obj = hole_block(self.doc)
        self.found = sorted(holes.find_holes(self.obj.Shape), key=lambda x: (x.centre.x, x.centre.y))

    def at(self, x, y):
        for h in self.found:
            p = h.centre
            d = App.Vector(x, y, 0) - App.Vector(p.x, p.y, 0)
            if d.Length < 1e-3:
                return h

    def test_wider_bores_are_merged_into_their_hole(self):
        self.assertEqual(len(self.found), 4)            # not 6: bores folded in
        self.assertTrue(all(abs(h.radius - 3.3) < 1e-6 for h in self.found))
        self.assertTrue(all(h.through for h in self.found))

    def test_counterbore(self):
        h = self.at(10, 10)
        self.assertAlmostEqual(h.cbore[0], 11.0, places=3)
        self.assertAlmostEqual(h.cbore[1], 6.4, places=3)
        self.assertFalse(h.spotface)
        self.assertEqual(self.h.callout_text([h]), "⌀%.2w THRU ⌴ ⌀11 ↧ 6.4")

    def test_countersink(self):
        h = self.at(30, 10)
        self.assertAlmostEqual(h.csink[0], 12.4, places=3)
        self.assertAlmostEqual(h.csink[1], 90.0, delta=0.1)
        self.assertEqual(self.h.callout_text([h]), "⌀%.2w THRU ⌵ ⌀12.4 X 90°")

    def test_spotface(self):
        h = self.at(50, 10)
        self.assertTrue(h.spotface)
        self.assertEqual(self.h.callout_text([h]), "⌀%.2w THRU SF ⌀16 ↧ 1")

    def test_plain_and_counted_separately(self):
        groups = self.h.group_holes(self.found)
        self.assertEqual(len(groups), 4)                 # same pilot, different heads
        plain = self.at(50, 30)
        self.assertIsNone(plain.cbore)
        self.assertIsNone(plain.csink)
        self.assertEqual(self.h.callout_text([plain, plain]), "2X ⌀%.2w THRU")

    def test_countersink_in_inches(self):
        h = self.at(30, 10)
        p = App.ParamGet("User parameter:BaseApp/Preferences/Units")
        old = p.GetInt("UserSchema", 0)
        p.SetInt("UserSchema", 3)                  # US customary: values in inches
        try:
            self.assertEqual(self.h.callout_text([h]), "⌀%.3f THRU ⌵ ⌀0.488 X 90°")
        finally:
            p.SetInt("UserSchema", old)

    def test_blind_bore_with_a_drill_point_near_the_far_side(self):
        # an 8 mm bore 14 deep into an 18 mm round bar, its drill point
        # ending 1.6 mm short of the far side: blind, not THRU
        import Part
        bar = Part.makeCylinder(9, 100, App.Vector(-50, 0, 0), App.Vector(1, 0, 0))
        bore = Part.makeCylinder(4, 14, App.Vector(0, 0, -9))
        tip = Part.makeCone(4, 0, 4 * math.tan(math.radians(31)), App.Vector(0, 0, 5))
        shape = bar.cut(bore.fuse(tip))
        found = self.h.find_holes(shape)
        self.assertEqual(len(found), 1)
        self.assertFalse(found[0].through)
        self.assertAlmostEqual(found[0].depth, 14.0, places=3)

    def test_slot_ends_are_not_holes(self):
        import Part
        slot = Part.makeBox(35, 12, 30, App.Vector(35, -6, -5)) \
            .fuse(Part.makeCylinder(6, 30, App.Vector(35, 0, -5))) \
            .fuse(Part.makeCylinder(6, 30, App.Vector(70, 0, -5)))
        plate = Part.makeBox(120, 40, 20, App.Vector(0, -20, 0)).cut(slot) \
            .cut(Part.makeCylinder(3.4, 30, App.Vector(100, 0, -5)))
        found = self.h.find_holes(plate.removeSplitter())
        self.assertEqual([round(h.radius, 3) for h in found], [3.4])


class TestAsmeFrame(DocTest):
    def setUp(self):
        super().setUp()
        from DrawingKitTools import annot
        self.annot = annot
        self.page = core.create_page(self.doc, "A3", "Landscape")

    def test_asme_symbols_in_the_frame(self):
        import xml.etree.ElementTree as ET
        plain = self.annot.add_frame(self.page, (200, 200), {
            "char": "profile_surface", "tol": "0.2", "datums": ["A", "B", ""], "tsize": 3.5})
        fr = self.annot.add_frame(self.page, (200, 150), {
            "char": "profile_surface", "tol": "0.2", "mod": "RFS", "zones": ["DP", "ST"],
            "datums": ["A", "B", ""], "datum_mods": ["TR", "RFS", ""], "cf": True, "tsize": 3.5})
        ET.fromstring(fr.Symbol)
        self.assertIn(">ST<", fr.Symbol)
        self.assertIn(">CF<", fr.Symbol)
        # two Ⓢ circles (tolerance and datum B)
        self.assertEqual(fr.Symbol.count("<circle") - plain.Symbol.count("<circle"), 2)
        w_plain = float(__import__("re").search(r'width="([\d.]+)mm"', plain.Symbol).group(1))
        w_full = float(__import__("re").search(r'width="([\d.]+)mm"', fr.Symbol).group(1))
        self.assertGreater(w_full, w_plain + 10)
        self.assertEqual(list(fr.EditableTexts), ["0.2", "A", "B"])

    def test_cycle_buttons_offer_asme_modifiers(self):
        from DrawingKitTools import gdt
        self.assertEqual(gdt.MODIFIERS["RFS"], "S")


class TestTablesAndLayout(DocTest):
    def test_empty_rects_avoid_blockers(self):
        frame = (0, 0, 400, 280)
        title = (220, 0, 400, 50)
        table = (290, 50, 400, 90)
        rects = core.empty_rects(frame, [title, table], pad=0.0)
        for r in rects:
            for b in (title, table):
                self.assertFalse(r[0] < b[2] and b[0] < r[2] and r[1] < b[3] and b[1] < r[3])
        self.assertEqual(rects[0], (0, 90, 400, 280))       # biggest: above both

    def test_fit_keeps_views_off_the_parts_list(self):
        import Part
        from DrawingKitTools import drafting
        asm = self.doc.addObject("App::Part", "Assembly")
        b = self.doc.addObject("Part::Feature", "Base")
        b.Shape = Part.makeBox(100, 60, 10)
        p1 = self.doc.addObject("Part::Feature", "Pin001")
        p1.Shape = Part.makeCylinder(4, 20, App.Vector(20, 30, 10))
        p2 = self.doc.addObject("Part::Feature", "Pin002")
        p2.Shape = Part.makeCylinder(4, 20, App.Vector(80, 30, 10))
        for o in (b, p1, p2):
            asm.addObject(o)
        self.doc.recompute()
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [asm])
        self.doc.recompute()
        drafting.add_parts_list(page, g.Anchor)
        core.make_room_for_tables(page)
        self.doc.recompute()
        tb = core.table_boxes(page, pad=0.0)
        for v in core.part_views(page):
            vb = core.view_box(v)
            for t in tb:
                self.assertFalse(vb[0] < t[2] and t[0] < vb[2] and vb[1] < t[3] and t[1] < vb[3], v.Label)


class TestExport(DocTest):
    def test_sheet_names(self):
        from DrawingKitTools import export
        p1 = core.create_page(self.doc, "A4", "Landscape")
        p2 = core.create_page(self.doc, "A4", "Landscape")
        self.assertEqual(export.sheet_paths("C:/x/Part.pdf", [p1]), ["C:/x/Part.pdf"])
        self.assertEqual(export.sheet_paths("C:/x/Part.pdf", [p1, p2]),
                         ["C:/x/Part - Sheet 1.pdf", "C:/x/Part - Sheet 2.pdf"])

    def test_dxf_export_headless(self):
        import tempfile
        from DrawingKitTools import export
        page = core.create_page(self.doc, "A3", "Landscape")
        core.add_standard_views(page, [self.box], front=FRONT)
        self.doc.recompute()
        d = tempfile.mkdtemp(prefix="dk_export_")
        done = export.export_pages([page], os.path.join(d, "Box.dxf"), "dxf")
        self.assertEqual(len(done), 1)
        self.assertGreater(os.path.getsize(done[0]), 1000)
        with open(done[0], encoding="utf-8", errors="ignore") as f:
            self.assertIn("ENTITIES", f.read())

    def test_one_pdf_for_all_sheets(self):
        import json
        import tempfile
        from DrawingKitTools import export, pdfdoc, textlayer
        p1 = core.create_page(self.doc, "A3", "Landscape")
        p2 = core.create_page(self.doc, "A3", "Landscape")
        core.add_standard_views(p1, [self.box], front=FRONT)
        self.doc.recompute()
        texts = dict(p1.Template.EditableTexts)
        if "drawing_number" in texts:
            texts["drawing_number"] = "B-100"
            texts["revision_index"] = "C"
            p1.Template.EditableTexts = texts
        d = tempfile.mkdtemp(prefix="dk_pdf_")
        parts = []
        for i in range(2):
            path = os.path.join(d, "s%d.pdf" % i)
            with open(path, "wb") as f:
                f.write(qt_like_pdf("sheet %d" % (i + 1), update=(i == 1)))
            parts.append(path)
        out = os.path.join(d, "Box.pdf")
        extra = export.finish_pdf([p1, p2], parts, out, characteristics=True)
        s = pdfdoc.summary(out)
        self.assertEqual(s["pages"], 2)
        self.assertIn("DrawingKit", s["info"]["Creator"])
        if "drawing_number" in texts:
            self.assertEqual(s["info"]["DrawingNumber"], "B-100")
            self.assertIn("revision C", s["info"]["Subject"])
        inner = json.loads(s["attachments"]["Box.characteristics.json"].decode("utf-8"))
        self.assertTrue(inner["embedded"])
        self.assertEqual(len(inner["sheets"]), 2)
        nos = [it["no"] for it in inner["characteristics"]]
        self.assertEqual(nos, list(range(1, len(nos) + 1)))
        # the file beside it: the same list, tied to this PDF
        self.assertEqual(extra, [textlayer.characteristics_path(out)])
        with open(extra[0], encoding="utf-8") as f:
            side = json.load(f)
        self.assertEqual(side["pdf_sha256"], textlayer.pdf_sha256(out))
        self.assertEqual(len(side["characteristics"]), len(nos))


def qt_like_pdf(label, update=False):
    """A one-page PDF shaped like Qt's (MediaBox and Resources on the page,
    an Info dictionary), optionally with an incremental update on top that
    replaces the content, as DrawingKit's text layer does."""
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 /MediaBox [0 0 1190.55 841.89] >>",
            b"<< /Type /Page /Parent 2 0 R /Contents 4 0 R /Resources 5 0 R >>",
            None,
            b"<< /ProcSet [/PDF /Text] /Font << >> >>",
            b"<< /Producer (Qt 6) /Title (%s) >>" % label.encode()]
    body = b"0 0 1 rg 10 10 100 100 re f"
    objs[3] = b"<< /Length %d >>\nstream\n%s\nendstream" % (len(body), body)
    out = bytearray(b"%PDF-1.4\n")
    offs = []
    for i, o in enumerate(objs):
        offs.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i + 1, o)
    x = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offs)
    out += b"trailer\n<< /Size %d /Root 1 0 R /Info 6 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objs) + 1, x)
    if update:
        more = b"q 1 0 0 rg (paren 1 0 R) Tj Q"
        o7 = len(out)
        out += b"7 0 obj\n<< /Length %d >>\nstream\n%s\nendstream\nendobj\n" % (len(more), more)
        o3 = len(out)
        out += b"3 0 obj\n<< /Type /Page /Parent 2 0 R /Contents [4 0 R 7 0 R] " \
               b"/Resources 5 0 R >>\nendobj\n"
        x2 = len(out)
        out += b"xref\n3 1\n%010d 00000 n \n7 1\n%010d 00000 n \n" % (o3, o7)
        out += b"trailer\n<< /Size 8 /Root 1 0 R /Info 6 0 R /Prev %d >>\nstartxref\n%d\n%%%%EOF\n" % (
            x, x2)
    return bytes(out)


class TestRealText(unittest.TestCase):
    NOTE = ('<svg xmlns="http://www.w3.org/2000/svg" '
            'xmlns:freecad="http://www.freecad.org/wiki/index.php?title=Svg_Namespace" '
            'width="40mm" height="20mm" viewBox="0 0 40 20">'
            '<g style="fill:none;stroke:#000"><path d="M 1,1 L 5,5"/></g>'
            '<text freecad:editable="line1" style="font-size:5px;text-anchor:start" x="1" y="6.3">\n'
            '  <tspan xml:space="preserve">NOTES:</tspan>\n </text>'
            '<text freecad:editable="line2" style="font-size:5px" x="1" y="14.3">'
            '<tspan>1. DEBURR.</tspan></text>'
            '<g transform="translate(10,0)"><text x="2" y="3" style="text-anchor:middle">MID</text></g>'
            '<text x="1" y="18" dx="2">SHIFTED</text>'
            '<defs><text id="t" x="0" y="0">HIDDEN</text></defs>'
            '</svg>')

    def test_split_keeps_drawing_and_unhandled_text(self):
        from DrawingKitTools import realtext
        stripped, runs = realtext.split_svg(self.NOTE)
        self.assertEqual([r.text for r in runs], ["NOTES:", "1. DEBURR.", "MID"])
        # each line starts at its own text element's position
        self.assertEqual([(r.x, r.y) for r in runs[:2]], [(1.0, 6.3), (1.0, 14.3)])
        self.assertNotEqual(runs[0].element, runs[1].element)
        # the group's translate is carried
        self.assertEqual(runs[2].matrix[4], 10.0)
        self.assertEqual(runs[2].st.get("text-anchor"), "middle")
        self.assertIn("<path", stripped)
        self.assertNotIn("NOTES:", stripped)
        self.assertNotIn("MID", stripped)
        # what DrawingKit can't place exactly stays drawn by Qt's SVG renderer
        self.assertIn("SHIFTED", stripped)
        self.assertIn("HIDDEN", stripped)

    def test_template_field_values(self):
        from DrawingKitTools import realtext
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" '
               'xmlns:freecad="http://www.freecad.org/wiki/index.php?title=Svg_Namespace" '
               'width="10mm" height="10mm" viewBox="0 0 10 10">'
               '<text x="5" y="5" freecad:editable="title" style="text-anchor:middle">'
               '<tspan>DEFAULT</tspan></text>'
               '<text x="5" y="8" freecad:editable="part_material"><tspan>X</tspan></text></svg>')
        stripped, runs = realtext.split_svg(svg, {"title": "BRACKET", "part_material": " "})
        self.assertEqual([r.text for r in runs], ["BRACKET"])
        self.assertNotIn("<text", stripped)

    def test_transforms(self):
        from DrawingKitTools import realtext
        m = realtext.parse_transform("translate(10,5) rotate(90)")
        # (1, 0) turned a quarter, then moved
        x = m[0] * 1 + m[2] * 0 + m[4]
        y = m[1] * 1 + m[3] * 0 + m[5]
        self.assertAlmostEqual(x, 10.0)
        self.assertAlmostEqual(y, 6.0)
        m = realtext.parse_transform("rotate(-90 3 4)")
        self.assertAlmostEqual(m[0] * 3 + m[2] * 4 + m[4], 3.0)
        self.assertAlmostEqual(m[1] * 3 + m[3] * 4 + m[5], 4.0)

    def test_page_template_splits(self):
        from DrawingKitTools import realtext, templates
        for style in ("iso", "ansi"):
            svg = templates.make_svg("A3", "Landscape", style=style)
            stripped, runs = realtext.split_svg(svg, {"title": "BRACKET"})
            self.assertGreater(len(runs), 10, style)
            self.assertNotIn("<text", stripped, style)
            self.assertIn("BRACKET", [r.text for r in runs])


class TestPdfDoc(unittest.TestCase):
    def test_merge_keeps_pages_and_streams(self):
        from DrawingKitTools import pdfdoc
        a, b = qt_like_pdf("one"), qt_like_pdf("two", update=True)
        data = pdfdoc.assemble([a, b], info={"Title": "Ø 12 Bracket"},
                               custom={"DrawingNumber": "B-1", "bad key": "x"},
                               attachments=[("data.json", b'{"a": 1}', "application/json", "d")])
        pdf = pdfdoc.Pdf(data)
        pages = pdf.pages()
        self.assertEqual(len(pages), 2)
        # the inherited MediaBox moved onto each page, the parent rebuilt
        for num, _inh in pages:
            head = pdf.head(num)
            self.assertIn(b"1190.55", pdfdoc.get(head, "MediaBox"))
        # the updated sheet keeps both content streams, unchanged
        second = pdf.head(pages[1][0])
        streams = [int(n) for n in re.findall(rb"(\d+) 0 R", pdfdoc.get(second, "Contents"))]
        self.assertEqual(len(streams), 2)
        self.assertEqual(pdf.objects[streams[1]][1], b"q 1 0 0 rg (paren 1 0 R) Tj Q")
        s = pdfdoc.summary(data)
        self.assertEqual(s["info"]["Title"], "Ø 12 Bracket")
        self.assertEqual(s["info"]["DrawingNumber"], "B-1")
        self.assertNotIn("bad key", s["info"])
        self.assertEqual(s["info"]["Producer"], "Qt 6")
        self.assertEqual(s["attachments"], {"data.json": b'{"a": 1}'})

    def test_bare_colour_operator_dropped(self):
        import zlib
        from DrawingKitTools import pdfdoc
        body = b"/CSp CS\n0 0 0 SCN\n/CSp CS\nSCN\n1 w\n/CSp cs\nscn\n0 0 m 1 1 l S"
        data = zlib.compress(body)
        head, out = pdfdoc.clean_stream(
            b"<< /Filter /FlateDecode /Length %d >>" % len(data), data)
        self.assertEqual(zlib.decompress(out),
                         b"/CSp CS\n0 0 0 SCN\n/CSp CS\n1 w\n/CSp cs\n0 0 m 1 1 l S")
        self.assertEqual(pdfdoc.get(head, "Length"), b"%d" % len(out))
        # fonts and images are left alone
        font = b"<< /Length1 10 /Filter /FlateDecode /Length %d >>" % len(data)
        self.assertEqual(pdfdoc.clean_stream(font, data), (font, data))

    def test_dictionary_editing(self):
        from DrawingKitTools import pdfdoc
        d = b"<< /A [1 (x \\) y) <</B 2>>] /C <</D (q>>)>> /E 3 0 R >>"
        self.assertEqual([k for k, _v in pdfdoc.dict_items(d)], ["A", "C", "E"])
        self.assertEqual(pdfdoc.ref(pdfdoc.get(d, "E")), 3)
        d2 = pdfdoc.set_key(d, "C", None)
        self.assertIsNone(pdfdoc.get(d2, "C"))
        self.assertEqual(pdfdoc._renumber(b"<< /E 3 0 R /S (3 0 R) >>", {3: 9}),
                         b"<< /E 9 0 R /S (3 0 R) >>")


def threaded_plate(doc):
    """PartDesign body: 60 x 40 x 20 plate, two M6 holes through and one
    M8 blind (drill 15, thread 12) from the top face."""
    import Part
    body = doc.addObject("PartDesign::Body", "Body")
    sk = body.newObject("Sketcher::SketchObject", "Base")
    pts = [App.Vector(0, 0, 0), App.Vector(60, 0, 0), App.Vector(60, 40, 0), App.Vector(0, 40, 0)]
    for i in range(4):
        sk.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]))
    pad = body.newObject("PartDesign::Pad", "Pad")
    pad.Profile = sk
    pad.Length = 20
    doc.recompute()

    def hole(name, centres, size, through, depth=0, tdepth=0):
        hs = body.newObject("Sketcher::SketchObject", name + "Sketch")
        hs.Placement = App.Placement(App.Vector(0, 0, 20), App.Rotation())
        for c in centres:
            hs.addGeometry(Part.Circle(App.Vector(c[0], c[1], 0), App.Vector(0, 0, 1), 3))
        h = body.newObject("PartDesign::Hole", name)
        h.Profile = hs
        h.ThreadType = "ISOMetricProfile"
        h.Threaded = True
        doc.recompute()
        h.ThreadSize = size
        h.ThreadClass = "6H"
        if through:
            h.DepthType = "ThroughAll"
        else:
            h.DepthType = "Dimension"
            h.Depth = depth
            h.ThreadDepthType = "Dimension"
            h.ThreadDepth = tdepth
        doc.recompute()
        return h

    hole("M6Holes", [(10, 10), (50, 10)], "M6x1.0", True)
    hole("M8Hole", [(30, 28)], "M8x1.25", False, 15, 12)
    doc.recompute()
    return body


class TestThreads(DocTest):
    def test_thread_callouts(self):
        from DrawingKitTools import holes
        body = threaded_plate(self.doc)
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [body])
        self.doc.recompute()
        view = [v for v in core.part_views(page) if holes.holes_seen_end_on(v)][0]
        hs = holes.holes_seen_end_on(view)
        texts = sorted(holes.callout_text(gr) for gr in holes.group_holes(hs))
        # ISO 965-1: pitch written for coarse threads too, class after a
        # hyphen; a blind hole: the thread and its depth, then the tap drill
        self.assertEqual(texts, ["2X M6x1-6H THRU", "M8x1.25-6H ↧ 12 ⌀%.2w ↧ 15"])
        made = holes.add_callouts(page, view)
        self.doc.recompute()
        thru = [d for d in made if "THRU" in d.FormatSpec][0]
        self.assertTrue(thru.Arbitrary)

    def test_make_room_keeps_annotations_on_the_sheet_and_off_tables(self):
        from DrawingKitTools import holes, tables
        body = threaded_plate(self.doc)
        page = core.create_page(self.doc, "A4", "Landscape")
        core.add_standard_views(page, [body])
        self.doc.recompute()
        view = [v for v in core.part_views(page) if holes.holes_seen_end_on(v)][0]
        made = holes.add_callouts(page, view)
        cy = core.view_center(view)[1]
        top = core.view_box(view)[3]
        for d in made:                       # push the callouts off the top of the sheet
            d.Y = top - cy + 200.0
        tables.add_hole_table(page, view)
        self.doc.recompute()
        self.assertTrue(core.annotation_clashes(page))
        core.make_room_for_tables(page)
        for d in made:
            d.Y = min(float(d.Y), top - cy + 20.0)   # back near the view, as placed
        core.make_room_for_tables(page)
        self.assertFalse(core.annotation_clashes(page))

    def test_designations(self):
        from DrawingKitTools import holes

        class F:
            pass
        f = F()
        f.ThreadType, f.ThreadSize, f.ThreadClass = "ISOMetricFineProfile", "M8x1.0", "6H"
        self.assertEqual(holes.thread_designation(f), "M8x1-6H")
        f.ThreadType, f.ThreadSize = "ISOMetricProfile", "M5"
        self.assertEqual(holes.thread_designation(f), "M5x0.8-6H")       # ISO 261 coarse
        f.ThreadSize = "M1.6"
        self.assertEqual(holes.thread_designation(f), "M1.6x0.35-6H")
        f.ThreadType, f.ThreadSize, f.ThreadClass = "UNC", "1/4", "2B"
        self.assertEqual(holes.thread_designation(f), "1/4-20 UNC-2B")      # ASME B1.1
        f.ThreadType, f.ThreadSize, f.ThreadClass = "UNF", "#10", "3B"
        self.assertEqual(holes.thread_designation(f), "#10-32 UNF-3B")
        f.ThreadPitch = 25.4 / 13
        f.ThreadType, f.ThreadSize, f.ThreadClass = "UNC", "1/2", "2B"
        self.assertEqual(holes.thread_designation(f), "1/2-13 UNC-2B")


class TestTitleBlockDefaults(DocTest):
    def setUp(self):
        super().setUp()
        import tempfile
        from DrawingKitTools import titleblock
        self.tb = titleblock
        self.tmp = tempfile.mkdtemp()
        self.user = os.path.join(self.tmp, "mine.json")
        self.company = os.path.join(self.tmp, "company.json")
        self._saved = (titleblock.user_file, titleblock.company_file)
        titleblock.user_file = lambda: self.user
        titleblock.company_file = lambda: self.company

    def tearDown(self):
        self.tb.user_file, self.tb.company_file = self._saved
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)
        super().tearDown()

    def test_typed_scale_and_sheet_stay_until_cleared(self):
        from DrawingKitTools import fieldmap
        page = core.create_page(self.doc, "A3", "Landscape")
        sc = fieldmap.field_for(page, "scale")
        sh = fieldmap.field_for(page, "sheet_number")
        self.tb.write_by_hand(page, {sc: "AS SHOWN", sh: "SHEET A"})
        self.assertTrue(self.tb.typed(page, "scale"))
        core.set_title_block_scale(page, 0.5)
        core.renumber_sheets(self.doc, force=True)
        texts = dict(page.Template.EditableTexts)
        self.assertEqual((texts[sc], texts[sh]), ("AS SHOWN", "SHEET A"))
        core.set_title_block_scale(page, 0.5, "NTS")       # asked for in so many words
        self.assertEqual(dict(page.Template.EditableTexts)[sc], "NTS")
        self.tb.write_by_hand(page, {sc: "", sh: ""})      # cleared: DrawingKit's again
        self.assertFalse(self.tb.typed(page, "scale"))
        texts = dict(page.Template.EditableTexts)
        self.assertNotEqual(texts[sh], "")
        core.set_title_block_scale(page, 0.5)
        self.assertIn("2", dict(page.Template.EditableTexts)[sc])

    def test_default_sets(self):
        from DrawingKitTools import templates
        saved = self.tb.user_sets_dir
        self.tb.user_sets_dir = lambda: os.path.join(self.tmp, "sets")
        lay_pref = self.tb.set_for_layout, self.tb.set_set_for_layout
        prefs = {}
        self.tb.set_for_layout = lambda lk: prefs.get(lk, "")
        self.tb.set_set_for_layout = lambda lk, k: prefs.__setitem__(lk, k)
        try:
            self.tb.write_file(self.company, {"legal_owner_1": "ACME"})
            key = self.tb.save_set("Inch - Customer A", {"finish": "63 µin", "units": "INCHES",
                                                         "title": "not shared"})
            k2 = self.tb.save_set("Metric shop", {"finish": "Ra 1.6"}, company=True)
            sets = self.tb.default_sets()
            self.assertEqual(sets[key][0], "Inch - Customer A")
            self.assertEqual(sets[k2][2], "company")
            vals = self.tb.load_defaults(set_key=key)
            self.assertEqual((vals["legal_owner_1"], vals["finish"]), ("ACME", "63 µin"))
            self.assertNotIn("title", vals)
            # a layout's set: new sheets of it start with it
            page = core.create_page(self.doc, "A3", "Landscape")
            self.tb.set_set_for_layout(self.tb.layout_key(page), key)
            page2 = core.create_page(self.doc, "A3", "Landscape")
            self.assertEqual(self.tb.page_set(page2), key)
            self.assertEqual(self.tb.load_defaults(page=page2)["finish"], "63 µin")
            # chosen for one sheet: that sheet keeps it
            self.tb.set_page_set(page, k2)
            self.assertEqual(self.tb.load_defaults(page=page)["finish"], "Ra 1.6")
            self.assertTrue(self.tb.rename_set(key, "Inch - Customer B"))
            self.assertEqual(self.tb.set_name(key), "Inch - Customer B")
            self.assertTrue(self.tb.delete_set(key))
            self.assertNotIn(key, self.tb.default_sets())
            self.assertIsNotNone(templates)
        finally:
            self.tb.user_sets_dir = saved
            self.tb.set_for_layout, self.tb.set_set_for_layout = lay_pref

    def test_title_block_symbol_saved_with_a_set(self):
        from DrawingKitTools import tbsymbols, sheetcheck, annot
        saved = self.tb.user_sets_dir
        self.tb.user_sets_dir = lambda: os.path.join(self.tmp, "sets")
        try:
            page = core.create_page(self.doc, "A3", "Landscape")
            box = tbsymbols.title_box(page)
            self.assertIsNotNone(box)
            sym = tbsymbols.add_surface(page, box[2] - 20, box[1] + 5,
                                        {"process": "remove", "ra": "1.6", "lay": "",
                                         "method": "GROUND", "all_around": False})
            self.doc.recompute()
            self.assertEqual(tbsymbols.symbols(page), [sym])
            self.assertFalse([w for o, w in sheetcheck.problems(page) if o is sym])
            items = tbsymbols.save_list(page)
            self.assertEqual(len(items), 1)
            self.assertAlmostEqual(items[0]["dx"], -20.0, places=2)
            self.assertEqual(items[0]["params"]["ra"], "1.6")
            key = self.tb.save_set("Ground", {"finish": "Ra 1.6", self.tb.SYMBOLS: items})
            page2 = core.create_page(self.doc, "A3", "Landscape")
            self.assertEqual(tbsymbols.symbols(page2), [])
            self.tb.set_page_set(page2, key)
            made = tbsymbols.apply_set(page2, key)
            self.assertEqual(len(made), 1)
            a = getattr(made[0], annot.ANCHOR)
            b2 = tbsymbols.title_box(page2)
            self.assertAlmostEqual(a.x, b2[2] - 20, places=2)
            self.assertAlmostEqual(a.y, b2[1] + 5, places=2)
        finally:
            self.tb.user_sets_dir = saved

    def test_field_sizes_from_the_template(self):
        from DrawingKitTools import fieldmap
        page = core.create_page(self.doc, "A3", "Landscape")
        info = {n: (s, a) for n, _x, _y, s, a in fieldmap.svg_field_info(fieldmap._svg(page.Template))}
        self.assertIn("title", info)
        for n, (size, anchor) in info.items():
            self.assertTrue(1.0 <= size <= 12.0, (n, size))
            self.assertIn(anchor, ("start", "middle", "end"))

    def test_tab_order_reads_the_title_block(self):
        from DrawingKitTools import fieldmap
        page = core.create_page(self.doc, "A3", "Landscape")
        svg = fieldmap._svg(page.Template)
        H = core.page_size(page)[1]
        spots = [(n, x, H - y, s) for n, x, y, s, _a in fieldmap.svg_field_info(svg)
                 if not n.startswith("tolsize_")]
        lines = [(x, H - b, H - a) for x, a, b in fieldmap.svg_vertical_lines(svg)]
        order = fieldmap.reading_order(spots, lines)
        self.assertEqual(sorted(order), sorted(n for n, *_ in spots))
        # the tolerance block on the left first, then the block on the right
        # row by row: owner, scale, title, material...
        right = order[order.index("legal_owner_1"):]
        self.assertTrue(all(o in right for o in ("title", "drawing_number", "sheet_number")))
        self.assertLess(right.index("legal_owner_1"), right.index("title"))
        self.assertLess(right.index("title"), right.index("part_material"))
        self.assertLess(right.index("part_material"), right.index("drawing_number"))
        self.assertNotIn("units", right)
        # only a line running right down past every text splits
        self.assertEqual(fieldmap.reading_order(
            [("a", 0, 10, 3), ("b", 20, 10, 3), ("c", 0, 0, 3), ("d", 20, 0, 3)],
            [(10, -2, 6), (10, 6, 15)]), ["a", "b", "c", "d"])
        self.assertEqual(fieldmap.reading_order(
            [("a", 0, 10, 3), ("b", 20, 10, 3), ("c", 0, 0, 3), ("d", 20, 0, 3)],
            [(10, -2, 15)]), ["a", "c", "b", "d"])

    def test_template_with_tolerance_row(self):
        from DrawingKitTools import templates
        path = templates.template_path("A3", "Landscape", True, self.tmp, tol_row=True)
        self.assertEqual(templates.parse_name(path), ("A3", "Landscape", True))
        self.assertEqual(templates.parse_name(templates.template_path("ANSI B", "Portrait", False, self.tmp)),
                         ("ANSI B", "Portrait", False))
        _, title = core.drawing_area(path, 420, 297)
        self.assertAlmostEqual(title[3] - title[1], 45.0, places=3)   # five rows
        page = core.create_page(self.doc, "A3", "Landscape")
        page.Template.Template = path
        texts = dict(page.Template.EditableTexts)
        for k in ("units", "tol_1", "tol_2", "tol_3", "tol_angle", "finish", "title"):
            self.assertIn(k, texts)

    def test_company_then_mine_on_top(self):
        self.tb.write_file(self.company, {"legal_owner_1": "ACME", "finish": "Ra 1.6",
                                          "title": "not shared"})
        self.tb.save_user_defaults({"finish": "Ra 0.8"})
        vals = self.tb.load_defaults(asme=True, unit="in")
        self.assertEqual(vals["legal_owner_1"], "ACME")
        self.assertEqual(vals["finish"], "Ra 0.8")
        self.assertEqual(vals["tol_3"], "±.005")
        self.assertNotIn("title", vals)

    def test_new_sheet_gets_defaults_and_keeps_typed_fields(self):
        self.tb.write_file(self.company, {"legal_owner_1": "ACME", "units": "MM", "tol_1": "±.03"})
        page = core.create_page(self.doc, "A3", "Landscape")
        self.tb.set_tolerance_row(page, True)          # the older ISO layout's row
        texts = dict(page.Template.EditableTexts)
        self.assertEqual(texts["legal_owner_1"], "ACME")
        self.assertEqual(texts["tol_1"], "±.03")
        texts["legal_owner_1"] = "Typed Ltd"
        page.Template.EditableTexts = texts
        self.tb.apply_defaults(page)
        self.assertEqual(dict(page.Template.EditableTexts)["legal_owner_1"], "Typed Ltd")

    def test_tolerance_row_on_and_off_keeps_values(self):
        page = core.create_page(self.doc, "A3", "Landscape")
        self.tb.set_fields(page, {"title": "Bracket", "legal_owner_1": "ACME"})
        self.assertTrue(self.tb.set_tolerance_row(page, True))
        self.assertTrue(self.tb.has_tolerance_row(page))
        texts = dict(page.Template.EditableTexts)
        self.assertEqual((texts["title"], texts["legal_owner_1"]), ("Bracket", "ACME"))
        self.tb.set_fields(page, {"tol_1": "±.02"})
        self.assertTrue(self.tb.set_tolerance_row(page, False))
        self.assertFalse(self.tb.has_tolerance_row(page))
        self.assertEqual(dict(page.Template.EditableTexts)["title"], "Bracket")

    def test_ansi_title_block(self):
        from DrawingKitTools import templates
        path = templates.template_path("ANSI C", "Landscape", False, self.tmp, style="ansi",
                                       units="in")
        self.assertTrue(path.endswith("_ansi.svg"))
        self.assertEqual(templates.parse_name(path), ("ANSI C", "Landscape", False))
        _, title = core.drawing_area(path, *templates.page_size("ANSI C", "Landscape"))
        self.assertAlmostEqual(title[2] - title[0], templates.ANSI_W, places=3)
        self.assertAlmostEqual(title[3] - title[1], templates.ANSI_H, places=3)
        # too narrow for it side by side: the tolerance block goes on top
        narrow = templates.template_path("ANSI A", "Portrait", False, self.tmp, style="ansi",
                                         units="in")
        self.assertTrue(narrow.endswith("_ansi.svg"))
        _, title = core.drawing_area(narrow, *templates.page_size("ANSI A", "Portrait"))
        self.assertAlmostEqual(title[2] - title[0], templates.ANSI_MAIN_W, places=3)
        self.assertAlmostEqual(title[3] - title[1], 2 * templates.ANSI_H, places=3)
        page = core.create_page(self.doc, "ANSI C", "Landscape")
        self.tb.set_fields(page, {"title": "Saw guide", "legal_owner_1": "ACME"})
        self.assertTrue(self.tb.set_template_variant(page, style_="ansi", units="in"))
        texts = dict(page.Template.EditableTexts)
        for k in ("checked_by", "company_address", "title_2", "tol_4", "surface_note",
                  "edge_note", "sheet_size", "finish"):
            self.assertIn(k, texts)
        self.assertEqual(texts["title"], "Saw guide")
        self.assertEqual(texts["legal_owner_1"], "ACME")
        self.assertEqual(texts["sheet_size"], "C")
        self.assertEqual(texts["sheet_number"], "1 OF 1")
        self.assertTrue(self.tb.is_ansi(page))
        core.create_page(self.doc, "ANSI C", "Landscape")
        core.renumber_sheets(self.doc)
        self.assertEqual(dict(page.Template.EditableTexts)["sheet_number"], "1 OF 2")

    def test_ansi_gets_inch_defaults(self):
        page = core.create_page(self.doc, "ANSI B", "Landscape")
        self.tb.set_template_variant(page, style_="ansi", units="in")
        self.tb.apply_defaults(page, self.tb.load_defaults(asme=True, page=page))
        texts = dict(page.Template.EditableTexts)
        self.assertEqual(texts["tol_4"], "±.0005")
        self.assertEqual(texts["general_tolerances"], "ASME Y14.5-2018")
        self.assertIn("Y14.36", texts["surface_note"])

    def test_asme_in_millimetres(self):
        from DrawingKitTools import templates, textlayer
        # saved inch tolerances don't go on a millimetre sheet
        self.tb.save_user_defaults({"units": "INCHES", "tol_2": "±.01", "legal_owner_1": "ACME"})
        page = core.create_page(self.doc, "A3", "Landscape")
        self.tb.set_template_variant(page, style_="ansi", units="mm")
        self.assertTrue(page.Template.Template.endswith("_ansimm.svg"))
        self.assertEqual(templates.parse_units(page.Template.Template), "mm")
        self.tb.apply_defaults(page, self.tb.load_defaults(asme=True, page=page))
        texts = dict(page.Template.EditableTexts)
        self.assertEqual(texts["units"], "MILLIMETERS")
        self.assertEqual((texts["tol_0"], texts["tol_1"], texts["tol_2"]), ("±0.5", "±0.2", "±0.05"))
        self.assertNotIn("tol_3", texts)
        self.assertEqual(texts["legal_owner_1"], "ACME")
        with open(page.Template.Template, encoding="utf-8") as f:
            svg = f.read()
        self.assertIn(">X.XX<", svg)
        self.assertNotIn(">.XXX<", svg)
        g = textlayer.general_tolerances(page)
        self.assertEqual(g["unit"], "mm")
        self.assertEqual(g["linear_by_places"], {"0": "0.5", "1": "0.2", "2": "0.05"})
        # the inch sheet keeps its saved values
        page2 = core.create_page(self.doc, "ANSI B", "Landscape")
        self.tb.set_template_variant(page2, style_="ansi", units="in")
        self.tb.apply_defaults(page2, self.tb.load_defaults(asme=True, page=page2))
        self.assertEqual(dict(page2.Template.EditableTexts)["tol_2"], "±.01")

    def test_ansi_zones_and_text_sizes(self):
        from DrawingKitTools import templates, textlayer
        W, H = templates.page_size("ANSI B", "Landscape")
        xs, cols, ys, rows = templates.zone_grid(W, H, 20.0, 10.0, W - 10.0, H - 10.0)
        # ASME Y14.1: 8 x 4 equal zones, 8 at the left, D at the top
        self.assertEqual(cols, ["8", "7", "6", "5", "4", "3", "2", "1"])
        self.assertEqual(rows, ["D", "C", "B", "A"])
        self.assertAlmostEqual(xs[1] - xs[0], xs[-1] - xs[-2], places=6)
        page = core.create_page(self.doc, "ANSI B", "Landscape")
        self.tb.set_template_variant(page, style_="ansi")
        self.assertEqual(textlayer.zone(page, 25.0, H - 15.0), "D8")
        self.assertEqual(textlayer.zone(page, W - 15.0, 15.0), "A1")
        # ISO sheets keep 1, 2, 3 from the left and A, B, C from the top
        xs, cols, ys, rows = templates.zone_grid(420.0, 297.0, 20.0, 10.0, 410.0, 287.0)
        self.assertEqual((cols[0], rows[0]), ("1", "A"))
        # no title block text under 2.65 mm (7.5 pt)
        svg = templates.make_svg("ANSI B", "Landscape", False, style="ansi")
        sizes = [float(s) for s in re.findall(r"font-size:([\d.]+)px", svg)]
        self.assertGreaterEqual(min(sizes), 2.65 - 1e-9)
        self.assertIn('freecad:editable="surface_note_2"', svg)

    def test_tolerance_table_by_size(self):
        import json
        from DrawingKitTools import tables
        m = tables.iso2768("m")
        self.assertEqual(m["linear"][0], ["0.5", "3", "0.1"])
        self.assertEqual(m["linear"][-1], ["2000", "4000", "2"])
        self.assertEqual(len(tables.iso2768("f")["linear"]), 7)     # no 2000-4000 in f
        self.assertEqual(tables.iso2768("v")["linear"][0], ["3", "6", "0.5"])
        page = core.create_page(self.doc, "A3", "Landscape")
        t = tables.set_tolerance_table(page, m)
        p = json.loads(t.DrawingKitParams)
        self.assertIn("ISO 2768-m", p["title"])
        self.assertEqual(p["rows"][0], ["0.5 - 3", "±0.1"])
        self.assertIn(["ANGLES (SHORTER SIDE)", ""], p["rows"])
        self.assertIn(["UP TO 10", "±1°"], p["rows"])
        # own ranges replace it, in the same table
        own = {"preset": "", "linear": [["0", "2", "0.01"], ["2", "6", "0.02"]], "angular": []}
        t2 = tables.set_tolerance_table(page, own)
        self.assertEqual(t2.Name, t.Name)
        self.assertEqual(json.loads(t2.DrawingKitParams)["rows"],
                         [["0 - 2", "±0.01"], ["2 - 6", "±0.02"]])
        self.assertEqual(tables.tolerance_data(page)["linear"], own["linear"])
        # off the drawing area's views: it is one of the tables views keep clear of
        self.assertEqual(len(core.table_boxes(page)), 1)
        self.assertIsNone(tables.set_tolerance_table(page, None))
        self.assertIsNone(tables.tolerance_table(page))

    def test_one_tolerance_method_per_sheet(self):
        from DrawingKitTools import tables
        page = core.create_page(self.doc, "A3", "Landscape")
        self.tb.set_tolerance_row(page, True)
        self.tb.set_fields(page, {"finish": "Ra 1.6", "title": "Body"})
        self.assertEqual(self.tb.tolerance_mode(page), "places")
        tables.set_tolerance_table(page, tables.iso2768("f"))
        texts = dict(page.Template.EditableTexts)
        self.assertNotIn("tol_1", texts)                 # no X.X cells next to the table
        self.assertEqual((texts["finish"], texts["title"]), ("Ra 1.6", "Body"))
        self.assertTrue(page.Template.Template.endswith("_toltab.svg"))
        tables.set_tolerance_table(page, None)
        self.assertIn("tol_1", dict(page.Template.EditableTexts))
        # ANSI: "TOLERANCES: SEE TABLE" instead of the .X lines
        page2 = core.create_page(self.doc, "ANSI C", "Landscape")
        self.tb.set_template_variant(page2, style_="ansi", units="in")
        tables.set_tolerance_table(page2, tables.iso2768("m"))
        self.assertTrue(page2.Template.Template.endswith("_ansitab.svg"))
        self.assertNotIn("tol_3", dict(page2.Template.EditableTexts))
        self.assertTrue(self.tb.is_ansi(page2))
        with open(page2.Template.Template, encoding="utf-8") as f:
            self.assertIn("TOLERANCES: SEE TABLE", f.read())

    def test_one_tolerance_for_all_angles(self):
        import json
        from DrawingKitTools import tables
        page = core.create_page(self.doc, "A3", "Landscape")
        d = {"preset": "", "linear": [["0", "6", "0.02"]], "angular": [], "angle_all": "1°"}
        t = tables.set_tolerance_table(page, d)
        rows = json.loads(t.DrawingKitParams)["rows"]
        self.assertEqual(rows, [["0 - 6", "±0.02"], ["ANGLES", "±1°"]])
        self.assertEqual(tables.tolerance_data(page)["angle_all"], "1°")
        # only an angle tolerance is still a table
        t = tables.set_tolerance_table(page, {"preset": "", "linear": [], "angular": [],
                                              "angle_all": "0°30'"})
        self.assertEqual(json.loads(t.DrawingKitParams)["rows"], [["ANGLES", "±0°30'"]])
        # kept with the defaults
        self.tb.save_user_defaults({self.tb.TOL_TABLE: d})
        self.assertEqual(self.tb.load_defaults(asme=False)[self.tb.TOL_TABLE]["angle_all"], "1°")

    def test_saved_tolerance_table_goes_in_the_iso_block(self):
        from DrawingKitTools import blocks, tables
        own = {"preset": "ACME STD-12", "linear": [["0", "2", "0.01"], ["2", "6", "0.02"]],
               "angular": []}
        self.tb.save_user_defaults({"units": "MM", self.tb.TOL_TABLE: own})
        self.assertEqual(self.tb.load_defaults(asme=False)[self.tb.TOL_TABLE]["preset"], "ACME STD-12")
        page = core.create_page(self.doc, "A3", "Landscape", style=blocks.METRIC)
        self.assertIsNone(tables.tolerance_table(page))
        lin = self.tb.block_tolerance_data(page)["linear"]
        self.assertEqual([r[2].lstrip("±") for r in lin[:2]], ["0.01", "0.02"])
        # a block without rows for them: no table on the sheet by itself
        for style in ("iso", "ansi"):
            page = core.create_page(self.doc, "A3", "Landscape", style=style)
            self.assertIsNone(tables.tolerance_table(page))

    def test_saved_defaults_suit_the_sheet(self):
        # blanks saved from a form don't blank DrawingKit's values; an ISO
        # tolerance standard doesn't go on an ASME sheet, nor mm on inches
        self.tb.save_user_defaults({"legal_owner_1": "ACME", "general_tolerances": "ISO 2768-f",
                                    "units": "MM", "tol_1": "", "finish": ""})
        v = self.tb.load_defaults(asme=True, unit="mm")
        self.assertEqual((v["legal_owner_1"], v["general_tolerances"], v["tol_1"], v["finish"]),
                         ("ACME", "ASME Y14.5-2018", "±0.2", "Ra 3.2"))
        v = self.tb.load_defaults(asme=False, unit="mm")
        self.assertEqual(v["general_tolerances"], "ISO 2768-f")
        self.tb.save_user_defaults({"units": "MM", "tol_2": "±0.1"})
        self.assertEqual(self.tb.load_defaults(asme=True, unit="in")["tol_2"], "±.01")
        self.assertEqual(self.tb.load_defaults(asme=True, unit="mm")["tol_2"], "±0.1")

    def test_fields_in_order(self):
        page = core.create_page(self.doc, "A3", "Landscape")
        keys = [k for k, _, _ in self.tb.fields(page)]
        self.assertEqual(keys[0], "title")
        self.assertIn("general_tolerances", keys)


class TestDimensionPreview(unittest.TestCase):
    def setUp(self):
        from DrawingKitTools import smartdim
        self.sd = smartdim
        self.E = smartdim.Ent

    def lines(self, shapes):
        return [pts for kind, pts in shapes if kind == "line"]

    def tips(self, shapes):
        return [pts[0] for kind, pts in shapes if kind == "fill"]

    def test_horizontal_length_follows_the_mouse(self):
        line = self.E("line", 1, [(0.0, 0.0), (10.0, 0.0)])
        sh = self.sd.preview_shapes([line], (4.0, 6.0), 1.0)
        tips = sorted(self.tips(sh))
        self.assertEqual(len(tips), 2)
        for (x, y), want in zip(tips, [(0.0, 6.0), (10.0, 6.0)]):
            self.assertAlmostEqual(x, want[0])
            self.assertAlmostEqual(y, want[1])
        # two extension lines, from just off the part past the dimension line
        ext = [l for l in self.lines(sh) if abs(l[0][0] - l[1][0]) < 1e-9]
        self.assertEqual(len(ext), 2)
        self.assertAlmostEqual(min(p[1] for p in ext[0]), 1.5)
        self.assertAlmostEqual(max(p[1] for p in ext[0]), 8.0)

    def test_mouse_past_the_end_stretches_the_line(self):
        a = self.E("vertex", 1, [(0.0, 0.0)])
        b = self.E("vertex", 2, [(10.0, 10.0)])
        sh = self.sd.preview_shapes([a, b], (25.0, 5.0), 1.0)   # right: vertical
        dim = [l for l in self.lines(sh) if abs(l[0][0] - 25.0) < 1e-9 and abs(l[1][0] - 25.0) < 1e-9]
        self.assertEqual(len(dim), 1)
        ys = sorted(p[1] for p in dim[0])
        self.assertAlmostEqual(ys[0], 0.0)
        self.assertAlmostEqual(ys[1], 10.0)

    def test_diameter_and_angle(self):
        c = self.E("circle", 1, [(0.0, 0.0)], radius=5.0)
        sh = self.sd.preview_shapes([c], (3.0, 0.0), 2.0)            # inside: across
        self.assertEqual(len(self.tips(sh)), 2)
        sh = self.sd.preview_shapes([c], (20.0, 0.0), 2.0)           # outside: leader
        self.assertEqual(len(self.tips(sh)), 1)
        self.assertTrue(any(abs(l[-1][0] - 20.0) < 1e-9 for l in self.lines(sh)))   # leader
        shoulder = [l for l in self.lines(sh) if abs(l[0][1] - l[-1][1]) < 1e-9 and l[0][0] >= 20.0 - 1e-9]
        self.assertTrue(shoulder)                                    # then horizontal
        l1 = self.E("line", 1, [(0.0, 0.0), (10.0, 0.0)])
        l2 = self.E("line", 2, [(0.0, 0.0), (0.0, 10.0)])
        sh = self.sd.preview_shapes([l1, l2], (5.0, 5.0), 1.0)
        arc = max(self.lines(sh), key=len)
        for p in arc:
            self.assertAlmostEqual(math.hypot(*p), math.hypot(5.0, 5.0), places=6)


class TestAlternatePosition(DocTest):
    def setUp(self):
        super().setUp()
        import Part
        from DrawingKitTools import phantom
        self.ph = phantom
        self.base = self.doc.addObject("Part::Feature", "Base")
        self.base.Shape = Part.makeBox(100, 40, 10)
        self.arm = self.doc.addObject("Part::Feature", "Arm")
        self.arm.Shape = Part.makeBox(40, 8, 6, App.Vector(60, 16, 10))
        self.asm = self.doc.addObject("App::Part", "Assembly")
        self.asm.addObjects([self.base, self.arm])
        self.doc.recompute()
        self.page = core.create_page(self.doc, "A3", "Landscape")
        self.g = core.add_standard_views(self.page, [self.asm],
                                         front=core.STANDARD_DIRECTIONS["Top"])
        self.doc.recompute()
        self.v = self.g.Anchor

    def test_turning(self):
        (p,), = self.ph.moved([[(10.0, 0.0)]], (0.0, 0.0), 90.0)
        self.assertAlmostEqual(p[0], 0.0)
        self.assertAlmostEqual(p[1], 10.0)
        (p,), = self.ph.moved([[(10.0, 0.0)]], (5.0, 0.0), 180.0, (1.0, 2.0))
        self.assertAlmostEqual(p[0], 1.0)
        self.assertAlmostEqual(p[1], 2.0)

    def test_outline_is_the_part_as_the_view_sees_it(self):
        polys = self.ph.outline(self.v, self.arm)
        xs = [x for poly in polys for x, _ in poly]
        ys = [y for poly in polys for _, y in poly]
        bb = self.arm.Shape.BoundBox
        lo = core.model_to_local(self.v, App.Vector(bb.XMin, bb.YMin, bb.ZMax))
        hi = core.model_to_local(self.v, App.Vector(bb.XMax, bb.YMax, bb.ZMax))
        self.assertAlmostEqual(min(xs), min(lo[0], hi[0]), places=4)
        self.assertAlmostEqual(max(xs), max(lo[0], hi[0]), places=4)
        self.assertAlmostEqual(min(ys), min(lo[1], hi[1]), places=4)
        self.assertAlmostEqual(max(ys), max(lo[1], hi[1]), places=4)

    def test_add_refresh_remove(self):
        pivot = core.model_to_local(self.v, App.Vector(64, 20, 13))
        n = self.ph.add(self.v, self.arm, 30.0, pivot)
        self.assertGreaterEqual(n, 4)
        items = self.ph.entries(self.v)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["part"], "Arm")
        for tag in items[0]["tags"]:
            self.assertIsNotNone(self.v.getCosmeticEdge(tag))
        # the model changes: drawn again, same number of lines
        self.arm.Shape = self.arm.Shape.copy()
        self.assertEqual(self.ph.refresh(self.v), n)
        old = self.ph.entries(self.v)[0]["tags"]
        self.assertEqual(self.ph.remove(self.v), 1)
        self.assertEqual(self.ph.entries(self.v), [])
        for tag in old:
            with self.assertRaises(Exception):     # TechDraw: "edge ... not found"
                self.v.getCosmeticEdge(tag)
        with self.assertRaises(ValueError):
            self.ph.add(self.v, self.arm, 0.0, pivot)


class TestShadedView(DocTest):
    def test_frame_matches_techdraw_iso(self):
        from DrawingKitTools import shaded
        d, x = core.STANDARD_DIRECTIONS["FrontTopRight"]
        dd, right, up = shaded.view_frame(d, x)
        self.assertAlmostEqual(right.dot(App.Vector(1, 1, 0).normalize()), 1.0, places=9)
        self.assertGreater(up.z, 0.5)                       # up is up the model
        self.assertAlmostEqual(right.cross(up).dot(dd), 1.0, places=9)

    def test_triangles_lit_and_sorted(self):
        import Part
        from DrawingKitTools import shaded
        a = self.doc.addObject("Part::Feature", "A")
        a.Shape = Part.makeBox(20, 20, 20)
        b = self.doc.addObject("Part::Feature", "B")
        b.Shape = Part.makeBox(10, 10, 10, App.Vector(30, 0, 0))
        self.doc.recompute()
        d, x = core.STANDARD_DIRECTIONS["FrontTopRight"]
        dd, right, up = shaded.view_frame(d, x)
        tris = shaded.triangles([a, b], dd, right, up)
        self.assertGreater(len(tris), 12)
        depths = [t[0] for t in tris]
        self.assertEqual(depths, sorted(depths))           # far first
        # three faces of a cube face the iso viewer: three different shades
        shades = {round(t[2][0], 3) for t in tris if t[0] > 0}
        self.assertGreaterEqual(len(shades), 3)
        polys = shaded.edges([a, b], dd, right, up, 50.0)
        self.assertGreaterEqual(len(polys), 9 + 9)         # 9 visible edges per box


class TestTitleBlockDesigns(DocTest):
    """Title blocks of your own: cells, logo, tolerances by size in the block."""

    def setUp(self):
        super().setUp()
        import shutil
        import tempfile
        from DrawingKitTools import blocks, templates, titleblock
        self.blocks, self.templates, self.tb = blocks, templates, titleblock
        self.tmp = tempfile.mkdtemp()
        self._saved = (blocks.user_dir, templates.template_dir, titleblock.user_file)
        blocks.user_dir = lambda: os.path.join(self.tmp, "TitleBlocks")
        templates.template_dir = lambda: os.path.join(self.tmp, "Templates")
        titleblock.user_file = lambda: os.path.join(self.tmp, "mine.json")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def tearDown(self):
        self.blocks.user_dir, self.templates.template_dir, self.tb.user_file = self._saved
        super().tearDown()

    def test_split_merge_and_move_lines(self):
        b = self.blocks
        d = b.new_design("T", 100, 40)
        left, right = b.split(d, 0, "h")
        self.assertAlmostEqual(d["cells"][right]["x"], 50.0)
        top, bottom = b.split(d, right, "v")
        self.assertAlmostEqual(d["cells"][bottom]["y"], 20.0)
        # moving the middle line moves both right-hand cells with it
        b.move_edge(d, left, "right", 60.0)
        self.assertAlmostEqual(d["cells"][left]["w"], 60.0)
        self.assertTrue(all(abs(d["cells"][i]["x"] - 60.0) < 1e-9 for i in (top, bottom)))
        self.assertTrue(all(abs(d["cells"][i]["w"] - 40.0) < 1e-9 for i in (top, bottom)))
        # can't squash a cell to nothing, and the outline doesn't move
        self.assertAlmostEqual(b.move_edge(d, left, "right", 99.9), 100 - b.MIN_CELL)
        self.assertAlmostEqual(b.move_edge(d, left, "left", 10.0), 0.0)
        b.move_edge(d, left, "right", 60.0)
        i = b.merge(d, top, "below")
        self.assertAlmostEqual(d["cells"][i]["h"], 40.0)
        self.assertEqual(len(d["cells"]), 2)
        with self.assertRaises(ValueError):
            b.merge(d, i, "right")                 # nothing to the right
        self.assertEqual(b.problems(d), [])
        b.resize(d, 200, 50)
        self.assertAlmostEqual(d["cells"][i]["x"], 120.0)
        self.assertAlmostEqual(d["cells"][i]["h"], 50.0)

    def test_rows_and_columns_across_the_block(self):
        b = self.blocks
        # left: one tall cell; right: three rows of 10 (the middle one split)
        d = b.new_design("T", 100, 30)
        left, right = b.split(d, 0, "h")
        r1, r2, r3 = b.split(d, right, "v", 3)
        mid_a, mid_b = b.split(d, r2, "h")
        n = len(d["cells"])
        new = b.insert_band(d, mid_b, "row", "after", 6.0)
        self.assertAlmostEqual(d["height"], 36.0)
        self.assertEqual(len(new), 2)                     # cut under the split cell's line
        self.assertEqual(sorted((round(d["cells"][j]["x"], 6), round(d["cells"][j]["w"], 6))
                                for j in new), [(50.0, 25.0), (75.0, 25.0)])
        self.assertTrue(all(abs(d["cells"][j]["y"] - 20.0) < 1e-9 for j in new))
        self.assertAlmostEqual(d["cells"][left]["h"], 36.0)   # runs through: longer
        self.assertAlmostEqual(d["cells"][r3]["y"], 26.0)      # below: moved down
        self.assertEqual(b.problems(d), [])
        # deleting that row puts it back
        self.assertAlmostEqual(b.delete_band(d, new[0], "row"), 6.0)
        self.assertEqual(len(d["cells"]), n)
        self.assertAlmostEqual(d["height"], 30.0)
        self.assertAlmostEqual(d["cells"][left]["h"], 30.0)
        self.assertEqual(b.problems(d), [])
        # a column left of the right-hand cells, as wide as the picked cell
        new = b.insert_band(d, r1, "column", "before")
        self.assertAlmostEqual(d["width"], 150.0)
        self.assertEqual(len(new), 3)                     # one per row it meets
        self.assertAlmostEqual(d["cells"][left]["w"], 50.0)    # left of it: untouched
        self.assertEqual(b.problems(d), [])
        # the middle row: its split cells make a band of exactly that row
        self.assertEqual(b.band_of(d, mid_a, "row"), (10.0, 20.0))
        b.delete_band(d, mid_a, "row")
        self.assertAlmostEqual(d["height"], 20.0)
        self.assertEqual(b.problems(d), [])
        # a row that is the whole block (the left column's only cell) can't go
        with self.assertRaises(ValueError):
            b.delete_band(d, left, "row")
        # deleting the left column
        b.delete_band(d, left, "column")
        self.assertAlmostEqual(d["width"], 100.0)
        self.assertEqual(b.problems(d), [])

    def test_asme_preset(self):
        b, t = self.blocks, self.templates
        d = b.clean(b.preset_asme())
        self.assertAlmostEqual(d["width"], t.ANSI_W)
        self.assertAlmostEqual(d["height"], t.ANSI_H)
        self.assertEqual(b.problems(d), [])
        names = b.field_names(d)
        for f in ("legal_owner_1", "title", "drawing_number", "revision_index", "sheet_number",
                  "part_material", "creator", "checked_by", "approval_person", "scale",
                  "sheet_size", "general_tolerances", "units", "tol_1", "tol_4", "tol_angle",
                  "surface_note", "surface_note_2", "edge_note"):
            self.assertIn(f, names)
        self.assertIn("projection", [c["kind"] for c in d["cells"]])
        self.assertIn("Copy of DrawingKit ASME", dict(b.PRESETS))
        s = b.svg(d, 0, 0, "C")
        self.assertIn('freecad:editable="drawing_number"', s)
        # the notes area is open: no line between two tolerance rows, but the line
        # between the notes and the main area stays
        tol1 = [c for c in d["cells"] if c["field"] == "tol_1"][0]
        lines = b.inner_lines(d)
        self.assertFalse(any(not v and abs(y - tol1["y"]) < 1e-6 and x < t.ANSI_TOL_W - 1
                             for x, y, _l, v in lines))
        self.assertTrue(any(v and abs(x - t.ANSI_TOL_W) < 1e-6 and y < tol1["y"] < y + ln
                            for x, y, ln, v in lines))

    def test_cell_border_sides(self):
        b = self.blocks
        d = b.new_design("T", 90, 30)
        b.split(d, 0, "h", 3)                 # three columns of 30
        cells = sorted(d["cells"], key=lambda c: c["x"])
        full = b.inner_lines(d)
        self.assertEqual(sorted(full), [(30.0, 0.0, 30.0, True), (60.0, 0.0, 30.0, True)])
        cells[0]["border"] = "ltb"            # no right border: the line at 30 goes
        self.assertEqual(b.inner_lines(d), [(60.0, 0.0, 30.0, True)])
        cells[0]["border"] = "ltrb"
        cells[2]["border"] = "trb"            # no left border on the last: line at 60 goes
        self.assertEqual(b.inner_lines(d), [(30.0, 0.0, 30.0, True)])
        cells[1]["border"] = ""               # no border at all: both go
        cells[2]["border"] = "ltrb"
        self.assertEqual(b.inner_lines(d), [])
        # a taller neighbour without its right side only cuts the part they share
        d = b.new_design("T", 60, 30)
        b.split(d, 0, "h")
        right = [c for c in d["cells"] if c["x"] > 1][0]
        b.split(d, d["cells"].index(right), "v")   # right column cut into top and bottom
        left = [c for c in d["cells"] if c["x"] < 1][0]
        left["border"] = "ltb"
        lines = b.inner_lines(d)
        self.assertNotIn((30.0, 0.0, 15.0, True), lines)
        self.assertNotIn((30.0, 15.0, 15.0, True), lines)
        left["border"] = "ltrb"
        top_right = [c for c in d["cells"] if c["x"] > 1 and c["y"] < 1][0]
        top_right["border"] = "trb"
        lines = b.inner_lines(d)
        self.assertIn((30.0, 15.0, 15.0, True), lines)
        self.assertNotIn((30.0, 0.0, 15.0, True), lines)
        # it survives clean() (save and load); old designs: True all, False none
        self.assertEqual(b.clean(d)["cells"][d["cells"].index(top_right)]["border"], "trb")
        old = {"width": 50, "height": 20, "cells": [{"x": 0, "y": 0, "w": 50, "h": 20}]}
        self.assertEqual(b.clean(old)["cells"][0]["border"], "ltrb")
        self.assertEqual(b.sides(False), "")
        self.assertEqual(b.sides("btl"), "ltb")

    def test_several_cells(self):
        b = self.blocks
        d = b.new_design("T", 90, 20)
        d["cells"] = [b.cell(x, y, 30, 10) for y in (0, 10) for x in (0, 30, 60)]
        at = lambda x, y: b.cell_at(d, x, y)      # 6 cells of 30 x 10
        # the four on the left make a rectangle: one cell, keeping the kept one's contents
        d["cells"][at(35, 15)].update(kind="field", field="title")
        keep = at(35, 15)
        j = b.merge_cells(d, [at(5, 5), at(35, 5), at(5, 15), keep], keep)
        c = d["cells"][j]
        self.assertEqual((c["x"], c["y"], c["w"], c["h"], c["field"]), (0, 0, 60, 20, "title"))
        self.assertEqual(len(d["cells"]), 3)
        self.assertEqual(b.problems(d), [])
        # an L shape is refused and changes nothing
        d = b.new_design("T", 60, 20)
        d["cells"] = [b.cell(x, y, 30, 10) for y in (0, 10) for x in (0, 30)]
        before = b.copy_of(d)
        with self.assertRaises(ValueError):
            b.merge_cells(d, [b.cell_at(d, 5, 5), b.cell_at(d, 35, 5), b.cell_at(d, 35, 15)], 0)
        self.assertEqual(d, before)
        with self.assertRaises(ValueError):
            b.merge_cells(d, [0], 0)
        # no lines between the picked cells: the two on top open to each other, the
        # line under them and the outer lines stay
        top = [b.cell_at(d, 5, 5), b.cell_at(d, 35, 5)]
        b.open_between(d, top)
        lines = b.inner_lines(d)
        self.assertNotIn((30.0, 0.0, 10.0, True), lines)
        self.assertIn((30.0, 10.0, 10.0, True), lines)
        self.assertTrue(any(not v and y == 10.0 for x, y, _l, v in lines))
        self.assertEqual(d["cells"][top[0]]["border"], "ltb")
        self.assertEqual(d["cells"][top[1]]["border"], "trb")

    def test_import_svg_title_block(self):
        from DrawingKitTools import blockimport as BI
        b = self.blocks
        # A4 landscape: frame, a 100 x 30 block in the corner with a caption over a
        # field, a caption beside a field, a fixed text, an open area holding two
        # fields, an icon (closed square) in a cell and a stray tick mark
        svg = '''<svg xmlns="http://www.w3.org/2000/svg"
          xmlns:freecad="http://www.freecad.org/wiki/index.php?title=Svg_Namespace"
          width="297mm" height="210mm" viewBox="0 0 297 210">
          <rect x="20" y="10" width="267" height="190" style="fill:none;stroke:#000"/>
          <g transform="translate(187,170)" style="stroke:#000;fill:none">
            <path d="M 0,0 H 100 M 0,0 V 30 M 0,10 H 100 M 50,0 V 30 M 50,20 H 100"/>
            <line x1="75" y1="20" x2="75" y2="30"/>
            <rect x="5" y="22" width="3" height="3"/>
            <path d="M 30,25 h 1"/>
          </g>
          <g style="font-size:3px">
            <text x="188" y="173">Title</text>
            <text x="188" y="178.5" freecad:editable="title" style="font-size:4.5px">PART</text>
            <text x="238" y="176" text-anchor="middle">ACME LTD</text>
            <text x="188" y="185" freecad:editable="line_1">first</text>
            <text x="188" y="194" freecad:editable="line_2">second</text>
            <text x="238" y="186">Drawn:</text>
            <text x="252" y="186" freecad:editable="drawn by">JS</text>
            <text x="238" y="196">Scale</text>
            <text x="270" y="196" freecad:editable="scale" text-anchor="middle">1:1</text>
          </g>
        </svg>'''
        d, notes, box = BI.import_svg(svg)
        self.assertEqual([round(v, 3) for v in box], [187.0, 170.0, 287.0, 200.0])
        self.assertEqual((d["width"], d["height"]), (100.0, 30.0))
        self.assertEqual(b.problems(d), [])
        by = {c["field"] or c["text"]: c for c in d["cells"]}
        self.assertEqual(by["title"]["label"], "Title")              # caption over it
        self.assertAlmostEqual(by["title"]["size"], 4.5)
        self.assertEqual((by["title"]["w"], by["title"]["h"]), (50.0, 10.0))
        self.assertEqual(by["ACME LTD"]["kind"], "text")
        self.assertEqual(by["ACME LTD"]["align"], "centre")
        self.assertEqual(by["drawn_by"]["kind"], "field")              # name made valid
        self.assertEqual(by["Drawn:"]["kind"], "text")                 # beside its field
        self.assertAlmostEqual(by["Drawn:"]["y"], by["drawn_by"]["y"])
        self.assertLess(by["Drawn:"]["x"], by["drawn_by"]["x"])
        self.assertEqual(by["scale"]["align"], "centre")
        # the open area with two fields: cut in two with no line between them
        top, low = by["line_1"], by["line_2"]
        self.assertAlmostEqual(top["y"] + top["h"], low["y"])
        self.assertNotIn("b", top["border"])
        self.assertFalse(any(not v and abs(y - low["y"]) < 1e-6 and x < 50
                             for x, y, _l, v in b.inner_lines(d)))
        # the icon and the stray tick did not make cells
        self.assertFalse(any(c["w"] < 4 and c["h"] < 4 for c in d["cells"]))
        self.assertTrue(notes)                                         # the icon is mentioned
        self.assertEqual(len(d["cells"]), 8)
        with self.assertRaises(BI.ImportError_):
            BI.import_svg('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 297 210" '
                          'width="297mm" height="210mm"/>')

    def test_import_freecad_templates(self):
        from DrawingKitTools import blockimport as BI, core
        b = self.blocks
        base = core.template_dir()
        # the ISO block's top row (material, tolerances, scale) has no line over it: the
        # top goes just over its texts
        for rel, size, fields in (("ISO/A3_Landscape_ISO5457_advanced.svg", (180, 61.4), 20),
                                  ("ASME/ANSIB_Landscape.svg", (146.3, 47.9), 15),
                                  ("ASME/ANSIC_Landscape.svg", (153.6, 49.7), 22)):
            path = os.path.join(base, rel)
            if not os.path.isfile(path):
                continue
            d, _notes = BI.design_from_file(path)
            self.assertEqual(b.problems(d), [], rel)
            self.assertAlmostEqual(d["width"], size[0], delta=0.2, msg=rel)
            self.assertAlmostEqual(d["height"], size[1], delta=0.2, msg=rel)
            self.assertEqual(sum(1 for c in d["cells"] if c["kind"] == "field"), fields, rel)
            self.assertIn('freecad:editable', b.svg(d, 0, 0))
            if rel.startswith("ASME/ANSIB"):
                self.assertEqual(sum(1 for c in d["cells"] if c["kind"] == "projection"), 1)
            # the little view icons on the ANSI C sheet don't cut the cell into bits
            self.assertEqual([c for c in d["cells"] if min(c["w"], c["h"]) < 3], [], rel)
        # a projection symbol (two circles drawn as arcs, centre lines from wall to wall)
        svg = '''<svg xmlns="http://www.w3.org/2000/svg"
          xmlns:freecad="http://www.freecad.org/wiki/index.php?title=Svg_Namespace"
          width="297mm" height="210mm" viewBox="0 0 297 210">
          <g style="stroke:#000;fill:none">
            <rect x="20" y="10" width="267" height="190"/>
            <path d="M 187,180 H 287 M 187,180 V 200 M 237,180 V 200 M 270,180 V 200"/>
            <path d="m 258,190 a 4,4 0 1 0 -8,0 4,4 0 1 0 8,0 z"/>
            <path d="m 256,190 a 2,2 0 1 0 -4,0 2,2 0 1 0 4,0 z"/>
            <path d="M 254,180 V 200"/>
          </g>
          <text x="190" y="190" freecad:editable="title">T</text>
          <text x="272" y="190">SIZE</text>
        </svg>'''
        d, _notes = BI.design_from_svg(svg)
        self.assertEqual([c["kind"] for c in sorted(d["cells"], key=lambda c: c["x"])],
                         ["field", "projection", "text"])
        # a small square standing alone in a cell is an icon and is left out; small
        # boxes that meet the cell's lines are cells
        svg = '''<svg xmlns="http://www.w3.org/2000/svg"
          xmlns:freecad="http://www.freecad.org/wiki/index.php?title=Svg_Namespace"
          width="297mm" height="210mm" viewBox="0 0 297 210">
          <g style="stroke:#000;fill:none">
            <rect x="20" y="10" width="267" height="190"/>
            <path d="M 187,180 H 287 M 187,180 V 200 M 237,180 V 200"/>
            <rect x="237.3" y="190" width="4" height="4"/>
            <rect x="275" y="180" width="4" height="4"/>
            <rect x="279" y="180" width="4" height="4"/>
          </g>
          <text x="190" y="190" freecad:editable="title">T</text>
          <text x="250" y="198">NOTE</text>
        </svg>'''
        d, _notes = BI.design_from_svg(svg)
        small = sorted((c["x"], c["w"]) for c in d["cells"] if c["w"] < 5)
        self.assertEqual(small, [(88, 4), (92, 4), (96, 4)])
        self.assertEqual(b.problems(d), [])

    def test_problems_found(self):
        b = self.blocks
        d = b.new_design("T", 100, 20)
        b.split(d, 0, "h")
        for c in d["cells"]:
            c.update(kind="field", field="title")
        self.assertTrue(any("same field" in p for p in b.problems(d)))
        d["cells"].pop()
        self.assertTrue(any("don't fill" in p for p in b.problems(d)))

    def test_tolerance_rows_from_a_saved_table(self):
        from DrawingKitTools import tables
        v = self.blocks.tolerance_values(dict(tables.iso2768("m"), angle_all="1°"), 6)
        self.assertEqual(v["tolsize_r1"], "0.5-6")         # 0.5-3 and 3-6 are both ±0.1
        self.assertEqual(v["tolsize_t1"], "±0.1")
        self.assertEqual((v["tolsize_r5"], v["tolsize_t5"]), (">400", "±0.8"))   # the rest
        self.assertEqual((v["tolsize_r6"], v["tolsize_t6"]), ("∠", "±1°"))
        v = self.blocks.tolerance_values(tables.iso2768("m"), 5)      # the metric block
        self.assertEqual([(v["tolsize_r%d" % i], v["tolsize_t%d" % i]) for i in range(1, 6)],
                         [("0.5-6", "±0.1"), ("6-30", "±0.2"), ("30-120", "±0.3"),
                          (">120", "±0.5"), ("∠", "±1°")])

    def test_svg_has_fields_logo_and_upright_text(self):
        b = self.blocks
        d = b.preset_size_table()
        png = os.path.join(self.tmp, "logo.png")
        import base64
        with open(png, "wb") as f:     # 1 x 1 PNG
            f.write(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="))
        logo = [c for c in d["cells"] if c["kind"] == "logo"][0]
        b.load_image(logo, png)
        self.assertEqual(b.image_size(logo), (1, 1))
        s = b.svg(d, 0, 0, "A3")
        for name in ("title", "drawing_number", "sheet_number", "tolsize_r1", "tolsize_t6"):
            self.assertIn('freecad:editable="%s"' % name, s)
        self.assertIn('freecad:autofill="date"', s)
        self.assertIn("data:image/png;base64,", s)
        self.assertIn("rotate(-90", s)                       # CONFIDENTIAL runs upwards
        self.assertEqual(b.problems(d), [])

    def test_saved_design_becomes_the_sheet_template(self):
        from DrawingKitTools import tables
        b, t, tb = self.blocks, self.templates, self.tb
        d = b.preset_size_table()
        d["name"] = "Shop block"
        b.save(d)
        self.assertIn("Shop-block", b.designs())
        path = t.template_path("A3", "Landscape", True, self.tmp, style="custom:Shop-block")
        self.assertTrue(path.endswith("_c-Shop-block.svg"))
        self.assertEqual(t.parse_name(path), ("A3", "Landscape", True))
        self.assertEqual(t.parse_style(path), "custom:Shop-block")
        _, title = core.drawing_area(path, 420, 297)
        self.assertAlmostEqual(title[2] - title[0], 200.0, places=3)
        self.assertAlmostEqual(title[3] - title[1], 50.0, places=3)
        # a sheet with a size table on it switches to the block: the rows move in
        page = core.create_page(self.doc, "A3", "Landscape")
        tables.set_tolerance_table(page, dict(tables.iso2768("m"), angle_all="1°"))
        self.assertIsNotNone(tables.tolerance_table(page))
        self.assertTrue(tb.set_template_variant(page, style_="custom:Shop-block"))
        self.assertEqual(tb.page_style(page), "custom:Shop-block")
        self.assertFalse(tb.is_ansi(page))
        self.assertEqual(tb.block_tolerance_rows(page), 6)
        self.assertIsNone(tables.tolerance_table(page))
        texts = dict(page.Template.EditableTexts)
        self.assertEqual(texts["tolsize_t2"], "±0.2")
        self.assertTrue(texts["sheet_number"].endswith("OF 1"))
        data = tb.block_tolerance_data(page)
        self.assertEqual(data["linear"][0], ["0.5", "6", "±0.1"])
        self.assertEqual(data["angle_all"], "±1°")
        # saved again with a new caption: the open sheet follows, keeping its values
        tb.set_fields(page, {"drawing_number": "D-77"})
        d["cells"][1]["label"] = "GENERAL TOL."
        b.save(d)
        self.assertEqual(tb.refresh_design("Shop-block"), [page])
        with open(page.Template.Template, encoding="utf-8") as f:
            self.assertIn("GENERAL TOL.", f.read())
        self.assertEqual(dict(page.Template.EditableTexts)["drawing_number"], "D-77")
        # to the older ISO block: no table turns up on the sheet by itself
        self.assertTrue(tb.set_template_variant(page, style_="iso"))
        self.assertIsNone(tables.tolerance_table(page))
        # a design too big for the sheet isn't used
        d["width"], d["name"] = 400.0, "Huge"
        b.save(d)
        self.assertFalse(t.fits("custom:Huge", "A4", "Portrait"))
        self.assertNotIn("_c-", os.path.basename(
            t.template_path("A4", "Portrait", True, self.tmp, style="custom:Huge")))

    def test_notes_block_lines_and_surface_finish(self):
        b, t, tb = self.blocks, self.templates, self.tb
        d = b.preset_notes()
        self.assertEqual(b.problems(d), [])
        names = b.field_names(d)
        for n in ("tolerance_notes", "tolerance_notes_7", "edge_note_2", "specification_2",
                  "surface_finish", "surface_finish_note", "hardness", "approved_date"):
            self.assertIn(n, names)
        s = b.svg(d, 0, 0, "B")
        self.assertIn('freecad:editable="tolerance_notes_4"', s)
        self.assertIn(">ANGLES  ±.5°<", s)
        self.assertIn(">MACHINE<", s)                         # surface note default
        self.assertIn(">64<", s)
        b.save(d)
        key = b.slug(d["name"])
        self.assertTrue(t.fits("custom:" + key, "ANSI B", "Landscape"))
        self.assertAlmostEqual(d["width"], 180.0)                       # ISO 7200 width
        self.assertEqual(b.warnings(d), [])
        self.assertTrue(t.fits("custom:" + key, "A4", "Landscape"))
        self.assertTrue(t.fits("custom:" + key, "A4", "Portrait"))      # 180 mm frame
        wide = b.copy_of(d)
        b.resize(wide, 200, 50)
        wide["name"] = "Wide"
        self.assertTrue(b.warnings(wide))
        b.save(wide)
        # a little too wide for A4 portrait: drawn at 90 %, not swapped for ISO
        self.assertAlmostEqual(t.design_scale(wide, 210.0, 297.0), 0.9)
        svg = t.make_svg("A4", "Portrait", True, style="custom:Wide")
        m = re.search(r'id="title_block_frame" x="[\d.]+" y="[\d.]+" width="([\d.]+)"', svg)
        self.assertAlmostEqual(float(m.group(1)), 180.0, places=2)
        b.resize(wide, 280, 50)
        wide["name"] = "Huge"
        self.assertIsNone(t.design_scale(wide, 210.0, 297.0))
        page = core.create_page(self.doc, "ANSI B", "Landscape", style="custom:" + key)
        self.assertEqual(tb.page_style(page), "custom:" + key)
        texts = dict(page.Template.EditableTexts)
        self.assertEqual(texts["edge_note_2"], "AND SHARP EDGES")
        self.assertEqual(texts["sheet_size"], "B")
        labels = dict((k, lab) for k, lab, _v in tb.fields(page))
        self.assertEqual(labels["specification_2"], "Specifications (line 2)")
        self.assertEqual(labels["surface_finish"], "Surface finish value")
        self.assertEqual(labels["title"], "Description")

    def test_drawing_font(self):
        from DrawingKitTools import fonts, templates
        self.assertEqual(fonts.drawing_font(), "DejaVu Sans")
        self.assertIn("font-family:'DejaVu Sans'", templates.make_svg("A3", "Landscape"))
        self.assertTrue(fonts._font_files())                 # FreeCAD carries it


class TestInspectionNumbers(DocTest):
    def _sheet(self):
        from DrawingKitTools import annot, smartdim
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [self.box])
        self.doc.recompute()
        v = g.Anchor
        ents = smartdim.entities(v)
        lines = [e for e in ents if e.kind == "line"]
        top = max(lines, key=lambda e: e.pts[0][1] + e.pts[1][1])
        d1 = smartdim.add_dimension(page, v, [top], (0, top.pts[0][1] + 15.0 / core.view_scale(v)))
        note = annot.add_note(page, (80, 60), ["NOTES:", "1. BREAK SHARP EDGES.", "2. DEBURR."])
        self.doc.recompute()
        return page, v, d1, note

    def test_number_follow_and_report(self):
        import csv
        import tempfile
        from DrawingKitTools import annot, inspection, textlayer, smartdim
        page, v, d1, note = self._sheet()
        added, _c, _r = inspection.number([page])
        self.assertGreaterEqual(added, 3)                     # the dimension and two note lines
        nums = inspection.numbers_by_source(page)
        self.assertEqual(sorted(nums.values()), list(range(1, len(nums) + 1)))
        self.assertIn(d1.Name, nums)
        self.assertIn(note.Name + "#2", nums)
        self.assertIn(note.Name + "#3", nums)
        self.assertNotIn(note.Name + "#1", nums)              # the NOTES: heading
        b = [x for x in inspection.balloons(page) if inspection.source_of(x) == d1.Name][0]
        self.assertIn(">%d<" % nums[d1.Name], b.Symbol)
        # beside the dimension's value, and following it
        from DrawingKitTools import clearance
        text = clearance.dimension_label_box(d1)
        body = annot.body_box(b)
        gap = max(body[0] - text[2], text[0] - body[2], body[1] - text[3], text[1] - body[3])
        self.assertLess(gap, 3.0)                             # right by the value
        x = float(b.X)
        d1.X = float(d1.X) + 10.0
        annot.refresh_page(page)
        self.assertAlmostEqual(float(b.X) - x, 10.0, places=3)
        # note line numbers sit left of the note
        nb = annot.body_box(note)
        for bb in inspection.balloons(page):
            if inspection.source_of(bb).startswith(note.Name):
                self.assertLess(annot.body_box(bb)[2], nb[0])
        # again: nothing new; a new dimension gets the next number
        self.assertEqual(inspection.number([page])[0], 0)
        ents = smartdim.entities(v)
        side = max((e for e in ents if e.kind == "line"),
                   key=lambda e: e.pts[0][0] + e.pts[1][0])
        d2 = smartdim.add_dimension(page, v, [side], (side.pts[0][0] + 15.0 / core.view_scale(v), 0))
        self.doc.recompute()
        n = max(nums.values())
        self.assertEqual(inspection.number([page])[0], 1)
        self.assertEqual(inspection.numbers_by_source(page)[d2.Name], n + 1)
        # characteristics carry the numbers
        items = {it["source"]: it for it in textlayer.characteristics(page)}
        self.assertEqual(items[d2.Name]["balloon"], n + 1)
        # the report: one row per number, limits from the general tolerance
        path, rows = inspection.write_report(self.doc, os.path.join(tempfile.mkdtemp(), "r.csv"))
        self.assertEqual(rows, n + 1)
        with open(path, encoding="utf-8-sig") as f:
            data = list(csv.DictReader(f))
        self.assertEqual([int(r["No."]) for r in data], list(range(1, n + 2)))
        r = [r for r in data if r["Type"] == "length"][0]
        self.assertTrue(r["Min"] and r["Max"])
        self.assertLess(float(r["Min"]), float(r["Nominal"]))
        self.assertGreater(float(r["Max"]), float(r["Nominal"]))
        # renumber: reading order from 1; deleting a dimension takes its number away
        self.doc.removeObject(d1.Name)
        self.doc.recompute()
        added, changed, removed = inspection.number([page], renumber=True)
        self.assertEqual(removed, 1)
        self.assertEqual(sorted(inspection.numbers_by_source(page).values()), list(range(1, n + 1)))
        self.assertEqual(inspection.remove([page]), n)
        self.assertEqual(inspection.balloons(page), [])

    def test_one_number_per_note_requirement(self):
        from DrawingKitTools import inspection
        def note(src, text):
            return {"kind": "note", "source": src, "text": text}
        items = [note("N#1", "6X FLUTE R.100, .070 DEEP,"), note("N#2", "LEAD 12.0"),
                 note("L#2", "1. BREAK EDGES"), note("L#3", "2. AGE TO H1150 PER"),
                 note("L#4", "AMS 2759/3."), note("L#5", "3. DEBURR."),
                 note("C", "SECTION A-A"), {"kind": "length", "source": "D", "text": "10"},
                 {"kind": "length", "source": "E", "text": "10", "duplicate_of": "D"}]
        got = [(it["source"], it["text"]) for it in inspection._wanted(items)]
        self.assertEqual(got, [("N#1", "6X FLUTE R.100, .070 DEEP, LEAD 12.0"),
                               ("L#2", "1. BREAK EDGES"),
                               ("L#3", "2. AGE TO H1150 PER AMS 2759/3."),
                               ("L#5", "3. DEBURR."), ("D", "10")])
        self.assertEqual(items[0]["text"], "6X FLUTE R.100, .070 DEEP,")   # not changed

    def test_limits_of(self):
        from DrawingKitTools import inspection
        self.assertEqual(inspection.limits_of({"nominal_value": 10.0, "places": 1,
                                               "upper_tol": "0.2", "lower_tol": "-0.2"})[2:],
                         ("9.8", "10.2"))
        self.assertEqual(inspection.limits_of({"nominal_value": 0.5, "places": 3,
                                               "upper_tol": "+.002", "lower_tol": "-.001"})[2:],
                         ("0.499", "0.502"))
        self.assertEqual(inspection.limits_of({"nominal_value": 20.0, "places": 0,
                                               "tolerance_type": "general",
                                               "general_tol": "±0.2"})[2:], ("19.8", "20.2"))
        self.assertEqual(inspection.limits_of({"limits": ["10.02", "9.98"]})[2:],
                         ("9.98", "10.02"))
        self.assertEqual(inspection.limits_of({"nominal_value": 5.0, "tolerance_type": "basic",
                                               "upper_tol": None})[2:], ("", ""))


class TestTextLayer(DocTest):
    """Real text over TechDraw's outlined PDF, and the characteristics list."""

    @staticmethod
    def minimal_pdf(path, w_pt, h_pt):
        objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
                b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
                b"<< /Type /Page /Parent 2 0 R /Contents 4 0 R /Resources 5 0 R "
                b"/MediaBox [0 0 %.6f %.6f] >>" % (w_pt, h_pt),
                b"<< /Length 8 >>\nstream\n0 0 m S\n\nendstream",
                b"<< /ProcSet [/PDF /Text] >>"]
        out = bytearray(b"%PDF-1.4\n")
        offs = []
        for i, o in enumerate(objs):
            offs.append(len(out))
            out += b"%d 0 obj\n" % (i + 1) + o + b"\nendobj\n"
        x = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
        for o in offs:
            out += b"%010d 00000 n \n" % o
        out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)
        with open(path, "wb") as f:
            f.write(bytes(out))

    def test_layer_and_characteristics(self):
        import json
        import re
        import tempfile
        from DrawingKitTools import annot, smartdim, textlayer
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [self.box])
        self.doc.recompute()
        v = g.Anchor
        ents = smartdim.entities(v)
        top = max((e for e in ents if e.kind == "line"), key=lambda e: e.pts[0][1] + e.pts[1][1])
        smartdim.add_dimension(page, v, [top], (0, top.pts[0][1] + 15.0 / core.view_scale(v)))
        annot.add_note(page, (80, 60), ["NOTES:", "1. BREAK SHARP EDGES.", "2 x 45°"])
        self.doc.recompute()
        texts = textlayer.page_texts(page)
        self.assertTrue(any(t["source"] == "dimension" for t in texts))
        self.assertTrue(any(t["text"] == "1. BREAK SHARP EDGES." for t in texts))
        self.assertTrue(any(t["source"] == "title block" for t in texts))
        tmp = tempfile.mkdtemp()
        pdf = os.path.join(tmp, "sheet.pdf")
        W, H = core.page_size(page)
        self.minimal_pdf(pdf, W * 72 / 25.4, H * 72 / 25.4)
        n = textlayer.add_text_layer(page, pdf)
        self.assertEqual(n, len(texts))
        raw = open(pdf, "rb").read()
        self.assertIn(b"(1. BREAK SHARP EDGES.) Tj", raw)
        self.assertIn(b"3 Tr", raw)                              # invisible
        self.assertIn(b"/BaseFont /Helvetica", raw)
        # the update's cross-reference table points at the objects it names
        last = int(re.findall(rb"startxref\s+(\d+)", raw)[-1])
        self.assertTrue(raw[last:].startswith(b"xref"))
        for first, count, body in re.findall(rb"\n(\d+) (\d+)\n((?:\d{10} \d{5} n \n)+)", raw[last:]):
            for k, line in enumerate(body.split(b"\n")[:int(count)]):
                off = int(line[:10])
                self.assertTrue(raw[off:].startswith(b"%d 0 obj" % (int(first) + k)))
        self.assertIn(b"/Prev", raw[last:])
        # TechDraw's drawing bracketed in q ... Q, the layer after it
        m = re.findall(rb"/Contents \[(\d+) 0 R 4 0 R (\d+) 0 R (\d+) 0 R\]", raw)
        self.assertTrue(m)
        q, Q, layer = (int(x) for x in m[-1])
        self.assertIn(b"stream\nq\n", raw[raw.index(b"%d 0 obj" % q):][:80])
        self.assertIn(b"stream\nQ\n", raw[raw.index(b"%d 0 obj" % Q):][:80])
        # characteristics: the dimension with its nominal, each note line, the chamfer
        path = textlayer.write_characteristics(page, pdf)
        data = json.load(open(path, encoding="utf-8"))
        self.assertEqual(data["schema"], 1)
        self.assertEqual(len(data["pdf_sha256"]), 64)
        kinds = [c["kind"] for c in data["characteristics"]]
        self.assertIn("length", kinds)
        self.assertIn("chamfer", kinds)
        self.assertEqual([c["text"] for c in data["characteristics"]
                          if c["kind"] == "note" and c["subtype"] == "general"],
                         ["1. BREAK SHARP EDGES."])
        length = [c for c in data["characteristics"] if c["kind"] == "length"][0]
        self.assertIsInstance(length["nominal"], str)
        self.assertEqual(length["tolerance_type"], "general")
        self.assertEqual(length["tolerance_source"], "general")
        self.assertEqual(length["page"], 1)
        self.assertIn("general_tol", length)
        notes = [c for c in data["characteristics"] if c["kind"] == "note" and c["subtype"] == "general"]
        self.assertTrue(all("#" in c["source"] for c in notes))     # one id per line
        self.assertTrue(all(c["zone"] for c in data["characteristics"]))
        self.assertEqual([c["no"] for c in data["characteristics"]],
                         list(range(1, len(kinds) + 1)))
        self.assertEqual(textlayer._drop_zeros("4X ⌀8.00 THRU 12.50"), "4X ⌀8 THRU 12.5")
        self.assertEqual(textlayer.zone(page, 25.0, H - 15.0), "A1")

    def test_dimension_records_as_printed(self):
        from DrawingKitTools import dims, smartdim, textlayer
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [self.box])
        self.doc.recompute()
        v = g.Anchor
        top = max((e for e in smartdim.entities(v) if e.kind == "line"),
                  key=lambda e: e.pts[0][1] + e.pts[1][1])
        d = smartdim.add_dimension(page, v, [top], (0, top.pts[0][1] + 10))
        self.doc.recompute()
        dims.set_dimension(d, decimals=3, tol="symmetric", upper=0.05, lower=0.05)
        self.doc.recompute()
        r = textlayer.dimension_record(d)
        self.assertEqual((r["type"], r["upper"], r["lower"]), ("bilateral", "0.050", "-0.050"))
        self.assertEqual(r["places"], 3)
        dims.set_dimension(d, decimals=2, tol="deviation", upper=0.1, lower=0.0)
        r = textlayer.dimension_record(d)
        self.assertEqual(r["type"], "unilateral")
        dims.set_dimension(d, decimals=2, basic=True)
        self.assertEqual(textlayer.dimension_record(d)["type"], "basic")
        dims.set_dimension(d, decimals=2, reference=True)
        self.assertEqual(textlayer.dimension_record(d)["type"], "reference")
        dims.set_dimension(d, decimals=2, tol="limits", upper=0.1, lower=0.1)
        r = textlayer.dimension_record(d)
        self.assertEqual(r["type"], "limit")
        self.assertEqual(len(r["limits"]), 2)
        # FreeCAD showing inches: the value through the format spec, in
        # inches (getText() would give '0.63 in')
        dims.set_dimension(d, decimals=3, tol="symmetric", upper=0.001, lower=0.001)
        self.doc.recompute()
        keep = textlayer._length_factor
        textlayer._length_factor = lambda dim: 25.4
        try:
            r = textlayer.dimension_record(d)
        finally:
            textlayer._length_factor = keep
        # with the sheet on screen getText() has the tolerance too: cut off
        self.assertEqual(re.split(r"\s*±|\s+[+-]\s*\.?\d", "10.00 ± 0.10", maxsplit=1)[0], "10.00")
        inch = float(d.getRawValue()) / 25.4
        self.assertEqual(r["value_text"], "%.3f" % inch)
        self.assertAlmostEqual(r["value"], inch, places=6)
        self.assertEqual((r["upper"], r["lower"]), ("0.001", "-0.001"))
        self.assertNotIn("in", r["text"])

    def test_general_tolerances_resolved(self):
        from DrawingKitTools import textlayer, titleblock as tb
        page = core.create_page(self.doc, "A3", "Landscape")
        tb.set_template_variant(page, style_="ansi", units="in")
        tb.set_fields(page, {"units": "INCHES", "tol_1": "", "tol_4": "", "tol_2": "±.01", "tol_3": "±.005",
                             "tol_angle": "±0.5°", "part_material": "17-4 PH"})
        g = textlayer.general_tolerances(page)
        self.assertEqual(g["unit"], "in")
        self.assertEqual(g["linear_by_places"], {"2": ".01", "3": ".005"})
        self.assertEqual(g["angular"], "0.5")
        self.assertNotIn("part_material", g)
        self.assertEqual(textlayer.title_block(page)["part_material"], "17-4 PH")
        mats = [c for c in textlayer.characteristics(page) if c.get("subtype") == "material"]
        self.assertEqual([c["text"] for c in mats], ["17-4 PH"])

    def test_general_tolerance_per_item(self):
        from DrawingKitTools import textlayer as tl
        dim = {"kind": "length", "tolerance_type": "general", "nominal_value": 25.0, "places": 2}
        self.assertEqual(tl.resolve_general(dim, {"linear_by_places": {"2": "0.01"}})[0], "±0.01")
        tol, why = tl.resolve_general(dict(dim, places=0), {"linear_by_places": {"1": "0.2", "2": "0.05"}})
        self.assertIsNone(tol)
        self.assertIn("1 place(s), 2 place(s)", why)
        self.assertEqual(tl.resolve_general(dim, {"standard_class": "ISO 2768-m"})[0], "±0.2")
        self.assertEqual(tl.resolve_general(dict(dim, nominal_value=80.0),
                                            {"standard_class": "ISO 2768-m"})[0], "±0.3")
        self.assertEqual(tl.resolve_general({"kind": "angle", "tolerance_type": "general"},
                                            {"angular": "0.5"})[0], "±0.5")
        self.assertEqual(tl.resolve_general(dict(dim, tolerance_type="bilateral"), {}), (None, None))
        # chamfers: ISO 2768-1's own table for chamfer heights, and the angle by its side
        ch = {"kind": "chamfer", "tolerance_type": "general", "nominal_value": 2.0, "places": 0}
        iso_m = {"standard_class": "ISO 2768-m"}
        self.assertEqual(tl.resolve_general(ch, iso_m)[0], "±0.2")
        self.assertEqual(tl.resolve_general(dict(ch, nominal_value=4.0), iso_m)[0], "±0.5")
        self.assertEqual(tl.resolve_general(dict(ch, nominal_value=4.0),
                                            {"standard_class": "ISO 2768-c"})[0], "±1")
        self.assertEqual(tl.resolve_angle(ch, iso_m)[0], "±1°")

    def test_pdf_strings(self):
        from DrawingKitTools import textlayer
        # ⌀ has no place in Windows-1252: a spare code the ToUnicode map names
        self.assertEqual(textlayer._pdf_string("⌀8 ±0.1 (a)"), "(\\0018 \xb10.1 \\(a\\))")
        self.assertEqual(textlayer._pdf_string("Ø8"), "(\xd88)")
        self.assertIn(b"<01> <2300>", textlayer.to_unicode_cmap())         # ⌀
        self.assertIn(b"<02> <2316>", textlayer.to_unicode_cmap())         # ⌖


class TestBalloonLeaders(unittest.TestCase):
    def test_crossing_leaders_are_swapped(self):
        from DrawingKitTools import drafting
        plan = [["a", (0, 10), (10, 0)], ["b", (0, 0), (10, 10)]]   # an X
        drafting.uncross(plan)
        self.assertFalse(drafting._segments_cross(plan[0][1], plan[0][2], plan[1][1], plan[1][2]))


class TestAssemblyFromFile(DocTest):
    """An App::Part assembly saved and opened again (Forge's finding #1)."""

    def test_saved_assembly_draws_and_lists(self):
        import Part
        import tempfile
        from DrawingKitTools import drafting
        doc = App.newDocument("AsmSave")
        asm = doc.addObject("App::Part", "Assembly")
        asm.Placement.Base = App.Vector(100, 0, 0)          # moved assembly
        b = doc.addObject("Part::Feature", "BasePlate")
        b.Shape = Part.makeBox(80, 50, 10)
        asm.addObject(b)
        for i, x in enumerate((20, 60)):
            p = doc.addObject("Part::Feature", "Pin%03d" % (i + 1))
            p.Shape = Part.makeCylinder(4, 20, App.Vector(x, 25, 10))
            asm.addObject(p)
        doc.recompute()
        path = os.path.join(tempfile.mkdtemp(prefix="dk_asm_"), "asm.FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        doc = App.openDocument(path)
        try:
            asm = doc.getObject("Assembly")
            self.assertEqual([(i["name"], i["qty"]) for i in drafting.bom_items([asm])],
                             [("BasePlate", 1), ("Pin", 2)])
            page = core.create_page(doc, "A3", "Landscape")
            g = core.add_standard_views(page, [asm])
            doc.recompute()
            self.assertEqual(core.page_part(page).Name, "Assembly")
            # a pin is found where the moved assembly shows it
            items = drafting.bom_items([asm])
            v = g.Anchor
            d, right, up = core.view_axes(v)
            pin_top = App.Vector(120, 25, 30)
            hits = [drafting.part_at(v, *core.model_to_page(v, pin_top - d * 0.0))[0]]
            self.assertTrue(any(h is not None for h in hits))
        finally:
            App.closeDocument(doc.Name)


class TestSectionFromTopView(DocTest):
    """Forge's finding #2: a section cut on the Top view must stay in line
    with the Top view after Fit to page (not jump to the Front row)."""

    def test_stays_lined_up_with_its_base_after_fit(self):
        import Part
        s = Part.makeBox(100, 60, 12).fuse(Part.makeBox(100, 12, 60))
        for x in (20, 80):
            s = s.cut(Part.makeCylinder(3.3, 30, App.Vector(x, 40, -5)))
        part = self.doc.addObject("Part::Feature", "Bracket")
        part.Shape = s
        self.doc.recompute()
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [part], front=FRONT)
        self.doc.recompute()
        top = g.getItemByLabel("Top")
        hx, hy = core.model_to_page(top, App.Vector(20, 40, 12))
        bx = max(core.view_box(v)[2] for v in g.Views)
        sec = core.add_cut_section(page, top, [(hx, hy)], (bx + 45, hy))
        self.assertEqual(core.section_side(sec), "Right")
        core.fit_page(page)
        self.doc.recompute()
        self.assertAlmostEqual(float(sec.Y), core.view_center(top)[1], places=6)
        self.assertGreater(core.view_box(sec)[0], core.view_box(top)[2])
        for v in core.part_views(page):
            if core.same(v, sec):
                continue
            a, b = core.view_box(sec), core.view_box(v)
            self.assertFalse(a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3], v.Label)

    def test_detail_box_is_its_circle(self):
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [self.box], front=FRONT)
        self.doc.recompute()
        front = g.Anchor
        cx, cy = core.view_center(front)
        det = core.add_detail(page, front, (cx, cy), 8.0, (cx + 120, cy))
        self.doc.recompute()
        spin_event_loop(3.0)   # detail cut runs in a thread, finished via Qt signals
        x0, y0, x1, y1 = core.view_box(det)
        r = float(det.Radius) * core.view_scale(det)
        self.assertAlmostEqual(x1 - x0, 2 * r, places=6)


class TestTurnedPart(DocTest):
    """Forge's finding #3: end faces and shoulders of a turned part."""

    def test_end_faces_can_be_dimensioned(self):
        import Part
        from DrawingKitTools import smartdim
        x = App.Vector(1, 0, 0)
        s = Part.makeCylinder(12.5, 70, App.Vector(-60, 0, 0), x).fuse(
            Part.makeCylinder(10, 50, App.Vector(10, 0, 0), x))
        s = s.removeSplitter()
        shaft = self.doc.addObject("Part::Feature", "Shaft")
        shaft.Shape = s
        self.doc.recompute()
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [shaft])
        self.doc.recompute()
        v = [w for w in g.Views if abs(App.Vector(w.Direction).dot(x)) < 1e-6][0]   # side-on
        ents = smartdim.entities(v)
        lines = [e for e in ents if e.kind == "line"]
        span = lambda e: (e.pts[0], e.pts[1])
        # the two end faces seen edge-on: lines across the axis at the extremes
        d, right, up = core.view_axes(v)
        horiz = abs(right.dot(x)) > 0.5
        k = 0 if horiz else 1
        across = [e for e in lines if abs(e.pts[0][k] - e.pts[1][k]) < 1e-6]
        self.assertGreaterEqual(len(across), 3)          # two ends + the shoulder
        ends = sorted(across, key=lambda e: e.pts[0][k])
        a, b = ends[0], ends[-1]
        t, refs, _ = smartdim.plan([a, b], (0, 40) if horiz else (40, 0))
        dim = smartdim.add_dimension(page, v, [a, b], (0, 40) if horiz else (40, 0))
        self.doc.recompute()
        self.assertAlmostEqual(dim.getRawValue(), 120.0, places=4)


class TestForgeLayoutFixes(DocTest):
    def test_revision_table_inside_frame(self):
        from DrawingKitTools import tables
        page = core.create_page(self.doc, "A3", "Landscape")
        tables.add_revision(page, "Initial release", "QA", "2026-11-23")
        frame, _ = core.drawing_area(page.Template.Template, *core.page_size(page))
        (x0, y0, x1, y1), = core.table_boxes(page, pad=0.0)
        self.assertLessEqual(x1, frame[2] + 0.01)
        self.assertLessEqual(y1, frame[3] + 0.01)
        import re
        t = tables.revision_table(page)
        w = float(re.search(r'width="([\d.]+)mm"', t.Symbol).group(1))
        self.assertAlmostEqual(w - 1.0, x1 - x0, delta=0.5)        # drawn as big as planned
        # bigger text: the table grows but still hangs inside the corner
        from DrawingKitTools import annot, sheetcheck
        annot.set_text_style(t, 5.0)
        (x0, y0, x1, y1), = core.table_boxes(page, pad=0.0)
        self.assertLessEqual(x1, frame[2] + 0.01)
        self.assertLessEqual(y1, frame[3] + 0.01)
        self.assertEqual(sheetcheck.problems(page), [])

    def test_line_weights_for_the_sheet(self):
        from DrawingKitTools import annot, lineweights
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [self.box])
        self.doc.recompute()
        x0, y0, x1, y1 = core.view_box(g.Anchor)
        datum = annot.add_datum(page, (x0 + x1) / 2, y1)
        self.assertIn("stroke-width:0.35", datum.Symbol)
        before = lineweights.weights()
        try:
            lineweights.apply_page(page, 0.6, 0.3)
            self.assertEqual(lineweights.weights(), (0.6, 0.3))
            self.assertIn("stroke-width:0.3;", datum.Symbol.replace('"', ";"))
            self.assertNotIn("stroke-width:0.35", datum.Symbol)
            self.assertAlmostEqual(lineweights.centre_line(), 0.3)
        finally:
            lineweights.set_weights(*(before or (None, None)))
        self.assertAlmostEqual(lineweights.symbol_factor(), 1.0 if before is None
                               else before[1] / 0.35)

    def test_gdt_symbols_are_in_the_pdf_text(self):
        import tempfile
        from DrawingKitTools import annot, textlayer
        page = core.create_page(self.doc, "A3", "Landscape")
        p = {"char": "position", "tol": "0.05", "dia": True, "mod": "MMC",
             "datums": ["A", "B", ""], "tsize": 3.5}
        fr = annot.add_frame(page, (200, 150), p)
        chars = [g[0] for g in annot._params(fr)["glyphs"]]
        self.assertIn("⌖", chars)
        self.assertIn("⌀", chars)
        path = os.path.join(tempfile.mkdtemp(), "layer.pdf")
        with open(path, "wb") as f:
            f.write(qt_like_pdf("x"))
        self.assertGreater(textlayer.add_text_layer(page, path), 0)
        with open(path, "rb") as f:
            got = " ".join(textlayer.existing_texts(f.read()))
        for want in ("⌖", "⌀", "0.05", "A", "B"):
            self.assertIn(want, got)

    def test_text_outside_the_extension_lines(self):
        from DrawingKitTools import smartdim, standards
        part = plate_two_holes(self.doc)
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [part])
        self.doc.recompute()
        v = g.Anchor
        ents = [e for e in smartdim.entities(v) if e.kind == "line"]
        top = smartdim.pick(v, (0, 25), ents, tol=1.0)
        bottom = smartdim.pick(v, (0, -25), ents, tol=1.0)
        dim = smartdim.add_dimension(page, v, [top, bottom], (55, 0))
        self.doc.recompute()
        self.assertFalse(standards.text_outside(dim))        # between: 0 is mid-plate
        s = core.view_scale(v)
        dim.Y = 40 * s                                      # above the plate's top edge
        self.assertTrue(standards.text_outside(dim))
        self.assertFalse(standards.fit_text_style(dim))     # no GUI here: nothing to do

    def test_table_of_your_own(self):
        from DrawingKitTools import annot, tables, textlayer
        rows = tables.parse_rows("TEETH\tPITCH\tCLASS\n16\t32/64\t5, SIDE FIT\n\n"
                                 "| A | B |\n")
        self.assertEqual(rows[0], ["TEETH", "PITCH", "CLASS"])
        self.assertEqual(rows[1], ["16", "32/64", "5, SIDE FIT"])
        self.assertEqual(rows[2], ["A", "B", ""])                 # padded
        page = core.create_page(self.doc, "A3", "Landscape")
        t = tables.add_table(page, rows[0], rows[1:2], "SPLINE DATA")
        self.assertEqual(getattr(t, annot.KIND), "table")
        self.assertEqual(t.Label, "SPLINE DATA")
        self.assertIn("5, SIDE FIT", list(t.EditableTexts))
        self.assertEqual(len(core.table_boxes(page)), 1)          # views keep clear of it
        # the widest text fits its column
        p = annot._params(t)
        self.assertGreater(p["widths"][2], p["widths"][1])
        # its words are in the PDF text layer like any table's
        words = " ".join(x["text"] for x in textlayer.page_texts(page))
        self.assertIn("SPLINE DATA", words)

    def test_edit_table_of_your_own(self):
        from DrawingKitTools import annot, tables
        page = core.create_page(self.doc, "A3", "Landscape")
        t = tables.add_table(page, ["TEETH", "PITCH"], [["16", "32/64"]], "SPLINE DATA")
        self.doc.recompute()
        self.assertEqual(tables.contents_text(t), "TEETH | PITCH\n16 | 32/64")
        # a cell changed in its properties is kept when the table is edited
        texts = list(t.EditableTexts)
        texts[texts.index("16")] = "18"
        t.EditableTexts = texts
        self.assertEqual(tables.table_contents(t)[2], [["18", "32/64"]])
        where = (App.Vector(getattr(t, annot.ANCHOR)), App.Vector(getattr(t, annot.OFFSET)))
        rows = tables.parse_rows(tables.contents_text(t) + "\n20 | 24/48 | EXTRA WIDE CELL")
        tables.edit_table(t, rows[0], rows[1:], "SPLINE DATA (REV B)")
        self.doc.recompute()
        self.assertEqual(t.Label, "SPLINE DATA (REV B)")
        title, headers, body = tables.table_contents(t)
        self.assertEqual(headers, ["TEETH", "PITCH", ""])
        self.assertEqual(body, [["18", "32/64", ""], ["20", "24/48", "EXTRA WIDE CELL"]])
        self.assertIn("EXTRA WIDE CELL", t.Symbol)
        # the grid stays centred where it was
        self.assertEqual((getattr(t, annot.ANCHOR), getattr(t, annot.OFFSET)), where)
        self.assertEqual(len(annot._params(t)["widths"]), 3)

    def test_sheet_check_finds_text_on_part_lines(self):
        from DrawingKitTools import sheetcheck, smartdim
        part = plate_two_holes(self.doc)
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [part])
        self.doc.recompute()
        v = g.Anchor
        ents = [e for e in smartdim.entities(v) if e.kind == "line"]
        top = smartdim.pick(v, (0, 25), ents, tol=1.0)
        bottom = smartdim.pick(v, (0, -25), ents, tol=1.0)
        dim = smartdim.add_dimension(page, v, [top, bottom], (55, 0))
        self.doc.recompute()
        self.assertEqual(sheetcheck.problems(page), [])          # outside the plate
        # text dragged onto the plate's top edge
        cx, cy = core.view_center(v)
        dim.Y = 25 * core.view_scale(v)
        dim.X = 0.0
        self.doc.recompute()
        found = sheetcheck.problems(page)
        self.assertEqual([o.Name for o, _w in found], [dim.Name])

    def test_datum_on_a_line_to_line_distance(self):
        from DrawingKitTools import annot, smartdim
        part = plate_two_holes(self.doc)
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [part])
        self.doc.recompute()
        v = g.Anchor
        ents = smartdim.entities(v)
        top = smartdim.pick(v, (0, 25), [e for e in ents if e.kind == "line"], tol=1.0)
        bottom = smartdim.pick(v, (0, -25), [e for e in ents if e.kind == "line"], tol=1.0)
        dim = smartdim.add_dimension(page, v, [top, bottom], (55, 0))
        self.doc.recompute()
        self.assertEqual(dim.Type, "Distance")
        p0, p1, u = annot.dimension_ends(dim)
        s = core.view_scale(v)
        self.assertAlmostEqual(math_dist(p0, p1), 50 * s, places=4)   # square across the plate
        cx, cy = core.view_center(v)
        self.assertAlmostEqual(p0[0], cx + 55 * s, places=4)          # through the label


class TestKeywayCentreLines(DocTest):
    def test_no_axis_lines_for_keyway_ends_seen_side_on(self):
        import Part
        x, z = App.Vector(1, 0, 0), App.Vector(0, 0, 1)
        shaft = Part.makeCylinder(10, 100, App.Vector(0, 0, 0), x)
        slot = Part.makeBox(20, 6, 10, App.Vector(40, -3, 7)) \
            .fuse(Part.makeCylinder(3, 10, App.Vector(40, 0, 7), z)) \
            .fuse(Part.makeCylinder(3, 10, App.Vector(60, 0, 7), z))
        obj = self.doc.addObject("Part::Feature", "KeyedShaft")
        obj.Shape = shaft.cut(slot)
        self.doc.recompute()
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [obj])
        self.doc.recompute()
        for v in core.part_views(page):
            d = App.Vector(v.Direction)
            marks, lines = core.center_features(v)
            if abs(d.dot(x)) < 1e-6 and abs(d.dot(z)) < 0.99:   # side-on: only the shaft's axis
                self.assertEqual(len(lines), 1, v.Label)


class TestHiddenLines(DocTest):
    def test_toggle_hidden_lines(self):
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [self.box], front=FRONT)
        self.doc.recompute()
        views = core.part_views(page)
        self.assertFalse(core.has_hidden_lines(views))
        changed = core.set_hidden_lines(views, True)
        self.assertEqual(len(changed), len(views))
        self.assertTrue(all(v.HardHidden for v in views))
        core.set_hidden_lines(views, False)
        self.assertFalse(core.has_hidden_lines(views))


class TestKeepClear(DocTest):
    """Forge's finding #6: new symbols keep off texts and each other."""

    def setUp(self):
        super().setUp()
        from DrawingKitTools import annot, clearance, smartdim
        self.annot, self.cl, self.sd = annot, clearance, smartdim
        self.part = plate_two_holes(self.doc)
        self.page = core.create_page(self.doc, "A3", "Landscape")
        self.g = core.add_standard_views(self.page, [self.part])
        self.doc.recompute()
        self.v = self.g.Anchor

    @staticmethod
    def overlap(a, b):
        return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]

    def test_two_datums_at_one_spot_do_not_pile_up(self):
        x0, y0, x1, y1 = core.view_box(self.v)
        a = self.annot.add_datum(self.page, (x0 + x1) / 2, y1)
        b = self.annot.add_datum(self.page, (x0 + x1) / 2 + 1, y1, "B")
        self.assertFalse(self.overlap(self.annot.body_box(a), self.annot.body_box(b)))

    def test_frame_keeps_off_dimension_text(self):
        ents = self.sd.entities(self.v)
        top = self.sd.pick(self.v, (0, 25), [e for e in ents if e.kind == "line"], tol=1.0)
        dim = self.sd.add_dimension(self.page, self.v, [top], (0, 40))   # text above the view
        self.doc.recompute()
        label = self.cl.dimension_label_box(dim)
        # ask for the frame right on top of the dimension text, by default placement
        cx, cy = core.view_center(self.v)
        s = core.view_scale(self.v)
        anchor = (cx, cy + 25 * s)
        fr = self.annot.add_frame(self.page, None, {"char": "flatness", "tol": "0.05",
                                                   "datums": ["", "", ""]}, anchor=anchor)
        fr2 = self.annot.add_frame(self.page, ((label[0] + label[2]) / 2, (label[1] + label[3]) / 2),
                                   {"char": "flatness", "tol": "0.05", "datums": ["", "", ""]},
                                   anchor=anchor)
        for f in (fr, fr2):
            self.assertFalse(self.overlap(self.annot.body_box(f), label), f.Name)
        self.assertFalse(self.overlap(self.annot.body_box(fr), core.view_box(self.v)))

    def test_clear_spot_moves_away_from_anchor(self):
        shift = self.cl.clear_spot((0, 0, 10, 5), (5, -20), [(0, 0, 10, 5)])
        self.assertIsNotNone(shift)
        self.assertGreater(shift[1], 0)            # pushed further from the anchor below


class TestHatchByPart(DocTest):
    def make(self):
        import Part
        z = App.Vector(0, 0, 1)
        asm = self.doc.addObject("App::Part", "Assembly")
        plate = self.doc.addObject("Part::Feature", "BasePlate")
        plate.Shape = Part.makeBox(80, 50, 10).cut(Part.makeCylinder(4, 20, App.Vector(20, 25, -5), z))
        collar = self.doc.addObject("Part::Feature", "Collar001")
        collar.Shape = Part.makeCylinder(8, 6, App.Vector(20, 25, 10), z).cut(
            Part.makeCylinder(4, 10, App.Vector(20, 25, 8), z))
        pin = self.doc.addObject("Part::Feature", "Pin001")
        pin.Shape = Part.makeCylinder(4, 30, App.Vector(20, 25, -2), z)
        for o in (plate, collar, pin):
            asm.addObject(o)
        self.doc.recompute()
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [asm], front=FRONT)
        self.doc.recompute()
        return page, g, plate, collar, pin

    def test_each_part_its_own_hatch_and_pins_left_uncut(self):
        from DrawingKitTools import hatching
        page, g, plate, collar, pin = self.make()
        front = g.Anchor
        sec = core.add_section(page, front, direction="Right", origin=App.Vector(20, 25, 5))
        self.doc.recompute()
        sym, parts = hatching.hatch_by_part(page, sec)
        self.assertIsNotNone(sym)
        self.assertEqual(sec.CutSurfaceDisplay, "Hide")
        self.assertTrue(parts["Pin001"]["skip"])
        self.assertFalse(parts["BasePlate"]["skip"])
        self.assertNotEqual(parts["BasePlate"]["angle"], parts["Collar001"]["angle"])
        self.assertGreater(len(parts["BasePlate"]["segments"]), 5)
        self.assertGreater(len(parts["Collar001"]["segments"]), 0)
        # every hatch line lies inside its part's cut face (checked in 3D)
        import Part
        keep, o, n = hatching._kept(sec)
        to_local = hatching._local_frame(sec, keep)
        for name in ("BasePlate", "Collar001"):
            faces = hatching.cut_faces(core.shape_of(self.doc.getObject(name)), sec, keep)
            f2 = [hatching._face_2d(f, to_local) for f in faces]
            for (a, b) in parts[name]["segments"]:
                mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
                self.assertTrue(any(f.contains(mx, my) for f in f2), name)
        # wall to wall: across the 10 mm plate a 45 deg line is 14.14 mm long
        import math as _m
        plate_angle = parts["BasePlate"]["angle"]
        longest = max(_m.hypot(b[0] - a[0], b[1] - a[1]) for a, b in parts["BasePlate"]["segments"])
        self.assertAlmostEqual(longest, 10 / _m.sin(_m.radians(plate_angle)), delta=0.02)
        # follows the section when it moves
        x = float(sym.X)
        sec.X = float(sec.X) + 10
        from DrawingKitTools import annot
        annot.refresh(annot.attached_to(sec))
        self.assertAlmostEqual(float(sym.X) - x, 10.0, places=6)

    def test_single_part_hatched_with_lines(self):
        # TechDraw's own SVG hatch goes into a PDF partly as pictures
        from DrawingKitTools import hatching
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [self.box], front=FRONT)
        self.doc.recompute()
        sec = core.add_section(page, g.Anchor)
        self.doc.recompute()
        sym, parts = hatching.hatch_by_part(page, sec)
        self.assertIsNotNone(sym)
        self.assertEqual(sec.CutSurfaceDisplay, "Hide")
        (only,) = parts.values()
        self.assertFalse(only["skip"])
        self.assertGreater(len(only["segments"]), 3)


class TestHatchSameParts(DocTest):
    def test_identical_parts_share_a_hatch(self):
        import Part
        from DrawingKitTools import hatching
        z = App.Vector(0, 0, 1)
        asm = self.doc.addObject("App::Part", "Assembly")
        plate = self.doc.addObject("Part::Feature", "BasePlate")
        plate.Shape = Part.makeBox(80, 50, 10)
        asm.addObject(plate)
        for i, x in enumerate((20, 60)):
            c = self.doc.addObject("Part::Feature", "Collar%03d" % (i + 1))
            c.Shape = Part.makeCylinder(8, 6, App.Vector(x, 25, 10), z)
            asm.addObject(c)
        self.doc.recompute()
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [asm], front=FRONT)
        self.doc.recompute()
        sec = core.add_section(page, g.getItemByLabel("Top"), direction="Up", origin=App.Vector(40, 25, 5))
        self.doc.recompute()
        sym, parts = hatching.hatch_by_part(page, sec)
        self.assertEqual(parts["Collar001"]["angle"], parts["Collar002"]["angle"])
        self.assertNotEqual(parts["Collar001"]["angle"], parts["BasePlate"]["angle"])


class TestHatchEdgeToEdge(unittest.TestCase):
    """The hatch lines must run right across the face, wall to wall."""

    def test_rectangle_and_hole(self):
        from DrawingKitTools import hatching
        outer = [(0, 0), (16, 0), (16, 10), (0, 10)]
        hole = [(6, 3), (10, 3), (10, 7), (6, 7)]
        r = hatching.Region([outer, hole])
        segs = hatching.hatch_lines(r, 45, 1.0)
        self.assertGreater(len(segs), 15)
        on_edge = lambda p: (abs(p[0]) < 1e-9 or abs(p[0] - 16) < 1e-9 or abs(p[1]) < 1e-9 or
                             abs(p[1] - 10) < 1e-9 or (6 - 1e-9 <= p[0] <= 10 + 1e-9 and
                             3 - 1e-9 <= p[1] <= 7 + 1e-9))
        for a, b in segs:
            self.assertTrue(on_edge(a) and on_edge(b), (a, b))
            mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
            self.assertTrue(r.contains(mx, my))
            self.assertFalse(6 < mx < 10 and 3 < my < 7)       # nothing in the hole
        plain = hatching.hatch_lines(hatching.Region([outer]), 45, 1.0)
        longest = max(((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5 for a, b in plain)
        self.assertAlmostEqual(longest, 10 * 2 ** 0.5, delta=0.01)   # wall to wall


class TestHatchPatterns(DocTest):
    def test_material_defaults(self):
        from DrawingKitTools import hatching as h
        self.assertEqual(h.material_pattern("Steel-Generic"), "double")
        self.assertEqual(h.material_pattern("C45 steel"), "double")
        self.assertEqual(h.material_pattern("Brass"), "alternate")
        self.assertEqual(h.material_pattern("Aluminum-6061-T6"), "cross")
        self.assertEqual(h.material_pattern("PA6 nylon"), "dashed")
        self.assertEqual(h.material_pattern(""), "single")
        self.assertEqual(h.material_pattern("Compass"), "single")

    def test_patterns(self):
        from DrawingKitTools import hatching as h
        r = h.Region([[(0, 0), (20, 0), (20, 10), (0, 10)]])
        single = h.pattern_lines(r, 45, 1.0, "single")
        double = h.pattern_lines(r, 45, 1.0, "double")
        alt = h.pattern_lines(r, 45, 1.0, "alternate")
        cross = h.pattern_lines(r, 45, 1.0, "cross")
        dashed = h.pattern_lines(r, 45, 1.0, "dashed")
        self.assertFalse(single[1])
        self.assertTrue(alt[0] and alt[1])                   # solid and dashed lines
        self.assertTrue(dashed[1] and not dashed[0])
        dirs = {round(math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 180) for a, b in cross[0]}
        self.assertEqual(dirs, {45, 135})
        self.assertGreater(len(double[0]), len(single[0]) * 1.1)

    def test_user_overrides_survive_a_redo(self):
        import json
        from DrawingKitTools import annot, hatching
        maker = TestHatchByPart("test_each_part_its_own_hatch_and_pins_left_uncut")
        maker.doc = self.doc
        page, g, plate, collar, pin = maker.make()
        sec = core.add_section(page, g.Anchor, direction="Right", origin=App.Vector(20, 25, 5))
        self.doc.recompute()
        sym, parts = hatching.hatch_by_part(page, sec)
        hatching.set_override(sym, "BasePlate", angle=60, spacing=3.0, pattern="cross")
        hatching.set_override(sym, "Pin001", off=False)          # hatch the pin after all
        sym, parts = hatching.hatch_by_part(page, sec)
        self.assertEqual(parts["BasePlate"]["angle"], 60)
        self.assertEqual(parts["BasePlate"]["pattern"], "cross")
        self.assertAlmostEqual(parts["BasePlate"]["spacing"], 3.0)
        self.assertFalse(parts["Pin001"]["skip"])
        hatching.set_override(sym, "Collar001", off=True)
        sym, parts = hatching.hatch_by_part(page, sec)
        self.assertTrue(parts["Collar001"]["skip"])
        self.assertIn("overrides", json.loads(sym.DrawingKitParams))


class TestUncutParts(DocTest):
    def test_pin_drawn_whole_and_follows(self):
        from DrawingKitTools import annot, hatching
        maker = TestHatchByPart("test_each_part_its_own_hatch_and_pins_left_uncut")
        maker.doc = self.doc
        page, g, plate, collar, pin = maker.make()
        sec = core.add_section(page, g.Anchor, direction="Right", origin=App.Vector(20, 25, 5))
        self.doc.recompute()
        sym, parts = hatching.hatch_by_part(page, sec)
        views = hatching.uncut_views(sec)
        self.assertEqual(list(views), ["Pin001"])
        v = views["Pin001"]
        self.assertEqual(v.Direction, sec.Direction)
        self.assertAlmostEqual(float(v.Scale), core.view_scale(sec))
        self.assertNotIn(v, core.part_views(page))              # not laid out on its own
        # sits where the pin is in the section: the pin's box centre
        keep, o, n = hatching._kept(sec)
        lx, ly = hatching._local_frame(sec, keep)(pin.Shape.BoundBox.Center)
        self.assertAlmostEqual(float(v.X), annot.view_point(sec, (lx, ly))[0], places=6)
        x = float(v.X)
        sec.X = float(sec.X) + 10
        annot.refresh(annot.attached_to(sec))
        self.assertAlmostEqual(float(v.X) - x, 10.0, places=6)
        # hatching the pin after all removes its uncut view
        hatching.set_override(sym, "Pin001", off=False)
        hatching.hatch_by_part(page, sec)
        self.assertEqual(hatching.uncut_views(sec), {})


class TestHatchStepped(DocTest):
    def test_stepped_section_hatched_by_part(self):
        import Part
        from DrawingKitTools import hatching
        asm = self.doc.addObject("App::Part", "Assembly")
        plate = self.doc.addObject("Part::Feature", "BasePlate")
        plate.Shape = Part.makeBox(100, 60, 10)
        asm.addObject(plate)
        for i, (x, y) in enumerate(((20, 15), (70, 45))):
            b = self.doc.addObject("Part::Feature", "Block%03d" % (i + 1))
            b.Shape = Part.makeBox(16, 16, 12, App.Vector(x - 8, y - 8, 10))
            asm.addObject(b)
        self.doc.recompute()
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [asm], front=FRONT)
        self.doc.recompute()
        top = g.getItemByLabel("Top")
        pts = [core.model_to_page(top, App.Vector(x, y, 5))
               for x, y in ((-5, 15), (45, 15), (45, 45), (105, 45))]
        bx = core.view_box(top)
        sec = core.add_cut_section(page, top, pts, (bx[0] + 50, bx[1] - 40))
        self.doc.recompute()
        self.assertTrue(hatching.is_stepped(sec))
        self.assertEqual(len(hatching.cut_planes(sec)), 2)
        sym, parts = hatching.hatch_by_part(page, sec)
        self.assertIsNotNone(sym)
        self.assertEqual(set(parts), {"BasePlate", "Block001", "Block002"})
        self.assertNotEqual(parts["Block001"]["angle"], parts["BasePlate"]["angle"])
        self.assertEqual(parts["Block001"]["angle"], parts["Block002"]["angle"])   # same part
        # the plate is cut on both steps: hatched across the whole width
        xs = [p[0] for a, b in parts["BasePlate"]["segments"] for p in (a, b)]
        self.assertAlmostEqual(min(xs), -50.0, delta=0.5)
        self.assertAlmostEqual(max(xs), 50.0, delta=0.5)


class TestHatchAligned(DocTest):
    """Aligned sections are only drawn in the GUI (checked there off-screen);
    here: the piece matching, and that an undrawn section is left alone."""

    def test_register_finds_turn_flip_and_shift(self):
        from DrawingKitTools import hatching
        corners = [(17.1, -11.5), (17.1, -1.5), (37.1, -1.5), (37.1, 13.5), (51.1, 13.5),
                   (51.1, -11.5), (25.1, -13.5), (29.1, 0.5)]
        truth = (True, -1, 1, -11.5, 57.1)
        drawn = [hatching._orient(truth, u, v) for u, v in corners]
        drawn += [(5.0, 5.0), (-30.0, 12.0), (2.0, -40.0)]          # other drawn corners
        fit = hatching._register(corners, drawn)
        self.assertIsNotNone(fit)
        for u, v in corners:
            a, b = hatching._orient(fit, u, v), hatching._orient(truth, u, v)
            self.assertAlmostEqual(a[0], b[0], places=6)
            self.assertAlmostEqual(a[1], b[1], places=6)

    def test_mirror_twin_goes_to_the_free_side(self):
        from DrawingKitTools import hatching
        corners = [(3, -11.5), (3, 13.5), (40, -11.5), (40, -1.5), (20, -1.5), (20, 13.5)]
        up = (True, 1, 1, 0.0, 0.0)
        down = (True, -1, 1, 0.0, 0.0)
        drawn = [hatching._orient(up, u, v) for u, v in corners] +                 [hatching._orient(down, u, v) for u, v in corners]
        taken = [(-11.5, 3, 13.5, 40)]                                 # the up side is used
        fit = hatching._register(corners, drawn, avoid=taken)
        self.assertEqual(fit[1], -1)

    def test_undrawn_aligned_section_is_skipped(self):
        import Part
        from DrawingKitTools import hatching
        fl = flange(self.doc)
        asm = self.doc.addObject("App::Part", "Assembly")
        sleeve = self.doc.addObject("Part::Feature", "Sleeve")
        sleeve.Shape = Part.makeCylinder(6, 25).cut(Part.makeCylinder(3, 25))
        for o in (fl, sleeve):
            asm.addObject(o)
        self.doc.recompute()
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [asm])
        self.doc.recompute()
        f = g.Anchor
        P = lambda x, y: core.model_to_page(f, App.Vector(x, y, 10))
        a60 = math.radians(60)
        pts = [P(45 * math.cos(a60), 45 * math.sin(a60)), P(0, 0), P(0.5, -45)]
        fx, fy = core.view_center(f)
        sec = core.add_aligned_section(page, f, pts, (fx + 120, fy))
        self.doc.recompute()
        self.assertTrue(hatching.supported(sec))
        # pieces of both parts on both runs of the cutting line
        d, _, _ = core.view_axes(f)
        wp = [App.Vector(v.Point) for v in sec.CuttingToolWireObject.Shape.Vertexes]
        for a, b in zip(wp, wp[1:]):
            u = (b - a).normalize()
            self.assertTrue(hatching._piece_faces(fl.Shape, a, u, d, (b - a).Length))
        if not hatching.drawn_vertices(sec):
            sym, parts = hatching.hatch_by_part(page, sec)
            self.assertIsNone(sym)


class TestCutDirection(DocTest):
    """ASME Y14.3 / ISO 128: shafts, pins, bolts are drawn whole only when
    cut lengthwise; cut across they are hatched."""

    def test_pin_cut_across_is_hatched(self):
        from DrawingKitTools import hatching
        maker = TestHatchByPart("test_each_part_its_own_hatch_and_pins_left_uncut")
        maker.doc = self.doc
        page, g, plate, collar, pin = maker.make()
        # horizontal cut through the plate (pin axis is vertical): across the pin
        sec = core.add_section(page, g.Anchor, direction="Down", origin=App.Vector(20, 25, 5))
        self.doc.recompute()
        self.assertFalse(hatching.cut_lengthwise(pin, sec))
        sym, parts = hatching.hatch_by_part(page, sec)
        self.assertFalse(parts["Pin001"]["skip"])
        self.assertTrue(parts["Pin001"]["segments"])
        self.assertEqual(hatching.uncut_views(sec), {})
        # vertical cut along it: drawn whole
        sec2 = core.add_section(page, g.Anchor, direction="Right", origin=App.Vector(20, 25, 5))
        self.doc.recompute()
        self.assertTrue(hatching.cut_lengthwise(pin, sec2))
        sym2, parts2 = hatching.hatch_by_part(page, sec2)
        self.assertTrue(parts2["Pin001"]["skip"])

    def test_plain_hatch_unless_material_patterns_on(self):
        from DrawingKitTools import hatching
        g = App.ParamGet(hatching.PREFS)
        old = g.GetBool("MaterialHatch", False)
        try:
            hatching.set_material_patterns(False)
            self.assertFalse(hatching.material_patterns_on())
            r = hatching.Region([[(0, 0), (20, 0), (20, 10), (0, 10)]])
            self.assertEqual(hatching.material_pattern("Steel-Generic"), "double")
            hatching.set_material_patterns(True)
            self.assertTrue(hatching.material_patterns_on())
        finally:
            g.SetBool("MaterialHatch", old)
            if not old:
                g.RemBool("MaterialHatch")


class TestDrawingStandard(DocTest):
    def setUp(self):
        super().setUp()
        from DrawingKitTools import standards
        self.st = standards
        self.g = App.ParamGet(standards.PREFS)
        self.old = self.g.GetString("Standard", "")

    def tearDown(self):
        if self.old:
            self.g.SetString("Standard", self.old)
        else:
            self.g.RemString("Standard")
        super().tearDown()

    def test_auto_follows_techdraw(self):
        self.st.set_setting("auto")
        self.assertEqual(self.st.current(), self.st.techdraw_standard())
        self.assertFalse(self.st.explicit())

    def test_iso_conventions(self):
        self.st.set_setting("ISO")
        self.assertEqual(self.st.section_caption("A"), "A-A")
        self.assertEqual(self.st.detail_caption("B", "2:1"), "B (2 : 1)")
        self.assertTrue(self.st.weld_dashed_line())
        self.assertIn("CZ", self.st.frame_zones())
        self.assertNotIn("DP", self.st.frame_zones())
        self.assertNotIn("RFS", self.st.tolerance_modifiers())
        self.assertNotIn("TR", self.st.datum_modifiers())
        self.assertFalse(self.st.has_cf())
        page = core.create_page(self.doc, "A3", "Landscape")
        self.assertEqual(page.ProjectionType, "First angle")
        g = core.add_standard_views(page, [self.box], front=FRONT)
        self.doc.recompute()
        sec = core.add_section(page, g.Anchor)
        self.assertEqual(sec.Caption, "A-A")

    def test_asme_conventions(self):
        self.st.set_setting("ASME")
        self.assertEqual(self.st.section_caption("A"), "SECTION A-A")
        self.assertEqual(self.st.detail_caption("B", "2:1"), "DETAIL B SCALE 2 : 1")
        self.assertFalse(self.st.weld_dashed_line())
        self.assertIn("DP", self.st.frame_zones())
        self.assertNotIn("CZ", self.st.frame_zones())
        self.assertIn("RFS", self.st.tolerance_modifiers())
        self.assertTrue(self.st.characteristic_note("symmetry"))
        page = core.create_page(self.doc, "A3", "Landscape")
        self.assertEqual(page.ProjectionType, "Third angle")
        self.assertIn("_3rd", page.Template.Template)

    def test_iso_unequal_zone_is_written_uz(self):
        from DrawingKitTools import annot
        page = core.create_page(self.doc, "A3", "Landscape")
        fr = annot.add_frame(page, (200, 200), {"char": "profile_surface", "tol": "0.2",
                                                "zones": ["U"], "uval": "0.05", "std": "ISO",
                                                "datums": ["A", "", ""]})
        self.assertIn(">UZ+0.05<", fr.Symbol)
        self.assertEqual(fr.Symbol.count("<circle"), 0)

    def test_apply_to_sheet_updates_captions_and_welds(self):
        from DrawingKitTools import drafting
        self.st.set_setting("ASME")
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [self.box], front=FRONT)
        self.doc.recompute()
        sec = core.add_section(page, g.Anchor)
        x0, y0, x1, y1 = core.view_box(g.Anchor)
        w = drafting.add_weld(page, x1, y1, {"type": "fillet", "size": "5", "side": "arrow",
                                             "iso_line": False})
        self.assertEqual(sec.Caption, "SECTION A-A")
        self.st.set_setting("ISO")
        n = self.st.apply_to_page(page)
        self.assertGreaterEqual(n, 2)
        self.assertEqual(sec.Caption, "A-A")
        self.assertIn("stroke-dasharray", w.Symbol)


class TestAlignedUncutFrame(DocTest):
    def test_uncut_view_maps_like_the_piece(self):
        import Part
        from DrawingKitTools import hatching as h
        bolt = self.doc.addObject("Part::Feature", "Bolt")
        bolt.Shape = Part.makeCylinder(2, 14, App.Vector(15, 26, -2))
        self.doc.recompute()
        a = App.Vector(28.57, 49.49, 11.5)
        u = (App.Vector(0, 0, 11.5) - a).normalize()
        d = App.Vector(0, 0, 1)
        for fit in [(True, -1, 1, -11.5, 57.1), (False, 1, -1, 3.0, -4.0), (True, 1, 1, 0.0, 0.0)]:
            at, vdir, xdir = h._uncut_frame(bolt, fit, a, u, d)
            V, X = App.Vector(*vdir), App.Vector(*xdir)
            Y = V.cross(X)                          # TechDraw: local y = Direction x XDirection
            c = bolt.Shape.BoundBox.Center
            for p in (App.Vector(15, 26, -2), App.Vector(17, 26, 12), c):
                via_view = (at[0] + (p - c).dot(X), at[1] + (p - c).dot(Y))
                via_piece = h._orient(fit, (p - a).dot(u), (p - a).dot(d))
                self.assertAlmostEqual(via_view[0], via_piece[0], places=6)
                self.assertAlmostEqual(via_view[1], via_piece[1], places=6)


COMPANY_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" xmlns:freecad="http://www.freecad.org/wiki/index.php?title=Svg_Namespace"
     width="420mm" height="297mm" viewBox="0 0 420 297">
  <rect x="10" y="10" width="400" height="277" fill="none" stroke="#000" stroke-width="0.5"/>
  <g transform="translate(250,250)">
    <text x="2" y="4" font-size="2">PART NAME</text>
    <text freecad:editable="PartTitle" x="2" y="10" font-size="4"><tspan>PART TITLE</tspan></text>
    <text x="80" y="4" font-size="2">DWG. NO.</text>
    <text freecad:editable="F1" x="80" y="10" font-size="4"><tspan>0000</tspan></text>
    <text x="130" y="4" font-size="2">REV</text>
    <text freecad:editable="F2" x="130" y="10" font-size="4"><tspan>-</tspan></text>
    <text x="2" y="18" font-size="2">DRAWN BY</text>
    <text freecad:editable="F3" x="2" y="24" font-size="3"><tspan></tspan></text>
    <text x="50" y="18" font-size="2">DATE</text>
    <text freecad:editable="F4" x="50" y="24" font-size="3"><tspan></tspan></text>
    <text freecad:editable="Massstab" x="100" y="24" font-size="3"><tspan>1:1</tspan></text>
    <text freecad:editable="Sheet_No" x="130" y="24" font-size="3"><tspan>1</tspan></text>
    <text freecad:editable="Notes" x="2" y="32" font-size="3"><tspan></tspan></text>
  </g>
</svg>
"""


class TestTitleBlockFieldRoles(DocTest):
    """Templates that name their fields their own way: DrawingKit finds the
    title, number, revision, scale, sheet, date and drawn-by fields by name
    or by the caption printed beside them."""

    def setUp(self):
        super().setUp()
        import shutil
        import tempfile
        from DrawingKitTools import fieldmap, titleblock
        self.fm, self.tb = fieldmap, titleblock
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self._saved = (fieldmap.USER_FILE, titleblock.company_file)
        fieldmap.USER_FILE = os.path.join(self.tmp, "fields.json")
        titleblock.company_file = lambda: os.path.join(self.tmp, "company.json")
        fieldmap._CACHE.clear()
        self.svg = os.path.join(self.tmp, "Company_A3.svg")
        with open(self.svg, "w", encoding="utf-8") as f:
            f.write(COMPANY_SVG)

    def tearDown(self):
        self.fm.USER_FILE, self.tb.company_file = self._saved
        self.fm._CACHE.clear()
        super().tearDown()

    def company_page(self):
        page = core.create_page(self.doc, "A3", "Landscape")
        page.Template.Template = self.svg
        self.doc.recompute()
        self.assertIn("F1", dict(page.Template.EditableTexts))
        return page

    def test_names_and_captions(self):
        names = ["PartTitle", "F1", "F2", "F3", "F4", "Massstab", "Sheet_No", "Notes"]
        m = self.fm.guess(names, COMPANY_SVG)
        self.assertEqual(m, {"title": "PartTitle", "drawing_number": "F1", "revision_index": "F2",
                             "creator": "F3", "date_of_issue": "F4", "scale": "Massstab",
                             "sheet_number": "Sheet_No"})
        # FreeCAD's own templates
        self.assertEqual(self.fm.guess(["AuthorName", "CreationDate", "FC-Title", "SheetNumber"]),
                         {"creator": "AuthorName", "date_of_issue": "CreationDate",
                          "title": "FC-Title", "sheet_number": "SheetNumber"})
        # a heading beside several fields (a 'CHECKED' row with name and date) is no caption
        svg = COMPANY_SVG.replace('x="50" y="18" font-size="2">DATE', 'x="200" y="18" font-size="2">X')
        svg = svg.replace('x="2" y="18" font-size="2">DRAWN BY', 'x="-30" y="24" font-size="2">DRAWN BY')
        self.assertNotIn("creator", self.fm.guess(names, svg))

    def test_drawingkit_fills_them(self):
        from DrawingKitTools import tables, textlayer
        page = self.company_page()
        self.assertTrue(core.set_title_block_scale(page, 0.5))
        t = dict(page.Template.EditableTexts)
        self.assertEqual(t["Massstab"], "1 : 2")
        core.fill_title_block(page, self.box)
        t = dict(page.Template.EditableTexts)
        self.assertEqual(t["PartTitle"], self.box.Label)
        self.assertEqual(t["F1"], self.box.Label.upper())
        tables.add_revision(page, "Initial release", "RS", "2026-11-26")
        self.assertEqual(dict(page.Template.EditableTexts)["F2"], "A")
        core.renumber_sheets(self.doc)
        self.assertEqual(dict(page.Template.EditableTexts)["Sheet_No"], "1")   # a number stays one
        self.assertEqual(textlayer.sheet_info(page)["drawing_number"], self.box.Label.upper())
        labels = {k: lab for k, lab, _v in self.tb.fields(page)}
        self.assertEqual(labels["F3"], "Drawn / created by")
        self.assertEqual(labels["Notes"], "Notes")
        self.assertTrue(self.fm.needs_review(page) is False)        # all the main ones found

    def test_defaults_go_by_role(self):
        page = self.company_page()
        self.tb.apply_defaults(page, {"creator": "R. S."})
        self.assertEqual(dict(page.Template.EditableTexts)["F3"], "R. S.")

    def test_your_choice_is_kept_for_the_template(self):
        page = self.company_page()
        self.fm.save(page, {"title": "Notes", "drawing_number": "F1", "scale": ""})
        self.assertEqual(self.fm.mapping(page).get("title"), "Notes")
        self.assertNotIn("scale", self.fm.mapping(page))
        self.assertFalse(core.set_title_block_scale(page, 0.5))
        self.assertTrue(self.fm.is_saved(page))
        self.assertFalse(self.fm.needs_review(page))
        # in the company file too, for the whole team
        self.fm.save(page, {"title": "PartTitle"}, company=True)
        os.remove(self.fm.USER_FILE)
        self.fm._CACHE.clear()
        self.assertEqual(self.fm.mapping(page).get("title"), "PartTitle")

    def test_unknown_template_is_asked_about_once(self):
        svg = COMPANY_SVG.replace("DWG. NO.", "XYZ").replace("REV", "QQ")
        with open(self.svg, "w", encoding="utf-8") as f:
            f.write(svg)
        page = self.company_page()
        self.assertTrue(self.fm.needs_review(page))
        self.fm.save(page, self.fm.mapping(page))
        self.assertFalse(self.fm.needs_review(page))

    def test_drawingkit_templates_unchanged(self):
        page = core.create_page(self.doc, "A3", "Landscape")
        m = self.fm.mapping(page)
        for role in ("title", "drawing_number", "revision_index", "scale", "sheet_number"):
            self.assertEqual(m.get(role), role)
        self.assertFalse(self.fm.needs_review(page))


class TestBatch4(DocTest):
    """Forge batch 4: values before the first recompute, hand-typed text,
    threads with bores behind, sub-assemblies, long cells, weld text,
    isometric scale."""

    def test_hand_typed_value_left_alone(self):
        from DrawingKitTools import dims
        self.assertTrue(dims.written_out(".500", "%.3f"))
        self.assertTrue(dims.written_out("⌀.201 THRU", "⌀%.3f THRU"))
        self.assertFalse(dims.written_out("⌀.201 THRU (SEE NOTE 3)", "⌀%.3f THRU"))
        page = core.create_page(self.doc, "A4", "Landscape")
        g = core.add_standard_views(page, [self.box], front=FRONT)
        self.doc.recompute()
        d = self.doc.addObject("TechDraw::DrawViewDimension", "Dim")
        d.Type = "DistanceX"
        d.References2D = [(g.Anchor, "Edge0")]
        page.addView(d)
        d.addProperty("App::PropertyString", dims.FORMAT_PROP, "DrawingKit")
        setattr(d, dims.FORMAT_PROP, "%.3f")
        d.Arbitrary = True
        d.FormatSpec = "SEE NOTE 4"
        dims.refresh_values(page)
        self.assertEqual(d.FormatSpec, "SEE NOTE 4")
        self.assertTrue(d.Arbitrary)
        self.assertEqual(getattr(d, dims.FORMAT_PROP), "")

    def test_pipe_thread_names(self):
        from DrawingKitTools import holes

        class F:
            ThreadClass = "None"
            ThreadPitch = 0.0

        f = F()
        f.ThreadType, f.ThreadSize = "BSP", "1/4"
        self.assertEqual(holes.thread_designation(f), "G1/4")
        f.ThreadType, f.ThreadSize = "NPT", "1/4"
        self.assertEqual(holes.thread_designation(f), "1/4-18 NPT")

    def _hole(self, r, t0, t1, through=False, thread=None):
        from DrawingKitTools import holes
        h = holes.Hole(App.Vector(0, 0, 0), App.Vector(0, 0, 1), r, t0, t1, through)
        h.thread = thread
        return h

    def test_bore_behind_a_thread_is_not_its_counterbore(self):
        from DrawingKitTools import holes
        small = self._hole(1.778, 1.0, 8.9)
        tapped = self._hole(4.95, 8.9, 19.05, thread=("7/16-20 UNF-2B", 8.38))
        out = holes._merge_coaxial([small, tapped], [])
        self.assertEqual(len(out), 2)
        self.assertIsNone(small.cbore)

    def test_stepped_bores_are_each_their_own(self):
        from DrawingKitTools import holes
        recess = self._hole(10.0, 0.0, 1.0)
        bore = self._hole(7.0, 1.0, 32.0, through=True)
        thread = self._hole(7.5, 32.0, 42.0, thread=("M16x1-6H", 9.0))
        out = holes._merge_coaxial([recess, bore, thread], [])
        self.assertEqual(len(out), 3)
        self.assertIsNone(bore.cbore)
        # a plain counterbore still is one
        h = self._hole(3.0, 0.0, 10.0, through=True)
        cb = self._hole(5.5, 10.0, 16.0)
        self.assertEqual(holes._merge_coaxial([h, cb], []), [h])
        self.assertEqual(h.cbore, (11.0, 6.0))

    def test_spotface_cut_through_by_the_sides(self):
        import Part
        from DrawingKitTools import holes
        rib = Part.makeBox(40, 8, 10, App.Vector(-20, -4, 0))
        rib = rib.cut(Part.makeCylinder(3, 10)).cut(Part.makeCylinder(8, 1, App.Vector(0, 0, 9)))
        found = holes.find_holes(rib.removeSplitter())
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].through)
        self.assertAlmostEqual(found[0].cbore[0], 16.0, places=3)
        self.assertAlmostEqual(found[0].cbore[1], 1.0, places=3)
        self.assertTrue(found[0].spotface)

    def test_subassembly_is_one_item(self):
        import Part
        from DrawingKitTools import drafting
        a = self.doc.addObject("Part::Feature", "Plate")
        a.Shape = Part.makeBox(30, 30, 5)
        b = self.doc.addObject("Part::Feature", "Post")
        b.Shape = Part.makeCylinder(3, 20, App.Vector(15, 15, 5))
        sub = self.doc.addObject("App::Part", "Sub")
        sub.addObjects([a, b])
        sub.addProperty("App::PropertyString", "PartNumber", "Part")
        sub.PartNumber = "ASM-200"
        pin = self.doc.addObject("Part::Feature", "Pin")
        pin.Shape = Part.makeCylinder(2, 10, App.Vector(60, 0, 0))
        top = self.doc.addObject("App::Part", "Top")
        top.addObjects([sub, pin])
        top.Placement.Base = App.Vector(100, 0, 0)
        self.doc.recompute()
        items = drafting.bom_items([top])
        self.assertEqual(sorted(i["part_no"] for i in items), ["ASM-200", "Pin"])
        it = [i for i in items if i["part_no"] == "ASM-200"][0]
        self.assertEqual((it["qty"], it["material"]), (1, ""))
        # placed where the assembly shows it
        self.assertAlmostEqual(core.shape_of(it["objects"][0]).BoundBox.XMin, 100.0, places=6)
        flat = drafting.bom_items([top], subassemblies=False)
        self.assertEqual(len(flat), 3)

    def test_long_cell_text_stays_in_its_cell(self):
        from DrawingKitTools import annot, tables
        long = "HEX SOCKET HEAD CAP SCREW ISO 4762 M6 X 25 STAINLESS STEEL A4-80"
        p = {"headers": ["ITEM", "DESCRIPTION"], "widths": [12.0, 40.0],
             "rows": [["1", long]], "editable": True}
        sk = annot.Sketch(1.0)
        tables.draw_table(sk, (100.0, 100.0), p, {})
        texts = [it for it in sk.items if it[0] == "text" and it[3] not in ("ITEM", "DESCRIPTION", "1")]
        self.assertTrue(texts)
        for it in texts:
            self.assertLessEqual(tables._text_w(sk, it[3], it[4]), 40.0)
        self.assertEqual(p["rows"][0][1], long)      # the whole text kept with the table

    def test_weld_size_clear_of_the_symbol(self):
        from DrawingKitTools import annot, drafting
        sk = annot.Sketch(1.0)
        drafting.draw_weld(sk, (0.0, 0.0), (10.0, 10.0), {"type": "square", "side": "arrow"},
                           {"size": "(0.5)"})
        size = [it for it in sk.items if it[0] == "text" and it[3] == "(0.5)"][0]
        uprights = [it[1][0] for it in sk.items if it[0] == "line" and
                    abs(it[1][0] - it[2][0]) < 1e-9 and abs(it[1][1] - it[2][1]) > 1.0]
        self.assertEqual(len(uprights), 2)            # the square groove's two lines
        self.assertEqual(size[5], "end")
        self.assertLess(size[1], min(uprights) - 1.0)
        # and the text starts after the arrow line's corner
        self.assertGreater(size[1] - drafting._weld_text_w(sk, "(0.5)"), 10.0)

    def test_isometric_scale(self):
        self.assertEqual([core.iso_scale(s) for s in (2.0, 4.0, 5.0, 10.0, 20.0)],
                         [1.0, 2.0, 2.0, 5.0, 10.0])
        import Part
        small = self.doc.addObject("Part::Feature", "Small")
        small.Shape = Part.makeBox(12, 8, 5)
        self.doc.recompute()
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [small], isometric=True, front=FRONT)
        self.doc.recompute()
        s = float(page.Scale)
        self.assertGreater(s, 1.0)
        self.assertFalse([v for v in g.Views if v.Type in core.CORNERS])
        iso = [v for v in page.Views if v.Label == "Isometric view"]
        self.assertEqual(len(iso), 1)
        self.assertAlmostEqual(float(iso[0].Scale), core.iso_scale(s))

class TestSerrations(DocTest):
    def _block(self, n=30, pitch=0.5, depth=0.25):
        import Part
        pts = [App.Vector(n * pitch, 5, 0), App.Vector(0, 5, 0)]
        for i in range(n):
            pts.append(App.Vector(i * pitch, depth, 0))
            pts.append(App.Vector(i * pitch + pitch / 2.0, 0, 0))
        pts.append(App.Vector(n * pitch, depth, 0))
        pts.append(pts[0])
        face = Part.Face(Part.makePolygon(pts))
        obj = self.doc.addObject("Part::Feature", "Jaw")
        obj.Shape = face.extrude(App.Vector(0, 0, 12))
        self.doc.recompute()
        return obj

    def test_zone_found(self):
        from DrawingKitTools import serrations
        zs = serrations.zones(self._block())
        self.assertEqual(len(zs), 1)
        z = zs[0]
        self.assertEqual(z["teeth"], 30)
        self.assertAlmostEqual(z["pitch"], 0.5, places=6)
        self.assertAlmostEqual(z["angle"], 90.0, places=3)
        self.assertAlmostEqual(z["depth"], 0.25, places=6)
        self.assertEqual(serrations.note_text(z), "30 SERRATIONS 90° PITCH 0.5 DEPTH 0.25")
        self.assertEqual(serrations.zones(self.box), [])

    def test_face_view_simplified_end_view_kept(self):
        from DrawingKitTools import serrations
        jaw = self._block()
        page = core.create_page(self.doc, "A3", "Landscape")
        face = core.insert_view(page, [jaw], App.Vector(0, -1, 0), App.Vector(1, 0, 0), (150, 150),
                                scale=4.0)
        end = core.insert_view(page, [jaw], App.Vector(0, 0, 1), App.Vector(1, 0, 0), (150, 230),
                               scale=4.0)
        self.doc.recompute()
        self.assertEqual([v.Name for v in serrations.candidates(page)], [face.Name])
        self.assertTrue(serrations.simplify(face))
        st = serrations._state(face)
        hidden = [i for i, w in st["edges"] if w == "hide"]
        thin = [i for i, w in st["edges"] if w == "thin"]
        self.assertEqual(len(thin), serrations.KEEP)
        self.assertGreater(len(hidden), 40)
        # (never read face.GeomFormats from Python: FreeCAD 1.1 then crashes
        # when the document closes)
        note = self.doc.getObject(st["note"])
        self.assertIn("30 SERRATIONS", note.Symbol)
        # again, as TechDraw drew it: the same edges, nothing new
        serrations.refresh_page(page)
        self.assertEqual(serrations._state(face)["edges"], st["edges"])
        # off: every tooth back, the note gone
        self.assertTrue(serrations.simplify(face, False))
        self.assertFalse(serrations.is_simplified(face))
        self.assertIsNone(self.doc.getObject(st["note"]))
        self.assertFalse(serrations.is_simplified(end))

class TestMetricBlock(unittest.TestCase):
    """DrawingKit's metric title block: the general requirements and the
    tolerances by size in a compact column, the default for new ISO sheets."""

    def setUp(self):
        self.doc = App.newDocument("MetricBlock")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def test_design(self):
        from DrawingKitTools import blocks as b
        d = b.preset_metric()
        self.assertEqual((d["width"], d["height"]), (180.0, 40.0))
        self.assertEqual(b.problems(d), [])
        kinds = [c["kind"] for c in d["cells"]]
        self.assertEqual(kinds.count("tolerance"), 1)
        self.assertEqual(kinds.count("projection"), 1)
        f = b.field_names(d)
        for name in ("general_tolerances", "units", "finish", "general_profile", "title",
                     "drawing_number", "sheet_number", "tolsize_r5", "tolsize_t5"):
            self.assertIn(name, f)
        prof = [c for c in d["cells"] if c["field"] == "general_profile"][0]
        self.assertEqual(prof["text"], "")                  # blank unless filled in
        fin = [c for c in d["cells"] if c["field"] == "finish"][0]
        self.assertEqual(fin["text"], "Ra 0.8")
        self.assertIn(b.METRIC_KEY, b.designs())
        self.assertEqual(b.designs()[b.METRIC_KEY][2], "builtin")
        self.assertIsNone(b.delete(b.METRIC_KEY))  # can't be deleted
        self.assertNotIn(b.METRIC_KEY, [k for k, _n in b.own_designs()])
        from DrawingKitTools import templates
        for size, orient in (("A4", "Portrait"), ("A3", "Landscape"), ("A0", "Landscape")):
            self.assertTrue(templates.fits(b.METRIC, size, orient))

    def test_auto_style_is_the_metric_block(self):
        from DrawingKitTools import blocks, standards
        p = App.ParamGet(_titleblock.PREFS)
        old = p.GetString(_titleblock.STYLE_PREF, "")
        try:
            p.SetString(_titleblock.STYLE_PREF, "auto")
            want = "ansi" if standards.is_asme() else blocks.METRIC
            self.assertEqual(_REAL_STYLE(), want)
            p.SetString(_titleblock.STYLE_PREF, "ISO")       # DrawingKit's ISO block
            self.assertEqual(_REAL_STYLE(), blocks.METRIC)
            p.SetString(_titleblock.STYLE_PREF, "ANSI")
            self.assertEqual(_REAL_STYLE(), "ansi")
        finally:
            p.SetString(_titleblock.STYLE_PREF, old)

    def test_new_sheet_gets_iso2768m_rows(self):
        from DrawingKitTools import blocks, tables
        page = core.create_page(self.doc, "A3", "Landscape", style=blocks.METRIC)
        self.assertEqual(_titleblock.page_style(page), blocks.METRIC)
        self.assertIsNone(tables.tolerance_table(page))          # nothing floating on the sheet
        t = dict(page.Template.EditableTexts)
        rows = [(t["tolsize_r%d" % i], t["tolsize_t%d" % i]) for i in range(1, 6)]
        self.assertEqual(rows, [("0.5-6", "±0.1"), ("6-30", "±0.2"), ("30-120", "±0.3"),
                                (">120", "±0.5"), ("∠", "±1°")])
        self.assertEqual(t["finish"], "Ra 0.8")
        self.assertEqual(t["general_profile"], "")
        self.assertEqual(t["general_tolerances"], "ISO 2768-m")
        _, title = core.drawing_area(page.Template.Template, 420, 297)
        self.assertAlmostEqual(title[2] - title[0], 180.0, places=3)
        # a saved table (here ISO 2768-f) fills the rows instead
        _titleblock.save_user_defaults({_titleblock.TOL_TABLE: tables.iso2768("f")})
        try:
            page2 = core.create_page(self.doc, "A3", "Landscape", style=blocks.METRIC)
            t2 = dict(page2.Template.EditableTexts)
            self.assertEqual((t2["tolsize_r1"], t2["tolsize_t1"]), ("0.5-6", "±0.05"))
            self.assertIsNone(tables.tolerance_table(page2))
        finally:
            os.remove(_NO_DEFAULTS)
        # to the older plain ISO block: no table turns up on the sheet by itself
        self.assertTrue(_titleblock.set_template_variant(page, style_="iso"))
        self.assertIsNone(tables.tolerance_table(page))
        # and back: the rows are in the block again
        self.assertTrue(_titleblock.set_template_variant(page, style_=blocks.METRIC))
        self.assertIsNone(tables.tolerance_table(page))
        self.assertEqual(dict(page.Template.EditableTexts)["tolsize_t2"], "±0.2")

    def test_class_from_the_standard_field(self):
        from DrawingKitTools import blocks
        page = core.create_page(self.doc, "A3", "Landscape", style=blocks.METRIC)
        for text, cls in (("ISO 2768-mK", "ISO 2768-m"), ("ISO 2768-1 f", "ISO 2768-f"),
                          ("ISO 2768-c", "ISO 2768-c")):
            _titleblock.set_fields(page, {"general_tolerances": text})
            self.assertEqual(_titleblock.default_tolerances(page)["preset"], cls)
        _titleblock.set_fields(page, {"general_tolerances": "ASME Y14.5"})
        self.assertIsNone(_titleblock.default_tolerances(page))


class TestBreakView(unittest.TestCase):
    """Break views: a long part with a stretch of its middle left out."""

    def setUp(self):
        import Part
        from DrawingKitTools import dimrefs
        self.dr = dimrefs
        self.doc = App.newDocument("BreakView")
        s = Part.makeCylinder(15, 600, App.Vector(0, 0, 0), App.Vector(1, 0, 0))
        s = s.fuse(Part.makeCylinder(20, 80, App.Vector(260, 0, 0), App.Vector(1, 0, 0)))
        s = s.cut(Part.makeCylinder(4, 60, App.Vector(30, 0, -30), App.Vector(0, 0, 1)))
        self.shaft = self.doc.addObject("Part::Feature", "Shaft")
        self.shaft.Shape = s.removeSplitter()
        self.doc.recompute()
        self.page = core.create_page(self.doc, "A3", "Landscape")
        core.add_standard_views(self.page, [self.shaft])
        self.doc.recompute()

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def views(self):
        out = {}
        for v in self.page.Views:
            for w in (v.Views if v.isDerivedFrom("TechDraw::DrawProjGroup") else [v]):
                if w.isDerivedFrom("TechDraw::DrawViewPart"):
                    out[w.Label] = w
        return out

    def length_dim(self, view):
        vs = list(self.dr._all(view, "Vertex"))
        lo = min(vs, key=lambda t: (t[1].Point.x, t[1].Point.y))
        hi = max(vs, key=lambda t: (t[1].Point.x, -t[1].Point.y))
        d = self.doc.addObject("TechDraw::DrawViewDimension", "Len")
        d.Type = "DistanceX"
        self.page.addView(d)
        d.References2D = [(view, "Vertex%d" % lo[0]), (view, "Vertex%d" % hi[0])]
        self.doc.recompute()
        return d

    def at(self, view, x):
        return core.model_to_page(view, App.Vector(x, 0, 0))

    def test_break_keeps_true_length_and_lines_up(self):
        from DrawingKitTools import breakview
        v = self.views()
        front, right = v["Front"], v["Right"]
        d = self.length_dim(front)
        circ = [i for i, e in self.dr._all(v["Top"], "Edge") if "Circle" in e.Curve.TypeId][0]
        dia = self.doc.addObject("TechDraw::DrawViewDimension", "Dia")
        dia.Type = "Diameter"
        self.page.addView(dia)
        dia.References2D = [(v["Top"], "Edge%d" % circ)]
        self.doc.recompute()
        self.assertAlmostEqual(d.getRawValue(), 600.0, places=3)
        rx = core.view_center(right)[0]
        fx = core.view_center(front)[0]
        broken, lost, made = breakview.add_break(self.page, front, self.at(front, 80),
                                                 self.at(front, 240))
        self.assertEqual(lost, [])
        v = self.views()
        self.assertEqual(sorted(b.Label for b in broken), ["Front", "Top"])   # lined up
        self.assertEqual(v["Front"].TypeId, "TechDraw::DrawBrokenView")
        self.assertEqual(v["Right"].TypeId, "TechDraw::DrawViewPart")
        self.assertFalse(any(o.isDerivedFrom("TechDraw::DrawProjGroup") for o in self.page.Views))
        self.assertAlmostEqual(d.getRawValue(), 600.0, places=3)      # the true length
        self.assertAlmostEqual(dia.getRawValue(), 8.0, places=3)
        # drawn shorter: 160 taken out, the gap put in
        f = v["Front"]
        s = core.view_scale(f)
        xs = [p.Point.x for _i, p in self.dr._all(f, "Vertex")]
        self.assertAlmostEqual(max(xs) - min(xs), 600 - 160 + breakview.GAP / s, places=2)
        # the end view moved in by half of that
        moved = (160 - breakview.GAP / s) * s / 2.0
        self.assertAlmostEqual(abs(core.view_center(v["Right"])[0] - rx), moved, places=3)
        self.assertAlmostEqual(core.view_center(f)[0], fx, places=3)
        # clicks on the broken view find the part again
        p = core.page_to_model(f, *core.model_to_page(f, App.Vector(400, 0, 0)))
        self.assertAlmostEqual(p.x, 400.0, places=4)
        # a second break, on the broken view: both views get it, length kept
        broken, lost, made = breakview.add_break(self.page, f, self.at(f, 360), self.at(f, 520))
        self.assertEqual(sorted(b.Label for b in broken), ["Front", "Top"])
        self.assertEqual(len(self.views()["Front"].Breaks), 2)
        self.assertEqual(len(self.views()["Top"].Breaks), 2)
        self.assertAlmostEqual(d.getRawValue(), 600.0, places=3)
        sk = self.views()["Front"].Breaks[0]
        self.assertEqual(getattr(sk, breakview.LINES_OF), self.views()["Front"].Name)

    def test_dimension_in_the_part_taken_out_goes(self):
        from DrawingKitTools import breakview
        front = self.views()["Front"]
        circ = [i for i, e in self.dr._all(self.views()["Top"], "Edge")
                if "Circle" in e.Curve.TypeId][0]
        top = self.views()["Top"]
        dia = self.doc.addObject("TechDraw::DrawViewDimension", "Dia")
        dia.Type = "Diameter"
        self.page.addView(dia)
        dia.References2D = [(top, "Edge%d" % circ)]
        self.doc.recompute()
        _b, lost, _m = breakview.add_break(self.page, front, self.at(front, 10), self.at(front, 60))
        self.assertEqual(len(lost), 1)                   # the hole at 30 was taken out
        self.assertIsNone(self.doc.getObject("Dia"))

    def test_refuses(self):
        from DrawingKitTools import breakview
        front = self.views()["Front"]
        with self.assertRaises(ValueError):
            breakview.add_break(self.page, front, self.at(front, 100), self.at(front, 101))
        self.assertFalse(breakview.can_break(None))
        self.assertTrue(breakview.can_break(front))


class TestForgeBatch5(DocTest):
    """Forge's problems from the demo-SKU prints (1 December)."""

    def _cut(self, base, *tools):
        import Part
        s = base
        for t in tools:
            s = s.cut(t)
        o = self.doc.addObject("Part::Feature", "Part")
        o.Shape = s.removeSplitter()
        self.doc.recompute()
        return o

    def test_isometric_follows_the_page_scale_by_its_rule(self):
        import Part
        small = self.doc.addObject("Part::Feature", "Small")
        small.Shape = Part.makeBox(12, 8, 5)
        self.doc.recompute()
        page = core.create_page(self.doc, "A3", "Landscape")
        core.add_standard_views(page, [small], isometric=True)
        self.doc.recompute()
        iso = [v for v in page.Views if core.is_iso_view(v)]
        self.assertEqual(len(iso), 1)
        core.set_page_scale(page, 4.0, "4:1")
        self.assertAlmostEqual(core.view_scale(iso[0]), 2.0)        # iso_scale(4:1)
        self.assertIn("2 : 1", iso[0].Caption)
        core.set_page_scale(page, 2.0, "2:1")
        self.assertAlmostEqual(core.view_scale(iso[0]), 1.0)
        self.assertIn("1 : 1", iso[0].Caption)

    def _dim(self, page, view, kind, pick):
        from DrawingKitTools import dimrefs
        vs = list(dimrefs._all(view, "Vertex"))
        a, b = pick(vs)
        d = self.doc.addObject("TechDraw::DrawViewDimension", "Dim")
        d.Type = kind
        page.addView(d)
        d.References2D = [(view, "Vertex%d" % a[0]), (view, "Vertex%d" % b[0])]
        self.doc.recompute()
        return d

    def test_limits_from_a_given_size_are_kept(self):
        from DrawingKitTools import dims
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [self.box])
        self.doc.recompute()
        d = self._dim(page, g.Anchor, "DistanceX",
                      lambda vs: (min(vs, key=lambda t: t[1].Point.x), max(vs, key=lambda t: t[1].Point.x)))
        dims.set_dimension(d, tol="limits", nominal=12.5, upper=0.001, lower=-0.0008, decimals=4)
        self.assertEqual(d.FormatSpecOverTolerance, "12.5010")
        dims.refresh_limits(page)
        self.assertEqual(d.FormatSpecOverTolerance, "12.5010")
        self.assertEqual(d.FormatSpecUnderTolerance, "12.5008")
        # edited again without a size: still the given one
        dims.set_dimension(d, tol="limits", upper=0.002, lower=0.0, decimals=4)
        self.assertEqual(d.FormatSpecOverTolerance, "12.5020")
        # no longer limits: back to what it measures
        dims.set_dimension(d, tol="none")
        self.assertIsNone(dims.stored_nominal(d))

    def test_level_text_fits_a_vertical_dimension_by_its_height(self):
        import Part
        from DrawingKitTools import dims, standards
        part = self.doc.addObject("Part::Feature", "Tall")
        part.Shape = Part.makeBox(100, 30, 43.6)
        self.doc.recompute()
        page = core.create_page(self.doc, "A3", "Landscape")
        g = core.add_standard_views(page, [part])
        self.doc.recompute()
        d = self._dim(page, g.Anchor, "DistanceY",
                      lambda vs: (min(vs, key=lambda t: (t[1].Point.y, t[1].Point.x)),
                                  max(vs, key=lambda t: (t[1].Point.y, -t[1].Point.x))))
        real = standards.text_style
        try:
            standards.text_style = lambda dim: "ASME Referencing"
            x, y = float(d.X), float(d.Y)
            dims.set_dimension(d, before="⌀", after=" (2X)", decimals=1, tol="deviation",
                               upper=0.1, lower=0.0)
            self.assertFalse(standards.keep_text_clear(d))      # level text: its height fits
            self.assertEqual((float(d.X), float(d.Y)), (x, y))
            standards.text_style = lambda dim: "ISO Oriented"
            # turned along a short line, the same text has to go outside
            d.FormatSpec = "⌀%.1f (2X) WITH A LONG NOTE"
            self.assertTrue(standards.keep_text_clear(d))
        finally:
            standards.text_style = real

    def test_opposite_tapped_holes_are_two(self):
        import Part
        from DrawingKitTools import holes
        o = self._cut(Part.makeBox(40, 40, 30),
                      Part.makeCylinder(7, 40, App.Vector(0, 20, 15), App.Vector(1, 0, 0)),
                      Part.makeCylinder(1.25, 30, App.Vector(20, 20, 0), App.Vector(0, 0, 1)))
        hs = [h for h in holes.find_holes(o.Shape) if abs(h.radius - 1.25) < 1e-6]
        self.assertEqual(len(hs), 2)
        self.assertTrue(all(h.through for h in hs))
        self.assertEqual(len(holes.group_holes(hs)), 1)

    def test_port_into_a_gallery_is_not_thru(self):
        import Part
        from DrawingKitTools import holes
        o = self._cut(Part.makeBox(100, 20, 10),
                      Part.makeCylinder(0.75, 90, App.Vector(10, 10, 3), App.Vector(1, 0, 0)),
                      Part.makeCylinder(0.5, 7, App.Vector(50, 10, 3), App.Vector(0, 0, 1)))
        port = [h for h in holes.find_holes(o.Shape) if abs(h.radius - 0.5) < 1e-6][0]
        self.assertFalse(port.through)
        self.assertAlmostEqual(port.shown_depth, 7.0, places=3)       # to the gallery's axis
        self.assertIn("↧ 7", holes.callout_text([port]))

    def test_stepped_bore_depths_from_the_face(self):
        import Part
        from DrawingKitTools import holes
        ax = App.Vector(1, 0, 0)
        o = self._cut(Part.makeBox(40, 40, 40, App.Vector(0, -20, -20)),
                      Part.makeCylinder(10, 5, App.Vector(0, 0, 0), ax),
                      Part.makeCylinder(8, 10, App.Vector(5, 0, 0), ax),
                      Part.makeCylinder(5, 15, App.Vector(15, 0, 0), ax),
                      Part.makeCylinder(8, 10, App.Vector(30, 0, 0), ax))
        hs = {(round(h.radius, 3), round(h.centre.dot(ax) + h.t0, 3)): h
              for h in holes.find_holes(o.Shape)}
        self.assertTrue(hs[(5.0, 15.0)].through)
        self.assertAlmostEqual(hs[(10.0, 0.0)].shown_depth, 5.0)
        self.assertAlmostEqual(hs[(8.0, 5.0)].shown_depth, 15.0)     # from the left face
        self.assertAlmostEqual(hs[(8.0, 30.0)].shown_depth, 10.0)    # from the right face

    def test_gear_cut_on_a_chamfered_shaft(self):
        from PartDesign import InvoluteGearFeature
        from DrawingKitTools import gears
        body = self.doc.addObject("PartDesign::Body", "GearBody")
        g = InvoluteGearFeature.makeInvoluteGear("GearProfile")
        body.addObject(g)
        g.NumberOfTeeth = 30
        g.Modules = 1.0
        self.doc.recompute()
        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile = g
        pad.Length = 8
        self.doc.recompute()
        import Part
        shaft = Part.makeCylinder(6, 48, App.Vector(0, 0, -20), App.Vector(0, 0, 1))
        shaft = shaft.makeChamfer(1.0, [e for e in shaft.Edges if "Circle" in e.Curve.TypeId])
        whole = body.Shape.fuse(shaft).removeSplitter()
        info = gears.gear_info(whole)
        self.assertIsNotNone(info)
        self.assertAlmostEqual(info["tip_r"], 16.0, places=2)
        self.assertAlmostEqual(info["pitch_r"], 15.0, places=1)

    def test_parts_inside_a_sub_assembly_are_hatched_each(self):
        import Part
        from DrawingKitTools import hatching
        sub = self.doc.addObject("App::Part", "Sub")
        sub.addProperty("App::PropertyString", "PartNumber")
        sub.PartNumber = "SUB-1"
        a = self.doc.addObject("Part::Feature", "Inner")
        a.Shape = Part.makeBox(10, 10, 10)
        b = self.doc.addObject("Part::Feature", "Outer")
        b.Shape = Part.makeBox(10, 10, 10, App.Vector(10, 0, 0))
        sub.addObject(a)
        sub.addObject(b)
        top = self.doc.addObject("App::Part", "Top")
        top.addObject(sub)
        c = self.doc.addObject("Part::Feature", "Base")
        c.Shape = Part.makeBox(20, 10, 5, App.Vector(0, 0, -5))
        top.addObject(c)
        self.doc.recompute()

        class Sec:
            Source = [top]
        self.assertEqual(sorted(p.Name for p in hatching.section_parts(Sec)),
                         ["Base", "Inner", "Outer"])


class TestExplodedView(DocTest):
    """Exploded views: parts moved apart in the order they go together."""

    def setUp(self):
        super().setUp()
        import Part
        self.asm = self.doc.addObject("App::Part", "Assembly")

        def add(name, shape):
            o = self.doc.addObject("Part::Feature", name)
            o.Shape = shape
            self.asm.addObject(o)
            return o
        plate = Part.makeBox(100, 60, 10)
        for x in (20, 80):
            plate = plate.cut(Part.makeCylinder(3.3, 10, App.Vector(x, 30, 0)))
        self.plate = add("Plate", plate)
        for i, x in enumerate((20, 80)):
            sfx = "%03d" % i if i else ""
            add("Bolt" + sfx, Part.makeCylinder(3, 25, App.Vector(x, 30, -8)).fuse(
                Part.makeCylinder(5, 4, App.Vector(x, 30, 12))))
            add("Washer" + sfx, Part.makeCylinder(6, 2, App.Vector(x, 30, 10)).cut(
                Part.makeCylinder(3.2, 2, App.Vector(x, 30, 10))))
            add("Nut" + sfx, Part.makeCylinder(5, 5, App.Vector(x, 30, -6)).cut(
                Part.makeCylinder(3, 5, App.Vector(x, 30, -6))))
        self.doc.recompute()
        self.page = core.create_page(self.doc, "A3", "Landscape")

    def test_parts_come_off_in_order(self):
        from DrawingKitTools import explode
        parts = explode.parts_of(self.asm)
        shapes = [core.shape_of(p) for p in parts]
        ax = explode.auto_axis(shapes)
        self.assertAlmostEqual(abs(ax.z), 1.0)                 # the bolts' axis
        d = dict(zip([p.Name for p in parts], explode.plan(shapes, ax)))
        self.assertEqual(d["Plate"], 0.0)                      # the biggest part stays
        self.assertGreater(d["Washer"], 0.0)
        self.assertGreater(d["Bolt"], d["Washer"])            # the washer comes off first
        self.assertLess(d["Nut"], 0.0)                         # the nut drops below
        # the bolt lifts clear of the washer: its foot above the washer's top
        self.assertGreater(-8 + d["Bolt"], 12 + d["Washer"])

    def test_view_parts_list_and_update(self):
        import Part
        from DrawingKitTools import drafting, explode
        v = explode.add_exploded_view(self.page, self.asm)
        self.doc.recompute()
        self.assertTrue(explode.is_exploded(v))
        self.assertEqual(v.TypeId, "TechDraw::DrawViewPart")   # never a projection group
        self.assertEqual(sorted(o.Name for o in self.asm.Group),
                         sorted(["Plate", "Bolt", "Washer", "Nut", "Bolt001", "Washer001", "Nut001"]))
        mine = [(i["item"], i["name"], i["qty"]) for i in drafting.bom_items(v.Source)]
        theirs = [(i["item"], i["name"], i["qty"]) for i in drafting.bom_items([self.asm])]
        self.assertEqual(mine, theirs)
        self.assertEqual(mine[0], (1, "Plate", 1))
        # each link sits where its part is, moved by its distance
        c = explode.container_of(v)
        offs = explode.offsets(c)
        for link in c.Group:
            part = explode.original(link)
            want = core.shape_of(part).BoundBox.Center + offs[part.Name]
            self.assertLess((Part.getShape(link).BoundBox.Center - want).Length, 1e-6, link.Label)
        self.assertEqual(len(explode.trail_segments(v)), 6)     # every part but the plate
        before = offs["Bolt"].z
        explode.update(v, spread=2.0)
        self.assertGreater(explode.offsets(c)["Bolt"].z, before)
        explode.move_part(v, self.doc.getObject("Nut"), App.Vector(0, 0, -10))
        self.assertAlmostEqual(explode.offsets(c)["Nut"].z - explode.offsets(c)["Nut001"].z, -10.0)
        name = c.Name
        explode.remove(v)
        self.assertIsNone(self.doc.getObject(name))
        self.assertEqual(len(self.asm.Group), 7)

    def test_sub_assembly_moves_as_one_item(self):
        import Part
        from DrawingKitTools import drafting, explode
        sub = self.doc.addObject("App::Part", "Sub")
        sub.addProperty("App::PropertyString", "PartNumber")
        sub.PartNumber = "SUB-1"
        a = self.doc.addObject("Part::Feature", "Pin")
        a.Shape = Part.makeCylinder(2, 30, App.Vector(50, 30, 10))
        b = self.doc.addObject("Part::Feature", "Cap")
        b.Shape = Part.makeCylinder(5, 3, App.Vector(50, 30, 40))
        sub.addObject(a)
        sub.addObject(b)
        self.asm.addObject(sub)
        self.doc.recompute()
        v = explode.add_exploded_view(self.page, self.asm)
        self.doc.recompute()
        names = [i["name"] for i in drafting.bom_items(v.Source)]
        self.assertEqual(names, [i["name"] for i in drafting.bom_items([self.asm])])
        self.assertIn("Sub", names)
        self.assertNotIn("Pin", names)

    def _link(self, view, name):
        from DrawingKitTools import explode
        return [l for l in explode.container_of(view).Group
                if explode.original(l).Name == name][0]

    def test_drag_a_part_keeps_the_rest_still(self):
        from DrawingKitTools import drafting, explode
        v = explode.add_exploded_view(self.page, self.asm)
        self.doc.recompute()
        bolt, plate = self._link(v, "Bolt"), self._link(v, "Plate")
        import Part
        from DrawingKitTools import annot
        bb = explode.part_outline(v, bolt)
        head = annot.view_point(v, core.model_to_local(v, Part.getShape(bolt).BoundBox.Center))
        self.assertEqual(explode.original(explode.part_under(v, *head)).Name, "Bolt")
        # the explode axis (z) is drawn straight up in the isometric view: a
        # drag up 10 mm moves the bolt 10 mm up the paper, a drag across none
        move = explode.drag_move(v, 0.0, 10.0)
        self.assertLess(abs(move.x) + abs(move.y), 1e-9)
        mx, my = explode.drawn_move(v, move)
        self.assertAlmostEqual(mx, 0.0, places=6)
        self.assertAlmostEqual(my, 10.0, places=6)
        self.assertLess(explode.drag_move(v, 10.0, 0.0).Length, 1e-9)
        # balloons on the bolt and on the plate
        pb = explode.part_outline(v, plate)
        on_plate = annot.view_point(v, core.model_to_local(
            v, Part.getShape(plate).BoundBox.Center + App.Vector(0, 0, 5)))   # its top, mid-way
        self.assertEqual(explode.original(explode.part_under(v, *on_plate)).Name, "Plate")
        b_bolt = drafting.add_balloon(self.page, v, head, (head[0] + 20, head[1] + 10), "2")
        b_plate = drafting.add_balloon(self.page, v, on_plate, (on_plate[0] - 30, on_plate[1]), "1")
        self.doc.recompute()

        def origin(b):
            cx, cy = core.view_center(v)
            s = core.view_scale(v)
            return cx + float(b.OriginX) * s, cy + float(b.OriginY) * s

        explode.drag_part(v, bolt, move)
        self.doc.recompute()
        pb2 = explode.part_outline(v, plate)
        for a, b in zip(pb, pb2):
            self.assertAlmostEqual(a, b, places=3)             # the plate stays put
        bb2 = explode.part_outline(v, bolt)
        self.assertAlmostEqual(bb2[1] - bb[1], 10.0, places=3)   # the bolt went up 10 mm
        self.assertAlmostEqual(bb2[0], bb[0], places=3)
        ox, oy = origin(b_bolt)
        self.assertAlmostEqual(ox, head[0], places=3)
        self.assertAlmostEqual(oy, head[1] + 10.0, places=3)  # its balloon with it
        ox, oy = origin(b_plate)
        self.assertAlmostEqual(ox, on_plate[0], places=3)
        self.assertAlmostEqual(oy, on_plate[1], places=3)
        # the bolt's trail line runs on to where it is now; put back, as planned
        c = explode.container_of(v)
        self.assertGreater(explode.offsets(c)["Bolt"].z, explode.offsets(c)["Bolt001"].z)
        explode.update(v, moves={})
        self.assertAlmostEqual(explode.offsets(c)["Bolt"].z, explode.offsets(c)["Bolt001"].z)


class TestSideHoleCallouts(DocTest):
    """Holes seen from the side (radial holes in a turned part) get a leader
    callout when asked for."""

    def test_radial_holes_get_one_callout(self):
        import Part
        from DrawingKitTools import annot, holes
        tube = Part.makeCylinder(8, 60, App.Vector(0, 0, 0), App.Vector(1, 0, 0)).cut(
            Part.makeCylinder(4, 60, App.Vector(0, 0, 0), App.Vector(1, 0, 0)))
        for x in (15, 45):
            tube = tube.cut(Part.makeCylinder(1.5, 20, App.Vector(x, 0, -10), App.Vector(0, 0, 1)))
        o = self.doc.addObject("Part::Feature", "Tube")
        o.Shape = tube
        self.doc.recompute()
        page = core.create_page(self.doc, "A3", "Landscape")
        d, x = core.orientation("Front")
        v = core.insert_view(page, [o], d, x, (150, 150))
        self.doc.recompute()
        self.assertEqual(holes.add_callouts(page, v), [])          # end-on only: none here
        made = holes.add_callouts(page, v, side=True)
        self.assertEqual(len(made), 1)                               # not the bore down the axis
        text = annot._params(made[0])["lines"][0]
        self.assertTrue(text.startswith("4X "), text)              # through both walls, twice
        self.assertIn("THRU", text)

    def test_callout_places_can_be_asked_for(self):
        import Part
        from DrawingKitTools import annot, holes
        tube = Part.makeCylinder(8, 60, App.Vector(0, 0, 0), App.Vector(1, 0, 0)).cut(
            Part.makeCylinder(4, 60, App.Vector(0, 0, 0), App.Vector(1, 0, 0)))
        tube = tube.cut(Part.makeCylinder(1.5875, 20, App.Vector(30, 0, -10), App.Vector(0, 0, 1)))
        o = self.doc.addObject("Part::Feature", "Tube")
        o.Shape = tube
        self.doc.recompute()
        page = core.create_page(self.doc, "A3", "Landscape")
        d, x = core.orientation("Front")
        v = core.insert_view(page, [o], d, x, (150, 150))
        self.doc.recompute()
        made = holes.add_callouts(page, v, side=True, decimals=3)
        self.assertIn("3.175 THRU", annot._params(made[0])["lines"][0])
        self.assertEqual(holes.fill_value("⌀%.3f THRU", 3.175), "⌀3.175 THRU")
        self.assertEqual(holes.fill_value("⌀%.2w THRU", 3.175), "⌀3.17 THRU")


class TestForgeBatch6(DocTest):
    """Forge's problems 11-13 (1 December, second pass)."""

    def _tall(self, page):
        import Part
        part = self.doc.addObject("Part::Feature", "Tall")
        part.Shape = Part.makeBox(100, 30, 43.6)
        self.doc.recompute()
        g = core.add_standard_views(page, [part])
        self.doc.recompute()
        return g.Anchor

    def _dim(self, page, view, kind, pick):
        from DrawingKitTools import dimrefs
        vs = list(dimrefs._all(view, "Vertex"))
        a, b = pick(vs)
        d = self.doc.addObject("TechDraw::DrawViewDimension", "Dim")
        d.Type = kind
        page.addView(d)
        d.References2D = [(view, "Vertex%d" % a[0]), (view, "Vertex%d" % b[0])]
        self.doc.recompute()
        return d

    def test_level_text_beside_a_view_goes_past_the_end(self):
        from DrawingKitTools import annot, dims, standards
        page = core.create_page(self.doc, "A3", "Landscape")
        v = self._tall(page)
        d = self._dim(page, v, "DistanceY",
                      lambda vs: (min(vs, key=lambda t: (t[1].Point.y, -t[1].Point.x)),
                                  max(vs, key=lambda t: (t[1].Point.y, t[1].Point.x))))
        real = standards.text_style
        try:
            standards.text_style = lambda dim: "ASME Inlined"
            dims.set_dimension(d, decimals=2, tol="deviation", upper=0.0, lower=0.02)
            cx, cy = core.view_center(v)
            b = core.view_box(v)
            p0, p1, _u = annot.dimension_ends(d)
            mid = (p0[1] + p1[1]) / 2.0 - cy
            d.X, d.Y = b[2] + 6.0 - cx, mid          # line 6 mm beside the view
            self.assertTrue(standards.keep_text_clear(d))
            self.assertGreater(abs(float(d.Y) - mid), 10.0)      # past an end
            d.X, d.Y = b[2] + 40.0 - cx, mid         # well clear: text stays
            self.assertFalse(standards.keep_text_clear(d))
        finally:
            standards.text_style = real

    def test_short_dimension_leaves_room_for_the_arrow_tails(self):
        import Part
        from DrawingKitTools import standards
        page = core.create_page(self.doc, "A3", "Landscape")
        from DrawingKitTools import annot
        part = self.doc.addObject("Part::Feature", "Bar")
        part.Shape = Part.makeBox(8, 10, 10)
        self.doc.recompute()
        v = core.insert_view(page, [part], App.Vector(0, 0, 1), App.Vector(1, 0, 0), (130, 150))
        self.doc.recompute()
        d = self._dim(page, v, "DistanceX",
                      lambda vs: (min(vs, key=lambda t: (t[1].Point.x, t[1].Point.y)),
                                  max(vs, key=lambda t: (t[1].Point.x, -t[1].Point.y))))
        d.FormatSpec = "%.1f"
        p0, p1, _u = annot.dimension_ends(d)
        span = p1[0] - p0[0]
        cx, cy = core.view_center(v)
        real, real_arrow = standards.text_style, standards._arrow_size
        try:
            standards.text_style = lambda dim: "ASME Inlined"
            # TechDraw draws each arrow with a tail twice its length, across
            # the text if it is in the way: arrows a quarter of the span
            # long leave no room for it, small ones do
            for arrow, thrown in ((span / 4.0, True), (1.0, False)):
                standards._arrow_size = lambda dim, a=arrow: a
                d.X, d.Y = (p0[0] + p1[0]) / 2.0 - cx, 12.0
                self.assertEqual(standards.keep_text_clear(d), thrown, arrow)
        finally:
            standards.text_style, standards._arrow_size = real, real_arrow


class TestForgeBatch7(TestForgeBatch6):
    """Forge's problems 14-16 (1 December, third pass)."""

    def _bar(self, page, length=8):
        import Part
        part = self.doc.addObject("Part::Feature", "Bar")
        part.Shape = Part.makeBox(length, 10, 10)
        self.doc.recompute()
        v = core.insert_view(page, [part], App.Vector(0, 0, 1), App.Vector(1, 0, 0), (130, 150))
        self.doc.recompute()
        d = self._dim(page, v, "DistanceX",
                      lambda vs: (min(vs, key=lambda t: (t[1].Point.x, t[1].Point.y)),
                                  max(vs, key=lambda t: (t[1].Point.x, -t[1].Point.y))))
        d.FormatSpec = "%.1f"
        return v, d

    def test_thrown_level_text_clears_the_arrow_tail(self):
        from DrawingKitTools import annot, standards, clearance
        page = core.create_page(self.doc, "A3", "Landscape")
        v, d = self._bar(page)
        p0, p1, _u = annot.dimension_ends(d)
        cx, cy = core.view_center(v)
        real = standards.text_style
        try:
            standards.text_style = lambda dim: "ASME Inlined"
            fs = clearance._dim_font(d)
            room = standards.tail_room(d, fs)
            self.assertGreaterEqual(room, 2 * standards._arrow_size(d))
            # asked 3 mm right of the span: moved out past the tail
            d.X, d.Y = p1[0] + 3.0 - cx, 12.0
            self.assertTrue(standards.keep_text_clear(d))
            b = clearance.dimension_label_box(d)
            # the text's near edge past the tail (the box is a little wider)
            self.assertGreater(b[0] + 1.0, p1[0] + 2 * standards._arrow_size(d))
            # already clear: left alone
            self.assertFalse(standards.keep_text_clear(d))
        finally:
            standards.text_style = real

    def test_level_line_counts_as_level(self):
        # fit_text_style keeps such a line Inlined (it needs the GUI)
        from DrawingKitTools import standards
        page = core.create_page(self.doc, "A3", "Landscape")
        v, d = self._bar(page)
        self.assertTrue(standards._level_line(d))
        d.Type = "DistanceY"
        self.doc.recompute()
        self.assertFalse(standards._level_line(d))

    def test_inch_symmetric_tolerance_is_written_with_the_value(self):
        from DrawingKitTools import dims, textlayer
        d = self.doc.addObject("TechDraw::DrawViewDimension", "Dim")
        real = dims.no_leading_zero
        try:
            dims.no_leading_zero = lambda: True
            d.Type = "Distance"
            d.FormatSpec = "%.3f"
            d.EqualTolerance = True
            d.ArbitraryTolerances = True
            d.OverTolerance = 0.002
            d.UnderTolerance = -0.002
            d.FormatSpecOverTolerance = ".002"
            self.assertEqual(dims.equal_tolerance_text(d), " ± .002")
            self.assertTrue(dims.style_value(d, value=0.640 * 25.4))
            self.assertEqual(d.FormatSpec, ".640 ± .002")
            # the value alone where the text layer asks for it, and the
            # written-out value is still DrawingKit's (not typed by hand)
            self.assertEqual(textlayer.printed_text(d), ".640")
            self.assertFalse(dims.style_value(d, value=0.640 * 25.4))
            self.assertEqual(dims.read_dimension(d)["tol"], "symmetric")
            d.EqualTolerance = False
            self.assertEqual(dims.equal_tolerance_text(d), "")
        finally:
            dims.no_leading_zero = real

    def test_datum_box_steps_aside_from_text_past_its_end(self):
        from DrawingKitTools import annot, clearance
        real = clearance.dimension_label_box
        try:
            # text past the end at (10, 0), along +x: aside, away from it
            clearance.dimension_label_box = lambda dim: (14.0, 1.0, 24.0, 5.0)
            ox, oy = annot._datum_off_dimension(None, 10.0, 0.0, (1.0, 0.0))
            self.assertAlmostEqual(ox, annot.DATUM_ASIDE[0])
            self.assertAlmostEqual(oy, -annot.DATUM_ASIDE[1])
            # text between the arrows: straight out
            clearance.dimension_label_box = lambda dim: (0.0, 1.0, 6.0, 5.0)
            self.assertEqual(annot._datum_off_dimension(None, 10.0, 0.0, (1.0, 0.0)),
                             (annot.DATUM_OUT, 0.0))
        finally:
            clearance.dimension_label_box = real
