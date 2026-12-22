"""Read-only native URDF per-link LOD feasibility, not production runtime."""
import base64
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import trimesh as tm
import vtk
from workshop_render.geometry import urdf
from workshop_render.geometry.proxy import count, simplify
from workshop_render.geometry.scene_budget import sample_points, quality_check, MAX_RELATIVE_DRIFT
from workshop_render.plan_mesh_proxy import allocate
from workshop_render.simplify_mesh import polydata
from workshop_render import renderer
from workshop_render.runtime import configure_device, warm_worker


def rows(scene):
    names=sorted(scene.graph.nodes_geometry)
    return [(name,scene.graph[name][1],scene.geometry[scene.graph[name][1]]) for name in names]


def attributes(mesh):
    result=[np.asarray(mesh.vertices)]
    if mesh.visual.kind=="texture" and mesh.visual.uv is not None:
        result.append(np.asarray(mesh.visual.uv))
    if mesh.visual.kind=="vertex":
        result.append(np.asarray(mesh.visual.vertex_colors))
    return np.ascontiguousarray(np.column_stack(result),dtype=np.float64)


def preserved(before,after):
    if before.visual.kind!=after.visual.kind:return False
    a,b=attributes(before),attributes(after)
    if a.shape[1]!=b.shape[1]:return False
    dtype=np.dtype((np.void,a.dtype.itemsize*a.shape[1]))
    return bool(np.isin(b.view(dtype).ravel(),a.view(dtype).ravel()).all())


def pose_digest(mesh):
    a=attributes(mesh); h=hashlib.sha256(a.tobytes()); h.update(np.asarray(mesh.faces).tobytes())
    return h.hexdigest()


def material_fingerprint(material):
    """Validate known material types by values and original texture pixels."""
    if type(material).__name__ not in ("PBRMaterial","SimpleMaterial"):
        raise ValueError("unknown material type")
    result={"type":type(material).__name__}
    for key in ("baseColorFactor","metallicFactor","roughnessFactor","emissiveFactor",
                "alphaMode","alphaCutoff","doubleSided","diffuse","ambient","specular","glossiness"):
        value=getattr(material,key,None)
        if value is not None:
            result[key]=np.asarray(value).tolist()
    for key in ("baseColorTexture","image","normalTexture","emissiveTexture",
                "occlusionTexture","metallicRoughnessTexture"):
        value=getattr(material,key,None)
        if value is not None:
            result[key]=[list(value.size),value.mode,hashlib.sha256(value.tobytes()).hexdigest()]
    return result

def derivative(mesh,cap):
    old=len(mesh.faces)
    if old<=cap:return mesh,0.,None
    candidate=mesh.copy(); pts=sample_points(mesh)
    try:
        simplify(candidate,target_faces=cap)
        quality_check(candidate,mesh.bounds,pts)
        if not preserved(mesh,candidate):raise ValueError("retained attributes differ")
        if candidate.visual.kind=="texture" and material_fingerprint(candidate.visual.material)!=material_fingerprint(mesh.visual.material):
            # Require exact material equivalence in the study, not heuristic replacement.
            raise ValueError("material differs")
        locator=vtk.vtkImplicitPolyDataDistance()
        locator.SetInput(polydata(candidate.vertices,candidate.faces))
        drift=max(abs(locator.EvaluateFunction(point)) for point in pts)
        diag=np.linalg.norm(mesh.extents)
        relative=float(drift/diag)
        if len(candidate.faces)>cap:
            return candidate,relative,"target unattained; safe partial reduction"
        return candidate,relative,None
    except Exception as exc:return mesh,0.,type(exc).__name__+": "+str(exc)


def pose_scene(exact,parts):
    candidate=tm.Scene()
    for node,_,mesh in rows(exact):
        transform=exact.graph[node][0]
        source=parts[node]
        assert pose_digest(mesh)==source[0], "rest geometry changed under joint pose"
        candidate.add_geometry(source[1],node_name=node,geom_name=node,transform=transform)
    assert set(candidate.graph.nodes_geometry)==set(exact.graph.nodes_geometry)
    error=max(float(np.max(np.abs(candidate.graph[n][0]-exact.graph[n][0]))) for n in exact.graph.nodes_geometry)
    assert error<1e-12
    candidate.metadata["authoritative_bounds"]=exact.bounds
    return candidate,error


def image(scene):
    data=renderer.render(scene,{"view":"iso"})
    png=base64.b64decode(data["image"])
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    return hashlib.sha256(png).hexdigest()


def run(path,target,return_scene=False):
    data=path.read_bytes();source_sha=hashlib.sha256(data).hexdigest()
    exact,links,sliders=urdf.articulate(data)
    # Primitive/face-colored and <=4096-face parts exact; protect at least 25%.
    entries=rows(exact)
    if target==0: target=int(count(exact)*.75)
    allocation=[dict(triangles=len(m.faces),external=len(m.faces)>4096 and m.visual.kind!="face") for _,_,m in entries]
    caps,floor=allocate(allocation,target,minimum=4096,keep_percent=25)
    parts={}; report=[]
    for (node,key,mesh),cap in zip(entries,caps,strict=True):
        result,drift,why=derivative(mesh,cap)
        parts[node]=(pose_digest(mesh),result)
        report.append(dict(node=node,kind=mesh.visual.kind,original=len(mesh.faces),target=cap,
                           actual=len(result.faces),sampled_relative_drift=drift,reason=why))
    original_nodes=set(exact.graph.nodes_geometry)
    display,error=pose_scene(exact,parts)
    zero_png=image(display)
    j=sliders[0];value=j["lower"] if abs(j["lower"]-j["default"])>abs(j["upper"]-j["default"]) else j["upper"]
    moved,links_moved,sliders_moved=urdf.articulate(data,{j["name"]:value})
    assert set(links)==set(links_moved) and sliders==sliders_moved
    move=max(float(np.max(np.abs(links[k]-links_moved[k]))) for k in links)
    display_moved,moved_err=pose_scene(moved,parts)
    moved_png=image(display_moved)
    assert set(moved.graph.nodes_geometry)==original_nodes and count(moved)==count(exact)
    assert hashlib.sha256(path.read_bytes()).hexdigest()==source_sha
    summary=dict(model=path.name,source_sha=source_sha,original=count(exact),cap=target,floor=floor,
                actual=count(display),links=len(links),controls=len(sliders),visuals=len(entries),
                max_drift_ratio=max(r["sampled_relative_drift"] for r in report),
                node_transform_error=max(error,moved_err),joint=j["name"],joint_delta=float(value-j["default"]),
                max_link_matrix_change=move,render_changed=zero_png!=moved_png,parts=report)
    return (summary,display) if return_scene else summary


def main():
    configure_device();warm_worker("cpu")
    if sys.argv[1]=="synthetic-uv":
        import tempfile, zipfile
        from v23_textured_capacity_diagnostic import textured
        xml="""<robot name="uv_study"><link name="base"><visual><geometry><box size="0.1 0.1 0.1"/></geometry></visual></link><link name="moving"><visual><geometry><mesh filename="mesh.glb"/></geometry></visual></link><joint name="hinge" type="revolute"><parent link="base"/><child link="moving"/><axis xyz="0 0 1"/><limit lower="-1" upper="1" effort="1" velocity="1"/></joint></robot>"""
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"uv-study.zip"
            with zipfile.ZipFile(p,"w",zipfile.ZIP_DEFLATED) as z:
                z.writestr("robot.urdf",xml)
                z.writestr("mesh.glb",textured(223))
            print(json.dumps(run(p,75000)),flush=True)
        return
    if sys.argv[1]=="combined":
        combined=tm.Scene()
        reports=[]
        bounds=[]
        for i,(filename,cap) in enumerate(zip(sys.argv[2::2],sys.argv[3::2],strict=True)):
            report,display=run(Path(filename),int(cap),return_scene=True)
            reports.append(report)
            placement=np.eye(4); placement[0,3]=i*2
            for node,_,mesh in rows(display):
                name=f"r{i}_{node}"
                combined.add_geometry(mesh,node_name=name,geom_name=name,
                                      transform=placement@display.graph[node][0])
            bounds.append(display.metadata["authoritative_bounds"]+placement[:3,3])
        corners=np.concatenate(bounds)
        combined.metadata["authoritative_bounds"]=np.array([corners.min(axis=0),corners.max(axis=0)])
        actual=count(combined)
        assert actual<=1_000_000
        png_hash=image(combined)
        print(json.dumps({"combined":actual,"original":sum(r["original"] for r in reports),
            "render_png_sha256":png_hash,"cases":[{k:v for k,v in r.items() if k!="parts"} for r in reports],
            "memory_peak_mib":int(Path("/sys/fs/cgroup/memory.peak").read_text())/2**20,
            "rss_peak_kib":int(next(line.split()[1] for line in Path("/proc/self/status").read_text().splitlines() if line.startswith("VmHWM:")))}),flush=True)
        return
    path=Path(sys.argv[1]);cap=int(sys.argv[2])
    try: print(json.dumps(run(path,cap)),flush=True)
    except Exception as exc:
        print(json.dumps({"model":path.name,"error":type(exc).__name__+": "+str(exc)}),flush=True)
        raise
if __name__=="__main__":main()
