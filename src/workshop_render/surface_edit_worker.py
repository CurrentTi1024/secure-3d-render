"""Isolated one-shot worker: no network calls or durable writes."""

import hashlib
import sys
from pathlib import Path


def main():
    # Set hard per-child limits before importing NumPy, Trimesh or VTK.
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (16, 17))
    resource.setrlimit(resource.RLIMIT_AS, (2048 * 1024**2, 2048 * 1024**2))
    resource.setrlimit(resource.RLIMIT_FSIZE, (40 * 1024**2, 40 * 1024**2))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    action, directory = sys.argv[1:]
    return run(action, Path(directory))


def run(action, work):
    """Compute inside the bounded Linux child; offline test entrypoint."""
    import base64
    import json

    import numpy as np

    from .errors import InvalidInput
    from .geometry.glb import MAX_BYTES, posed, read, require
    from .geometry.glb_surface_edit_study import (
        _json,
        edit_prism_glb,
        edit_surface_glb,
        inspect_surface_source,
    )
    from .geometry.preview_compat import prepare_render_glb
    from .geometry.prism_cut import build_cutter
    from .surface_edit import (
        ACTIONS,
        ALGORITHM,
        ALGORITHM_V2,
        MAX_PNG,
        MAX_PNG_PAIR,
        MAX_TEXTURE_PIXELS,
        face_limit,
        output_face_limit,
        validate,
    )
    from .surface_projection import canonical_frame, verified_scene_bounds

    if action not in ACTIONS:
        return 2

    def pose(blob, offset):
        # Keep the existing strict core path unchanged. For a validated optional
        # material extension only, use the normal transient preview shader fallback
        # while the actual derivative retains all original material definitions.
        compatible = prepare_render_glb(blob) if _json(blob).get("extensionsUsed") else blob
        return posed(
            [
                (
                    {"id": "edit", "position": (offset * 1000).tolist(), "rotation": [0, 0, 0]},
                    read(compatible),
                )
            ],
            share_geometry=opts["algorithm"] == ALGORITHM_V2,
        )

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
        if action == "surface-cut-source":
            frame, anchor = canonical_frame(capability, opts["sourceSha256"], opts["view"])
            from . import renderer
            from .runtime import configure_device

            configure_device()
            try:
                scene = pose(data, np.zeros(3))
                camera = verified_scene_bounds(scene, frame, anchor)
                source = renderer.render(scene, camera)
                require(
                    source["right"] == frame["right"]
                    and source["up"] == frame["up"]
                    and abs(source["span"] - camera["span"]) <= 1e-8
                    and np.allclose(source["center"], camera["center"], rtol=0, atol=1e-8),
                    "Source projection basis disagreement",
                )
                png = base64.b64decode(source["image"], validate=True)
                if not 0 < len(png) <= MAX_PNG:
                    return 3
                (work / "source-preview.png").write_bytes(png)
                (work / "metadata.json").write_text(
                    json.dumps(frame, allow_nan=False), encoding="utf-8"
                )
                return 0
            finally:
                renderer.close_window()
        if opts["algorithm"] == ALGORITHM_V2:
            frame, _ = canonical_frame(capability, opts["sourceSha256"], opts["selectionView"])
            require(frame["projectionId"] == opts["projectionId"], "Source projection changed")
            cutter = build_cutter(frame, opts["selection"], opts["depthMm"], opts["through"])
            edited = edit_prism_glb(
                data,
                cutter=cutter,
                source_face_limit=max_faces,
                result_face_limit=output_face_limit(max_faces),
            )
        else:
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
            from . import renderer
            from .runtime import configure_device

            configure_device()
            try:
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
