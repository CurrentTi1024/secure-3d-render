"""Optional, display-only GLB for transient interaction frames."""

import base64
import logging

import numpy as np
import vtk
from PIL import Image
from vtk.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray, vtk_to_numpy

from .glb import binary, read

MIN_FACES = 4096
MAX_TEXTURE = 512


def reduced_faces(mesh, target_faces=None):
    """Return only retained source vertex indices; never mutate the source mesh."""
    if len(mesh.faces) < MIN_FACES or mesh.visual.kind == "face":
        return
    if target_faces is None:
        target_faces = max(1, len(mesh.faces) // 4)
    if len(mesh.faces) <= target_faces:
        return
    vertices = np.asarray(mesh.vertices)
    faces = np.asarray(mesh.faces)
    if faces.min() < 0 or faces.max() >= len(vertices) or not np.isfinite(vertices).all():
        raise ValueError("Invalid mesh")
    attrs = [vertices]
    if mesh.visual.kind == "texture" and mesh.visual.uv is not None:
        attrs.append(mesh.visual.uv)
    if mesh.visual.kind == "vertex":
        attrs.append(mesh.visual.vertex_colors)
    _, ids, mapping = np.unique(
        np.column_stack(attrs), axis=0, return_index=True, return_inverse=True
    )
    triangles = mapping.reshape(-1)[faces]
    if (triangles == np.roll(triangles, 1, axis=1)).any():
        return
    points = vtk.vtkPoints()
    points.SetData(numpy_to_vtk(vertices[ids], deep=True))
    cells = vtk.vtkCellArray()
    cells.SetData(3, numpy_to_vtkIdTypeArray(triangles.astype(np.int64).ravel(), deep=True))
    poly = vtk.vtkPolyData()
    poly.SetPoints(points)
    poly.SetPolys(cells)
    poly.GetPointData().SetScalars(numpy_to_vtk(ids.astype(np.int64), deep=True))
    dec = vtk.vtkDecimatePro()
    dec.SetInputData(poly)
    dec.SetTargetReduction(1 - target_faces / len(mesh.faces))
    dec.PreserveTopologyOn()
    dec.BoundaryVertexDeletionOff()
    dec.SplittingOff()
    dec.SetFeatureAngle(45)
    dec.SetMaximumError(0.002)
    dec.Update()
    out = dec.GetOutput()
    if not 0 < out.GetNumberOfPolys() < len(faces):
        return
    keep = vtk_to_numpy(out.GetPointData().GetScalars())
    reduced = vtk_to_numpy(out.GetPolys().GetConnectivityArray()).reshape(-1, 3)
    if np.any(keep < 0) or np.any(keep >= len(vertices)):
        return
    return keep[reduced].copy()


def simplify(mesh, target_faces=None):
    """Keep original vertex attributes. Weld triangle soup only across identical attributes."""
    faces = reduced_faces(mesh, target_faces)
    if faces is not None:
        mesh.faces = faces
        mesh.remove_unreferenced_vertices()


def shrink(mesh):
    if mesh.visual.kind != "texture":
        return False
    material = mesh.visual.material
    changed = False
    for key in (
        "baseColorTexture",
        "image",
        "normalTexture",
        "emissiveTexture",
        "occlusionTexture",
        "metallicRoughnessTexture",
    ):
        tex = getattr(material, key, None)
        if tex is not None and max(tex.size) > MAX_TEXTURE:
            small = tex.copy()
            small.thumbnail((MAX_TEXTURE, MAX_TEXTURE), Image.Resampling.LANCZOS)
            setattr(material, key, small)
            changed = True
    return changed


def count(scene):
    return sum(len(scene.geometry[scene.graph[n][1]].faces) for n in scene.graph.nodes_geometry)


def build(scene, original_size):
    before = count(scene)
    if before < MIN_FACES and not any(
        m.visual.kind == "texture" for m in scene.geometry.values()
    ):
        return {}
    proxy = scene.copy()
    changed = False
    for mesh in proxy.geometry.values():
        changed |= shrink(mesh)
        simplify(mesh)
    after = count(proxy)
    if not changed and after == before:
        return {}
    data = binary(proxy)
    if len(data) >= original_size:
        return {}
    checked = read(data)
    if count(checked) != after or not np.allclose(
        proxy.bounds, scene.bounds, rtol=0, atol=max(scene.extents) * 0.005
    ):
        return {}
    return {
        "proxy": base64.b64encode(data).decode("ascii"),
        "originalFaces": before,
        "proxyFaces": after,
    }


def optional_proxy(scene, original_size):
    try:
        return build(scene, original_size)
    except Exception:
        logging.getLogger(__name__).exception("Skipping optional interaction GLB")
        return {}
