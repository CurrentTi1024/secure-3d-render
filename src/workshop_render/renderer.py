"""One process, one GL context. Only RGBA rasters and approved scalar results leave this module."""

import base64
import io

import numpy as np
import vtk
from PIL import Image
from vtk.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray, vtk_to_numpy

from .geometry.glb import require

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


def render(scene, opts):
    global window
    if window is None:
        window = vtk.vtkRenderWindow()
        window.SetOffScreenRendering(1)
        window.SetMultiSamples(0)
        window.SetAlphaBitPlanes(1)
        window.SetSize(W, H)
    ren = vtk.vtkRenderer()
    ren.SetBackground(0, 0, 0)
    ren.SetBackgroundAlpha(0)
    window.AddRenderer(ren)
    try:
        owners = {}
        links = {}
        for name in scene.graph.nodes_geometry:
            mat, key = scene.graph[name]
            obj = actor(scene.geometry[key], mat)
            owners[obj] = name.rsplit("_", 1)[0]
            links[obj] = scene.metadata.get("links", {}).get(name)
            ren.AddActor(obj)
        view = opts["view"]
        if view == "orbit":
            yaw, pitch = np.radians([opts["azimuth"], opts["elevation"]])
            direction = np.array(
                [
                    np.sin(yaw) * np.cos(pitch),
                    np.sin(pitch),
                    np.cos(yaw) * np.cos(pitch),
                ]
            )
        else:
            direction = np.array(ANGLES[view], float)
        direction /= np.linalg.norm(direction)
        up = [0, 0, -1] if view in ("top", "bottom") else [0, 1, 0]
        right = np.cross(up, direction)
        right /= np.linalg.norm(right)
        up = np.cross(direction, right)
        span = opts.get("span", 0) / 1000 or max(
            float(np.linalg.norm(scene.extents)) * 1.12, 0.01
        )
        center = (
            np.array(opts["center"]) / 1000 if opts.get("span") else scene.bounds.mean(axis=0)
        )
        cam = ren.GetActiveCamera()
        cam.ParallelProjectionOn()
        cam.SetParallelScale(span / 2)
        cam.SetFocalPoint(*center)
        cam.SetPosition(
            *(
                center
                + direction
                * max(10, np.linalg.norm(scene.extents) * 3 + np.linalg.norm(center))
            )
        )
        cam.SetViewUp(*up)
        ren.ResetCameraClippingRange()
        points = opts.get("points", [])
        selected = opts.get("selected", "")
        hits = []
        for x, y in points:
            picker = vtk.vtkCellPicker()
            picker.SetTolerance(1e-6)
            require(
                picker.Pick(x * W, H - y * H, 0, ren) and picker.GetActor() in owners,
                "No surface",
            )
            selected = owners[picker.GetActor()]
            hits.append(np.array(picker.GetPickPosition()))
        if len(hits) == 2:
            return {"distance": round(float(np.linalg.norm(hits[1] - hits[0]) * 1000), 3)}

        def capture():
            window.Render()
            snap = vtk.vtkWindowToImageFilter()
            snap.SetInput(window)
            snap.ReadFrontBufferOff()
            snap.SetInputBufferTypeToRGBA()
            snap.ShouldRerenderOff()
            snap.Update()
            arr = vtk_to_numpy(snap.GetOutput().GetPointData().GetScalars()).reshape(H, W, 4)
            buf = io.BytesIO()
            Image.fromarray(arr[::-1]).save(buf, "PNG", compress_level=2)
            return base64.b64encode(buf.getvalue()).decode()

        result = {
            "view": view,
            "azimuth": float(np.degrees(np.arctan2(direction[0], direction[2]))),
            "elevation": float(np.clip(np.degrees(np.arcsin(direction[1])), -89.99, 89.99)),
            "image": capture(),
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
            result["background"] = capture()
            for obj, node in owners.items():
                obj.SetVisibility(node == selected)
            result["layer"] = capture()
        return result
    finally:
        window.RemoveRenderer(ren)
        ren.RemoveAllViewProps()
