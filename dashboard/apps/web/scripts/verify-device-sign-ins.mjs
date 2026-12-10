import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {once} from 'node:events';
import {createServer} from 'node:net';
import {createWriteStream} from 'node:fs';
import {readFile,mkdir,mkdtemp,rm,writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {browser,until} from './cdp-browser.mjs';

const option=(name)=>{const i=process.argv.indexOf(name);if(i<0)return null;if(!process.argv[i+1]||process.argv[i+1].startsWith('--'))throw new Error('Missing '+name+' value');return process.argv[i+1];};
const repo=fileURLToPath(new URL('../../../../',import.meta.url)).replace(/\/$/,'');
const temporary=await mkdtemp(join(tmpdir(),'factory-device-ui-'));
const output=option('--screenshots')?resolve(option('--screenshots')):join(temporary,'screenshots');
const nextEnvPath=repo+'/dashboard/apps/web/next-env.d.ts';
const originalNextEnv=await readFile(nextEnvPath);
await mkdir(output,{recursive:true});
const reservation=createServer();reservation.listen(0,'127.0.0.1');await once(reservation,'listening');
const port=reservation.address().port;await new Promise(resolve=>reservation.close(resolve));
const log=createWriteStream(join(temporary,'next.log'));
await once(log,'open');
const server=spawn(process.execPath,[repo+'/dashboard/apps/web/node_modules/next/dist/bin/next','dev','--hostname','127.0.0.1','--port',String(port)],{
  cwd:repo+'/dashboard/apps/web',detached:true,
  env:{PATH:process.env.PATH,HOME:process.env.HOME,NODE_ENV:'development',NEXT_TELEMETRY_DISABLED:'1',
    WEB_UI_USERNAME:'ui-fixture',WEB_UI_PASSWORD:'synthetic-ui-fixture',SANDBOX_CONTROL_PLANE_URL:'http://127.0.0.1:9',APPS_BASE_DOMAIN:'example.test'},
  stdio:['ignore',log,log],
});
let b;
const instances=[{instance_id:'codex-work',name:'Codex Work',managed:true,signed_in:false,account:null},
  {instance_id:'codex-other',name:'Codex Other',managed:true,signed_in:true,account:'other@example.test'}];
const initial={id:'device-workstation',environment_id:'environment-workstation',name:'Workstation',status:'waiting_for_approval',error:null,
  approval_code:'TEST-ONLY',access_url:null,instances:[],attempt:null,revocation_status:null,updated_at:'2026-12-06T00:00:00Z'};
let device=structuredClone(initial);let calls=[];let flow=0;let failRefresh=false;
const manifest=JSON.parse(await readFile(repo+'/dashboard/apps/web/tests/fixtures/provider-manifest.json','utf8')).map(row=>({...row,device_signin:row.id==='codex'}));
const ready=()=>({...initial,status:'ready',approval_code:null,instances:structuredClone(instances),access_url:'https://workstation.example.test/settings/access'});
const expressionSection='document.querySelector(\'section[aria-labelledby="device-sign-ins-title"]\')';
try {
  await until(async()=>{try{return (await fetch(`http://127.0.0.1:${port}/api/health`)).ok;}catch{return false;}},'Next dev server',30000);
  b=await browser(option('--browser') ?? 'chromium');
  await b.call('Network.enable');
  await b.call('Network.setExtraHTTPHeaders',{headers:{Authorization:'Basic '+Buffer.from('ui-fixture:synthetic-ui-fixture').toString('base64')}});
  b.on('Fetch.requestPaused',async event=>{
    const url=new URL(event.request.url), method=event.request.method;
    const body=event.request.postData?JSON.parse(event.request.postData):{};
    calls.push({path:url.pathname,method,body});
    let status=200,result;
    if(url.pathname==='/api/providers') result=manifest;
    else if(url.pathname==='/api/device-sign-ins/hosts') result={hosts:[{environment_id:initial.environment_id,name:initial.name}]};
    else if(url.pathname==='/api/device-sign-ins' && method==='GET') result={devices:[device]};
    else if(url.pathname==='/api/device-sign-ins' && method==='POST') {device=ready();result=device;}
    else if(url.pathname.endsWith('/refresh')) {
      if(failRefresh) {status=503;result={detail:'Synthetic connection failure: retry explicitly.'};failRefresh=false;}
      else result=device;
    } else if(url.pathname.endsWith('/login')) {
      assert.equal(body.instance_id,'codex-work');
      flow++;
      device={...device,attempt:{id:'attempt-'+flow,instance_id:body.instance_id,phase:'waiting',authorization_url:'https://auth.openai.com/authorize?state=fixture-'+flow,expires_at:'2026-12-06T23:59:59Z',error:null}};
      result=device;
    } else if(url.pathname.endsWith('/complete')) {
      assert.equal(body.attempt_id,device.attempt.id);assert.match(body.callback_url,/fixture-callback/);
      device={...device,instances:device.instances.map(i=>i.instance_id==='codex-work'?{...i,signed_in:true,account:'operator@example.test'}:i),attempt:{...device.attempt,phase:'succeeded',authorization_url:null}};
      result=device;
    } else if(url.pathname.endsWith('/cancel')) {device={...device,attempt:{...device.attempt,phase:'cancelled',authorization_url:null}};result=device;}
    else if(url.pathname.endsWith('/sign-out')) {assert.equal(body.confirmed,true);device={...device,instances:device.instances.map(i=>i.instance_id===body.instance_id?{...i,signed_in:false,account:null}:i)};result=device;}
    else if(url.pathname==='/api/device-sign-ins/'+device.id && method==='DELETE') {device={...device,status:'removed',approval_code:null,instances:[],attempt:null,revocation_status:'unverified'};result=device;}
    else {status=503;result={detail:'Unavailable in isolated browser verification.'};}
    try {
      await b.call('Fetch.fulfillRequest',{requestId:event.requestId,responseCode:status,responseHeaders:[{name:'content-type',value:'application/json'}],body:Buffer.from(JSON.stringify(result)).toString('base64')});
    } catch(error) {
      if(!error.message.includes('Invalid InterceptionId')) throw error;
    }
  });
  await b.call('Fetch.enable',{patterns:[{urlPattern:'*/api/*',requestStage:'Request'}]});
  const navigate=async()=>{
    await b.call('Page.navigate',{url:`http://127.0.0.1:${port}/settings?section=providers&provider=codex`});
    await until(()=>b.evaluate(`Boolean(${expressionSection}?.querySelector('article'))`),'Device Sign-ins hydrated',40000);
  };
  const has=async text=>b.evaluate(`${expressionSection}?.innerText.includes(${JSON.stringify(text)}) ?? false`);
  const click=async text=>{
    assert.equal(await b.evaluate(`(()=>{const button=[...${expressionSection}.querySelectorAll('button')].find(n=>n.textContent.trim()===${JSON.stringify(text)});if(!button||button.disabled)return false;button.click();return true;})()`),true,'Clickable button: '+text);
  };
  const capture=async name=>{
    for(const [size,width,height] of [['desktop',1280,1000],['mobile',390,844]]) {
      await b.call('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:size==='mobile'});
      await b.evaluate(`(()=>{scrollTo({top:0,left:0,behavior:'instant'});document.querySelectorAll('nextjs-portal').forEach(el=>el.style.display='none');})()`);
      await b.evaluate(`new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))`);
      const clip=await b.evaluate(`(()=>{const r=${expressionSection}.getBoundingClientRect();return {x:r.x+scrollX,y:r.y+scrollY,width:r.width,height:r.height,scale:1};})()`);
      assert(clip.width<=width,'No horizontal overflow for '+size);
      await b.screenshot(output+'/'+name+'-'+size+'.png',clip);
    }
  };
  await navigate();assert(await has('Waiting for device approval'));
  await capture('approval');
  await click('Remove from Factory');await capture('removal-confirmation');await click('Confirm removal');
  await until(()=>has('Target-side T3 authorization revocation is unverified'),'removal public state');
  await capture('removed');
  await click('Find T3 Connect devices');await until(()=>has('Connect device'),'removed host can be enrolled again');
  await capture('discovery');
  await click('Connect device');await until(()=>has('Sign in to Codex'),'enrollment and instance selection');
  assert.equal(calls.filter(c=>c.path.endsWith('/login')).length,0,'Enrollment never starts login');
  await click('Sign in to Codex');await until(()=>has('Authorization callback URL'),'login form');
  await capture('login');
  await b.evaluate(`(()=>{const input=${expressionSection}.querySelector('input[type=url]');Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(input,'http://127.0.0.1:50123/auth/callback?code=fixture-callback&state=fixture');input.dispatchEvent(new Event('input',{bubbles:true}));})()`);
  await until(()=>b.evaluate(`!${expressionSection}.querySelector('button[type=submit]').disabled`),'callback entered');
  await click('Submit callback');await until(()=>has('operator@example.test'),'completed login');
  await click('Sign out of Codex');await capture('signout');await click('Cancel');
  await click('Replace sign-in');
  assert(await b.evaluate(`${expressionSection}.querySelector('select').disabled`),'Confirmation pins instance selection');
  await capture('replacement');
  await click('Confirm replacement');await until(()=>has('Cancel sign-in'),'replacement attempt');
  assert.equal(calls.filter(c=>c.path.endsWith('/login')).at(-1).body.replace,true);
  await click('Cancel sign-in');await until(()=>has('Sign-in cancelled'),'cancel current attempt');
  await click('Sign out of Codex');await click('Confirm sign out');await until(()=>has('Sign in to Codex'),'explicit managed signout');
  failRefresh=true;await click('Refresh device');await until(()=>has('Synthetic connection failure'),'action error');
  await new Promise(resolve=>setTimeout(resolve,5500));
  assert(await has('Synthetic connection failure'),'A successful list poll must not erase an action error');
  device={...ready(),status:'offline',instances:[],error:'This device cannot currently be reached.'};
  await navigate();assert(await has('Offline'));await capture('offline');
  assert(await has('Remove from Factory'));
  device={...ready(),status:'unsupported',instances:[{instance_id:'codex-cli',name:'Codex CLI',managed:false,signed_in:true,account:'operator@example.test'}]};
  await navigate();assert(await has('Manual Codex CLI configurations cannot be managed here'));await capture('manual');
  device={...ready(),attempt:{id:'old-attempt',instance_id:'codex-work',phase:'interrupted',authorization_url:null,expires_at:null,error:'Connection was interrupted.'}};
  await navigate();await click('Sign in to Codex');await until(()=>has('Authorization callback URL'),'interrupted flow explicit retry');
  console.log(JSON.stringify({result:'passed',checks:['Modal-independent rendering','approval-state removal','explicit reenrollment','no implicit login','callback flow binding','replacement confirmation binding','cancel','explicit signout','persistent action error','offline/manual removal','interrupted explicit retry','desktop/mobile overflow'],screenshots:18,apiCalls:calls.length}));
} finally {
  if(b) await b.close();
  if(server.exitCode===null) {const ended=once(server,'exit');process.kill(-server.pid,'SIGTERM');await ended;}
  log.end();
  await writeFile(nextEnvPath,originalNextEnv);
  await rm(temporary,{recursive:true,force:true,maxRetries:3});
}
