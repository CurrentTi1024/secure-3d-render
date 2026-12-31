"""One process, one GL context. Only RGBA rasters and approved scalar results leave this module."""

import base64
import io
import threading
from contextlib import contextmanager

import numpy as np
import vtk
from PIL import Image
from vtk.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray, vtk_to_numpy

from .camera_frame import ANGLES as ANGLES
from .camera_frame import H, W, camera_frame
from .errors import NoSurface
from .geometry.glb import require, require_triangle_mesh

window = None


def _vtk_texture(pixels, *, srgb=False):
    """VTK owns its raster copy, including alpha; PIL source stays unchanged."""
    pixels = np.asarray(pixels, dtype=np.uint8)
    h, w, channels = pixels.shape
    image = vtk.vtkImageData()
    image.SetDimensions(w, h, 1)
    image.GetPointData().SetScalars(
        numpy_to_vtk(np.ascontiguousarray(pixels[::-1]).reshape(-1, channels), deep=True)
    )
    texture = vtk.vtkTexture()
    texture.SetInputData(image)
    texture.SetUseSRGBColorSpace(srgb)
    texture.InterpolateOn()
    return texture


def _rgba_factor(material):
    value = getattr(material, "baseColorFactor", None)
    if value is None:
        # glTF core baseColorFactor defaults to [1, 1, 1, 1].
        return np.ones(4)
    factor = np.asarray(value, dtype=float) / 255
    require(factor.shape == (4,) and np.isfinite(factor).all()
            and np.all((0 <= factor) & (factor <= 1)), "Invalid base color factor")
    return factor


def _vertex_rgba(values, count):
    """glTF COLOR_0 can use normalized bytes/shorts or floating-point values."""
    result = np.asarray(values)
    require(result.shape in {(count, 3), (count, 4)}, "Invalid vertex colors")
    if np.issubdtype(result.dtype, np.integer):
        maximum = np.iinfo(result.dtype).max
        result = result.astype(np.float32) / maximum
    else:
        result = result.astype(np.float32)
    require(np.isfinite(result).all(), "Invalid vertex colors")
    if result.shape[1] == 3:
        result = np.column_stack([result, np.ones(count, dtype=np.float32)])
    return np.clip(result, 0, 1)


def _bytes_rgba(values, *, opaque=False):
    result = np.rint(np.clip(values, 0, 1) * 255).astype(np.uint8)
    if opaque:
        result[:, 3] = 255
    return result


def _srgb_to_linear(value):
    return np.where(value <= .04045, value / 12.92, ((value + .055) / 1.055) ** 2.4)


def _linear_to_srgb(value):
    value = np.clip(value, 0, 1)
    return np.where(value <= .0031308, value * 12.92, 1.055 * value ** (1 / 2.4) - .055)


def _base_pixels(image, factor, alpha_mode):
    pixels = np.asarray(image.convert("RGBA"))
    # The texture stores sRGB; glTF's material factor multiplies linear RGB.
    if not np.allclose(factor[:3], 1):
        pixels = pixels.copy()
        # A 256-entry/channel LUT avoids full-size float temporaries at
        # 4096x4096 while applying the same per-pixel color conversion.
        linear = _srgb_to_linear(np.arange(256, dtype=np.float32) / 255)
        for channel in range(3):
            lut = np.rint(_linear_to_srgb(linear * factor[channel]) * 255).astype(np.uint8)
            pixels[:, :, channel] = lut[pixels[:, :, channel]]
    if alpha_mode == "OPAQUE":
        return pixels[:, :, :3]
    if factor[3] != 1:
        pixels = pixels.copy()
        pixels[:, :, 3] = np.rint(np.arange(256) * factor[3]).astype(np.uint8)[pixels[:, :, 3]]
    return pixels


def _orm_pixels(mr, occlusion):
    """Use glTF channels R=AO, G=roughness, B=metallic; neutral missing channels."""
    if mr is None and occlusion is None:
        return None
    size = (mr if mr is not None else occlusion).size
    if mr is None:
        pixels = np.full((size[1], size[0], 3), 255, dtype=np.uint8)
    else:
        pixels = np.array(mr.convert("RGB"))
    if occlusion is None:
        pixels[:, :, 0] = 255
    else:
        ao = occlusion.convert("RGB").getchannel("R")
        if ao.size != size:
            ao = ao.resize(size, Image.Resampling.BILINEAR)
        pixels[:, :, 0] = np.asarray(ao)
    return pixels


def _alpha_mode(obj, mode, cutoff):
    if mode == "BLEND":
        obj.ForceTranslucentOn()
    elif mode == "MASK":
        # Cutout samples must participate in the opaque/depth pass. Threshold
        # final texture * vertex * factor alpha, then write opaque output.
        obj.ForceOpaqueOn()
        obj.GetShaderProperty().AddFragmentShaderReplacement(
            "//VTK::DepthPeeling::Impl", True,
            f"if (gl_FragData[0].a < {cutoff:.9f}) discard;\n"
            "gl_FragData[0].a = 1.0;\n//VTK::DepthPeeling::Impl", False,
        )


def _apply_material(mesh, poly, mapper, obj):
    prop = obj.GetProperty()
    visual = mesh.visual
    if visual.kind in ("vertex", "face"):
        # Imported COLOR_0 without a material is opaque by glTF default.
        colors = numpy_to_vtk(
            np.ascontiguousarray(visual.vertex_colors[:, :3], dtype=np.uint8), deep=True
        )
        poly.GetPointData().SetScalars(colors)
        mapper.SetColorModeToDirectScalars()
        return False
    if visual.kind != "texture":
        prop.SetColor(0.61, 0.69, 0.78)
        return False

    material = visual.material
    pbr_material = hasattr(material, "baseColorFactor")
    factor = _rgba_factor(material) if pbr_material else np.asarray(material.main_color) / 255
    mode = getattr(material, "alphaMode", None) or "OPAQUE"
    cutoff = getattr(material, "alphaCutoff", None)
    cutoff = .5 if cutoff is None else float(cutoff)
    require(mode in {"OPAQUE", "MASK", "BLEND"} and np.isfinite(cutoff)
            and cutoff >= 0, "Invalid alpha mode/cutoff")
    # A zero cutoff includes every fragment even when its authored alpha is zero.
    if mode == "MASK" and cutoff <= 0:
        mode = "OPAQUE"
    tex = getattr(material, "baseColorTexture", None)
    if tex is None:
        tex = getattr(material, "image", None)
    if tex is not None and not pbr_material:
        # Legacy SimpleMaterial textures do not define glTF's linear factor.
        factor = np.ones(4)
    has_uv = visual.uv is not None
    mr = getattr(material, "metallicRoughnessTexture", None) if has_uv else None
    ao = getattr(material, "occlusionTexture", None) if has_uv else None
    normal = getattr(material, "normalTexture", None) if has_uv else None
    emissive = getattr(material, "emissiveTexture", None) if has_uv else None
    emission_factor = getattr(material, "emissiveFactor", None)
    metallic = getattr(material, "metallicFactor", None)
    roughness = getattr(material, "roughnessFactor", None)
    use_pbr = pbr_material and (
        mr is not None or ao is not None or emissive is not None
        or metallic is not None or roughness is not None
        or (emission_factor is not None and np.any(emission_factor))
    )
    if has_uv:
        uv = np.asarray(visual.uv)
        require(uv.shape == (len(mesh.vertices), 2) and np.isfinite(uv).all(), "Invalid UV coordinates")
        poly.GetPointData().SetTCoords(numpy_to_vtk(np.ascontiguousarray(uv), deep=True))
    elif use_pbr and emission_factor is not None and np.any(emission_factor):
        # Constant emission is valid without texture coordinates. VTK requires
        # a sampler for its emissive path; a 1x1 white map needs only zero UVs.
        poly.GetPointData().SetTCoords(numpy_to_vtk(np.zeros((len(mesh.vertices), 2), np.float32), deep=True))
    prop.SetBackfaceCulling(False)  # CAD inspection must also show open and mirrored surfaces.
    prop.SetShowTexturesOnBackface(True)

    if use_pbr:
        prop.SetInterpolationToPBR()
        prop.SetAmbient(1)
        prop.SetDiffuse(1)
        metal_value = float(1 if metallic is None else metallic)
        rough_value = float(1 if roughness is None else roughness)
        require(np.isfinite(metal_value) and 0 <= metal_value <= 1
                and np.isfinite(rough_value) and 0 <= rough_value <= 1, "Invalid PBR material factors")
        prop.SetMetallic(metal_value)
        prop.SetRoughness(rough_value)
        orm = _orm_pixels(mr, ao)
        if orm is not None:
            prop.SetORMTexture(_vtk_texture(orm))
        if emissive is None and emission_factor is not None and np.any(emission_factor):
            emissive = Image.new("RGB", (1, 1), (255, 255, 255))
        if emissive is not None:
            value = np.zeros(3) if emission_factor is None else np.asarray(emission_factor)
            require(value.shape == (3,) and np.isfinite(value).all() and (value >= 0).all(),
                    "Invalid emissive factor")
            prop.SetEmissiveTexture(_vtk_texture(np.asarray(emissive.convert("RGB")), srgb=True))
            prop.SetEmissiveFactor(*value)
    if normal is not None:
        prop.SetNormalTexture(_vtk_texture(np.asarray(normal.convert("RGB"))))

    # Bake constant base color factor into the preview texture only. Vertex
    # color stays a separate VTK scalar, so authored texture and COLOR_0 combine.
    if tex is not None and has_uv:
        pixels = _base_pixels(tex, factor, mode)
        texture = _vtk_texture(pixels, srgb=use_pbr)
        if use_pbr:
            prop.SetBaseColorTexture(texture)
        else:
            obj.SetTexture(texture)
        prop.SetColor(1, 1, 1)
    else:
        color = (factor[:3] if use_pbr or not pbr_material else _linear_to_srgb(factor[:3]))
        prop.SetColor(*color)
        prop.SetOpacity(1 if mode == "OPAQUE" else float(factor[3]))

    if "color" in visual.vertex_attributes:
        rgba = _vertex_rgba(visual.vertex_attributes["color"], len(mesh.vertices))
        if tex is None or not has_uv:
            rgba[:, :3] *= factor[:3]
        if not use_pbr:
            rgba[:, :3] = _linear_to_srgb(rgba[:, :3])
        poly.GetPointData().SetScalars(
            numpy_to_vtk(np.ascontiguousarray(_bytes_rgba(rgba, opaque=mode == "OPAQUE")), deep=True)
        )
        mapper.SetColorModeToDirectScalars()
        if use_pbr and tex is not None and has_uv and mode != "OPAQUE":
            # VTK PBR combines vertex RGB but replaces vertex alpha when albedo
            # is present. Preserve alpha product on the pinned VTK shader.
            obj.GetShaderProperty().AddFragmentShaderReplacement(
                "opacity = opacityUniform * albedoSample.a;", False,
                "opacity *= albedoSample.a;", False,
            )
    _alpha_mode(obj, mode, cutoff)
    return normal is not None


def actor(mesh, mat):
    require_triangle_mesh(mesh)
    require(np.isfinite(mat).all(), "Invalid render transform")
    vertices = vtk.vtkPoints()
    vertices.SetData(numpy_to_vtk(np.ascontiguousarray(mesh.vertices), deep=True))
    cells = vtk.vtkCellArray()
    cells.SetData(
        3,
        numpy_to_vtkIdTypeArray(
            np.ascontiguousarray(mesh.faces, dtype=np.int64).ravel(), deep=True
        ),
    )
    poly = vtk.vtkPolyData()
    poly.SetPoints(vertices)
    poly.SetPolys(cells)
    mapper = vtk.vtkPolyDataMapper()
    obj = vtk.vtkActor()
    obj.SetMapper(mapper)
    m = vtk.vtkMatrix4x4()
    m.DeepCopy(mat.ravel())
    obj.SetUserMatrix(m)
    prop = obj.GetProperty()
    prop.SetAmbient(0.32)
    prop.SetDiffuse(0.73)
    prop.SetSpecular(0.12)
    prop.SetSpecularPower(24)
    needs_tangents = _apply_material(mesh, poly, mapper, obj)
    normals = vtk.vtkPolyDataNormals()
    normals.SetInputData(poly)
    normals.SetFeatureAngle(45)
    if needs_tangents:
        tangents = vtk.vtkPolyDataTangents()
        tangents.SetInputConnection(normals.GetOutputPort())
        mapper.SetInputConnection(tangents.GetOutputPort())
    else:
        mapper.SetInputConnection(normals.GetOutputPort())
    return obj


PREVIEW_SIZE = (512, 360)
SEVEN_PREVIEW_SIZE = (768, 540)
# Offline catalog and interactive frames have separate resource budgets.
# Light interactive scenes may supersample within a separately measured cap;
# native viewport, picking geometry and delivered PNG dimensions stay unchanged.
MAX_SAMPLE_PIXELS = 2_800_000
FRAME_SAMPLE_PIXEL_LIMIT = 1_600_000
FRAME_SAMPLE_SCALE = 1.5
FRAME_EXTRA_SAMPLE_FACE_LIMIT = 300_000
FRAME_MEDIUM_SAMPLE_SCALE = 1.25
FRAME_MEDIUM_SAMPLE_PIXEL_LIMIT = 1_100_000
FRAME_MEDIUM_SAMPLE_FACE_LIMIT = 600_000
CATALOG_SAMPLE_SCALE = 2.5
CATALOG_EXTRA_SAMPLE_FACE_LIMIT = 300_000
PREVIEW_SAMPLE_SCALE = 2
PREVIEW_WIRE_LIMIT = 7 * 1024**2  # Leave headroom under the 8 MiB response limit.
PREVIEW_VIEWS = ("front", "back", "left", "right", "top", "bottom")
PREVIEW_VIEWS_V24 = ("iso", *PREVIEW_VIEWS)
_context = threading.local()


def current_window():
    """Return the context owned by the current compute thread."""
    global window
    if not hasattr(_context, "window"):
        target = vtk.vtkRenderWindow()
        target.SetOffScreenRendering(1)
        target.SetMultiSamples(0)
        target.SetAlphaBitPlanes(1)
        _context.window = target
        window = target  # legacy local benchmark observer
    return _context.window


def close_window():
    global window
    target = getattr(_context, "window", None)
    if target is not None:
        target.Finalize()
        if window is target:
            window = None
        del _context.window


def instance(template, mat):
    obj = vtk.vtkActor()
    obj.ShallowCopy(template)
    obj.SetForceOpaque(template.GetForceOpaque())
    obj.SetForceTranslucent(template.GetForceTranslucent())
    m = vtk.vtkMatrix4x4()
    m.DeepCopy(mat.ravel())
    obj.SetUserMatrix(m)
    return obj


@contextmanager
def scene_renderer(scene, size):
    target = current_window()
    target.SetSize(*size)
    ren = vtk.vtkRenderer()
    ren.SetBackground(0, 0, 0)
    ren.SetBackgroundAlpha(0)
    target.AddRenderer(ren)
    try:
        owners, links, templates = {}, {}, {}
        for name in scene.graph.nodes_geometry:
            mat, key = scene.graph[name]
            if key not in templates:
                templates[key] = actor(scene.geometry[key], np.eye(4))
            obj = instance(templates[key], mat)
            owners[obj] = scene.metadata.get("owners", {}).get(name, name.rsplit("_", 1)[0])
            links[obj] = scene.metadata.get("links", {}).get(name)
            ren.AddActor(obj)
        if any(template.GetProperty().GetInterpolation() == vtk.VTK_PBR
               for template in templates.values()):
            # Deterministic low-resolution neutral studio light. No remote
            # environment or scene-authored lighting is loaded. PBR metal can
            # reflect this environment instead of appearing featureless black.
            pixels = np.full((16, 32, 3), 110, dtype=np.uint8)
            pixels[:4, :, :] = 180
            pixels[:, 8:12, :] = 220
            environment = _vtk_texture(pixels, srgb=True)
            environment.MipmapOn()
            ren.GetEnvMapIrradiance().SetIrradianceSize(16)
            ren.GetEnvMapLookupTable().SetLUTSize(64)
            ren.GetEnvMapPrefiltered().SetPrefilterLevels(4)
            ren.SetEnvironmentTexture(environment, True)
            ren.UseImageBasedLightingOn()
        yield target, ren, owners, links
    finally:
        target.RemoveRenderer(ren)
        ren.RemoveAllViewProps()


def set_camera(ren, scene, view, opts, *, true_isometric=False, fit_projected=False):
    bounds = scene.metadata.get("authoritative_bounds")
    if bounds is None:
        bounds = scene.bounds
    direction, right, up, span, center = camera_frame(
        bounds, view, opts, true_isometric=true_isometric, fit_projected=fit_projected
    )
    extent = bounds[1] - bounds[0]
    cam = ren.GetActiveCamera()
    cam.ParallelProjectionOn()
    cam.SetParallelScale(span / 2)
    cam.SetFocalPoint(*center)
    cam.SetPosition(
        *(center + direction * max(10, np.linalg.norm(extent) * 3 + np.linalg.norm(center)))
    )
    cam.SetViewUp(*up)
    ren.ResetCameraClippingRange()
    return direction, right, up, span, center


def sampled_size(output_size, scale):
    """Bound offscreen sampling while retaining the exact delivered raster size."""
    raster_size = tuple(int(n * scale) for n in output_size)
    require(raster_size[0] * raster_size[1] <= MAX_SAMPLE_PIXELS,
            "Render sampling budget exceeded")
    return raster_size


def capture(target, size, *, output_size=None, compress_level=None):
    target.Render()
    snap = vtk.vtkWindowToImageFilter()
    snap.SetInput(target)
    snap.ReadFrontBufferOff()
    snap.SetInputBufferTypeToRGBA()
    snap.ShouldRerenderOff()
    snap.Update()
    w, h = size
    arr = vtk_to_numpy(snap.GetOutput().GetPointData().GetScalars()).reshape(h, w, 4)
    buf = io.BytesIO()
    picture = Image.fromarray(arr[::-1])
    if output_size is not None and output_size != size:
        # Pillow resizes RGBA in premultiplied space; no dark transparent fringes.
        picture = picture.resize(output_size, Image.Resampling.BOX)
    if compress_level is None:
        compress_level = 4 if output_size else 2
    picture.save(buf, "PNG", compress_level=compress_level)
    return base64.b64encode(buf.getvalue()).decode()


def visible_faces(scene):
    # Count instances rather than unique mesh buffers: repeated parts matter.
    return sum(len(scene.geometry[scene.graph[node][1]].faces)
               for node in scene.graph.nodes_geometry)


def frame_sampled_size(scene, size):
    """Adaptive coverage sampling within separate light/medium pixel budgets."""
    faces = visible_faces(scene)
    # A high-resolution single image is available only through the explicitly
    # validated detail-preview contract; no extra selection layers or picking.
    if size[0] * size[1] > 700_000:
        if faces <= FRAME_MEDIUM_SAMPLE_FACE_LIMIT:
            raster = tuple(round(n * FRAME_MEDIUM_SAMPLE_SCALE) for n in size)
            if raster[0] * raster[1] <= MAX_SAMPLE_PIXELS:
                return raster
        return size
    if faces <= FRAME_EXTRA_SAMPLE_FACE_LIMIT:
        scale, budget = FRAME_SAMPLE_SCALE, FRAME_SAMPLE_PIXEL_LIMIT
    elif faces <= FRAME_MEDIUM_SAMPLE_FACE_LIMIT:
        scale, budget = FRAME_MEDIUM_SAMPLE_SCALE, FRAME_MEDIUM_SAMPLE_PIXEL_LIMIT
    else:
        return size
    raster_size = tuple(round(n * scale) for n in size)
    if raster_size[0] * raster_size[1] > budget:
        return size
    return raster_size


def preview_sample_scale(scene, catalog_quality):
    if catalog_quality and visible_faces(scene) <= CATALOG_EXTRA_SAMPLE_FACE_LIMIT:
        return CATALOG_SAMPLE_SCALE
    return PREVIEW_SAMPLE_SCALE


def render_preview_set(scene, *, include_iso=False, catalog_quality=False):
    """Capture bounded orthographic PNGs using one shared actor graph and framing."""
    output_size = SEVEN_PREVIEW_SIZE if catalog_quality else PREVIEW_SIZE
    # Shared coverage sampling, with extra samples for the offline catalog.
    # A single render target/actor graph remains live for all views.
    raster_size = sampled_size(output_size, preview_sample_scale(scene, catalog_quality))
    with scene_renderer(scene, raster_size) as (target, ren, _, _):
        views = {}
        for name in PREVIEW_VIEWS_V24 if include_iso else PREVIEW_VIEWS:
            set_camera(ren, scene, name, {}, true_isometric=True)
            views[name] = capture(target, raster_size, output_size=output_size)
    if catalog_quality and sum(map(len, views.values())) > PREVIEW_WIRE_LIMIT:
        # Extremely textured/noisy images can exceed the bounded response.
        # Use one consistent legacy resolution for all views, preserving AA and
        # geometry instead of returning a partial set or truncating the PNG.
        for name, value in views.items():
            with Image.open(io.BytesIO(base64.b64decode(value))) as picture:
                reduced = picture.resize(PREVIEW_SIZE, Image.Resampling.BOX)
            buf = io.BytesIO()
            reduced.save(buf, "PNG", compress_level=4)
            views[name] = base64.b64encode(buf.getvalue()).decode()
    return views


def pixel_coordinates(x, y, width, height):
    """Top-left normalized raster coordinates to VTK's bottom-left pixels."""
    return min(width - 1, int(x * width)), height - 1 - min(height - 1, int(y * height))


def render(scene, opts):
    size = tuple(opts.get("viewport", (W, H)))
    with scene_renderer(scene, size) as (target, ren, owners, links):
        view = opts["view"]
        direction, right, up, span, center = set_camera(ren, scene, view, opts, fit_projected=True)
        points = opts.get("points", [])
        selected = opts.get("selected", "")
        hits = []
        for x, y in points:
            picker = vtk.vtkCellPicker()
            picker.SetTolerance(1e-6)
            px, py = pixel_coordinates(x, y, *size)
            if not (picker.Pick(px, py, 0, ren) and picker.GetActor() in owners):
                raise NoSurface
            selected = owners[picker.GetActor()]
            hits.append(np.array(picker.GetPickPosition()))
        if len(hits) == 2:
            return {"distance": round(float(np.linalg.norm(hits[1] - hits[0]) * 1000), 3)}

        # Picking and physical measurement above must use the requested native
        # viewport. Only the final returned PNGs are supersampled; the browser's
        # Canvas2D layers, camera, pixel dimensions and metadata do not change.
        # A two-point measurement returns before allocating an enlarged raster.
        raster_size = frame_sampled_size(scene, size)
        if raster_size != size:
            # Rounding the sample raster to integer pixels must not change
            # the projection at an odd-sized CSS viewport. Picking above used
            # the original raster and the returned PNG is resampled back to it.
            cam = ren.GetActiveCamera()
            cam.SetExplicitAspectRatio(size[0] / size[1])
            cam.SetUseExplicitAspectRatio(True)
            target.SetSize(*raster_size)

        result = {
            "view": view,
            "azimuth": float(np.degrees(np.arctan2(direction[0], direction[2]))),
            "elevation": float(np.clip(np.degrees(np.arcsin(direction[1])), -89.99, 89.99)),
            "image": capture(target, raster_size, output_size=size, compress_level=2),
            "span": span * 1000,
            "center": (center * 1000).tolist(),
            "right": right.tolist(),
            "up": up.tolist(),
            "selected": selected,
        }
        if hits and links[picker.GetActor()]:
            result["linkId"] = links[picker.GetActor()]
        if selected and selected in owners.values():
            if all(node == selected for node in owners.values()):
                # A single owner may have many articulated links. The full
                # render already is its layer; no other actor can contribute
                # to the background, so avoid two native Render() calls.
                blank = io.BytesIO()
                Image.new("RGBA", size, (0, 0, 0, 0)).save(blank, "PNG", compress_level=2)
                result["background"] = base64.b64encode(blank.getvalue()).decode()
                result["layer"] = result["image"]
                return result
            for obj, node in owners.items():
                obj.SetVisibility(node != selected)
            result["background"] = capture(target, raster_size, output_size=size, compress_level=2)
            for obj, node in owners.items():
                obj.SetVisibility(node == selected)
            result["layer"] = capture(target, raster_size, output_size=size, compress_level=2)
        return result
