import fs from 'node:fs/promises';
import path from 'node:path';
import {spawnSync} from 'node:child_process';
import {Browser,ROOT} from './browser.mjs';
const project=path.resolve(process.argv[2]),out=path.resolve(process.argv[3]);
await fs.mkdir(out,{recursive:true});
const PY=(process.env.OMNIALE_PYTHON || 'python3');
const metric=spawnSync(PY,[path.join(ROOT,'tools/metrics_v2.py'),path.join(project,'events.json')],{encoding:'utf8',windowsHide:true});
if(metric.status!==0)throw new Error(metric.stderr);
const perception=JSON.parse(metric.stdout);
const baseOut=path.join(out,'base');
if(!process.argv.includes('--reuse-base')){
 const base=spawnSync(process.execPath,[path.join(ROOT,'tools/evaluate-ui-compatible.mjs'),project,baseOut],{encoding:'utf8',windowsHide:true});
 await fs.writeFile(path.join(out,'base-driver.log'),base.stdout+base.stderr);
 if(base.status!==0)throw new Error('Base driver failed: '+base.stderr.slice(-2000));
}
const baseline=JSON.parse(await fs.readFile(path.join(baseOut,'result.json'),'utf8'));
const checks=structuredClone(baseline.implementation.checks);
const diagnostics=[];
const sel=id=>'[data-testid="'+id+'"]',wrap=a=>((a+180)%360+360)%360-180;
async function range(p,id,value){await p.locator(sel(id)).evaluate((e,v)=>{e.value=String(v);e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}));},value);await p.waitForTimeout(120);}
async function seek(p,t){await range(p,'seek',t);await p.waitForFunction(t=>Math.abs(document.querySelector('[data-testid="scene-video"]').currentTime-t)<.03,t);await p.waitForTimeout(160);}
function direction(e,t){const a=e.trajectory;if(t<=a[0].time)return a[0];for(let i=1;i<a.length;i++)if(t<=a[i].time){const f=(t-a[i-1].time)/(a[i].time-a[i-1].time);return {azimuth:wrap(a[i-1].azimuth+f*wrap(a[i].azimuth-a[i-1].azimuth)),elevation:a[i-1].elevation+f*(a[i].elevation-a[i-1].elevation)};}return a.at(-1);}
const event=(id,c,start,end,trajectory)=>({id,class:c,source:'src-'+id,start,end,trajectory:trajectory.map(([time,azimuth,elevation])=>({time,azimuth,elevation}))});
const fixtures=[event('seam','speech',3,8,[[3,170,4],[8,-170,20]]),event('overlap','speech',3,8,[[3,-30,0]]),event('high','water',8,12,[[8,70,50]]),event('moving','footsteps',12,18,[[12,-100,-20],[15,-20,10],[18,70,0]]),event('laugh','laughter',20,24,[[20,20,5]])];
const candidateEvents=JSON.parse(await fs.readFile(path.join(project,'events.json'),'utf8')).events||[];
const candidateSources=[...new Set(candidateEvents.map(e=>e.source))];
for(let i=0;i<fixtures.length;i++)if(candidateSources.length)fixtures[i].source=candidateSources[i%candidateSources.length];
async function record(name,fn){try{const r=await fn();diagnostics.push({name,...r});return r.fraction;}catch(e){diagnostics.push({name,fraction:0,error:e.message});return 0;}}
const b=new Browser(project,path.join(out,'fixture-browser'));
let marker=0,filter=0;
try{
 await b.start(undefined,undefined,{'events.json':{version:1,events:fixtures}});
 const p=b.page;
 await p.waitForFunction(()=>document.querySelector('[data-testid="scene-video"]')?.readyState>=2);
 marker=await record('generic_marker_trajectories',async()=>{
  const samples=[];
  for(const [t,y] of [[3,170],[4.2,179],[5.5,-179],[7.9,-160],[8,0],[10,70],[12,-100],[13.5,-60],[16.5,25],[18,25],[22,20]]){
   await seek(p,t);await range(p,'yaw',y);await p.locator(sel('filter')).selectOption('all');
   for(const e of fixtures){const d=direction(e,t),delta=wrap(d.azimuth-y),visible=e.start<=t&&t<e.end&&Math.abs(delta)<60&&Math.abs(d.elevation)<45;
    const r=await p.evaluate(({id})=>{const v=document.querySelector('[data-testid="viewport"]').getBoundingClientRect(),m=document.querySelector('[data-role="marker"][data-event-id="'+CSS.escape(id)+'"]');if(!m)return {visible:false};const a=m.getBoundingClientRect(),s=getComputedStyle(m);return {visible:a.width>0&&a.height>0&&s.display!=='none'&&s.visibility!=='hidden',x:(a.x+a.width/2-v.x)/v.width,y:(a.y+a.height/2-v.y)/v.height};},{id:e.id});
    const pass=r.visible===visible&&(!visible||(Math.abs(r.x-(.5-delta/120))<.04&&Math.abs(r.y-(.5-d.elevation/90))<.05));
    samples.push({t,y,id:e.id,expected_visible:visible,...r,pass});
   }
  }return {fraction:samples.filter(x=>x.pass).length/samples.length,samples};
 });
 filter=await record('filter_timeline_and_markers_all_classes',async()=>{
  const samples=[];
  for(const c of ['speech','water','footsteps','laughter']){
   const e=fixtures.find(e=>e.class===c),t=(e.start+e.end)/2;
   await seek(p,t);await range(p,'yaw',direction(e,t).azimuth);
   for(const chosen of ['all',c,...['speech','water','footsteps','laughter'].filter(x=>x!==c)]){
    await p.locator(sel('filter')).selectOption(chosen);await p.waitForTimeout(100);
    const expected=fixtures.filter(e=>chosen==='all'||e.class===chosen).map(e=>e.id).sort();
    const actual=await p.locator('[data-role="event"]:visible').evaluateAll(es=>es.map(e=>e.dataset.eventId).sort());
    const forbidden=fixtures.filter(e=>chosen!=='all'&&e.class!==chosen);
    let markerPass=true;for(const f of forbidden)if(await p.locator('[data-role="marker"][data-event-id="'+f.id+'"]').isVisible())markerPass=false;
    samples.push({c,chosen,expected,actual,markerPass,pass:JSON.stringify(actual)===JSON.stringify(expected)&&markerPass});
   }
  }return {fraction:samples.filter(x=>x.pass).length/samples.length,samples};
 });
}finally{await b.close();}
function component(x,rate,f){let re=0,im=0;for(let i=0;i<x.length;i++){const a=2*Math.PI*f*i/rate;re+=x[i]*Math.cos(a);im-=x[i]*Math.sin(a);}return {re:2*re/x.length,im:2*im/x.length,amplitude:2*Math.hypot(re,im)/x.length};}
const audio=new Browser(project,path.join(out,'transfer-browser'));
let decoder=0;
try{
 await audio.start(await fs.readFile(path.join(ROOT,'tools/pcm-tap.js'),'utf8'),await fs.readFile(path.join(ROOT,'tools/transfer-probe.wav')));
 const p=audio.page;await p.waitForFunction(()=>document.querySelector('[data-testid="scene-video"]')?.readyState>=2);
 await range(p,'volume',1);await seek(p,10);await p.locator(sel('play')).click();await p.waitForTimeout(600);
 decoder=await record('independent_channel_transfer_live_yaw',async()=>{
  const samples=[];
  for(const yaw of [0,-45,90,135,179,-179]){
   await range(p,'yaw',yaw);await p.waitForTimeout(180);
   await p.evaluate(()=>{window.__auditPCM.blocks=[];window.__auditPCM.recording=true;});await p.waitForTimeout(650);
   const data=await p.evaluate(()=>{window.__auditPCM.recording=false;return {blocks:window.__auditPCM.blocks};});
   const sampleFile=path.join(out,'pcm-'+yaw+'.json');await fs.writeFile(sampleFile,JSON.stringify(data));
   const fitted=spawnSync(PY,[path.join(ROOT,'tools/analyze_probe.py'),sampleFile],{encoding:'utf8',windowsHide:true});if(fitted.status!==0)throw new Error(fitted.stderr);
   const fit=JSON.parse(fitted.stdout);
   const a=yaw*Math.PI/180,expected=[.0175,.025*Math.cos(a),0,-.025*Math.sin(a),.0075],row=[];
   for(const [i,f] of [317,431,557,683,911].entries()){
    const l={amplitude:fit.left[i]},r={amplitude:fit.right[i]},target=expected[i],rightTarget=i===0||i===4?target:-target;
    const gains=Math.abs(l.amplitude-target)<Math.max(.0008,Math.abs(target)*.09)&&Math.abs(r.amplitude-rightTarget)<Math.max(.0008,Math.abs(target)*.09);
    const cosine=fit.phase_error;
    const phase=fit.phase_error<.02;
    row.push({f,target,left:l.amplitude,right:r.amplitude,cosine,pass:gains&&phase});
   }
   samples.push({yaw,sample_count:fit.sample_count,channels:row,pass:fit.sample_count>10000&&row.every(x=>x.pass)});
  }return {fraction:samples.filter(x=>x.pass).length/samples.length,samples};
 });
}finally{await audio.close();}
for(const c of checks){
 if(c.name==='marker_projection_and_visibility'){c.original_score=c.score;c.score=c.max*(.5*c.fraction+.5*marker);}
 if(c.name==='event_class_filter'){c.original_score=c.score;c.score=c.max*filter;}
 if(c.name==='actual_foa_decoder'){c.original_score=c.score;c.score=c.max*decoder;}
 if(c.name==='responsive_layout_and_evidence'){c.original_score=c.score;c.max=1;c.score=c.layout?.scroll<=c.layout?.width+4&&c.layout?.viewport>240?1:0;}
}
const implementation=checks.reduce((s,c)=>s+c.score,0);
const result={version:'starss23-eval-v2',score_without_judge:Math.round((perception.score+implementation)*100)/100,
 score_interval:[Math.round((perception.score+implementation)*100)/100,Math.round((perception.score+implementation+2)*100)/100],
 maximum:100,perception,implementation:{score:implementation,maximum:48,checks},evidence_judge:{status:'pending',maximum:2},diagnostics,
 historical_same_candidate_score:baseline.score,evaluated_at:new Date().toISOString()};
await fs.writeFile(path.join(out,'result.json'),JSON.stringify(result,null,2));
console.log(JSON.stringify({score_interval:result.score_interval,perception:perception.score,implementation,marker,filter,decoder}));
