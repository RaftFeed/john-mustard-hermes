import * as THREE from './vendor/three.module.js';
import { AsciiEffect } from './vendor/AsciiEffect.js';

// A shallow print in 3D space, not a reconstructed character mesh.
// Reuse one renderer. Bound ASCII redraws and suspend when hidden or offscreen.
const renderer = new THREE.WebGLRenderer({ alpha:true, antialias:true, powerPreference:'low-power' });
renderer.setPixelRatio(Math.min(devicePixelRatio,1.5));
renderer.setClearColor(0x000000,1);
renderer.outputColorSpace=THREE.SRGBColorSpace;
renderer.domElement.setAttribute('aria-hidden','true');
const effect=new AsciiEffect(renderer,'  .:;ox%#@',{resolution:.4,invert:true});
effect.domElement.className='ascii-effect';
effect.domElement.setAttribute('aria-hidden','true');
const scene=new THREE.Scene();
const camera=new THREE.PerspectiveCamera(33,1,.1,30);
camera.position.z=5.7;
const portrait=new THREE.Group();scene.add(portrait);
let host,ready=false,frame=0,visible=false,paused=false,lost=false,last=0,nodAt=-Infinity;
let targetX=0,targetY=0,toggle,hint,hintTimer;
const motion={time:{value:0},ripple:{value:0}};
const reduced=matchMedia('(prefers-reduced-motion: reduce)');
function canMove(){return host?.isConnected&&ready&&visible&&!document.hidden&&!reduced.matches&&!paused&&!lost;}
function draw(){if(host?.isConnected&&!document.hidden&&!lost)effect.render(scene,camera);}
function animate(now){
 frame=0;if(!canMove())return;
 const step=matchMedia('(pointer:coarse)').matches?80:50;
 if(now-last>=step){
  const dt=Math.min((now-last)/1000,.1);last=now;
  const blend=1-Math.exp(-dt*7), t=now/1000;
  const nod=Math.max(0,1-(now-nodAt)/1100);
  portrait.rotation.y+=(targetY+Math.sin(t*.55)*.025-portrait.rotation.y)*blend;
  portrait.rotation.x+=(targetX+(nod>0?Math.sin((now-nodAt)/1100*Math.PI)*nod*.14:0)-portrait.rotation.x)*blend;
  portrait.position.y=Math.sin(t*.8)*.035;
  motion.time.value=t;motion.ripple.value=nod;
  draw();
 }
 frame=requestAnimationFrame(animate);
}
function requestRender(){if(!frame){draw();if(canMove()){last=performance.now();frame=requestAnimationFrame(animate);}}}
function stop(){cancelAnimationFrame(frame);frame=0;}
function syncMotion(){stop();if(!canMove())reset();motion.ripple.value=0;if(!canMove()){portrait.rotation.set(0,0,0);portrait.position.y=0;draw();}else requestRender();}
const visibility=new IntersectionObserver(entries=>{visible=entries[0].isIntersecting;syncMotion();});
const observer=new ResizeObserver(entries=>{
 const {width,height}=entries[0].contentRect;
 if(width&&height){effect.setSize(width,height);camera.aspect=width/height;camera.position.z=5.7*Math.max(1,.8/camera.aspect);camera.updateProjectionMatrix();requestRender();}
});
const image=new THREE.TextureLoader().loadAsync('/dashboard/assets/john-marston.jpg').then(texture=>{
 texture.colorSpace=THREE.SRGBColorSpace;
 const ratio=texture.image.width/texture.image.height;
 // Lift the portrait midtones while keeping its dark background empty.
 const material=new THREE.MeshBasicMaterial({map:texture,side:THREE.DoubleSide});
 material.onBeforeCompile=shader=>{
  shader.uniforms.johnTime=motion.time;shader.uniforms.johnRipple=motion.ripple;
  shader.vertexShader='uniform float johnTime; uniform float johnRipple;\n'+shader.vertexShader;
  shader.vertexShader=shader.vertexShader.replace('#include <begin_vertex>',`#include <begin_vertex>
   float distanceFromCenter=length(uv-vec2(.5));
   transformed.z+=sin(uv.y*8.0+johnTime*1.5)*.025+sin(distanceFromCenter*24.0-johnTime*9.0)*johnRipple*.16;
  `);
  shader.fragmentShader=shader.fragmentShader.replace('#include <map_fragment>',`#include <map_fragment>
   float luminance=dot(diffuseColor.rgb,vec3(.2126,.7152,.0722));
   // Reject the nearly-black backdrop before lifting facial shadows.
   float subject=smoothstep(.008,.025,luminance);
   diffuseColor.rgb=vec3(pow(clamp(luminance*1.65,0.0,1.0),.45)*subject);
  `);
 };
 const mesh=new THREE.Mesh(new THREE.PlaneGeometry(3.45*ratio,3.45,48,48),material);
 portrait.add(mesh);ready=true;if(host?.isConnected)host.dataset.loaded='true';requestRender();
}).catch(()=>{/* The HTML illustration remains when WebGL cannot load its texture. */});
function move(event){
 if(!canMove())return;
 const rect=host.getBoundingClientRect();
 host.style.setProperty('--tilt-y',(((event.clientX-rect.left)/rect.width-.5)*14)+'deg');
 host.style.setProperty('--tilt-x',(-((event.clientY-rect.top)/rect.height-.5)*12)+'deg');
 host.dataset.tilt='true';
 host.style.setProperty('--pointer-x',((event.clientX-rect.left)/rect.width*100)+'%');
 host.style.setProperty('--pointer-y',((event.clientY-rect.top)/rect.height*100)+'%');
 targetY=(event.clientX-rect.left-rect.width/2)/rect.width*.25;
 targetX=(event.clientY-rect.top-rect.height/2)/rect.height*.10;
}
function reset(){targetX=0;targetY=0;if(host){host.style.removeProperty("--tilt-x");host.style.removeProperty("--tilt-y");delete host.dataset.tilt;}}
function turn(){
 if(!host)return;
 if(canMove())nodAt=performance.now();
 clearTimeout(hintTimer);hint.textContent='John Mustard. Dew dew dew.';
 hintTimer=setTimeout(()=>{if(hint)hint.textContent='Gerakkan pointer. Klik untuk menyapa.';},2200);
}
function toggleMotion(){paused=!paused;toggle.textContent=paused?'Lanjutkan gerak':'Jeda gerak';toggle.setAttribute('aria-pressed',String(paused));syncMotion();}
export function mountPortrait(target){
 unmountPortrait();host=target;host.append(effect.domElement);if(ready)host.dataset.loaded='true';
 hint=host.parentElement.querySelector('.portrait-hint');
 toggle=document.createElement('button');toggle.type='button';toggle.className='portrait-motion';toggle.textContent=paused?'Lanjutkan gerak':'Jeda gerak';toggle.setAttribute('aria-pressed',String(paused));toggle.setAttribute('aria-label','Jeda gerak potret John');toggle.addEventListener('click',toggleMotion);host.parentElement.append(toggle);
 observer.observe(host);visibility.observe(host);host.addEventListener('pointermove',move);host.addEventListener('pointerleave',reset);host.addEventListener('click',turn);image.then(requestRender);
}
export function unmountPortrait(){
 stop();clearTimeout(hintTimer);reset();if(!host)return;
 observer.unobserve(host);visibility.unobserve(host);host.removeEventListener('pointermove',move);host.removeEventListener('pointerleave',reset);host.removeEventListener('click',turn);effect.domElement.remove();toggle?.remove();toggle=null;hint=null;host=null;visible=false;
}
reduced.addEventListener('change',syncMotion);document.addEventListener('visibilitychange',syncMotion);
renderer.domElement.addEventListener('webglcontextlost',event=>{event.preventDefault();lost=true;stop();if(host)delete host.dataset.loaded;});
renderer.domElement.addEventListener('webglcontextrestored',()=>{lost=false;if(host&&ready)host.dataset.loaded='true';syncMotion();});
