## Model preview process, cancellation and transport contracts.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

import struct
import unittest

from tests.test_feather_model_preview_process import PREVIEW, decode_fxi1
from ui import FeatherRenderer
from tests.feather_render_test_helper import RenderCapture


class ModelFrameBandsTest(unittest.TestCase):
    def test_mixed_bands_reach_the_renderer_intact_in_one_transaction(self):
        renderer = FeatherRenderer()
        RenderCapture(renderer)
        palette = struct.pack("<67I", *range(67))
        # Four 28-row bands containing only index 66, then one raw band.
        packed = b"\x81\x42" * 224
        first = struct.pack("<4sBBBBHHII", b"FXI1", 1, 1, 67, 8, 256, 112, 28672, len(packed)) + palette + packed
        raw = bytes(range(64)) * 112
        last = struct.pack("<4sBBBBHHII", b"FXI1", 1, 0, 67, 8, 256, 28, 7168, 7168) + palette + raw
        bands = PREVIEW.model_frame_bands(first + last, 256, 140, 67)
        self.assertEqual(bands, ((0, 0, first), (0, 112, last)))
        self.assertEqual(decode_fxi1(bands[0][2])["packed"], b"\x42" * 28672)
        commands = [renderer.image(40, 118 + y, data) for _, y, data in bands]
        self.assertTrue(renderer.send(commands, receipt="bands"))

    def test_odd_pixel_count_preserves_the_final_nibble(self):
        raw = b"\x12" * 144 + b"\x30"
        image = struct.pack("<4sBBBBHHII", b"FXI1", 1, 0, 8, 4, 17, 17, 145, 145) + bytes(32) + raw
        self.assertEqual(PREVIEW.model_frame_bands(image, 17, 17, 8), ((0, 0, image),))

    def test_bad_band_or_incomplete_coverage_rejects_the_entire_frame(self):
        first = struct.pack("<4sBBBBHHII", b"FXI1", 1, 0, 8, 4, 256, 56, 7168, 7168) + bytes(32 + 7168)
        oversized = struct.pack("<4sBBBBHHII", b"FXI1", 1, 0, 8, 4, 256, 57, 7296, 7296) + bytes(32 + 7296)
        for tail in (b"", first[:-1], first + b"x", first + first,
                     first[:5] + b"\x02" + first[6:], first[:8] + b"\xff" + first[9:]):
            with self.subTest(length=len(tail)):
                with self.assertRaises(RuntimeError):
                    PREVIEW.model_frame_bands(first + tail, 256, 112, 8)
        with self.assertRaises(RuntimeError):
            PREVIEW.model_frame_bands(oversized, 256, 57, 8)


if __name__ == "__main__":
    unittest.main()
