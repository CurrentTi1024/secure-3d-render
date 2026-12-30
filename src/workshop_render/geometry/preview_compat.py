"""Bounded compatibility adapter for static CAD GLB rendering, not source mutation.

The core-only fast path remains unchanged. Optional extensions with actual core
fallback are safe to ignore; known compressed / quantized / UV / instanced
sources use the pinned offline decoder in a short-lived subprocess. Every
result is independently validated by the existing authoritative GLB reader.
"""
import base64
import binascii
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from collections import OrderedDict
from pathlib import Path

from PIL import Image

from ..errors import InvalidInput, decode_input
from ..strict_json import strict_loads
from .glb import (
    DISPLAY_SOURCE_FACE_LIMIT,
    GLB_EXTERNAL,
    GLB_FRAMING,
    GLB_GEOMETRY,
    GLB_STATIC,
    MAX_BYTES,
    MAX_DECODED_ACCESSORS,
    MAX_DECODED_ATTRIBUTE_BYTES,
    MAX_DECODED_VERTICES,
    OPTIONAL_MATERIAL_EXTENSIONS,
    inspect_glb,
    require,
)

GLB_COMPAT_REQUIRED = "GLB requires an extension without a supported preview decoder."
GLB_COMPAT_INVALID = "GLB extension data or its fallback geometry is invalid."
GLB_COMPAT_BUDGET = "GLB decoded preview exceeds the safe rendering resource budget."
GLB_COMPAT_UNAVAILABLE = "GLB preview decoder is temporarily unavailable."
GLB_COMPAT_PRESERVE = "GLB exact resize would discard original material data."
class GLBCompatibilityUnavailable(RuntimeError):
    pass


GLB_COMPAT_DIAGNOSTICS = frozenset({
    GLB_COMPAT_REQUIRED, GLB_COMPAT_INVALID, GLB_COMPAT_BUDGET, GLB_COMPAT_UNAVAILABLE,
    GLB_COMPAT_PRESERVE,
})
CODECS = frozenset({"KHR_draco_mesh_compression", "EXT_meshopt_compression",
                    "KHR_mesh_quantization", "KHR_texture_transform",
                    "EXT_texture_webp", "EXT_mesh_gpu_instancing",
                    "KHR_texture_basisu"})
# Preview's VTK lighting is not a full PBR shader. Preserve the original
# bytes; standardized appearance-only extensions can use base-color preview.
APPEARANCE = OPTIONAL_MATERIAL_EXTENSIONS | {"KHR_lights_punctual"}
# FB_ngon_encoding is a vendor polygon-recovery hint. It rearranges existing
# triangle indices, not their surface geometry. Core triangle connectivity is
# still checked independently before any use (even if an exporter marks it
# required). This does not claim to reconstruct the original polygon topology.
CORE_FALLBACK_HINTS = frozenset({"FB_ngon_encoding"})
_TOKEN = re.compile(r"^[A-Za-z0-9_]{1,96}$")
_DATA_URI = re.compile(r"^data:(?:image/(?:png|jpeg|webp)|application/(?:octet-stream|gltf-buffer));base64,([A-Za-z0-9+/]*={0,2})$")
_WIDTHS = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
_COMPONENTS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
MAX_GLTF_TABLE_ENTRIES = 8192
_CACHE_BYTES = 16 * 1024**2
_cache = OrderedDict()
_cache_bytes = 0


def clear_preview_cache():
    global _cache_bytes
    _cache.clear()
    _cache_bytes = 0


def _parse(raw):
    require(isinstance(raw, bytes) and 20 <= len(raw) <= MAX_BYTES, GLB_FRAMING)
    magic, version, total, length, chunk = struct.unpack_from("<4sIII4s", raw)
    require((magic, version, total, chunk) == (b"glTF", 2, len(raw), b"JSON")
            and 0 < length <= 4 * 1024**2 and length % 4 == 0
            and 20 + length <= total, GLB_FRAMING)
    doc = strict_loads(raw[20:20+length])
    require(isinstance(doc, dict) and isinstance(doc.get("asset"), dict)
            and doc["asset"].get("version") == "2.0", GLB_FRAMING)
    offset = 20 + length
    binary = None
    # glTF consumers ignore unknown chunks. Validate every chunk boundary;
    # only return the known binary chunk, without touching opaque bytes.
    while offset < total:
        require(offset + 8 <= total, GLB_FRAMING)
        size, kind = struct.unpack_from("<I4s", raw, offset)
        end = offset + 8 + size
        require(size % 4 == 0 and end <= total and kind != b"JSON", GLB_FRAMING)
        if kind == b"BIN\0":
            require(binary is None, GLB_FRAMING)
            binary = raw[offset + 8:end]
        offset = end
    return doc, binary or b""


def _has_opaque_chunks(raw, binary):
    size = struct.unpack_from("<I", raw, 12)[0]
    return len(raw) != 20 + size + (8 + len(binary) if binary else 0)


def _pack(doc, binary):
    header = json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    header += b" " * (-len(header) % 4)
    require(0 < len(header) <= 4 * 1024**2, GLB_COMPAT_BUDGET)
    tail = b""
    if binary:
        binary += b"\0" * (-len(binary) % 4)
        tail = struct.pack("<I4s", len(binary), b"BIN\0") + binary
    total = 20 + len(header) + len(tail)
    require(total <= MAX_BYTES, GLB_COMPAT_BUDGET)
    return struct.pack("<4sIII4s", b"glTF", 2, total, len(header), b"JSON") + header + tail


def _names(doc, key):
    value = doc.get(key, [])
    require(isinstance(value, list) and len(value) <= 128
            and all(isinstance(v, str) and _TOKEN.fullmatch(v) for v in value)
            and len(set(value)) == len(value), GLB_COMPAT_INVALID)
    return set(value)


def _tables(doc, name, limit, mandatory=False):
    value = doc.get(name, None if mandatory else [])
    require(isinstance(value, list) and len(value) <= limit
            and all(isinstance(item, dict) for item in value), GLB_COMPAT_INVALID)
    return value


def _num(v, low=0, high=MAX_DECODED_ATTRIBUTE_BYTES):
    require(type(v) is int and low <= v <= high, GLB_COMPAT_INVALID)
    return v


def _walk(doc, used):
    # Check original URIs before stripping optional metadata, and bound
    # structural depth/count independent of codec implementations.
    pending = [(doc, 0, False)]
    items = inline_bytes = 0
    embedded = False
    while pending:
        value, depth, opaque = pending.pop()
        items += 1
        require(depth <= 64 and items <= 400_000, GLB_COMPAT_BUDGET)
        if isinstance(value, dict):
            if not opaque and "uri" in value:
                uri = value["uri"]
                pattern = _DATA_URI.fullmatch(uri) if isinstance(uri, str) else None
                require(pattern is not None, GLB_EXTERNAL)
                try:
                    inline_bytes += len(base64.b64decode(pattern.group(1), validate=True))
                except binascii.Error as exc:
                    raise InvalidInput(GLB_COMPAT_INVALID) from exc
                require(inline_bytes <= MAX_BYTES, GLB_COMPAT_BUDGET)
                embedded = True
            if not opaque and "extensions" in value:
                ext = value["extensions"]
                require(isinstance(ext, dict) and set(ext) <= used
                        and all(isinstance(v, dict) for v in ext.values()), GLB_COMPAT_INVALID)
            pending.extend((x, depth+1, opaque or key == "extras")
                           for key, x in value.items())
        elif isinstance(value, list):
            pending.extend((x, depth+1, opaque) for x in value)
    return embedded


def _preflight(doc, binary):
    # This runs before invoking arbitrary compressed byte decoders. Validate
    # declared counts, byte ranges, mesh amplification and source topology.
    nodes = _tables(doc, "nodes", 1000, True)
    meshes = _tables(doc, "meshes", 512, True)
    buffers = _tables(doc, "buffers", 16, True)
    views = _tables(doc, "bufferViews", MAX_GLTF_TABLE_ENTRIES, True)
    accessors = _tables(doc, "accessors", MAX_GLTF_TABLE_ENTRIES, True)
    require(nodes and meshes and buffers and accessors, GLB_COMPAT_INVALID)
    lengths = [_num(b.get("byteLength"), 1) for b in buffers]
    if binary:
        require("uri" not in buffers[0] and 0 <= len(binary)-lengths[0] <= 3, GLB_COMPAT_INVALID)
    for b in buffers:
        if "uri" in b:
            actual = len(base64.b64decode(b["uri"].split(",", 1)[1], validate=True))
            require(actual == b["byteLength"], GLB_COMPAT_INVALID)
    decoded_view_bytes = 0
    for v in views:
        buf = _num(v.get("buffer"), 0, len(buffers)-1)
        off = _num(v.get("byteOffset", 0))
        size = _num(v.get("byteLength"), 1)
        require(off + size <= lengths[buf], GLB_COMPAT_INVALID)
        if ext := v.get("extensions", {}).get("EXT_meshopt_compression"):
            b = _num(ext.get("buffer"), 0, len(buffers)-1)
            o = _num(ext.get("byteOffset", 0))
            n = _num(ext.get("byteLength"), 1)
            count = _num(ext.get("count"), 1, MAX_DECODED_ACCESSORS)
            stride = _num(ext.get("byteStride"), 1, 256)
            require(o + n <= lengths[b] and count * stride == size
                    and (b == 0 and bool(binary) or "uri" in buffers[b]), GLB_COMPAT_INVALID)
            require(ext.get("mode") in ("ATTRIBUTES", "TRIANGLES", "INDICES")
                    and ext.get("filter", "NONE") in ("NONE", "OCTAHEDRAL", "QUATERNION", "EXPONENTIAL",
                                                     "COLOR"), GLB_COMPAT_INVALID)
            decoded_view_bytes += size
        else:
            require((buf == 0 and binary) or "uri" in buffers[buf], GLB_COMPAT_INVALID)
        require(decoded_view_bytes <= MAX_DECODED_ATTRIBUTE_BYTES, GLB_COMPAT_BUDGET)
    total_count = total_bytes = 0
    for a in accessors:
        count = _num(a.get("count"), 1, DISPLAY_SOURCE_FACE_LIMIT*3)
        require(a.get("componentType") in _WIDTHS and a.get("type") in _COMPONENTS, GLB_COMPAT_INVALID)
        width = _WIDTHS[a["componentType"]]
        elem = width * _COMPONENTS[a["type"]]
        total_count += count
        total_bytes += count * _COMPONENTS[a["type"]] * max(width, 8)
        if "bufferView" in a:
            view = views[_num(a["bufferView"], 0, len(views)-1)]
            offset = _num(a.get("byteOffset", 0))
            stride = _num(view.get("byteStride", elem), elem, 256)
            require(offset + (count-1)*stride + elem <= view["byteLength"], GLB_COMPAT_INVALID)
        if sparse := a.get("sparse"):
            require(isinstance(sparse, dict), GLB_COMPAT_INVALID)
            n = _num(sparse.get("count"), 1, count)
            for name, nbytes in (("indices", None), ("values", elem)):
                entry = sparse.get(name)
                require(isinstance(entry, dict), GLB_COMPAT_INVALID)
                view = views[_num(entry.get("bufferView"), 0, len(views)-1)]
                offset = _num(entry.get("byteOffset", 0))
                if nbytes is None:
                    require(entry.get("componentType") in (5121,5123,5125), GLB_COMPAT_INVALID)
                    nbytes = _WIDTHS[entry["componentType"]]
                require(offset+n*nbytes <= view["byteLength"], GLB_COMPAT_INVALID)
        require(total_count <= MAX_DECODED_ACCESSORS
                and total_bytes <= MAX_DECODED_ATTRIBUTE_BYTES, GLB_COMPAT_BUDGET)
    faces = vertices = visuals = 0
    mesh_counts = []
    for m in meshes:
        primitive_list = _tables(m, "primitives", 1000, True)
        require(primitive_list, GLB_COMPAT_INVALID)
        mf = mv = mp = 0
        for p in primitive_list:
            mode = p.get("mode", 4)
            require(mode in (4,5,6), GLB_GEOMETRY)
            attrs = p.get("attributes")
            require(isinstance(attrs, dict) and "POSITION" in attrs and len(attrs) <= 32,
                    GLB_COMPAT_INVALID)
            pos = accessors[_num(attrs["POSITION"], 0, len(accessors)-1)]
            require(pos["type"] == "VEC3", GLB_COMPAT_INVALID)
            n = pos["count"]
            for idx in attrs.values():
                require(accessors[_num(idx, 0, len(accessors)-1)]["count"] == n, GLB_COMPAT_INVALID)
            nindices = n
            if "indices" in p:
                index = accessors[_num(p["indices"], 0, len(accessors)-1)]
                require(index["type"] == "SCALAR" and index["componentType"] in (5121,5123,5125),
                        GLB_COMPAT_INVALID)
                nindices = index["count"]
            require(nindices >= 3 and (mode != 4 or nindices % 3 == 0), GLB_COMPAT_INVALID)
            mf += nindices//3 if mode == 4 else nindices-2
            mv += n
            mp += 1
        mesh_counts.append((mf,mv,mp))
        faces += mf
        vertices += mv
        visuals += mp
        require(faces <= DISPLAY_SOURCE_FACE_LIMIT and vertices <= MAX_DECODED_VERTICES
                and visuals <= 1000, GLB_COMPAT_BUDGET)
    # Validate graph before loading a compressed mesh into the decoder.
    parents = set()
    children = []
    for node in nodes:
        cs = node.get("children", [])
        require(isinstance(cs, list), GLB_COMPAT_INVALID)
        for child in cs:
            child = _num(child, 0, len(nodes)-1)
            require(child not in parents, GLB_COMPAT_INVALID)
            parents.add(child)
        children.append(cs)
    stack = [(i,0) for i in range(len(nodes)) if i not in parents]
    visited = set()
    while stack:
        i,depth = stack.pop()
        require(i not in visited and depth <= 64, GLB_COMPAT_INVALID)
        visited.add(i)
        stack.extend((c,depth+1) for c in children[i])
    require(len(visited) == len(nodes), GLB_COMPAT_INVALID)
    # Every instance counts, even shared mesh occurrences.
    faces = vertices = visuals = instances = 0
    for node in nodes:
        if "mesh" not in node:
            continue
        mf,mv,mp = mesh_counts[_num(node["mesh"], 0, len(meshes)-1)]
        repeat = 1
        if ext := node.get("extensions", {}).get("EXT_mesh_gpu_instancing"):
            attrs = ext.get("attributes")
            require(isinstance(attrs, dict) and attrs, GLB_COMPAT_INVALID)
            counts = {accessors[_num(val,0,len(accessors)-1)]["count"] for val in attrs.values()}
            require(len(counts)==1, GLB_COMPAT_INVALID)
            repeat = counts.pop()
        faces += mf*repeat
        vertices += mv*repeat
        visuals += mp*repeat
        instances += repeat
        require(faces <= DISPLAY_SOURCE_FACE_LIMIT and vertices <= MAX_DECODED_VERTICES
                and visuals <= 1000 and instances <= 1000, GLB_COMPAT_BUDGET)
    require(faces > 0, GLB_COMPAT_INVALID)


def _strip_extensions(doc, used, required):
    # Convert the common specular-glossiness base appearance when it is the
    # only authored color material; the current VTK renderer is not full PBR.
    for material in doc.get("materials", []):
        ext = material.get("extensions", {}).get("KHR_materials_pbrSpecularGlossiness")
        if isinstance(ext, dict):
            core = material.setdefault("pbrMetallicRoughness", {})
            if "diffuseFactor" in ext:
                core["baseColorFactor"] = ext["diffuseFactor"]
            if "diffuseTexture" in ext:
                core["baseColorTexture"] = ext["diffuseTexture"]
    pending = [doc]
    while pending:
        x = pending.pop()
        if isinstance(x, dict):
            if "extensions" in x:
                ext = {k:v for k,v in x["extensions"].items() if k in CODECS}
                if ext:
                    x["extensions"] = ext
                else:
                    x.pop("extensions")
            pending.extend(v for key, v in x.items() if key != "extras")
        elif isinstance(x, list):
            pending.extend(x)
    for key,names in (("extensionsUsed",used),("extensionsRequired",required)):
        keep = sorted(names & CODECS)
        if keep:
            doc[key] = keep
        else:
            doc.pop(key,None)


def _decode_worker(raw, deadline=None, *, preserve_uv=False, basis=False):
    directory = Path(os.getenv("GLB_COMPAT_DIR", str(Path(__file__).resolve().parents[3]/"glb_compat")))
    node = shutil.which("node")
    script = directory / "normalize.mjs"
    if not node or not script.is_file() or not (directory/"node_modules"/"@gltf-transform"/"core").is_dir():
        raise GLBCompatibilityUnavailable(GLB_COMPAT_UNAVAILABLE)
    timeout=28 if deadline is None else min(28,deadline-time.monotonic())
    require(timeout>0,GLB_COMPAT_BUDGET)
    with tempfile.TemporaryDirectory(prefix="glb-preview-") as tmp:
        src, dst = Path(tmp)/"source.glb", Path(tmp)/"preview.glb"
        src.write_bytes(raw)
        runner = Path(__file__).with_name("preview_compat_runner.py")
        try:
            result = subprocess.run(
                [sys.executable,"-I",str(runner),node,str(script.resolve()),str(src),str(dst),
                 ("basis-" if basis else "")+("exact" if preserve_uv else "preview"),
                 "basis" if basis else "core"],
                cwd=tmp, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=timeout, check=False,
                env={"PATH":os.environ.get("PATH","/usr/bin:/bin"),"LANG":"C.UTF-8",
                     "TMPDIR":tmp,"HOME":tmp},
            )
        except subprocess.TimeoutExpired as exc:
            raise InvalidInput(GLB_COMPAT_BUDGET) from exc
        except OSError as exc:
            raise GLBCompatibilityUnavailable(GLB_COMPAT_UNAVAILABLE) from exc
        if result.returncode != 0 or not dst.is_file():
            raise InvalidInput(GLB_COMPAT_INVALID if result.returncode == 3 else GLB_COMPAT_BUDGET)
        require(0 < dst.stat().st_size <= MAX_BYTES, GLB_COMPAT_BUDGET)
        return dst.read_bytes()


def _convert_embedded_webp(raw):
    doc,binary = _parse(raw)
    images = doc.get("images",[])
    if not any(i.get("mimeType") == "image/webp" for i in images):
        return raw
    buf = bytearray(binary)
    pixels=0
    for i in images:
        if i.get("mimeType") != "image/webp":
            continue
        view=doc["bufferViews"][i["bufferView"]]
        off = view.get("byteOffset",0)
        part = binary[off:off+view["byteLength"]]
        with Image.open(io.BytesIO(part),formats=["WEBP"]) as img:
            pixels += img.width*img.height
            require(max(img.size)<=4096 and pixels<=32_000_000 and img.n_frames==1,
                    GLB_COMPAT_BUDGET)
            out=io.BytesIO()
            img.convert("RGBA").save(out,format="PNG")
        encoded=out.getvalue()
        buf.extend(b"\0"*(-len(buf)%4))
        require(len(buf)+len(encoded)<=MAX_BYTES, GLB_COMPAT_BUDGET)
        i["bufferView"]=len(doc["bufferViews"])
        doc["bufferViews"].append({"buffer":0,"byteOffset":len(buf),"byteLength":len(encoded)})
        i["mimeType"]="image/png"
        buf.extend(encoded)
    doc["buffers"][0]["byteLength"]=len(buf)
    return _pack(doc,bytes(buf))


def _bounded_preview_images(raw):
    """Use a bounded display raster for high-resolution embedded textures.

    Source and exact derived modes retain full authored texture bytes. This
    path permits common large textures while protecting native material copies
    at the unchanged 32M-pixel scene budget.
    """
    doc,binary=_parse(raw)
    images=_tables(doc,"images",1000)
    if not images:
        return raw
    views=_tables(doc,"bufferViews",MAX_GLTF_TABLE_ENTRIES,True)
    textures=_tables(doc,"textures",1000)
    materials=_tables(doc,"materials",1000)
    meshes=_tables(doc,"meshes",512,True)
    nodes=_tables(doc,"nodes",1000,True)
    dims=[]
    total=0
    for image in images:
        view=views[_num(image.get("bufferView"),0,len(views)-1)]
        off=_num(view.get("byteOffset",0),0,len(binary)-1)
        length=_num(view.get("byteLength"),1,len(binary)-off)
        with Image.open(io.BytesIO(binary[off:off+length]),formats=["PNG","JPEG"]) as raster:
            w,h=raster.size
            total+=w*h
            # One source raster at a time, before any full-size Pillow decode.
            require(max(w,h)<=8192 and total<=128_000_000 and getattr(raster,"n_frames",1)==1,
                    GLB_COMPAT_BUDGET)
            dims.append((w,h))
    # Count per-map references in each primitive, and per visible occurrence.
    # Use max(unique, decoded, visible) per image to leave conservative room.
    image_ids=[_num(t.get("source"),0,len(images)-1) for t in textures]
    material_maps=[]
    for material in materials:
        pbr=material.get("pbrMetallicRoughness",{})
        maps=[pbr.get("baseColorTexture"),pbr.get("metallicRoughnessTexture"),
              material.get("normalTexture"),material.get("occlusionTexture"),
              material.get("emissiveTexture")]
        material_maps.append([image_ids[_num(m.get("index"),0,len(image_ids)-1)]
                              for m in maps if m is not None])
    per_mesh=[]
    decoded=[0]*len(images)
    visible=[0]*len(images)
    for mesh in meshes:
        ids=[]
        for primitive in _tables(mesh,"primitives",1000,True):
            if "material" in primitive:
                ids.extend(material_maps[_num(primitive["material"],0,len(material_maps)-1)])
        per_mesh.append(ids)
        for j in ids:
            decoded[j]+=1
    for node in nodes:
        if "mesh" in node:
            for j in per_mesh[_num(node["mesh"],0,len(per_mesh)-1)]:
                visible[j]+=1
    weights=[max(1,a,b) for a,b in zip(decoded,visible)]
    divisor=1
    while (any(max(w,h)//divisor>4096 for w,h in dims) or
           sum(max(1,w//divisor)*max(1,h//divisor)*weight
               for (w,h),weight in zip(dims,weights))>32_000_000):
        divisor*=2
        require(divisor<=8192,GLB_COMPAT_BUDGET)
    if divisor==1:
        return raw
    # Validate original geometry/byte references before any repacking. The
    # widened preflight is metadata/image verification only, never VTK input.
    inspect_glb(raw,max_faces=DISPLAY_SOURCE_FACE_LIMIT,max_texture_pixels=128_000_000,
                max_expanded_texture_pixels=256_000_000,max_texture_edge=8192)
    # Image views may legally be shared. Retain geometry view bytes/offsets;
    # replace image-only views and preserve all material references.
    accessor_views={a.get("bufferView") for a in _tables(doc,"accessors",MAX_GLTF_TABLE_ENTRIES,True)}
    replacement={}
    appended=[]
    for i,image in enumerate(images):
        idx=image["bufferView"]
        if idx in replacement:
            image["mimeType"]="image/png"
            continue
        view=views[idx]
        off=view.get("byteOffset",0)
        part=binary[off:off+view["byteLength"]]
        with Image.open(io.BytesIO(part),formats=["PNG","JPEG"]) as raster:
            raster.verify()
        with Image.open(io.BytesIO(part),formats=["PNG","JPEG"]) as raster:
            w,h=dims[i]
            size=(max(1,w//divisor),max(1,h//divisor))
            # JPEG draft may avoid expanding a large input all the way.
            raster.draft("RGB",size)
            raster.thumbnail(size,Image.Resampling.LANCZOS)
            out=io.BytesIO()
            raster.convert("RGBA").save(out,format="PNG")
        image["mimeType"]="image/png"
        encoded=out.getvalue()
        if idx in accessor_views:
            image["bufferView"]=len(views)+len(appended)
            appended.append(encoded)
        else:
            replacement[idx]=encoded
    packed=bytearray()
    for idx,view in enumerate(views):
        offset=view.get("byteOffset",0)
        data=replacement.get(idx,binary[offset:offset+view["byteLength"]])
        packed.extend(b"\0"*(-len(packed)%4))
        view["byteOffset"]=len(packed)
        view["byteLength"]=len(data)
        require(len(packed)+len(data)<=MAX_BYTES,GLB_COMPAT_BUDGET)
        packed.extend(data)
    for data in appended:
        packed.extend(b"\0"*(-len(packed)%4))
        views.append({"buffer":0,"byteOffset":len(packed),"byteLength":len(data)})
        require(len(packed)+len(data)<=MAX_BYTES,GLB_COMPAT_BUDGET)
        packed.extend(data)
    doc["buffers"][0]["byteLength"]=len(packed)
    return _pack(doc,bytes(packed))


def _normalize(raw, deadline=None, *, preserve_uv=False):
    doc,binary=_parse(raw)
    if _has_opaque_chunks(raw, binary):
        # Native core readers expect exactly JSON + optional BIN. Use a
        # canonical transient copy, never rewrite the archived original.
        raw = _pack(doc, binary)
    used,required=_names(doc,"extensionsUsed"),_names(doc,"extensionsRequired")
    require(required<=used, GLB_COMPAT_INVALID)
    require(not required-CODECS-APPEARANCE-CORE_FALLBACK_HINTS,GLB_COMPAT_REQUIRED)
    # Plain GLB keeps existing path and strict protections. Sparse and strips
    # are standard static geometry and can be canonicalized without loss.
    primitives=[p for m in _tables(doc,"meshes",512,True)
                for p in _tables(m,"primitives",1000,True)]
    accessors = _tables(doc,"accessors",MAX_GLTF_TABLE_ENTRIES,True)
    materials = _tables(doc,"materials",1000)
    for m in materials:
        pbr = m.get("pbrMetallicRoughness", {})
        require(isinstance(pbr,dict) and isinstance(pbr.get("baseColorTexture",{}),dict),
                GLB_COMPAT_INVALID)
    extra_uv = any(m.get("pbrMetallicRoughness",{}).get("baseColorTexture",{}).get("texCoord",0)!=0
                   for m in materials)
    # Native trimesh's camera handling drops a node that also carries a mesh
    # and can detach its children. Workbench owns the view camera: retain all
    # authored transforms, removing just the unused camera property.
    nodes = _tables(doc,"nodes",1000,True)
    source_camera = bool(doc.get("cameras")) or any("camera" in n for n in nodes)
    special=any(p.get("mode",4) in (5,6) for p in primitives) or any(
        "sparse" in a for a in accessors) or (extra_uv and not preserve_uv)
    inline = _walk(doc,used) if used or special or source_camera or any("uri" in v for v in
        _tables(doc,"buffers",16)+_tables(doc,"images",1000)) else False
    if not (used or special or inline or source_camera):
        return raw if preserve_uv else _bounded_preview_images(raw)
    require(not any(doc.get(k) for k in ("skins","animations"))
            and not any(p.get("targets") for p in primitives),GLB_STATIC)
    # Strip only optional unsupported metadata (plus explicitly recognized
    # preview-only appearance). Never strip a required geometry codec.
    _strip_extensions(doc,used,required)
    if source_camera:
        for node in nodes:
            node.pop("camera",None)
        doc.pop("cameras",None)
    candidate=_pack(doc,binary)
    if not (used&CODECS or special or inline):
        if not preserve_uv:
            candidate=_bounded_preview_images(candidate)
        # Core fallback must be complete. No decoder guesses geometry.
        inspect_glb(candidate,max_faces=DISPLAY_SOURCE_FACE_LIMIT)
        return candidate
    _preflight(doc,binary)
    if "KHR_texture_basisu" in used:
        # Distinct short-lived processes avoid reserving two large WASM virtual
        # memory arenas simultaneously (combined gltfpack Meshopt/Basis files).
        candidate=_decode_worker(candidate,deadline,preserve_uv=preserve_uv,basis=True)
        doc,binary=_parse(candidate)
        _preflight(doc,binary)
    normalized=_decode_worker(candidate,deadline,preserve_uv=preserve_uv)
    normalized=_convert_embedded_webp(normalized)
    if not preserve_uv:
        normalized=_bounded_preview_images(normalized)
    inspect_glb(normalized,max_faces=DISPLAY_SOURCE_FACE_LIMIT)
    return normalized


def needs_material_preserving_resize(raw):
    """Extended appearance data must not be silently discarded by calibration.

    Known geometry/texture codecs decode explicitly. FB_ngon_encoding stays
    in the original so polygon topology can still be recovered by authoring
    tools. Other optional or richer appearance data remains there too,
    with the Workbench caller applying a checked logical scale instead.
    """
    doc,binary=_parse(raw)
    return _has_opaque_chunks(raw, binary) or bool(_names(doc,"extensionsUsed")-CODECS)


def prepare_render_glb(raw,scope=None,*,deadline=None,preserve_uv=False):
    """Return transient compatible bytes; caller must not publish as source."""
    global _cache_bytes
    from .shared_proxy_cache import validated_scope
    scope=validated_scope(scope)
    key=(scope,hashlib.sha256(raw).digest(),preserve_uv) if scope is not None else None
    cached = _cache.pop(key,None) if key is not None else None
    if cached is not None:
        _cache[key]=cached
        return cached
    with decode_input():
        try:
            result=_normalize(raw,deadline,preserve_uv=preserve_uv)
        except AttributeError as exc:
            raise InvalidInput(GLB_COMPAT_INVALID) from exc
    if result is not raw and key is not None and len(result)<=_CACHE_BYTES:
        while _cache and (_cache_bytes+len(result)>_CACHE_BYTES or len(_cache)>=4):
            _,old=_cache.popitem(last=False)
            _cache_bytes-=len(old)
        _cache[key]=result
        _cache_bytes+=len(result)
    return result
