"""Feature-gated private GLB surface window contract and bounded child runner."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import stat
import struct
import subprocess
import sys
import tempfile
import zlib
from contextlib import ExitStack
from dataclasses import dataclass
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
HARD_TIMEOUT_S = 25


@dataclass(frozen=True)
class SurfaceLimits:
    source_faces: int
    result_faces: int
    boundary_faces: int


# Request input cannot select or increase this server-side profile.
PROFILES = {
    "standard": SurfaceLimits(10_000, 100_000, 25_000),
    "dense-100k": SurfaceLimits(100_000, 150_000, 4_000),
}


def profile_name():
    return os.getenv("GLB_SURFACE_EDIT_PROFILE", "standard")


def profile_limits():
    name = profile_name()
    require(name in PROFILES, "Unknown surface edit server profile")
    return PROFILES[name]


def enabled():
    # Native child's resource limits must be available. Explicit opt-in only.
    return (os.getenv("GLB_SURFACE_EDIT") == "1" and sys.platform == "linux"
            and profile_name() in PROFILES)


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


def _read_bounded(path, limit, *, directory_fd=None):
    # Pin the original directory before launch; reject symlinks, hard links,
    # FIFOs and nonregular files. This is not an OS sandbox for a same-UID child.
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_CLOEXEC", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        if directory_fd is None and path.is_symlink():
            raise SurfaceChildUnavailable("Unsafe surface child result")
        name = path.name if directory_fd is not None else path
        with os.fdopen(os.open(name, flags, dir_fd=directory_fd), "rb") as f:
            info = os.fstat(f.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or not 0 < info.st_size <= limit):
                raise SurfaceChildUnavailable("Unsafe or oversized surface child result")
            value = f.read(limit+1)
            if len(value) != info.st_size or not 0 < len(value) <= limit:
                raise SurfaceChildUnavailable("Truncated or oversized surface child result")
            return value
    except OSError as exc:
        raise SurfaceChildUnavailable("Missing or unsafe surface child result") from exc


def _validate_png(png):
    """Accept only bounded renderer PNG raster, not metadata or trailing bytes."""
    def invalid():
        return SurfaceChildUnavailable("Invalid surface preview PNG")

    if not png.startswith(b"\x89PNG\r\n\x1a\n"):
        raise invalid()
    cursor = 8
    header = None
    compressed = []
    ended = False
    while cursor + 12 <= len(png):
        count, name = struct.unpack_from(">I4s", png, cursor)
        start, end = cursor + 8, cursor + 8 + count
        if end + 4 > len(png):
            raise invalid()
        payload = png[start:end]
        if zlib.crc32(name + payload) != struct.unpack_from(">I", png, end)[0]:
            raise invalid()
        cursor = end + 4
        if header is None and name == b"IHDR" and count == 13:
            width, height, depth, color, compression, filtering, interlace = struct.unpack(
                ">IIBBBBB", payload
            )
            if ((width, height, depth, compression, filtering, interlace)
                    != (1000, 700, 8, 0, 0, 0) or color not in (2, 6)):
                raise invalid()
            header = 3 if color == 2 else 4
        elif header is not None and name == b"IDAT" and count:
            if len(compressed) >= 128:
                raise invalid()
            compressed.append(payload)
        elif header is not None and compressed and name == b"IEND" and count == 0:
            ended = True
            break
        else:
            raise invalid()
    if not ended or cursor != len(png):
        raise invalid()
    row_bytes = 1000 * header + 1
    expected = row_bytes * 700
    try:
        decoder = zlib.decompressobj()
        decoded = decoder.decompress(b"".join(compressed), expected + 1)
    except zlib.error as exc:
        raise invalid() from exc
    if (len(decoded) != expected or not decoder.eof or decoder.unused_data
            or decoder.unconsumed_tail or any(x > 4 for x in decoded[::row_bytes])):
        raise invalid()


def compute_private(action, opts, payloads):
    """Never persists draft derivatives; only authenticated API calls can receive bytes."""
    from starlette.responses import Response

    require(enabled(),"Surface cutting unavailable")
    validate(opts,action)
    selected_profile = profile_name()
    limits = profile_limits()
    require(set(payloads)=={"file"},"Expected exactly one GLB file")
    data=payloads["file"]
    require(type(data) is bytes and 0<len(data)<=MAX_BYTES,"Invalid GLB file size")
    require(hashlib.sha256(data).hexdigest()==opts["sourceSha256"],"Source digest mismatch")
    with tempfile.TemporaryDirectory(prefix="workshop-surface-") as d, ExitStack() as stack:
        work=Path(d)
        directory_fd = None
        if sys.platform == "linux":
            directory_fd = os.open(work, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            stack.callback(os.close, directory_fd)

        def output(name, limit):
            return _read_bounded(work / name, limit, directory_fd=directory_fd)
        (work/"source.glb").write_bytes(data)
        (work/"options.json").write_text(json.dumps(opts,allow_nan=False),encoding="utf-8")
        # Child does not inherit bearer tokens, cloud credentials or proxy variables.
        env={k:os.environ[k] for k in ("PATH","LD_LIBRARY_PATH","LANG","LC_ALL")
             if k in os.environ}
        env.update(OPENBLAS_NUM_THREADS="1",OMP_NUM_THREADS="1",MKL_NUM_THREADS="1",
                   LP_NUM_THREADS="1",VTK_SMP_MAX_THREADS="1",PYTHONDONTWRITEBYTECODE="1",
                   RENDER_DEVICE="cpu",HOME=d,TMPDIR=d,XDG_CACHE_HOME=d,
                   GLB_SURFACE_EDIT_PROFILE=selected_profile)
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
            meta=json.loads(output("metadata.json",MAX_METADATA))
        except (ValueError,TypeError) as exc:
            raise SurfaceChildUnavailable("Invalid surface child metadata") from exc
        if action=="surface-cut-capability":
            if (type(meta) is not dict or set(meta)!={"sourceSha256","algorithm","sourceFaces","boundsMinM","boundsMaxM"}
                    or meta["sourceSha256"]!=opts["sourceSha256"] or meta["algorithm"]!=ALGORITHM
                    or type(meta["sourceFaces"]) is not int or not 0<meta["sourceFaces"]<=limits.source_faces
                    or not vector(meta["boundsMinM"],3,-20,20) or not vector(meta["boundsMaxM"],3,-20,20)
                    or not all(b-a>=0.0001 for a,b in zip(meta["boundsMinM"],meta["boundsMaxM"]))):
                raise SurfaceChildUnavailable("Invalid surface capability metadata")
            return meta
        result=output("derived.glb",MAX_BYTES)
        digest=hashlib.sha256(result).hexdigest()
        if (type(meta) is not dict or set(meta)!={"sourceSha256","derivedSha256","sourceFaces",
                "resultFaces","anchorCompensationM"} or meta["sourceSha256"]!=opts["sourceSha256"]
                or meta["derivedSha256"]!=digest or type(meta["sourceFaces"]) is not int
                or not 0<meta["sourceFaces"]<=limits.source_faces or type(meta["resultFaces"]) is not int
                or not 0<meta["resultFaces"]<=limits.result_faces
                or not vector(meta["anchorCompensationM"],3,-40,40)):
            raise SurfaceChildUnavailable("Invalid surface child metadata")
        if action=="surface-cut-derive":
            require(digest==opts["expectedDerivedSha256"],"Preview digest changed; preview again")
            return Response(result,media_type="model/gltf-binary",headers={
                "X-GLB-SHA256":digest,"X-GLB-Source-SHA256":opts["sourceSha256"],
                "Cache-Control":"private, no-store",
            })
        png=output("preview.png",MAX_PNG)
        source_png=output("source-preview.png",MAX_PNG)
        if len(png)+len(source_png)>MAX_PNG_PAIR:
            raise InvalidInput("Surface preview PNG pair exceeds limit")
        _validate_png(png)
        _validate_png(source_png)
        return {**meta,"algorithm":ALGORITHM,"view":opts["view"],
                "cutterMinM":opts["cutterMinM"],"cutterMaxM":opts["cutterMaxM"],
                "previewPng":base64.b64encode(png).decode("ascii"),
                "sourcePreviewPng":base64.b64encode(source_png).decode("ascii")}
