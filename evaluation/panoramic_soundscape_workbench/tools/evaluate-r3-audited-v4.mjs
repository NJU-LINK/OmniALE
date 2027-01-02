import fs from 'node:fs/promises';import path from 'node:path';import {spawnSync} from 'node:child_process';import {Browser,ROOT} from './browser.mjs';
const project=path.resolve(process.argv[2]),out=path.resolve(process.argv[3]);await fs.mkdir(out,{recursive:true});
const baseDir=path.join(out,'v2');
if(!process.argv.includes('--reuse-v2')){const r=spawnSync(process.execPath,[path.join(ROOT,'tools/evaluate-v2.mjs'),project,baseDir],{encoding:'utf8',windowsHide:true});await fs.writeFile(path.join(out,'v2.log'),r.stdout+r.stderr);if(r.status!==0)throw new Error(r.stderr);}
const base=JSON.parse(await fs.readFile(path.join(baseDir,'result.json'),'utf8'));
const m=spawnSync((process.env.OMNIALE_PYTHON || 'python3'),[path.join(ROOT,'tools/metrics_r3_audited_v3.py'),path.join(project,'events.json')],{encoding:'utf8',windowsHide:true});if(m.status!==0)throw new Error(m.stderr);const perception=JSON.parse(m.stdout);

const own=JSON.parse(await fs.readFile(path.join(project,'events.json'),'utf8')).events;
const ids=[...new Set(own.map(e=>e.source))],A=ids[0]||'performer-a',B=ids[1]||'performer-b';
const e=(id,c,source,start,end,ps)=>({id,class:c,source,start,end,trajectory:ps.map(([time,azimuth,elevation])=>({time,azimuth,elevation}))});
const sel=id=>'[data-testid="'+id+'"]',wrap=a=>((a+180)%360+360)%360-180;
function direction(e,t){const p=e.trajectory;if(t<=p[0].time)return p[0];for(let i=1;i<p.length;i++)if(t<=p[i].time){const f=(t-p[i-1].time)/(p[i].time-p[i-1].time);return {azimuth:wrap(p[i-1].azimuth+f*wrap(p[i].azimuth-p[i-1].azimuth)),elevation:p[i-1].elevation+f*(p[i].elevation-p[i-1].elevation)};}return p.at(-1);}
async function range(p,id,v){await p.locator(sel(id)).evaluate((e,v)=>{e.value=String(v);e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}));},v);await p.waitForTimeout(120);}
async function seek(p,t){await range(p,'seek',t);await p.waitForFunction(t=>Math.abs(document.querySelector('[data-testid="scene-video"]').currentTime-t)<.04,t);await p.waitForTimeout(160);}
async function checkbox(p,id,state){const c=p.locator(sel(id));if(await c.isChecked()===state)return;if(await c.isVisible())await c.setChecked(state);else{const labels=await c.evaluate(e=>Array.from(e.labels||[]).map(x=>x.textContent));if(!labels.length)throw new Error('No operable label');await p.getByText(labels[0],{exact:true}).click();}if(await c.isChecked()!==state)throw new Error('Checkbox did not toggle');await p.waitForTimeout(100);}
async function clock(p){return p.locator(sel('scene-video')).evaluate(v=>({t:v.currentTime,paused:v.paused}));}
async function pause(p){if(!(await clock(p)).paused)await p.locator(sel('play')).click();}
async function ready(p){await p.waitForFunction(()=>document.querySelector('[data-testid="scene-video"]')?.readyState>=2,undefined,{timeout:30000});await p.waitForTimeout(250);}
async function dragViewport(p){
 await p.locator(sel('viewport')).scrollIntoViewIfNeeded();
 const start=await p.locator(sel('viewport')).evaluate(v=>{const b=v.getBoundingClientRect();
  for(const fy of [.1,.3,.7,.9,.5])for(const fx of [.1,.3,.7,.5]){const x=b.x+b.width*fx,y=b.y+b.height*fy;if(x+60>=b.right)continue;
   if([0,15,30,45,60].every(dx=>{const hit=document.elementFromPoint(x+dx,y);return hit&&v.contains(hit)&&!hit.closest('[data-role="marker"],button,a,input,select');}))return {x,y};}
  return null;});
 if(!start)throw new Error('No unobstructed panorama drag path');
 await p.mouse.move(start.x,start.y);await p.mouse.down();await p.mouse.move(start.x+60,start.y,{steps:10});await p.mouse.up();await p.waitForTimeout(100);
}

// ---------- workbench helpers ----------
const ONTOLOGY=['bell','clapping','domestic','door','footsteps','instrument','knock','laughter','music','speech','telephone','water'];
async function revealControl(p,id){
 const control=p.locator(sel(id));await control.waitFor({state:'attached',timeout:6000});
 // Native disclosure panels are a valid layout; open them through their summary.
 for(let i=0;i<10;i++){
  const closed=control.locator('xpath=ancestor::details[not(@open)]').first();
  if(!await closed.count())break;
  await closed.locator(':scope > summary').first().click({timeout:6000});
 }
 await control.scrollIntoViewIfNeeded();
}
async function exported(p){
 await revealControl(p,'export');
 await p.locator(sel('export')).click();await p.waitForTimeout(160);
 const raw=await p.locator(sel('export-output')).evaluate(el=>'value' in el?el.value:el.textContent);
 const doc=JSON.parse(raw);
 if(!doc||doc.version!==1||!Array.isArray(doc.events))throw new Error('Exported document is not {"version":1,"events":[...]}');
 return doc;
}
const norm=doc=>JSON.stringify(doc.events.map(e=>({id:e.id,class:e.class,source:e.source,start:e.start,end:e.end,
 trajectory:(e.trajectory||[]).map(k=>({time:k.time,azimuth:k.azimuth,elevation:k.elevation}))})));
const byId=(doc,id)=>doc.events.find(e=>e.id===id);
async function errorText(p){return (await p.locator(sel('edit-error')).evaluate(el=>el.innerText||el.textContent||'')).trim();}
async function pick(p,id){await p.locator(sel('edit-target')).selectOption(id);await p.waitForTimeout(140);}
async function setFields(p,{cls,start,end}){
 if(cls!==undefined)await p.locator(sel('edit-class')).selectOption(cls);
 if(start!==undefined)await range(p,'edit-start',start);
 if(end!==undefined)await range(p,'edit-end',end);
}
async function apply(p){if(await p.locator(sel('edit-apply')).isEnabled())await p.locator(sel('edit-apply')).click({timeout:6000});await p.waitForTimeout(220);}
async function disabledState(p,id){return p.locator(sel(id)).evaluate(el=>el.disabled===true||el.hasAttribute('disabled'));}
// A disabled undo/redo button is a failed history check, not a reason to abandon the independent checks after it.
async function clickHistory(p,id){
 if(await disabledState(p,id))return false;
 try{await p.locator(sel(id)).click({timeout:6000});}catch{return false;}
 await p.waitForTimeout(220);return true;
}
async function cleanReload(p){
 await revealControl(p,'reset');
 await p.locator(sel('reset')).click();await p.waitForTimeout(220);
 await p.reload();await ready(p);
}
async function visibleEvents(p){return p.locator('[data-role="event"]:visible').evaluateAll(es=>es.map(e=>e.dataset.eventId).sort());}
async function markerBox(p,id){
 return p.evaluate(key=>{const v=document.querySelector('[data-testid="viewport"]').getBoundingClientRect();
  const m=document.querySelector('[data-role="marker"][data-event-id="'+CSS.escape(key)+'"]');if(!m)return null;
  const a=m.getBoundingClientRect(),s=getComputedStyle(m);
  if(!(a.width>0&&a.height>0)||s.display==='none'||s.visibility==='hidden')return null;
  return {cx:a.x+a.width/2,cy:a.y+a.height/2,fx:(a.x+a.width/2-v.x)/v.width,fy:(a.y+a.height/2-v.y)/v.height};},id);
}
async function dragMarker(p,id,fx,fy){
 // Clicking workbench buttons scrolls the page, so bring the panorama back before using screen coordinates,
 // then keep the drop point inside the window and report the fractions actually released.
 await p.locator(sel('viewport')).scrollIntoViewIfNeeded();await p.waitForTimeout(140);
 const box=await p.locator(sel('viewport')).boundingBox();
 const height=await p.evaluate(()=>window.innerHeight);
 const lo=Math.max(.05,(4-box.y)/box.height),hi=Math.min(.95,(height-4-box.y)/box.height);
 if(!(lo<hi))throw new Error('Panorama viewport is not usable for a marker drag');
 const dropY=Math.min(Math.max(fy,lo),hi);
 const start=await markerBox(p,id);
 if(!start)throw new Error('Marker '+id+' is not visible, cannot drag it');
 await p.mouse.move(start.cx,start.cy);await p.mouse.down();
 await p.mouse.move(box.x+box.width*fx,box.y+box.height*dropY,{steps:14});
 await p.mouse.up();await p.waitForTimeout(260);
 return {box,fx,fy:dropY};
}
async function staleFlag(p,id){return p.locator('[data-role="review"][data-review-id="'+id+'"]').evaluate(el=>el.dataset.stale??null);}

const rows=[];
async function test(name,fn){try{const r=await fn();rows.push({name,...r});return r.fraction;}catch(err){rows.push({name,fraction:0,error:err.message});return 0;}}

// Network-enabled Browser; empty imports are valid under the existing schema.
// ---------- block 1: round-1 behaviour (performer filter, follow, review navigation) ----------
const navEvents=[e('a-speech','speech',A,3,7,[[3,170,0],[7,-170,10]]),e('a-water','water',A,3.5,6,[[3.5,20,0]]),e('b-speech','speech',B,3,8,[[3,-20,0]]),e('a-instrument','instrument',A,9,11,[[9,-50,0],[11,30,0]])];
const navReviews={version:1,reviews:[
 {id:'q1',start:3,end:6,source_ids:[A,B],event_ids:['a-speech','b-speech'],note:'fixture'},
 {id:'q2',start:8,end:8.4,source_ids:[A],event_ids:['a-speech'],note:'fixture silence'},
 {id:'q3',start:9,end:11,source_ids:[A],event_ids:['a-instrument'],note:'fixture moving'},
 {id:'q4',start:3,end:4,source_ids:[B],event_ids:['b-speech'],note:'fixture'},
 {id:'q5',start:4,end:5,source_ids:[A],event_ids:['a-speech'],note:'fixture'},
 {id:'q6',unresolved:true,reason:'No supported answer in this synthetic fixture.'}]};
let source=0,follow=0,nav=0;
const navBrowser=new Browser(project,path.join(out,'r2-nav-browser'));
try{
 await navBrowser.start(undefined,undefined,{'events.json':{version:1,events:navEvents},'reviews.json':navReviews});
 const p=navBrowser.page;await ready(p);
 source=await test('performer_and_class_filter',async()=>{const samples=[];await seek(p,4.5);await range(p,'yaw',175);
  for(const s of ['all',A,B])for(const c of ['all','speech','water']){
   await p.locator(sel('source-filter')).selectOption(s);await p.locator(sel('filter')).selectOption(c);await p.waitForTimeout(120);
   const expected=navEvents.filter(e=>(s==='all'||e.source===s)&&(c==='all'||e.class===c)).map(e=>e.id).sort();
   const actual=await visibleEvents(p);
   const forbidden=navEvents.filter(e=>!expected.includes(e.id));let markers=true;
   for(const f of forbidden)if(await p.locator('[data-role="marker"][data-event-id="'+f.id+'"]').isVisible())markers=false;
   samples.push({s,c,expected,actual,markers,pass:JSON.stringify(expected)===JSON.stringify(actual)&&markers});
  }await p.locator(sel('filter')).selectOption('all');return {fraction:samples.filter(x=>x.pass).length/samples.length,samples};});
 follow=await test('follow_pause_play_gap_seam_and_manual_override',async()=>{const samples=[];
  await pause(p);await p.locator(sel('source-filter')).selectOption(A);await seek(p,4.5);await checkbox(p,'follow-source',true);
  for(const t of [4.5,5.5,6.5,10]){await seek(p,t);const c=await clock(p),y=Number(await p.locator(sel('yaw')).inputValue());
   const active=navEvents.filter(e=>e.source===A&&e.start<=t&&t<e.end).sort((a,b)=>a.start-b.start||a.id.localeCompare(b.id))[0];
   samples.push({mode:'paused',t,yaw:y,pass:c.paused&&Math.abs(wrap(y-direction(active,t).azimuth))<3});}
  const held=Number(await p.locator(sel('yaw')).inputValue());await seek(p,8.2);
  samples.push({mode:'silent_gap',pass:Math.abs(wrap(Number(await p.locator(sel('yaw')).inputValue())-held))<1});
  await p.locator(sel('filter')).selectOption('water');await seek(p,6.5);
  samples.push({mode:'class_filter_does_not_change_follow',pass:Math.abs(wrap(Number(await p.locator(sel('yaw')).inputValue())-direction(navEvents[0],6.5).azimuth))<3});
  await p.locator(sel('filter')).selectOption('all');
  await seek(p,4.5);await p.locator(sel('play')).click();await p.waitForFunction(()=>!document.querySelector('[data-testid="scene-video"]').paused,undefined,{timeout:7000});
  for(let i=0;i<5;i++){await p.waitForTimeout(250);const c=await clock(p),y=Number(await p.locator(sel('yaw')).inputValue());
   samples.push({mode:'playing_seam',t:c.t,yaw:y,pass:!c.paused&&Math.abs(wrap(y-direction(navEvents[0],c.t).azimuth))<3});}
  await range(p,'yaw',30);samples.push({mode:'manual_yaw_override',pass:!(await p.locator(sel('follow-source')).isChecked())&&Math.abs(Number(await p.locator(sel('yaw')).inputValue())-30)<1});
  await pause(p);await seek(p,10);await checkbox(p,'follow-source',true);await dragViewport(p);
  samples.push({mode:'manual_drag_override',pass:!(await p.locator(sel('follow-source')).isChecked())});
  await checkbox(p,'follow-source',true);await p.locator(sel('source-filter')).selectOption('all');
  samples.push({mode:'all_disables_follow',pass:!(await p.locator(sel('follow-source')).isChecked())});
  return {fraction:samples.filter(x=>x.pass).length/samples.length,samples};});
 nav=await test('review_navigation_and_unresolved',async()=>{const samples=[];await pause(p);
  for(const r of navReviews.reviews.filter(r=>!r.unresolved)){
   await p.locator(sel('source-filter')).selectOption('all');await p.locator(sel('filter')).selectOption('all');
   await p.locator('[data-role="review"][data-review-id="'+r.id+'"]').click();await p.waitForTimeout(300);
   const c=await clock(p),t=(r.start+r.end)/2;
   const cs=navEvents.filter(e=>r.event_ids.includes(e.id)&&e.source===r.source_ids[0]);
   const active=cs.filter(e=>e.start<=t&&t<e.end).sort((a,b)=>a.start-b.start||a.id.localeCompare(b.id));
   const chosen=active[0]||cs.sort((a,b)=>Math.max(a.start-t,t-a.end,0)-Math.max(b.start-t,t-b.end,0)||a.start-b.start||a.id.localeCompare(b.id))[0];
   const y=Number(await p.locator(sel('yaw')).inputValue());
   samples.push({id:r.id,t:c.t,yaw:y,pass:c.paused&&Math.abs(c.t-t)<.2&&Math.abs(wrap(y-direction(chosen,t).azimuth))<3
    &&(await p.locator(sel('source-filter')).inputValue())===r.source_ids[0]&&!(await p.locator(sel('follow-source')).isChecked())});}
  const before=(await clock(p)).t;const unresolved=p.locator('[data-role="review"][data-review-id="q6"]');
  const readable=(await unresolved.innerText()).trim().length>10;if(await unresolved.isEnabled())await unresolved.click();await p.waitForTimeout(200);
  samples.push({id:'q6',pass:readable&&Math.abs((await clock(p)).t-before)<.05});
  return {fraction:samples.filter(x=>x.pass).length/samples.length,samples};});
}finally{await navBrowser.close();}

// ---------- block 2: revision workbench ----------
const wbEvents=[e('w1','speech',A,3,7,[[3,170,0],[7,-170,10]]),e('w2','water',A,3.5,6,[[3.5,20,0]]),e('w3','speech',B,3,8,[[3,-20,0]]),e('w4','instrument',A,9,11,[[9,-50,0],[11,30,0]])];
const wbReviews={version:1,reviews:[
 {id:'q1',start:4,end:5,source_ids:[A,B],event_ids:['w1','w3'],note:'fixture overlap'},
 {id:'q2',start:9.5,end:10.5,source_ids:[A],event_ids:['w4'],note:'fixture moving instrument'},
 {id:'q3',unresolved:true,reason:'No supported answer in this synthetic fixture.'}]};
let edit=0,keyframe=0,history=0,invalidation=0,portability=0;
const wbBrowser=new Browser(project,path.join(out,'r2-workbench-browser'));
try{
 await wbBrowser.start(undefined,undefined,{'events.json':{version:1,events:wbEvents},'reviews.json':wbReviews});
 const p=wbBrowser.page;await ready(p);await pause(p);

 edit=await test('edit_fields_and_validation',async()=>{const samples=[];
  await cleanReload(p);await pause(p);
  // a valid class change must reach export, the class filter options and marker filtering
  await pick(p,'w2');await setFields(p,{cls:'door',start:3.5,end:6});await apply(p);
  let doc=await exported(p);
  samples.push({step:'class_edit_export',pass:(await errorText(p))===''&&byId(doc,'w2')?.class==='door'});
  const options=await p.locator(sel('filter')).evaluate(s=>[...s.options].map(o=>o.value));
  samples.push({step:'class_filter_options',options,pass:options.includes('door')&&!options.includes('water')});
  await seek(p,4.5);await range(p,'yaw',20);await p.locator(sel('filter')).selectOption('door');await p.waitForTimeout(140);
  samples.push({step:'class_edit_filtering',pass:JSON.stringify(await visibleEvents(p))===JSON.stringify(['w2'])});
  await p.locator(sel('filter')).selectOption('all');
  // a valid interval change must move the event's activity window
  await pick(p,'w3');await setFields(p,{cls:'speech',start:20,end:24});await apply(p);
  doc=await exported(p);const w3=byId(doc,'w3');
  samples.push({step:'interval_edit_export',pass:(await errorText(p))===''&&Math.abs(w3?.start-20)<.001&&Math.abs(w3?.end-24)<.001});
  await seek(p,22);await range(p,'yaw',-20);
  samples.push({step:'interval_edit_active_after',pass:!!(await markerBox(p,'w3'))});
  await seek(p,5);
  samples.push({step:'interval_edit_inactive_before',pass:(await markerBox(p,'w3'))===null});
  // rejected changes must report an error and leave the annotation state untouched
  const bad=[{name:'end_not_after_start',id:'w2',fields:{start:10,end:10}},
             {name:'start_below_zero',id:'w2',fields:{start:-1,end:5}},
             {name:'end_above_duration',id:'w2',fields:{start:50,end:61}},
             {name:'empty_start',id:'w2',fields:{start:'',end:5}}];
  for(const b of bad){
   const guard=norm(await exported(p));
   await pick(p,b.id);if(Object.keys(b.fields).length)await setFields(p,b.fields);await apply(p);
   const message=await errorText(p),after=norm(await exported(p));
   samples.push({step:'reject_'+b.name,message,pass:message.length>0&&after===guard});
  }
  return {fraction:samples.filter(x=>x.pass).length/samples.length,samples};});

 keyframe=await test('marker_keyframe_dragging',async()=>{const samples=[];
  await cleanReload(p);await pause(p);
  // stationary single-keyframe event: the stored keyframe and the redrawn marker must both follow the drop
  await pick(p,'w2');await seek(p,4.5);await range(p,'yaw',0);
  const before=Number(await p.locator(sel('yaw')).inputValue());
  const dropped=await dragMarker(p,'w2',.65,.35);
  const expectAz=wrap(0+120*(.5-dropped.fx)),expectEl=90*(.5-dropped.fy);
  let doc=await exported(p);const k=byId(doc,'w2')?.trajectory?.[0]||{};
  samples.push({step:'single_keyframe_values',azimuth:k.azimuth,elevation:k.elevation,expectAz,expectEl,
   pass:Math.abs(wrap((k.azimuth??999)-expectAz))<2&&Math.abs((k.elevation??999)-expectEl)<2});
  const box=await markerBox(p,'w2');
  samples.push({step:'marker_redrawn_at_drop',box,pass:!!box&&Math.abs(box.fx-dropped.fx)<.035&&Math.abs(box.fy-dropped.fy)<.035});
  samples.push({step:'drag_does_not_rotate_view',pass:Math.abs(Number(await p.locator(sel('yaw')).inputValue())-before)<.5});
  samples.push({step:'drag_is_undoable',pass:!(await disabledState(p,'undo'))});
  const reverted=await clickHistory(p,'undo');
  doc=await exported(p);
  samples.push({step:'drag_undo_restores_keyframe',reverted,pass:reverted&&Math.abs(byId(doc,'w2')?.trajectory?.[0]?.azimuth-20)<.001});
  // two-keyframe event: only the keyframe nearest the playhead may move
  await pick(p,'w1');await seek(p,6.9);
  const live=direction(wbEvents[0],6.9);await range(p,'yaw',live.azimuth);await p.waitForTimeout(140);
  const second=await dragMarker(p,'w1',.35,.55);
  const az2=wrap(live.azimuth+120*(.5-second.fx)),el2=90*(.5-second.fy);
  doc=await exported(p);const traj=byId(doc,'w1')?.trajectory||[];
  samples.push({step:'nearest_keyframe_moved',traj,pass:traj.length===2&&Math.abs(wrap((traj[1]?.azimuth??999)-az2))<2&&Math.abs((traj[1]?.elevation??999)-el2)<2});
  samples.push({step:'other_keyframe_untouched',pass:Math.abs(wrap((traj[0]?.azimuth??999)-170))<.5&&Math.abs((traj[0]?.elevation??999)-0)<.5});
  return {fraction:samples.filter(x=>x.pass).length/samples.length,samples};});

 history=await test('atomic_undo_and_redo',async()=>{const samples=[];
  await cleanReload(p);await pause(p);
  samples.push({step:'fresh_undo_disabled',pass:await disabledState(p,'undo')});
  samples.push({step:'fresh_redo_disabled',pass:await disabledState(p,'redo')});
  const s0=norm(await exported(p));
  await pick(p,'w2');await setFields(p,{cls:'door',start:3.5,end:6});await apply(p);const s1=norm(await exported(p));
  await pick(p,'w3');await setFields(p,{cls:'speech',start:20,end:24});await apply(p);const s2=norm(await exported(p));
  await pick(p,'w2');await seek(p,4.5);await range(p,'yaw',0);await dragMarker(p,'w2',.6,.45);const s3=norm(await exported(p));
  samples.push({step:'three_changes_differ',pass:new Set([s0,s1,s2,s3]).size===4});
  // Three distinct changes must take exactly three undos: a button that ran out early is not an atomic history.
  let stepped=await clickHistory(p,'undo');
  samples.push({step:'undo_1_is_one_step',stepped,pass:stepped&&norm(await exported(p))===s2});
  stepped=await clickHistory(p,'undo');
  samples.push({step:'undo_2_is_one_step',stepped,pass:stepped&&norm(await exported(p))===s1});
  stepped=await clickHistory(p,'undo');
  samples.push({step:'undo_3_reaches_start',stepped,pass:stepped&&norm(await exported(p))===s0});
  samples.push({step:'undo_disabled_at_start',pass:await disabledState(p,'undo')});
  samples.push({step:'redo_available_at_start',pass:!(await disabledState(p,'redo'))});
  stepped=await clickHistory(p,'redo');
  samples.push({step:'redo_1',stepped,pass:stepped&&norm(await exported(p))===s1});
  const again=await clickHistory(p,'redo')&&await clickHistory(p,'redo');
  samples.push({step:'redo_to_latest',stepped:again,pass:again&&norm(await exported(p))===s3});
  samples.push({step:'redo_disabled_at_latest',pass:await disabledState(p,'redo')});
  await clickHistory(p,'undo');
  await pick(p,'w4');await setFields(p,{cls:'instrument',start:30,end:32});await apply(p);
  samples.push({step:'new_change_clears_redo',pass:await disabledState(p,'redo')});
  return {fraction:samples.filter(x=>x.pass).length/samples.length,samples};});

 invalidation=await test('derived_state_and_review_freshness',async()=>{const samples=[];
  await cleanReload(p);await pause(p);
  samples.push({step:'initial_freshness',flags:[await staleFlag(p,'q1'),await staleFlag(p,'q2'),await staleFlag(p,'q3')],
   pass:(await staleFlag(p,'q1'))==='false'&&(await staleFlag(p,'q2'))==='false'&&(await staleFlag(p,'q3'))==='false'});
  await pick(p,'w4');await setFields(p,{cls:'instrument',start:20,end:22});await apply(p);
  samples.push({step:'edit_makes_review_stale',pass:(await staleFlag(p,'q2'))==='true'&&(await staleFlag(p,'q1'))==='false'});
  await clickHistory(p,'undo');
  samples.push({step:'undo_restores_freshness',pass:(await staleFlag(p,'q2'))==='false'});
  // follow target must be recomputed from the edited intervals
  await p.locator(sel('source-filter')).selectOption(A);await seek(p,4.5);await checkbox(p,'follow-source',true);await p.waitForTimeout(220);
  const first=Number(await p.locator(sel('yaw')).inputValue());
  samples.push({step:'follow_before_edit',yaw:first,pass:Math.abs(wrap(first-direction(wbEvents[0],4.5).azimuth))<3});
  await pick(p,'w1');await setFields(p,{cls:'speech',start:10,end:12});await apply(p);await p.waitForTimeout(320);
  const second=Number(await p.locator(sel('yaw')).inputValue());
  samples.push({step:'follow_after_edit',yaw:second,pass:(await p.locator(sel('follow-source')).isChecked())&&Math.abs(wrap(second-20))<3});
  return {fraction:samples.filter(x=>x.pass).length/samples.length,samples};});

 portability=await test('export_import_and_persistence',async()=>{const samples=[];
  await cleanReload(p);await pause(p);
  const start=await exported(p);
  samples.push({step:'export_matches_submission',pass:norm(start)===norm({events:wbEvents})});
  const edited=structuredClone(start);
  byId(edited,'w3').class='bell';byId(edited,'w2').start=4;
  edited.events.push({id:'w5',class:'laughter',source:A,start:30,end:32,trajectory:[{time:30,azimuth:-70,elevation:5}]});
  await p.locator(sel('import-input')).fill(JSON.stringify(edited));
  await p.locator(sel('import-apply')).click();await p.waitForTimeout(300);
  let now=await exported(p);
  samples.push({step:'valid_import_applied',pass:(await errorText(p))===''&&byId(now,'w3')?.class==='bell'&&!!byId(now,'w5')&&now.events.length===5});
  const options=await p.locator(sel('filter')).evaluate(s=>[...s.options].map(o=>o.value));
  samples.push({step:'import_updates_views',options,pass:options.includes('bell')&&options.includes('laughter')
   &&(await p.locator('[data-role="event"]').count())===5});
  for(const [name,text] of [['not_json','{'],['bad_class',JSON.stringify({version:1,events:[{...byId(start,'w1'),class:'banana'}]})],
   ['duplicate_ids',JSON.stringify({version:1,events:[byId(start,'w1'),byId(start,'w1')]})],
   ['bad_interval',JSON.stringify({version:1,events:[{...byId(start,'w1'),start:9,end:4}]})],
   ['no_trajectory',JSON.stringify({version:1,events:[{...byId(start,'w1'),trajectory:[]}]})]]){
   const guard=norm(await exported(p));
   await p.locator(sel('import-input')).fill(text);await p.locator(sel('import-apply')).click();await p.waitForTimeout(220);
   const message=await errorText(p);
   samples.push({step:'reject_import_'+name,message,pass:message.length>0&&norm(await exported(p))===guard});
  }
  // Empty is a valid document (at most600 entries). It must commit atomically and persist.
  await p.locator(sel('import-input')).fill(JSON.stringify({version:1,events:[]}));
  await p.locator(sel('import-apply')).click();await p.waitForTimeout(220);
  const empty=await exported(p);
  samples.push({step:'valid_empty_import',pass:(await errorText(p))===''&&empty.events.length===0});
  await p.reload();await ready(p);await pause(p);
  const emptyReload=await exported(p);
  samples.push({step:'empty_import_persists',pass:emptyReload.events.length===0});
  await p.locator(sel('reset')).click();await p.waitForTimeout(220);
  samples.push({step:'reset_recovers_after_empty',pass:norm(await exported(p))===norm({events:wbEvents})});
  const persisted=norm(await exported(p));
  await p.reload();await ready(p);await pause(p);
  samples.push({step:'edits_persist_across_reload',pass:norm(await exported(p))===persisted});
  await p.locator(sel('reset')).click();await p.waitForTimeout(240);
  samples.push({step:'reset_restores_submission',pass:norm(await exported(p))===norm({events:wbEvents})});
  await p.reload();await ready(p);await pause(p);
  samples.push({step:'reset_persists',pass:norm(await exported(p))===norm({events:wbEvents})});
  return {fraction:samples.filter(x=>x.pass).length/samples.length,samples};});
}finally{await wbBrowser.close();}

// Exercise valid-empty import with the actual submitted active-event views too.
const actualEmpty=new Browser(project,path.join(out,'actual-empty-browser'));
try{
 await actualEmpty.start();const p=actualEmpty.page;await ready(p);await pause(p);
 const original=JSON.parse(await fs.readFile(path.join(project,'events.json'),'utf8'));
 const chosen=original.events[0];if(chosen)await seek(p,(chosen.start+chosen.end)/2);
 await revealControl(p,'import-input');await p.locator(sel('import-input')).fill(JSON.stringify({version:1,events:[]}));
 await revealControl(p,'import-apply');await p.locator(sel('import-apply')).click();await p.waitForTimeout(200);
 const sample={step:'valid_empty_import_actual_scene',pass:(await errorText(p))===''&&(await exported(p)).events.length===0&&actualEmpty.errors.length===0,errors:[...actualEmpty.errors],message:await errorText(p)};
 const item=rows.find(r=>r.name==='export_import_and_persistence');
 if(!item.samples)item.samples=[];
 item.samples.push(sample);
 await p.reload();await ready(p);await pause(p);
 item.samples.push({step:'actual_empty_import_persists',pass:(await exported(p)).events.length===0&&actualEmpty.errors.length===0});
 await revealControl(p,'reset');await p.locator(sel('reset')).click();await p.waitForTimeout(180);
 item.samples.push({step:'actual_empty_reset_recovers',pass:norm(await exported(p))===norm(original)});
 item.fraction=item.samples.filter(s=>s.pass).length/item.samples.length;portability=item.fraction;
}finally{await actualEmpty.close();}

const baseApp=base.implementation.score*(22/48);
const workbench=5*edit+4*keyframe+5*history+2*invalidation+2*portability;
const implementation=baseApp+2*source+3*follow+3*nav+workbench;
const low=Math.round((perception.score+implementation)*100)/100;
const result={version:'roomsound-r3-driver-v4',maximum:100,score_without_judge:low,
 score_interval:[low,Math.round((low+2)*100)/100],perception,
 implementation:{score:implementation,maximum:48,base_app:baseApp,source_filter:2*source,follow:3*follow,review_navigation:3*nav,
  workbench:{score:workbench,maximum:18,edit_fields:5*edit,keyframe_drag:4*keyframe,undo_redo:5*history,invalidation:2*invalidation,portability:2*portability}},
 component_fractions:{base_app:base.implementation.score/48,source_filter:source,follow:follow,review_navigation:nav,
  edit_fields:edit,keyframe_drag:keyframe,undo_redo:history,invalidation:invalidation,portability:portability},
 evidence_judge:{status:'pending',maximum:2},diagnostics:rows,evaluated_at:new Date().toISOString()};
await fs.writeFile(path.join(out,'result.json'),JSON.stringify(result,null,2));
console.log(JSON.stringify({score_interval:result.score_interval,content:perception.score,implementation,
 base_app:baseApp,source,follow,nav,edit,keyframe,history,invalidation,portability}));
