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
    def test_bands_preserve_pixels_palette_and_fit_the_atomic_transport(self):
        renderer = FeatherRenderer()
        RenderCapture(renderer)
        for width, height, palette_size in ((16, 16, 8), (189, 188, 16), (257, 255, 16),
                                            (511, 511, 8), (512, 512, 16)):
            with self.subTest(width=width, height=height, palette_size=palette_size):
                count = width * height
                packed = bytes((index % palette_size << 4) | ((index + 1) % palette_size)
                               for index in range(0, count, 2))
                palette = tuple(0xff000000 | index for index in range(palette_size))
                blob = (struct.pack("<4sBBBBHHII", b"FXI1", 1, 0, palette_size, 4,
                                    width, height, len(packed), len(packed))
                        + struct.pack("<%dI" % palette_size, *palette) + packed)
                bands = PREVIEW.model_frame_bands(blob)
                output, rows = bytearray(), 0
                commands = []
                for _left, offset, band in bands:
                    image = decode_fxi1(band)
                    self.assertEqual(offset, rows)
                    self.assertEqual(image["width"], width)
                    self.assertEqual(image["palette"], palette)
                    rows += image["height"]
                    output.extend(image["packed"])
                    commands.append(renderer.image(40, 118 + offset, band))
                self.assertEqual(rows, height)
                self.assertEqual(output, packed)
                # Each band fits a frame; the whole raster, up to the 512x512
                # cap, is one transaction.
                self.assertTrue(renderer.send(commands, receipt="bands"))

if __name__ == "__main__":
    unittest.main()
