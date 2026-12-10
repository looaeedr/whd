import React, {useEffect, useRef, useState} from "react";
import {createRoot} from "react-dom/client";
import * as Three from "three";
import {OrbitControls} from "three/addons/controls/OrbitControls.js";

const names={box_body:"箱身",head:"封頭",tail:"封尾",lid:"前蓋",left_flat_cover:"左外蓋",right_flat_cover:"右外蓋",rear_flat_cover:"後外蓋"};
const displayName=part=>part.label||names[part.id]||part.id;
const layer={CUTTING:"#a0f1d8",BEND:"#f8bc71",MARKING:"#ee8ca7",BLIND_HOLE:"#df93e3",CHECK:"#f1d276"};

function Flat({part}) {
  const points=part.flat.flatMap(p=>p.points || (p.kind==="circle" ?
    [[p.center[0]-p.radius,p.center[1]-p.radius],[p.center[0]+p.radius,p.center[1]+p.radius]] : []));
  const xs=points.map(p=>p[0]), ys=points.map(p=>-p[1]);
  const x=Math.min(...xs), y=Math.min(...ys), w=Math.max(...xs)-x, h=Math.max(...ys)-y;
  const pad=Math.max(w,h)*.06 || 1;
  return <svg viewBox={[x-pad,y-pad,w+2*pad,h+2*pad].join(" ")} aria-label={displayName(part)}>
    {part.flat.map((p,i)=>{
      const style={stroke:layer[p.layer]||"#aac7df",fill:"none",vectorEffect:"non-scaling-stroke",
        strokeWidth:1.4,strokeDasharray:p.layer==="BEND"?"5 4":undefined};
      if(p.kind==="circle")return <circle key={i} {...style} cx={p.center[0]} cy={-p.center[1]} r={p.radius}/>;
      if(p.kind==="text")return <text key={i} x={p.center[0]} y={-p.center[1]} fontSize={p.size} fill={style.stroke}>{p.text}</text>;
      const ps=p.points.map(([x,y])=>x+","+(-y)).join(" ");
      return p.closed?<polygon key={i} {...style} points={ps}/>:<polyline key={i} {...style} points={ps}/>;
    })}
  </svg>;
}

function View({parts,auxiliary,selected,hidden,select}) {
  const element=useRef(null), state=useRef(null);
  useEffect(()=>{
    const node=element.current;
    let renderer;
    try { renderer=new Three.WebGLRenderer({antialias:true}); }
    catch { window.chrome?.webview?.postMessage("no-webgl"); return; }
    renderer.setPixelRatio(Math.min(devicePixelRatio || 1,2));
    renderer.setClearColor(0x0d1929);
    node.append(renderer.domElement);
    const scene=new Three.Scene(), box=new Three.Box3(), meshes=[];
    for(const [part,selectable] of [...parts.map(p=>[p,true]),...auxiliary.map(p=>[p,false])]){
      const geo=new Three.BufferGeometry();
      geo.setAttribute("position",new Three.Float32BufferAttribute(part.triangles.flat(2),3));
      geo.computeVertexNormals(); geo.computeBoundingBox(); box.union(geo.boundingBox);
      const mesh=new Three.Mesh(geo,new Three.MeshStandardMaterial({color:0x52758c,roughness:.72,side:Three.DoubleSide}));
      mesh.userData.id=part.id;
      mesh.userData.selectable=selectable;
      scene.add(mesh); meshes.push(mesh);
    }
    const center=box.getCenter(new Three.Vector3()), size=box.getSize(new Three.Vector3()).length();
    const camera=new Three.PerspectiveCamera(39,1,Math.max(size*.001,.01),size*24);
    const orbit=new OrbitControls(camera,renderer.domElement);
    orbit.target.copy(center); orbit.rotateSpeed=.65;
    camera.position.copy(center).add(new Three.Vector3(1.2,.8,1.6).multiplyScalar(size));
    orbit.minDistance=size*.35; orbit.maxDistance=size*8;
    const lamp=new Three.DirectionalLight(0xfffbef,2.2);lamp.position.set(2,3,4);
    scene.add(lamp,new Three.HemisphereLight(0xe0efff,0x324352,2.2));
    let width=0,height=0,ready=false;
    const paint=()=>{
      if(width<1||height<1)return;
      renderer.render(scene,camera);
      if(!ready){ready=true; window.chrome?.webview?.postMessage("ready");}
    };
    const resize=new ResizeObserver(()=>{
      width=node.clientWidth; height=node.clientHeight;
      if(width<1||height<1)return;
      camera.aspect=width/height;camera.updateProjectionMatrix();renderer.setSize(width,height);paint();
    });
    const ray=new Three.Raycaster(); let start;
    const down=e=>{start=[e.clientX,e.clientY];};
    const up=e=>{
      if(!start||Math.hypot(start[0]-e.clientX,start[1]-e.clientY)>5)return;
      const r=node.getBoundingClientRect();
      ray.setFromCamera(new Three.Vector2((e.clientX-r.x)*2/r.width-1,1-(e.clientY-r.y)*2/r.height),camera);
      const hit=ray.intersectObjects(meshes.filter(m=>m.visible),false)[0];
      if(hit?.object.userData.selectable)select(hit.object.userData.id);
    };
    renderer.domElement.addEventListener("pointerdown",down);renderer.domElement.addEventListener("pointerup",up);
    orbit.addEventListener("change",paint);orbit.update();resize.observe(node);
    state.current={meshes,paint};
    return ()=>{
      state.current=null; resize.disconnect(); orbit.dispose();
      for(const mesh of meshes){mesh.geometry.dispose();mesh.material.dispose();}
      renderer.dispose();renderer.domElement.remove();
    };
  },[parts,auxiliary]);
  useEffect(()=>{
    const current=state.current;
    if(!current)return;
    for(const m of current.meshes){const id=m.userData.id; m.visible=!hidden.includes(id); m.material.color.setHex(m.userData.selectable?(id===selected?0x49bd9b:0x537e9f):0xb891d2);}
    current.paint();
  },[parts,auxiliary,selected,hidden]);
  return <div className="viewport" ref={element} aria-label="試用 3D 畫布" />;
}

function App({parts,auxiliary}) {
  const [selected,select]=useState(parts.find(p=>p.id==="lid")?.id || parts[0].id);
  const [hidden,hide]=useState([]);
  const part=parts.find(p=>p.id===selected);
  return <main>
    <header><strong>加速畫布試用</strong><span>唯讀。編輯請切回原畫布。</span></header>
    <nav>{parts.map(p=><button key={p.id} aria-pressed={p.id===selected} onClick={()=>select(p.id)}>{displayName(p)}</button>)}
    <button onClick={()=>hide(old=>old.includes(selected)?old.filter(x=>x!==selected):[...old,selected])}>{hidden.includes(selected)?"顯示":"隱藏"}所選板件</button>
    <button onClick={()=>hide([])}>全部顯示</button></nav>
    <div className="panes"><section><h2>2D 展開：{displayName(part)}</h2><Flat part={part}/></section>
    <section><h2>3D 組合：拖曳旋轉／滾輪縮放</h2><View parts={parts} auxiliary={auxiliary} selected={selected} hidden={hidden} select={select}/></section></div>
  </main>;
}
fetch("scene.json",{cache:"no-store"}).then(r=>{if(!r.ok)throw Error("scene");return r.json();})
  .then(({parts,auxiliary=[]})=>{if(!Array.isArray(parts)||!parts.length||!Array.isArray(auxiliary))throw Error("parts");createRoot(document.getElementById("root")).render(<App parts={parts} auxiliary={auxiliary}/>);})
  .catch(()=>window.chrome?.webview?.postMessage("no-webgl"));
