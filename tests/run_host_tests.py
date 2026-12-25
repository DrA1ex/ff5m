"""Run independent unittest modules in separate, bounded processes."""

import argparse
import concurrent.futures
import os
import pathlib
import re
import subprocess
import sys
import time


ROOT = pathlib.Path(__file__).parents[1]
TESTS = ROOT / "tests"
INIT_MODULES = (
    "test_boot_recovery.py",
    "test_firmware_image_install.py",
    "test_network_scripts.py",
    "test_usb_swap_storage.py",
)

# Only modules that actually require the private native Feather runtime.
FEATHER_MODULES = frozenset((
    "test_calibration_icons.py",
    "test_component_benchmark.py",
    "test_component_model.py",
    "test_dialog_layout.py",
    "test_feather_actions.py",
    "test_feather_quick_actions.py",
    "test_feather_quick_layout_matrix.py",
    "test_feather_quick_number.py",
    "test_feather_quick_picker.py",
    "test_feather_bindings.py",
    "test_feather_composition_visual.py",
    "test_feather_cpu_profile.py",
    "test_feather_exclude_objects.py",
    "test_feather_external_workflows.py",
    "test_feather_extruder_calibration.py",
    "test_feather_file_browser_loop.py",
    "test_feather_layout.py",
    "test_feather_lazy_features.py",
    "test_feather_material_dialogs.py",
    "test_feather_memory_report.py",
    "test_feather_mod_params.py",
    "test_feather_mod_settings_loop.py",
    "test_feather_model_frame_bands.py",
    "test_feather_model_preview.py",
    "test_feather_native_dialog_contract.py",
    "test_feather_numeric_input.py",
    "test_feather_preview_settings.py",
    "test_feather_print_model_preview.py",
    "test_feather_print_preview.py",
    "test_feather_render_receipts.py",
    "test_feather_screen.py",
    "test_feather_screen_controller.py",
    "test_feather_screen_loop.py",
    "test_feather_setup.py",
    "test_feather_shaper.py",
    "test_feather_shaper_console.py",
    "test_feather_status_bar.py",
    "test_feather_theme_rendering.py",
    "test_feather_timelapse_state.py",
    "test_feather_timezone.py",
    "test_feather_ui_test.py",
    "test_feather_update_notification.py",
    "test_feather_workflows.py",
    "test_feather_z_calibration.py",
    "test_file_list.py",
    "test_font_metrics.py",
    "test_parameter_controls.py",
    "test_selection_controls.py",
    "test_shaper_fullscreen.py",
    "test_shaper_pages.py",
    "test_shaper_plot.py",
    "test_ui_framework_contract.py",
))


def select_modules(modules, suite="all", init_only=False):
    modules = tuple(sorted(modules))
    missing = (FEATHER_MODULES | set(INIT_MODULES)) - set(modules)
    if missing:
        raise ValueError("missing test modules: " + ", ".join(sorted(missing)))
    if init_only:
        return INIT_MODULES
    if suite == "core":
        return tuple(name for name in modules if name not in FEATHER_MODULES)
    if suite == "feather":
        return tuple(name for name in modules if name in FEATHER_MODULES)
    if suite == "all":
        return modules
    raise ValueError("unknown suite: " + suite)


def run_module(filename):
    started = time.monotonic()
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests",
         "-p", filename, "-v"],
        cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, check=False,
    )
    return result.returncode, time.monotonic() - started, result.stdout


def run_modules(modules, jobs):
    # Run the short Node subprocess before starting parallel Python workers.
    visual_module = "test_feather_ui_vision.py"
    if visual_module in modules:
        yield visual_module, run_module(visual_module)

    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = {pool.submit(run_module, name): name
                   for name in modules if name != visual_module}
        for future in concurrent.futures.as_completed(futures):
            yield futures[future], future.result()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--jobs", type=int, default=min(4, os.cpu_count() or 1),
        help="maximum number of test processes (default: up to 4)")
    suite_group = parser.add_mutually_exclusive_group()
    suite_group.add_argument(
        "--suite", choices=("all", "core", "feather"), default="all",
        help="select all, runtime-independent, or native Feather tests (default: all)")
    suite_group.add_argument(
        "--init-only", action="store_true", help="run boot and init modules")
    parser.add_argument(
        "--verbose", action="store_true", help="show output from passing modules")
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be at least 1")

    try:
        modules = select_modules((path.name for path in TESTS.glob("test_*.py")),
                                 args.suite, args.init_only)
    except ValueError as exc:
        parser.error(str(exc))

    started = time.monotonic()
    failed = []
    total_tests = 0
    for name, (status, duration, output) in run_modules(modules, args.jobs):
        match = re.search(r"Ran (\d+) tests? in", output)
        total_tests += int(match.group(1)) if match else 0
        print("{} {} ({:.1f}s)".format(
            "PASS" if status == 0 else "FAIL", name, duration),
            flush=True)
        if status or args.verbose:
            print(output, end="" if output.endswith("\n") else "\n", flush=True)
        if status:
            failed.append(name)

    print("{} tests in {:.1f}s across {} modules; {} failed".format(
        total_tests, time.monotonic() - started, len(modules), len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
