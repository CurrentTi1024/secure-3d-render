"""Isolated one-shot worker: no network calls or durable writes."""

import hashlib
import resource
import sys
from pathlib import Path


def main():
    # Set hard per-child limits before importing NumPy, Trimesh or VTK.
    resource.setrlimit(resource.RLIMIT_CPU, (16, 17))
    # VTK/OSMesa reserves substantial virtual address space, beyond RSS.
    # Keep a finite address-space limit; deployment also requires the measured
    # dedicated 2GiB cgroup physical-memory cap and single native admission.
    resource.setrlimit(resource.RLIMIT_AS, (2048 * 1024**2, 2048 * 1024**2))
    resource.setrlimit(resource.RLIMIT_FSIZE, (40 * 1024**2, 40 * 1024**2))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    import base64
    import json

    import numpy as np

    from .errors import InvalidInput
    from .geometry.glb import MAX_BYTES, posed, read, require
    from .geometry.glb_surface_edit_study import edit_surface_glb, inspect_surface_source
    from .surface_edit import (
        ACTIONS,
        ALGORITHM,
        MAX_PNG,
        MAX_PNG_PAIR,
        MAX_TEXTURE_PIXELS,
        face_limit,
        output_face_limit,
        validate,
    )

    action, d = sys.argv[1:]
    if action not in ACTIONS:
        return 2
    work = Path(d)
    try:
        opts = json.loads((work / "options.json").read_text(encoding="utf-8"))
        validate(opts, action)
        data = (work / "source.glb").read_bytes()
        require(0 < len(data) <= MAX_BYTES, "Invalid source size")
        max_faces = face_limit()
        capability = inspect_surface_source(
            data, max_faces=max_faces, max_texture_pixels=MAX_TEXTURE_PIXELS
        )
        require(
            hashlib.sha256(data).hexdigest() == opts["sourceSha256"], "Source digest mismatch"
        )
        if action == "surface-cut-capability":
            meta = {**capability, "sourceSha256": opts["sourceSha256"], "algorithm": ALGORITHM}
            (work / "metadata.json").write_text(
                json.dumps(meta, allow_nan=False), encoding="utf-8"
            )
            return 0
        edited = edit_surface_glb(
            data,
            cutter_min_m=opts["cutterMinM"],
            cutter_max_m=opts["cutterMaxM"],
            experimental_face_limit=max_faces,
            result_face_limit=output_face_limit(max_faces),
        )
        delta = np.asarray(edited.result_anchor_m) - edited.original_anchor_m
        require(edited.original_sha256 == opts["sourceSha256"], "Source digest mismatch")
        meta = {
            "sourceSha256": edited.original_sha256,
            "derivedSha256": edited.derived_sha256,
            "sourceFaces": edited.original_faces,
            "resultFaces": edited.result_faces,
            "anchorCompensationM": delta.tolist(),
        }
        if action == "surface-cut-preview":
            # Same authored view/camera, anchored to original model placement.
            from . import renderer
            from .runtime import configure_device

            configure_device()
            try:

                def pose(blob, offset):
                    return posed(
                        [
                            (
                                {
                                    "id": "edit",
                                    "position": (offset * 1000).tolist(),
                                    "rotation": [0, 0, 0],
                                },
                                read(blob),
                            )
                        ]
                    )

                first = renderer.render(pose(data, np.zeros(3)), {"view": opts["view"]})
                camera = {
                    k: first[k] for k in ("view", "azimuth", "elevation", "span", "center")
                }
                image = renderer.render(pose(edited.data, delta), camera)["image"]
                png = base64.b64decode(image, validate=True)
                source_png = base64.b64decode(first["image"], validate=True)
                if (
                    not 0 < len(png) <= MAX_PNG
                    or not 0 < len(source_png) <= MAX_PNG
                    or len(png) + len(source_png) > MAX_PNG_PAIR
                ):
                    return 3
                (work / "source-preview.png").write_bytes(source_png)
                (work / "preview.png").write_bytes(png)
            finally:
                renderer.close_window()
        (work / "derived.glb").write_bytes(edited.data)
        (work / "metadata.json").write_text(json.dumps(meta, allow_nan=False), encoding="utf-8")
        return 0
    except InvalidInput:
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
