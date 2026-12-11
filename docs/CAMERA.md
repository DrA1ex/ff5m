# Camera

Forge-X includes its own camera service, **forge-x-streamer**, designed specifically for the printer's limited 128 MiB of RAM.

- **Low memory usage** — limits buffers and concurrent viewers.
- **Capture on demand** — pauses capture when idle.
- **Hardware acceleration** — uses hardware JPEG encoding for raw video and screen mirroring. Native MJPEG streams are passed through without re-encoding.
- **Automatic recovery** — reconnects automatically if the camera disconnects or stalls.
- **Live image settings** — adjust image quality directly from your browser.

## Quick start

Forge-X automatically enables a connected camera at boot when using Feather, Guppy, or Headless, unless you have explicitly changed the camera setting.

<a id="forge-x-camera-or-stock-camera"></a>

> [!NOTE]
> The stock camera is a legacy option available only with the Stock screen and is not recommended due to its higher memory usage. If you still use the Stock screen, disable its camera photo and video options before enabling the Forge-X camera.

To enable the camera manually:

- **Feather:** CONTROL → SETTINGS → MOD PARAMETERS → CAMERA & TIMELAPSE → Camera.
- **Console:**

  ```gcode
  SET_MOD PARAM=camera VALUE=1
  ```

Reload Fluidd or Mainsail. The camera appears as **4gx_camera**.

Useful addresses:

- Stream: `http://<printer_ip>:8080/?action=stream`
- Snapshot: `http://<printer_ip>:8080/?action=snapshot`
- Image settings: `http://<printer_ip>:8080/control.htm`

> [!WARNING]
> The camera endpoints and image settings page have no password. Use them only on a trusted network.

Forge-X automatically manages two camera entries in Fluidd and Mainsail: **4gx_camera** and **4gx_screen**. Their visibility follows the corresponding mod settings and overrides manual enable/disable changes on the next settings change or reboot. Rotation, flip, frame rate, and other webcam preferences are preserved. Deleted entries are not recreated.

When upgrading from an older Forge-X version, existing `[webcam cam]` settings in `user.moonraker.conf` are automatically migrated to **4gx_camera**, and the original section is commented out. Both camera entries may appear until the next reboot.

## Camera settings

Camera settings are stored in `camera.conf`, available under **Configuration → mod_data → camera.conf** in Fluidd or Mainsail.

Default capture settings:

```cfg
WIDTH=640
HEIGHT=480
FPS=15
BUFFERS=1
VIDEO=auto
REDUCE_MEMORY=0
```

- `WIDTH`, `HEIGHT`, `FPS` — resolution and frame rate.
- `BUFFERS` — number of capture buffers. Increasing this may improve capture stability but uses more memory.
- `VIDEO` — automatic camera detection (`auto`) or a specific device, such as `video0`.
- `REDUCE_MEMORY` — limits oversized camera buffers. Some cameras allocate memory for a Full HD stream even at lower resolutions. Disable this option if you experience compatibility issues.

Higher resolutions, frame rates, and buffer counts may increase memory usage. Use the `MEM` macro to check resource usage during a typical print.

After changing capture settings, run `CAMERA_RESTART`.

### Image settings page

Open `http://<printer_ip>:8080/control.htm` to view the stream and adjust brightness, contrast, exposure, white balance, and other supported camera controls.

- Changes are applied immediately.
- Press **Save** to keep the settings after a restart.
- Hold **Shift** while using the arrow keys to change numeric values by ten steps.

Alternatively, set `POST_PROCESSING=1` and edit the corresponding `E_*` parameters in `camera.conf`.

Run `CAMERA_RELOAD` to apply manually edited image settings without restarting the stream. Unsaved changes are lost on reload or restart.

## If the camera does not work

- **Frozen or incorrect image:** run `CAMERA_RESTART`.
- **NO SIGNAL:** check the camera connection and reconnect it. The stream recovers automatically once the camera responds.
- **Format errors (`VIDIOC_G_FMT`):** set `REDUCE_MEMORY=0` and run `CAMERA_RESTART`.
- **Image settings lost after restart:** press **Save** on the image settings page or check `POST_PROCESSING` and the `E_*` parameters.

If reconnecting the camera does not help, power off the printer completely, disconnect it from the outlet for a few seconds, and power it back on.

Camera and screen streaming logs are available in `/data/logFiles/streamer.log`.

See also [Camera troubleshooting in the FAQ](FAQ.md#how-do-i-adjust-the-camera-settings).

## Timelapse

Forge-X automatically captures photos during printing and renders them into a video. Timelapse is disabled by default and requires the Forge-X camera.

To enable and configure it while the printer is idle:

- **Feather:** CONTROL → SETTINGS → MOD PARAMETERS → CAMERA & TIMELAPSE.
- **Console:** `SET_MOD PARAM=timelapse VALUE=1`.

Available capture settings:

- **Timelapse interval:** layers (default), time, or print progress. The default intervals are one layer, 30 seconds, and 0.5%, respectively. Fractional percentage values are supported in progress mode.
- **Park for photos:** moves the print head aside before each photo. Off by default.
- **Final photo:** parks the print head and captures the finished print. On by default.

The first photo is taken at the end of `START_PRINT`, regardless of the interval mode.

Layer-based capture requires [slicer layer tracking](SLICING.md#layer-tracking). Time and progress modes do not require additional slicer configuration.

Do not add `TIMELAPSE_TAKE_FRAME` to your slicer profile. Photos are taken automatically.

Finished videos are available in Mainsail's **Timelapse** view.

On Feather, Guppy, and Headless, if the previous video is still being rendered when a new print starts, you can wait, cancel the new print, or cancel the timelapse and continue printing.

To stop capturing further timelapse photos during a print, run `TIMELAPSE_PRINT ENABLE=0`. The command takes effect after the current G-code operation completes and does not remove previously captured photos.

To skip all photos, including the first one, disable timelapse in the mod settings before starting the print.

See [Timelapse macros](MACROS.md#timelapse) for additional manual controls.

## Viewing the printer screen

The printer screen appears as **4gx_screen** in Fluidd and Mainsail. You can also operate the printer from your browser using a mouse or touchscreen.

Screen mirroring uses the printer's hardware JPEG encoder and has minimal impact on system resources. There is generally no need to disable it to improve printing performance. If necessary, you can reduce the frame rate or JPEG quality instead.

- Interactive screen: `http://<printer_ip>/screen/`
- Snapshot: `http://<printer_ip>/screen/?action=snapshot`

> [!WARNING]
> The interactive screen page has no password. Anyone with access can operate the printer. Use it only on a trusted network or disable screen mirroring.

In Feather, open **CONTROL → SETTINGS → MOD PARAMETERS → SCREEN MIRRORING & TOUCH**.

Screen mirroring modes (`screen_stream`):

- **AUTO** (default) — enabled for Feather, Guppy, and Stock; disabled for Headless.
- **ON** — always enabled, including custom Headless screens.
- **OFF** — disabled.

Leaving mirroring in AUTO is recommended unless you do not need remote screen access or want to disable it for security reasons.

To disable mirroring from the console:

```gcode
SET_MOD PARAM=screen_stream VALUE=OFF
```

You can also adjust:

- **Frame rate (`screen_stream_fps`, default 30)** — target streaming frame rate.
- **JPEG quality (`screen_stream_quality`, default 90)** — controls image quality and frame size.

Changing these settings restarts the screen stream. The actual frame rate depends on screen activity and printer workload.

See [Configuration](CONFIGURATION.md) for additional settings, including `touch_interface`.
