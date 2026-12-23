"""Feature-gated private GLB surface window contract and bounded child runner."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from .errors import InvalidInput
from .geometry.glb import MAX_BYTES, require
from .protocol import vector

ACTIONS = frozenset({"surface-cut-capability", "surface-cut-preview", "surface-cut-derive"})
ALGORITHM = "surface-window-v1"
VIEWS = frozenset({"front","back","left","right","top","bottom","iso"})
SHA = re.compile(r"[0-9a-f]{64}\Z")
MAX_PNG = 3 * 1024**2
MAX_PNG_PAIR = 7 * 1024**2 // 2
MAX_METADATA = 4096
MAX_TEXTURE_PIXELS = 4_000_000
MAX_FACES = 10_000 # integration cap; dense research remains separate
HARD_TIMEOUT_S = 25


def enabled():
    # Native child's resource limits must be available. Explicit opt-in only.
    return os.getenv("GLB_SURFACE_EDIT") == "1" and sys.platform == "linux"


def validate(opts, action):
    require(type(opts) is dict, "Invalid surface cut options")
    if action=="surface-cut-capability":
        require(set(opts)=={"algorithm","sourceSha256"} and opts.get("algorithm")==ALGORITHM,
                "Invalid surface cut options")
        require(type(opts["sourceSha256"]) is str and SHA.fullmatch(opts["sourceSha256"]),
                "Invalid surface cut digest")
        return
    common = {"algorithm","sourceSha256","cutterMinM","cutterMaxM"}
    fields = common | ({"view"} if action=="surface-cut-preview" else {"expectedDerivedSha256"})
    require(set(opts)==fields and opts.get("algorithm")==ALGORITHM,"Invalid surface cut options")
    for key in ("sourceSha256",) if action=="surface-cut-preview" else ("sourceSha256","expectedDerivedSha256"):
        require(type(opts[key]) is str and SHA.fullmatch(opts[key]),"Invalid surface cut digest")
    lo,hi=opts["cutterMinM"],opts["cutterMaxM"]
    require(vector(lo,3,-20,20) and vector(hi,3,-20,20)
            and all(b-a>=0.0001 for a,b in zip(lo,hi)), "Invalid surface cut box")
    if action=="surface-cut-preview":
        require(type(opts["view"]) is str and opts["view"] in VIEWS,"Invalid surface review view")


class SurfaceChildUnavailable(RuntimeError):
    """Child computation timeout/infrastructure failure; no derivative delivered."""


def _read_bounded(path, limit):
    if not path.is_file() or not 0 < path.stat().st_size <= limit:
        raise SurfaceChildUnavailable("Missing or oversized surface child result")
    with path.open("rb") as f:
        value=f.read(limit+1)
    if not 0 < len(value)<=limit:
        raise SurfaceChildUnavailable("Oversized surface child result")
    return value


def _validate_png(png):
    from PIL import Image
    if not png.startswith(b"\x89PNG\r\n\x1a\n"):
        raise SurfaceChildUnavailable("Invalid surface preview PNG")
    try:
        with Image.open(io.BytesIO(png), formats=["PNG"]) as image:
            if image.format!="PNG" or image.size!=(1000,700):
                raise SurfaceChildUnavailable("Invalid surface preview PNG dimensions")
            image.verify()
    except (ValueError,OSError,SyntaxError) as exc:
        raise SurfaceChildUnavailable("Invalid surface preview PNG") from exc

def compute_private(action, opts, payloads):
    """Never persists draft derivatives; only authenticated API calls can receive bytes."""
    from starlette.responses import Response

    require(enabled(),"Surface cutting unavailable")
    validate(opts,action)
    require(set(payloads)=={"file"},"Expected exactly one GLB file")
    data=payloads["file"]
    require(type(data) is bytes and 0<len(data)<=MAX_BYTES,"Invalid GLB file size")
    require(hashlib.sha256(data).hexdigest()==opts["sourceSha256"],"Source digest mismatch")
    with tempfile.TemporaryDirectory(prefix="workshop-surface-") as d:
        work=Path(d)
        (work/"source.glb").write_bytes(data)
        (work/"options.json").write_text(json.dumps(opts,allow_nan=False),encoding="utf-8")
        # Child does not inherit bearer tokens, cloud credentials or proxy variables.
        env={k:os.environ[k] for k in ("PATH","LD_LIBRARY_PATH","LANG","LC_ALL")
             if k in os.environ}
        env.update(OPENBLAS_NUM_THREADS="1",OMP_NUM_THREADS="1",MKL_NUM_THREADS="1",
                   LP_NUM_THREADS="1",VTK_SMP_MAX_THREADS="1",PYTHONDONTWRITEBYTECODE="1",
                   RENDER_DEVICE="cpu",HOME=d,TMPDIR=d,XDG_CACHE_HOME=d)
        src=str(Path(__file__).resolve().parents[1])
        env["PYTHONPATH"]=src
        try:
            child=subprocess.run([sys.executable,"-m","workshop_render.surface_edit_worker",action,d],
                                 env=env,cwd=d,close_fds=True,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL,timeout=HARD_TIMEOUT_S,check=False)
        except (subprocess.TimeoutExpired,OSError) as exc:
            # subprocess.run kills and waits on timeout; directory cleanup runs.
            raise SurfaceChildUnavailable("Surface cut worker timed out or unavailable") from exc
        if child.returncode==2:
            raise InvalidInput("Unsupported surface edit or cut removes no positive area")
        if child.returncode==3:
            raise InvalidInput("Surface preview PNG pair exceeds limit")
        if child.returncode!=0:
            raise SurfaceChildUnavailable("Surface cut worker unavailable")

        try:
            meta=json.loads(_read_bounded(work/"metadata.json",MAX_METADATA))
        except (ValueError,TypeError) as exc:
            raise SurfaceChildUnavailable("Invalid surface child metadata") from exc
        if action=="surface-cut-capability":
            if (type(meta) is not dict or set(meta)!={"sourceSha256","algorithm","sourceFaces","boundsMinM","boundsMaxM"}
                    or meta["sourceSha256"]!=opts["sourceSha256"] or meta["algorithm"]!=ALGORITHM
                    or type(meta["sourceFaces"]) is not int or not 0<meta["sourceFaces"]<=MAX_FACES
                    or not vector(meta["boundsMinM"],3,-20,20) or not vector(meta["boundsMaxM"],3,-20,20)
                    or not all(b-a>=0.0001 for a,b in zip(meta["boundsMinM"],meta["boundsMaxM"]))):
                raise SurfaceChildUnavailable("Invalid surface capability metadata")
            return meta
        result=_read_bounded(work/"derived.glb",MAX_BYTES)
        digest=hashlib.sha256(result).hexdigest()
        if (type(meta) is not dict or set(meta)!={"sourceSha256","derivedSha256","sourceFaces",
                "resultFaces","anchorCompensationM"} or meta["sourceSha256"]!=opts["sourceSha256"]
                or meta["derivedSha256"]!=digest or type(meta["sourceFaces"]) is not int
                or not 0<meta["sourceFaces"]<=MAX_FACES or type(meta["resultFaces"]) is not int
                or not 0<meta["resultFaces"]<=100_000
                or not vector(meta["anchorCompensationM"],3,-40,40)):
            raise SurfaceChildUnavailable("Invalid surface child metadata")
        if action=="surface-cut-derive":
            require(digest==opts["expectedDerivedSha256"],"Preview digest changed; preview again")
            return Response(result,media_type="model/gltf-binary",headers={
                "X-GLB-SHA256":digest,"X-GLB-Source-SHA256":opts["sourceSha256"],
                "Cache-Control":"private, no-store",
            })
        png=_read_bounded(work/"preview.png",MAX_PNG)
        source_png=_read_bounded(work/"source-preview.png",MAX_PNG)
        if len(png)+len(source_png)>MAX_PNG_PAIR:
            raise InvalidInput("Surface preview PNG pair exceeds limit")
        _validate_png(png)
        _validate_png(source_png)
        return {**meta,"algorithm":ALGORITHM,"view":opts["view"],
                "cutterMinM":opts["cutterMinM"],"cutterMaxM":opts["cutterMaxM"],
                "previewPng":base64.b64encode(png).decode("ascii"),
                "sourcePreviewPng":base64.b64encode(source_png).decode("ascii")}
