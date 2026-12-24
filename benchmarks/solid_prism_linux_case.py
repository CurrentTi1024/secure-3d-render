import hashlib
import json
import pathlib
import resource
import sys
import time

import trimesh as tm
from solid_prism_edge_study import enc
from solid_prism_study import SELECTS, source_manifold, subtract, textured_cabinet

from workshop_render.errors import InvalidInput


def readcg(name):
    return pathlib.Path("/sys/fs/cgroup", name).read_text().strip()


resource.setrlimit(resource.RLIMIT_CPU, (16, 17))
case = sys.argv[1]
start = time.monotonic()
expected = "success"
if case.startswith("cabinet-"):
    data = (
        pathlib.Path("/exact-source.glb").read_bytes()
        if case.endswith("-replay")
        else textured_cabinet(two_materials=True)
    )
    shape = case.split("-")[1]
    selection = SELECTS[shape]
    depth = 200.0
    through = False
elif case.startswith("sphere-"):
    sub = int(case.split("-")[1])
    mesh = tm.creation.icosphere(subdivisions=sub, radius=1)
    data = enc(mesh.vertices, mesh.faces)
    selection = {"shape": "ellipse", "bbox": [0.54, 0.56, 0.63, 0.64]}
    depth = 400.0
    through = False
else:
    b = tm.creation.box()
    data = enc(b.vertices, b.faces[:-1])
    expected = "reject"
sha = hashlib.sha256(data).hexdigest()
try:
    if expected == "reject":
        source_manifold(data)
        raise AssertionError("invalid source accepted")
    result, row = subtract(data, selection, depth, through)
    assert hashlib.sha256(data).hexdigest() == sha
    assert row["wallFaces"] > 0 and row["materialPreserved"] and row["imageShaPreserved"]
    assert abs(row["sourceVolumeM3"] - row["removedM3"] - row["resultVolumeM3"]) < 1e-6
    if case.startswith("cabinet-"):
        assert abs(row["profileAreaM2"] * depth / 1000 - row["removedM3"]) < 2e-7
    row["outcome"] = "success"
except InvalidInput as exc:
    row = {"outcome": "rejected", "reason": str(exc)}
    if expected == "success":
        row["unexpected"] = True
row.update(
    case=case,
    sourceSha256=sha,
    wallSeconds=time.monotonic() - start,
    processPeakRSSKiB=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    cgroupPeakBytes=int(readcg("memory.peak")),
    cgroupEvents=readcg("memory.events"),
    cpuStat=readcg("cpu.stat"),
    manifoldVersions="3.5.4",
    python=sys.version.split()[0],
)
print(json.dumps(row), flush=True)
if row.get("unexpected"):
    sys.exit(2)
