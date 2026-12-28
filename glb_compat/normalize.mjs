// Offline, deterministic conversion of an already bounded binary GLB into a
// static core representation used only by the private rendering pipeline.
// Never writes back the source or follows external URIs.
import fs from 'node:fs/promises';
import { Accessor, NodeIO, Logger } from '@gltf-transform/core';
import {
  EXTMeshoptCompression, EXTMeshGPUInstancing, EXTTextureWebP,
  KHRDracoMeshCompression, KHRMeshQuantization, KHRTextureTransform,
} from '@gltf-transform/extensions';
import {convertPrimitiveToTriangles, dequantize, uninstance} from '@gltf-transform/functions';

const [input, output] = process.argv.slice(2);
if (!input || !output) process.exit(2);
const MAX_BYTES = 32 * 1024 * 1024;

async function main() {
  const raw = await fs.readFile(input);
  if (raw.length > MAX_BYTES) throw new Error('input too large');
  const jsonSize = raw.readUInt32LE(12);
  const meta = JSON.parse(raw.subarray(20,20+jsonSize).toString('utf8'));
  const used = new Set(meta.extensionsUsed || []);
  const io = new NodeIO().setAllowNetwork(false)
    .setLogger(new Logger(Logger.Verbosity.SILENT))
    .registerExtensions([
      KHRDracoMeshCompression, EXTMeshoptCompression, KHRMeshQuantization,
      KHRTextureTransform, EXTTextureWebP, EXTMeshGPUInstancing,
    ]);
  if (used.has('KHR_draco_mesh_compression')) {
    const {default:draco} = await import('draco3dgltf');
    io.registerDependencies({'draco3d.decoder':await draco.createDecoderModule()});
  }
  if (used.has('EXT_meshopt_compression')) {
    const {MeshoptDecoder} = await import('meshoptimizer');
    await MeshoptDecoder.ready;
    io.registerDependencies({'meshopt.decoder':MeshoptDecoder});
  }
  const doc = await io.readBinary(raw);
  const root = doc.getRoot();
  // Cross-check the decoded geometry against source accessor declarations before
  // any format conversions. A malformed decoder output never becomes a preview.
  const meshes = root.listMeshes();
  if(meshes.length!==meta.meshes.length) throw new Error('missing decoded mesh');
  for(let mi=0;mi<meshes.length;mi++){
    const prims=meshes[mi].listPrimitives(), authored=meta.meshes[mi].primitives;
    if(prims.length!==authored.length) throw new Error('missing primitive');
    for(let j=0;j<prims.length;j++){
      const p=prims[j], a=authored[j];
      if(p.getAttribute('POSITION')?.getCount()!==meta.accessors[a.attributes.POSITION].count)
        throw new Error('position count mismatch');
      if(a.indices!==undefined && p.getIndices()?.getCount()!==meta.accessors[a.indices].count)
        throw new Error('index count mismatch');
      for(const [semantic,id] of Object.entries(a.attributes)){
        if(p.getAttribute(semantic)?.getCount()!==meta.accessors[id].count)
          throw new Error('attribute count mismatch');
      }
    }
  }
  const extensions = root.listExtensionsUsed();
  for(const e of extensions) {
    if (e.extensionName === 'KHR_draco_mesh_compression' ||
        e.extensionName === 'EXT_meshopt_compression') e.dispose();
  }
  if(used.has('KHR_mesh_quantization')) await doc.transform(dequantize());
  if(used.has('EXT_mesh_gpu_instancing')) await doc.transform(uninstance());
  for(const mesh of root.listMeshes()) for(const prim of mesh.listPrimitives()){
    if(prim.getMode()===5||prim.getMode()===6) convertPrimitiveToTriangles(prim);
  }
  for(const a of root.listAccessors()) a.setSparse(false);
  // The VTK preview material contract currently uses the base color texture
  // and TEXCOORD_0. Bake each primitive's selected UV channel and affine
  // transform into a fresh accessor, with no geometry modifications.
  for(const mesh of root.listMeshes()) for(const prim of mesh.listPrimitives()) {
    const material = prim.getMaterial();
    const info = material?.getBaseColorTextureInfo();
    if(!info) continue;
    const t = info.getExtension('KHR_texture_transform');
    const channel = t?.getTexCoord() ?? info.getTexCoord();
    if(!t && channel === 0) continue;
    const source = prim.getAttribute('TEXCOORD_'+channel);
    if(!source || source.getElementSize() !== 2 ||
        source.getCount() !== prim.getAttribute('POSITION')?.getCount()) {
      throw new Error('invalid UV source');
    }
    const [ox,oy] = t?.getOffset() ?? [0,0];
    const [sx,sy] = t?.getScale() ?? [1,1];
    const angle = t?.getRotation() ?? 0;
    if (![ox,oy,sx,sy,angle].every(v=>Number.isFinite(v)&&Math.abs(v)<=1e6)) throw new Error('invalid UV transform');
    const c=Math.cos(angle), s=Math.sin(angle), array=new Float32Array(source.getCount()*2);
    for(let k=0;k<source.getCount();k++){
      const [u,v]=source.getElement(k,[]);
      array[2*k]=ox+c*sx*u-s*sy*v;array[2*k+1]=oy+s*sx*u+c*sy*v;
      if(!Number.isFinite(array[2*k])||!Number.isFinite(array[2*k+1])) throw new Error('invalid UV');
    }
    const acc=doc.createAccessor().setType(Accessor.Type.VEC2).setArray(array).setBuffer(source.getBuffer());
    prim.setAttribute('TEXCOORD_0',acc);
  }
  // Shared material info must be changed only after all primitives bake it.
  for(const m of root.listMaterials()) {
    const info=m.getBaseColorTextureInfo();
    if(info) {info.setTexCoord(0);info.setExtension('KHR_texture_transform',null);}
  }
  for(const e of root.listExtensionsUsed()) {
    if(e.extensionName==='KHR_texture_transform' || e.extensionName==='EXT_texture_webp') e.dispose();
  }
  // NodeIO emits a single embedded GLB without compression; Python then
  // verifies counts, indices, textures, world instances and full byte bounds.
  const bytes=await io.writeBinary(doc);
  if(bytes.byteLength>MAX_BYTES) throw new Error('canonical size beyond budget');
  await fs.writeFile(output,bytes,{flag:'wx'});
}
try { await main(); } catch { process.exitCode=3; }
