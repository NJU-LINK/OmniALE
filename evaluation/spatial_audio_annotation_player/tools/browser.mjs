import http from 'node:http';import fs from 'node:fs/promises';import path from 'node:path';import {createRequire} from 'node:module';
const require=createRequire(process.env.OMNIALE_PACKAGE_JSON||import.meta.url);export const {chromium}=require('playwright');
export const ROOT=path.resolve(import.meta.dirname,'..');
export function safePath(root,relative){root=path.resolve(root);const target=path.resolve(root,relative);if(target!==root&&!target.startsWith(root+path.sep))throw new Error('Path outside candidate project');return target;}
function inheritedProxy(){
 const value=process.env.HTTPS_PROXY||process.env.HTTP_PROXY;
 if(!value)return undefined;
 const url=new URL(value),proxy={server:url.origin,bypass:'localhost,127.0.0.1,[::1]'};
 if(url.username)proxy.username=decodeURIComponent(url.username);
 if(url.password)proxy.password=decodeURIComponent(url.password);
 return proxy;
}
export async function serve(project){
 const server=http.createServer(async(req,res)=>{try{
  const u=new URL(req.url,'http://localhost');const p=decodeURIComponent(u.pathname);let f;
  if(p.startsWith('/media/')){if(!['scene.mp4','scene-foa.wav','scene-mono.wav','scene-stereo.wav'].includes(p.slice(7)))throw new Error('Unknown media');f=path.join((process.env.OMNIALE_ROOMSOUND_MEDIA || path.join(ROOT,'gt/media')),p.slice(7));}
  else {f=p.startsWith('/output/')?safePath(project,p.slice(8)):safePath(project,p==='/'?'index.html':p.slice(1));if(!['.html','.css','.js','.mjs','.json','.svg','.png','.md'].includes(path.extname(f)))throw new Error('Unsupported resource');}
  const b=await fs.readFile(f),mime={'.html':'text/html; charset=utf-8','.css':'text/css','.js':'text/javascript','.mjs':'text/javascript','.json':'application/json','.mp4':'video/mp4','.wav':'audio/wav','.svg':'image/svg+xml','.png':'image/png','.md':'text/plain; charset=utf-8'};
  let start=0,end=b.length-1,code=200;const headers={'Content-Type':mime[path.extname(f)],'Accept-Ranges':'bytes','Cache-Control':'no-store','Content-Security-Policy':"default-src 'self'; script-src 'self' 'unsafe-inline' blob:; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; worker-src 'self' blob:; object-src 'none'; base-uri 'none'"};
  if(req.headers.range){const m=/^bytes=(\d*)-(\d*)$/.exec(req.headers.range);if(!m)throw new Error('Bad range');if(!m[1])start=Math.max(0,b.length-Number(m[2]));else{start=Number(m[1]);if(m[2])end=Math.min(end,Number(m[2]));}if(start>end||start>=b.length){res.writeHead(416,{'Content-Range':`bytes */${b.length}`}).end();return;}code=206;headers['Content-Range']=`bytes ${start}-${end}/${b.length}`;}
  headers['Content-Length']=end-start+1;res.writeHead(code,headers).end(req.method==='HEAD'?undefined:b.subarray(start,end+1));
 }catch{res.writeHead(404).end('Resource unavailable');}});
 await new Promise(r=>server.listen(0,'127.0.0.1',r));return {server,url:'http://127.0.0.1:'+server.address().port};
}
export class Browser{
 constructor(project,out){this.project=path.resolve(project);this.out=path.resolve(out);this.n=0;this.errors=[];}
 async start(initScript,mediaOverride,overrides={}){await fs.mkdir(this.out,{recursive:true});Object.assign(this,await serve(this.project));this.browser=await chromium.launch({headless:true,executablePath:process.env.OMNIALE_CHROME_PATH||process.env.OMNIALE_CHROMIUM||undefined,proxy:inheritedProxy(),args:['--autoplay-policy=user-gesture-required','--disable-audio-output']});this.context=await this.browser.newContext({viewport:{width:1280,height:900},serviceWorkers:'block'});if(mediaOverride)await this.context.route('**/media/scene-foa.wav',r=>r.fulfill({status:200,contentType:'audio/wav',body:mediaOverride}));for(const [resource,body] of Object.entries(overrides))await this.context.route('**/'+resource,r=>r.fulfill({status:200,contentType:'application/json',body:JSON.stringify(body)}));if(initScript)await this.context.addInitScript(initScript);this.page=await this.context.newPage();this.page.on('pageerror',e=>this.errors.push(e.message));await this.page.goto(this.url);await this.page.waitForTimeout(350);}
 async state(){return this.page.evaluate(()=>({title:document.title,text:document.body.innerText.slice(0,24000),controls:[...document.querySelectorAll('button,input,select')].map(e=>({tag:e.tagName,text:e.textContent?.slice(0,120),testid:e.dataset.testid,value:e.value,checked:e.checked,disabled:e.disabled})),media:[...document.querySelectorAll('audio,video')].map(e=>({tag:e.tagName,src:e.currentSrc||e.src,paused:e.paused,currentTime:e.currentTime,duration:Number.isFinite(e.duration)?e.duration:null,muted:e.muted,volume:e.volume,readyState:e.readyState,error:e.error?.message})),markers:[...document.querySelectorAll('[data-role="marker"]')].map(e=>{const r=e.getBoundingClientRect();return {id:e.dataset.eventId,x:r.x+r.width/2,y:r.y+r.height/2,visible:!!(r.width&&r.height)&&getComputedStyle(e).visibility!=='hidden'&&getComputedStyle(e).display!=='none'};})}));}
 async inspect(){const file=path.join(this.out,'page-'+(++this.n)+'.png');await this.page.screenshot({path:file,fullPage:true});return {...await this.state(),errors:this.errors,file};}
 async action(a){const p=this.page,l=a.selector?p.locator(a.selector):null;
  if(a.type==='click')await l.click({timeout:4000});else if(a.type==='fill')await l.fill(String(a.value),{timeout:4000});else if(a.type==='check')await l.setChecked(Boolean(a.checked),{timeout:4000});else if(a.type==='select')await l.selectOption(String(a.value),{timeout:4000});
  else if(a.type==='range')await l.evaluate((e,v)=>{e.value=String(v);e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}));},a.value);
  else if(a.type==='seek')await p.locator(a.selector||'video').first().evaluate((e,t)=>{e.currentTime=t;},a.seconds);
  else if(a.type==='wait')await p.waitForTimeout(Math.min(10000,Math.max(0,a.ms||0)));else if(a.type==='reload')await p.reload();
  else if(a.type==='drag'){const b=await l.boundingBox();await p.mouse.move(b.x+b.width*.5,b.y+b.height*.5);await p.mouse.down();await p.mouse.move(b.x+b.width*.5+Number(a.dx||0),b.y+b.height*.5,{steps:10});await p.mouse.up();}
  else throw new Error('Unsupported browser action');await p.waitForTimeout(100);
 }
 async close(){await this.browser?.close();if(this.server)await new Promise(r=>{this.server.close(r);this.server.closeAllConnections();});}
}
if(process.argv[1]&&path.resolve(process.argv[1])===path.resolve(import.meta.filename)){console.log((await serve(path.resolve(process.argv[2]||path.join(ROOT,'starter')))).url);}
