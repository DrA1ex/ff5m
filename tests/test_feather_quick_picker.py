"""Picker cards use the ordinary native modal and the whole row as its action."""
import base64
import struct
import unittest
from copy import deepcopy
from unittest import mock

from tests.feather_render_test_helper import RenderFrame, shown_hitboxes, tapped_action
from feather.quick.actions import QuickCommand as Key, action
from feather.quick.page import create_page, PICKER_ROW_HEIGHT
from feather.quick import picker as picker_module
from ui.layout_helpers import CONTENT_BOTTOM, HEADER_BOTTOM
from ui.renderer import BinaryCommand, FeatherRenderer


def icon_blob():
    raw = bytes([0xf0]) * (64 * 64 // 8)
    return (struct.pack("<4sBBBBHHII", b"FXI1", 1, 0, 2, 1, 64, 64, len(raw), len(raw))
            + struct.pack("<2I", 0xff000000, 0xffffffff) + raw)


def contains_color_icon(commands, color):
    # Read the actual binary image submitted to Typer, including every pixel.
    from feather.previews import decode_fxi1
    for cmd in commands:
        if isinstance(cmd, BinaryCommand):
            image = decode_fxi1(cmd.payload)
            if ((image["width"], image["height"], image["palette"]) ==
                    (40, 40, (0, 0xff000000 | int(color, 16)))
                    and image["packed"] == b"\xff" * 200):
                return True
    return False


def picker_content(items=(), lines=(), page=0, pages=1):
    return {"mode": "picker", "title": "PICK ITEM", "tone": "info", "items": items,
            "lines": lines, "footer": ((action(Key.MENU), "BACK", "enabled"),),
            "page": page, "pages": pages}


class QuickPickerPageTest(unittest.TestCase):
    def render(self, content):
        renderer = FeatherRenderer()
        renderer.begin_page("Picker test")
        commands = list(create_page(content).draw(renderer))
        frame = RenderFrame([cmd for cmd in commands if isinstance(cmd, str)], renderer)
        return renderer, commands, frame

    def test_icon_color_image_no_icon_and_disabled_busy_rows(self):
        commands = [action(Key.PICK, ((3,), sid)) for sid in range(4)]
        blob = icon_blob()
        renderer, output, frame = self.render(picker_content((
            (commands[0], ("COLOR", "Green material"), "enabled", "12AB34"),
            (commands[1], ("IMAGE", "FXI1 material"), "enabled", blob),
            (commands[2], ("NO ICON", "No picture"), "disabled", None),
            (commands[3], ("BUSY", "PENDING"), "busy", None),
        ), pages=2))
        hits = shown_hitboxes(renderer)
        rows = [next(hit for hit in hits if hit.action == cmd.wire_id) for cmd in commands[:2]]
        self.assertTrue(any(isinstance(cmd, BinaryCommand) and cmd.payload == blob for cmd in output))
        self.assertTrue(contains_color_icon(output, "12AB34"))
        for row in rows:
            self.assertEqual(row.height, PICKER_ROW_HEIGHT)
            self.assertTrue(HEADER_BOTTOM < row.y and row.y + row.height < CONTENT_BOTTOM)
            for dx in (2, row.width//2, row.width-2):
                self.assertEqual(tapped_action(hits, row.x + dx, row.y + row.height//2), row.action)
        self.assertLessEqual(rows[0].y + rows[0].height, rows[1].y)
        self.assertFalse(any(h.action in {cmd.wire_id for cmd in commands[2:]} for h in hits))
        self.assertLess(frame.text("NO ICON").x, frame.text("COLOR").x)
        self.assertLess(frame.text("COLOR").x, frame.text("IMAGE").x)
        self.assertTrue(frame.has_text("Green material"))
        self.assertTrue(frame.has_text("FXI1 material"))
        self.assertTrue(frame.has_text("PENDING"))
        self.assertTrue(frame.has_text("1/2"))

    def test_empty_and_short_page_keep_the_same_footer_position(self):
        empty, _, frame = self.render(picker_content(lines=("NO ITEMS",)))
        self.assertTrue(frame.has_text("NO ITEMS"))
        single, output, frame = self.render(picker_content((
            (action(Key.PICK, ((3,), 42)), ("ONLY ITEM", ""), "enabled", None),)))
        self.assertTrue(frame.has_text("ONLY ITEM"))
        self.assertFalse(any(isinstance(cmd, BinaryCommand) for cmd in output))
        def back(renderer):
            return next(h for h in shown_hitboxes(renderer) if h.action == action(Key.MENU).wire_id)
        self.assertEqual(back(empty), back(single))


class QuickPickerWorkflowTest(unittest.TestCase):
    OPTIONS = '''menu "PROFILES"
picker "PICK ONE"
  items: { printer.heater_bed.options }
  key: id
  title: { item.name }
  icon: { item.icon }
  enabled_if: { printer.heater_bed.allow }
  keep_open: yes
  gcode: USER_MENU ID={item.id}
end
end'''

    def open(self):
        from tests.test_feather_quick_actions import click, quick_hitbox, screen, tap
        h, capture = screen(favorites="LIGHT", extra=self.OPTIONS)
        status = h.heater_bed.status
        status.update(allow=True, options=[
            {"id": i, "name": "Profile " + str(i), "icon": "bad"} for i in range(6)])
        box = quick_hitbox(h)
        click(h, box.x + 5, box.y + 5)
        tap(h, action(Key.SUBMENU, (1,)).wire_id)
        tap(h, action(Key.PICKER, (1, 0)).wire_id)
        self.assertTrue(capture.latest.has_text("Profile 0"))
        self.assertTrue(capture.latest.has_text("1/2"))
        return h, capture, status

    def test_paged_pick_uses_id_across_reorder_and_ignores_stale_tap(self):
        from tests.test_feather_quick_actions import tap
        h, c, data = self.open()
        tap(h, action(Key.PAGE, 1).wire_id)
        pick = action(Key.PICK, ((1, 0), 4)).wire_id
        self.assertIn(pick, h.renderer.shown_actions())
        data['options'].reverse()
        tap(h, pick)
        self.assertEqual(h.gcode.commands, ['USER_MENU ID=4'])
        h._update_cycle(h.reactor.now)
        tap(h, pick)
        self.assertEqual(h.gcode.commands, ['USER_MENU ID=4'])
        data['options'] = []
        h.reactor.now += 1
        h._update_cycle(h.reactor.now)
        self.assertTrue(c.latest.has_text("NO ITEMS"))
        tap(h, action(Key.SUBMENU, (1,)).wire_id)
        self.assertTrue(c.latest.has_text("PROFILES"))

    def test_removed_duplicated_or_disabled_row_is_not_dispatched_from_queue(self):
        from tests.test_feather_quick_actions import QuickWorkflowTest, tap
        for change in ("remove", "duplicate", "guard", "reorder"):
            with self.subTest(change=change):
                h, _, data = self.open()
                q = QuickWorkflowTest()
                mutex, pending = q.hold_dispatcher(h)
                wire = action(Key.PICK, ((1, 0), 0)).wire_id
                tap(h, wire)
                tap(h, wire)
                self.assertEqual(len(pending), 1)
                if change == "remove":
                    data['options'].pop(0)
                elif change == "duplicate":
                    data['options'].append(dict(data['options'][0]))
                elif change == "guard":
                    data['allow'] = False
                else:
                    data['options'].reverse()
                q.release_dispatcher(h, mutex, pending)
                self.assertEqual(h.gcode.commands, ['USER_MENU ID=0'] if change == "reorder" else [])


class QuickPickerRefreshTest(unittest.TestCase):
    OPTIONS = '''menu "PROFILES"
label "COUNT": { printer.heater_bed.count }
picker "PICK ONE"
  items: { printer.demo_options.rows }
  key: id
  title: { item.name }
  subtitle: { item.detail }
  icon: { item.icon }
  keep_open: yes
  gcode: USER_MENU ID={item.id}
end
end'''
    PATH = (1, 1)

    class Source:
        def __init__(self, rows):
            self.status = {"rows": rows}
            self.reads = []

        def get_status(self, eventtime):
            self.reads.append(eventtime)
            # This ordinary provider may reuse its dictionary across UI polls.
            return self.status

    @staticmethod
    def rows(count):
        return [{"id": i, "name": "Profile %d" % i, "detail": "Detail %d" % i,
                 "icon": {"fxi1_b64": "bad%%"}} for i in range(count)]

    def start(self, count=6, *, picker=True):
        from tests.test_feather_quick_actions import click, quick_hitbox, screen, tap
        h, capture = screen(favorites="LIGHT", extra=self.OPTIONS)
        source = self.Source(self.rows(count))
        h.hardware['demo_options'] = source
        h.heater_bed.status['count'] = 1
        box = quick_hitbox(h)
        click(h, box.x + 5, box.y + 5)
        tap(h, action(Key.SUBMENU, (1,)).wire_id)
        self.assertTrue(capture.latest.has_text("COUNT: 1"))
        if picker:
            tap(h, action(Key.PICKER, self.PATH).wire_id)
        return h, capture, source

    @staticmethod
    def refresh(h, dt=1.1):
        h.reactor.now += dt
        h._refresh_quick_actions(h.reactor.now)

    def tap_now(self, h, key, payload=None):
        # A real touch after the global debounce, but before the next 1Hz poll.
        h.reactor.now += .2
        h._handle_touch_action(action(key, payload).wire_id)

    def test_presence_guard_does_not_read_inventory_until_a_field_is_displayed(self):
        from tests.test_feather_quick_actions import click, quick_hitbox, screen, tap
        items = 'menu "WAREHOUSE"\nlabel "READY": { printer.demo_options.ready }\nend'
        group = ("feather_quick warehouse", items, "{ 'demo_options' in printer }")
        h, c = screen(favorites="LIGHT", groups=(group,))
        source = self.Source(self.rows(100))
        source.status["ready"] = 1
        h.hardware["demo_options"] = source
        box = quick_hitbox(h)
        click(h, box.x + 5, box.y + 5)
        for _ in range(3):
            self.refresh(h)
        wire = action(Key.SUBMENU, (1,)).wire_id
        self.assertIn(wire, h.renderer.shown_actions())
        self.assertEqual(source.reads, [])
        tap(h, wire)
        self.assertTrue(c.latest.has_text("READY: 1"))
        self.assertEqual(len(source.reads), 1)
        h.hardware["demo_options"] = object()  # registered, but not a status provider
        self.refresh(h)
        self.assertNotIn(wire, h.renderer.shown_actions())
        self.assertTrue(c.latest.has_text("QUICK ACTIONS"))

    def test_fast_keep_open_pick_reads_once_to_choose_and_once_for_the_result(self):
        h, c, source = self.start(count=6)
        first = len(source.reads)
        def execute(command):
            h.gcode.commands.append(command)
            source.status['rows'][0]['name'] = "Chosen profile"
        h.gcode.run_script = execute
        self.tap_now(h, Key.PICK, (self.PATH, 0))
        self.assertEqual(h.gcode.commands, ["USER_MENU ID=0"])
        self.assertTrue(c.latest.has_text("Chosen profile"))
        self.assertEqual(len(source.reads) - first, 2)

    def test_stable_direct_pick_keeps_the_dialog_and_schedules_no_callback(self):
        from tests.test_feather_screen import DeferredReactor
        h, _, _ = self.start(count=6)
        h.reactor = DeferredReactor(h.reactor.now)
        shown = h._current_dialog_instance()
        during = []
        def execute(command):
            h.gcode.commands.append(command)
            during.append(h._current_dialog_instance())
        h.gcode.run_script = execute
        self.tap_now(h, Key.PICK, (self.PATH, 0))
        self.assertEqual(h.gcode.commands, ["USER_MENU ID=0"])
        self.assertIs(during[0], shown)
        self.assertIs(h._current_dialog_instance(), shown)
        self.assertEqual(h.reactor.callbacks, [])

    def test_pick_keeps_only_the_id_and_releases_borrowed_inventory_before_dispatch(self):
        import weakref
        class Publication(dict):
            pass
        h, c, source = self.start(count=20)
        source.status = Publication(source.status)
        previous = weakref.ref(source.status)
        pinned = []
        def execute(command):
            h.gcode.commands.append(command)
            source.status = {"rows": self.rows(1)}
            source.status["rows"][0]["name"] = "Updated after dispatch"
            pinned.append(previous() is not None)
        h.gcode.run_script = execute
        self.tap_now(h, Key.PICK, (self.PATH, 0))
        self.assertEqual(h.gcode.commands, ["USER_MENU ID=0"])
        self.assertEqual(pinned, [False])
        self.assertTrue(c.latest.has_text("Updated after dispatch"))

    def test_yielding_direct_pick_blocks_duplicate_and_clears_its_pending_state(self):
        h, c, source = self.start(count=6)
        wire = action(Key.PICK, (self.PATH, 0)).wire_id
        during = []
        def execute(command):
            h.gcode.commands.append(command)
            if len(h.gcode.commands) == 1:  # simulate input while the macro yields
                self.tap_now(h, Key.PICK, (self.PATH, 0))
                h.reactor.now += 1.1
                h._update_cycle(h.reactor.now)
                during.append((wire in h.renderer.shown_actions(), c.latest.has_text("PENDING")))
        h.gcode.run_script = execute
        self.tap_now(h, Key.PICK, (self.PATH, 0))
        self.assertEqual(during, [(False, True)])
        self.assertEqual(h.gcode.commands, ["USER_MENU ID=0"])
        self.assertIn(wire, h.renderer.shown_actions())
        self.assertFalse(c.latest.has_text("PENDING"))

    def test_ten_hz_stable_picker_only_polls_once_per_second_and_never_draws(self):
        picker_module._decode_fxi1.cache_clear()
        self.addCleanup(picker_module._decode_fxi1.cache_clear)
        h, c, source = self.start(count=400)
        h._update_cycle(h.reactor.now)  # let non-Quick page/footer initialization settle
        visible = h._current_dialog_instance()
        frames = len(c.submitted)
        initial_reads = len(source.reads)
        initial_decodes = picker_module._decode_fxi1.cache_info().misses
        self.assertEqual(initial_decodes, 1)  # all four rows share one bad FXI1 payload
        start = h.reactor.now
        from feather.quick import controller
        with mock.patch.object(controller, 'action', wraps=controller.action) as build_action, \
             mock.patch.object(picker_module.Picker, 'rows', autospec=True,
                               side_effect=picker_module.Picker.rows) as rows, \
             mock.patch.object(picker_module.Picker, 'display', autospec=True,
                               side_effect=picker_module.Picker.display) as display:
            for step in range(1, 51):
                h.reactor.now = start + step / 10
                # Equal data may arrive as a new list and new dictionaries.
                source.status['rows'] = deepcopy(source.status['rows'])
                h._update_cycle(h.reactor.now)
            reads = source.reads[initial_reads:]
            self.assertGreaterEqual(len(reads), 4)
            self.assertLessEqual(len(reads), 5)
            self.assertTrue(all(b - a >= .999 for a, b in zip(reads, reads[1:])), reads)
            self.assertLessEqual(rows.call_count, 5)
            self.assertLessEqual(display.call_count, 20)
            build_action.assert_not_called()
        self.assertEqual(picker_module._decode_fxi1.cache_info().misses, initial_decodes)
        self.assertIs(h._current_dialog_instance(), visible)
        self.assertEqual(len(c.submitted), frames)

    def test_only_visible_projection_changes_repaint_and_explicit_page_is_immediate(self):
        h, c, source = self.start(count=8)
        rows = source.status['rows']
        frames = len(c.submitted)
        # Off-page fields can change in place without invalidating the visible cards.
        rows[7].update(name="Other half", detail="Updated off-page", icon="#123456")
        self.refresh(h)
        self.assertEqual(len(c.submitted), frames)
        self.tap_now(h, Key.PAGE, 1)
        self.assertTrue(c.latest.has_text("Other half"))
        self.assertTrue(c.latest.has_text("Updated off-page"))
        self.assertTrue(c.latest.has_text("2/2"))
        self.tap_now(h, Key.PAGE, 0)
        self.assertTrue(c.latest.has_text("Profile 0"))

        for field, value in (("name", "Renamed profile"), ("detail", "Updated detail"),
                             ("icon", "#FF3030"),
                             ("icon", {"fxi1_b64": base64.b64encode(icon_blob()).decode("ascii")}),
                             ("id", 99)):
            with self.subTest(field=field):
                frames = len(c.submitted)
                rows[0][field] = value
                self.refresh(h, .1)
                self.assertEqual(len(c.submitted), frames)
                self.refresh(h)
                self.assertGreater(len(c.submitted), frames)
                if field == "icon":
                    emitted = [command for batch in c.batches[frames:] for command in batch]
                    if isinstance(value, dict):
                        self.assertTrue(any(isinstance(cmd, BinaryCommand) and cmd.payload == icon_blob()
                                            for cmd in emitted))
                    else:
                        self.assertTrue(contains_color_icon(emitted, value[1:]))
                frames = len(c.submitted)
                self.refresh(h)
                self.assertEqual(len(c.submitted), frames)
        self.assertTrue(c.latest.has_text("Renamed profile"))
        self.assertTrue(c.latest.has_text("Updated detail"))
        self.assertIn(action(Key.PICK, (self.PATH, 99)).wire_id, h.renderer.shown_actions())
        self.assertNotIn(action(Key.PICK, (self.PATH, 0)).wire_id, h.renderer.shown_actions())

    def test_hidden_picker_does_not_read_inventory_and_parent_label_still_updates(self):
        h, c, source = self.start(picker=False)
        self.assertEqual(source.reads, [])
        for _ in range(30):
            h.reactor.now += .1
            h._update_cycle(h.reactor.now)
        self.assertEqual(source.reads, [])
        h.heater_bed.status['count'] = 2
        h.reactor.now += 1
        h._update_cycle(h.reactor.now)
        self.assertTrue(c.latest.has_text("COUNT: 2"))
        self.tap_now(h, Key.PICKER, self.PATH)
        self.assertTrue(c.latest.has_text("Profile 0"))
        self.tap_now(h, Key.SUBMENU, (1,))
        before = len(source.reads)
        for _ in range(30):
            h.reactor.now += .1
            h._update_cycle(h.reactor.now)
        self.assertEqual(len(source.reads), before)
        self.tap_now(h, Key.MENU)
        self.tap_now(h, Key.CLOSE)
        h.reactor.now += 1
        h._update_cycle(h.reactor.now)
        self.assertEqual(len(source.reads), before)

    def test_empty_one_large_and_oversized_inventory_recover_without_spinning(self):
        h, c, source = self.start(count=0)
        self.assertTrue(c.latest.has_text("NO ITEMS"))
        for count in (1, picker_module.MAX_ROWS, max(1000, picker_module.MAX_ROWS + 1), 0, 1):
            with self.subTest(count=count):
                source.status['rows'] = self.rows(count)
                before = len(c.submitted)
                self.refresh(h)
                self.assertGreater(len(c.submitted), before)
                label = ("DATA UNAVAILABLE" if count > picker_module.MAX_ROWS else
                         "NO ITEMS" if not count else "Profile 0")
                self.assertTrue(c.latest.has_text(label))
                if label == "Profile 0":
                    expected = min(count, 4)
                    cards = [hit for hit in shown_hitboxes(h.renderer) if hit.action.startswith("quick.pick.")]
                    self.assertEqual(len(cards), expected)
                before = len(c.submitted)
                self.refresh(h)
                self.assertEqual(len(c.submitted), before)
