# Typer Command Documentation

`typer` is an advanced utility for drawing on the Flashforge AD5M screen. It can render text and simple shapes, process batches of commands, and register touch regions for a custom screen. Feather starts and manages Typer itself, so normal printing and Feather use do not require this page.

> [!WARNING]
> Do not start another Typer process or write to Feather's display pipe while Feather is enabled. Concurrent drawing can corrupt the screen. For a custom display, switch to Headless mode and test it before starting a print.

## Overview

Typer draws to the printer screen at a fixed resolution of **800×480**. It is installed at `/root/printer_data/bin/typer`. To add it to `PATH`, run:

```sh
source /opt/config/mod/.shell/common.sh
```

All coordinates and sizes are pixels. Colours are hexadecimal values; for example, `ff0000` is red and `00ff00` is green. With alpha blending enabled, eight-digit ARGB colours can also be used (e.g. `80000000` for semi-transparent black).

Use `typer --help` and `typer <command> --help` on the printer for the exact command-line help installed with that version.

## Global Options

| Option | Description | Default |
| --- | --- | --- |
| `--debug` | Print diagnostic output. | Off |
| `--double-buffered`, `-db` | Draw in a back buffer; use `flush` to show the result. | Off |
| `--list-fonts` | List available fonts and exit. | Off |
| `--font-manifest` | Print the JSON font-metrics manifest and exit. | Off |
| `--touch-device <path>` | Read normalized touch input from a Linux input device. | Disabled |
| `--event-pipe <path>` | Write touch events and requested render receipts to a named pipe. | Disabled |
| `--blending` | Enable alpha blending for drawing operations. | — |
| `--deferred-page-publish auto` | Use VSync-driven frame publication when supported, with synchronous fallback. | — |
| `--present-guard-us <us>` | Presentation timing margin in microseconds. | — |
| `--raster-acceleration <scalar\|neon>` | Select the raster acceleration backend. | `scalar` |
| `--ram-composition` | Compose in RAM rather than directly in framebuffer memory. | Off |

Feather enables blending and automatic deferred publication with a 3000 µs guard. RAM composition is optional and requires approximately 1.5 MiB of additional RAM; NEON requires hardware support. See [Feather runtime](../openwiki/workflows/feather-runtime.md#klippy-and-typer-lifecycle) for implementation details.

## Commands

### `text` - Print text at a specified position

Draws text with a chosen font, colour, alignment, scale, and optional wrapping.

| Parameter | Description | Default |
| --- | --- | --- |
| `--pos`, `-p <x> <y>` | Position. Required for a standalone command; a later text command in the same batch may reuse the previous position. | — |
| `--text`, `-t <text>` | Text to draw. | Empty |
| `--color`, `-c <hex>` | Text colour. | White |
| `--bg-color`, `-b <hex>` | Text background colour. | Transparent |
| `--font`, `-f <name>` | Font name. | `Roboto 12pt` |
| `--scale`, `-s <n>` | Integer font scale. | `1` |
| `--h-align`, `-ha <left\|center\|right>` | Horizontal alignment. | `left` |
| `--v-align`, `-va <bottom\|baseline\|middle\|top>` | Vertical alignment. | `baseline` |
| `--max-width <px>` | Maximum rendered width. | Unlimited |
| `--max-height <px>` | Maximum rendered height. | Unlimited |
| `--wrap` | Wrap text within the maximum width and height. | Off |
| `--truncate` | Add an ellipsis when text exceeds the allowed width or height. | Off |

```sh
typer text --pos 400 240 --color ff0000 \
  --font "Roboto Bold 16pt" --text "Hello, World!" \
  --h-align center --v-align middle
```

This draws red text centred at `(400, 240)`.

To constrain a long label:

```sh
typer text --pos 20 20 --text "A long status message" \
  --max-width 300 --max-height 48 --wrap --truncate
```

### `fill` - Fill a region with color

| Parameter | Description | Default |
| --- | --- | --- |
| `--pos`, `-p <x> <y>` | Top-left position. | Required |
| `--size`, `-s <width> <height>` | Rectangle size. | Required |
| `--color`, `-c <hex>` | Fill colour. | Black |

```sh
typer fill --pos 100 100 --size 200 150 --color 00ff00
```

### `stroke` - Draw a rectangle outline

| Parameter | Description | Default |
| --- | --- | --- |
| `--pos`, `-p <x> <y>` | Top-left position. | Required |
| `--size`, `-s <width> <height>` | Rectangle size. | Required |
| `--color`, `-c <hex>` | Outline colour. | White |
| `--line-width`, `-lw <px>` | Outline width. | `1` |
| `--stroke-direction`, `-sd <outer\|middle\|inner>` | Where the outline is drawn relative to the rectangle edge. | `middle` |

```sh
typer stroke --pos 50 50 --size 300 200 --color 0000ff \
  --line-width 3 --stroke-direction outer
```

### `line` - Draw a line

| Parameter | Description | Default |
| --- | --- | --- |
| `--start`, `-s <x> <y>` | Start point. | Required |
| `--end`, `-e <x> <y>` | End point. | Required |
| `--color`, `-c <hex>` | Line colour. | White |
| `--line-width`, `-lw <px>` | Line width. | `1` |

```sh
typer line --start 100 100 --end 300 300 --color ffff00 --line-width 2
```

### `clear` - Clear the screen

```sh
typer clear --color 333333
```

The optional `--color`, `-c <hex>` argument defaults to black.

### `flush` - Flush pending changes

When using `--double-buffered`, include `flush` after the drawing commands in the same process, either in a command-line batch or a FIFO batch. With deferred publication enabled, presentation may be scheduled for VSync. A separate Typer invocation cannot flush another process's buffer.

## Batches and named pipes

### `batch` - Process multiple commands

`batch` processes multiple commands together. This is useful when a complete screen should appear at once.

```sh
typer --double-buffered batch \
  --batch clear --color 202020 \
  --batch text --pos 400 240 --text "Ready" \
          --font "JetBrainsMono 16pt" --h-align center \
  --batch flush
```

For a custom display process, Typer can read batches from a named pipe:

```sh
typer --double-buffered batch --pipe /tmp/typer_pipe
```

From another terminal, write a complete batch to the FIFO:

```sh
cat > /tmp/typer_pipe <<'EOF'
--batch clear -c 202020
--batch text -p 400 200 -t "Hello, World!" -ha center
--batch flush
--end
EOF
```

Each FIFO batch must end with `--end` on its own line. This terminates the batch, not the Typer process, which remains running and accepts subsequent batches. Stop the resident process with `Ctrl+C` in its terminal when finished.

Commands use Typer's argument protocol, not shell syntax. Quote text containing spaces. Use only one writer for a draw FIFO and handle partial writes if writing from an application. A complete batch does not imply a single atomic Linux FIFO write.

## Touch controls

Touch input is optional. Start a custom pipe-mode session with a normalized input device and an event pipe (instead of the non-interactive session above):

```sh
typer --double-buffered \
  --touch-device /dev/input/fgx_touch \
  --event-pipe /tmp/typer-events \
  batch --pipe /tmp/typer_pipe
```

`/dev/input/fgx_touch` is the primary calibrated touch device; `/dev/input/guppy` is retained as a compatibility alias. The normalized input device must be provided by the touch support service. Read events from `/tmp/typer-events` in another terminal or in your application, for example:

```sh
cat /tmp/typer-events
```

Register touch regions in the existing session, not in a separate Typer process:

```sh
cat > /tmp/typer_pipe <<'EOF'
--batch clear-hitboxes
--batch hitbox --pos 40 380 --size 220 60 --id start_print
--batch hitbox --pos 300 300 --size 160 160 --id move_xy --continuous
--batch flush
--end
EOF
```

`hitbox` registers a rectangular region without drawing it. Use `--continuous` for a held control such as a joystick. Clear old regions with `clear-hitboxes` when changing pages.

### Touch events

| Event | Meaning |
| --- | --- |
| `button start_print down` | Button pressed. |
| `button start_print up` | Button released or canceled. |
| `tap start_print` | Valid tap. |
| `touch move_xy begin 380 380` | Continuous touch started. |
| `touch move_xy move 410 380` | Position update or heartbeat. |
| `touch move_xy end 410 380` | Continuous touch ended. |
| `touch-device unavailable` | Touch device missing or disconnected. |
| `touch-device connected` | Touch device opened. |

For a regular hitbox, a valid release emits a tap; cancellation does not. Continuous hitboxes emit a stationary `move` heartbeat every 100 ms and end the touch if the device disconnects. Typer retries the device path without closing the event FIFO. The application must validate incoming actions and own all printer motion and safety logic.

### `button` — draw a button and optionally make it touchable

`button` combines a filled rectangle, border, centred text, and an optional touch region.

| Parameter | Description | Default |
| --- | --- | --- |
| `--pos`, `-p <x> <y>` | Top-left position. | Required |
| `--size`, `-s <width> <height>` | Button size. | Required |
| `--background <hex>` | Button background. | Black |
| `--border <hex>` | Border colour. | White |
| `--text-color <hex>` | Label colour. | White |
| `--line-width`, `-lw <px>` | Border width. | `2` |
| `--font`, `-f <name>` | Label font. | `Roboto 12pt` |
| `--text`, `-t <text>` | Label text. | Empty |
| `--max-width <px>` | Maximum label width. | Unlimited |
| `--truncate` | Truncate an oversized label. | Off |
| `--id <name>` | Optional tap action ID. | None |
| `--continuous` | Emit held-touch events instead of a tap. Requires `--id`. | Off |

```sh
cat > /tmp/typer_pipe <<'EOF'
--batch clear-hitboxes
--batch button -p 40 380 -s 220 60 --background 1769aa --border ffffff -t "START" --id start_print
--batch flush
--end
EOF
```

## Render Receipts

In pipe mode with an event pipe, a flush can request a receipt using a unique token:

```text
--batch flush --receipt frame-42
--end
```

Typer reports the result through the event pipe, for example:

```text
render frame-42 ok 1200 900 100
```

The fields are the token, result, total processing time, CPU time, and flush time (in microseconds). Tokens use 1–64 ASCII characters from letters, digits, `_`, `.`, `:`, and `-`.

Receipts allow applications to track render completion without fixed delays. A completed render is not necessarily proof that the pixels have already been physically displayed.

## Binary Image Commands

Typer supports binary image commands, including FXI1 images used by Feather for model previews and UI graphics. A binary command in the draw FIFO is framed as follows:

```text
--binary <payload_size> <command>
```

The newline after the header is followed immediately by exactly `payload_size` raw bytes (the size is in bytes), not a quoted string or hexadecimal text. The next protocol record follows the payload. Finish the batch with `--batch flush` and `--end` as usual.

This is an advanced application interface; see [FIFO protocol and concurrency](../openwiki/workflows/feather-runtime.md#fifo-protocol-and-concurrency) and the [Feather renderer](../.py/klipper/plugins/ui/renderer.py) for the integration. Use the installed Typer's command help for image-specific arguments.

## Fonts

Run the following command to list the fonts included with the installed Typer:

```sh
typer --list-fonts
```

Fonts include Roboto and JetBrains Mono variants at several sizes. Use the exact name returned by `--list-fonts` with `--font`.

`--font-manifest` is intended for tools that need font measurements in JSON; ordinary custom screens normally only need `--list-fonts`.

## Notes

- Use double buffering and a final `flush` for a complete custom page.
- Clear old hitboxes before changing pages so old actions cannot remain active.
- A hitbox ID is a short ASCII action name; Typer reports it but never executes printer commands itself.
- Keep drawing and touch-region changes in the same batch so the visible page and its controls stay consistent.
- Typer needs access to `/dev/fb0`. Test a custom screen while the printer is idle and before relying on it for a print.

## Copyright

Copyright (C) 2025-2026, Alexander K <https://github.com/drA1ex>. `typer` is distributed under the [Forge-X Binary Components License](../LICENSE-BINARIES.md).
