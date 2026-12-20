"""Image-to-CAD mask fixtures for the loopback preview server, not inference."""
from __future__ import annotations

import hashlib
from pathlib import Path

from PIL import Image, ImageDraw

# Hand-traced only for frontend/public/demo/cleanroom-sample.png (960 x 546).
# Keep the silhouette and fingerprint synchronized if that illustration is replaced.
_EFEM_SAMPLE_BYTES = "10c0175c92276245124ad69100685ec869d3d7e268b169c0e0d18bc4ba2a3829"
_EFEM_SIZE = (960, 546)
_EFEM_OUTLINE = (
    (260, 154), (345, 109), (661, 109), (716, 150), (716, 387),
    (628, 438), (266, 438), (260, 394),
)


def signature(frame: Image.Image) -> bytes:
    """A low-resolution color signature that tolerates browser JPEG re-encoding."""
    return frame.convert("RGB").resize((32, 18), Image.Resampling.BOX).tobytes()


def annotated_reference(path: Path | None) -> bytes | None:
    if path is None or not path.is_file():
        return None
    if hashlib.sha256(path.read_bytes()).hexdigest() != _EFEM_SAMPLE_BYTES:
        return None
    with Image.open(path, formats=["PNG"]) as sample:
        return signature(sample) if sample.size == _EFEM_SIZE else None


def preview_mask(
    frame: Image.Image, points: list[dict], reference: bytes | None
) -> tuple[Image.Image, str]:
    mask = Image.new("L", frame.size)
    width, height = frame.size
    draw = ImageDraw.Draw(mask)
    if reference is not None and frame.size == _EFEM_SIZE:
        actual = signature(frame)
        deviation = sum(abs(a - b) for a, b in zip(actual, reference)) / len(actual)
        if deviation <= 2.5:
            # Select the annotated object only when marked to keep and not excluded.
            silhouette = Image.new("L", frame.size)
            ImageDraw.Draw(silhouette).polygon(_EFEM_OUTLINE, fill=255)

            def hits(point: dict) -> bool:
                x = min(width - 1, int(point["x"] * width))
                y = min(height - 1, int(point["y"] * height))
                return bool(silhouette.getpixel((x, y)))

            if any(p["positive"] and hits(p) for p in points) and not any(
                not p["positive"] and hits(p) for p in points
            ):
                return silhouette, "annotated"
            return mask, "annotated-empty"

    # Arbitrary uploads exercise positive/negative transport only: these deliberately
    # simple neighborhoods do not attempt to identify objects.
    for positive in (True, False):
        for point in (p for p in points if p["positive"] == positive):
            x, y = point["x"] * width, point["y"] * height
            u, v = (
                (width * 0.22, height * 0.29)
                if positive else (width * 0.1, height * 0.1)
            )
            draw.ellipse((x - u, y - v, x + u, y + v), fill=240 if positive else 0)
    return mask, "generic"
