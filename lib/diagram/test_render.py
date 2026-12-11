#!/usr/bin/env python3
"""Tests for the SVG post-processing. Everything here works on hand-written SVG snippets,
so it needs no d2 binary — test_reference.py covers the real pipeline.

The `pin_intrinsic` cases are the important ones. Without that step a page's
`max-width:100%` is not a cap at all and the browser enlarges the drawing, which is a bug
that looks exactly like "the diagram's font is too big".

Run: `python3 lib/diagram/test_render.py`
"""
import contextlib
import io
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from lib.diagram import d2, d2 as d2mod, palette, render


class TestPinIntrinsic(unittest.TestCase):
    def test_width_and_height_come_from_the_viewbox(self):
        out = render.pin_intrinsic('<svg viewBox="0 0 474 560"><g/></svg>')
        self.assertIn('width="474"', out)
        self.assertIn('height="560"', out)

    def test_an_existing_intrinsic_size_is_left_alone(self):
        svg = '<svg width="100" height="50" viewBox="0 0 474 560"><g/></svg>'
        self.assertEqual(render.pin_intrinsic(svg), svg)

    def test_a_percentage_width_is_replaced(self):
        """`width="100%"` is not an intrinsic size — the browser still stretches it."""
        out = render.pin_intrinsic('<svg width="100%" viewBox="0 0 474 560"><g/></svg>')
        self.assertNotIn('width="100%"', out)
        self.assertIn('width="474"', out)

    def test_a_negative_viewbox_origin_is_handled(self):
        """d2 pads its output, so the origin is routinely negative."""
        out = render.pin_intrinsic('<svg viewBox="-8 -8 474 560"><g/></svg>')
        self.assertIn('width="474"', out)

    def test_without_a_viewbox_it_gives_up_rather_than_inventing_a_size(self):
        svg = "<svg><g/></svg>"
        self.assertEqual(render.pin_intrinsic(svg), svg)

    def test_the_body_of_the_svg_is_untouched(self):
        out = render.pin_intrinsic('<svg viewBox="0 0 10 20"><rect fill="#e8effc"/></svg>')
        self.assertIn('<rect fill="#e8effc"/>', out)


class TestNamespaceIds(unittest.TestCase):
    """d2 scopes its CSS per diagram but not its marker ids, so two diagrams on one page
    collide and the second borrows the first's arrowheads."""

    def test_ids_are_prefixed(self):
        out = render.postprocess('<svg id="root"><marker id="arrow"/></svg>', "one",
                                 theme_vars=False)
        self.assertIn('id="one-root"', out)
        self.assertIn('id="one-arrow"', out)

    def test_url_references_follow_the_rename(self):
        out = render.postprocess('<svg><marker id="a"/><path marker-end="url(#a)"/></svg>',
                                 "one", theme_vars=False)
        self.assertIn("url(#one-a)", out)

    def test_href_references_follow_the_rename(self):
        out = render.postprocess('<svg><use href="#a"/></svg>', "one", theme_vars=False)
        self.assertIn('href="#one-a"', out)

    def test_two_diagrams_do_not_collide(self):
        svg = '<svg><marker id="arrow"/></svg>'
        one = render.postprocess(svg, "one", theme_vars=False)
        two = render.postprocess(svg, "two", theme_vars=False)
        self.assertNotIn('id="one-arrow"', two)
        self.assertNotIn('id="two-arrow"', one)


class TestDropLabelWashes(unittest.TestCase):
    """d2 0.11's label washes, in the markup it writes them in."""

    ROUTE = '<path d="M 0 10 L 100 10" class="connection" mask="url(#d2-1)"/>'
    WASH = '<rect x="30" y="2" width="40" height="21" rx="4" fill="#FFFFFF" ' \
           'class="edge-label-wash fill-N7"/>'
    LABEL = '<text x="50" y="15" class="text">owns</text>'
    STYLE = '<style>.edge-label-wash{fill-opacity:0.86}</style>'

    def test_the_wash_goes_and_the_route_and_label_stay(self):
        svg = f'<svg>{self.STYLE}<g class="e">{self.ROUTE}{self.WASH}{self.LABEL}</g></svg>'
        out = render._drop_label_washes(svg)
        self.assertIn(self.ROUTE + self.LABEL, out)
        self.assertNotIn("<rect", out)

    def test_a_drawing_without_washes_is_left_alone(self):
        svg = f'<svg>{self.STYLE}<g class="e">{self.ROUTE}{self.LABEL}</g></svg>'
        self.assertEqual(render._drop_label_washes(svg), svg)

    def test_a_wash_in_an_unknown_form_is_refused(self):
        svg = f'<svg><g>{self.WASH.replace("/>", "></rect>")}</g></svg>'
        with self.assertRaises(render.RenderError):
            render._drop_label_washes(svg)


class TestDropCrossingGaps(unittest.TestCase):
    """d2 0.10's crossing gaps, in the markup it writes them in."""

    ROUTE = ('<path d="M 0 10 L 100 10" class="connection" mask="url(#d2-1)"/>')
    LABEL = '<text x="50" y="15" class="text-italic">owns</text>'
    LABEL_MASK = ('<mask id="d2-1" x="0" y="0" width="100" height="100">'
                  '<rect x="0" y="0" width="100" height="100" fill="white"/></mask>')
    MASKS = (LABEL_MASK +
             '<mask id="d2-1-cg4" x="0" y="0" width="100" height="100">'
             '<rect x="0" y="0" width="100" height="100" fill="white"/>'
             '<rect x="40" y="5" width="8" height="10" fill="black"/></mask>')

    def test_a_gapped_route_comes_back_as_a_bare_path_beside_its_label(self):
        svg = (f'<svg><g class="e"><g mask="url(#d2-1-cg4)">{self.ROUTE}</g>{self.LABEL}</g>'
               f"{self.MASKS}</svg>")
        out = render._drop_crossing_gaps(svg)
        self.assertIn(self.ROUTE + self.LABEL, out)
        self.assertNotIn("-cg4", out)
        self.assertIn('<mask id="d2-1"', out, "the label mask is not a crossing gap")

    def test_a_drawing_without_gaps_is_left_alone(self):
        svg = f'<svg><g class="e">{self.ROUTE}{self.LABEL}</g>{self.LABEL_MASK}</svg>'
        self.assertEqual(render._drop_crossing_gaps(svg), svg)

    def test_a_gap_in_an_unknown_form_is_refused(self):
        svg = (f'<svg><g mask="url(#d2-1-cg4)" opacity="1">{self.ROUTE}</g>'
               f"{self.MASKS}</svg>")
        with self.assertRaises(render.RenderError):
            render._drop_crossing_gaps(svg)


class TestCalloutRetarget(unittest.TestCase):
    """d2 paints the callout plain white with a grey hairline and offers no styling hook,
    so its colours are retargeted by matching that exact attribute pair."""

    SVG = f'<svg><rect {render.CALLOUT_ATTRS} x="1"/></svg>'

    def test_the_callout_gets_the_page_colours(self):
        out = render.postprocess(self.SVG, "d", theme_vars=False)
        self.assertIn("var(--d-callout-bg)", out)
        self.assertIn("var(--d-callout-br)", out)

    def test_the_callout_is_tagged_so_host_css_can_select_it(self):
        out = render.postprocess(self.SVG, "d", theme_vars=False)
        self.assertIn('class="d2-callout"', out)

    def test_d2s_own_paint_is_gone(self):
        out = render.postprocess(self.SVG, "d", theme_vars=False)
        self.assertNotIn(render.CALLOUT_ATTRS, out)

    def test_the_retarget_runs_before_colour_substitution(self):
        """Otherwise #DEE1EB is already a var() and the attribute pair no longer matches."""
        out = render.postprocess(self.SVG, "d", theme_vars=True)
        self.assertIn("var(--d-callout-bg)", out)
        self.assertIn('class="d2-callout"', out)

    def test_an_ordinary_white_shape_is_not_mistaken_for_a_callout(self):
        out = render.postprocess('<svg><rect fill="white" stroke="#6b6b6b"/></svg>', "d",
                                 theme_vars=False)
        self.assertNotIn("d2-callout", out)


class TestPostprocessContract(unittest.TestCase):
    def test_content_before_the_svg_tag_is_dropped(self):
        """d2 emits an XML declaration that must not end up mid-page."""
        out = render.postprocess('<?xml version="1.0"?><svg viewBox="0 0 1 1"/>', "d",
                                 theme_vars=False)
        self.assertTrue(out.startswith("<svg"))

    def test_missing_svg_raises_rather_than_returning_junk(self):
        with self.assertRaises(render.RenderError):
            render.postprocess("not an svg at all", "d")

    def test_theme_vars_can_be_switched_off(self):
        svg = '<svg viewBox="0 0 1 1"><rect fill="#e8effc"/></svg>'
        self.assertIn('fill="#e8effc"', render.postprocess(svg, "d", theme_vars=False))
        self.assertIn("var(--d-client-bg)", render.postprocess(svg, "d", theme_vars=True))


class TestNaturalSize(unittest.TestCase):
    def test_it_prefers_the_pinned_size(self):
        self.assertEqual(render.natural_size('<svg width="10" height="20" '
                                             'viewBox="0 0 100 200"/>'), (10.0, 20.0))

    def test_it_falls_back_to_the_viewbox(self):
        self.assertEqual(render.natural_size('<svg viewBox="0 0 100 200"/>'),
                         (100.0, 200.0))

    def test_points_are_converted_to_css_pixels(self):
        width, height = render.natural_size('<svg width="75pt" height="150pt"/>')
        self.assertAlmostEqual(width, 100.0)
        self.assertAlmostEqual(height, 200.0)

    def test_an_unmeasurable_svg_reports_none(self):
        self.assertEqual(render.natural_size("<svg/>"), (None, None))


class TestHostCss(unittest.TestCase):
    """The SVG cannot fix these itself; an SVG opened standalone still clips its callouts."""

    def test_it_resets_the_callout_paragraph_margin(self):
        self.assertIn("margin:0", render.HOST_CSS)

    def test_it_supplies_a_font_family_for_the_callout(self):
        self.assertIn("font-family", render.HOST_CSS)

    def test_it_lets_the_callout_shadow_escape_the_viewbox(self):
        self.assertIn("overflow:visible", render.HOST_CSS)

    def test_callout_fill_opacity_stays_at_or_above_the_measured_floor(self):
        """The contrast gate measures the solid colour, so heavier transparency drifts."""
        import re
        rules = {"the page's light rule": render.HOST_CSS,
                 "the page's dark rule": render.callout_dark_css(),
                 **{f"the standalone {theme} image": css
                    for theme, css in render.STANDALONE_CALLOUT.items()}}
        for where, css in rules.items():
            values = re.findall(r"fill-opacity:\s*([\d.]+)", css)
            self.assertTrue(values, f"no fill-opacity in {where}")
            for value in values:
                self.assertGreaterEqual(float(value), 0.94, where)

    def test_page_css_bundles_the_vars_and_the_host_rules(self):
        css = render.page_css()
        self.assertIn("--d-callout-bg", css)
        self.assertIn(".d2-callout", css)


class TestCssPerContainer(unittest.TestCase):
    """A page may render the same diagram in more than one container — an inline card and a
    click-to-enlarge overlay. The rules are scoped, so each container needs its own copy, and
    which half it needs depends on whether it sizes the drawing itself."""

    def test_the_content_rules_bind_to_whatever_container_is_asked_for(self):
        css = render.content_css(".lightbox")
        self.assertIn(".lightbox foreignObject", css)
        self.assertNotIn(".diagram ", css)

    def test_the_content_rules_carry_everything_a_callout_needs_to_render(self):
        """All three halves of the same bug: the paragraph reset, the font the box was measured
        with, and room for the shadow. A container missing these draws a callout as an empty
        box, which reads as a fault in the diagram."""
        css = render.content_css(".lightbox")
        self.assertIn("margin:0", css)
        self.assertIn("font-family", css)
        self.assertIn("overflow:visible", css)

    def test_the_fitting_rule_is_not_part_of_the_content_rules(self):
        """`max-width:100%` caps the drawing at its container's width. In an overlay meant to
        show the figure large that undoes the enlargement, so it has to be possible to ship the
        content rules without it."""
        self.assertNotIn("max-width", render.content_css(".lightbox"))
        self.assertIn("max-width", render.fit_css(".lightbox"))

    def test_a_card_still_gets_both_halves_under_one_name(self):
        self.assertEqual(render.HOST_CSS, render.content_css() + render.fit_css())
        self.assertIn(".diagram svg{max-width:100%", render.HOST_CSS)

    def test_the_dark_callout_rule_scopes_to_a_container_as_well_as_a_theme(self):
        css = render.callout_dark_css("[data-theme=dark]", ".lightbox")
        self.assertIn("[data-theme=dark] .lightbox .d2-callout", css)


class TestCentreInBox(unittest.TestCase):
    """d2 pins its drawing to the top left of whatever box it is given. Invisible in a card,
    where the box IS the drawing's shape — and the whole defect in an overlay that sizes the
    drawing itself, which then shows a portrait figure against the left edge."""

    def test_d2s_top_left_alignment_becomes_centred(self):
        svg = ('<svg preserveAspectRatio="xMinYMin meet" viewBox="0 0 10 20">'
               "<svg/></svg>")
        self.assertIn('preserveAspectRatio="xMidYMid meet"', render.centre_in_box(svg))
        self.assertNotIn("xMinYMin", render.centre_in_box(svg))

    def test_only_the_root_tag_is_touched(self):
        """The nested <svg> d2 emits has no such attribute, so anything further in that looks
        like one belongs to the drawing and is not this function's to move."""
        svg = ('<svg preserveAspectRatio="xMinYMin meet"><g '
               'data-note=\'preserveAspectRatio="xMinYMin meet"\'/></svg>')
        out = render.centre_in_box(svg)
        self.assertEqual(out.count("xMidYMid"), 1)
        self.assertEqual(out.count("xMinYMin"), 1)

    def test_an_svg_without_the_attribute_is_left_alone(self):
        """The SVG default already is xMidYMid meet, so there is nothing to correct."""
        self.assertEqual(render.centre_in_box("<svg viewBox='0 0 1 1'/>"),
                         "<svg viewBox='0 0 1 1'/>")


class TestLayoutChoice(unittest.TestCase):
    """`render()` measures every candidate layout and keeps the better one. Choosing by kind was
    a guess that had to be wrong half the time: the reference diagrams are too big to lay out
    wide, a four-box one is too small to lay out tall."""

    def setUp(self):
        self.calls = []
        self._compile = render.compile_source
        self._post = render.postprocess

        def compile_source(source, pad=8, binary="d2", layers=None, edges=None):
            self.calls.append(source)
            # Landscape comes out wide and short, portrait tall and narrow — enough for the
            # ranking to have something to prefer. `self.natural` scales both, so a test can
            # make every candidate fail the column.
            w, h = (600, 300) if "direction: right" in source else (300, 600)
            w, h = w * self.natural, h * self.natural
            return (f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
                    '<text font-size="13">x</text></svg>')

        self.natural = 1

        render.compile_source = compile_source
        render.postprocess = lambda svg, name, theme_vars=True: svg

    def tearDown(self):
        render.compile_source = self._compile
        render.postprocess = self._post

    ARCH = {"kind": "architecture", "nodes": [{"id": "a", "role": "svc"}], "edges": []}

    def test_an_explicit_direction_is_honoured_without_a_search(self):
        render.render(dict(self.ARCH, direction="up"), name="x")
        self.assertEqual(len(self.calls), 1)
        self.assertIn("direction: up", self.calls[0])

    def test_a_sequence_is_not_searched_because_d2_ignores_its_direction(self):
        render.render({"kind": "sequence", "participants": [{"id": "a"}, {"id": "b"}],
                       "messages": [{"from": "a", "to": "b", "label": "x"}]}, name="x")
        self.assertEqual(len(self.calls), 1)

    def test_both_orientations_are_tried(self):
        render.render(self.ARCH, name="x")
        directions = {"down" if "direction: down" in c else "right" for c in self.calls}
        self.assertEqual(directions, {"down", "right"})

    def test_the_shorter_layout_wins(self):
        svg = render.render(self.ARCH, name="x")
        self.assertIn('height="300"', svg)      # the landscape stub

    def test_heights_within_a_bucket_are_decided_by_glyph_size(self):
        """Scaling a drawing down makes it physically shorter, so comparing heights exactly
        rewards shrinking: an 848px figure at 0.92 (11.9px text) beat the same one wrapped to
        722px at full size (13.0px). Only a real difference in height should outrank text."""
        self.assertEqual(render.HEIGHT_BUCKET, 100)
        near = [round(h / render.HEIGHT_BUCKET) for h in (186, 202)]
        self.assertEqual(near[0], near[1], "16px apart should tie on height")
        far = [round(h / render.HEIGHT_BUCKET) for h in (93, 643)]
        self.assertLess(far[0], far[1], "a 550px difference should not tie")

    def test_a_diagram_that_fits_keeps_its_labels_as_written(self):
        """Wrapping is a width lever, not an improvement: it is the last tie-break, so an
        equally good layout with the author's own labels wins."""
        spec = {"kind": "architecture",
                "nodes": [{"id": "a", "role": "svc"}, {"id": "b", "role": "svc"}],
                "edges": [{"from": "a", "to": "b", "label": "a rather long edge label"}]}
        svg = render.render(spec, name="x")
        self.assertEqual(len(self.calls), len(render.CANDIDATES))
        self.assertIn('height="300"', svg)       # landscape, unwrapped

    def test_every_candidate_is_measured_rather_than_stopping_at_the_first_that_fits(self):
        """An early exit got this exactly wrong once: a four-box chain fits stacked downward,
        so the search stopped and never found that wrapping fits it landscape and 7x shorter."""
        spec = {"kind": "architecture",
                "nodes": [{"id": "a", "role": "svc"}, {"id": "b", "role": "svc"}],
                "edges": [{"from": "a", "to": "b", "label": "a rather long edge label"}]}
        render.render(spec, name="x")
        self.assertEqual(len(self.calls), len(render.CANDIDATES),
                         "every candidate that differs must still be measured")

    def test_a_wrap_level_that_changes_nothing_is_not_compiled_twice(self):
        """`self.ARCH` has no edges at all, so no wrap width can alter its source. Compiling
        the same characters again cannot measure differently, so the rung is skipped — two
        renders for two directions instead of six. Not a heuristic: a dedup on the emitted
        source, which is why it cannot change which layout wins."""
        render.render(self.ARCH, name="x")
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(len(set(self.calls)), 2, "and they are the two directions")


def _page(hole=None, height=400):
    """One arrow with a head at the bottom, optionally with a gap cut into the line.

    `(70, 285, 60, 17)` sits over the last px of a line that ends at 300, which is the shape
    of a label that could not fit its leg: 5px of line survive past the head where 6 are
    wanted. A hole in the middle of the same line is an ordinary edge label.
    """
    rect = ("" if hole is None else
            f'<rect x="{hole[0]}" y="{hole[1]}" width="{hole[2]}" height="{hole[3]}" '
            'fill="black"></rect>')
    return (f'<svg viewBox="0 0 400 {height}" width="400" height="{height}">'
            '<path d="M 100 0 L 100 300" stroke="grey" fill="none" class="connection" '
            'style="stroke-width:2;" marker-end="url(#head)" mask="url(#m)" />'
            '<text font-size="13">x</text>'
            f'<mask id="m" maskUnits="userSpaceOnUse" x="0" y="0" width="400" height="{height}">'
            f'<rect x="0" y="0" width="400" height="{height}" fill="white"></rect>'
            f"{rect}</mask></svg>")


class TestLayerLadder(unittest.TestCase):
    """How much space a figure is given between its layers, and what it is allowed to buy.

    The rungs are the expensive part of a render — each one is a whole candidate search plus a
    browser launch — so what is tested here is as much when the ladder STOPS as when it climbs.
    """

    CLEAN = _page((70, 140, 60, 17))
    CRAMPED = _page((70, 285, 60, 17))

    def climb(self, *pages, **kwargs):
        """Serve one prepared `(svg, hidden)` per rung, recording which rungs were asked for."""
        self.asked = []

        def rung(layers):
            svg, hidden = pages[min(len(self.asked), len(pages) - 1)]
            self.asked.append(layers)
            return svg, hidden, 0.0, layers

        return render._climb_layers(rung, "x", **kwargs)

    def test_a_sound_drawing_is_not_laid_out_a_second_time(self):
        layers, svg, _spill, _payload = self.climb((self.CLEAN, False))
        self.assertEqual((self.asked, layers), ([d2.ELK_SPACING_LADDER[0]],
                                                d2.ELK_SPACING_LADDER[0]))
        self.assertEqual(svg, self.CLEAN)

    def test_unreadable_text_climbs(self):
        """The original reason for the ladder, and still the absolute one: a label lands in the
        gap between two layers, so at the tightest rung it can overlap what borders it."""
        layers, svg, _spill, _payload = self.climb((self.CLEAN, True), (self.CLEAN, False))
        self.assertEqual(layers, d2.ELK_SPACING_LADDER[1])

    def test_a_label_with_nowhere_to_sit_climbs_too(self):
        """The second reason, added because the repo ER had 126px of label on a 146px leg and
        needed 148: whichever end it gave up, the words ended against a 5px stub of line."""
        layers, svg, _spill, _payload = self.climb((self.CRAMPED, False), (self.CLEAN, False))
        self.assertEqual(self.asked, list(d2.ELK_SPACING_LADDER[:2]))
        self.assertEqual((layers, svg), (d2.ELK_SPACING_LADDER[1], self.CLEAN))

    def test_a_rung_that_fixes_nothing_is_not_kept(self):
        """Width is not spent on a defect it does not remove — the whole ladder is tried and
        the tightest rung still wins."""
        layers, _svg, _spill, _payload = self.climb((self.CRAMPED, False))
        self.assertEqual(self.asked, list(d2.ELK_SPACING_LADDER))
        self.assertEqual(layers, d2.ELK_SPACING_LADDER[0])

    def test_a_figure_already_past_the_page_rule_does_not_pay(self):
        """`size.RESCUE_H` lets a figure exceed the height gate to buy a fix, so one already
        over it has nothing left to spend — and the wider rung would be rendered, measured and
        refused on every single run."""
        tall = _page((70, 285, 60, 17), height=1400)
        layers, _svg, _spill, _payload = self.climb((tall, False))
        self.assertEqual(self.asked, [d2.ELK_SPACING_LADDER[0]])
        self.assertEqual(layers, d2.ELK_SPACING_LADDER[0])

    def test_a_standalone_image_has_no_height_to_be_out_of_pocket_against(self):
        """Same drawing, other target: a file is shown at natural size and the size gate drops
        the height rule for it, so the rung it could not afford embedded is available here."""
        tall = _page((70, 285, 60, 17), height=1400)
        layers, _svg, _spill, _payload = self.climb((tall, False), (self.CLEAN, False),
                                                    standalone=True)
        self.assertEqual(layers, d2.ELK_SPACING_LADDER[1])


class TestToolchain(unittest.TestCase):
    def test_a_missing_binary_is_reported_not_raised(self):
        problems = render.check_toolchain(binary="d2-does-not-exist")
        self.assertEqual(len(problems), 1)
        self.assertIn("not found", problems[0])

    def test_a_missing_binary_raises_when_actually_compiling(self):
        with self.assertRaises(render.RenderError):
            render.compile_source("a: A", binary="d2-does-not-exist")

    def test_the_pinned_version_is_recorded(self):
        """The recipe leans on undocumented behaviour, so the version is part of it."""
        self.assertEqual(render.PINNED_VERSION, "0.11.0")




class TestCaptionHeight(unittest.TestCase):
    """The PNG page reserves `TITLE_H` for its caption. Reserving more than the caption draws
    puts the surplus under the diagram, where it reads as the drawing having a bottom margin
    it does not have — measured at 7.4px on every standalone PNG, legend or not."""

    def test_the_reserved_height_is_the_css_added_up(self):
        pad = int(re.search(r"padding:(\d+)px", render.TITLE_CSS).group(1))
        line = int(re.search(r"line-height:(\d+)px", render.TITLE_CSS).group(1))
        self.assertEqual(render.TITLE_H, pad + line)

    def test_the_line_height_is_stated_rather_than_left_to_the_browser(self):
        """`font:600 15px …` with no line-height leaves the browser to pick one, and then no
        constant here can be right for every platform."""
        self.assertIn("line-height:", render.TITLE_CSS)


class TestLegendWiring(unittest.TestCase):
    """What `render` contributes to a legend: which colours it hands over, what type it sets
    them in, and that a legend it cannot draw never costs the caller the drawing."""

    ER = {"kind": "er", "legend": {"store": "queryable today", "ext": "grant pending"},
          "tables": [{"id": "a", "role": "store", "columns": [{"name": "id", "type": "text"}]},
                     {"id": "b", "role": "ext", "columns": [{"name": "id", "type": "text"}]}]}
    ARCH = {"kind": "architecture", "legend": {"store": "queryable today"},
            "nodes": [{"id": "db", "label": "DB", "role": "store"}]}

    def setUp(self):
        self.calls = []
        self.real = render.compact.add_legend
        render.compact.add_legend = lambda svg, entries, font, pad=8: (
            self.calls.append((entries, font)) or svg)

    def tearDown(self):
        render.compact.add_legend = self.real

    def test_a_table_kinds_swatch_takes_the_colour_a_table_is_painted_with(self):
        """One colour does a table's border, header and text, so that is the paint a reader
        is matching a swatch against — not the pastel a node box is filled with."""
        render._maybe_legend("<svg/>", self.ER, "er", False, 8)
        entries, font = self.calls[0]
        self.assertEqual([e[0] for e in entries], ["queryable today", "grant pending"])
        self.assertEqual(entries[0][1], palette.vars_for("store", table=True))
        self.assertEqual(entries[0][1], entries[0][2], "a table's swatch is one solid colour")
        self.assertEqual(font, render.d2mod.TABLE_FONT)

    def test_a_node_kinds_swatch_takes_the_fill_and_the_border(self):
        render._maybe_legend("<svg/>", self.ARCH, "arch", False, 8)
        entries, font = self.calls[0]
        self.assertEqual(entries[0][1:], palette.vars_for("store"))
        self.assertEqual(font, render.d2mod.BASE_FONT)

    def test_a_spec_with_no_legend_is_left_alone(self):
        render._maybe_legend("<svg/>", {"kind": "er", "tables": []}, "er", False, 8)
        self.assertEqual(self.calls, [])

    def test_a_legend_that_cannot_be_drawn_still_returns_the_drawing(self):
        """It is an annotation on a finished drawing, so refusing to hand one back over a
        legend would be the wrong trade — the warning tells the author to put the words in
        the prose instead."""
        def refuse(svg, entries, font, pad=8):
            raise render.compact.CompactError("no measurement for 'queryable today'")
        render.compact.add_legend = refuse
        with contextlib.redirect_stderr(io.StringIO()) as err:
            out = render._maybe_legend("<svg id='keep'/>", self.ER, "er", False, 8)
        self.assertEqual(out, "<svg id='keep'/>")
        self.assertIn("say so in the prose", err.getvalue())


class TestEdgeLabelsOfASpec(unittest.TestCase):
    """What `render._relax` offers back to one line, and in what order it finds them."""

    def test_it_finds_labels_whatever_the_kind_calls_its_edges(self):
        for key in ("edges", "transitions", "messages"):
            spec = {"kind": "x", key: [{"label": "one"}, {"label": "two"}]}
            self.assertEqual(render._edge_labels(spec), ["one", "two"], key)

    def test_a_repeated_label_is_offered_once(self):
        """Folding is decided per TEXT, not per edge — the repo state machine says
        `nothing hidden` on two different transitions."""
        spec = {"kind": "state", "transitions": [{"label": "same"}, {"label": "same"}]}
        self.assertEqual(render._edge_labels(spec), ["same"])

    def test_an_edge_with_no_label_contributes_nothing(self):
        spec = {"kind": "state", "transitions": [{"from": "a", "to": "b"}]}
        self.assertEqual(render._edge_labels(spec), [])


class TestFoldsRankAboveShape(unittest.TestCase):
    """An unbroken label beats a tidier aspect ratio — see `render._folds`."""

    def test_not_folding_at_all_ranks_best(self):
        self.assertEqual(render._folds(None), 0)

    def test_a_harder_fold_ranks_worse_than_a_gentler_one(self):
        gentle, hard = d2mod.EDGE_WRAPS[0], d2mod.EDGE_WRAPS[-1]
        self.assertLess(render._folds(gentle), render._folds(hard))

    def test_every_fold_ranks_worse_than_none(self):
        for wrap in d2mod.EDGE_WRAPS:
            self.assertGreater(render._folds(wrap), render._folds(None), wrap)


if __name__ == "__main__":
    unittest.main(verbosity=2)
