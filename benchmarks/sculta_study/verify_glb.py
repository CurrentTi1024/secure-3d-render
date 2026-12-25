"""Read native GLB JSON/BIN (no engine or external dependency). Assert observed loss."""
import sys, pathlib, struct, json, hashlib

r = pathlib.Path(sys.argv[1])
def inspect(name):
    data=(r/(name+'.glb')).read_bytes()
    magic,version,total=struct.unpack_from('<4sII',data)
    assert (magic,version,total)==(b'glTF',2,len(data))
    n,kind=struct.unpack_from('<I4s',data,12)
    assert kind==b'JSON'
    j=json.loads(data[20:20+n])
    bin=data[28+n:]
    images=[]
    for image in j.get('images',[]):
        if 'bufferView' in image:
            view=j['bufferViews'][image['bufferView']]
            off=view.get('byteOffset',0)
            images.append(hashlib.sha256(bin[off:off+view['byteLength']]).hexdigest())
    ps=[p for m in j['meshes'] for p in m['primitives']]
    faces=sum(j['accessors'][p['indices']]['count']//3 if 'indices'in p else j['accessors'][p['attributes']['POSITION']]['count']//3 for p in ps)
    return dict(name=name, bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), faces=faces, primitives=len(ps), imageSHA256=images,
                attributes=[sorted(p['attributes']) for p in ps], materials=j.get('materials',[]))
rows={s:inspect(s) for s in ['source','pbr-maps','roundtrip','pbr','cut','sphere-202k']}
src=rows['source']; rt=rows['roundtrip']; pbr=rows['pbr']; cut=rows['cut']
assert src['faces']==rt['faces']==12
assert len(src['imageSHA256'])==1 and src['imageSHA256']==rt['imageSHA256']
assert rt['primitives']==2 and len(rt['materials'])==2
assert rows['pbr-maps']['materials'][0]['normalTexture']
assert rows['pbr-maps']['materials'][0]['occlusionTexture']
assert rows['pbr-maps']['materials'][0]['pbrMetallicRoughness']['metallicRoughnessTexture']
assert all('normalTexture' not in m and 'occlusionTexture' not in m and 'metallicRoughnessTexture' not in m.get('pbrMetallicRoughness',{}) for m in pbr['materials'])
assert cut['faces']==32 and not cut['imageSHA256']
assert all('TEXCOORD_0' not in a for a in cut['attributes'])
assert all('baseColorTexture' not in m.get('pbrMetallicRoughness',{}) for m in cut['materials'])
assert rows['sphere-202k']['faces']==204160
assert 'exceeds max face budget (200000)' in (r/'over-budget.err').read_text()
assert not (r/'over-budget.glb').exists()
out=json.dumps(rows, indent=2, ensure_ascii=False)
(r/'glb-results.json').write_text(out,encoding='utf-8')
print('Verified: small boolean succeeds; no-op preserves base-color PNG bytes; cut loses UV and base texture; PBR feature maps discarded; >200k import rejected.')
