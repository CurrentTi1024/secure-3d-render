"""Synthetic millimetre reference objects. No customer geometry."""

import itertools

import numpy as np
import trimesh as tm

from .geometry.glb import binary


def fixture(name):
    scene = tm.Scene()
    steel = "#8ca3b8"
    dark = "#25384c"
    light = "#d5e2ee"
    amber = "#f49c33"

    def add(m, center, color, angle=0):
        m.apply_transform(tm.transformations.rotation_matrix(angle, [0, 0, 1]))
        m.apply_translation(center)
        m.apply_scale(0.001)
        m.visual.vertex_colors = [*bytes.fromhex(color[1:]), 255]
        scene.add_geometry(m)

    def box(d, c, col=steel, angle=0):
        add(tm.creation.box(extents=d), c, col, angle)

    def wheel(radius, length, c, col, vertical=False):
        m = tm.creation.cylinder(radius=radius, height=length, sections=48)
        if vertical:
            m.apply_transform(tm.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]))
        add(m, c, col)

    if name == "chamber":
        box([1100, 80, 730], [0, 40, 0], dark)
        box([1080, 460, 700], [0, 310, 0], light)
        for i in (-260, 260):
            box([490, 398, 16], [i, 310, 354], steel)
            box([90, 18, 22], [i, 457, 369], dark)
        box([1110, 50, 740], [0, 560, 0], dark)
        for x in (-495, 495):
            for z in (-315, 315):
                box([58, 720, 58], [x, 935, z], steel)
        box([1090, 100, 720], [0, 1330, 0], light)
        box([930, 630, 34], [0, 930, -329], dark)
        box([540, 54, 390], [0, 612, 0], steel)
        box([300, 78, 255], [0, 678, 0], amber)
        for x in range(-380, 130, 56):
            box([30, 34, 14], [x, 1330, 363], dark)
        box([110, 20, 12], [390, 1330, 363], "#18ab98")
    elif name == "arm":
        wheel(190, 65, [0, 32.5, 0], dark, True)
        wheel(145, 145, [0, 130, 0], amber, True)
        joints = [(0, 235), (-155, 685), (280, 855)]
        for (x, y), (u, v) in itertools.pairwise(joints):
            box(
                [np.hypot(u - x, v - y), 129, 146],
                [(u + x) / 2, (y + v) / 2, 0],
                amber,
                np.arctan2(v - y, u - x),
            )
        for i, (x, y) in enumerate(joints):
            r = 108 - 13 * i
            wheel(r, 182, [x, y, 0], amber)
            wheel(r * 0.74, 200, [x, y, 0], dark)
            wheel(r * 0.48, 208, [x, y, 0], steel)
        box([142, 92, 99], [364, 855, 0], dark)
        for z in (-47, 47):
            box([89, 35, 20], [470, 855, z], light)
    else:
        box([1000, 500, 250], [0, 250, 0], steel)
    return binary(scene)
