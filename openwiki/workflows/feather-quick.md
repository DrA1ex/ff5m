# Feather Quick Actions: implementation and extension contract

For normal use, see [Quick Actions](../../docs/QUICK.md) and [Plugins](../../docs/PLUGINS.md). This guide documents the implementation on the `feature/quick` line (repository version 1.4.2). Do not assume that every release with that version string already contains these features. Detect support by the actual checkout/firmware, not by guessing a minimum version. Chamber Quick is distributed only as a separate ZIP attachment through the [plugin catalog](../../docs/PLUGINS.md); it is not part of the stock hardware configuration.

## Ownership and entry points

| Component | Responsibility |
| --- | --- |
| [config/feather.cfg](../../config/feather.cfg), [mod_params.json](../../mod_params.json) | Built-in defaults and independent Home/Print launch flags (`feather_quick_on_home`, `feather_quick_on_print`). Both default on. |
| [feather_screen.py](../../.py/klipper/plugins/feather_screen.py), [controller.py](../../.py/klipper/plugins/feather/quick/controller.py) | Reactor-thread UI/dispatch lifecycle, screen/modal ownership, registered commands, print scopes, pending keys, fresh status. |
| [config.py](../../.py/klipper/plugins/feather/quick/config.py), [templates.py](../../.py/klipper/plugins/feather/quick/templates.py) | Static parsing and immutable entry tree; strictly read-only expression evaluation. |
| [groups.py](../../.py/klipper/plugins/feather/quick/groups.py), [feather_quick.py](../../.py/klipper/plugins/feather_quick.py) | Independent menu contributions, validation/isolation; claim named Klipper sections even when Feather is inactive. |
| [page.py](../../.py/klipper/plugins/feather/quick/page.py), [number.py](../../.py/klipper/plugins/feather/quick/number.py), [hardware.py](../../.py/klipper/plugins/feather/quick/hardware.py) | Stable pagination and hit targets, standard keypad, actual hardware observations (not optimistic state). |

Feather alone owns the display. Use the existing modal stack and screen render tick, not an independent thread, display process, timer per control or direct Typer command. See [Feather runtime](feather-runtime.md) and [Screen modes and Feather](screens-and-feather.md) for action generation and global modal arbitration.

## Grammar and contribution order

The primary `[feather_screen] quick_actions` is always the legacy grammar. Its defaults, in order, are LIGHT, AIR, POWER. Other legacy entries use `LABEL | GCODE`. The legacy append grammar also accepts `LABEL | MENU` with following `> LABEL | MACRO` shortcuts, and `LABEL | TOGGLE | STATUS OBJECT | FIELD | ON MACRO | OFF MACRO`. Built-ins are valid only in the primary list. Legacy root entries including a legacy append are limited to eight; each legacy submenu to five shortcuts. An explicitly configured primary list must be nonempty. The boolean `quick_actions_defaults` (default `yes`) controls only the implicit defaults; `no` allows a menu with no primary actions, without affecting append or named groups. An explicit valid primary list takes precedence.

The first nonblank line of `quick_actions_append` determines whether that entire contribution uses the block grammar or the legacy grammar; do not mix the two. Named groups always use blocks. Indentation defines the containing INI value, not Quick's nesting: each explicit block ends with `end`. Blank lines are ignored. Keywords are case-insensitive.

| Block declaration | Required fields | Optional fields |
| --- | --- | --- |
| `command "CAPTION": GCODE` | One literal command name and optional arguments | None (use the block form for options) |
| `command "CAPTION" … end` | `gcode:` | `during_print:`, `keep_open:`, `enabled_if:`, `disabled_hint:` |
| `toggle "CAPTION" … end` | `state:`, `on:`, `off:` | Same as command |
| `number "CAPTION" … end` | `gcode:` | Same as command, plus `type:`, `min:`, `max:`, `decimals:`, `initial:` |
| `picker "CAPTION" … end` | `items:`, `key:`, `title:`, `gcode:` | Same as command, plus `subtitle:` and `icon:` |
| `label "CAPTION": VALUE` | Value in the header | None |
| `label "CAPTION" … end` | None | `value:`, `during_print:` |
| `menu "CAPTION" … end` | Nonempty children (not just separators) | `during_print:` |
| `row … end` / `wrap … end` | 1–3 / one or more children | None |
| `separator` | None | None |

A label block without a value is a static line. A row or wrap belongs directly to a menu/root; another row, wrap or separator cannot be its immediate child. A child menu may itself contain layout blocks. The entry tree stores layout metadata on actual children rather than creating extra touch paths. Maximum nested menu depth is three. Each contribution accepts at most 128 nonblank lines. Caption sources accept up to 256 printable characters in block syntax; rendered captions (including combined label/value and fallback) accept 1–24 printable characters and are uppercased. Command sources and their rendered commands are limited to 256 characters without control characters; they must begin with a fixed identifier and fit one line. Direct SHUTDOWN and REBOOT are reserved for confirmed POWER. Duplicate fields/invalid fields and duplicate actions in the same list are rejected.

Contribution ordering:
1. Primary legacy list, then user append; if primary parsing fails, use the configured default behavior (built-ins or no primary actions). An invalid defaults flag is logged and falls back to `yes`. If append fails, retain the primary.
2. Named groups from the actual printer configuration, then package sidecars as discovered from the overlay manifest. The first valid group for an ID wins. All surviving named groups are appended in sorted section-ID order, not file or include order. A bad group is logged and skipped independently.
3. Visibility, conditions and hardware checks are applied during render/touch, not by structurally templating the parser.

### Picker data and dispatch

`items` is one read-only typed expression, such as `{ printer['my_plugin'].options }`, not a string or a Jinja loop. Return an ordered JSON array of at most 512 objects from a **cached** Klipper status; do not do I/O in `get_status()`. Empty means **NO ITEMS**; missing, wrong type, oversized or ambiguous identity means **DATA UNAVAILABLE**, not a selectable partial result. `key` names a direct field. Its values must be unique integers within ±(2^53−1) or ASCII strings of 1–64 letters, digits, dot, underscore or hyphen. Numeric and string IDs with the same spelling count as duplicates: G-code sees text.

The picker resolves title, optional subtitle and optional typed icon for the four visible rows only. Captions allow `printer` and `item`; the title/detail limits are 48/56 printable characters. An icon is either `#RRGGBB` or exactly `{"fxi1_b64":"…"}` in the status. The latter is a Base64-encoded small FXI1 v1 icon (uncompressed, 2/4 colors, ≤64×64, ≤1024 decoded bytes, matching palette, dimensions and payload). No names, paths, URLs or alternate image codecs. The decoder cache is bounded. An absent/invalid icon is omitted **only on that row**; numeric/status fields and raw bytes are not converted to paths.

The existing Quick label/value refresh also samples an open picker, at most once per second on periodic ticks. It validates the collection's keys and evaluates only the visible page. An equal visible result (including actions and pagination) does not rebuild or repaint the dialog. Hidden pickers do not poll. Opening, paging, and action-time membership checks do not wait for periodic telemetry.

Row touch payloads identify the configuration path and stable key, not the page index. The G-code template receives `printer` and an `item` exposing **only the validated key**; titles and free-form source text are not command arguments. Capture the command at touch and repeat membership, scope, group, registered-command and guard checks before queued dispatch. Page changes or row reordering cannot retarget the action. Duplicate taps on the same pending key cannot enqueue a second one. No shared selection store or APPLY stage: use an ordinary macro for confirmation if needed. No HTTP, background polling, change to native Filament, or special Spoolman dependency.

### Named group and package contract

```ini
[feather_quick my_plugin.reading]
when: { 'temperature_sensor chamber' in printer }
items:
  label "CHAMBER": { printer['temperature_sensor chamber'].temperature | round(1) } C
```

The ID after `feather_quick ` matches `[A-Za-z0-9_.-]+`; only `items` (nonempty, required) and optional `when` are authorized. Omit `when` for unconditional groups. When false/unavailable, it hides the entire group and invalidates submenu paths and queued actions originating from that group.

Place package macros/settings in the package's usual `config.cfg`, and menu-only declarations in its sibling `quick.cfg`. A package with only a menu still needs an empty regular `config.cfg` so the overlay selects it. See [User Klipper plugins](user-klipper-plugins.md). `groups.py` reads only the generated `/opt/config/mod_data/plugins.cfg` manifest's selected direct `include …/plugins/<package>/config.cfg` entries. Package names must match `[a-zA-Z0-9_-]+`. Do not enumerate plugins independently, recursively follow includes, accept symlinked manifest, plugin root, package, config or sidecar, or require sidecar keys in ordinary Klipper config. Both sibling files must be regular files. `quick.cfg` uses raw UTF-8 INI without BOM, no interpolation or inherited DEFAULT fields, and permits inline semicolon/hash comments. A malformed INI file is skipped as a unit; a readable file with a bad section skips only that section. Non-Quick sections do not contribute. Preserve log diagnostics containing the source and section.

An older firmware without group support ignores an unreferenced sidecar. A directly included named section in `user.cfg` requires the newer `feather_quick.py` extra; do not promise compatibility for a direct named section on versions lacking it. Stock, Guppy and Headless must not acquire Feather-specific config dependencies from a package. Never manually include `quick.cfg` in Klipper's active config. The sidecar mechanism isolates menu syntax but conventional plugin macro errors in `config.cfg` retain normal Klipper behavior.

## Expressions, eligibility, numeric input

Each expression is compiled once with QuickTemplates' immutable sandbox, Klipper-style delimiters and strict undefined. No global functions, attribute/method access, calls to status helpers, Jinja control blocks, exponentiation, or string/list multiplication. Dictionary keys in `printer` may be accessed using brackets or attribute-style dictionary lookup. The only provided live context is Quick’s per-pass, read-only status view (and a typed numeric `value` for number command rendering). Keep command names literal; no multiline rendering or structural templating. Unknown/invalid readings yield fallback captions with `?`. Strict state expressions accept exactly one expression with boolean or numeric 0/1 result, or the supported 0/1/boolean literals; arbitrary nonempty strings are not truthy.

- `during_print: always` is default; `yes` matches observed printing/paused, `no` genuinely idle. During preparation, queued work, unsafe stopping or transition, only always can match. Ancestor scopes and conditions must hold at every path segment. When a submenu loses eligibility, step back to its nearest valid parent.
- `enabled_if` only applies to actionable command/toggle/number blocks. False or unknown leaves them visible and disabled; `disabled_hint` requires `enabled_if` and is a static caption. Keep checks in the G-code macro even when a UI guard exists. A disabled control cannot submit by stale tap or queue.
- Toggles require both registered commands and readable state before submission; their visible ON/OFF/UNKNOWN comes from telemetry, not assumed command success. They default to `keep_open: yes`; command/number defaults to no.
- Numeric spec: integer by default, float with optional `decimals: 0…8`; bounds are optional literals or single read-only `{ expression }` fields (up to 256 source characters; return a numeric int/float, not a string or boolean). They must be ordered, finite and reachable by a 14-character keypad including sign/decimal point. Check literal data against known literal bounds at compile; resolve any dynamic bounds at open, sharing the initial/title/guard status view. Unknown, invalid or incompatible bounds block entry. No extra reads on menu/keypad ticks. At OK and again after waiting for the dispatcher, recheck the *same entered number* against current limits; never clamp it to a new limit. The current keypad subtitle shows its opening range. A dynamic initial (up to 256 source characters) is evaluated when opening the editor and validated against the same spec. If omitted, choose zero or nearest bound. Normalize a locale decimal comma to a point on editor entry. Numeric finalization emits finite non-exponent decimal text (traditional G-code interprets E as an axis) without converting intermediate Jinja arithmetic to strings. Never re-poll the initial value while editing. Cancel sends no command; confirm validates typed draft and rechecks eligibility. When a group/scope/guard disappears while editing, retire the keypad and restore the correct parent. Keep-open success and cancel anchor pagination at the original control.
- Numeric bounds and conditions are UI policy, not hardware enforcement. Use physical-range and state checks in the macro, based on the actual device and current state.

## Dispatch and modal invariants

The controller uses the single G-code dispatcher's existing mutex. It does not own a parallel G-code queue. Read the actual command registration table on touch. If idle, invoke the normal script path. If busy, register a reactor callback waiting on that same FIFO mutex, allowing menu navigation and repaint to continue. Add the immutable action path to `quick_pending` immediately to suppress duplicates. Queued actions disable their control immediately and can show PENDING after 500 ms. A command starting immediately skips the transient busy repaint: if it yields, the normal Quick tick can show PENDING after the same threshold. Its final status is still refreshed immediately. Built-in LIGHT and all AIR modes use their own pending keys.

Snapshot the command and toggle direction at acceptance; evaluate command arguments at tap or numeric confirmation, not later. With the mutex held, recheck current flags, active renderer, printer/workflow/modal state, live registered commands, ancestor scope/when, enabled_if and toggle intent before dispatching. Compare the selected literal source and observed toggle direction, even when both directions call the same macro. Do not retry obsolete intent. Closing the menu does not cancel accepted work; changing page visibility/eligibility or a conflicting modal can prevent execution. Release pending state in finally on success, error or denial. Report completion only after a successful dispatch, not acceptance into the queue. A macro that opens a standard action prompt owns the new modal and completion/queue notices must not obscure it.

POWER is separate: show only from idle Home without a live or pending print, blocking operation, operation contexts or offered resurrection. Recheck at confirmation and final tap. If the mutex is busy, show PLEASE WAIT; never queue shutdown/reboot. AIR is Pro-only using actual model identification and the real fans/servo, not mere presence of dummy objects. Missing hardware/state/commands must never masquerade as success.

## Render and performance invariants

Use the existing periodic one-second screen update. In Quick expressions, `name in printer` checks for a registered status provider without reading it; enumerating names (`printer|list`) likewise reads no telemetry. Actual field reads borrow a provider’s published value once per synchronous evaluation pass. There is no recursive copy or cross-tick identity cache. Periodic refresh, touch and queued dispatch get fresh views; only projected display values, validated IDs and rendered command text survive into the dialog or command queue. Klipper’s ordinary G-code macro snapshots are unchanged.

Provider contract: return cached, ordinary JSON-like telemetry, without I/O, yielding or side effects. Updating it in place **between** reactor passes is fine. If a separate worker produces data concurrently, publish a replacement object and never mutate the published nested containers while Quick is reading them. This is a read-only view, not a transaction across independent providers. Do not poll label providers for closed or off-page controls; evaluate relevant group conditions and current visible state/toggle/caption fields only. Build new dialog content only when the rendered values or eligibility/pagination actually change. A label and separator are passive, never have hit targets. Preserve menu paths as immutable entry indices (not the count of currently visible entries); stale actions cannot bypass a hidden parent. Home and Print switches restore the original screen layout independently when disabled; printing and paused share the same Quick surface. Leaving that surface or a higher-priority error/recovery/prompt retires its dialog.

Layout follows static rows, wraps and original root-grid/submenu-list rules. Rows have fixed cells; wraps reserve width using actual font measurements or worst-case 24-character live caption, plus suffixes/hints and button insets. Keep live caption/state/guard/pending transitions from shifting unrelated hit targets; use reserved detail lines in fixed cells for long content. Split only at visual row boundaries, preserving wrap track width even on a short final page. Suppress duplicate separators and those at page boundaries. BACK or keypad cancellation anchors the parent page to the original child. Existing Home/Print controls and global ABORT remain independent.

## Chamber package and testing

Chamber Quick is a declarative package, distributed only as an attachment ZIP containing `config.cfg`, `quick.cfg` and `README.md`. Its source is not stored separately in this repository. Do not introduce a Python module, extra Klipper commands, new macros or a hardware configuration. The package's `config.cfg` must only contribute five variables to the existing `[gcode_macro _CLIENT_VARIABLE]` section, without overriding its G-code: `variable_cq_max: 0` by default, plus the four editable preset variables `variable_cq_abs`, `variable_cq_asa`, `variable_cq_pa` and `variable_cq_pc`. The complete menu and its conditional expressions live in the Quick sidecar.

Detect the existing `heater_generic chamber` and show live current/target in the menu title, then a SET TEMPERATURE keypad with an effective ceiling and −5/+5 controls, ABS/ASA/PA/PC example presets, and OFF. The alternative `temperature_sensor chamber` group presents only a passive reading if a heater is absent; neither object means no entry. Positive heating requests must be disabled when the approved maximum is zero or a required condition is unavailable; retain the OFF action for the configured heater. All setpoint actions use only the existing Klipper command `SET_HEATER_TEMPERATURE HEATER=chamber`; no new G-code handlers. The sidecar performs input/range checks and uses eligible setpoints determined by the expressions. These are UI constraints, not machine-wide safety enforcement: the built-in Klipper heater controller owns physical limits, fault detection and monitoring of sensor freshness. A cached temperature in the UI is not independent proof of a functioning sensor. The archive README documents compatibility, the hardware approval required before enabling positive heating, and product-specific material examples.

Host checks from the repository root:

```sh
python -m unittest discover -s tests -p test_quick_actions.py -v
python tests/run_host_tests.py --suite core --verbose
python tests/run_host_tests.py --suite feather --verbose
```

The first command tests parser/grammar, expression and numeric contracts, sidecar selection/failure isolation and hardware observations without native rendering. The Feather suite needs the matching native host engine: [test_feather_quick_actions.py](../../tests/test_feather_quick_actions.py) covers live navigation, hardware, guarded/queued actions, stale touches and prompt priority; [test_feather_quick_layout_matrix.py](../../tests/test_feather_quick_layout_matrix.py) covers mixed rows/guards/live labels, pagination and stable geometry; [test_feather_quick_number.py](../../tests/test_feather_quick_number.py) covers keypad precision, cancel, queue and changing eligibility. Validate actual example config/macros rather than just parsing Markdown snippets. Follow [Testing and change guide](../testing-and-change-guide.md) for the private native runtime, visual checks and the opt-in printer UI runner. Its [Quick fixture](../../.py/klipper/plugins/feather_ui_test/quick.py) uses temporary nonphysical commands and cleans up registered commands/layout overrides; do not turn it into a physical heating or movement test. Do not claim real-printer or release validation from host tests alone.
