"""One process, one GL context. Only RGBA rasters and approved scalar results leave this module."""

import base64
import io
import threading
from contextlib import contextmanager

import numpy as np
import vtk
from PIL import Image
from vtk.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray, vtk_to_numpy

from .errors import NoSurface
from .geometry.glb import require, require_triangle_mesh

W, H = 1000, 700
ANGLES = {
    "front": (0, 0, 1),
    "right": (1, 0, 0),
    "left": (-1, 0, 0),
    "back": (0, 0, -1),
    "top": (0, 1, 0),
    "bottom": (0, -1, 0),
    "iso": (1, 0.7, 1.4),
}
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
    if view == "orbit":
        yaw, pitch = np.radians([opts["azimuth"], opts["elevation"]])
        direction = np.array(
            [np.sin(yaw) * np.cos(pitch), np.sin(pitch), np.cos(yaw) * np.cos(pitch)]
        )
    elif view == "iso" and true_isometric:
        # The result preview uses equal-axis foreshortening. Leave the existing
        # interactive editor's historical oblique preset unchanged.
        direction = np.ones(3, dtype=float)
    else:
        direction = np.array(ANGLES[view], float)
    direction /= np.linalg.norm(direction)
    up = [0, 0, -1] if view in ("top", "bottom") else [0, 1, 0]
    right = np.cross(up, direction)
    right /= np.linalg.norm(right)
    up = np.cross(direction, right)
    bounds = scene.metadata.get("authoritative_bounds")
    if bounds is None:
        bounds = scene.bounds
    extent = bounds[1] - bounds[0]
    span = opts.get("span", 0) / 1000 or max(
        float(np.linalg.norm(extent)) * 1.12, 0.01
    )
    center = (
        np.array(opts["center"]) / 1000 if opts.get("span") else bounds.mean(axis=0)
    )
    # All returned cameras must also be valid replay requests.
    require(np.isfinite(center).all() and np.abs(center).max() <= 10_000
            and .00001 <= span <= 10_000, "Camera exceeds replayable bounds")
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


def capture(target, size):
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
    Image.fromarray(arr[::-1]).save(buf, "PNG", compress_level=2)
    return base64.b64encode(buf.getvalue()).decode()


def render_preview_set(scene, *, include_iso=False):
    """Capture bounded orthographic PNGs using one shared actor graph and framing."""
    with scene_renderer(scene, PREVIEW_SIZE) as (target, ren, _, _):
        views = {}
        for name in PREVIEW_VIEWS_V24 if include_iso else PREVIEW_VIEWS:
            set_camera(ren, scene, name, {}, true_isometric=True)
            views[name] = capture(target, PREVIEW_SIZE)
        return views


def pixel_coordinates(x, y, width, height):
    """Top-left normalized raster coordinates to VTK's bottom-left pixels."""
    return min(width - 1, int(x * width)), height - 1 - min(height - 1, int(y * height))


def render(scene, opts):
    size = (W, H)
    with scene_renderer(scene, size) as (target, ren, owners, links):
        view = opts["view"]
        direction, right, up, span, center = set_camera(ren, scene, view, opts)
        points = opts.get("points", [])
        selected = opts.get("selected", "")
        hits = []
        for x, y in points:
            picker = vtk.vtkCellPicker()
            picker.SetTolerance(1e-6)
            px, py = pixel_coordinates(x, y, W, H)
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
