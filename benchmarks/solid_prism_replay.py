import hashlib
import sys
from pathlib import Path

from solid_prism_study import SELECTS, subtract

out = Path(sys.argv[1])
data = (out / "source.glb").read_bytes()
b, r = subtract(data, SELECTS["ellipse"], 200.0, False)
expected = (out / "ellipse-shallow.glb").read_bytes()
assert b == expected
print(hashlib.sha256(b).hexdigest())
