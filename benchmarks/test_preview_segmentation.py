"""Checks for the loopback-only segmentation fixture."""
from __future__ import annotations

import io
import os
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from benchmarks.preview_segmentation import annotated_reference, preview_mask, signature


def point(x, y, keep=True):
    return {"x": x, "y": y, "positive": keep}


class PreviewSegmentationTests(unittest.TestCase):
    def test_selected_annotation_keeps_silhouette_not_click_neighborhood(self):
        sample = Image.new("RGB", (960, 546), "#5f7492")
        ImageDraw.Draw(sample).rectangle((350, 160, 560, 280), fill="#2e424f")
        reference = signature(sample)
        mask, kind = preview_mask(sample, [point(0.52, 0.46)], reference)
        self.assertEqual(kind, "annotated")
        self.assertEqual(mask.getpixel((710, 320)), 255)
        self.assertEqual(mask.getpixel((740, 320)), 0)
        self.assertEqual(mask.getpixel((480, 446)), 0)
        self.assertEqual(mask.getbbox(), (260, 109, 717, 439))

        for markers in (
            [point(0.1, 0.9)],
            [point(0.5, 0.5), point(0.6, 0.5, False)],
        ):
            empty, kind = preview_mask(sample, markers, reference)
            self.assertEqual(kind, "annotated-empty")
            self.assertIsNone(empty.getbbox())

    def test_other_image_is_flagged_transport_only(self):
        sample = Image.new("RGB", (960, 546), "#5f7492")
        upload = Image.new("RGB", sample.size, "white")
        _, kind = preview_mask(upload, [point(.50, .50)], signature(sample))
        self.assertEqual(kind, "generic")

    @unittest.skipUnless(os.environ.get("WORKSHOP_PREVIEW_SAMPLE"), "no frontend sample")
    def test_actual_example_is_detected_after_jpeg_encoding(self):
        path = Path(os.environ["WORKSHOP_PREVIEW_SAMPLE"])
        reference = annotated_reference(path)
        self.assertIsNotNone(reference)
        with Image.open(path) as sample, io.BytesIO() as encoded:
            sample.convert("RGB").save(encoded, "JPEG", quality=90)
            encoded.seek(0)
            with Image.open(encoded, formats=["JPEG"]) as jpeg:
                mask, kind = preview_mask(jpeg, [point(.5, .5)], reference)
        self.assertEqual(kind, "annotated")
        self.assertEqual(mask.getbbox(), (260, 109, 717, 439))
        self.assertIsNone(annotated_reference(path.with_suffix(".invalid")))


if __name__ == "__main__":
    unittest.main()
