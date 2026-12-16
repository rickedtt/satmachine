const fs=require('fs');const assert=require('assert');
(async()=>{
const pages=await (await fetch('http://127.0.0.1:9232/json')).json();const page=pages.find(x=>x.type==='page');const ws=new WebSocket(page.webSocketDebuggerUrl);await new Promise(r=>ws.addEventListener('open',r,{once:true}));
let id=0,pending=new Map(),errors=[];ws.addEventListener('message',e=>{const m=JSON.parse(e.data);if(m.id){const p=pending.get(m.id);pending.delete(m.id);m.error?p.reject(m.error):p.resolve(m.result)}if(m.method==='Runtime.exceptionThrown')errors.push(m.params.exceptionDetails.text)});
const call=(method,params={})=>new Promise((resolve,reject)=>{const key=++id;pending.set(key,{resolve,reject});ws.send(JSON.stringify({id:key,method,params}))});
await call('Runtime.enable');await call('Page.enable');
const evaluate=async expression=>{const r=await call('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error(JSON.stringify(r.exceptionDetails));return r.result.value};
for(let i=0;i<30;i++){if(await evaluate("document.querySelectorAll('#frequency-presets button').length===2"))break;await new Promise(r=>setTimeout(r,300))}
assert.equal(await evaluate("document.querySelectorAll('#satellite-buttons button').length"),2);
assert.equal(await evaluate("document.querySelectorAll('.event-review').length"),2);
await evaluate("document.querySelector('#frequency-presets button').click()");
for(let i=0;i<30;i++){if((await evaluate("document.querySelector('#receiver-setup').textContent")).includes('UMKA-1'))break;await new Promise(r=>setTimeout(r,200))}
assert((await evaluate("document.querySelector('#receiver-setup').textContent")).includes('UMKA-1'));
await evaluate("document.querySelector('#satellite-buttons button').click()");
for(let i=0;i<30;i++){if((await evaluate("document.querySelector('#control-message').textContent")).includes('tracking selected'))break;await new Promise(r=>setTimeout(r,200))}
assert((await evaluate("document.querySelector('#control-message').textContent")).includes('UMKA-1 tracking selected'));
assert.equal(await evaluate("document.querySelector('#satellite').textContent"),'UMKA-1');
const result=await call('Page.captureScreenshot',{format:'png',captureBeyondViewport:true});fs.writeFileSync('tests/SATMACHINE_Features.png',Buffer.from(result.data,'base64'));
assert.deepEqual(errors,[]);console.log('PASS: actual Chromium dashboard rendered presets, quick-select, two pending review blocks; preset click and Track & arm click succeeded; no JavaScript exceptions; screenshot saved');ws.close();
})().catch(e=>{console.error(e);process.exitCode=1});
