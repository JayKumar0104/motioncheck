import {ico} from './icons.js';
import {View,unpack,shades} from './scene.js';
const $=s=>document.querySelector(s), all=s=>[...document.querySelectorAll(s)];
const esc=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const fmt=(n,d=2)=>n.toFixed(d);
const counts=(arr,k)=>arr.filter(v=>v.level===k).length;
const levels={warning:'Warning',violation:'Violation',note:'Note'};
const modal=$('#modal'),filePicker=$('#input');
let defaultProfile=await (await fetch('/profile')).json();
const petg=await (await fetch('/petg')).json();
let report,d,file,units,active,alt,selected,compare=false,mode='review',filter='all',tool='',points=[],busy=false;
let profile=defaultProfile,weights,pitch=2,tags=[],reverse=false;
let primary,secondary;
try{profile=JSON.parse(localStorage.getItem('mc-profile-v1'))||defaultProfile}catch{}
const opts={edges:true,grid:true,xray:true};
function dialog(title,html){
  $('#modalBody').innerHTML='<div class="bar"><h2>'+esc(title)+'</h2><div class="grow"></div><button aria-label="Close" id="dismiss">'+ico('close')+'</button></div><div class="content">'+html+'</div>';
  $('#dismiss').onclick=()=>modal.close();
  if(!modal.open)modal.showModal();
}
modal.onclick=e=>{if(e.target===modal)modal.close()};
function fail(message){
  dialog('Review unavailable','<p class="error">'+esc(message)+'</p><p>'+(report?'The previous review remains visible.':'Try a smaller file or check the local server.')+'</p><button id="recover" class="primary">Open another part</button>');
  $('#recover').onclick=()=>{modal.close();filePicker.click()};
}
function note(html=''){
  const e=$('#feedback');e.innerHTML=html;e.hidden=!html;
}
async function sample(name){
  modal.close();
  if(busy)return;
  busy=true;$('#busy').hidden=false;
  try{
    const f=await fetch('/samples/'+name+'.step');
    if(!f.ok)throw Error('Sample could not be loaded');
    const input=new File([await f.blob()],name+'.step');
    busy=false;await analyze(input,null);
  }catch(e){busy=false;$('#busy').hidden=true;fail(e.message)}
}
async function analyze(nextFile,nextUnits,o={}){
  if(busy)return false;
  modal.close();
  busy=true;$('#busy').hidden=false;
  $('#loading').textContent='Reviewing '+nextFile.name+'…';
  const same=nextFile===file && (o.index??report?.part.index)===report?.part.index;
  const args={name:nextFile.name,units:nextUnits,profile:o.profile||profile,pitch:o.pitch||pitch,
    weights:o.weights||weights,index:o.index??(same?report.part.index:0),cosmetic:o.tags??(same?tags:[])};
  try{
    const response=await fetch('/inspect',{method:'POST',headers:{'X-Review':encodeURIComponent(JSON.stringify(args))},body:nextFile});
    if(!response.ok)throw Error((await response.json()).error||response.statusText);
    const incoming=await response.json(),geom=unpack(incoming);
    const pose=same?active.key:'+Z';
    d=geom;report=incoming;file=nextFile;units=nextUnits;profile=incoming.profile;
    weights=report.weights;tags=report.cosmetic;pitch=report.coverage.target;
    filter='all';mode='review';compare=false;
    $('#fileName').textContent=report.part.name;
    $('#machine').textContent=profile.name+'  ·  '+profile.nozzle+' mm  /  '+profile.material;
    const p=report.part;
    $('#validity').textContent=p.usable?(p.validSolid?'Valid STEP solid':'Closed mesh'):'Integrity warning';
    $('#validity').className=p.usable?'':'warning';
    $('#coverage').textContent=fmt(report.coverage.areaPercent,1)+'% thickness coverage';
    $('#coverage').title='Area with an accepted first hit. Open geometry details for sampling limits.';
    choose(report.poses.find(r=>r.key===pose)||report.poses[0]);
    return true;
  }catch(err){fail(err.message);console.error(err);return false}
  finally{busy=false;$('#busy').hidden=true}
}
function loadFile(f){
  if(!f)return;
  if(f.size>32*1024*1024)return fail('File exceeds the 32 MiB review limit.');
  if(/\.stl$/i.test(f.name)){
    dialog('Declare STL units','<p>'+esc(f.name)+' has no embedded unit. Choose the design unit before measuring.</p><div class="actions">'+Object.entries({mm:'Millimetres',in:'Inches',cm:'Centimetres',m:'Metres'}).map(([u,n])=>'<button class="outline" data-unit="'+u+'">'+n+'</button>').join('')+'</div>');
    all('[data-unit]').forEach(el=>el.onclick=()=>analyze(f,el.dataset.unit));
  }else analyze(f,null);
}
$('#open').onclick=()=>filePicker.click();
filePicker.onchange=()=>{loadFile(filePicker.files[0]);filePicker.value=''};
document.ondragover=e=>e.preventDefault();
document.ondrop=e=>{e.preventDefault();loadFile(e.dataTransfer.files[0])};
$('#part').onclick=()=>{
  const choices=[['Hub-A','Sensor hub · Revision A','Open tray with a thin guide, undersized bosses and a long roof'],['Hub-B','Sensor hub · Revision B','Reinforced posts, open slots and a vertical bore'],['Calibration','Calibration coupon','Five rib widths and three hole diameters']];
  dialog('Parts & examples','<p>Open one STEP solid, a unit-declared STL mesh or one 3MF build item. Files stay on this computer.</p>'+
    '<button id="browse" class="primary">'+ico('folder')+' Browse files</button><h3>Original examples</h3>'+
    choices.map(([k,title,sub])=>'<button class="sample" data-example="'+k+'">'+ico('cube')+'<span>'+title+'<small>'+sub+'</small></span>'+ico('arrow')+'</button>').join('')+
    (report?'<div class="actions"><button id="detailsBtn" class="outline">Inspect file & coverage</button></div>':''));
  all('[data-example]').forEach(b=>b.onclick=()=>sample(b.dataset.example));
  $('#browse').onclick=()=>{modal.close();filePicker.click()};
  if(report)$('#detailsBtn').onclick=metadata;
};
function metadata(){
  const p=report.part,c=report.coverage;
  const values={'Length units':p.units,'Selected item':p.parts[p.index],
    'Geometry':p.triangles.toLocaleString()+' triangles · '+p.faceCoverage+' face IDs',
    'Solid validity':p.validSolid===undefined?'Mesh only · no B-rep test':(p.validSolid?'OCCT valid':'OCCT invalid'),
    'Mesh topology':p.shells+' shells · '+p.boundaryEdges+' open edges · '+p.multiEdges+' non-manifold edges · '+p.windingConflicts+' winding conflicts · '+p.degenerate+' degenerate facets',
    'Source axes':p.size.map(v=>fmt(v,3)).join(' × ')+' mm',
    'Samples':c.valid.toLocaleString()+' / '+c.cells.toLocaleString()+' cells · '+fmt(c.areaPercent,2)+'% by area',
    'Cell edge':fmt(c.p95Edge)+' mm at p95 · '+fmt(c.maxEdge)+' mm max','File SHA-256':p.sha256};
  if(p.sourceFaces)values['STEP faces']=p.sourceFaces+' in solid / '+p.totalFileFaces+' in file';
  dialog('Geometry & coverage','<dl>'+Object.entries(values).map(([k,v])=>'<dt>'+k+'</dt><dd>'+esc(v)+'</dd>').join('')+'</dl><p>'+c.method+' '+c.uncertainty+'</p><p>Displayed dimensions use the mesh. Self-intersections and overlaps between shells are unchecked. The first item loads initially.</p>'+
    '<div class="fields"><label>Review item<select id="item">'+p.parts.map((k,i)=>'<option value="'+i+'" '+(p.index===i?'selected':'')+'>'+esc(k)+'</option>').join('')+'</select></label><label>Target cell edge · mm<input id="pitch" type="number" min=".1" max="20" step=".1" value="'+pitch+'"></label></div>'+
    '<small>Thin triangles and the sample budget can increase actual spacing.</small><div class="actions"><button class="primary" id="rerun">Recompute</button></div>');
  $('#rerun').onclick=()=>{if($('#pitch').reportValidity())analyze(file,units,{index:+$('#item').value,pitch:+$('#pitch').value})};
}
$('#metadata').onclick=()=>report&&metadata();
function save(data,name){
  const temp=URL.createObjectURL(new Blob([JSON.stringify(data,(_,v)=>ArrayBuffer.isView(v)?undefined:v,2)],{type:'application/json'}));
  const a=document.createElement('a');a.href=temp;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(temp),1500);
}
$('#save').onclick=()=>report&&save(report,file.name+'.advisory.json');
const views=()=>compare?[primary,secondary]:[primary];
function label(v){
  const r=v.pose;
  const e=v.root.querySelector('.poseLabel');
  if(!compare){e.textContent=r.key+' up  ·  Orthographic';return}
  e.innerHTML='<select aria-label="Compare build direction">'+report.poses.map((p,j)=>'<option value="'+j+'" '+(p===r?'selected':'')+'>'+p.key+' up</option>').join('')+'</select> &nbsp; '+fmt(r.exposure,1)+' mm² exposed';
  e.querySelector('select').onchange=ev=>{
    const next=report.poses[+ev.target.value];
    if(v===primary)choose(next);
    else if(next===active){const old=alt;alt=active;choose(old)}
    else {alt=next;choose(active)}
  };
}
function choose(r){
  active=r;
  selected=null;points=[];tool='';note();filter='all';
  $('#sect').hidden=true;$('#cut').classList.remove('active');
  $('#stage').classList.toggle('compare',compare);
  $('#second').hidden=!compare;$('#compare').classList.toggle('active',compare);
  primary.load(d,r,profile);
  if(!report.poses.includes(alt)||r===alt)alt=report.poses.find(v=>v!==r);
  if(compare){secondary??=new View($('#second'),pick);secondary.load(d,alt,profile)}
  else if(secondary){secondary.clear();secondary.d=null}
  views().forEach(v=>{label(v);v.showMode(mode)});
  $('#dimensions').textContent=r.size.map(v=>fmt(v,1)).join(' × ')+' mm';
  $('#list').scrollTop=0;render();table();
}
function table(){
  const rows=report.poses;
  const max=k=>Math.max(...rows.map(r=>r[k]),.001);
  const metric=(r,k)=>'<td><u><span style="width:'+100*r[k]/max(k)+'%"></span></u>'+fmt(r[k],1)+'</td>';
  $('#ranked').textContent=rows.length+' candidates · weighted geometry';
  $('#rows').innerHTML=rows.map((r,i)=>'<tr tabindex="0" class="'+(r===active?'current':r===alt&&compare?'alternate':'')+
    '" title="Relative penalty '+fmt(r.cost*100,1)+' / 100 · lower ranks first"><td>'+String(i+1).padStart(2,'0')+'</td><td>'+r.key+'</td>'+
    metric(r,'exposure')+metric(r,'contact')+'<td>'+fmt(r.height,1)+'</td><td>'+fmt(r.bridge)+'</td><td>'+fmt(r.holes,1)+'</td><td>'+(tags.length?fmt(r.cosmetic,1):'—')+'</td><td>'+(r.fits?'In':'<span class="fail">Out</span>')+'</td></tr>').join('');
  all('#rows tr').forEach((tr,i)=>{
    tr.onclick=()=>{if(compare&&rows[i]!==active){alt=rows[i];choose(active)}else choose(rows[i])};
    tr.onkeydown=e=>{if(e.key==='Enter')tr.click()};
  });
}
$('#compare').onclick=()=>{if(!report)return;compare=!compare;if(compare)mode='support';choose(active)};
$('#collapse').onclick=()=>$('#work').classList.toggle('collapsed');
const dot=(key,name)=>'<span><s style="background:'+shades[key]+'"></s>'+name+'</span>';
function paint(){
  opts.limit=Math.max(2,profile.wall*4);opts.tags=tags;
  for(const v of views())v.paint(mode,selected&&v===primary?selected:null,opts);
  all('[data-mode]').forEach(b=>b.classList.toggle('active',b.dataset.mode===mode));
  $('#xray').hidden=mode!=='support';
  ['grid','edges','xray'].forEach(k=>$('#'+k).classList.toggle('active',opts[k]));
  ['measure','finish'].forEach(k=>$('#'+k).classList.toggle('active',k===tool));
  const q=report.coverage;
  const swatch='<div><div class="ramp"></div><div class="ticks">'+[0,.25,.5,.75,1].map(v=>'<div>'+fmt(v*opts.limit,1)+(v===1?'+':'')+'</div>').join('')+'</div></div>';
  $('#legend').innerHTML=({
    review:dot('thin','Thin features')+dot('over','Overhang')+dot('bridge','Bridge')+dot('bore','Bores / voids')+(tags.length?dot('finish','Cosmetic'):''),
    support:dot('over','Over '+profile.angle+'° from vertical')+dot('bridge','Two-sided spans')+'<small>'+(opts.xray?'Through walls':'Visible faces')+' · sampled</small>',
    plate:dot('contact','Bed contact')+'<span>'+views().map(v=>fmt(v.pose.contact,1)).join(' / ')+' mm²</span><small>Coplanar facets only</small>',
    wall:'<div>Normal depth · mm<br><small>Sampled · grey unknown</small></div>'+swatch+'<small>Cell ≤ '+fmt(q.maxEdge,2)+' mm<br>Error unbounded</small>'
  })[mode];
}
function value(f){
  if(f.probe)return '≈ '+fmt(f.probe.mm,2)+' mm';
  if(f.code==='bridge')return '≈ '+fmt(active.bridge,1)+' mm';
  if(f.radial)return (f.method.startsWith('mesh')?'≈ ':'')+fmt(f.radial)+' mm';
  return '';
}
function render(){
  paint();
  const findings=active.findings;
  $('#number').textContent=findings.length;
  const buttons=[['all','All'],['warning','Warnings'],['violation','Violations'],['note','Notes']];
  $('.filters').innerHTML=buttons.filter(([k])=>k!=='note'||counts(findings,k)).map(([k,t])=>'<button class="'+(filter===k?'active':'')+'" data-level="'+k+'">'+t+(k==='all'?'':' '+counts(findings,k))+'</button>').join('');
  all('[data-level]').forEach(b=>b.onclick=()=>{filter=b.dataset.level;selected=null;render()});
  $('#list').innerHTML=findings.map((f,i)=>(filter==='all'||filter===f.level)?
    '<button class="item '+(f===selected?'active':'')+'" data-id="'+i+'"><span class="'+f.level+'">'+ico(f.level==='note'?'info':f.level)+'</span><span class="title">'+esc(f.title)+'</span><span class="value">'+value(f)+'</span><small>'+esc(f.method)+(f.probe?' · '+(f.code==='corner'?'edge ':'cell ')+fmt(f.probe.edge,2)+' mm':'')+(f.face?'  ·  Face '+f.face:'')+'</small></button>':'').join('')||
    '<div class="empty">No '+(filter==='all'?'findings':levels[filter].toLowerCase()+'s')+' in this view. Check coverage and review the sliced paths.</div>';
  all('[data-id]').forEach(b=>b.onclick=()=>{
    const f=findings[+b.dataset.id];
    if(compare){compare=false;choose(active)}
    if(!$('#sect').hidden)toggleSection();
    selected=selected===f?null:f;tool='';note();mode='review';render();
    if(selected)primary.focus(f);else primary.home();
  });
  detail();
}
function detail(){
  const box=$('#detail'),f=selected;
  if(f){
    box.innerHTML='<div class="line '+f.level+'">'+ico(f.level==='note'?'info':f.level)+levels[f.level]+' · '+f.method+'</div><h3>'+esc(f.title)+'</h3><p>'+esc(f.detail)+'</p>'+
      (f.probe?'<p class="meta">'+(f.code==='corner'?'Midpoint only · edge ':'Normal ray · cell edge ')+fmt(f.probe.edge,3)+' mm. Edge and curvature error unbounded. See coverage.</p>':'')+
      (f.radialBasis?'<p class="meta">'+esc(f.radialBasis)+'</p>':'')+
      '<p class="next">'+esc(f.action)+'</p><div class="actions"><button id="refocus">'+ico('target')+'Focus</button><button id="sliceHere">'+ico('cut')+'Section here</button></div>';
    $('#refocus').onclick=()=>primary.focus(f);
    $('#sliceHere').onclick=()=>{
      const pt=primary.build(f.point);
      $('#axis').value='X';$('#offset').value=1000*(.5+pt.x/Math.max(.00001,active.size[0]));
      reverse=false;$('#sect').hidden=false;section();
      primary.home();
    };
  }else{
    const b=compare?alt:report.poses.find(r=>r!==active),a=active;
    const delta=(k,unit,prec=1)=>{const n=b[k]-a[k];return (n>0?'+':'')+fmt(n,prec)+' '+unit};
    box.innerHTML='<h2>'+b.key+' compared with '+a.key+'</h2><p>Exposure '+delta('exposure','mm²')+' · Contact '+delta('contact','mm²')+'<br>Height '+delta('height','mm')+' · Span '+delta('bridge','mm',2)+'</p>'+
      '<p class="meta">'+(a.fits?'Within the nominal build box.':'Outside the nominal build box.')+' '+(report.part.usable?'Select a finding to locate it.':'Topology limits this analysis.')+' Geometry only. Confirm in your slicer.</p>';
  }
  box.scrollTop=0;
}
all('[data-mode]').forEach(b=>b.onclick=()=>{
  if(!report)return;
  mode=b.dataset.mode;selected=null;tool='';points=[];note();render();
  views().forEach(v=>v.showMode(mode));
});
$('#home').onclick=()=>report&&views().forEach(v=>v.home());
$('#fit').onclick=()=>report&&views().forEach(v=>v.home(v.cam.position.clone().sub(v.controls.target)));
for(const name of ['grid','edges','xray'])$('#'+name).onclick=()=>{opts[name]=!opts[name];if(report)paint()};
function section(){
  const axis='XYZ'.indexOf($('#axis').value),fraction=+$('#offset').value/1000;
  $('#mm').value=fmt(active.size[axis]*fraction)+' mm';
  for(const v of views())v.section($('#sect').hidden?null:axis,fraction,reverse);
  $('#cut').classList.toggle('active',!$('#sect').hidden);
}
function toggleSection(){if(!report)return;$('#sect').hidden=!$('#sect').hidden;section()}
$('#cut').onclick=$('#uncut').onclick=toggleSection;
$('#axis').onchange=$('#offset').oninput=section;
$('#flip').onclick=()=>{reverse=!reverse;section()};
function tagNote(){
  note('Pick cosmetic faces · '+tags.length+' applied <button id="clearTags">Clear marks</button>');
  $('#clearTags').onclick=()=>analyze(file,units,{tags:[]});
}
for(const key of ['measure','finish'])$('#'+key).onclick=()=>{
  if(!report)return;
  if(compare){compare=false;choose(active)}
  tool=tool===key?'':key;selected=null;points=[];
  if(tool==='finish'){mode='review';tagNote()}else note(tool?'Pick two points on the model · mesh distance':'');
  render();
};
async function pick(v,pt,cell){
  if(busy)return;
  const tri=d.source[cell],id=d.face[tri],value=d.thickness[cell],edge=d.edge[cell];
  if(tool==='finish'){
    if(await analyze(file,units,{tags:tags.includes(id)?tags.filter(n=>n!==id):[...tags,id]})){
      tool='finish';paint();tagNote();
    }
  }else if(tool==='measure'){
    if(points.length===2)points=[];
    points.push(pt);v.measure(points);
    note(points.length===1?'Pick the second point':'Point distance ≈ '+fmt(points[0].distanceTo(points[1]),3)+' mm · mesh picks');
  }else{
    const source=pt.clone().applyMatrix4(v.matrix.clone().invert());
    note('Face '+id+' · '+(value<0?'No opposing hit':'Depth ≈ '+fmt(value,3)+' mm')+'<small>Cell edge '+fmt(edge,3)+' mm · centroid probe · edge and curvature error unbounded<br>Picked XYZ '+source.toArray().map(n=>fmt(n)).join(', ')+' mm</small><button id="unpick">Dismiss</button>');
    $('#unpick').onclick=()=>note();
    v.mark({title:'Face '+id,triangle:tri,point:source.toArray()});
  }
}
$('#weights').onclick=()=>{
  if(!report)return;
  const names={exposure:'Support exposure',contact:'Bed contact',height:'Height',bridge:'Longest bridge',holes:'Bore tilt',cosmetic:'Cosmetic surfaces'};
  dialog('Orientation priorities','<p>Higher values give a metric more influence. We compare each metric over the available poses. Out-of-volume candidates sort last.</p>'+
    Object.keys(names).map(k=>'<label class="line">'+names[k]+'<span class="grow"></span><input type="range" min="0" max="10" data-weight="'+k+'" value="'+weights[k]+'"><output>'+weights[k]+'</output></label>').join('')+
    '<p>Use the star tool to mark cosmetic faces. '+tags.length+' selected. A bore contributes 0 when vertical and 1 when horizontal. Exposure includes bridge projections.</p><div class="actions"><button class="primary" id="reweight">Rank orientations</button></div>');
  all('[data-weight]').forEach(e=>e.oninput=()=>e.nextElementSibling.value=e.value);
  $('#reweight').onclick=()=>analyze(file,units,{weights:Object.fromEntries(all('[data-weight]').map(e=>[e.dataset.weight,+e.value]))});
};
const fields={nozzle:'Nozzle · mm',width:'Line width · mm',firstWidth:'First layer line · mm',layer:'Layer height · mm',angle:'Overhang from vertical · °',bedX:'Build X · mm',bedY:'Build Y · mm',bedZ:'Build Z · mm',contact:'Contact floor · mm²',wall:'Wall guide · mm',boss:'Boss wall · mm',hole:'Hole floor · mm',bridge:'Bridge guide · mm',aspect:'Post height / width',spread:'Spread per side · mm'};
function profileDialog(p){
  const reference=p.preset===petg.preset?petg:defaultProfile;
  dialog('Printer & process','<form id="profileForm"><div class="fields"><label>Printer<input name="name" maxlength="60" required value="'+esc(p.name)+'"></label><label>Material<input name="material" maxlength="60" required value="'+esc(p.material)+'"></label>'+
    Object.entries(fields).map(([k,n])=>'<label>'+n+'<input name="'+k+'" type="number" step="any" min="'+(k==='spread'?'0':'0.00001')+'" '+(k==='spread'?'placeholder="Unknown"':'required')+' value="'+esc(p[k]??'')+'"></label>').join('')+'</div>'+
    '<p>Material is a declaration. Review cooling and bridging for your filament. No automatic accuracy correction. Edits are user assumptions stored in this browser.</p>'+
    '<details><summary>Evidence & assumptions</summary><p>'+Object.values(reference.sources).slice(0,3).map(esc).join('<br><br>')+'</p><p>Changed from preset · '+esc(p.sources.edits.join(', ')||'none')+'</p></details>'+
    '<div class="actions"><button class="primary">Apply & review</button><button type="button" class="outline" id="reset">A1 PLA</button><button type="button" class="outline" id="petg">A1 PETG</button><button type="button" class="outline" id="coupon">Calibration</button><button id="exportProfile" type="button">Export</button></div></form>');
  const read=()=>({preset:reference.preset,...Object.fromEntries([...new FormData($('#profileForm'))].map(([k,v])=>[k,k in fields?(v===''?null:+v):v]))});
  $('#profileForm').onsubmit=async e=>{
    e.preventDefault();const q=read();
    if(!file){profile=q;modal.close();return sample('Hub-A')}
    if(await analyze(file,units,{profile:q}))localStorage.setItem('mc-profile-v1',JSON.stringify(profile));
  };
  $('#petg').onclick=()=>profileDialog(petg);
  $('#reset').onclick=()=>profileDialog(defaultProfile);
  $('#coupon').onclick=calibrate;
  $('#exportProfile').onclick=()=>{const q=read();q.sources={...reference.sources,edits:Object.keys(q).filter(k=>q[k]!==reference[k])};save(q,'profile.json')};
}
$('#profile').onclick=()=>profileDialog(profile);
function calibrate(){
  dialog('Calibration log','<p>Use the same material, nozzle, line, layer and bed settings. Measure the coupon after cooling and record repeats. This log does not change the active thresholds.</p>'+
    '<a href="/samples/Calibration.stl" download>Download coupon STL · mm</a><p>Left to right, ribs 0.4 / 0.6 / 0.8 / 1 / 1.2 mm, then bores Ø2 / 3 / 4 mm. Overall length 50 mm.</p>'+
    '<form id="calForm"><div class="fields"><label>Coupon / batch<input name="batch" required></label><label>Instrument<input name="tool" required></label><label>Nominal · mm<input type="number" name="nominal" min=".001" step="any" required></label><label>Uncertainty ± mm<input type="number" name="uncertainty" min="0" step="any" required></label></div>'+
    '<label class="line">Repeats · mm<input class="grow" name="values" required placeholder="Comma separated"></label><div class="actions"><button class="primary">Record measurements</button><button type="button" id="log">Export log</button><button type="button" id="back">Profile</button></div><p id="result"></p></form>');
  const stored=JSON.parse(localStorage.getItem('mc-cal')||'[]');
  $('#result').textContent=stored.length+' observations saved locally · latest 100 retained.';
  $('#calForm').onsubmit=e=>{
    e.preventDefault();
    const row=Object.fromEntries(new FormData(e.target));
    const readings=row.values.split(',').map(Number);
    if(readings.length<2||!readings.every(v=>v>0&&Number.isFinite(v)))return $('#result').textContent='Enter two or more positive readings.';
    const mean=readings.reduce((a,b)=>a+b)/readings.length;
    stored.push({...row,profile,date:new Date().toISOString(),readings,mean,offset:mean-row.nominal});
    if(stored.length>100)stored.shift();
    localStorage.setItem('mc-cal',JSON.stringify(stored));
    $('#result').textContent='Saved · mean '+fmt(mean,3)+' mm · observed offset '+fmt(mean-row.nominal,3)+' mm. No accuracy inferred.';
  };
  $('#log').onclick=()=>save(stored,'coupon-log.json');$('#back').onclick=()=>profileDialog(profile);
}
$('#method').onclick=$('#help').onclick=()=>dialog('Review guide',
  '<h3>Inspect a region</h3><p>Drag to orbit, shift-drag to pan and scroll to zoom. Pick a face for the nearest cell reading. Select a finding to highlight the area in gold. A marker can be behind another face. Use Section here to expose it.</p>'+
  '<h3>Interpret the evidence</h3><p>A violation means a measured mesh extent exceeds your declared box in that pose. Warnings depend on sampling or process guides. Notes include shorter spans. No result qualifies a print.</p>'+
  '<p>Normal depth is a first-hit estimate at the cell centre. Edges, taper, curves and missing mesh detail can bias it. Heat colours interpolate, numeric picks retain raw samples. Use file information for resolution and coverage.</p>'+
  '<h3>Choose a pose</h3><p>Build up names the source axis pointing away from the plate. Compare two poses and pick their directions in each view. Lower exposure can conflict with contact or finish. Zero bridge means none detected. The star tool marks cosmetic faces.</p>'+
  '<h3>Shortcuts</h3><p>I · isometric &nbsp; F · fit &nbsp; S · section &nbsp; M · measure &nbsp; Esc · clear</p>');
document.addEventListener('keydown',e=>{
  if(modal.open||e.ctrlKey||e.metaKey||!report||e.target.matches('input,select'))return;
  const action={i:'#home',f:'#fit',s:'#cut',m:'#measure'}[e.key.toLowerCase()];
  if(action)$(action).click();
  if(e.key==='Escape'){selected=null;points=[];tool='';note();if(!$('#sect').hidden)toggleSection();render()}
});
try{
  primary=new View($('#first'),pick);
  await sample('Hub-A');
}catch(e){$('#busy').hidden=true;fail(e.message);console.error(e)}
