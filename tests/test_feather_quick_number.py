"""Public Home/Print touches exercise guarded actions and the actual numeric keypad."""
import unittest

from tests import test_feather_quick_actions as support
from tests.test_feather_quick_actions import (Key, ScreenDialog, ScreenPage,
                                            action, click, quick_hitbox, screen, show_print, tap)
from tests.feather_render_test_helper import shown_hitboxes
from feather.quick.config import parse_actions


GROUP = """menu "WORKSHOP"
menu "FINE ADJUST"
command "ONE": USER_MENU
command "TWO": USER_MENU
command "THREE": USER_MENU
command "FOUR": USER_MENU
command "FIVE": USER_MENU
number "LIVE Z"
  type: float
  decimals: 2
  min: -1
  max: 1
  initial: { printer['gcode_macro FILTER'].z }
  enabled_if: { printer['gcode_macro FILTER'].enabled }
  disabled_hint: UNLOCK ADJUSTMENT
  gcode: USER_MENU Z={value}
  keep_open: yes
end
end
end"""
GUARDED = """command "UNLOAD"
enabled_if: { printer['gcode_macro FILTER'].enabled }
disabled_hint: HEAT NOZZLE FIRST
keep_open: yes
gcode: USER_MENU
end
toggle "FILTER"
state: { printer['gcode_macro FILTER'].filter }
enabled_if: { printer['gcode_macro FILTER'].enabled }
on: FILTER_ON
off: FILTER_OFF
end"""


class QuickNumberTest(unittest.TestCase):
    def press(self, host, cap, wire):
        if not isinstance(wire, str):
            wire = wire.wire_id
        b = next((region for region in shown_hitboxes(host.renderer) if region.action == wire), None)
        self.assertIsNotNone(b, wire)
        self.assertEqual(click(host, b.x + b.width // 2, b.y + b.height // 2), wire)

    def deep(self, surface):
        groups = [("feather_quick fine", GROUP, "{ printer['gcode_macro FILTER'].shown }"),
                  ("feather_quick other", 'command "STATUS": PARK_HEAD', None)]
        h,c = screen(state=surface, favorites="LIGHT", groups=groups)
        live = h.hardware['gcode_macro FILTER'].status
        live.update(shown=True, enabled=True, z=.25)
        if surface != 'idle':
            show_print(h, ScreenPage.PAUSED if surface == 'paused' else ScreenPage.PRINTING)
        q = quick_hitbox(h)
        click(h, q.x + 5, q.y + 5)
        for key in (action(Key.SUBMENU,(1,)), action(Key.SUBMENU,(1,0)), action(Key.PAGE,1)):
            self.press(h,c,key)
        return h,c,live,action(Key.NUMBER,(1,0,5))

    def test_float_keypad_cancel_restores_nested_page_and_confirms_one_frozen_draft(self):
        for surface in ('idle','printing','paused'):
            with self.subTest(surface=surface):
                h,c,live,n = self.deep(surface)
                self.press(h,c,n)
                self.assertEqual(h._current_dialog(), ScreenDialog.NUMERIC_INPUT)
                self.assertTrue(c.latest.has_text('0.25'))
                live['z'] = .94
                h._update_cycle(h.reactor.now)
                self.assertTrue(c.latest.has_text('0.25'))
                tap(h,'nav.back')
                self.assertTrue(c.latest.has_text('2/2'))
                self.assertIn(n.wire_id,h.renderer.shown_actions())
                self.assertFalse(h.gcode.commands)
                self.press(h,c,n)
                self.assertTrue(c.latest.has_text('0.94'))
                for token in ('backspace',)*4+('sign','decimal','6','2','5'):
                    self.press(h,c,'quick.key.'+token)
                self.assertIn('-0.62', [text.value.strip() for text in c.latest.texts])
                self.press(h,c,'quick.key.confirm')
                self.assertEqual(h.gcode.commands,['USER_MENU Z=-0.62'])
                tap(h,'quick.key.confirm')
                self.assertEqual(h.gcode.commands,['USER_MENU Z=-0.62'])
                self.assertTrue(c.latest.has_text('2/2'))

    def test_group_disappears_or_enabled_if_changes_while_editing_and_before_queue_release(self):
        for change in ('before-ok','while-open','group','queue','ok-queue'):
            with self.subTest(change=change):
                h,c,live,n=self.deep('printing')
                self.press(h,c,n)
                if change=='before-ok':
                    live['enabled']=False
                    self.press(h,c,'quick.key.confirm')
                elif change in ('while-open','group'):
                    live['shown' if change=='group' else 'enabled']=False
                    h._update_cycle(h.reactor.now)
                    self.assertNotEqual(h._current_dialog(),ScreenDialog.NUMERIC_INPUT)
                    tap(h,'quick.key.confirm')
                    self.assertTrue(c.latest.has_text('QUICK ACTIONS' if change=='group' else 'FINE ADJUST'))
                else:
                    q=support.QuickWorkflowTest()
                    mutex,waiting=q.hold_dispatcher(h)
                    self.press(h,c,'quick.key.confirm')
                    self.assertEqual(len(waiting),1)
                    tap(h,n.wire_id)
                    tap(h,'quick.key.confirm')
                    if change=='queue':
                        live['enabled']='unavailable'
                    q.release_dispatcher(h,mutex,waiting)
                self.assertEqual(h.gcode.commands,['USER_MENU Z=0.25'] if change=='ok-queue' else [])

    def test_live_limits_only_read_on_open_ok_and_dispatch(self):
        for change in ('valid', 'before-open', 'before-ok', 'while-queued', 'missing-in-queue'):
            with self.subTest(change=change):
                h, c = screen(favorites="LIGHT", extra='''number "SET AMOUNT"
min: { printer["gcode_macro FILTER"].low }
max: { printer["gcode_macro FILTER"].high }
initial: { printer["gcode_macro FILTER"].amount }
keep_open: yes
gcode: USER_MENU AMOUNT={value}
end''')
                provider = h.hardware['gcode_macro FILTER']
                live = provider.status
                live.update(low=0, high=50, amount=40)
                reads = []
                original = provider.get_status
                def observed(now):
                    reads.append(now)
                    return original(now)
                provider.get_status = observed
                self.press(h, c, 'nav.quick')
                for t in range(10):
                    h._update_cycle(h.reactor.now+t)
                self.assertEqual(len(reads), 0)
                if change == 'before-open':
                    del live['high']
                self.press(h, c, action(Key.NUMBER, (1,)))
                self.assertEqual(len(reads), 1)  # two bounds and initial, one status read
                if change == 'before-open':
                    self.assertEqual(h._current_dialog(), ScreenDialog.QUICK_ACTIONS)
                    self.assertEqual(h.toast_message, 'LIMITS UNAVAILABLE')
                    self.assertFalse(h.gcode.commands)
                    continue
                self.assertTrue(c.latest.has_text('WHOLE NUMBER   MIN 0   MAX 50'))
                for t in range(10):
                    h._update_cycle(h.reactor.now+t)
                self.assertEqual(len(reads), 1)
                if change == 'before-ok':
                    live['high'] = 35
                queue = support.QuickWorkflowTest()
                mutex, waiting = queue.hold_dispatcher(h)
                self.press(h, c, 'quick.key.confirm')
                self.assertEqual(len(reads), 2)
                if change == 'before-ok':
                    self.assertFalse(waiting)
                    self.assertEqual(h.toast_message, 'CHECK CURRENT LIMITS')
                else:
                    self.assertEqual(len(waiting), 1)
                    if change == 'while-queued':
                        live['low'] = 45
                    if change == 'missing-in-queue':
                        del live['high']
                    queue.release_dispatcher(h, mutex, waiting)
                    self.assertEqual(len(reads), 3)
                expected = ['USER_MENU AMOUNT=40'] if change == 'valid' else []
                self.assertEqual(h.gcode.commands, expected)

    def test_withdrawn_nested_number_uses_root_pagination_not_the_child_index(self):
        root_commands = '\n'.join('command "ROOT %02d": USER_MENU' % i for i in range(20))
        for index in (0, 15):
            with self.subTest(index=index):
                entries = ['command "STEP %02d": USER_MENU' % i for i in range(index)]
                entries += ['number "OFFSET"', 'gcode: USER_MENU N={value}', 'end']
                menu = '\n'.join(['menu "TOOLS"', 'menu "FINE"', *entries, 'end', 'end'])
                h, c = screen(favorites='LIGHT', groups=(('feather_quick a', menu, '{ printer.heater_bed.allow }'),
                                                        ('feather_quick b', root_commands, None)))
                h.heater_bed.status['allow'] = True
                self.press(h, c, 'nav.quick')
                self.press(h, c, action(Key.SUBMENU, (1,)))
                self.press(h, c, action(Key.SUBMENU, (1, 0)))
                number = action(Key.NUMBER, (1, 0, index))
                for page in range(1, 5):
                    if number.wire_id in h.renderer.shown_actions():
                        break
                    self.press(h, c, action(Key.PAGE, page))
                self.press(h, c, number)
                self.assertEqual(h._current_dialog(), ScreenDialog.NUMERIC_INPUT)
                h.heater_bed.status['allow'] = False
                h._update_cycle(h.reactor.now + 1)
                self.assertTrue(c.latest.has_text('QUICK ACTIONS'))
                self.assertIn(action(Key.LIGHT).wire_id, h.renderer.shown_actions())
                self.assertIn(action(Key.MACRO, (2,)).wire_id, h.renderer.shown_actions())
                self.assertEqual(h.gcode.commands, [])

    def test_integer_keypad_range_and_missing_initial(self):
        h,c=screen(favorites='LIGHT',extra="""number "SPEED"
min: -5
max: 5
gcode: USER_MENU SPEED={value}
end
number "UNAVAILABLE"
initial: { printer.missing.value }
gcode: USER_MENU BAD={value}
end""")
        click(h,44,138)
        self.press(h,c,action(Key.NUMBER,(2,)))
        self.assertEqual(h._current_dialog(),ScreenDialog.QUICK_ACTIONS)
        self.assertEqual(h.toast_message,'INITIAL VALUE UNAVAILABLE')
        self.press(h,c,action(Key.NUMBER,(1,)))
        self.assertNotIn('quick.key.decimal',h.renderer.shown_actions())
        self.press(h,c,'quick.key.backspace')
        self.assertNotIn('quick.key.confirm',h.renderer.shown_actions())
        self.press(h,c,'quick.key.8')
        tap(h,'quick.key.confirm')
        self.assertFalse(h.gcode.commands)
        for t in ('backspace','5','sign','confirm'):
            self.press(h,c,'quick.key.'+t)
        self.assertEqual(h.gcode.commands,['USER_MENU SPEED=-5'])
        self.assertIsNone(h._current_dialog())

    def test_guard_visible_unknown_stale_tap_and_queued_command_and_toggle(self):
        for k,idx in ((Key.MACRO,1),(Key.TOGGLE,2)):
            with self.subTest(kind=k):
                h,c=screen(favorites='LIGHT',extra=GUARDED)
                cmd=action(k,(idx,)).wire_id
                live=h.hardware['gcode_macro FILTER'].status
                live.update(filter=0)
                click(h,44,138)
                self.assertTrue(c.latest.has_text('HEAT NOZZLE FIRST'))
                self.assertNotIn(cmd,h.renderer.shown_actions())
                for invalid in (False,None,'true',2):
                    live['enabled']=invalid
                    h._update_cycle(h.reactor.now)
                    self.assertNotIn(cmd,h.renderer.shown_actions())
                live['enabled']=True
                h._update_cycle(h.reactor.now)
                live['enabled']=False
                tap(h,cmd)
                self.assertFalse(h.gcode.commands)
                live['enabled']=True
                h._update_cycle(h.reactor.now)
                q=support.QuickWorkflowTest()
                mutex,waiting=q.hold_dispatcher(h)
                self.press(h,c,cmd)
                self.assertEqual(len(waiting),1)
                live['enabled']=False
                q.release_dispatcher(h,mutex,waiting)
                self.assertFalse(h.gcode.commands)

    def test_reject_bad_config_at_load(self):
        for fields in ('type: bool','min: -1.5','min: nan','max: inf','min: 5\nmax: 4',
                       'type: int\ndecimals: 2','type: float\ndecimals: -1','type: float\ndecimals: 9',
                       'type: float\ndecimals: 2\nmin: 0.001','initial: abc',
                       'min: 10\ninitial: 3','initial: { printer[ }','enabled_if: { invalid[ }',
                       'disabled_hint: NEED TEMP'):
            with self.subTest(fields=fields),self.assertRaises(ValueError):
                parse_actions('LIGHT','number "TEST"\n'+fields+'\ngcode: USER_MENU V={value}\nend')

    def test_numeric_value_reaches_traditional_and_named_klipper_handlers_without_exponents(self):
        from unittest.mock import Mock
        from tests.test_gcode_patch import GCODE
        for command, name, key, initial in (
                ('G4 P{value}', 'G4', 'P', '0.00000001'),
                ('G4 P{value * 10}', 'G4', 'P', '-0.00000001'),
                ('USER_MENU AMOUNT={value}', 'USER_MENU', 'AMOUNT', '-.12345678'),
                ('USER_MENU AMOUNT={value * 1000000000}', 'USER_MENU', 'AMOUNT', '9999999999')):
            with self.subTest(command=command, initial=initial):
                fields = 'min: -.12345678\n' if initial.startswith('-') else ''
                h,c = screen(favorites='LIGHT',extra='number "SET"\ntype: float\ndecimals: 8\n'+fields+
                             'initial: '+initial+'\ngcode: '+command+'\nend')
                parsed = []
                parser = GCODE.GCodeDispatch(Mock())
                parser.register_command(name, lambda gc: parsed.append(gc.get_command_parameters()), when_not_ready=True)
                def receive(line):
                    parser._process_commands([line], need_ack=False)
                h.macros[name] = object()
                h.gcode.run_script = receive
                click(h,44,138)
                self.press(h,c,action(Key.NUMBER,(1,)))
                if initial == '-.12345678':
                    for _ in initial:
                        self.press(h,c,'quick.key.backspace')
                    for token in ('sign','decimal',*'12345678'):
                        self.press(h,c,'quick.key.'+token)
                    self.assertIn('-0.12345678', [text.value.strip() for text in c.latest.texts])
                self.press(h,c,'quick.key.confirm')
                self.assertEqual(len(parsed),1)
                self.assertNotIn('E',parsed[0])
                self.assertNotIn('e',parsed[0][key].lower())
                factor = 1000000000 if '1000000000' in command else 10 if '*' in command else 1
                self.assertEqual(float(parsed[0][key]),float(initial)*factor)

    def test_pause_resume_preserve_quick_number_draft_and_guard(self):
        for before, after in (("printing", "paused"), ("paused", "printing")):
            for allowed in (False, True):
                with self.subTest(before=before, allowed=allowed):
                    h, c = screen(state=before, favorites="LIGHT", extra='''number "FLOW"
during_print: yes
enabled_if: { printer["gcode_macro FILTER"].enabled }
initial: 2
gcode: USER_MENU FLOW={value}
end''')
                    guard = h.hardware["gcode_macro FILTER"].status
                    guard["enabled"] = True
                    pages = {"printing": ScreenPage.PRINTING, "paused": ScreenPage.PAUSED}
                    show_print(h, pages[before])
                    self.press(h, c, "nav.quick")
                    self.press(h, c, action(Key.NUMBER, (1,)))
                    self.press(h, c, "quick.key.7")
                    guard["enabled"] = allowed
                    h.print_stats.status["state"] = after
                    h._update_cycle(h.reactor.now + 1)
                    self.assertEqual(h.page, pages[after])
                    if allowed:
                        self.assertTrue(c.latest.has_text("27"))
                        self.press(h, c, "quick.key.confirm")
                        self.assertEqual(h.gcode.commands, ["USER_MENU FLOW=27"])
                    else:
                        # The transition yields before the next refresh. Even an OK
                        # arriving in that interval must recheck the revoked guard.
                        tap(h, "quick.key.confirm")
                        self.assertFalse(h.gcode.commands)
                        self.assertNotEqual(h._current_dialog(), ScreenDialog.NUMERIC_INPUT)

    def test_prior_queue_rejection_does_not_intercept_a_different_keypad(self):
        h, c = screen(favorites="LIGHT", extra='''command "GUARDED"
enabled_if: { printer["gcode_macro FILTER"].enabled }
keep_open: yes
gcode: PARK_HEAD
end
number "FLOW"
initial: 2
gcode: USER_MENU FLOW={value}
end''')
        guard = h.hardware["gcode_macro FILTER"].status
        guard["enabled"] = True
        self.press(h, c, "nav.quick")
        dispatcher = support.QuickWorkflowTest()
        mutex, waiting = dispatcher.hold_dispatcher(h)
        self.press(h, c, action(Key.MACRO, (1,)))
        self.press(h, c, action(Key.NUMBER, (2,)))
        self.press(h, c, "quick.key.7")
        guard["enabled"] = False
        dispatcher.release_dispatcher(h, mutex, waiting)
        self.press(h, c, "quick.key.confirm")
        self.assertEqual(h.gcode.commands, ["USER_MENU FLOW=27"])

    def test_scoped_editor_does_not_inherit_eligibility_after_job_cancellation(self):
        h, c = screen(state='printing', favorites='LIGHT', extra='''number "JOB FLOW"
during_print: yes
min: 0
max: 100
initial: 50
gcode: USER_MENU FLOW={value}
end''')
        q = quick_hitbox(h)
        click(h, q.x + 4, q.y + 4)
        number = action(Key.NUMBER, (1,))
        self.press(h, c, number)
        h.print_stats.status.update(state='cancelled')
        h.virtual_sdcard.active = False
        h.print_state = support.FEATHER.PrintState.IDLE
        self.press(h, c, 'quick.key.confirm')
        self.assertFalse(h.gcode.commands)
        self.assertNotIn(number.wire_id, h.renderer.shown_actions())

    def test_small_template_initial_typed_as_decimal_but_unseen_edits_never_poll_initial(self):
        h, c = screen(favorites='LIGHT', extra='''number "OFFSET"
type: float
decimals: 8
initial: { printer["gcode_macro FILTER"].z }
gcode: USER_MENU Z={value}
end''')
        source = h.hardware['gcode_macro FILTER']
        reads = []
        original = source.get_status
        def observed(now):
            reads.append(now)
            return original(now)
        source.get_status = observed
        source.status['z'] = 1e-8
        click(h, 44, 138)
        h._update_cycle(h.reactor.now)
        self.assertFalse(reads)
        self.press(h, c, action(Key.NUMBER, (1,)))
        self.assertTrue(c.latest.has_text('0.00000001'))
        self.assertEqual(len(reads), 1)
        source.status['z'] = .8
        h._update_cycle(h.reactor.now)
        h._update_cycle(h.reactor.now + 1)
        self.assertEqual(len(reads), 1)
        self.press(h, c, 'quick.key.confirm')
        self.assertEqual(h.gcode.commands, ['USER_MENU Z=0.00000001'])

    def test_comma_initial_is_normalized_before_keypad_enforces_precision(self):
        for initial in ('0,25', '{ printer["gcode_macro FILTER"].z }'):
            with self.subTest(initial=initial):
                h, c = screen(favorites='LIGHT', extra='number "SET"\ntype: float\ndecimals: 2\n'
                              'initial: '+initial+'\ngcode: USER_MENU Z={value}\nend')
                h.hardware['gcode_macro FILTER'].status['z'] = '0,25'
                click(h, 44, 138)
                self.press(h, c, action(Key.NUMBER, (1,)))
                self.assertTrue(c.latest.has_text('0.25'))
                self.press(h, c, 'quick.key.decimal')
                self.press(h, c, 'quick.key.8')
                self.press(h, c, 'quick.key.confirm')
                self.assertEqual(h.gcode.commands, ['USER_MENU Z=0.25'])
