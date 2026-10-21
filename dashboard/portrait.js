import * as THREE from './vendor/three.module.js';
import { GLTFLoader } from './vendor/GLTFLoader.js';

// Reuse one renderer across overview polling; render only on input or resize.
const renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true, powerPreference: 'low-power' });
renderer.setPixelRatio(Math.min(devicePixelRatio, 1.5));
renderer.setClearColor(0x000000, 0);
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1;
renderer.domElement.setAttribute('aria-hidden', 'true');
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(33, 1, .1, 30);
camera.position.set(0, .04, 4.8);
const portrait = new THREE.Group();
scene.add(portrait);
scene.add(new THREE.AmbientLight(0xffffff, .3));
for (const [x,y,z,power] of [[-3,3,4,2.5],[3,1,-1,4],[1,-2,3,.6]]) {
  const light = new THREE.DirectionalLight(0xffffff,power);
  light.position.set(x,y,z);scene.add(light);
}
let host, ready = false, frame = 0;
const reduced = matchMedia('(prefers-reduced-motion: reduce)');
function render() { if(host?.isConnected && !document.hidden) renderer.render(scene,camera); }
function requestRender() { if(!frame) frame=requestAnimationFrame(()=>{frame=0;render();}); }
const observer = new ResizeObserver(entries=>{
  const {width,height} = entries[0].contentRect;
  if(width && height){renderer.setSize(width,height,false);camera.aspect=width/height;camera.updateProjectionMatrix();requestRender();}
});
const model = new GLTFLoader().loadAsync('/dashboard/assets/portrait.glb').then(gltf=>{
  const object = gltf.scene;
  const bounds = new THREE.Box3().setFromObject(object);
  const size = bounds.getSize(new THREE.Vector3());
  object.position.sub(bounds.getCenter(new THREE.Vector3()));
  const holder = new THREE.Group();holder.add(object);holder.scale.setScalar(2.55/size.y);
  object.traverse(mesh=>{if(mesh.isMesh){
    const materials=Array.isArray(mesh.material)?mesh.material:[mesh.material];
    for(const material of materials)material.dispose();
    mesh.material = new THREE.MeshStandardMaterial({color:0x777777,roughness:.5,metalness:.4});
  }});
  portrait.add(holder);portrait.rotation.set(0,-.38,0);ready=true;
  if(host?.isConnected)host.dataset.loaded='true';requestRender();
}).catch(()=>{ /* Typography stays visible when the model cannot load. */ });
function move(event) {
  if(reduced.matches)return;
  const rect=host.getBoundingClientRect();
  portrait.rotation.y=-.38+(event.clientX-rect.left-rect.width/2)/rect.width*.45;
  portrait.rotation.x=(event.clientY-rect.top-rect.height/2)/rect.height*.12;
  requestRender();
}
function reset(){portrait.rotation.set(0,-.38,0);requestRender();}
export function mountPortrait(target) {
  unmountPortrait();host=target;host.append(renderer.domElement);
  if(ready)host.dataset.loaded='true';
  observer.observe(host);host.addEventListener('pointermove',move);host.addEventListener('pointerleave',reset);
  model.then(requestRender);
}
export function unmountPortrait(){if(!host)return;observer.unobserve(host);host.removeEventListener('pointermove',move);host.removeEventListener('pointerleave',reset);renderer.domElement.remove();host=null;}
reduced.addEventListener('change',reset);
document.addEventListener('visibilitychange',requestRender);
renderer.domElement.addEventListener('webglcontextlost',event=>{event.preventDefault();if(host)delete host.dataset.loaded;});
renderer.domElement.addEventListener('webglcontextrestored',()=>{if(host&&ready)host.dataset.loaded='true';requestRender();});
