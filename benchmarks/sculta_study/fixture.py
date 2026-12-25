import json,struct,math,sys,pathlib
r=pathlib.Path(sys.argv[1]); b=(r/'source.glb').read_bytes(); n=struct.unpack_from('<I',b,12)[0]; j=json.loads(b[20:20+n]); chunk=b[20+n:]
def pack(path,j,chunk):
    js=json.dumps(j,separators=(',',':')).encode(); js+=b' '*(-len(js)%4)
    path.write_bytes(struct.pack('<4sII I4s',b'glTF',2,20+len(js)+len(chunk),len(js),b'JSON')+js+chunk)
for m in j['materials']:
    if 'baseColorTexture' in m.get('pbrMetallicRoughness',{}):
        m['pbrMetallicRoughness']['metallicRoughnessTexture']={'index':0}
        m['normalTexture']={'index':0}
        m['occlusionTexture']={'index':0}
pack(r/'pbr-maps.glb',j,chunk)
def sphere(path,lat,lon):
    # Closed, indexed sphere; poles unique; no authored normals for this importer-limit test.
    v=[(0,1,0)]
    for i in range(1,lat):
        phi=math.pi*i/lat
        v.extend((math.sin(phi)*math.cos(2*math.pi*k/lon),math.cos(phi),math.sin(phi)*math.sin(2*math.pi*k/lon)) for k in range(lon))
    bottom=len(v); v.append((0,-1,0)); f=[]
    for k in range(lon):
        nk=(k+1)%lon; f.append((0,1+nk,1+k))
        for i in range(lat-2):
            a=1+i*lon+k; b=1+i*lon+nk; c=a+lon; d=b+lon; f.extend([(a,b,c),(b,d,c)])
        a=1+(lat-2)*lon+k; b=1+(lat-2)*lon+nk; f.append((a,b,bottom))
    # orientation depends on parameter sweep, but closed either way; enforce outward signed volume
    volume=sum((v[a][0]*(v[b][1]*v[c][2]-v[b][2]*v[c][1])+v[a][1]*(v[b][2]*v[c][0]-v[b][0]*v[c][2])+v[a][2]*(v[b][0]*v[c][1]-v[b][1]*v[c][0]))/6 for a,b,c in f)
    if volume<0: f=[(c,b,a) for a,b,c in f]
    vb=b''.join(struct.pack('<3f',*x) for x in v); ib=b''.join(struct.pack('<3I',*x) for x in f); raw=vb+ib
    j={'asset':{'version':'2.0'},'scene':0,'scenes':[{'nodes':[0]}],'nodes':[{'mesh':0}],'meshes':[{'primitives':[{'attributes':{'POSITION':0},'indices':1}]}],'buffers':[{'byteLength':len(raw)}],'bufferViews':[{'buffer':0,'byteOffset':0,'byteLength':len(vb),'target':34962},{'buffer':0,'byteOffset':len(vb),'byteLength':len(ib),'target':34963}],'accessors':[{'bufferView':0,'componentType':5126,'count':len(v),'type':'VEC3','min':[-1,-1,-1],'max':[1,1,1]},{'bufferView':1,'componentType':5125,'count':len(f)*3,'type':'SCALAR'}]}
    pack(path,j,struct.pack('<I4s',len(raw),b'BIN\0')+raw)
    print(path.name,len(v),len(f),path.stat().st_size)
sphere(r/'sphere-202k.glb',320,320)
