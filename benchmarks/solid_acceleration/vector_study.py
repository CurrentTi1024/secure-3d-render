"""Research-only bounded vectorized sweep; never accept approximate ambiguous contacts."""
import sys,os,numpy,PIL
sys.path.extend(p for p in os.getenv("RENDER_EXTRA_PATHS","").split(os.pathsep) if p)
import time,json,math,hashlib
import numpy as np
import solid_prism_study as s
from solid_prism_edge_study import enc
from workshop_render.errors import InvalidInput

# Orient3d sign filter uses determinant and conservative IEEE-754 error envelope.
# Only accept when sign is certified; zero means unknown, not exact coplanarity.
def orient3d(base,points):
    q=base[:,None,:,:]-points[:,:,None,:]
    a,b,c=q[:,:,0],q[:,:,1],q[:,:,2]
    ax,ay,az=np.moveaxis(a,-1,0); bx,by,bz=np.moveaxis(b,-1,0); cx,cy,cz=np.moveaxis(c,-1,0)
    p0,p1=bx*cy,cx*by
    p2,p3=cx*ay,ax*cy
    p4,p5=ax*by,bx*ay
    det=az*(p0-p1)+bz*(p2-p3)+cz*(p4-p5)
    permanent=np.abs(az)*(np.abs(p0)+np.abs(p1))+np.abs(bz)*(np.abs(p2)+np.abs(p3))+np.abs(cz)*(np.abs(p4)+np.abs(p5))
    return safe_sign(det,permanent,q)

def safe_sign(det,permanent,q):
    # 32eps exceeds Shewchuk orient3d A bound (7+56u)*u. Reject extreme differences
    # and subnormal error envelopes; exact rational fallback remains authoritative.
    maxq=np.max(np.abs(q),axis=(-1,-2))
    err=32*np.finfo(float).eps*permanent
    valid=np.isfinite(det)&np.isfinite(err)&(maxq<1e90)&(maxq>1e-90)&(err>1e-280)
    return np.where(valid&(det>err),1,np.where(valid&(det<-err),-1,0))

def orient2d(p,q,r):
    a=p-r;b=q-r
    p0=a[...,0]*b[...,1];p1=a[...,1]*b[...,0]
    return safe_sign(p0-p1,np.abs(p0)+np.abs(p1),np.stack([a,b],axis=-2))

def projected_separation(a,b,sa,sb,nn,kk):
    # Any projection certificate that separates the entire triangles except for
    # a shared topological feature is sufficient; never infer actual overlap.
    good=np.zeros(len(a),bool)
    for x,y,sx,sy,n in ((a,b,sa,sb,nn),(b,a,sb,sa,kk)):
        axis=np.argmax(np.abs(n),axis=1)
        for z in range(3):
            ids=np.flatnonzero((axis==z)&~good)
            if not len(ids):continue
            keep=[k for k in range(3) if k!=z]
            xx=x[ids][:,:,keep];yy=y[ids][:,:,keep]
            for e in range(3):
                p=xx[:,e:e+1];q=xx[:,(e+1)%3:(e+1)%3+1]
                ref=orient2d(p,q,xx[:,(e+2)%3:(e+2)%3+1])[:,0]
                side=orient2d(np.broadcast_to(p,yy.shape),np.broadcast_to(q,yy.shape),yy)
                # All shared vertices of x must lie on this edge. Other
                # vertices of y must be strictly on the opposite side.
                separate=(ref!=0)&~sx[ids,(e+2)%3]&np.all((side==-ref[:,None])|sy[ids],axis=1)
                # Avoid vacuous acceptance for identical triangles.
                separate&=(sy[ids].sum(axis=1)<3)
                good[ids]|=separate
    # For coplanar vertex-only contacts, a separating line through the
    # shared vertex need not coincide with an existing triangle edge.
    # Propose a line from angular bisectors then certify strict signs.
    rem=np.flatnonzero((sa.sum(axis=1)==1)&~good)
    if len(rem):
        axis=np.argmax(np.abs(nn[rem]),axis=1)
        for z in range(3):
            ids=rem[axis==z]
            if not len(ids):continue
            keep=[k for k in range(3) if k!=z]
            aa=a[ids][:,:,keep];bb=b[ids][:,:,keep]
            shared_point=aa[np.arange(len(ids)),np.argmax(sa[ids],axis=1)]
            da=aa-shared_point[:,None];db=bb-shared_point[:,None]
            ua=da/np.maximum(np.linalg.norm(da,axis=2,keepdims=True),1e-300)
            ub=db/np.maximum(np.linalg.norm(db,axis=2,keepdims=True),1e-300)
            na=ua.sum(axis=1);nb=ub.sum(axis=1)
            normal=na/np.maximum(np.linalg.norm(na,axis=1,keepdims=True),1e-300)-nb/np.maximum(np.linalg.norm(nb,axis=1,keepdims=True),1e-300)
            line=np.stack([-normal[:,1],normal[:,0]],axis=1)
            span=np.maximum(np.max(np.abs(da),axis=(1,2)),np.max(np.abs(db),axis=(1,2)))
            target=shared_point+line*span[:,None]
            p=np.broadcast_to(shared_point[:,None],aa.shape);q=np.broadcast_to(target[:,None],aa.shape)
            xa=orient2d(p,q,aa);xb=orient2d(p,q,bb)
            opposite=(np.all((xa==1)|sa[ids],axis=1)&np.all((xb==-1)|sb[ids],axis=1))|(np.all((xa==-1)|sa[ids],axis=1)&np.all((xb==1)|sb[ids],axis=1))
            good[ids]|=opposite
    return good

def morton_groups(lo,hi,leaf=8):
    n=len(lo); center=lo+(hi-lo)*0.5
    mn=center.min(axis=0); span=center.max(axis=0)-mn
    q=np.floor((center-mn)/np.where(span>0,span,1)*1023).astype(np.uint32)
    code=np.zeros(n,np.uint32)
    for bit in range(10):
        for axis in range(3):
            code|=((q[:,axis]>>bit)&1)<<(3*bit+axis)
    order=np.argsort(code,kind="stable")
    # Pad with repeat of last triangle, then mask duplicates by valid slot.
    lands=np.arange(math.ceil(n/leaf)*leaf)
    group=order[np.minimum(lands,n-1)].reshape(-1,leaf)
    valid=(lands<n).reshape(-1,leaf)
    return group,valid,lo[group].min(axis=1),hi[group].max(axis=1)

def grouped_batches(lo,hi,stats):
    t=time.perf_counter()
    groups,valid,glo,ghi=morton_groups(lo,hi)
    leaf=groups.shape[1]
    opts=[]
    for ax in range(3):
        order=np.argsort(glo[:,ax],kind="stable")
        end=np.searchsorted(glo[order,ax],ghi[order,ax]+s.TOL,side="right")
        # Include diagonal for within-group pairs.
        n=np.maximum(0,end-np.arange(len(groups)))
        opts.append((int(n.sum()),ax,order,n))
    work,ax,order,n=min(opts,key=lambda x:x[0])
    if work>40_000_000: raise InvalidInput("Solid group broad-phase work limit")
    stats.update(work=work,axes=[x[0] for x in opts],triangleChecks=0,groupCandidates=0)
    cum=np.r_[0,np.cumsum(n)]
    stats["broad"]+=time.perf_counter()-t
    for first in range(0,work,10000):
        t=time.perf_counter()
        ranks=np.arange(first,min(work,first+10000))
        ii=np.searchsorted(cum,ranks,side="right")-1
        jj=ii+ranks-cum[ii]
        gi,gj=order[ii],order[jj]
        keep=np.all((ghi[gj]>=glo[gi]-s.TOL)&(glo[gj]<=ghi[gi]+s.TOL),axis=1)
        gi,gj=gi[keep],gj[keep]
        stats["groupCandidates"]+=len(gi)
        for start in range(0,len(gi),1500):
            left=gi[start:start+1500];right=gj[start:start+1500]
            i=np.broadcast_to(groups[left,:,None],(len(left),leaf,leaf)).reshape(-1)
            j=np.broadcast_to(groups[right,None,:],(len(left),leaf,leaf)).reshape(-1)
            active=valid[left,:,None]&valid[right,None,:]
            active&=(left!=right)[:,None,None]|(groups[left,:,None]<groups[right,None,:])
            i,j=i[active.ravel()],j[active.ravel()]
            stats["triangleChecks"]+=len(i)
            if stats["triangleChecks"]>40_000_000: raise InvalidInput("Solid triangle broad-phase work limit")
            keep=np.all((hi[j]>=lo[i]-s.TOL)&(lo[j]<=hi[i]+s.TOL),axis=1)
            stats["broad"]+=time.perf_counter()-t
            yield i[keep],j[keep]
            t=time.perf_counter()

def fast_checks(v,f,stats):
    t=time.perf_counter(); tri=v[f]; lo=tri.min(axis=1); hi=tri.max(axis=1)
    stats.update(pairs=0,exact=0,broad=0,fast=0,exactTime=0)
    normals=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]); normals/=np.linalg.norm(normals,axis=1)[:,None]
    stats["broad"]+=time.perf_counter()-t
    for i,j in grouped_batches(lo,hi,stats):
        stats["pairs"]+=len(i)
        if stats["pairs"]>int(os.getenv("STUDY_PAIR_LIMIT","1000000")): raise InvalidInput("Solid triangle-pair work limit")
        t=time.perf_counter()
        a,b=tri[i],tri[j]; nn,kk=normals[i],normals[j]
        da=orient3d(b,a)
        db=orient3d(a,b)
        good=np.all(da==1,axis=1)|np.all(da==-1,axis=1)|np.all(db==1,axis=1)|np.all(db==-1,axis=1)
        eq=f[i,:,None]==f[j,None,:]
        sa=np.any(eq,axis=2); sb=np.any(eq,axis=1); shared=sa.sum(axis=1)
        good|=(shared==2)&(np.any((da!=0)&~sa,axis=1)|np.any((db!=0)&~sb,axis=1))
        good|=(shared==1)&(np.all((da==1)|sa,axis=1)|np.all((da==-1)|sa,axis=1)|np.all((db==1)|sb,axis=1)|np.all((db==-1)|sb,axis=1))
        rem=np.flatnonzero(~good)
        if len(rem):
            good[rem]=projected_separation(a[rem],b[rem],sa[rem],sb[rem],nn[rem],kk[rem])
        stats["fast"]+=time.perf_counter()-t
        t=time.perf_counter()
        for ai,bj in zip(i[~good],j[~good]):
            stats["exact"]+=1
            if stats["exact"]>15000: raise InvalidInput("Solid exact contact work limit")
            if not s.exact_contact(tri[ai],tri[bj],v[np.intersect1d(f[ai],f[bj])]):
                raise InvalidInput("Solid self-intersection or ambiguous triangle contact")
        stats["exactTime"]+=time.perf_counter()-t
    return stats["triangleChecks"],stats["pairs"]

def verified_attrs_batch(points,attrs,source_f,face_props):
    # Tightened numerical filter; any near-boundary or ill-conditioned case
    # uses unchanged scalar np.linalg.lstsq validator.
    n=len(source_f)
    for start in range(0,n,4096):
        sl=slice(start,start+4096)
        pf=points[sl]; ap=attrs[sl]; sf=source_f[sl]; fp=face_props[sl]
        basis=np.stack([sf[:,1]-sf[:,0],sf[:,2]-sf[:,0]],axis=-1)
        u,sv,vh=np.linalg.svd(basis,full_matrices=False)
        ok=(sv[:,1]>sv[:,0]*1e-6)&(sv[:,0]>1e-12)
        coeff=(np.swapaxes(vh,-1,-2)@((np.swapaxes(u,-1,-2)@np.swapaxes(pf-sf[:,:1],-1,-2))/np.maximum(sv[:,:,None],1e-300))).transpose(0,2,1)
        w=np.concatenate([1-coeff.sum(axis=2,keepdims=True),coeff],axis=2)
        pos=w@sf; expected=w@fp
        ok&=np.all(np.abs(pos-pf)<0.9e-7,axis=(1,2))&(w.min(axis=(1,2))>-0.9e-6)&(w.max(axis=(1,2))<1+0.9e-6)
        ok&=np.all(np.abs(ap-expected)<0.9e-6*(1+np.abs(expected)),axis=(1,2))
        for k in np.flatnonzero(~ok):s.verified_source_attrs(pf[k],ap[k],sf[k],fp[k])

def timed(fn,record,key):
    def inner(*args,**kwargs):
        t=time.perf_counter()
        try:return fn(*args,**kwargs)
        finally:record[key]=record.get(key,0)+time.perf_counter()-t
    return inner

def instrumentation():
    import inspect
    times={}
    s._topology=timed(s._topology,times,"topology")
    s.single_component=timed(s.single_component,times,"connected")
    s.verified_source_attrs=timed(s.verified_source_attrs,times,"source_attrs")
    s.source_manifold=timed(s.source_manifold,times,"source_total")
    # Measure actual native intersection, volume, subtraction, status and Mesh64 conversion.
    source=inspect.getsource(s.subtract)
    source=source.replace("    intersection = solid ^ cutter","    native_t=time.perf_counter()\n    intersection = solid ^ cutter")
    source=source.replace("    mesh = derived.to_mesh64()", "    mesh = derived.to_mesh64()\n    times['native_boolean']=time.perf_counter()-native_t\n    output_t=time.perf_counter()")
    source=source.replace("    output = writer.finish()", "    output = writer.finish()\n    times['output_encoding']=time.perf_counter()-output_t\n    verify_t=time.perf_counter()")
    source=source.replace("    return output,", "    times['postcheck']=time.perf_counter()-verify_t\n    return output,")
    if os.getenv("BATCH_ATTRS")=="1":
        s.__dict__["verified_attrs_batch"]=timed(verified_attrs_batch,times,"batch_attrs")
        start=source.index("            for j, f in enumerate(faces):")
        end=source.index("            used, remap",start)
        source=source[:start]+"""            olds=np.asarray(face_ids[start:end],dtype=np.int64)
            require((olds>=0).all() and (olds<len(face_xyz)).all(), "Unknown source face provenance")
            verified_attrs_batch(outv[faces,:3],outv[faces,3:],face_xyz[olds],face_attrs[olds])
            provenance_checked+=len(faces)
"""+source[end:]
    s.__dict__["times"]=times
    exec(source,s.__dict__)
    return times

def metrics():
    if os.name=="nt":
        import ctypes
        from ctypes import wintypes as w
        class C(ctypes.Structure):
            _fields_=[("cb",w.DWORD),("PageFaultCount",w.DWORD)]+[(i,ctypes.c_size_t) for i in "PeakWorkingSetSize WorkingSetSize QuotaPeakPagedPoolUsage QuotaPagedPoolUsage QuotaPeakNonPagedPoolUsage QuotaNonPagedPoolUsage PagefileUsage PeakPagefileUsage".split()]
        c=C();c.cb=ctypes.sizeof(c)
        ctypes.windll.kernel32.GetCurrentProcess.restype=w.HANDLE
        handle=ctypes.windll.kernel32.GetCurrentProcess()
        ctypes.windll.psapi.GetProcessMemoryInfo.argtypes=[w.HANDLE,ctypes.POINTER(C),w.DWORD]
        ctypes.windll.psapi.GetProcessMemoryInfo.restype=w.BOOL
        ctypes.windll.psapi.GetProcessMemoryInfo(handle,ctypes.byref(c),c.cb)
        return {"peakRssBytes":c.PeakWorkingSetSize}
    import resource
    info=resource.getrusage(resource.RUSAGE_SELF)
    return {"peakRssBytes":info.ru_maxrss*1024,"processCpuSeconds":info.ru_utime+info.ru_stime}

def main():
    mode=sys.argv[1]; sub=int(sys.argv[2])
    if len(sys.argv)>3 and sys.argv[3]=="cabinet":
        mesh=s.tm.creation.box(extents=[2,1.6,1.2])
        for _ in range(sub):mesh=mesh.subdivide()
    else:mesh=s.tm.creation.icosphere(subdivisions=sub,radius=1)
    d=enc(mesh.vertices,mesh.faces); print(json.dumps({"mode":mode,"N":len(mesh.faces),"source":hashlib.sha256(d).hexdigest()}),flush=True)
    rows=[]; exact=s.exact_contact
    if mode=="fast":
        def validator(v,f):
            stats={}; t=time.perf_counter()
            try:return fast_checks(v,f,stats)
            finally:
                stats.update(N=len(f),total=time.perf_counter()-t); rows.append(stats); print(json.dumps(stats),flush=True)
        s.require_no_self_intersection=validator
    else:
        orig=s.require_no_self_intersection
        def validator(v,f):
            t=time.perf_counter()
            try:
                work,pairs=orig(v,f)
                return work,pairs
            finally:print(json.dumps({"N":len(f),"total":time.perf_counter()-t}),flush=True)
        s.require_no_self_intersection=validator
    s.MAX_FACES=int(os.getenv("STUDY_SOURCE_LIMIT","100000"))
    s.MAX_OUTPUT=int(os.getenv("STUDY_OUTPUT_LIMIT","200000"))
    s.SWEEP_BUDGET=40_000_000
    s.PAIR_BUDGET=1_000_000
    times=instrumentation()
    t=time.perf_counter()
    try:
        out,result=s.subtract(d,{"shape":"ellipse","bbox":[0.54,0.56,0.63,0.64]},400,False)
        print(json.dumps({"passed":True,"time":time.perf_counter()-t,"phaseTimes":times,**metrics(),**result}),flush=True)
    except InvalidInput as e: print(json.dumps({"passed":False,"error":str(e),"time":time.perf_counter()-t,**metrics()}),flush=True)

if __name__=="__main__":main()
