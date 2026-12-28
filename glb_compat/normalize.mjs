// Offline, deterministic conversion of an already bounded binary GLB into a
// static core representation used only by the private rendering pipeline.
// Never writes back the source or follows external URIs.
import fs from 'node:fs/promises';
import path from 'node:path';
import vm from 'node:vm';
import {createRequire} from 'node:module';
import {PNG} from 'pngjs';
import { Accessor, NodeIO, Logger } from '@gltf-transform/core';
import {
  EXTMeshoptCompression, EXTMeshGPUInstancing, EXTTextureWebP,
  KHRDracoMeshCompression, KHRMeshQuantization, KHRTextureTransform, KHRTextureBasisu,
} from '@gltf-transform/extensions';
import {convertPrimitiveToTriangles, dequantize, uninstance} from '@gltf-transform/functions';

const [input, output, mode = "preview"] = process.argv.slice(2);
if (!input || !output) process.exit(2);
const MAX_BYTES = 32 * 1024 * 1024;
const MAX_TEXTURE_PIXELS = 32_000_000;
const KTX2_MAGIC = Buffer.from([0xab,0x4b,0x54,0x58,0x20,0x32,0x30,0xbb,0x0d,0x0a,0x1a,0x0a]);
class BudgetError extends Error {}

async function basisModule() {
  // Three ships the official pinned Basis transcoder, but its Emscripten
  // wrapper is CommonJS within an ESM package. Load only this trusted local
  // dependency, never code/paths from the uploaded asset or a CDN.
  const require = createRequire(import.meta.url);
  const script = require.resolve('three/examples/jsm/libs/basis/basis_transcoder.js');
  const wasm = path.join(path.dirname(script), 'basis_transcoder.wasm');
  const mod = {exports:{}};
  const factory = vm.runInThisContext('(function(require,module,exports,__filename,__dirname){'+
    await fs.readFile(script,'utf8')+'\n})', {filename:script});
  factory(require,mod,mod.exports,script,path.dirname(script));
  const basis = await mod.exports({wasmBinary:await fs.readFile(wasm)});
  basis.initializeBasis();
  return basis;
}

function checkedKTX2(raw) {
  const b = Buffer.from(raw.buffer,raw.byteOffset,raw.byteLength);
  if(b.length < 104 || !b.subarray(0,12).equals(KTX2_MAGIC)) throw new Error('invalid KTX2');
  const width=b.readUInt32LE(20), height=b.readUInt32LE(24), levels=b.readUInt32LE(40);
  if(!width || !height || b.readUInt32LE(28)!==0 || b.readUInt32LE(32)>1 ||
      b.readUInt32LE(36)!==1 || !levels || levels>13 || b.readUInt32LE(12)!==0 ||
      80+levels*24>b.length) throw new Error('invalid Basis texture');
  if(width>4096||height>4096||width*height>MAX_TEXTURE_PIXELS) throw new BudgetError('texture budget');
  for(let l=0;l<levels;l++){
    const off=b.readBigUInt64LE(80+24*l), size=b.readBigUInt64LE(88+24*l), rawSize=b.readBigUInt64LE(96+24*l);
    if(off+size>BigInt(b.length)||size===0n) throw new Error('invalid KTX2 level');
    if(rawSize>BigInt(128*1024*1024)) throw new BudgetError('KTX2 level budget');
  }
  return {width,height,levels};
}

async function transcodeBasisTextures(textures) {
  if(!textures.length) throw new Error('missing embedded KTX2');
  const exact=mode.endsWith('exact');
  let pixels=0, outputBytes=0;
  const dims=textures.map(texture=>{
    const raw=texture.raw;
    if(!raw) throw new Error('missing KTX2');
    const d=checkedKTX2(raw);
    pixels+=d.width*d.height;
    return d;
  });
  // Preview may choose an authored lower mip, never invent missing pixels.
  // Exact derived mode still refuses excess decoded texture capacity instead
  // of silently lowering texture resolution. Original archived bytes remain.
  if(exact && pixels>MAX_TEXTURE_PIXELS) throw new BudgetError('texture pixel budget');
  const mipSize=(n,l)=>Math.max(1,n>>l);
  let level=0;
  while(pixels>MAX_TEXTURE_PIXELS && !exact){
    if(!dims.some(d=>d.levels>level+1)) break;
    level++;
    pixels=dims.reduce((sum,d)=>sum+mipSize(d.width,Math.min(level,d.levels-1))*mipSize(d.height,Math.min(level,d.levels-1)),0);
  }
  if(pixels>MAX_TEXTURE_PIXELS) throw new BudgetError('texture pixel budget');
  const basis=await basisModule();
  for(let i=0;i<textures.length;i++){
    const t=textures[i], {width,height,levels}=dims[i];
    const mip=Math.min(level,levels-1), w=mipSize(width,mip), h=mipSize(height,mip);
    const ktx=new basis.KTX2File(t.raw);
    try {
      if(!ktx.isValid() || !(ktx.isETC1S()||ktx.isUASTC()) || ktx.getWidth()!==width ||
          ktx.getHeight()!==height || !ktx.startTranscoding()) throw new Error('invalid KTX2 codec');
      const size=ktx.getImageTranscodedSizeInBytes(mip,0,0,13); // Basis RGBA32
      if(size!==w*h*4) throw new Error('KTX2 RGBA size mismatch');
      const rgba=new Uint8Array(size);
      if(!ktx.transcodeImage(rgba,mip,0,0,13,0,-1,-1)) throw new Error('KTX2 transcode failed');
      const png=PNG.sync.write({width:w,height:h,data:Buffer.from(rgba)}, {colorType:6});
      outputBytes+=png.length;
      if(outputBytes>MAX_BYTES) throw new BudgetError('decoded texture file budget');
      t.png=png;
    } finally { ktx.close(); ktx.delete(); }
  }
}


async function basisOnly(raw,meta,jsonSize) {
  // Isolate the Basis WASM reservation from Draco/Meshopt. This stage only
  // replaces approved embedded KTX2 image payloads and texture source refs.
  const bin=raw.subarray(28+jsonSize,28+jsonSize+meta.buffers[0].byteLength);
  const textures=[];
  for(let i=0;i<(meta.images??[]).length;i++){
    const image=meta.images[i];
    if(image.mimeType!=='image/ktx2') continue;
    const view=meta.bufferViews[image.bufferView], off=view?.byteOffset??0;
    if(!view||view.buffer!==0||off+view.byteLength>bin.length) throw new Error('invalid embedded KTX2 view');
    textures.push({index:i,raw:bin.subarray(off,off+view.byteLength)});
  }
  await transcodeBasisTextures(textures);
  const chunks=[bin];let length=bin.length;
  for(const texture of textures){
    const pad=(4-length%4)%4;chunks.push(Buffer.alloc(pad));length+=pad;
    const view=meta.bufferViews.length;
    meta.bufferViews.push({buffer:0,byteOffset:length,byteLength:texture.png.length});
    meta.images[texture.index]={...meta.images[texture.index],bufferView:view,mimeType:'image/png'};
    chunks.push(texture.png);length+=texture.png.length;
    if(length>MAX_BYTES) throw new BudgetError('decoded file budget');
  }
  for(const t of meta.textures??[]){
    const extension=t.extensions?.KHR_texture_basisu;
    if(!extension) continue;
    if(!textures.some(x=>x.index===extension.source)) throw new Error('missing Basis texture source');
    t.source=extension.source;
    delete t.extensions.KHR_texture_basisu;
    if(Object.keys(t.extensions).length===0) delete t.extensions;
  }
  for(const key of ['extensionsUsed','extensionsRequired']){
    if(!meta[key]) continue;
    meta[key]=meta[key].filter(x=>x!=='KHR_texture_basisu');
    if(meta[key].length===0) delete meta[key];
  }
  meta.buffers[0].byteLength=length;
  const header=Buffer.from(JSON.stringify(meta)), hp=Buffer.alloc((4-header.length%4)%4,0x20);
  const paddedLength=length+(4-length%4)%4;
  const total=28+header.length+hp.length+paddedLength;
  if(total>MAX_BYTES) throw new BudgetError('decoded file budget');
  const prefix=Buffer.alloc(20), binHeader=Buffer.alloc(8);
  prefix.write('glTF');prefix.writeUInt32LE(2,4);prefix.writeUInt32LE(total,8);
  prefix.writeUInt32LE(header.length+hp.length,12);prefix.write('JSON',16);
  binHeader.writeUInt32LE(paddedLength);binHeader.write('BIN\0',4);
  await fs.writeFile(output,Buffer.concat([prefix,header,hp,binHeader,...chunks,Buffer.alloc(paddedLength-length)]),{flag:'wx'});
}

async function main() {
  const raw = await fs.readFile(input);
  if (raw.length > MAX_BYTES) throw new Error('input too large');
  const jsonSize = raw.readUInt32LE(12);
  const meta = JSON.parse(raw.subarray(20,20+jsonSize).toString('utf8'));
  if(mode.startsWith("basis-")) return basisOnly(raw,meta,jsonSize);
  const used = new Set(meta.extensionsUsed || []);
  const io = new NodeIO().setAllowNetwork(false)
    .setLogger(new Logger(Logger.Verbosity.SILENT))
    .registerExtensions([
      KHRDracoMeshCompression, EXTMeshoptCompression, KHRMeshQuantization,
      KHRTextureTransform, EXTTextureWebP, EXTMeshGPUInstancing, KHRTextureBasisu,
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
  if (used.has('KHR_texture_basisu')) throw new Error('Basis textures must be decoded separately');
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
  // Preview consumes TEXCOORD_0 for base color. Exact derivatives instead
  // retain all authored UVs and tangents; a transformed core material map is
  // baked into a fresh UV channel rather than overwriting an existing one.
  const allPrims=root.listMeshes().flatMap(mesh=>mesh.listPrimitives());
  let nextUV=1+Math.max(0,...allPrims.flatMap(prim=>prim.listSemantics()
    .filter(s=>/^TEXCOORD_[0-9]+$/.test(s)).map(s=>Number(s.split('_')[1]))));
  function bakeUV(prim, info, destination) {
    const t=info.getExtension('KHR_texture_transform');
    const channel=t?.getTexCoord() ?? info.getTexCoord();
    const source=prim.getAttribute('TEXCOORD_'+channel);
    if(!source || source.getElementSize()!==2 || source.getCount()!==prim.getAttribute('POSITION')?.getCount())
      throw new Error('invalid UV source');
    const [ox,oy]=t?.getOffset()??[0,0], [sx,sy]=t?.getScale()??[1,1], angle=t?.getRotation()??0;
    if(![ox,oy,sx,sy,angle].every(v=>Number.isFinite(v)&&Math.abs(v)<=1e6)) throw new Error('invalid UV transform');
    const c=Math.cos(angle), s=Math.sin(angle), array=new Float32Array(source.getCount()*2);
    for(let k=0;k<source.getCount();k++){
      const [u,v]=source.getElement(k,[]);
      array[2*k]=ox+c*sx*u-s*sy*v;array[2*k+1]=oy+s*sx*u+c*sy*v;
      if(!Number.isFinite(array[2*k])||!Number.isFinite(array[2*k+1])) throw new Error('invalid UV');
    }
    const acc=doc.createAccessor().setType(Accessor.Type.VEC2).setArray(array).setBuffer(source.getBuffer());
    prim.setAttribute('TEXCOORD_'+destination,acc);
  }
  for(const m of root.listMaterials()) {
    const infos=mode==='exact' ? [m.getBaseColorTextureInfo(),m.getMetallicRoughnessTextureInfo(),
      m.getNormalTextureInfo(),m.getOcclusionTextureInfo(),m.getEmissiveTextureInfo()] : [m.getBaseColorTextureInfo()];
    const prims=allPrims.filter(prim=>prim.getMaterial()===m);
    for(const info of infos){
      if(!info) continue;
      const t=info.getExtension('KHR_texture_transform');
      if(!t && (mode==='exact'||info.getTexCoord()===0)) continue;
      const target=mode==='exact' ? nextUV++ : 0;
      if(target>31) throw new BudgetError('UV channel budget');
      for(const prim of prims) bakeUV(prim,info,target);
      info.setTexCoord(target);
      info.setExtension('KHR_texture_transform',null);
    }
  }
  for(const e of root.listExtensionsUsed()) {
    if(e.extensionName==='KHR_texture_transform' || e.extensionName==='EXT_texture_webp' ||
       e.extensionName==='KHR_texture_basisu') e.dispose();
  }
  // NodeIO emits a single embedded GLB without compression; Python then
  // verifies counts, indices, textures, world instances and full byte bounds.
  const bytes=await io.writeBinary(doc);
  if(bytes.byteLength>MAX_BYTES) throw new BudgetError('canonical size beyond budget');
  await fs.writeFile(output,bytes,{flag:'wx'});
}
try { await main(); } catch (error) { process.exitCode=error instanceof BudgetError || /out of memory|cannot allocate/i.test(String(error)) ? 4 : 3; }
