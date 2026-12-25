"""Cross-check physical QUICK frames against independently generated menu inventories."""
import random
import unittest
from itertools import combinations, groupby

from tests.test_feather_quick_actions import click, quick_hitbox, screen, show_print
from tests.test_feather_screen import StatusObject
from tests.feather_render_test_helper import shown_hitboxes, tapped_action
from feather.quick.actions import QuickCommand as Key, action
from ff5m_ui.screen import ScreenPage
from ui.layout_helpers import CONTENT_BOTTOM, HEADER_BOTTOM, SCREEN_WIDTH


# Include the exact four-column thresholds and much wider groups, not just
# random samples that might never hit the important boundaries.
WRAP_SIZES = (1, 2, 3, 4, 5, 7, 8, 9, 13, 16, 19, 24)
SURFACES = (("idle", ScreenPage.IDLE_HOME), ("printing", ScreenPage.PRINTING),
            ("paused", ScreenPage.PAUSED))


def matrix_case(case):
    rng = random.Random(20261222 + case)
    depth = case % 4
    groups = [("wrap", WRAP_SIZES[case]), ("wrap", 5), ("wrap", 3),
              ("row", 1), ("row", 2), ("row", 3)] + [("", 1)] * 8
    rng.shuffle(groups)
    lines = ["separator"]
    inventory = []
    readings = {}
    number = 0
    for group, n in groups:
        if rng.randrange(3):
            lines.extend(["separator"] * rng.randint(1, 2))
        if group:
            lines.append(group)
        members = []
        for _ in range(n):
            number += 1
            kind = "L" if number % 6 == 1 else "T" if number % 9 == 0 else "C"
            token = "%s%02d" % (kind, number)
            scope = ("yes" if number % 11 == 0 else "no" if number % 13 == 0 else "always")
            if kind == "L":
                missing = len(readings) % 4 == 0
                suffix = '{ printer.missing.value }' if missing else '{ printer.heater_bed.temperature }'
                readings[token] = "?" if missing else "25"
                fields = ['label "%s"' % token, "value: " + suffix]
            elif kind == "T":
                fields = ['toggle "%s FILTER"' % token, 'state: true', 'on: FILTER_ON', 'off: FILTER_OFF']
            else:
                caption = ("LONG CALIBRATION STEP" if number % 7 == 0 else
                           "ЭТАП" if number % 5 == 0 else "SET")
                # All static captions are within the public 24-character limit.
                caption = (token + " " + caption)[:24]
                fields = ['command "%s"' % caption, 'gcode: USER_MENU']
            if scope == "always" and kind != "T":
                lines.append(fields[0] + ": " + fields[1].split(": ", 1)[1])
            else:
                lines += fields + (["during_print: " + scope] if scope != "always" else []) + ["end"]
            members.append((token, scope))
        if group:
            lines.append("end")
        inventory.append((group, members))
    lines += ["separator"]
    for i in reversed(range(depth)):
        lines = ['menu "LEVEL %d"' % (i + 1), *lines, "end"]
    return "\n".join(lines), inventory, depth, readings


class QuickLayoutMatrixTest(unittest.TestCase):
    def press(self, host, capture, cmd):
        r = capture.latest.button(cmd.wire_id).bounds
        tapped = click(host, r.x + r.width // 2, r.y + r.height // 2)
        self.assertEqual(tapped, cmd.wire_id)

    def check_case(self, case, state, surface):
        config, inventory, depth, readings = matrix_case(case)
        host, capture = screen(state=state, favorites="LIGHT",
                               groups=(("feather_quick matrix", config, None),))
        if state != "idle":
            show_print(host, surface)
        box = quick_hitbox(host)
        click(host, box.x + 4, box.y + 4)
        path = (1,)
        for _ in range(depth):
            self.press(host, capture, action(Key.SUBMENU, path))
            path += (0,)

        expected = [[token for token, scope in members if scope == "always"
                     or (scope == "yes") == (state != "idle")] for _, members in inventory]
        all_tokens = {t for _, members in inventory for t, _ in members}
        seen = {}
        order = []
        page = 0
        checked_recovery = False
        while True:
            frame = capture.latest
            boxes = []
            positions = []
            hits = shown_hitboxes(host.renderer)
            # A native button with a two-line caption is composed of text
            # primitives plus one hitbox, not the single-line button opcode.
            for cmd, caption, _ in host._current_dialog_instance().content["items"]:
                if cmd is None:
                    continue
                token = caption.split(" ", 1)[0]
                if token not in all_tokens:
                    continue
                r = next(r for r in hits if r.action == cmd.wire_id)
                self.assertGreaterEqual(r.height, 44)
                self.assertGreaterEqual(r.width, 44)
                self.assertTrue(0 < r.x < r.x + r.width < SCREEN_WIDTH)
                self.assertTrue(HEADER_BOTTOM < r.y < r.y + r.height < CONTENT_BOTTOM)
                self.assertEqual(tapped_action(hits, r.x + r.width//2, r.y + r.height//2), cmd.wire_id)
                button = frame.buttons.get(cmd.wire_id)
                if button and button.label == caption:
                    self.assertLessEqual(host.renderer.text_width(caption, button.font),
                                         r.width - 2 * host.renderer.BUTTON_TEXT_PADDING)
                else:
                    # Full frames can also contain Home/Print under the modal.
                    parts = [t for t in frame.texts if t.x == r.x + r.width//2
                             and r.y <= t.y < r.y + r.height and t.value and t.value in caption]
                    self.assertEqual("".join(t.value.replace(" ", "") for t in parts), caption.replace(" ", ""))
                    for part in parts:
                        self.assertLessEqual(host.renderer.text_width(part.value, part.font), part.max_width)
                positions.append((r.y + r.height//2, r.x, token))
                boxes.append(r)
            missing = []
            for t in frame.texts:
                token = t.value.split(":", 1)[0]
                if token not in readings:
                    continue
                self.assertIsNotNone(t.max_width)
                self.assertTrue(0 < t.x < t.x + t.max_width < SCREEN_WIDTH)
                self.assertTrue(HEADER_BOTTOM < t.y < CONTENT_BOTTOM)
                self.assertEqual(t.value, "%s: %s" % (token, readings[token]))
                self.assertLessEqual(host.renderer.text_width(t.value, t.font), t.max_width)
                if readings[token] == "?":
                    missing.append((token, t.x, t.y))
                self.assertFalse(str(tapped_action(hits, t.x + 1, t.y)).startswith("quick."))
                positions.append((t.y, t.x, token))
            if missing and not checked_recovery:
                host.hardware["missing"] = StatusObject({"value": 85})
                host._update_cycle(host.reactor.now)
                for token, x, y in missing:
                    recovered = capture.latest.text(token + ": 85")
                    self.assertEqual((recovered.x, recovered.y), (x, y))
                self.assertEqual([r for r in shown_hitboxes(host.renderer) if r.action.startswith("quick.")],
                                 [r for r in hits if r.action.startswith("quick.")])
                del host.hardware["missing"]
                checked_recovery = True
            for a, b in combinations(boxes, 2):
                self.assertTrue(a.x + a.width <= b.x or b.x + b.width <= a.x
                                or a.y + a.height <= b.y or b.y + b.height <= a.y)
            for y, _, token in sorted(positions):
                self.assertNotIn(token, seen)
                seen[token] = (page, y)
                order.append(token)
            next_page = action(Key.PAGE, page + 1)
            if next_page.wire_id not in host.renderer.shown_actions():
                break
            self.press(host, capture, next_page)
            page += 1
            self.assertLess(page, 25, "pager must converge")

        self.assertTrue(checked_recovery, "no missing readout was exercised")
        self.assertEqual(order, [t for members in expected for t in members])
        last = (-1, -1)
        for (group, _), tokens in zip(inventory, expected):
            for where, members in groupby(tokens, key=seen.__getitem__):
                self.assertGreater(where, last)
                count = len(list(members))
                if group == "wrap":
                    self.assertLessEqual(count, 4)
                else:
                    self.assertEqual(count, len(tokens))
                last = where
        self.assertGreaterEqual(page + 1, 3)
        return page + 1, len(order)

    def test_shared_prefix_distinguishable_and_live_suffix_does_not_move_targets(self):
        names = ["THERMAL PROFILE ALPHA " + suffix for suffix in "ABCD"]
        commands = ['command "%s": USER_MENU' % name for name in names]
        dynamic = ['command "THERMAL PROFILE ALPHA { printer.heater_bed.tag }": USER_MENU']
        for fields in (commands, commands[:3] + dynamic):
            extra = "wrap\n" + "\n".join(fields) + "\nend"
            host, cap = screen(favorites="LIGHT", extra=extra)
            host.heater_bed.status['tag'] = "D"
            box = quick_hitbox(host)
            click(host, box.x + 4, box.y + 4)
            buttons = lambda: [cap.latest.button(action(Key.MACRO, (i,)).wire_id) for i in range(1, 5)]
            before = [btn.bounds for btn in buttons()]
            self.assertGreater(len({r.y for r in before}), 1)
            for btn, name in zip(buttons(), names):
                self.assertEqual(btn.label, name)
                self.assertLessEqual(host.renderer.text_width(name, btn.font) + 32, btn.bounds.width)
            if fields is not commands:
                host.heater_bed.status['tag'] = "E"
                host._update_cycle(host.reactor.now)
                self.assertEqual(buttons()[-1].label[-1], "E")
                self.assertEqual([btn.bounds for btn in buttons()], before)

    def test_paged_wrap_preserves_tracks_for_one_two_or_three_remaining(self):
        for size in (20, 21, 22, 23, 24):
            with self.subTest(size=size):
                cfg = ('menu "BANK"\nwrap\n' + '\n'.join('command "B%02d": USER_MENU' % i for i in range(size))
                       + '\nend\nend')
                host, cap = screen(favorites="LIGHT", extra=cfg)
                box = quick_hitbox(host)
                click(host, box.x + 3, box.y + 3)
                self.press(host, cap, action(Key.SUBMENU, (1,)))
                bounds = lambda i: cap.latest.button(action(Key.MACRO, (1, i)).wire_id).bounds
                tracks = [(bounds(i).x, bounds(i).width) for i in range(4)]
                self.assertEqual(len({bounds(i).y for i in (0, 4, 8, 12, 16)}), 5)
                if size == 20:
                    self.assertNotIn(action(Key.PAGE, 1).wire_id, host.renderer.shown_actions())
                    continue
                self.press(host, cap, action(Key.PAGE, 1))
                self.assertEqual([(bounds(i).x, bounds(i).width) for i in range(20, size)],
                                 tracks[:size-20])
                for i in range(size, 24):
                    x, w = tracks[i-20]
                    self.assertFalse(str(tapped_action(shown_hitboxes(host.renderer),
                                                       x + w//2, bounds(20).y + 22)).startswith("quick."))

    def test_fixed_three_columns_keep_the_entire_name_and_state_within_real_text_slots(self):
        for kind, name, state in (("command", "ABCDEFGHIJKLMNOPQRSTUVE", ""),
                                  ("toggle", "ABCDEFGHIJKLMNOPQRSTUVWX", "UNKNOWN")):
            config = ('command "%s": USER_MENU' % name if kind == "command" else
                      'toggle "%s"\nstate: { printer.missing.value }\non: FILTER_ON\noff: FILTER_OFF\nend' % name)
            host, cap = screen(favorites="LIGHT", extra='row\ncommand "A": USER_MENU\ncommand "B": USER_MENU\n'
                               + config + '\nend')
            box = quick_hitbox(host)
            click(host, box.x + 3, box.y + 3)
            left, middle = (cap.latest.button(action(Key.MACRO, (i,)).wire_id).bounds for i in (1, 2))
            center = 2 * middle.x - left.x + middle.width//2
            parts = [t for t in cap.latest.texts if t.x == center and middle.y <= t.y < middle.bottom]
            self.assertEqual(len(parts), 2)
            self.assertEqual("".join(t.value for t in parts).replace(" ", "").replace(":", ""), name + state)
            for part in parts:
                self.assertLessEqual(host.renderer.text_width(part.value, part.font), part.max_width)

    def test_fixed_three_columns_show_distinct_multiline_captions_and_dispatch_the_right_action(self):
        for state, surface in SURFACES:
            for prefix, suffixes in (("ПРОФИЛЬ МАТЕРИАЛА / ", "АБВ"), ("MATERIAL PROFILE / ", "ABC")):
                captions = [prefix + suffix for suffix in suffixes]
                commands = ("FILTER_ON", "FILTER_OFF", "USER_MENU")
                cfg = "row\n" + "\n".join('command "%s": %s' % item for item in zip(captions, commands)) + "\nend"
                host, cap = screen(state=state, favorites="LIGHT", extra=cfg)
                if state != "idle":
                    show_print(host, surface)
                with self.subTest(state=state, prefix=prefix):
                    for target, command in enumerate(commands):
                        q = quick_hitbox(host)
                        click(host, q.x + 3, q.y + 3)
                        hits = shown_hitboxes(host.renderer)
                        centers = []
                        for i, caption in enumerate(captions):
                            wire = action(Key.MACRO, (i + 1,)).wire_id
                            r = next(hit for hit in hits if hit.action == wire)
                            parts = sorted((t for t in cap.latest.texts if t.x == r.x + r.width//2
                                            and r.y <= t.y < r.y + r.height), key=lambda t: t.y)
                            self.assertEqual(len(parts), 2)
                            self.assertEqual("".join(t.value.replace(" ", "") for t in parts), caption.replace(" ", ""))
                            if prefix.isascii():
                                self.assertEqual(r.height, 44)  # two shorter ASCII ink boxes already fit
                            centers.append((r.x + r.width//2, r.y + r.height//2))
                        self.assertEqual(click(host, *centers[target]), action(Key.MACRO, (target + 1,)).wire_id)
                        self.assertEqual(host.gcode.commands[-1], command)

    def test_pagination_uses_the_rendered_multiline_track_height(self):
        # Five ordinary compact rows just fit. Five taller rows must not
        # squeeze their last control under the navigation footer.
        for prefix, rows_on_first_page in (("MATERIAL PROFILE / ", 5), ("ПРОФИЛЬ МАТЕРИАЛА / ", 4)):
            with self.subTest(prefix=prefix):
                declarations = ['menu "BANK"']
                for group in range(5):
                    declarations.append('row')
                    declarations.extend('command "%s%02d": USER_MENU' % (prefix, 3 * group + i) for i in range(3))
                    declarations.append('end')
                host, cap = screen(favorites="LIGHT", extra="\n".join(declarations + ["end"]))
                q = quick_hitbox(host)
                click(host, q.x + 2, q.y + 2)
                self.press(host, cap, action(Key.SUBMENU, (1,)))
                wires = [action(Key.MACRO, (1, i)).wire_id for i in range(15)]

                def visible():
                    return [wire for wire in wires if wire in host.renderer.shown_actions()]

                self.assertEqual(visible(), wires[:3 * rows_on_first_page])
                if rows_on_first_page < 5:
                    self.press(host, cap, action(Key.PAGE, 1))
                    self.assertEqual(visible(), wires[3 * rows_on_first_page:])
                    self.press(host, cap, action(Key.PAGE, 0))
                    self.assertEqual(visible(), wires[:3 * rows_on_first_page])

    def test_live_fixed_caption_does_not_move_hitboxes_or_replan_on_steady_ticks(self):
        from unittest.mock import patch
        from feather.quick import page as quick_page
        cfg = ('row\ncommand "A": FILTER_ON\ncommand "{ printer.heater_bed.caption }": USER_MENU'
               '\ncommand "C": FILTER_OFF\nend')
        host, cap = screen(favorites="LIGHT", extra=cfg)
        host.heater_bed.status['caption'] = 'SHORT'
        q = quick_hitbox(host)
        with patch.object(quick_page, 'select_page', wraps=quick_page.select_page) as plans:
            click(host, q.x + 2, q.y + 2)
            bounds = [r for r in shown_hitboxes(host.renderer) if r.action.startswith('quick.')]
            self.assertEqual(plans.call_count, 1)
            host.heater_bed.status['caption'] = 'ПРОФИЛЬ МАТЕРИАЛА / Б'
            host._update_cycle(host.reactor.now + 1)
            self.assertTrue(cap.latest.has_text('МАТЕРИАЛА / Б'))
            batches = len(cap.batches)
            for i in range(2, 12):
                host._update_cycle(host.reactor.now + i)
            self.assertEqual(len(cap.batches), batches)
            self.assertEqual(plans.call_count, 1)
            self.assertEqual([r for r in shown_hitboxes(host.renderer) if r.action.startswith('quick.')], bounds)

    def test_short_plain_menu_of_readouts_never_gains_a_page_for_its_alphabet(self):
        for prefix, dynamic in (("LABEL", False), ("МЕТКА", False), ("МЕТКА", True)):
            with self.subTest(prefix=prefix, dynamic=dynamic):
                names = [prefix + str(i) for i in range(7)]
                source = "{ printer.heater_bed.prefix }" if dynamic else prefix
                cfg = "\n".join('label "%s%d"\nend' % (source, i) for i in range(7))
                host, cap = screen(favorites="LIGHT", extra=cfg)
                host.heater_bed.status['prefix'] = prefix
                q = quick_hitbox(host)
                click(host, q.x + 2, q.y + 2)
                self.assertNotIn(action(Key.PAGE, 1).wire_id, host.renderer.shown_actions())
                self.assertTrue(all(cap.latest.has_text(name) for name in names))
                self.assertIn(action(Key.LIGHT).wire_id, host.renderer.shown_actions())

    def test_plain_menu_with_tall_button_budgets_full_width_readouts_at_their_actual_height(self):
        names = ["МЕТКА%d" % i for i in range(5)]
        body = ('menu "BANK"\n' + "\n".join('label "%s"\nend' % name for name in names)
                + '\ncommand "ЧЕТЫРЕ"\nenabled_if: false\ndisabled_hint: НЕТ РАЗРЕШЕНИЯ'
                '\ngcode: USER_MENU\nend\nend')
        host, cap = screen(favorites="LIGHT", extra=body)
        q = quick_hitbox(host)
        click(host, q.x + 2, q.y + 2)
        self.press(host, cap, action(Key.SUBMENU, (1,)))
        self.assertNotIn(action(Key.PAGE, 1).wire_id, host.renderer.shown_actions())
        self.assertTrue(all(cap.latest.has_text(name) for name in names))
        self.assertTrue(cap.latest.has_text('ЧЕТЫРЕ'))
        self.assertTrue(cap.latest.has_text('НЕТ РАЗРЕШЕНИЯ'))

    def test_dense_submenu_preserves_its_disabled_caption_and_reason(self):
        body = ('menu "BANK"\ncommand "ONE": FILTER_ON\ncommand "TWO": FILTER_ON\ncommand "THREE": FILTER_ON'
                '\ncommand "ЧЕТЫРЕ"\nenabled_if: { printer.heater_bed.allow }'
                '\ndisabled_hint: НЕТ РАЗРЕШЕНИЯ\ngcode: USER_MENU\nend\nend')
        host, cap = screen(favorites="LIGHT", extra=body)
        host.heater_bed.status['allow'] = True
        q = quick_hitbox(host)
        click(host, q.x + 2, q.y + 2)
        self.press(host, cap, action(Key.SUBMENU, (1,)))
        before = shown_hitboxes(host.renderer)
        target = action(Key.MACRO, (1, 3)).wire_id
        host.heater_bed.status['allow'] = False
        host._update_cycle(host.reactor.now + 1)
        self.assertTrue(cap.latest.has_text('ЧЕТЫРЕ'))
        self.assertTrue(cap.latest.has_text('НЕТ РАЗРЕШЕНИЯ'))
        self.assertEqual(shown_hitboxes(host.renderer), [r for r in before if r.action != target])
        host.heater_bed.status['allow'] = True
        host._update_cycle(host.reactor.now + 2)
        self.assertEqual(shown_hitboxes(host.renderer), before)

    def test_fixed_readouts_show_live_suffix_without_moving_or_stealing_taps(self):
        cases = (
            ('label "CHAMBER TEMPERATURE": { printer.heater_bed.readout }', 'CHAMBER TEMPERATURE: ', ('45', '85')),
            ('label "ABCDEFGHIJKLMNOPQRSTUVW{ printer.heater_bed.readout }"\nend', 'ABCDEFGHIJKLMNOPQRSTUVW', ('4', '8')),
            ('label "AAA BBBBBBBBBBBBBBBB CC{ printer.heater_bed.readout }"\nend', 'AAA BBBBBBBBBBBBBBBB CC', ('4', '8')),
        )
        for columns in (2, 3):
            for declaration, prefix, values in cases:
                with self.subTest(columns=columns, prefix=prefix):
                    fields = ['row', 'command "LEFT": FILTER_ON', declaration]
                    if columns == 3:
                        fields.append('command "RIGHT": FILTER_OFF')
                    host, cap = screen(favorites="LIGHT", extra="\n".join(fields + ['end']))
                    box = quick_hitbox(host)
                    host.heater_bed.status['readout'] = values[0]
                    click(host, box.x + 3, box.y + 3)
                    left = action(Key.MACRO, (1,))
                    right = action(Key.MACRO, (3,)) if columns == 3 else None
                    first = cap.latest.button(left.wire_id).bounds
                    last = cap.latest.button(right.wire_id).bounds if right else None
                    for value in values:
                        host.heater_bed.status['readout'] = value
                        host._update_cycle(host.reactor.now)
                        self.assertEqual(cap.latest.button(left.wire_id).bounds, first)
                        if right:
                            self.assertEqual(cap.latest.button(right.wire_id).bounds, last)
                        hits = shown_hitboxes(host.renderer)
                        label = [t for t in cap.latest.texts if first.right < t.x < (last.x if last else SCREEN_WIDTH)
                                 and first.y <= t.y < first.bottom and t.value in prefix + value]
                        self.assertEqual(''.join(t.value.replace(' ', '').replace('\n', '') for t in label),
                                         (prefix + value).replace(' ', ''))
                        for part in label:
                            self.assertLessEqual(host.renderer.text_width(part.value, part.font), part.max_width)
                            self.assertFalse(str(tapped_action(hits, part.x + 1, part.y)).startswith('quick.'))
                    self.press(host, cap, right or left)
                    self.assertEqual(host.gcode.commands, ['FILTER_OFF' if right else 'FILTER_ON'])

    def test_fixed_row_whitespace_collapses_to_one_line_and_remains_tappable(self):
        for title in ("ALPHA              BETA", "{ printer.heater_bed.caption }"):
            with self.subTest(title=title):
                cfg = ('row\ncommand "A": FILTER_ON\ncommand "B": FILTER_OFF\n'
                       'command "%s": USER_MENU\nend' % title)
                host, cap = screen(favorites="LIGHT", extra=cfg)
                host.heater_bed.status["caption"] = "ALPHA              BETA"
                box = quick_hitbox(host)
                self.assertEqual(click(host, box.x + 3, box.y + 3), "nav.quick")
                button = cap.latest.button(action(Key.MACRO, (3,)).wire_id)
                self.assertEqual(button.label.split(), ["ALPHA", "BETA"])
                self.press(host, cap, action(Key.MACRO, (3,)))
                self.assertEqual(host.gcode.commands, ["USER_MENU"])

    def test_fixed_row_disabled_reasons_fit_and_identify_their_controls(self):
        pairs = (("ABCDEFGHIJKLMNOPQRSTUVWX", "HEAT FIRST"), ("C", "PLEASE HEAT NOZZLE FIRST"))
        for active in (pairs[:1], pairs[1:], pairs):
            with self.subTest(active=active):
                lines = ['row'] + ['command "OTHER %d": FILTER_OFF' % i for i in range(3 - len(active))]
                for name, hint in active:
                    lines += ['command "%s"' % name, 'enabled_if: false', 'disabled_hint: ' + hint,
                              'gcode: USER_MENU', 'end']
                host, cap = screen(favorites="LIGHT", extra="\n".join(lines + ["end"]))
                box = quick_hitbox(host)
                click(host, box.x + 3, box.y + 3)
                for name, hint in active:
                    reason = cap.latest.text(hint)
                    self.assertLessEqual(host.renderer.text_width(hint, reason.font), reason.max_width)
                    self.assertTrue(any(t.value == name and abs(t.y - reason.y) <= 24
                                        for t in cap.latest.texts))
                for i in range(4-len(active), 4):
                    self.assertNotIn(action(Key.MACRO, (i,)).wire_id, host.renderer.shown_actions())

    def test_ordinary_grid_guard_labels_fit_without_moving_targets(self):
        for nested in (False, True):
            for hint in ("HEAT FIRST", "HEAT CHAMBER TO 55 FIRST", "W" * 24):
                with self.subTest(nested=nested, hint=hint):
                    body = ('command "UNLOAD"\nenabled_if: { printer.heater_bed.allow }\n'
                            'disabled_hint: %s\ngcode: USER_MENU\nend' % hint)
                    cfg = 'menu "BANK"\n' + body + '\nend' if nested else body
                    host, cap = screen(favorites="LIGHT", extra=cfg)
                    host.heater_bed.status['allow'] = True
                    q = quick_hitbox(host)
                    click(host, q.x + 3, q.y + 3)
                    if nested:
                        self.press(host, cap, action(Key.SUBMENU, (1,)))
                    cmd = action(Key.MACRO, (1, 0) if nested else (1,)).wire_id
                    b = cap.latest.button(cmd).bounds
                    static_target = action(Key.MENU if nested else Key.LIGHT).wire_id
                    before = cap.latest.button(static_target).bounds
                    host.heater_bed.status['allow'] = False
                    host._update_cycle(host.reactor.now + 1)
                    self.assertNotIn(cmd, host.renderer.shown_actions())
                    t = cap.latest.text(hint)
                    self.assertLessEqual(host.renderer.text_width(hint, t.font), t.max_width)
                    self.assertTrue(cap.latest.has_text("UNLOAD"))
                    self.assertEqual(cap.latest.button(static_target).bounds, before)
                    host.heater_bed.status['allow'] = True
                    host._update_cycle(host.reactor.now + 2)
                    self.assertEqual(click(host, b.x + b.width // 2, b.y + b.height // 2), cmd)
                    self.assertEqual(host.gcode.commands, ["USER_MENU"])

    def test_guard_changes_never_move_another_actions_touch_target(self):
        guarded = ["row"]
        for n in range(3):
            guarded.extend(('command "MATERIAL %d"' % n, 'enabled_if: { printer.heater_bed.allow }',
                            'disabled_hint: PLEASE HEAT NOZZLE FIRST', 'gcode: USER_MENU', 'end'))
        guarded += ['end', 'command "RUN FIRST": FILTER_ON', 'command "RUN SECOND": FILTER_OFF']
        for nested in (False, True):
            for initial in (False, True):
                with self.subTest(nested=nested, initial=initial):
                    body = '\n'.join(guarded)
                    cfg = 'menu "BANK"\n' + body + '\nend' if nested else body
                    host, cap = screen(favorites="LIGHT", extra=cfg)
                    host.heater_bed.status['allow'] = initial
                    q = quick_hitbox(host)
                    click(host, q.x + 3, q.y + 3)
                    if nested:
                        self.press(host, cap, action(Key.SUBMENU, (1,)))
                    if not nested:
                        # Home adds LIGHT before the row, putting RUN SECOND on page two.
                        self.press(host, cap, action(Key.PAGE, 1))
                    wire = action(Key.MACRO, (1, 4) if nested else (5,)).wire_id
                    before = cap.latest.button(wire).bounds
                    host.heater_bed.status['allow'] = not initial
                    host._update_cycle(host.reactor.now + 1)
                    self.assertEqual(cap.latest.button(wire).bounds, before)
                    self.assertEqual(click(host, before.x + before.width // 2, before.y + before.height // 2), wire)
                    self.assertEqual(host.gcode.commands, ['FILTER_OFF'])

    def test_seeded_layouts_exactly_once_on_each_surface(self):
        for case in range(len(WRAP_SIZES)):
            for state, surface in SURFACES:
                with self.subTest(case=case, state=state):
                    self.check_case(case, state, surface)
