"""Compare research certificates and broad-phase against rational/brute-force references."""
from vector_study import (s, np, json, os, orient3d, projected_separation, grouped_batches, verified_attrs_batch, InvalidInput, instrumentation, fast_checks)
import pytest
rng=np.random.default_rng(42)
cases=[]
# Integer triangles, coplanar and noncoplanar, 0,1,2 shared vertices.
for shared in (0,1,2):
    for case in range(1400):
        a=rng.integers(-5,6,(3,3)).astype(float); b=rng.integers(-5,6,(3,3)).astype(float)
        if case%3==0:a[:,2]=b[:,2]=0
        if shared:b[:shared]=a[:shared]
        if not np.linalg.norm(np.cross(a[1]-a[0],a[2]-a[0])) or not np.linalg.norm(np.cross(b[1]-b[0],b[2]-b[0])):continue
        if case%5==0:
            a*=1e-9;b*=1e-9
        if case%5==1:
            a*=1e9;b*=1e9
        if case%5==2:
            a[:,2]*=1e-14;b[:,2]*=1e-14
        if case%5==3:
            a+=1e8;b+=1e8
        # Avoid duplicate nonshared coordinate in artificial test; topology IDs distinct.
        if any(np.array_equal(a[i],b[j]) for i in range(3) for j in range(3) if not(i==j and i<shared)):continue
        cases.append((a,b,shared))
# Carefully check all accepted sign certificates against exact rational contact.
A=np.array([a for a,b,k in cases]);B=np.array([b for a,b,k in cases]);K=np.array([k for a,b,k in cases])
da=orient3d(B,A);db=orient3d(A,B)
good=np.all(da==1,axis=1)|np.all(da==-1,axis=1)|np.all(db==1,axis=1)|np.all(db==-1,axis=1)
sa=np.arange(3)[None,:]<K[:,None];sb=sa
good|=(K==2)&(np.any((da!=0)&~sa,axis=1)|np.any((db!=0)&~sb,axis=1))
good|=(K==1)&(np.all((da==1)|sa,axis=1)|np.all((da==-1)|sa,axis=1)|np.all((db==1)|sb,axis=1)|np.all((db==-1)|sb,axis=1))
rem=np.flatnonzero(~good)
nn=np.cross(A[:,1]-A[:,0],A[:,2]-A[:,0]);kk=np.cross(B[:,1]-B[:,0],B[:,2]-B[:,0])
good[rem]=projected_separation(A[rem],B[rem],sa[rem],sb[rem],nn[rem],kk[rem])
oracle=np.array([s.exact_contact(a,b,a[:k]) for a,b,k in cases])
assert np.all(~good|oracle),np.flatnonzero(good&~oracle)
print(json.dumps({"pairCases":len(cases),"legal":int(oracle.sum()),"illegal":int((~oracle).sum()),"certifiedLegal":int(good.sum()),"falseAccept":int((good&~oracle).sum())}),flush=True)
# Broadphase candidate completeness and uniqueness incl coincident/elongated boxes.
total=0
for i in range(40):
    n=17+i*3; lo=rng.normal(size=(n,3)); size=np.abs(rng.normal(size=(n,3)))
    if i%2==0:size[:10,0]*=100
    if i%3==0:lo[:3]=lo[3];size[:3]=size[3]
    hi=lo+size; stats={"broad":0}
    got=[]
    for x,y in grouped_batches(lo,hi,stats):got.extend(tuple(sorted((int(a),int(b)))) for a,b in zip(x,y))
    want={(a,b) for a in range(n) for b in range(a+1,n) if np.all((hi[b]>=lo[a]-s.TOL)&(lo[b]<=hi[a]+s.TOL))}
    assert len(got)==len(set(got)) and set(got)==want
    total+=len(want)
print(json.dumps({"broadPhaseCases":40,"candidateMatches":total,"missing":0,"duplicates":0}),flush=True)
# Test batched source provenance against the original scalar validator for
# valid barycentric corners, out-of-triangle points and altered UV/normal.
matched=0
for k in range(300):
    sf=rng.normal(size=(3,3)); fp=rng.normal(size=(3,5))
    w=rng.uniform(size=(3,3));w/=w.sum(axis=1,keepdims=True)
    points=w@sf;attrs=w@fp
    if k%3==1:attrs[0,4]+=1e-4
    if k%3==2:points[0]+=0.02*np.cross(sf[1]-sf[0],sf[2]-sf[0])
    try:s.verified_source_attrs(points,attrs,sf,fp);scalar=True
    except InvalidInput:scalar=False
    try:verified_attrs_batch(points[None],attrs[None],sf[None],fp[None]);batch=True
    except InvalidInput:batch=False
    assert scalar==batch
    matched+=1
print(json.dumps({"provenanceCases":matched,"scalarBatchMismatches":0}),flush=True)
os.environ["BATCH_ATTRS"]="1"
instrumentation()
s.require_no_self_intersection=lambda v,f:fast_checks(v,f,{})
raise SystemExit(pytest.main(["-q","-p","no:cacheprovider","--import-mode=prepend",str(__import__("pathlib").Path(__file__).resolve().parents[1] / "test_solid_prism_study.py")]))
