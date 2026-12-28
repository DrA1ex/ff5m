## Tests for Feather declarative layouts and movement screens.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

import pathlib
import sys
import unittest
from enum import Enum
from types import SimpleNamespace


PLUGINS = (pathlib.Path(__file__).parents[1] / ".py" / "klipper" /
           "plugins")
sys.path.insert(0, str(PLUGINS))

from ui import (  # noqa: E402
    EMPTY, FLEX, ArrowButton, Back, Button, ButtonStyle, Column, Command,
    CommandKey, Equal, FALLBACK_THEME, FeatherRenderer, Fill, Flex, Grid,
    NumericKeypad, Overlay, Override, PageKey, PageTree, Panel, Rect, Spacer,
    StateCase, StateKey, Text, ThemeColor, ThemeRole, ToggleSwitch, Tree,
    WrapPanel, bind, resolve_theme, state, subdivision_positions,
)
from ff5m_ui.move import runtime as move  # noqa: E402
from ff5m_ui.heat import runtime as heat  # noqa: E402
from ff5m_ui.heat.page import create_page as create_heat_page  # noqa: E402
from ff5m_ui.filament import runtime as filament  # noqa: E402
from ff5m_ui.printing import runtime as printing  # noqa: E402
from ff5m_ui.printing.page import create_page as create_printing_page  # noqa: E402
from ff5m_ui import file_confirm, operation_cancel  # noqa: E402
from feather.screen.pages.print_cancel import PrintCancelPagesMixin  # noqa: E402
from ff5m_ui.recovery import cleanup_page  # noqa: E402
from ff5m_ui.z_offset import runtime as z_offset  # noqa: E402
from ff5m_ui.calibration_screws import runtime as screw_result  # noqa: E402
from ui.reflection import reflect_page  # noqa: E402
from tests.feather_render_test_helper import RenderCapture, RenderFrame, state_screen  # noqa: E402


class TestPage(PageKey):
    LAYOUT = "test.layout"


class RecoveryLayoutTest(unittest.TestCase):
    def test_cleanup_warning_fits_the_narrow_content_and_keeps_its_action(self):
        page = cleanup_page()
        page.bounds = Rect(page.bounds.x, page.bounds.y, 640, page.bounds.height)
        renderer = FeatherRenderer()
        renderer.begin_page("Confirm recovery", back=True)
        frame = RenderFrame(page.draw(renderer), renderer)
        warning = next(text for text in frame.texts if "permanently remove recovery data" in text.value)
        self.assertTrue(warning.wrap)
        self.assertLessEqual(warning.max_width, page.bounds.width)
        self.assertTrue(frame.has_action("recovery.confirm"))


class PageActionLayoutTest(unittest.TestCase):
    def test_ip_editor_controls_reflow_and_do_not_overlap_at_panel_and_compact_sizes(self):
        from ff5m_ui.ip_settings import IpCommand, IpState, IP_PAGE
        from ui import SCREEN_HEIGHT
        original = IP_PAGE.bounds
        try:
            for width, height in ((800, 480), (640, 400)):
                bounds = Rect(original.x, original.y, width, original.height + height - SCREEN_HEIGHT)
                IP_PAGE.bounds = bounds
                positions = {}
                for static, editable, commands in (
                        (False, False, (IpCommand.MODE, IpCommand.DNS, IpCommand.APPLY)),
                        (False, True, (IpCommand.MODE, IpCommand.DNS, IpCommand.DNS1, IpCommand.DNS2, IpCommand.APPLY)),
                        (True, True, (IpCommand.MODE, IpCommand.ADDRESS, IpCommand.MASK, IpCommand.GATEWAY,
                                      IpCommand.DNS1, IpCommand.DNS2, IpCommand.APPLY))):
                    with self.subTest(width=width, static=static, editable=editable):
                        renderer = FeatherRenderer()
                        renderer.begin_page("IP SETTINGS", back=True)
                        show = {
                            IpState.STATIC: static, IpState.DNS_EDITABLE: editable, IpState.APPLY_ENABLED: True,
                            IpState.ADDRESS: "192.168.100.250", IpState.MASK: "255.255.255.0",
                            IpState.GATEWAY: "192.168.100.254", IpState.DNS1: "192.168.100.250",
                            IpState.DNS2: "192.168.100.251", IpState.NOTE: "Values from DHCP.",
                        }
                        frame = RenderFrame(IP_PAGE.draw(renderer, show), renderer)
                        wires = {Command(cmd).wire_id for cmd in commands}
                        boxes = [r for r in renderer.hitboxes if r.action in wires]
                        self.assertEqual({r.action for r in boxes}, wires)
                        for action in (IpCommand.ADDRESS, IpCommand.MASK, IpCommand.GATEWAY, IpCommand.DNS, IpCommand.DNS1, IpCommand.DNS2):
                            name = Command(action).wire_id
                            self.assertEqual(frame.has_action(name), name in wires)
                        for i, a in enumerate(boxes):
                            self.assertGreaterEqual(a.height, 44)
                            self.assertGreaterEqual(a.width, 44)
                            rect = (a.x, a.y, a.width, a.height)
                            self.assertEqual(rect, positions.setdefault(a.action, rect))
                            self.assertTrue(bounds.x < a.x < a.x + a.width < bounds.x + bounds.width)
                            self.assertTrue(bounds.y < a.y < a.y + a.height < bounds.y + bounds.height)
                            for b in boxes[:i]:
                                self.assertFalse(a.x < b.x+b.width and b.x < a.x+a.width and
                                                 a.y < b.y+b.height and b.y < a.y+a.height)
                        for text in frame.texts:
                            if text.value not in show.values() or not isinstance(text.value, str):
                                continue
                            pixels = renderer.text_width(text.value, text.font)
                            if text.horizontal == "right":
                                label = next(t for t in frame.texts
                                             if t.y == text.y and t.horizontal == "left"
                                             and t.x < text.x
                                             and (text.x - t.x) < width // 2)
                                self.assertLessEqual(label.x + renderer.text_width(label.value, label.font), text.x - pixels)
                            else:
                                apply_box = next(r for r in boxes if r.action == Command(IpCommand.APPLY).wire_id)
                                self.assertLessEqual(text.x + pixels, apply_box.x)
        finally:
            IP_PAGE.bounds = original

    def check_action_row(self, page, buttons, width):
        page.bounds = Rect(page.bounds.x, page.bounds.y, width, page.bounds.height)
        renderer = FeatherRenderer()
        renderer.begin_page("Operation")
        frame = RenderFrame(page.draw(renderer), renderer)
        for action, label in buttons:
            button = frame.button(action)
            self.assertEqual(button.label, label)
            self.assertLessEqual(renderer.text_width(label, button.font),
                                 button.bounds.width - 2 * renderer.BUTTON_TEXT_PADDING, label)
            self.assertGreaterEqual(button.bounds.height, 44)
            self.assertGreaterEqual(button.bounds.x, 0)
            self.assertLessEqual(button.bounds.right, width)

    def test_print_confirmation_keeps_both_actions_readable(self):
        for width in (640, 720, 800):
            for repeat, label in ((False, "START PRINT"), (True, "PRINT AGAIN")):
                with self.subTest(width=width, repeat=repeat):
                    self.check_action_row(file_confirm.create_page(repeat), (
                        ("file.preview", "PREVIEW"), ("file.start", label),
                    ), width)

    def test_pending_cancel_keeps_both_actions_readable(self):
        for width in (640, 720, 800):
            for interrupt in (False, True):
                with self.subTest(width=width, interrupt=interrupt):
                    self.check_action_row(operation_cancel.pending_page(interrupt), (
                        ("operation.cancel.continue", "CONTINUE OPERATION"),
                        ("operation.cancel.force", "ABORT NOW (M112)"),
                    ), width)

    def test_pending_cancel_title_clears_the_right_header_at_640(self):
        screen = PrintCancelPagesMixin()
        screen.cancel_mode = "pending"
        screen.operation_cancel_target_name = "Cold Pull"
        for width, expected in ((640, "Cancelling"), (800, "Cancelling Cold Pull")):
            with self.subTest(width=width):
                screen._screen_root = SimpleNamespace(bounds=Rect(0, 0, width, 480))
                _, title, _ = screen._cancel_content()
                self.assertEqual(title, expected)


class TestState(StateKey):
    LEFT = state(str, default="A")
    RIGHT = state(str, default="B")
    VISIBLE = state(bool, default=True)


class TestCommand(CommandKey):
    ONE = "test.one"
    TWO = "test.two"
    THREE = "test.three"
    ACTION = "test.action"


def test_action(key=TestCommand.ACTION):
    return Command(key)


class RectLayoutTest(unittest.TestCase):
    def test_fixed_and_flexible_tracks_consume_container_exactly(self):
        rect = Rect(10, 20, 101, 40)

        first, second, third = rect.row(20, None, None, gap=3)

        self.assertEqual(first.as_tuple(), (10, 20, 20, 40))
        self.assertEqual(second.as_tuple(), (33, 20, 38, 40))
        self.assertEqual(third.as_tuple(), (74, 20, 37, 40))
        self.assertEqual(third.right, rect.right)

    def test_binary_subdivisions_include_real_endpoints_and_midpoint(self):
        positions = subdivision_positions(103, 314, 3)

        self.assertEqual([item[1] for item in positions],
                         [103, 142, 182, 221, 260, 299, 338, 378, 417])
        self.assertEqual(positions[0][2], -1)
        self.assertEqual(positions[4][2], 0)
        self.assertEqual(positions[-1][2], -1)


class ScrewResultLayoutTest(unittest.TestCase):
    def setUp(self):
        self.results = [
            {"name": "rear right screw", "direction": "CCW", "turns": "00:04"},
            {"name": "front left screw", "direction": "CW", "turns": "00:05"},
            {"name": "rear left screw", "direction": "BASE", "turns": "-"},
            {"name": "front right screw", "direction": "CCW", "turns": "00:15"},
        ]

    def test_complete_result_frame_is_accepted_by_render_queue(self):
        for reference in (None, "rear left screw"):
            with self.subTest(reference=reference):
                renderer = FeatherRenderer()
                results = [dict(result, direction="CCW", turns="12:59")
                           for result in self.results]
                commands = renderer.begin_page("Calibration result")
                commands += screw_result.PAGE.draw(renderer, screw_result.result_values(results, reference))
                self.assertTrue(renderer.send(commands))

    def test_page_state_example_is_replaced_by_real_empty_or_partial_results(self):
        page = screw_result.create_page()
        renderer = FeatherRenderer()
        example = RenderFrame(page.draw(renderer), renderer)
        self.assertTrue(example.has_text("BASE (REFERENCE)"))
        self.assertTrue(example.has_text("FRONT LEFT"))
        self.assertTrue(example.has_text("CW 00:05"))
        for results in ([], [{"name": "front right screw", "direction": "CW", "turns": "00:02"}]):
            frame = RenderFrame(page.draw(renderer, screw_result.result_values(results)), renderer)
            self.assertFalse(frame.has_text("BASE (REFERENCE)"))
            self.assertFalse(frame.has_text("FRONT LEFT"))
            self.assertFalse(frame.has_text("CW 00:05"))
            self.assertEqual(frame.has_text("CW 00:02"), bool(results))

    def test_numeric_page_state_formats_turns_and_switches_reference(self):
        page = screw_result.create_page()
        renderer = FeatherRenderer()
        keys = screw_result.ScrewResultState
        frame = RenderFrame(page.draw(renderer, {
            keys.FRONT_LEFT_NAME: "CUSTOM LEFT",
            keys.FRONT_LEFT_DIRECTION: "CCW",
            keys.FRONT_LEFT_MINUTES: 75,
        }), renderer)
        self.assertTrue(frame.has_text("CUSTOM LEFT"))
        self.assertTrue(frame.has_text("CCW 01:15"))
        self.assertTrue(frame.has_text("CCW 00:04"))
        frame = RenderFrame(page.draw(renderer, {
            keys.FRONT_LEFT_DIRECTION: "BASE",
            keys.REAR_LEFT_DIRECTION: "",
        }), renderer)
        self.assertFalse(frame.has_text("CCW 01:15"))
        self.assertTrue(frame.has_text("BASE (REFERENCE)"))

    def test_turn_input_conversion_and_validation(self):
        keys = screw_result.ScrewResultState
        for turns, minutes, direction in (("01:15", 75, "CW"),
                                           ("00:00", 0, "CW"),
                                           ("01:60", 0, ""),
                                           ("broken", 0, "")):
            values = screw_result.result_values([
                {"name": "front left screw", "direction": "CW", "turns": turns}])
            self.assertEqual(values[keys.FRONT_LEFT_MINUTES], minutes)
            self.assertEqual(values[keys.FRONT_LEFT_DIRECTION], direction)
        for key, value in ((keys.FRONT_LEFT_MINUTES, -1),
                           (keys.FRONT_LEFT_MINUTES, 1.5),
                           (keys.FRONT_LEFT_MINUTES, True),
                           (keys.FRONT_LEFT_DIRECTION, "invalid")):
            with self.subTest(key=key, value=value):
                with self.assertRaises((ValueError, TypeError)):
                    screw_result.create_page().draw(FeatherRenderer(), {key: value})

    def test_legend_text_can_be_edited_and_moved_as_a_normal_node(self):
        page = screw_result.create_page()
        renderer = FeatherRenderer()
        values = screw_result.result_values(self.results)
        before = RenderFrame(page.draw(renderer, values), renderer)
        label = next(node for node in page.root.walk()
                     if isinstance(node, Text) and node.value == "CW = CLOCKWISE")
        label.value = "CLOCKWISE"
        label.offset(0, 4)
        after = RenderFrame(page.draw(renderer, values), renderer)
        self.assertFalse(after.has_text("CW = CLOCKWISE"))
        self.assertGreater(after.text("CLOCKWISE").y,
                           before.text("CW = CLOCKWISE").y)
        self.assertTrue(after.has_text("CCW = COUNTERCLOCKWISE"))

    def test_corner_condition_can_be_changed_without_affecting_other_corners(self):
        page = screw_result.create_page()
        renderer = FeatherRenderer()
        values = screw_result.result_values(self.results)
        page.draw(renderer, values)
        reference = next(node for node in page.root.walk()
                         if isinstance(node, StateCase) and node.expected == "BASE")
        reference.expected = "CW"
        frame = RenderFrame(page.draw(renderer, values), renderer)
        self.assertFalse(frame.has_text("BASE (REFERENCE)"))
        self.assertTrue(frame.has_text("CW 00:05"))
        self.assertTrue(frame.has_text("CCW 00:15"))

    def test_unordered_results_are_rendered_at_their_physical_corners(self):
        renderer = FeatherRenderer()
        commands = screw_result.PAGE.draw(renderer, screw_result.result_values(self.results))
        frame = RenderFrame(commands, renderer)

        bed = screw_result.PAGE.rect(screw_result.ScrewResultRef.BED)
        self.assertLess(frame.text("FRONT LEFT").x, bed.x)
        front_right = frame.text("FRONT RIGHT")
        self.assertGreater(front_right.x, bed.right)
        self.assertLessEqual(
            renderer.text_width(front_right.value, front_right.font),
            front_right.max_width)
        self.assertEqual(frame.text("CW 00:05").x, frame.text("FRONT LEFT").x)
        self.assertEqual(frame.text("CCW 00:15").x, front_right.x)
        self.assertEqual(frame.text("CCW 00:04").x, front_right.x)
        self.assertEqual(frame.text("CW 00:05").font, "Roboto Bold 12pt")
        self.assertEqual(
            frame.text("FRONT LEFT").y, frame.text("FRONT RIGHT").y)
        base = frame.text("BASE (REFERENCE)")
        self.assertLessEqual(
            renderer.text_width(base.value, base.font), base.max_width)
        self.assertLess(frame.text("REAR LEFT").y, frame.text("FRONT LEFT").y)
        self.assertLess(frame.text("REAR RIGHT").y, frame.text("FRONT RIGHT").y)
        legend = screw_result.PAGE.rect(screw_result.ScrewResultRef.LEGEND)
        self.assertLess(frame.text("CW 00:05").y, legend.y)
        self.assertTrue(frame.has_text("BASE (REFERENCE)"))
        self.assertTrue(frame.has_text("TURNS:CLOCK MINUTES"))
        self.assertFalse(frame.has_text("DO NOT TURN"))
        for left, right in (
                (frame.text("CW = CLOCKWISE"),
                 frame.text("CCW = COUNTERCLOCKWISE")),
                (frame.text("CCW = COUNTERCLOCKWISE"),
                 frame.text("TURNS:CLOCK MINUTES")),
                (frame.text("00:15 = QUARTER TURN"),
                 frame.text("00:30 = HALF TURN")),
                (frame.text("00:30 = HALF TURN"),
                 frame.text("01:00 = FULL TURN"))):
            self.assertLess(
                left.x + renderer.text_width(left.value, left.font), right.x)
        for row in (
                (frame.text("CW = CLOCKWISE"),
                 frame.text("CCW = COUNTERCLOCKWISE"),
                 frame.text("TURNS:CLOCK MINUTES")),
                (frame.text("00:15 = QUARTER TURN"),
                 frame.text("00:30 = HALF TURN"),
                 frame.text("01:00 = FULL TURN"))):
            left = row[0].x - renderer.text_width(row[0].value, row[0].font) // 2
            right = row[2].x + renderer.text_width(row[2].value, row[2].font) // 2
            self.assertAlmostEqual((left + right) / 2,
                                   screw_result.PAGE_BOUNDS.center_x, delta=1)

    def test_every_reference_corner_keeps_labels_clear_of_the_bed(self):
        for reference in self.results:
            with self.subTest(reference=reference["name"]):
                renderer = FeatherRenderer()
                frame = RenderFrame(screw_result.PAGE.draw(
                    renderer, screw_result.result_values(self.results, reference["name"])), renderer)
                bed = screw_result.PAGE.rect(screw_result.ScrewResultRef.BED)
                base = frame.text("BASE (REFERENCE)")
                name = frame.text(reference["name"].removesuffix(" screw").upper())
                self.assertEqual(base.x, name.x)
                self.assertGreater(base.y, name.y)
                for label in frame.texts:
                    if label.max_width is None:
                        continue
                    width = renderer.text_width(label.value, label.font)
                    self.assertLessEqual(width, label.max_width)
                    if label.x < bed.x:
                        self.assertLess(label.x + width, bed.x)
                    elif label.x > bed.right:
                        self.assertGreater(label.x - width, bed.right)
                instruction = frame.text("ADJUST FROM BELOW")
                self.assertLess(frame.text("REAR").y, instruction.y)
                self.assertGreater(frame.text("FRONT").y, instruction.y)

    def test_page_uses_typed_actions_and_keeps_controls_below_the_diagram(self):
        page = screw_result.PAGE
        page.draw(FeatherRenderer(), screw_result.result_values(self.results))

        self.assertTrue(all(
            isinstance(action, screw_result.ScrewResultAction)
            for action in page.actions.values()))
        diagram = page.rect(screw_result.ScrewResultRef.DIAGRAM)
        bed = page.rect(screw_result.ScrewResultRef.BED)
        legend = page.rect(screw_result.ScrewResultRef.LEGEND)
        repeat = page.rect(screw_result.ScrewResultRef.REPEAT)
        done = page.rect(screw_result.ScrewResultRef.DONE)
        self.assertLess(diagram.x, bed.x)
        self.assertLess(bed.right, diagram.right)
        self.assertLessEqual(bed.bottom, legend.y)
        self.assertLess(diagram.bottom, repeat.y)
        self.assertLess(legend.bottom, repeat.y)
        self.assertLessEqual(repeat.right, done.x)
        self.assertEqual(repeat.x, diagram.x)
        self.assertEqual(done.right, diagram.right)
        self.assertEqual(repeat.y, done.y)

    def test_empty_default_state_does_not_collapse_the_layout(self):
        page = screw_result.create_page()
        page.draw(FeatherRenderer(), {})

        diagram = page.rect(screw_result.ScrewResultRef.DIAGRAM)
        bed = page.rect(screw_result.ScrewResultRef.BED)
        repeat = page.rect(screw_result.ScrewResultRef.REPEAT)
        done = page.rect(screw_result.ScrewResultRef.DONE)
        self.assertEqual(bed.center_x, diagram.center_x)
        self.assertGreater(bed.width, diagram.width // 2)
        self.assertEqual(repeat.x, diagram.x)
        self.assertEqual(done.right, diagram.right)

    def test_legend_last_line_has_clearance_from_the_panel_border(self):
        from ui.font_metrics import get_font_metrics

        renderer = FeatherRenderer()
        frame = RenderFrame(screw_result.PAGE.draw(renderer, screw_result.result_values(self.results)), renderer)
        legend = screw_result.PAGE.rect(screw_result.ScrewResultRef.LEGEND)
        last = frame.text("00:30 = HALF TURN")
        self.assertGreaterEqual(
            legend.bottom - last.y - get_font_metrics().metric(last.font).glyph_height // 2, 10)

    def test_rear_front_and_instruction_lie_on_the_plate_surface_clear_of_its_edges(self):
        from ui.font_metrics import get_font_metrics

        renderer = FeatherRenderer()
        frame = RenderFrame(screw_result.PAGE.draw(renderer, screw_result.result_values(self.results)), renderer)
        bed = screw_result.PAGE.rect(screw_result.ScrewResultRef.BED)
        # The drawn plate outline: its rear edge is the highest long horizontal line, its front edge the upper of
        # the two full-width ones (the lower is the bottom of the front face).
        lines = [shape.bounds for shape in frame.shapes
                 if shape.kind == "fill" and shape.bounds.height == 2 and shape.bounds.width > bed.width // 2
                 and bed.x <= shape.bounds.x and shape.bounds.right <= bed.right
                 and bed.y <= shape.bounds.y < bed.bottom]
        rear_edge = min(line.bottom for line in lines)
        widest = max(line.width for line in lines)
        front_edge = min(line.y for line in lines if line.width == widest)
        for value in ("REAR", "FRONT", "ADJUST FROM BELOW"):
            with self.subTest(text=value):
                text = frame.text(value)
                half = get_font_metrics().metric(text.font).glyph_height // 2
                self.assertLess(rear_edge, text.y - half)
                self.assertLess(text.y + half, front_edge)

    def test_adjustments_fit_their_corners_and_the_legend_fits_the_panel(self):
        renderer = FeatherRenderer()
        frame = RenderFrame(screw_result.PAGE.draw(renderer, screw_result.result_values(self.results)), renderer)
        legend = screw_result.PAGE.rect(screw_result.ScrewResultRef.LEGEND)
        for value in ("CW 00:05", "CCW 00:15", "CCW 00:04"):
            with self.subTest(adjustment=value):
                text = frame.text(value)
                self.assertLessEqual(renderer.text_width(value, text.font), text.max_width)
        hints = [text for text in frame.texts if legend.y < text.y < legend.bottom]
        self.assertTrue(hints)
        for text in hints:
            with self.subTest(hint=text.value):
                width = renderer.text_width(text.value, text.font)
                left = text.x - {"left": 0, "center": width // 2, "right": width}[text.horizontal]
                self.assertGreaterEqual(left, legend.x)
                self.assertLessEqual(left + width, legend.right)


class PrintingLayoutTest(unittest.TestCase):
    def _assert_composition(self, page):
        bounds = page.bounds
        header = page.rect(printing.PrintingRef.HEADER)
        home = page.rect(printing.PrintingRef.HOME)
        details = page.rect(printing.PrintingRef.DETAILS)
        preview = page.rect(printing.PrintingRef.PREVIEW)
        preview_box = page.rect(printing.PrintingRef.PREVIEW_BOX)
        buttons = page.rect(printing.PrintingRef.BUTTONS)
        controls = [
            page.rect(printing.PrintingRef.PAUSE),
            page.rect(printing.PrintingRef.Z_ADJUST),
            page.rect(printing.PrintingRef.MORE),
            page.rect(printing.PrintingRef.CANCEL),
        ]

        self.assertGreater(home.x, bounds.x)
        self.assertGreater(home.y, header.y)
        self.assertLess(home.right, header.right)
        self.assertLess(home.bottom, header.bottom)
        self.assertLessEqual(header.bottom, details.y)
        self.assertEqual((details.y, details.height),
                         (preview.y, preview.height))
        self.assertLess(details.right, preview.x)
        self.assertLessEqual(abs(details.width - 2 * preview.width), 1)
        self.assertLessEqual(preview.bottom, buttons.y)
        self.assertLessEqual(abs((details.x - bounds.x) -
                                 (bounds.right - preview.right)), 1)

        preview_left = preview_box.x - preview.x
        preview_right = preview.right - preview_box.right
        preview_bottom = preview.bottom - preview_box.bottom
        self.assertGreater(preview_left, 0)
        self.assertEqual(preview_left, preview_right)
        self.assertEqual(preview_left, preview_bottom)
        self.assertGreater(preview_box.y - preview.y, preview_left)

        self.assertTrue(all(item.width == controls[0].width
                            for item in controls))
        self.assertTrue(all(item.height == buttons.height
                            for item in controls))
        gaps = [right.x - left.right
                for left, right in zip(controls, controls[1:])]
        self.assertGreater(gaps[0], 0)
        self.assertTrue(all(gap == gaps[0] for gap in gaps))
        self.assertEqual(buttons.x - bounds.x,
                         bounds.right - buttons.right)
        self.assertLessEqual(abs(
            page.rect(printing.PrintingRef.ELAPSED).width -
            page.rect(printing.PrintingRef.REMAINING).width), 1)
        self.assertLessEqual(abs(
            page.rect(printing.PrintingRef.LAYER).width -
            page.rect(printing.PrintingRef.HEIGHT).width), 1)
        for left, right in zip(controls, controls[1:]):
            self.assertLessEqual(left.right, right.x)
        for rectangle in (header, home, details, preview, preview_box,
                          buttons, *controls):
            self.assertGreaterEqual(rectangle.x, bounds.x)
            self.assertGreaterEqual(rectangle.y, bounds.y)
            self.assertLessEqual(rectangle.right, bounds.right)
            self.assertLessEqual(rectangle.bottom, bounds.bottom)
        for node in page.root.walk():
            self.assertEqual(
                (node.layout_options.offset_x, node.layout_options.offset_y),
                (0, 0))

    # The pages are laid out of their own: the shared page the screen shows keeps no layout once the screen
    # arranges it.
    def test_printing_page_composition_is_spacing_driven(self):
        self._assert_composition(create_printing_page())

    def test_compact_printing_page_shows_the_whole_quick_label(self):
        for width, height in ((640, 400), (720, 420)):
            with self.subTest(width=width):
                page = create_printing_page(Rect(0, 0, width, height))
                renderer = FeatherRenderer()
                frame = RenderFrame(page.draw(renderer), renderer)
                button = next(box for box in renderer.hitboxes if box.action == "nav.quick")
                letters = [text.value for text in frame.texts
                           if text.x == button.x + button.width // 2
                           and button.y <= text.y < button.y + button.height]
                self.assertEqual(letters, list("QUICK"))

    def test_smaller_viewport_reflows_proportional_regions(self):
        reference = create_printing_page()
        smaller = create_printing_page(Rect(0, 0, 640, 400))

        self._assert_composition(smaller)
        self.assertLess(
            smaller.rect(printing.PrintingRef.DETAILS).width,
            reference.rect(printing.PrintingRef.DETAILS).width)
        self.assertLess(
            smaller.rect(printing.PrintingRef.PREVIEW).width,
            reference.rect(printing.PrintingRef.PREVIEW).width)
        self.assertLess(
            smaller.rect(printing.PrintingRef.PAUSE).width,
            reference.rect(printing.PrintingRef.PAUSE).width)

    def test_printing_text_fits_natural_boxes_without_overlapping_controls(self):
        from ui.font_metrics import get_font_metrics

        for bounds in (Rect(0, 0, 800, 442), Rect(0, 0, 640, 400)):
            page = create_printing_page(bounds)
            page.draw(FeatherRenderer())
            for node in page.root.walk():
                if not isinstance(node, Text):
                    continue
                area = page.layout.rect(node)
                self.assertGreaterEqual(
                    area.height, get_font_metrics().metric(node.font).glyph_height)
                self.assertTrue(bounds.contains(area))
                self.assertLessEqual(area.bottom, page.rect(printing.PrintingRef.BUTTONS).y)

    def test_progress_digits_fit_and_updates_erase_previous_text(self):
        from ui.font_metrics import get_font_metrics
        from ui.bindings import resolve

        for bounds in (Rect(0, 0, 800, 442), Rect(0, 0, 640, 400)):
            page = create_printing_page(bounds)
            renderer = FeatherRenderer()
            page.draw(renderer, {printing.PrintingState.PROGRESS: 9})
            percentage = next(
                node for node in page.root.walk()
                if isinstance(node, Text) and resolve(node.value, page.state) == "9%")
            area = page.layout.rect(percentage)
            self.assertGreaterEqual(
                area.height, get_font_metrics().metric(percentage.font).glyph_height)
            self.assertLessEqual(area.bottom, page.rect(printing.PrintingRef.PROGRESS).y)
            for value in (10, 99, 100, 0):
                commands = page.update(renderer, {printing.PrintingState.PROGRESS: value})
                frame = RenderFrame(commands, renderer)
                text = frame.text("%d%%" % value)
                self.assertLessEqual(renderer.text_width(text.value, text.font), area.width)
                clear = renderer.fill(*area, color=ThemeColor.BACKGROUND)
                self.assertIn(clear, commands)
                text_index = next(i for i, command in enumerate(commands)
                                  if '-t "%d%%"' % value in command)
                self.assertLess(commands.index(clear), text_index)

    def test_dynamic_status_update_restores_its_component_surface(self):
        page = create_printing_page(Rect(0, 0, 640, 400))
        renderer = FeatherRenderer()
        page.draw(renderer, {
            printing.PrintingState.STATUS: ("A LONG PREPARATION STATUS",),
        })

        previous = page.rect(printing.PrintingRef.STATUS)
        commands = page.update(renderer, {
            printing.PrintingState.STATUS: ("READY",),
        })
        frame = RenderFrame(commands, renderer)

        self.assertTrue(any(
            shape.kind == "fill" and shape.bounds.x <= previous.x
            and shape.bounds.y <= previous.y
            and shape.bounds.right >= previous.right
            and shape.bounds.bottom >= previous.bottom
            for shape in frame.shapes))
        self.assertTrue(frame.has_text("READY"))

    def test_print_status_stays_on_one_line_without_overlapping_progress(self):
        from ui.font_metrics import get_font_metrics

        metrics = get_font_metrics()
        for bounds in (Rect(0, 0, 800, 442), Rect(0, 0, 640, 400)):
            page = create_printing_page(bounds)
            renderer = FeatherRenderer()
            for value in (("PRINTING",), ("PRINT", "BED LEVEL", "NOZZLE CLEANING", "HEATING NOZZLE"),
                          ("WAITING FOR THE NOZZLE TO REACH TARGET TEMPERATURE " * 4,), ("READY",)):
                frame = RenderFrame(page.draw(renderer, {
                    printing.PrintingState.STATUS: value,
                }), renderer)
                status = page.rect(printing.PrintingRef.STATUS)
                text = next(text for text in frame.texts if text.y == status.y)
                self.assertFalse(text.wrap)
                self.assertTrue(text.truncate)
                self.assertEqual(status.height, metrics.metric(text.font).glyph_height)
                self.assertLessEqual(status.bottom, page.rect(printing.PrintingRef.PROGRESS).y)
                self.assertLessEqual(page.rect(printing.PrintingRef.HEIGHT).bottom,
                                     page.rect(printing.PrintingRef.BUTTONS).y)


class FrameworkAuthoringContractTest(unittest.TestCase):
    def test_new_semantic_components_render_through_existing_primitives(self):
        page = PageTree(
            Overlay(
                ArrowButton(Back(), direction="down").ref("next"),
                ToggleSwitch(Back(), active=True).ref("toggle"),
            ), Rect(0, 0, 120, 80), page_id=TestPage.LAYOUT)

        drawing = "\n".join(page.draw(FeatherRenderer()))

        self.assertIn("--id 0:nav.back", drawing)
        self.assertIn("--batch hitbox", drawing)

    def test_state_case_and_explicit_actions_are_portable_page_contracts(self):
        external_action = Command(TestCommand.THREE)
        page = PageTree(
            StateCase(
                Text("A").ref("first"),
                selector=bind(TestState.LEFT), expected="A",
            ).ref("case"),
            Rect(0, 0, 120, 80), page_id=TestPage.LAYOUT,
            actions=(external_action,))

        visible = reflect_page(page)
        hidden = reflect_page(page, {TestState.LEFT: "B"})

        self.assertTrue(visible["tree"]["visible"])
        self.assertFalse(hidden["tree"]["visible"])
        self.assertIs(page.resolve_action(external_action.wire_id),
                      external_action)
        self.assertEqual(page.metadata_source_contract.as_dict(), {
            "strategy": "core.module_page_assignments",
            "fields": ["title", "show_back"],
        })

    def test_creation_contracts_publish_stable_refs_and_compound_actions(self):
        fill = Fill.creation_contract.as_dict()
        keypad = NumericKeypad.creation_contract.as_dict()

        self.assertTrue(fill["fields"][0]["required"])
        self.assertEqual(fill["source"]["identity"]["method"], "ref")
        action_map = next(
            field for field in keypad["fields"] if field["name"] == "actions")
        self.assertTrue(action_map["required"])
        self.assertEqual(action_map["editor"]["kind"], "semantic_action_map")


class DeclarativeContainerTest(unittest.TestCase):
    def test_column_auto_gap_distributes_all_free_space_between_fixed_children(self):
        tree = Tree(Column(
            Fill(ThemeColor.PRIMARY).height(10).ref("first"),
            Fill(ThemeColor.SECONDARY).height(10).ref("second"),
            Fill(ThemeColor.WARNING).height(10).ref("third"),
            gap=None,
        ), Rect(0, 0, 40, 100))

        self.assertEqual(tree.rect("first").as_tuple(), (0, 0, 40, 10))
        self.assertEqual(tree.rect("second").as_tuple(), (0, 45, 40, 10))
        self.assertEqual(tree.rect("third").as_tuple(), (0, 90, 40, 10))

    def test_auto_gap_remains_zero_when_flexible_children_consume_space(self):
        tree = Tree(Column(
            Fill(ThemeColor.PRIMARY).height(10).ref("first"),
            Spacer().ref("flex"),
            Fill(ThemeColor.WARNING).height(10).ref("last"),
            gap=None,
        ), Rect(0, 0, 40, 100))

        self.assertEqual(tree.rect("flex").as_tuple(), (0, 10, 40, 80))
        self.assertEqual(tree.rect("last").as_tuple(), (0, 90, 40, 10))

    def test_auto_gap_uses_compact_button_extent_without_changing_fixed_gap_lists(self):
        auto = Tree(Column(
            Button(test_action(TestCommand.ONE), "ONE").ref("one"),
            Button(test_action(TestCommand.TWO), "TWO").ref("two"),
            gap=None,
        ), Rect(0, 0, 200, 200))
        fixed = Tree(Column(
            Button(test_action(TestCommand.ONE), "ONE").ref("one"),
            Button(test_action(TestCommand.TWO), "TWO").ref("two"),
            gap=0,
        ), Rect(0, 0, 200, 200))

        self.assertEqual(auto.rect("one").height, 48)
        self.assertEqual(auto.rect("two").y, 152)
        self.assertEqual(fixed.rect("one").height, 100)
        self.assertEqual(fixed.rect("two").y, 100)

    def test_grid_arranges_a_typed_visual_matrix(self):
        tree = Tree(Grid(
            matrix=(
                (Fill(ThemeColor.PRIMARY).ref("fixed"), EMPTY),
                (EMPTY, Fill(ThemeColor.SECONDARY).ref("fill")),
            ),
            columns=(20, FLEX), rows=(10, FLEX), gap=(3, 4),
        ), Rect(5, 7, 100, 50))

        self.assertEqual(tree.rect("fixed").as_tuple(), (5, 7, 20, 10))
        self.assertEqual(tree.rect("fill").as_tuple(), (28, 21, 77, 36))

    def test_wrapped_auto_height_text_expands_and_moves_following_content(self):
        short = Tree(Column(
            Text("Short", wrap=True, auto_height=True).ref("text"),
            Fill(ThemeColor.SECONDARY).height(10).ref("after"),
            gap=2,
        ), Rect(0, 0, 120, 320))
        long = Tree(Column(
            Text(
                "A long briefing sentence that wraps across several lines "
                "and therefore needs an intrinsic vertical extent.",
                wrap=True, auto_height=True,
            ).ref("text"),
            Fill(ThemeColor.SECONDARY).height(10).ref("after"),
            gap=2,
        ), Rect(0, 0, 120, 320))

        self.assertGreater(long.rect("text").height, short.rect("text").height)
        self.assertGreater(long.rect("after").y, short.rect("after").y)
        self.assertEqual(long.rect("after").height, 10)

    def test_explicit_text_height_wins_over_intrinsic_height(self):
        tree = Tree(Column(
            Text("A " * 80, wrap=True, auto_height=True).height(24).ref("text"),
            Spacer(),
        ), Rect(0, 0, 120, 120))

        self.assertEqual(tree.rect("text").height, 24)

    def test_truncated_text_uses_its_arranged_width_by_default(self):
        tree = Tree(
            Text("A filename that is wider than its slot", truncate=True),
            Rect(5, 7, 120, 24))

        drawing = "\n".join(tree.render(FeatherRenderer()))

        self.assertIn("--max-width 120", drawing)

    def test_column_uses_element_sizes_instead_of_numeric_tuples(self):
        tree = Tree(Column(
            Fill(ThemeColor.PRIMARY).height(12).ref("top"),
            Spacer(),
            Fill(ThemeColor.SECONDARY).height(8).ref("bottom"),
            gap=2,
        ), Rect(10, 20, 50, 40))

        self.assertEqual(tree.rect("top").as_tuple(), (10, 20, 50, 12))
        self.assertEqual(tree.rect("bottom").as_tuple(), (10, 52, 50, 8))

    def test_overlay_child_offset_is_safe_and_layout_managed_children_reject_overflow(self):
        tree = Tree(Overlay(
            Fill(ThemeColor.PRIMARY).size(20, 10).align(
                horizontal="left", vertical="top").offset(4, 6).ref("leaf"),
        ), Rect(10, 20, 50, 40))

        self.assertEqual(tree.rect("leaf").as_tuple(), (14, 26, 20, 10))
        with self.assertRaisesRegex(ValueError, "moves it outside slot"):
            Tree(Overlay(
                Fill(ThemeColor.PRIMARY).size(20, 10).align(
                    horizontal="left", vertical="top").offset(-1, 0),
            ), Rect(10, 20, 50, 40))

    def test_shared_margin_padding_size_and_alignment_are_inherited(self):
        tree = Tree(Overlay(
            Fill(ThemeColor.PRIMARY).size(20, 10).margin(right=3, bottom=4)
            .align(horizontal="right", vertical="bottom").ref("leaf"),
            Column(
                Fill(ThemeColor.SECONDARY).height(5).ref("content"),
            ).padding(2).ref("container"),
        ), Rect(10, 20, 50, 40))

        self.assertEqual(tree.rect("leaf").as_tuple(), (37, 46, 20, 10))
        self.assertEqual(tree.rect("container").as_tuple(), (10, 20, 50, 40))
        self.assertEqual(tree.rect("content").as_tuple(), (12, 22, 46, 5))

    def test_wrap_panel_places_equal_items_without_manual_coordinates(self):
        tree = Tree(WrapPanel(
            Button(test_action(TestCommand.ONE), "ONE").ref("one"),
            Button(test_action(TestCommand.TWO), "TWO").ref("two"),
            Button(test_action(TestCommand.THREE), "THREE").ref("three"),
            item_width=30, item_height=12, horizontal_gap=5,
        ), Rect(0, 0, 100, 30))

        self.assertEqual(tree.rect("one").as_tuple(), (0, 0, 30, 12))
        self.assertEqual(tree.rect("two").as_tuple(), (35, 0, 30, 12))
        self.assertEqual(tree.rect("three").as_tuple(), (70, 0, 30, 12))

    def test_text_font_and_button_style_are_separate_overrides(self):
        content = Override(Column(
            Text("LABEL"),
            Button(test_action(), "BUTTON"),
        )).with_font("JetBrainsMono 16pt").with_button_style(
            ButtonStyle(font="JetBrainsMono 8pt")).apply()
        page = PageTree(content, Rect(0, 0, 100, 40), page_id=TestPage.LAYOUT)

        drawing = "\n".join(page.draw(FeatherRenderer()))

        self.assertIn('-f "JetBrainsMono 16pt"', drawing)
        self.assertIn('-f "JetBrainsMono 8pt"', drawing)

    def test_explicit_overflow_is_opt_in(self):
        tree = Tree(Overlay(
            Fill(ThemeColor.PRIMARY).height(11).allow_overflow().ref("overflow"),
        ), Rect(0, 0, 20, 10))

        self.assertEqual(tree.rect("overflow").as_tuple(), (0, 0, 20, 11))


class DirtyRenderingTest(unittest.TestCase):
    def test_declarative_page_sets_and_begin_page_resets_semantic_identity(self):
        page = PageTree(
            Text("IDENTIFIED"), Rect(0, 0, 100, 20),
            page_id=TestPage.LAYOUT)
        renderer = FeatherRenderer()

        renderer.begin_page("identified")
        self.assertIsNone(renderer.get_status()["semantic_page_id"])
        page.draw(renderer)
        self.assertEqual(
            renderer.get_status()["semantic_page_id"],
            page.page_id)
        renderer.begin_page("legacy")
        self.assertIsNone(renderer.get_status()["semantic_page_id"])

    def test_page_redraws_only_the_dirty_repaint_boundary(self):
        page = PageTree(Overlay(
            Overlay(
                Fill(ThemeColor.PRIMARY),
                Text(bind(TestState.LEFT)),
            ).width(60).ref("left").repaint_boundary(),
            Overlay(
                Fill(ThemeColor.SECONDARY),
                Text(bind(TestState.RIGHT)),
            ).width(40).align(horizontal="right")
            .ref("right").repaint_boundary(),
        ), Rect(0, 0, 100, 20), page_id=TestPage.LAYOUT)
        renderer = FeatherRenderer()

        page.draw(renderer, {TestState.LEFT: "A", TestState.RIGHT: "B"})
        self.assertEqual(page.update(renderer, {TestState.LEFT: "A"}), [])
        drawing = "\n".join(page.update(renderer, {TestState.LEFT: "C"}))

        self.assertIn(
            "-p 0 0 -s 60 20 -c %s" %
            renderer.color(ThemeColor.PRIMARY), drawing)
        self.assertIn('-t "C"', drawing)
        self.assertNotIn(
            renderer.color(ThemeColor.SECONDARY), drawing)
        self.assertNotIn('-t "B"', drawing)

    def test_transparent_text_restores_the_page_surface(self):
        page = PageTree(
            Text(bind(TestState.LEFT), color=ThemeColor.TEXT).ref("label"),
            Rect(4, 6, 192, 24), page_id=TestPage.LAYOUT)
        renderer = FeatherRenderer()

        page.draw(renderer, {TestState.LEFT: "A LONG VALUE"})
        drawing = "\n".join(page.update(
            renderer, {TestState.LEFT: "SHORT"}))
        surface = page.rect("label")

        self.assertIn(
            "fill -p %d %d -s %d %d -c %s" % (
                *surface.as_tuple(), renderer.color(ThemeColor.BACKGROUND)),
            drawing)
        self.assertIn('-t "SHORT"', drawing)

    def test_transparent_text_replays_its_panel_composition(self):
        page = PageTree(
            Overlay(
                Panel(background=ThemeColor.PANEL),
                Text(bind(TestState.LEFT), color=ThemeColor.TEXT)
                .ref("label"),
            ).ref("card"),
            Rect(4, 6, 92, 24), page_id=TestPage.LAYOUT)
        renderer = FeatherRenderer()

        page.draw(renderer, {TestState.LEFT: "A LONG VALUE"})
        drawing = "\n".join(page.update(
            renderer, {TestState.LEFT: "SHORT"}))
        card = page.rect("card")

        self.assertIn(
            "fill -p %d %d -s %d %d -c %s" % (
                *card.as_tuple(), renderer.color(ThemeColor.PANEL)),
            drawing)
        self.assertIn("stroke", drawing)
        self.assertIn('-t "SHORT"', drawing)

    def test_uniform_overlay_surface_repaints_only_text_damage(self):
        page = PageTree(
            Overlay(
                Fill(ThemeColor.PANEL),
                Column(
                    Text("STATIC"),
                    Text(bind(TestState.LEFT)).ref("label"),
                ),
            ),
            Rect(4, 6, 92, 48), page_id=TestPage.LAYOUT)
        renderer = FeatherRenderer()

        page.draw(renderer, {TestState.LEFT: "A LONG VALUE"})
        commands = page.update(renderer, {TestState.LEFT: "SHORT"})
        surface = page.rect("label")

        self.assertEqual(len(commands), 2)
        self.assertEqual(
            commands[0], renderer.fill(*surface, color=ThemeColor.PANEL))
        self.assertIn('-t "SHORT"', commands[1])
        self.assertFalse(any("STATIC" in command for command in commands))

    def test_text_inside_panel_border_repaints_only_its_interior(self):
        page = PageTree(
            Overlay(
                Panel(background=ThemeColor.PANEL),
                Text(bind(TestState.LEFT)).margin(3).ref("label"),
            ),
            Rect(4, 6, 92, 24), page_id=TestPage.LAYOUT)
        renderer = FeatherRenderer()

        page.draw(renderer, {TestState.LEFT: "A LONG VALUE"})
        commands = page.update(renderer, {TestState.LEFT: "SHORT"})
        surface = page.rect("label")

        self.assertEqual(len(commands), 2)
        self.assertEqual(
            commands[0], renderer.fill(*surface, color=ThemeColor.PANEL))
        self.assertFalse(any("stroke" in command for command in commands))

    def test_small_panel_uses_composition_without_invalid_inset(self):
        page = PageTree(
            Overlay(
                Panel(background=ThemeColor.PANEL, line_width=2),
                Text(bind(TestState.LEFT)).ref("label"),
            ),
            Rect(4, 6, 3, 3), page_id=TestPage.LAYOUT)
        renderer = FeatherRenderer()

        page.draw(renderer, {TestState.LEFT: "A"})
        commands = page.update(renderer, {TestState.LEFT: "B"})

        self.assertTrue(any("stroke" in command for command in commands))

    def test_overlapping_foreground_keeps_composition_repaint(self):
        page = PageTree(
            Overlay(
                Fill(ThemeColor.PANEL),
                Text(bind(TestState.LEFT)).ref("label"),
                Text("FOREGROUND"),
            ).ref("composition"),
            Rect(4, 6, 92, 24), page_id=TestPage.LAYOUT)
        renderer = FeatherRenderer()

        page.draw(renderer, {TestState.LEFT: "A LONG VALUE"})
        commands = page.update(renderer, {TestState.LEFT: "SHORT"})

        self.assertTrue(any("FOREGROUND" in command for command in commands))
        self.assertIn(
            renderer.fill(
                *page.rect("composition"), color=ThemeColor.PANEL),
            commands)

    def test_outer_foreground_expands_the_composition_repaint(self):
        page = PageTree(
            Overlay(
                Fill(ThemeColor.BACKGROUND),
                Overlay(
                    Fill(ThemeColor.PANEL),
                    Text(bind(TestState.LEFT)).ref("label"),
                ),
                Text("OUTER FOREGROUND"),
            ).ref("composition"),
            Rect(4, 6, 92, 24), page_id=TestPage.LAYOUT)
        renderer = FeatherRenderer()

        page.draw(renderer, {TestState.LEFT: "A LONG VALUE"})
        commands = page.update(renderer, {TestState.LEFT: "SHORT"})

        self.assertTrue(
            any("OUTER FOREGROUND" in command for command in commands))

    def test_hidden_transparent_content_restores_the_surface_below_it(self):
        page = PageTree(
            Overlay(
                Panel(background=ThemeColor.PANEL),
                StateCase(
                    Text("TEMPORARY"), selector=bind(TestState.VISIBLE),
                    expected=True),
            ).ref("card"),
            Rect(4, 6, 92, 24), page_id=TestPage.LAYOUT)
        renderer = FeatherRenderer()

        page.draw(renderer, {TestState.VISIBLE: True})
        commands = page.update(renderer, {TestState.VISIBLE: False})
        card = page.rect("card")

        self.assertIn(
            renderer.fill(*card, color=ThemeColor.PANEL), commands)
        self.assertFalse(any("TEMPORARY" in command for command in commands))

    def test_component_can_be_invalidated_without_a_partial_tree(self):
        page = PageTree(Overlay(
            Fill(ThemeColor.PRIMARY).ref("surface"),
        ), Rect(0, 0, 20, 10), page_id=TestPage.LAYOUT)
        renderer = FeatherRenderer()
        page.draw(renderer)

        page.invalidate("surface")
        drawing = "\n".join(page.update(renderer))

        self.assertEqual(drawing.count("--batch fill"), 1)


class HeatLayoutTest(unittest.TestCase):
    MATERIALS = ("PLA", "PETG", "ABS", "ABS-PC", "TPU")

    def setUp(self):
        self.page = create_heat_page(self.MATERIALS)

    def test_actions_are_typed_and_preserve_material_order(self):
        preheats = [
            action for action in self.page.actions.values()
            if action.key == heat.HeatCommand.PREHEAT
        ]

        self.assertEqual(
            [action.payload for action in preheats], list(self.MATERIALS))
        self.assertTrue(all(action.key.__class__ is heat.HeatCommand
                            for action in self.page.actions.values()))

    def test_heat_page_uses_context_roles_for_product_accents(self):
        renderer = FeatherRenderer()
        role_colors = {
            ThemeRole.TEMPERATURE_NOZZLE.value: "a1b2c3",
            ThemeRole.TEMPERATURE_BED.value: "b2c3d4",
            ThemeRole.TEMPERATURE_FAN.value: "c3d4e5",
        }
        renderer._palette = resolve_theme(FALLBACK_THEME, role_colors)

        drawing = "\n".join(self.page.draw(renderer))

        expected = {
            "NOZZLE": renderer.color(ThemeRole.TEMPERATURE_NOZZLE),
            "BED": renderer.color(ThemeRole.TEMPERATURE_BED),
            "PART FAN": renderer.color(ThemeRole.TEMPERATURE_FAN),
        }
        for label, color in expected.items():
            with self.subTest(label=label):
                line = next(
                    command for command in drawing.splitlines()
                    if '-t "%s"' % label in command)
                self.assertIn("-c %s" % color, line)

    def test_telemetry_update_redraws_only_changed_value_boundary(self):
        renderer = FeatherRenderer()
        initial = {
            heat.HeatState.NOZZLE: 21.5,
            heat.HeatState.NOZZLE_TARGET: 220.0,
            heat.HeatState.BED: 24.0,
            heat.HeatState.BED_TARGET: 60.0,
            heat.HeatState.FAN: 25.0,
            heat.HeatState.FAN_AVAILABLE: True,
        }
        self.page.draw(renderer, initial)
        drawing = "\n".join(self.page.update(renderer, {
            heat.HeatState.FAN: 50.0,
        }))

        fan = self.page.rect(heat.HeatRef.FAN_VALUE)
        self.assertIn(
            "-p %d %d -s %d %d" % fan.as_tuple(), drawing)
        self.assertIn('-t "50%"', drawing)


class FilamentLayoutTest(unittest.TestCase):
    PROFILES = (("PLA", 220.0), ("PETG", 250.0), ("ABS", 260.0),
                ("ABS-PC", 270.0), ("TPU", 220.0))

    def test_material_grid_is_centered_typed_and_omits_repeated_nozzle(self):
        page = filament.get_material_page(self.PROFILES)
        renderer = FeatherRenderer()
        page.draw(renderer, {})
        actions = [
            action for action in page.actions.values()
            if action.key == filament.FilamentCommand.SELECT]

        self.assertEqual([action.payload for action in actions],
                         [item[0] for item in self.PROFILES])
        first_row = [page.rect("filament.material.%d" % index)
                     for index in range(3)]
        second_row = [page.rect("filament.material.%d" % index)
                      for index in range(3, 5)]
        self.assertEqual((first_row[0].x + first_row[-1].right) // 2,
                         page.bounds.center_x)
        self.assertEqual((second_row[0].x + second_row[-1].right) // 2,
                         page.bounds.center_x)

    def test_a_changed_temperature_repaints_only_its_text(self):
        page = filament.get_action_page(False)
        renderer = FeatherRenderer()
        page.draw(renderer, {
            filament.FilamentState.TEMPERATURE: 130.4,
            filament.FilamentState.TARGET: 250.0,
            filament.FilamentState.MATERIAL: "PETG",
            filament.FilamentState.READY: False,
            filament.FilamentState.COOLING: False,
        })

        drawing = "\n".join(page.update(renderer, {
            filament.FilamentState.TEMPERATURE: 131.2,
        }))
        status = page.rect("filament.action.status")

        self.assertIn('-t "131 / 250C"', drawing)
        self.assertNotIn("-p %d %d -s %d %d" % status.as_tuple(), drawing)
        self.assertEqual(len(drawing.splitlines()), 2)  # its background, then the text
        page.update(renderer, {
            filament.FilamentState.TEMPERATURE: 260.0,
            filament.FilamentState.COOLING: True,
        })
        page.update(renderer, {
            filament.FilamentState.TEMPERATURE: 250.0,
            filament.FilamentState.READY: True,
            filament.FilamentState.COOLING: False,
        })

    def test_action_cards_form_a_non_overlapping_vertical_workflow(self):
        page = filament.get_action_page(True)
        refs = ("filament.action.load", "filament.action.unload",
                "filament.action.purge", "filament.action.finish")
        rectangles = [page.rect(ref) for ref in refs]

        for previous, following in zip(rectangles, rectangles[1:]):
            self.assertLessEqual(previous.bottom, following.y)
        self.assertEqual(page.rect("filament.action.status").height, 348)
        self.assertLessEqual(rectangles[-1].bottom, page.bounds.bottom)


class MovementLayoutTest(unittest.TestCase):
    def test_joystick_columns_and_controls_derive_from_page_tree(self):
        page = move.JOYSTICK_PAGE
        xy_panel = page.rect("xy.panel")
        z_panel = page.rect("z.panel")
        status_panel = page.rect("status.panel")
        xy_pad = page.rect("xy.pad")
        z_hitbox = page.node("z.panel").touch_bounds(page.rect("z.panel"))
        z_track = page.node("z.panel").track_bounds(page.rect("z.panel"))

        self.assertEqual((xy_panel.y, xy_panel.bottom),
                         (z_panel.y, z_panel.bottom))
        self.assertEqual((z_panel.y, z_panel.bottom),
                         (status_panel.y, status_panel.bottom))
        self.assertLessEqual(xy_panel.right, z_panel.x)
        self.assertLessEqual(z_panel.right, status_panel.x)
        self.assertGreaterEqual(xy_pad.x, xy_panel.x)
        self.assertLessEqual(xy_pad.right, xy_panel.right)
        self.assertGreaterEqual(xy_pad.y, xy_panel.y)
        self.assertLessEqual(xy_pad.bottom, xy_panel.bottom)
        self.assertGreaterEqual(z_hitbox.x, z_panel.x)
        self.assertLessEqual(z_hitbox.right, z_panel.right)
        self.assertLessEqual(z_hitbox.bottom, move.MOVE_CONTENT.bottom)
        self.assertEqual(z_track.bottom, page.rect("xy.actions").bottom)

    def test_vertical_scale_is_rendered_from_arranged_track_geometry(self):
        renderer = FeatherRenderer()
        values = move.snapshot_values(
            (0.0, 0.0, 0.0, True, True, True))
        values[move.MoveState.INERTIA] = 0.0
        values[move.MoveState.CURSOR] = None
        drawing = "\n".join(move.JOYSTICK_PAGE.draw(renderer, values))
        page = move.JOYSTICK_PAGE
        track = page.node("z.panel").track_bounds(page.rect("z.panel"))
        scale = page.node("z.panel")
        positions = subdivision_positions(
            track.y, track.height - 1, scale.scale_depth)

        for _index, y, level in positions:
            if level in (-1, 0):
                width = 12
            elif level == 1:
                width = 8
            else:
                width = 5
            x = track.x - scale.scale_gap - width
            self.assertIn(
                "-p %d %d -s %d 1" % (x, y, width), drawing)

    def test_joystick_feedback_only_repaints_changed_cards(self):
        for key, value, card in (
                (move.ToolheadState.X, 12.0, "position.card"),
                (move.MoveState.INERTIA, 12.0, "inertia.card")):
            with self.subTest(card=card):
                renderer = FeatherRenderer()
                batches = RenderCapture(renderer).batches
                initial = move.snapshot_values(
                    (0.0, 0.0, 30.0, True, True, True))
                initial.update({move.MoveState.INERTIA: 0.0,
                                move.MoveState.CURSOR: None})
                root = state_screen(renderer, move.JOYSTICK_PAGE, initial, title="Move")
                del batches[:]
                move.JOYSTICK_PAGE.state.update({key: value})
                root.paint()
                commands = batches[-1]
                frame = RenderFrame(commands, renderer)
                bounds = move.JOYSTICK_PAGE.rect(card)

                self.assertFalse(any("--batch button" in command for command in commands))
                self.assertTrue(frame.shapes)
                for shape in frame.shapes:
                    self.assertGreaterEqual(shape.bounds.x, bounds.x)
                    self.assertGreaterEqual(shape.bounds.y, bounds.y)
                    self.assertLessEqual(shape.bounds.right, bounds.right)
                    self.assertLessEqual(shape.bounds.bottom, bounds.bottom)

    def test_dirty_state_replaces_all_movement_partial_trees(self):
        self.assertFalse(hasattr(move, "JOYSTICK_POSITION_TREE"))
        self.assertFalse(hasattr(move, "JOYSTICK_MOVE_LAYOUT"))

        renderer = FeatherRenderer()
        initial = move.snapshot_values(
            (0.0, 0.0, 0.0, True, True, True))
        initial.update({
            move.MoveState.INERTIA: 0.0,
            move.MoveState.CURSOR: None,
        })
        move.JOYSTICK_PAGE.draw(renderer, initial)
        updated = move.snapshot_values(
            (1.0, 2.0, 3.0, True, True, True))
        updated.update({
            move.MoveState.INERTIA: 0.0,
            move.MoveState.CURSOR: None,
        })
        drawing = "\n".join(move.JOYSTICK_PAGE.update(renderer, updated))

        for value in ('"   1.0"', '"   2.0"', '"   3.0"'):
            self.assertIn(value, drawing)
        self.assertNotIn("--batch clear-hitboxes", drawing)
        self.assertNotIn("--batch hitbox", drawing)
        self.assertNotIn("DISABLE MOTORS", drawing)

    def test_joystick_screen_is_a_nested_object_tree(self):
        self.assertIn("xy.pad", move.JOYSTICK_PAGE.layout.keys())
        self.assertIn("home.buttons", move.JOYSTICK_PAGE.layout.keys())

    def test_joystick_primary_columns_use_simple_visual_proportions(self):
        xy = move.JOYSTICK_PAGE.rect("xy.panel")
        z = move.JOYSTICK_PAGE.rect("z.panel")
        status = move.JOYSTICK_PAGE.rect("status.panel")

        self.assertLessEqual(xy.right, z.x)
        self.assertLessEqual(z.right, status.x)
        self.assertGreater(xy.width, status.width)
        self.assertGreater(status.width, z.width)


class ZOffsetLayoutTest(unittest.TestCase):
    def test_summary_measurements_fit_without_losing_the_sign_or_precision(self):
        renderer = FeatherRenderer()
        results = dict(zip(z_offset.ZONE_ACTIONS, (-0.124, -0.125, 0.123, -0.121, -0.122)))
        frame = RenderFrame(z_offset.SUMMARY_PAGE.draw(renderer, {
            z_offset.SummaryState.RESULTS: results,
            z_offset.SummaryState.SELECTED: "average",
            z_offset.SummaryState.AVERAGE: -0.123,
        }), renderer)
        for key, value in results.items():
            button = frame.button(z_offset.ZONE_ACTIONS[key].wire_id)
            self.assertTrue(button.label.endswith("%+.3f" % value))
            self.assertLessEqual(renderer.text_width(button.label, button.font),
                                 button.bounds.width - 2 * renderer.BUTTON_TEXT_PADDING)

    def test_safe_z_briefing_shows_measurement_and_actions_below_instructions(self):
        renderer = FeatherRenderer()
        frame = RenderFrame(z_offset.SAFE_BRIEFING_PAGE.draw(renderer, {
            z_offset.SafeBriefingState.CURRENT: 17.3,
        }), renderer)
        instructions = sorted((text for text in frame.texts if text.wrap),
                              key=lambda text: text.y)
        self.assertTrue(instructions)
        measurement = next(text for text in frame.texts if "17.3" in text.value)
        for current, following in zip(instructions, instructions[1:] + [measurement]):
            self.assertLessEqual(current.y + current.max_height / 2,
                                 following.y - (following.max_height or 0) / 2)
        for action in (z_offset.SAFE_SKIP, z_offset.SAFE_CALIBRATE):
            self.assertGreater(frame.button(action.wire_id).bounds.y, measurement.y)

    def test_force_gauge_updates_through_dirty_page_tree(self):
        renderer = FeatherRenderer()
        state = {
            z_offset.PaperState.MANUAL: False,
            z_offset.PaperState.REFERENCE: "--",
            z_offset.PaperState.NOZZLE: "--",
            z_offset.PaperState.CANDIDATE: "--",
            z_offset.PaperState.PROBING: False,
            z_offset.PaperState.MOVING_TO_START: False,
            z_offset.PaperState.STEP: 0.010,
            z_offset.PaperState.READY: False,
            z_offset.PaperState.GAUGE: None,
            z_offset.PaperState.DIALOG: None,
            z_offset.PaperState.DIALOG_WEIGHT: 0.0,
        }
        z_offset.PAPER_PAGE.draw(renderer, state)

        gauge_bounds = z_offset.PAPER_PAGE.rect("paper.gauge")
        for value, expected in ((110.6, "111"), (-110.6, "-111"),
                                (9999.0, "9999"), (-0.2, "0")):
            with self.subTest(value=value):
                commands = z_offset.PAPER_PAGE.update(renderer, {z_offset.PaperState.GAUGE: {
                    "initial": 100.0, "minimum": -200.0,
                    "maximum": 9999.0, "value": value,
                }})
                frame = RenderFrame(commands, renderer)
                reading = frame.text(
                    " " + expected if expected.startswith("-") else expected)
                visible_center = reading.x + (
                    renderer.font_advance(reading.font) // 2
                    if expected.startswith("-") else 0)
                self.assertEqual(visible_center, gauge_bounds.center_x)
                self.assertLessEqual(
                    renderer.text_width(expected, reading.font),
                    gauge_bounds.width - 12)
                drawing = "\n".join(commands)
                self.assertNotIn("z.probe", drawing)
                self.assertNotIn("--batch clear-hitboxes", drawing)
                self.assertNotIn("--batch hitbox", drawing)

    def test_pressure_dialog_keeps_two_readable_lines(self):
        renderer = FeatherRenderer()
        values = {
            z_offset.PaperState.DIALOG: "pressure",
            z_offset.PaperState.DIALOG_WEIGHT: 0.0,
        }

        frame = RenderFrame(z_offset.PAPER_PAGE.draw(renderer, values), renderer)

        dialog = z_offset.PAPER_PAGE.rect("paper.pressure.dialog")

        def inside(x, y):
            return dialog.x <= x <= dialog.right and dialog.y <= y <= dialog.bottom

        lines = sorted(
            (text for text in frame.texts
             if inside(text.x, text.y) and text.font == "JetBrainsMono 8pt"),
            key=lambda text: text.y)
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[1].y - lines[0].y, 24)
        self.assertEqual(
            [button.font for button in frame.buttons.values()
             if inside(button.bounds.x, button.bounds.y)],
            ["JetBrainsMono Bold 12pt"])


if __name__ == "__main__":
    unittest.main()
