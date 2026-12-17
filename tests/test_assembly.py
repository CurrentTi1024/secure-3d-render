import numpy as np
import pytest

from workshop_render.geometry.assembly import assemble
from workshop_render.geometry.glb import binary, posed, read
from workshop_render.geometry.urdf import articulate
from workshop_render.samples import fixture

ROBOT = b"""<robot name="synthetic">
<link name="base"><visual><geometry><box size=".1 .04 .06"/></geometry></visual></link>
<link name="wrist"/><link name="flange"/><link name="left"/><link name="right"/>
<joint name="J2" type="revolute"><parent link="base"/><child link="wrist"/>
<axis xyz="0 0 1"/><limit lower="-2" upper="2"/></joint>
<joint name="mount" type="fixed"><parent link="wrist"/><child link="flange"/>
<origin xyz=".1 0 0"/></joint>
<joint name="grip" type="prismatic"><parent link="wrist"/><child link="left"/>
<limit lower="0" upper=".05"/></joint>
<joint name="passive" type="prismatic"><parent link="wrist"/><child link="right"/>
<limit lower="-.05" upper="0"/><mimic joint="grip" multiplier="-1"/></joint>
</robot>"""


def test_mixed_scene():
    base = {"id": "a", "asset": "robot", "position": [0] * 3, "rotation": [0] * 3}
    tool = dict(base, id="tool", asset="block", parentId="a", linkId="flange")
    block = read(fixture("block"))
    nodes = [
        tool,
        dict(base, joints={"J2": np.pi / 2}, scale=[1.5, 4 / 3, 1]),
        dict(base, id="b"),
    ]
    pieces = assemble(nodes, {"robot": ROBOT, "block": block})
    ((_, first), (_, second), (mounted, last)) = pieces
    assert first.extents * 1000 == pytest.approx([150, 80, 40])
    assert second.extents * 1000 == pytest.approx([100, 60, 40])
    assert mounted["world"][:3, 3] == pytest.approx([0, 0, -0.15])
    assert last.extents == pytest.approx(block.extents)
    assert read(binary(posed(pieces))).extents == pytest.approx(posed(pieces).extents)
    with pytest.raises(ValueError):
        assemble([dict(tool, parentId="tool")], {"block": block})


def test_branch_and_limits():
    _, frames, controls = articulate(ROBOT, {"grip": 0.025})
    assert len(controls) == 2
    assert frames["left"][0, 3] == pytest.approx(0.025)
    assert frames["right"][0, 3] == pytest.approx(-0.025)
    for values in ({"mount": 0}, {"passive": 0}, {"grip": 0.1}, {"J2": 3}, {"unknown": 0}):
        with pytest.raises(ValueError):
            articulate(ROBOT, values)
