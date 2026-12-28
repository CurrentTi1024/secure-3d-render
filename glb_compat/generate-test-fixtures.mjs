// Real codecs for reproducible regression models; not production runtime.
import fs from 'node:fs/promises';
import path from 'node:path';
import {NodeIO} from '@gltf-transform/core';
import {KHRDracoMeshCompression,EXTMeshoptCompression,KHRMeshQuantization,KHRTextureTransform,EXTTextureWebP} from '@gltf-transform/extensions';
import {draco,meshopt} from '@gltf-transform/functions';
import {MeshoptDecoder,MeshoptEncoder} from 'meshoptimizer';
import draco3d from 'draco3dgltf';
const [source, destination, webp]=process.argv.slice(2);
await MeshoptDecoder.ready; await MeshoptEncoder.ready;
const io=new NodeIO().setAllowNetwork(false).registerExtensions([KHRDracoMeshCompression,EXTMeshoptCompression,KHRMeshQuantization,KHRTextureTransform,EXTTextureWebP]).registerDependencies({'draco3d.decoder':await draco3d.createDecoderModule(),'draco3d.encoder':await draco3d.createEncoderModule(),'meshopt.decoder':MeshoptDecoder,'meshopt.encoder':MeshoptEncoder});
for(const mode of ['draco','meshopt','texture-transform','webp']){
 const doc=await io.readBinary(await fs.readFile(source));
 if(mode==='draco') await doc.transform(draco());
 if(mode==='meshopt') await doc.transform(meshopt({encoder:MeshoptEncoder,level:'medium'}));
 if(mode==='texture-transform'){
  const ext=doc.createExtension(KHRTextureTransform).setRequired(true);
  for(const m of doc.getRoot().listMaterials()){
   const info=m.getBaseColorTextureInfo();
   if(info&&m.getBaseColorTexture()) info.setExtension('KHR_texture_transform',ext.createTransform().setOffset([0.2,0.1]).setScale([0.5,0.7]).setRotation(0.3));
  }
 }
 if(mode==='webp'){
  doc.createExtension(EXTTextureWebP).setRequired(true);
  for(const t of doc.getRoot().listTextures()) t.setImage(await fs.readFile(webp)).setMimeType('image/webp');
 }
 await fs.writeFile(path.join(destination,mode+'.glb'),await io.writeBinary(doc));
}
