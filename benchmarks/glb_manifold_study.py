"""Offline protected PNG evidence for optional manifold solid study."""
import argparse
import base64
import hashlib
import io
import json
import time
from pathlib import Path

import numpy as np
import trimesh as tm
from PIL import Image

from workshop_render.geometry.glb import read, posed
from workshop_render.geometry.glb_edit_study import _json, _encode
from workshop_render.geometry.glb_manifold_study import (
    _encode_solid,_topology,subtract_solid_glb,
)
from workshop_render.geometry.glb_surface_edit_study import (
    _bin,_accessor,_primitive_arrays,_world_matrices,
)
from workshop_render.renderer import render, close_window


def machine_component(path):
    """Extract one already-closed constant-color primitive, never edit whole model."""
    data=path.read_bytes()
    doc=_json(data)
    raw=_bin(data)
    choices=[]
    for i,mat in _world_matrices(doc).items():
        node=doc["nodes"][i]
        if "mesh" not in node:
            continue
        for j,prim in enumerate(doc["meshes"][node["mesh"]]["primitives"]):
            attrs,f=_primitive_arrays(doc,raw,prim)
            if set(attrs)!={"POSITION","COLOR_0"}:
                continue
            rows,a=_accessor(doc,raw,prim["attributes"]["COLOR_0"])
            if not np.all(rows==rows[0]):
                continue
            v,f,volume=_topology(tm.transform_points(attrs["POSITION"],mat),f)
            material=None if "material" not in prim else doc["materials"][prim["material"]]
            color=(rows[0].copy(),a["componentType"],a["type"],a.get("normalized",False))
            choices.append((volume,i,j,v,f,material,color))
    volume,i,j,v,f,mat,color=max(choices,key=lambda x:x[0])
    encoded=_encode_solid(v,f,mat,color)
    return encoded,{"machine_source_sha256":hashlib.sha256(data).hexdigest(),
                    "machine_component_node":i,"machine_component_primitive":j,
                    "machine_component_volume_m3":volume,
                    "machine_source_unchanged":hashlib.sha256(path.read_bytes()).hexdigest()
                    ==hashlib.sha256(data).hexdigest(),
                    "constant_color_raw":color[0].tolist(),"color_component_type":color[1],
                    "color_normalized":color[3]}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--machine",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    mat={"pbrMetallicRoughness":{"baseColorFactor":[.3,.6,.85,1],"metallicFactor":0}}
    sphere=tm.creation.icosphere(subdivisions=3)
    cylinder=tm.creation.cylinder(radius=1,height=2,sections=128)
    demo,evidence=machine_component(args.machine)
    cases=[("sphere",_encode(sphere.vertices,sphere.faces,mat),{}),
           ("cylinder",_encode(cylinder.vertices,cylinder.faces,mat),{}),
           ("machine-component",demo,evidence)]
    rows=[]
    try:
        for name,data,e in cases:
            s=tm.load_scene(io.BytesIO(data),file_type="glb",process=False)
            lo,hi=s.bounds
            span=hi-lo
            a,b=lo+span*.33,lo+span*.67
            a[2],b[2]=lo[2]-span[2]*.1,hi[2]+span[2]*.1
            started=time.perf_counter()
            result=subtract_solid_glb(data,cutter_min_m=a.tolist(),cutter_max_m=b.tolist())
            elapsed=time.perf_counter()-started
            delta=np.array(result.result_anchor_m)-result.original_anchor_m
            def pose(blob,offset):
                return posed([({"id":"solid","position":(offset*1000).tolist(),
                                "rotation":[0,0,0]},read(blob))])
            first=render(pose(data,np.zeros(3)),{"view":"front"})
            camera={k:first[k] for k in ("view","azimuth","elevation","span","center")}
            second=render(pose(result.data,delta),camera)
            row={"case":name,"source_faces":result.original_faces,"derived_faces":result.result_faces,
                 "source_volume_m3":result.source_volume_m3,"result_volume_m3":result.result_volume_m3,
                 "removed_volume_m3":result.source_volume_m3-result.result_volume_m3,
                 "source_sha256":result.original_sha256,"derived_sha256":result.derived_sha256,
                 "source_unchanged":hashlib.sha256(data).hexdigest()==result.original_sha256,
                 "materials_equal":_json(data).get("materials")==_json(result.data).get("materials"),
                 "source_bytes":len(data),"derived_bytes":len(result.data),"geometry_elapsed_s":elapsed,
                 "anchor_compensation_m":delta.tolist(),"cutter_bounds_m":[a.tolist(),b.tolist()],**e}
            arrays=[]
            for label,sample in (("before",first),("after",second)):
                png=base64.b64decode(sample["image"],validate=True)
                arrays.append(np.asarray(Image.open(io.BytesIO(png)).convert("RGBA")))
                (args.output/f"{name}-{label}.png").write_bytes(png)
                row[label+"_png_sha256"]=hashlib.sha256(png).hexdigest()
            row["changed_pixels"]=int(np.any(arrays[0]!=arrays[1],axis=2).sum())
            assert row["changed_pixels"]>0 and row["source_unchanged"] and row["materials_equal"]
            rows.append(row)
            print(json.dumps(row),flush=True)
    finally:
        close_window()
    for key in ("memory.peak","memory.events","memory.max"):
        f=Path("/sys/fs/cgroup")/key
        if f.exists():
            print(key,f.read_text().strip())
    (args.output/"solid-report.json").write_text(json.dumps(rows,indent=2),encoding="utf-8")


if __name__=="__main__":
    main()
