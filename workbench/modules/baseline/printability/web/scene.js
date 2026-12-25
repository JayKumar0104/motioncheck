import * as T from 'three';
import {OrbitControls} from './lib/OrbitControls.js';

const V=(...v)=>new T.Vector3(...v), color=c=>new T.Color(c);
const palette=['#f36b59','#ffb95f','#f6df92','#68d1ce','#518cdf','#475caa'].map(color);
const stops=[0,.20,.36,.58,.78,1];
function ramp(value){
  let j=1;
  while(j<5&&value>stops[j])j++;
  return palette[j-1].clone().lerp(palette[j],Math.min(1,(value-stops[j-1])/(stops[j]-stops[j-1])));
}
export function decode(s,type=Uint8Array){
  const bin=atob(s),bytes=new Uint8Array(bin.length);
  for(let j=0;j<bin.length;j++)bytes[j]=bin.charCodeAt(j);
  return new type(bytes.buffer);
}
export function unpack(data){
  const raw=data.display;
  const d={};
  for(const k in raw)d[k]=decode(raw[k],['face','source'].includes(k)?Uint32Array:Float32Array);
  for(const row of data.poses){
    row.mask=decode(row.support);delete row.support;
    for(const f of row.findings){f.tris=decode(f.ids,Uint32Array);delete f.ids;if(f.cells){f.samples=decode(f.cells,Uint32Array);delete f.cells}}
  }
  delete data.display;
  return d;
}

// At a shared vertex, only average raw samples with the same surface normal.
// Discontinuities and failed probes remain separate. The picker returns the raw reading.
function field(d,limit){
  const pos=d.cells, map=new Map(), result=new Float32Array(pos.length), keys=[];
  const a=V(),b=V(),c=V(),n=V();
  for(let i=0;i<d.source.length;i++){
    if(d.thickness[i]<0)continue;
    a.fromArray(pos,i*9);b.fromArray(pos,i*9+3);c.fromArray(pos,i*9+6);
    n.crossVectors(b.sub(a),c.sub(a)).normalize();
    const norm=n.toArray().map(v=>Math.round(v*100)).join(',');
    for(let j=i*9;j<i*9+9;j+=3){
      const key=pos[j]+' '+pos[j+1]+' '+pos[j+2]+' '+norm;
      let sum=map.get(key);
      if(!sum){sum=[0,0];map.set(key,sum)}
      sum[0]+=Math.min(limit,d.thickness[i]);sum[1]++;keys[j/3]=sum;
    }
  }
  const unknown=color('#626971');
  for(let j=0;j<pos.length;j+=3){
    const pair=keys[j/3];
    (pair?ramp(pair[0]/pair[1]/limit):unknown).toArray(result,j);
  }
  return result;
}
function dispose(obj){
  obj.traverse(o=>{o.geometry?.dispose();o.material?.dispose();o.shadow?.dispose()});
  obj.removeFromParent();
}
function line(points,hex,opacity=1){
  return new T.LineSegments(new T.BufferGeometry().setFromPoints(points),new T.LineBasicMaterial({
     color:hex,opacity,transparent:opacity<1,depthWrite:false}));
}
export const shades={thin:'#ffae4e',bridge:'#be99f6',over:'#f5805a',contact:'#54d3d4',bore:'#66cbe5',finish:'#e6a5ee'};
const theme={first:'thin',corner:'thin',wall:'thin',detail:'thin',layers:'thin',relief:'thin',island:'thin',boss:'thin',skin:'thin',
             hole:'bore',small_hole:'bore',cavity:'bore',foot:'contact',slender:'thin',volume:'over',cosmetic:'finish'};
export class View{
  constructor(root,click){
    this.root=root;
    this.anno=root.querySelector('.anchor');
    this.dim=root.querySelector('.dimension');
    this.axes=root.querySelector('.compass');
    this.renderer=new T.WebGLRenderer({antialias:true,alpha:true,stencil:true});
    this.renderer.localClippingEnabled=true;
    this.renderer.setPixelRatio(Math.min(2,devicePixelRatio));
    this.renderer.shadowMap.enabled=true;
    this.renderer.shadowMap.type=T.PCFShadowMap;
    this.cam=new T.OrthographicCamera(-1,1,1,-1,.01,5000);
    this.cam.up.set(0,0,1);
    this.canvas=this.renderer.domElement;
    this.root.prepend(this.canvas);
    this.controls=new OrbitControls(this.cam,this.canvas);
    this.controls.screenSpacePanning=true;
    this.controls.zoomToCursor=true;
    this.controls.addEventListener('change',()=>this.request());
    this.observer=new ResizeObserver(()=>this.resize());
    this.observer.observe(root);
    let start;
    this.canvas.addEventListener('pointerdown',e=>start=[e.clientX,e.clientY]);
    this.canvas.addEventListener('pointerup',e=>{
      if(!this.body||!start||e.button!==0||Math.hypot(e.clientX-start[0],e.clientY-start[1])>4)return;
      const box=this.canvas.getBoundingClientRect(),ray=new T.Raycaster();
      ray.setFromCamera(new T.Vector2((e.clientX-box.left)/box.width*2-1,1-2*(e.clientY-box.top)/box.height),this.cam);
      const h=ray.intersectObject(this.body,false).find(v=>!this.plane||this.plane.distanceToPoint(v.point)>=-1e-5);
      if(h)click(this,h.point,h.faceIndex);
    });
    this.axes.addEventListener('click',e=>{
      const j=e.target.dataset.j;
      if(j!==undefined){let dir=V().setComponent(+j,1);if(this.cam.position.clone().normalize().dot(dir)>.998)dir.negate();this.home(dir)}
    });
  }
  clear(){
    if(this.scene)dispose(this.scene);
    this.renderer.renderLists.dispose();
    this.scene=this.body=this.current=this.plane=this.link=this.point=this.markers=this.cutLines=this.cap=this.exposed=null;this.d=this.raw=this.pose=null;
    this.anno.style.display=this.dim.style.display='none';
  }
  load(d,pose,profile){
    this.clear();this.d=d;this.pose=pose;
    const {frame:f,low,size}=pose;
    this.radius=Math.max(...size,.1);
    const offset=low.map((v,i)=>-v-size[i]/2);
    this.matrix=new T.Matrix4().set(...f[0],offset[0],...f[1],offset[1],...f[2],offset[2],0,0,0,1);
    const scene=this.scene=new T.Scene();
    const geom=new T.BufferGeometry();
    geom.setAttribute('position',new T.BufferAttribute(d.cells.slice(),3));
    geom.applyMatrix4(this.matrix);geom.computeVertexNormals();
    const mat=new T.MeshPhongMaterial({side:T.DoubleSide,vertexColors:true,shininess:28,specular:0x15191f,
      polygonOffset:true,polygonOffsetFactor:1,polygonOffsetUnits:1});
    const body=this.body=new T.Mesh(geom,mat);
    body.castShadow=true;body.receiveShadow=true;body.material.clipShadows=true;
    scene.add(body);
    const base=new T.BufferGeometry();
    base.setAttribute('position',new T.BufferAttribute(d.triangles.slice(),3));base.applyMatrix4(this.matrix);
    this.raw=base.attributes.position.array;
    this.lines=new T.LineSegments(new T.EdgesGeometry(base,26),new T.LineBasicMaterial({
      color:0x101824,transparent:true,opacity:.52,depthWrite:false}));
    scene.add(this.lines);base.dispose();
    const top=new T.HemisphereLight(0xf6faff,0xc0cee3,1.35);
    const main=new T.DirectionalLight(0xfffcf5,1.65);
    const rim=new T.DirectionalLight(0xcddeff,1.0);
    const R=this.radius;
    main.position.set(-R,-1.5*R,2.8*R);rim.position.set(R,1.7*R,1.7*R);
    main.castShadow=true;
    Object.assign(main.shadow.camera,{left:-R,right:R,top:R,bottom:-R,near:R,far:6*R});
    main.shadow.camera.updateProjectionMatrix();
    main.shadow.mapSize.set(1536,1536);
    main.shadow.normalBias=.0008*R;main.shadow.bias=-.0002;
    scene.add(top,main,rim);
    this.addPlate(profile);
    this.home();
  }
  addPlate(p){
    const group=this.plate=new T.Group();
    const x=p.bedX/2,y=p.bedY/2;
    const plate = new T.Mesh(new T.PlaneGeometry(x*2,y*2),new T.MeshPhongMaterial({
      color:0x252c35,specular:0x000000,transparent:true,opacity:.86,side:T.FrontSide}));
    plate.receiveShadow=true;group.add(plate);
    const steps=[.05,.1,.25,.5,1,2,5,10,20,50,100,200,500,1000];
    const step=steps.find(v=>v>=Math.max(this.radius/24,Math.max(x,y)/150))||1000;
    let grid=[],major=[];
    for(let j=-Math.floor(x/step);j<=x/step;j++)(j%5?grid:major).push(V(j*step,-y,0),V(j*step,y,0));
    for(let j=-Math.floor(y/step);j<=y/step;j++)(j%5?grid:major).push(V(-x,j*step,0),V(x,j*step,0));
    group.add(line(grid,0x4c5868,.36),line(major,0x66788b,.45),
      line([V(-x,-y),V(x,-y),V(x,-y),V(x,y),V(x,y),V(-x,y),V(-x,y),V(-x,-y)],0x7394bf));
    group.position.z=-this.pose.height/2-this.radius*.0003;
    this.scene.add(group);
  }
  paint(mode,sel,opts){
    const {d,pose}=this, colors=new Float32Array(d.cells.length);
    const base=color(mode==='review'?'#b1c2d6':'#a5b3c3'),bed=color(shades.contact);
    const M=Object.fromEntries(Object.entries(shades).map(([n,v])=>[n,color(v)]));
    const faces=[],samples=[],chosen=new Set(opts.tags);
    for(const g of pose.findings){
      if(g.samples){for(const i of g.samples)samples[i]=M.thin;continue}
      if(theme[g.code]&&g.code!=='foot')for(const j of g.tris)faces[j]=M[theme[g.code]];
    }
    if(mode==='wall'){
      d.heat??=field(d,opts.limit);
      colors.set(d.heat);
    }else{
      const active=new Set(sel?.samples||sel?.tris);
      const highlight=color('#ffcb64');
      for(let i=0;i<d.source.length;i++){
        const t=d.source[i],k=pose.mask[i];
        let v=base;
        if(mode==='review')v=samples[i]||faces[t]||base;
        if(mode==='plate'&&k===3)v=bed;
        if(mode==='review'||mode==='support'){
          if(k===1)v=M.over;if(k===2)v=M.bridge;
        }
        if(mode==='review'&&sel&&active.has(sel.samples?i:t))v=highlight;
        if(chosen.has(d.face[t])&&mode==='review')v=M.finish;
        for(let j=i*9;j<i*9+9;j+=3)v.toArray(colors,j);
      }
    }
    const g=this.body.geometry;
    if(!g.attributes.color)g.setAttribute('color',new T.BufferAttribute(colors,3));
    else{g.attributes.color.array.set(colors);g.attributes.color.needsUpdate=true}
    const ghost = mode==='support' && opts.xray;
    if(this.exposed){dispose(this.exposed);this.exposed=null}
    this.body.material.transparent=ghost;
    this.body.material.opacity=ghost?.24:1;
    this.body.material.depthWrite=!ghost;
    this.body.renderOrder=ghost?3:0;
    this.body.material.needsUpdate=true;
    if(ghost){
      const source=g.attributes.position.array,idx=[];
      for(let i=0;i<pose.mask.length;i++)if(pose.mask[i]===1||pose.mask[i]===2)
        for(let j=0;j<9;j++)idx.push(i*9+j);
      const patch=new T.BufferGeometry();
      for(const [name,values] of [['position',source],['color',colors]]){
        patch.setAttribute(name,new T.BufferAttribute(Float32Array.from(idx,j=>values[j]),3));
      }
      patch.computeVertexNormals();
      const m=new T.MeshBasicMaterial({side:T.DoubleSide,vertexColors:true,clippingPlanes:this.plane?[this.plane]:[]});
      this.exposed=new T.Mesh(patch,m);this.scene.add(this.exposed);
    }
    this.lines.renderOrder=4;
    this.lines.visible=opts.edges;
    this.lines.material.opacity=ghost?.35:mode==='wall'?.37:.58;
    this.plate.visible=opts.grid;
    this.body.material.emissive.setHex(mode==='wall'?0x090909:0);
    this.mark(sel);
    this.request();
  }
  build(pt){return V(...pt).applyMatrix4(this.matrix)}
  mark(f){
    this.point=f?.triangle!=null?this.build(f.point):null;
    this.anno.textContent=f?.title||'';
    this.anno.style.display='none';
    this.measure(f?.line?.map(a=>this.build(a))||f?.probe&&[this.build(f.probe.origin),this.build(f.probe.end)]||[]);
  }
  measure(points){
    if(this.markers)dispose(this.markers);
    this.link=null;this.dim.style.display='none';
    this.markers=new T.Group();this.scene.add(this.markers);
    for(const p of points){
      const dot=new T.Mesh(new T.SphereGeometry(this.radius*.005,12,10),new T.MeshBasicMaterial({color:0x79f5ed,depthTest:false}));
      dot.position.copy(p);dot.renderOrder=8;this.markers.add(dot);
    }
    if(points.length===2){
      const l=line(points,0x7bf2ff);l.material.depthTest=false;l.renderOrder=8;this.markers.add(l);
      this.link=points[0].clone().lerp(points[1],.5);
      this.dim.textContent='≈ '+points[0].distanceTo(points[1]).toFixed(3)+' mm';
    }
    this.request();
  }
  section(axis=2,fraction=.5,reverse=false){
    if(this.cutLines){dispose(this.cutLines);this.cutLines=null}
    if(this.cap){dispose(this.cap);this.cap=null}
    const pl=this.plane=axis==null?null:new T.Plane(V().setComponent(axis,reverse?1:-1),
      (fraction-.5)*this.pose.size[axis]*(reverse?-1:1));
    for(const obj of [this.body,this.lines,this.exposed].filter(Boolean)){
      obj.material.clippingPlanes=pl?[pl]:[];obj.material.needsUpdate=true;
    }
    if(pl){
      const pts=[],a=this.raw;
      for(let j=0;j<a.length;j+=9){
        for(let k=0;k<3;k++){
          const ia=j+3*k,ib=j+3*((k+1)%3),da=a[ia+axis]*pl.normal.getComponent(axis)+pl.constant,
                db=a[ib+axis]*pl.normal.getComponent(axis)+pl.constant;
          if((da<0)!==(db<0))pts.push(V().fromArray(a,ia).lerp(V().fromArray(a,ib),da/(da-db)));
        }
      }
      this.cutLines=line(pts,0x72edfb);
      this.scene.add(this.cutLines);
      // Nonzero winding stencil on the kept side. Only draw at material intersections.
      const group=this.cap=new T.Group();
      for(const [side,op] of [[T.BackSide,T.IncrementWrapStencilOp],[T.FrontSide,T.DecrementWrapStencilOp]]){
        const mat=new T.MeshBasicMaterial({side,depthWrite:false,depthTest:false,colorWrite:false,
          stencilWrite:true,stencilFunc:T.AlwaysStencilFunc,stencilZPass:op,stencilZFail:op,
          stencilFail:op,clippingPlanes:[pl]});
        const geo=new T.BufferGeometry();
        geo.setAttribute('position',new T.BufferAttribute(a,3));
        const count=new T.Mesh(geo,mat);count.renderOrder=-3;
        group.add(count);
      }
      const surface=new T.Mesh(new T.PlaneGeometry(this.radius*2,this.radius*2),
        new T.ShaderMaterial({side:T.DoubleSide,stencilWrite:true,stencilRef:0,stencilFunc:T.NotEqualStencilFunc,
          stencilZPass:T.ReplaceStencilOp,stencilZFail:T.ReplaceStencilOp,stencilFail:T.ReplaceStencilOp,
          vertexShader:'void main(){ gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }',
          fragmentShader:'void main(){ float t=mod(gl_FragCoord.x+gl_FragCoord.y,9.);gl_FragColor=vec4(mix(vec3(.21,.38,.47),vec3(.52,.76,.86),1.-smoothstep(.6,2.,t)),1.); }'}));
      surface.position.copy(pl.normal).multiplyScalar(-pl.constant);
      surface.quaternion.setFromUnitVectors(V(0,0,1),pl.normal);
      surface.renderOrder=-2;group.add(surface);this.scene.add(group);
    }
    this.request();
  }
  focus(f){
    if(f.triangle==null)return this.home();
    const j=f.triangle*9,t=this.raw,a=V().fromArray(t,j);
    const n=V().crossVectors(V().fromArray(t,j+3).sub(a),V().fromArray(t,j+6).sub(a)).normalize();
    const dir=n.clone().add(V(.22,-.33,n.z<-.7?-.4:1.2)).normalize();
    if(f.code==='hole'||f.code==='bridge'||f.code==='overhang')dir.copy(n).add(V(.32,-.36,.28)).normalize();
    const pt=this.build(f.point);
    if(f.code==='bridge')dir.set(.24,pt.y<0?-1:1,-.52).normalize();
    this.cam.position.copy(pt).addScaledVector(dir,this.radius*4);
    this.controls.target.copy(pt);
    this.cam.zoom=2.05;
    this.cam.updateProjectionMatrix();
    this.controls.update();this.request();
  }
  showMode(mode){
    if(mode==='plate')return this.home(V(0,-.001,-1));
    if(mode==='support'){
      const dir=V(.72,-1.22,1.02).transformDirection(this.matrix);
      dir.z=Math.max(.33,Math.abs(dir.z)*.9);
      return this.home(dir);
    }
    this.home();
  }
  home(dir=V(.72,-1.22,1.02)){
    this.controls.target.set(0,0,0);
    this.cam.position.copy(dir).normalize().multiplyScalar(this.radius*4);this.cam.zoom=1;
    this.controls.update();this.resize();
  }
  resize(){
    if(!this.body||!this.root.clientWidth)return;
    const w=this.root.clientWidth,h=this.root.clientHeight;
    this.renderer.setSize(w,h,false);
    const ratio=w/h,R=this.radius;
    this.cam.updateMatrixWorld();
    const box=new T.Box3();
    const size=this.pose.size;
    for(let i=0;i<8;i++)box.expandByPoint(V(...size.map((s,j)=>s*(i&(1<<j)?.5:-.5))).applyMatrix4(this.cam.matrixWorldInverse));
    const extent=box.getSize(V());
    const half=Math.max(.5*extent.x/(ratio*.81),.5*extent.y/(h<450?.665:.72),.06*R);
    Object.assign(this.cam,{left:-half*ratio,right:half*ratio,top:half,bottom:-half,near:.001*R,far:20*R});
    this.cam.updateProjectionMatrix();
    this.request();
  }
  request(){
    if(this.pending)return;
    this.pending=requestAnimationFrame(()=>{this.pending=null;if(this.body&&this.root.clientWidth)this.draw()});
  }
  draw(){
    const {cam,root}=this;
    const w=root.clientWidth,h=root.clientHeight;

    for(const l of this.plate.children)l.visible=cam.position.z> -this.pose.height/2;
    this.renderer.render(this.scene,cam);
    const place=(element,point,x,y)=>{
      if(!point)return;
      const p=point.clone().project(cam),px=(1+p.x)*w/2,py=(1-p.y)*h/2;
      element.style.display=(px<0||py<0||px>w||py>h)?'none':'block';
      element.style.left=px+x+'px';element.style.top=py+y+'px';
    };
    place(this.anno,this.point,32,-35);
    place(this.dim,this.link,0,this.point?54:0);
    if(this.point&&this.link&&this.dim.style.display==='block'){
      const a=this.anno.getBoundingClientRect(),b=this.dim.getBoundingClientRect();
      if(a.bottom+6>b.top&&a.top<b.bottom+6&&a.right>b.left&&a.left<b.right)
        this.dim.style.top=(a.bottom-root.getBoundingClientRect().top+40)+'px';
    }
    const axes=['X','Y','Z'].map((label,j)=>{
      const v=V().setComponent(j,1).transformDirection(cam.matrixWorldInverse);
      const x=45+v.x*31,y=45-v.y*31,c=['#ff8078','#7dcc96','#78adff'][j];
      return {z:v.z,svg:'<line x1="45" y1="45" x2="'+x+'" y2="'+y+'" stroke="'+c+'" stroke-width="1.6"/><circle data-j="'+j+'" cx="'+x+'" cy="'+y+'" r="9" fill="'+c+'"/><text text-anchor="middle" x="'+x+'" y="'+(y+4)+'" fill="#0d1926">'+label+'</text>'};
    });
    this.axes.setAttribute('viewBox','0 0 90 90');
    this.axes.innerHTML=axes.sort((a,b)=>a.z-b.z).map(a=>a.svg).join('');
    if(this.root.id==='first'){
      const per=(cam.right-cam.left)/cam.zoom/w;
      const k=10**Math.floor(Math.log10(per*100));
      const chosen=[5,2,1].map(a=>a*k).find(a=>a<=per*100)||k;
      const elt=document.querySelector('#scale');
      elt.style.width=chosen/per+'px';elt.innerHTML='<span>'+Number(chosen.toPrecision(4))+' mm</span>';
    }
  }
}
