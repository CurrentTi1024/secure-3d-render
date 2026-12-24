import json
import sys
import time
from pathlib import Path

import trimesh as tm
from solid_prism_edge_study import enc
from solid_prism_study import subtract

from workshop_render.errors import InvalidInput

out = Path(sys.argv[1])
mesh = tm.creation.icosphere(subdivisions=4, radius=1)
data = enc(mesh.vertices, mesh.faces)
t = time.perf_counter()
try:
    b, r = subtract(data, {"shape": "ellipse", "bbox": [0.54, 0.56, 0.63, 0.64]}, 400, False)
    row = {"case": f"sphere-{len(mesh.faces)}-offcenter-ellipse", "passed": True, **r}
except InvalidInput as ex:
    row = {
        "case": f"sphere-{len(mesh.faces)}-offcenter-ellipse",
        "rejected": True,
        "reason": str(ex),
        "elapsedSeconds": time.perf_counter() - t,
    }
(out / "medium-cap-report.json").write_text(json.dumps(row, indent=2), encoding="utf-8")
print(json.dumps(row), flush=True)
