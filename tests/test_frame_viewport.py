"""Exercise real VTK HTTP endpoint with variable viewport dimensions."""
import asyncio
import base64
import io
import json

import httpx
import numpy as np
from PIL import Image

from workshop_render.samples import fixture


def test_real_raster_viewport_pick_measure(monkeypatch):
    monkeypatch.setenv("WORKSHOP_INTERNAL_API_KEY", "local-synthetic-token-for-worker-tests")
    from workshop_render import main

    raw = fixture("block")
    base = {
        "nodes": [{"id": "box", "asset": "a", "position": [0, 0, 0], "rotation": [0, 0, 0]}],
        "view": "front",
        "selected": "box",
    }

    async def exercise():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app),
            base_url="http://renderer",
            headers={"X-API-Key": main.API_KEY},
        ) as client:
            async def request(opts):
                return await client.post("/api/render/v1/frame",
                    data={"options": json.dumps(opts)}, files={"a": ("a.glb", raw)})
            for size in ([1200, 500], [400, 1000], [700, 700], [1000, 700], [799, 500], [997, 701]):
                response = await request({**base, "viewport": size})
                assert response.json()["code"] == 0, response.text
                frame = response.json()["data"]
                for key in ("image", "background", "layer"):
                    picture = Image.open(io.BytesIO(base64.b64decode(frame[key])))
                    assert list(picture.size) == size
                    if key != "background":
                        alpha = np.asarray(picture)[:, :, 3]
                        assert alpha.max() > 0
                        assert not (alpha[0].any() or alpha[-1].any() or
                                    alpha[:, 0].any() or alpha[:, -1].any()), size
                camera = {**base, "viewport": size, "span": frame["span"], "center": frame["center"]}
                picked = (await request({**camera, "points": [[.5, .5]]})).json()
                assert picked["data"]["selected"] == "box", picked
                assert picked["data"]["image"] == frame["image"]
                # Ten rendered pixels on either side of centre; physical spacing
                # uses the *vertical* span divided by the actual raster height.
                measured = (await request({**camera, "points": [
                    [(size[0]//2 - 9.5) / size[0], .5],
                    [(size[0]//2 + 10.5) / size[0], .5],
                ]})).json()
                assert measured["code"] == 0, measured
                expected = 20 * frame["span"] / size[1]
                assert abs(measured["data"]["distance"] - expected) < .02
            for size in ([0, 500], [1200, 700], [1601, 100], [400.0, 500], [True, 500]):
                result = await request({**base, "viewport": size})
                assert result.json()["code"] == 422
    asyncio.run(exercise())


def test_final_frame_has_coverage_antialiasing_without_changing_layers_or_pick(monkeypatch):
    import trimesh as tm

    from workshop_render import renderer
    from workshop_render.geometry.glb import posed

    # Curved silhouette exercises edge coverage (not a pixel-aligned square).
    shape = tm.Scene(tm.creation.icosphere(subdivisions=2))
    scene = posed([({"id": "ball", "position": [0, 0, 0], "rotation": [0, 0, 0]}, shape)])
    opts = {"view": "iso", "viewport": [320, 200], "selected": "ball"}
    frame = renderer.render(scene, opts)

    def rgba(key):
        return np.asarray(Image.open(io.BytesIO(base64.b64decode(frame[key]))))

    image, layer, background = (rgba(key) for key in ("image", "layer", "background"))
    assert image.shape == (200, 320, 4)
    assert np.array_equal(image, layer)
    assert not background[:, :, 3].any()
    alpha = image[:, :, 3]
    assert np.any((alpha > 0) & (alpha < 255))
    assert not (alpha[0].any() or alpha[-1].any() or alpha[:, 0].any() or alpha[:, -1].any())
    replay = {**opts, "span": frame["span"], "center": frame["center"], "points": [[.5, .5]]}
    selected = renderer.render(scene, replay)
    assert selected["selected"] == "ball" and selected["image"] == frame["image"]

    # Default and odd viewports previously fell through to binary alpha edges.
    for size in ((1000, 700), (799, 500)):
        detail = renderer.render(scene, {**opts, "viewport": list(size)})
        values = np.asarray(Image.open(io.BytesIO(base64.b64decode(detail["layer"]))))[..., 3]
        assert values.shape == (size[1], size[0])
        assert np.any((values > 0) & (values < 255))
        assert detail["span"] == frame["span"]

    # Two-point measurement is native-size, never needs a sampled image buffer.
    def unexpected_sampling(*args):
        raise AssertionError("measurement must not allocate supersampled raster")

    monkeypatch.setattr(renderer, "frame_sampled_size", unexpected_sampling)
    result = renderer.render(scene, {**replay, "points": [[.48, .5], [.52, .5]]})
    assert result["distance"] > 0


def test_supersampling_raster_budget_is_bounded():
    import pytest

    from workshop_render import renderer

    assert renderer.sampled_size((800, 500), renderer.FRAME_SAMPLE_SCALE) == (1200, 750)
    assert renderer.sampled_size(renderer.SEVEN_PREVIEW_SIZE, renderer.CATALOG_SAMPLE_SCALE) == (1920, 1350)
    with pytest.raises(ValueError, match="sampling budget"):
        renderer.sampled_size((1600, 1000), renderer.CATALOG_SAMPLE_SCALE)


def test_catalog_sampling_cost_accounts_for_repeated_geometry(monkeypatch):
    import trimesh as tm

    from workshop_render import renderer

    scene = tm.Scene(tm.creation.box())
    geom = next(iter(scene.geometry))
    scene.graph.update(frame_to="duplicate", matrix=np.eye(4), geometry=geom)
    monkeypatch.setattr(renderer, "CATALOG_EXTRA_SAMPLE_FACE_LIMIT", 12)
    assert renderer.preview_sample_scale(scene, True) == 2
    monkeypatch.setattr(renderer, "CATALOG_EXTRA_SAMPLE_FACE_LIMIT", 24)
    assert renderer.preview_sample_scale(scene, True) == 2.5
    assert renderer.preview_sample_scale(scene, False) == 2



def test_frame_sample_budget_applies_to_light_odd_and_default_viewports(monkeypatch):
    import trimesh as tm

    from workshop_render import renderer

    scene = tm.Scene(tm.creation.box())
    assert renderer.frame_sampled_size(scene, (800, 500)) == (1200, 750)
    assert renderer.frame_sampled_size(scene, (1000, 700)) == (1500, 1050)
    assert renderer.frame_sampled_size(scene, (799, 500)) == (1198, 750)
    assert renderer.frame_sampled_size(scene, (320, 199)) == (480, 298)
    monkeypatch.setattr(renderer, "FRAME_EXTRA_SAMPLE_FACE_LIMIT", 11)
    assert renderer.frame_sampled_size(scene, (800, 500)) == (1000, 625)
    monkeypatch.setattr(renderer, "FRAME_MEDIUM_SAMPLE_FACE_LIMIT", 11)
    assert renderer.frame_sampled_size(scene, (800, 500)) == (800, 500)


def test_single_owner_capture_reuses_layer_without_changing_opaque_or_translucent_pixels(monkeypatch):
    import trimesh as tm

    from workshop_render import renderer
    from workshop_render.geometry.glb import posed

    def decode(value):
        return np.asarray(Image.open(io.BytesIO(base64.b64decode(value))))

    for alpha in (1., .4):
        mesh = tm.creation.icosphere(subdivisions=2)
        mesh.visual = tm.visual.TextureVisuals(
            uv=np.zeros((len(mesh.vertices), 2)),
            material=tm.visual.material.PBRMaterial(
                baseColorFactor=[.1, .5, .9, alpha],
                alphaMode="BLEND" if alpha < 1 else "OPAQUE",
                doubleSided=True,
            ),
        )
        model = tm.Scene(mesh)
        scene = posed([({"id": "ball", "position": [0, 0, 0], "rotation": [0, 0, 0]}, model)])
        for size in ((320, 200), (1000, 700)):
            opts = {"view": "iso", "viewport": list(size), "points": [[.5, .5]]}
            calls = []
            original_capture = renderer.capture

            def counted_capture(*args, **kwargs):
                calls.append(1)
                return original_capture(*args, **kwargs)

            with monkeypatch.context() as context:
                context.setattr(renderer, "capture", counted_capture)
                actual = renderer.render(scene, opts)
            assert len(calls) == 1
            assert actual["selected"] == "ball"
            assert actual["layer"] == actual["image"]
            # Independently reproduce the previous 3-render path with the
            # same viewport, camera, pixels and material, not a mock.
            raster = renderer.frame_sampled_size(scene, size)
            with renderer.scene_renderer(scene, raster) as (target, ren, owners, _):
                renderer.set_camera(ren, scene, opts["view"], opts, fit_projected=True)
                expected_image = renderer.capture(target, raster, output_size=size, compress_level=2)
                for obj in owners:
                    obj.SetVisibility(False)
                expected_background = renderer.capture(target, raster, output_size=size, compress_level=2)
                for obj in owners:
                    obj.SetVisibility(True)
                expected_layer = renderer.capture(target, raster, output_size=size, compress_level=2)
            assert np.array_equal(decode(actual["image"]), decode(expected_image))
            assert np.array_equal(decode(actual["background"]), decode(expected_background))
            assert np.array_equal(decode(actual["layer"]), decode(expected_layer))
            if alpha < 1:
                assert 0 < decode(actual["image"])[size[1]//2, size[0]//2, 3] < 255



def test_multiple_owners_keep_independent_render_layers(monkeypatch):
    import trimesh as tm

    from workshop_render import renderer
    from workshop_render.geometry.glb import posed

    model = tm.Scene(tm.creation.box())
    scene = posed([({"id": name, "position": [x, 0, 0], "rotation": [0, 0, 0]}, model)
                   for name, x in (("left", -1000), ("right", 1000))])
    calls = []
    capture = renderer.capture

    def counted_capture(*args, **kwargs):
        calls.append(1)
        return capture(*args, **kwargs)

    monkeypatch.setattr(renderer, "capture", counted_capture)
    result = renderer.render(scene, {"view": "front", "viewport": [320, 200], "selected": "left"})
    assert len(calls) == 3
    assert result["image"] != result["layer"]
    assert result["background"] != result["layer"]
    for key in ("background", "layer"):
        image = Image.open(io.BytesIO(base64.b64decode(result[key])))
        assert image.getchannel("A").getbbox()


def test_rounded_sample_raster_preserves_normalized_world_projection():
    import trimesh as tm

    from workshop_render import renderer

    scene = tm.Scene(tm.creation.icosphere(subdivisions=2))
    size = (799, 500)
    def normpos(ren, size):
        ren.SetWorldPoint(0.2, 0.3, 0.4, 1.0)
        ren.WorldToDisplay()
        return np.asarray(ren.GetDisplayPoint()[:2]) / size
    with renderer.scene_renderer(scene, size) as (target, ren, _, _):
        renderer.set_camera(ren, scene, "iso", {})
        before = normpos(ren, size)
        raster = renderer.frame_sampled_size(scene, size)
        cam = ren.GetActiveCamera()
        cam.SetExplicitAspectRatio(size[0] / size[1])
        cam.SetUseExplicitAspectRatio(True)
        target.SetSize(*raster)
        after = normpos(ren, raster)
        assert np.allclose(before, after, atol=1e-6)


def test_projected_fit_reclaims_canvas_preserving_all_corners_and_saved_camera():
    """Fit orthographic bounds, not diagonal length; legacy projections stay fixed."""
    from itertools import product

    from workshop_render.camera_frame import camera_frame

    bounds = np.array([[-5., 0., -3.], [5., 2., 3.]])
    corners = np.array(list(product(*bounds.T)))
    for width, height in ((1000, 700), (700, 1000), (799, 503)):
        for view in ("iso", "front", "right", "top", "bottom", "orbit"):
            options = {"viewport": [width, height], "azimuth": 37, "elevation": 29}
            old = camera_frame(bounds, view, options)
            direction, right, up, span, center = camera_frame(
                bounds, view, options, fit_projected=True
            )
            assert span <= old[3] + 1e-9
            xy = (corners - center) @ np.stack((right, up)).T
            assert np.abs(xy[:, 0]).max() <= span / 2 * width / height / 1.12 + 1e-9
            assert np.abs(xy[:, 1]).max() <= span / 2 / 1.12 + 1e-9
            replay = camera_frame(
                bounds, view, {**options, "span": 1000 * span, "center": (center * 1000).tolist()},
                fit_projected=True,
            )
            for actual, expected in zip(replay, (direction, right, up, span, center), strict=True):
                assert np.allclose(actual, expected)
    assert np.isclose(camera_frame(bounds, "iso", {}, true_isometric=True)[3],
                      np.linalg.norm(bounds[1] - bounds[0]) * 1.12)


def test_detail_preview_native_single_png_requires_explicit_display_only(monkeypatch):
    monkeypatch.setenv("WORKSHOP_INTERNAL_API_KEY", "local-synthetic-token-for-worker-tests")
    from workshop_render import main

    options = {
        "nodes": [{"id": "box", "asset": "a", "position": [0, 0, 0], "rotation": [0, 0, 0]}],
        "view": "iso", "interactionProxy": True, "viewport": [1600, 1120],
        "detailPreview": True,
    }

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                     base_url="http://renderer",
                                     headers={"X-API-Key": main.API_KEY}) as client:
            async def request(opts):
                return (await client.post("/api/render/v1/frame",
                    data={"options": json.dumps(opts)},
                    files={"a": ("a.glb", fixture("block"))})).json()
            result = await request(options)
            assert result["code"] == 0
            data = result["data"]
            assert not ({"layer", "background"} & data.keys())
            im = Image.open(io.BytesIO(base64.b64decode(data["image"])))
            assert im.size == (1600, 1120) and im.mode == "RGBA"
            assert im.getchannel("A").getbbox()
            for change in ({"detailPreview": False}, {"selected": "box"},
                           {"points": [[.5, .5]]}, {"interactionProxy": False},
                           {"viewport": [1600, 1200]}):
                assert (await request({**options, **change}))["code"] == 422
    asyncio.run(exercise())
