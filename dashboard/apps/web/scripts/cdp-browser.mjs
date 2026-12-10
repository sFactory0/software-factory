import {spawn} from 'node:child_process';
import {mkdtemp, rm, writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {once} from 'node:events';

export async function browser(executable = 'chromium') {
  const profile = await mkdtemp(join(tmpdir(), 'factory-device-browser-'));
  const child = spawn(executable, [
    '--no-sandbox', '--headless', '--disable-gpu', '--disable-dev-shm-usage', '--remote-debugging-port=0',
    `--user-data-dir=${profile}`, 'about:blank',
  ], {stdio:['ignore','ignore','pipe']});
  const stop=async()=>{
    if(child.pid && child.exitCode === null && child.signalCode === null) {const ended=once(child,'exit');child.kill('SIGTERM');await ended;}
    await rm(profile,{recursive:true,force:true,maxRetries:3,retryDelay:100});
  };
  try {
    const endpoint = await new Promise((resolve,reject) => {
      const timer = setTimeout(() => reject(new Error('Chrome startup timed out')), 12000);
      child.once('error', error => {clearTimeout(timer);reject(new Error('Could not start Chromium; pass --browser with its executable path.',{cause:error}));});
      child.once('exit', () => {clearTimeout(timer); reject(new Error('Chrome exited'));});
      child.stderr.on('data', data => {
        const match = data.toString().match(/DevTools listening on (ws:\/\/[^\s]+)/);
        if(match) {clearTimeout(timer); resolve(match[1]);}
      });
    });
    const base = new URL(endpoint); base.protocol = 'http:';
    const pages = await fetch(new URL('/json/list', base)).then(r=>r.json());
    const ws = new WebSocket(pages.find(p=>p.type==='page').webSocketDebuggerUrl);
    await new Promise((resolve,reject)=>{ws.onopen=resolve;ws.onerror=reject;});
    let sequence = 0; const pending = new Map(); const handlers=new Map(); const eventErrors=[];
    ws.onmessage = event => {
      const frame=JSON.parse(event.data); const waiter=pending.get(frame.id);
      if(waiter) {pending.delete(frame.id);if(frame.error) waiter.reject(new Error(frame.error.message)); else waiter.resolve(frame.result);}
      else if(frame.method && handlers.has(frame.method)) Promise.resolve(handlers.get(frame.method)(frame.params)).catch(error=>eventErrors.push(error));
    };
    const call=(method,params={})=>new Promise((resolve,reject)=>{
      const id=++sequence;
      const timer=setTimeout(()=>{pending.delete(id);reject(new Error(method+' timed out'));},15000);
      pending.set(id,{resolve:value=>{clearTimeout(timer);resolve(value);},reject:error=>{clearTimeout(timer);reject(error);}});
      ws.send(JSON.stringify({id,method,params}));
    });
    ws.onclose=()=>{for(const waiter of pending.values())waiter.reject(new Error('Browser closed'));pending.clear();};
    const evaluate=async expression=>{
      if(eventErrors.length) throw eventErrors.shift();
      const result=await call('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});
      if(result.exceptionDetails) throw new Error(result.exceptionDetails.text);
      return result.result.value;
    };
    await call('Page.enable');await call('Runtime.enable');
    return {call,evaluate,on:(method,handler)=>handlers.set(method,handler),
      screenshot:async (path,clip)=>{const shot=await call('Page.captureScreenshot',{format:'png',captureBeyondViewport:true,...(clip?{clip}: {})});await writeFile(path,Buffer.from(shot.data,'base64'));},
      close:async()=>{ws.close();await stop();},
    };
  } catch(error) {await stop();throw error;}
}

export async function until(check, description, timeout=20000) {
  const deadline=Date.now()+timeout;
  while(Date.now()<deadline) {if(await check()) return; await new Promise(resolve=>setTimeout(resolve,100));}
  throw new Error(`Timed out: ${description}`);
}
