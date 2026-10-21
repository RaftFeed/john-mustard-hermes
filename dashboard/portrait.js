import * as THREE from './vendor/three.module.js';
import { AsciiEffect } from './vendor/AsciiEffect.js';

// A shallow print in 3D space, not a reconstructed character mesh.
// Reuse the renderer across polling; render only on resize or pointer input.
const renderer = new THREE.WebGLRenderer({ alpha:true, antialias:true, powerPreference:'low-power' });
renderer.setPixelRatio(Math.min(devicePixelRatio,1.5));
renderer.setClearColor(0x000000,1);
renderer.outputColorSpace=THREE.SRGBColorSpace;
renderer.domElement.setAttribute('aria-hidden','true');
const effect=new AsciiEffect(renderer,' .,:;ox%#@',{resolution:.25,invert:true});
effect.domElement.className='ascii-effect';
effect.domElement.setAttribute('aria-hidden','true');
const scene=new THREE.Scene();
const camera=new THREE.PerspectiveCamera(33,1,.1,30);
camera.position.z=5.7;
const portrait=new THREE.Group();scene.add(portrait);
let host,ready=false,frame=0;
const reduced=matchMedia('(prefers-reduced-motion: reduce)');
function requestRender(){if(!frame)frame=requestAnimationFrame(()=>{frame=0;if(host?.isConnected&&!document.hidden)effect.render(scene,camera);});}
const observer=new ResizeObserver(entries=>{
 const {width,height}=entries[0].contentRect;
 if(width&&height){effect.setSize(width,height);camera.aspect=width/height;camera.position.z=5.7*Math.max(1,.8/camera.aspect);camera.updateProjectionMatrix();requestRender();}
});
const image=new THREE.TextureLoader().loadAsync('/dashboard/assets/john-frontier.png').then(texture=>{
 texture.colorSpace=THREE.SRGBColorSpace;
 const ratio=texture.image.width/texture.image.height;
 const mesh=new THREE.Mesh(new THREE.PlaneGeometry(3.18*ratio,3.18),new THREE.MeshBasicMaterial({map:texture,transparent:true,depthWrite:false,side:THREE.DoubleSide}));
 portrait.add(mesh);ready=true;if(host?.isConnected)host.dataset.loaded='true';requestRender();
}).catch(()=>{/* The HTML illustration remains when WebGL cannot load its texture. */});
function move(event){
 if(reduced.matches)return;
 const rect=host.getBoundingClientRect();
 portrait.rotation.y=(event.clientX-rect.left-rect.width/2)/rect.width*.16;
 portrait.rotation.x=(event.clientY-rect.top-rect.height/2)/rect.height*.08;
 requestRender();
}
function reset(){portrait.rotation.set(0,0,0);requestRender();}
function turn(){if(reduced.matches)return;portrait.rotation.y=portrait.rotation.y>.1?-.16:.16;requestRender();}
export function mountPortrait(target){
 unmountPortrait();host=target;host.append(effect.domElement);if(ready)host.dataset.loaded='true';
 observer.observe(host);host.addEventListener('pointermove',move);host.addEventListener('pointerleave',reset);host.addEventListener('click',turn);image.then(requestRender);
}
export function unmountPortrait(){if(!host)return;observer.unobserve(host);host.removeEventListener('pointermove',move);host.removeEventListener('pointerleave',reset);host.removeEventListener('click',turn);effect.domElement.remove();host=null;}
reduced.addEventListener('change',reset);document.addEventListener('visibilitychange',requestRender);
renderer.domElement.addEventListener('webglcontextlost',event=>{event.preventDefault();if(host)delete host.dataset.loaded;});
renderer.domElement.addEventListener('webglcontextrestored',()=>{if(host&&ready)host.dataset.loaded='true';requestRender();});
