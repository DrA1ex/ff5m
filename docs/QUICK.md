# Feather Quick Actions

Tap **QUICK** next to the temperature cards on Home or the job metrics on Print. You can run frequently used G-code macros, see live readings, and group your own controls without changing the shipped touchscreen files.

The standard menu contains **LIGHT**, **AIR** (AD5M Pro only) and **POWER**. LIGHT and AIR can be used during a print or pause. POWER is available only on Home while safely idle and requires confirmation. In **Settings → Interface options**, the independent **Quick Actions on Home** and **Quick Actions on Print** switches let you reclaim the screen space on either screen.

## Add a button

Open Fluidd or Mainsail, go to **Configuration → mod_data → user.cfg**, add the following and restart Klipper. If you already have a `[feather_screen]` section or `quick_actions_append` option, add to it rather than creating a duplicate in the same file. Indent all lines belonging to the option. The block declarations end with `end`; single-line commands and labels do not.

```ini
[feather_screen]
quick_actions_append:
  command "POSITION": GET_POSITION
  command "STATUS"
    keep_open: yes
    gcode: STATUS
  end
```

By default a command closes the menu. Use `keep_open: yes` if you want to press more controls or watch changing values. To use your own macro, define it in `user.cfg` as described in [Extending Forge-X](EXTENDING.md#add-or-override-settings-and-macros-usercfg), then put its name after the colon or in `gcode:`. Missing G-code commands appear disabled.

## Display live readings and group actions

```ini
[feather_screen]
quick_actions_append:
  menu "BED { printer.heater_bed.temperature | int } C"
    label "CURRENT": { '%.1f' | format(printer.heater_bed.temperature) } C
    label "TARGET": { printer.heater_bed.target | int } C
    separator
    command "POSITION": GET_POSITION
  end
```

Now the root menu shows the live bed temperature. Open it for current and target readings. A label has no touch action. **BACK** returns to the parent menu. Names and label values refresh once per second while visible; `?` replaces expressions if their data is unavailable or invalid. Keep rendered names and complete label lines within 24 printable characters.

For live data use Klipper's `printer` status fields in braces. Put single quotes around object names inside a quoted caption (for example `printer['gcode_macro MY_MACRO'].count`). Expressions may use filters such as `int`, `round` and `format`. They cannot call methods or run G-code. For more complex behavior, put the logic in a normal Klipper macro.

## Choose an item from a live list

A `picker` displays one button per item provided by a Klipper macro or plugin. Tap an item to run its command, or go back without sending anything. This example lets you pick a profile and echoes its ID in the console; it makes no printer changes.

```ini
[gcode_macro PICK_PROFILE]
variable_profiles: [{'id': 'draft', 'name': 'Draft', 'detail': 'Fast preview', 'icon': '#55A070'}, {'id': 'fine', 'name': 'Fine', 'detail': 'Fine detail'}]
gcode:
  {action_respond_info("Picked profile: " ~ params.ID)}

[feather_screen]
quick_actions_append:
  picker "PROFILES"
    items: { printer['gcode_macro PICK_PROFILE'].profiles }
    key: id
    title: { item.name }
    subtitle: { item.detail }
    icon: { item.icon }
    gcode: PICK_PROFILE ID={item.id}
  end
```

The list refreshes while open. Use a unique, stable key, not the item's position. Only that key is passed from the row to the command. `subtitle` and `icon` are optional. Supply a color such as `#55A070` or a small FXI1 image in a JSON object with an `fxi1_b64` field. Missing or unreadable icons leave the button fully usable, with no placeholder. To ask for confirmation, make the command open an existing [Feather dialog](EXTENDING.md#your-own-dialogs-on-the-feather-screen).

## Toggle between two commands

A toggle reads the real state and chooses the appropriate direction. For example, with a custom case filter configured as `output_pin case_filter`, and macros named `FILTER_ON` / `FILTER_OFF`:

```ini
[feather_screen]
quick_actions_append:
  toggle "CASE FILTER"
    state: { printer["output_pin case_filter"].value > 0 }
    on: FILTER_ON
    off: FILTER_OFF
  end
```

This example requires those actual objects and commands; they are not supplied by QUICK. If the state is false, QUICK runs `on`; if true, it runs `off`. A missing or unreadable state disables the button rather than assuming it is off. Toggles keep the menu open by default; `keep_open: no` overrides that.

## Ask for a numeric value

```ini
[gcode_macro QUICK_NOTE]
variable_amount: 10
variable_limit: 100
gcode:
  SET_GCODE_VARIABLE MACRO=QUICK_NOTE VARIABLE=amount VALUE={params.AMOUNT|int}

[feather_screen]
quick_actions_append:
  label "AMOUNT": { printer["gcode_macro QUICK_NOTE"].amount }
  number "SET AMOUNT"
    min: 0
    max: { printer["gcode_macro QUICK_NOTE"].limit }
    initial: { printer["gcode_macro QUICK_NOTE"].amount }
    keep_open: yes
    gcode: QUICK_NOTE AMOUNT={value}
  end
```

This harmless example stores a number in a macro variable. A `number` button opens Feather's keypad. The default type is `int`; use `type: float` and, optionally, `decimals: 2` for decimal input. Both bounds are optional. Use a fixed number such as `max: 100`, or read a numeric limit as above. The keypad shows the bounds at opening and accepts up to 14 characters including sign and decimal point. If a limit becomes unreadable or excludes your input before the command runs, nothing is sent; reopen the keypad to see the current range. If `initial` is omitted, the initial value is zero or the nearest bound. An open draft never changes with telemetry. **CANCEL** returns without sending anything; **OK** substitutes the validated input as the numeric `value` in the G-code argument.

## Choose when a button is available

```ini
[feather_screen]
quick_actions_append:
  command "IDLE STATUS"
    during_print: no
    gcode: STATUS
  end
  command "HOT STATUS"
    enabled_if: { printer.extruder.can_extrude }
    disabled_hint: HEAT NOZZLE FIRST
    gcode: STATUS
  end
```

This uses non-moving `STATUS` commands to demonstrate two different conditions:

- `during_print: no` hides the action during a print or pause. `yes` shows it only while printing or paused. `always` (the default) also permits it during preparation. The same scope on a menu applies to all of its children.
- `enabled_if:` on a command, toggle or number keeps it visible but disabled when the condition is false or unknown. Use `disabled_hint:` for a short explanation. State and condition expressions must give a boolean or 0/1.

QUICK only decides whether a UI control may submit a command. It does not replace the safety checks inside your own G-code macros. A queued command checks its availability again before dispatch; its arguments are captured when you tap (or confirm a number), not recalculated at dispatch. If the printer is busy, the action is queued and cannot be submitted twice while pending. Closing the menu does not cancel it. Only use commands intended to run in the permitted printer state.

## Arrange a larger menu

```ini
[feather_screen]
quick_actions_append:
  menu "INFORMATION"
    row
      label "BED": { printer.heater_bed.temperature | int } C
      label "NOZZLE": { printer.extruder.temperature | int } C
    end
    separator
    wrap
      command "POSITION": GET_POSITION
      command "STATUS": STATUS
      command "HELP": HELP
    end
  end
```

- `row ... end`: one to three entries on a fixed row.
- `wrap ... end`: equal-sized cells, automatically wrapped onto more lines; up to four short buttons across the standard 800×480 screen.
- `separator`: a passive divider between items or blocks, never inside a layout block. Adjacent rules collapse; a rule is not drawn at either edge of a page.
- Without layout blocks, the familiar compact root grid and submenu list remain. In an explicit layout, ungrouped entries occupy their own row. Long menus have **PREV** and **NEXT**.

Place layout blocks directly at a menu level, not inside one another. A menu may contain nested menus (up to three submenu levels).

## Replace or reorder the standard shortcuts

Set `quick_actions` to an ordered list of built-ins and simple `LABEL | GCODE` shortcuts. This option uses the legacy syntax; it supports no block declarations. In this example POWER is removed:

```ini
[feather_screen]
quick_actions:
  LIGHT
  AIR
  POSITION | GET_POSITION
```

To remove all default shortcuts and use only your own actions, set `quick_actions_defaults: no` (default: `yes`):

```ini
[feather_screen]
quick_actions_defaults: no
quick_actions_append:
  command "STATUS"
    keep_open: yes
    gcode: STATUS
  end
```

`quick_actions`, `quick_actions_append`, named groups and plugins continue to work as usual.

To leave the standard menu unchanged use `quick_actions_append` instead. Legacy lists allow at most eight total entries and five shortcuts in a legacy submenu. The newer append blocks and named groups paginate automatically; each contribution accepts up to 128 nonblank lines.

## Add a separate menu from a plugin

To install a ready-made plugin, see the [plugin catalog](PLUGINS.md). For example, Chamber Quick is a standalone ZIP with `config.cfg`, `quick.cfg` and `README.md`, with no Python or new macros. If an existing `[heater_generic chamber]` is configured, its current and target temperatures are displayed first, followed by a manual keypad, ±5 °C steps, editable ABS/ASA/PA/PC example presets and an OFF action. With only `[temperature_sensor chamber]`, the menu shows a passive reading; with neither, the contribution is hidden.

The package's `config.cfg` defines only five variables in the existing `[gcode_macro _CLIENT_VARIABLE]` section: `variable_cq_max` (zero by default) and `variable_cq_abs`, `variable_cq_asa`, `variable_cq_pa`, `variable_cq_pc`. Positive heating requests stay disabled until a suitable maximum has been verified and set; OFF remains available. The sidecar defines the entire menu and calls only Klipper's existing `SET_HEATER_TEMPERATURE HEATER=chamber` command. It does not configure hardware or replace Klipper's heater protection. Follow the ZIP's README before enabling heating; its material presets are product-specific examples.

To package your own menu, create a folder in `mod_data/plugins/` with `config.cfg` (which can be empty for a menu-only package) and a separate `quick.cfg` containing named groups. For example:

```ini
[feather_quick example.chamber_sensor]
when: { 'temperature_sensor chamber' in printer }
items:
  label "CHAMBER": { printer['temperature_sensor chamber'].temperature | round(1) } C
```

Only selected user packages are read. The `quick.cfg` file is a regular UTF-8 INI file without BOM; do not include it manually or put macros in it. The optional `when` expression hides the entire group unless true. Give groups unique IDs; they are appended in ID order after the built-in and user entries. You can also define named groups in `user.cfg` on versions supporting them. Restart the printer after installing a package.

Older Forge-X versions without this Quick group support ignore the sidecar; no `[feather_screen]` section is needed in the package. Invalid optional groups and `quick_actions` lists are logged and ignored. If something is missing, check the Klipper log for lines beginning with `QUICK:`.

For plugin installation and recovery see [Extending Forge-X](EXTENDING.md#your-own-klipper-packages). For exact implementation and syntax contracts see [Feather Quick Actions (OpenWiki)](../openwiki/workflows/feather-quick.md).
