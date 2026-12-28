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
    normals = vtk.vtkPolyDataNormals()
    normals.SetInputData(poly)
    normals.SetFeatureAngle(45)
    mapper = vtk.vtkPolyDataMapper()
    mapper.SetInputConnection(normals.GetOutputPort())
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
    v = mesh.visual
    if v.kind == "texture":
        material = v.material
        tex = getattr(material, "baseColorTexture", None)
        if tex is None:
            tex = getattr(material, "image", None)
        if tex is not None and v.uv is not None:
            pixels = np.array(tex.convert("RGB"))
            img = vtk.vtkImageData()
            img.SetDimensions(tex.width, tex.height, 1)
            img.GetPointData().SetScalars(
                numpy_to_vtk(np.ascontiguousarray(pixels[::-1]).reshape(-1, 3), deep=True)
            )
            texture = vtk.vtkTexture()
            texture.SetInputData(img)
            texture.InterpolateOn()
            obj.SetTexture(texture)
            poly.GetPointData().SetTCoords(numpy_to_vtk(np.ascontiguousarray(v.uv), deep=True))
        else:
            prop.SetColor(*(np.asarray(material.main_color[:3]) / 255))
    elif v.kind in ("vertex", "face"):
        colors = numpy_to_vtk(
            np.ascontiguousarray(v.vertex_colors[:, :3], dtype=np.uint8), deep=True
        )
        poly.GetPointData().SetScalars(colors)
        mapper.SetColorModeToDirectScalars()
    else:
        prop.SetColor(0.61, 0.69, 0.78)
    return obj


PREVIEW_SIZE = (512, 360)
SEVEN_PREVIEW_SIZE = (768, 540)
PREVIEW_WIRE_LIMIT = 7 * 1024**2  # Leave headroom under the 8 MiB response limit.
PREVIEW_VIEWS = ("front", "back", "left", "right", "top", "bottom")
PREVIEW_VIEWS_V24 = (*PREVIEW_VIEWS, "iso")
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
        yield target, ren, owners, links
    finally:
        target.RemoveRenderer(ren)
        ren.RemoveAllViewProps()


def set_camera(ren, scene, view, opts, *, true_isometric=False):
    bounds = scene.metadata.get("authoritative_bounds")
    if bounds is None:
        bounds = scene.bounds
    direction, right, up, span, center = camera_frame(
        bounds, view, opts, true_isometric=true_isometric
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


def capture(target, size, *, output_size=None):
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
    picture.save(buf, "PNG", compress_level=4 if output_size else 2)
    return base64.b64encode(buf.getvalue()).decode()


def render_preview_set(scene, *, include_iso=False, catalog_quality=False):
    """Capture bounded orthographic PNGs using one shared actor graph and framing."""
    output_size = SEVEN_PREVIEW_SIZE if catalog_quality else PREVIEW_SIZE
    # Supersample only offline previews. Keep interactive frame and pick dimensions
    # unchanged. A single render target/actor graph remains live for all views.
    raster_size = tuple(2 * n for n in output_size)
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
                reduced = picture.resize(PREVIEW_SIZE, Image.Resampling.LANCZOS)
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
        direction, right, up, span, center = set_camera(ren, scene, view, opts)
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

        result = {
            "view": view,
            "azimuth": float(np.degrees(np.arctan2(direction[0], direction[2]))),
            "elevation": float(np.clip(np.degrees(np.arcsin(direction[1])), -89.99, 89.99)),
            "image": capture(target, size),
            "span": span * 1000,
            "center": (center * 1000).tolist(),
            "right": right.tolist(),
            "up": up.tolist(),
            "selected": selected,
        }
        if hits and links[picker.GetActor()]:
            result["linkId"] = links[picker.GetActor()]
        if selected and selected in owners.values():
            for obj, node in owners.items():
                obj.SetVisibility(node != selected)
            result["background"] = capture(target, size)
            for obj, node in owners.items():
                obj.SetVisibility(node == selected)
            result["layer"] = capture(target, size)
        return result
