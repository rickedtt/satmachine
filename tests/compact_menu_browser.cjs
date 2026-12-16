const fs=require('fs'),assert=require('assert');
(async()=>{
 const pages=await(await fetch('http://127.0.0.1:9234/json')).json();const ws=new WebSocket(pages.find(p=>p.type==='page').webSocketDebuggerUrl);await new Promise(r=>ws.addEventListener('open',r,{once:true}));
 let id=0,pending=new Map(),errors=[];ws.addEventListener('message',e=>{const m=JSON.parse(e.data);if(m.id){const p=pending.get(m.id);pending.delete(m.id);m.error?p.reject(m.error):p.resolve(m.result)}if(m.method==='Runtime.exceptionThrown')errors.push(m.params.exceptionDetails.text)});
 const call=(method,params={})=>new Promise((resolve,reject)=>{const n=++id;pending.set(n,{resolve,reject});ws.send(JSON.stringify({id:n,method,params}))});
 const ev=async expression=>{const r=await call('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error(JSON.stringify(r.exceptionDetails));return r.result.value};
 const until=async expression=>{for(let i=0;i<50;i++){if(await ev(expression))return;await new Promise(r=>setTimeout(r,200))}throw Error('Timed out '+expression)};
 await call('Runtime.enable');await call('Page.enable');
 await until("document.querySelector('#menu-event-count').textContent==='2'");
 const before=await ev("fetch('/api/status').then(r=>r.json()).then(d=>({tracker:d.tracker_pid,rtl:d.rtl_tcp_pid,target:d.norad_id}))");
 assert.equal(await ev("document.querySelector('#station-menu-dialog').open"),false);
 assert((await ev("document.querySelector('#spectrum').getBoundingClientRect().top"))<550);
 for(const section of ['satellites','frequencies','decoder','events','orbits']){
  await ev("document.querySelector('.station-menu [data-menu="+section+"]').click()");
  assert.equal(await ev("document.querySelector('#station-menu-dialog').open"),true);
  assert.equal(await ev("document.querySelector('[data-menu-panel="+section+"]').hidden"),false);
  assert.equal(await ev("[...document.querySelectorAll('[data-menu-panel]')].filter(p=>!p.hidden).length"),1);
 }
 assert.equal(await ev("document.querySelectorAll('#satellite-presets button').length"),16);
 assert.equal(await ev("document.querySelectorAll('#regional-presets button').length+document.querySelectorAll('#frequency-presets button').length"),32);
 assert.equal(await ev("document.querySelector('#decoder-mode').options.length"),55);
 assert.equal(await ev("document.querySelectorAll('.event-review').length"),2);
 await call('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
 await call('Input.dispatchKeyEvent',{type:'keyUp',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
 assert.equal(await ev("document.querySelector('#station-menu-dialog').open"),false);
 await ev("document.querySelector('.station-menu [data-menu=frequencies]').click();[...document.querySelectorAll('#frequency-presets button')].find(b=>b.textContent.includes('14.230')).click()");
 await until("document.querySelector('#receiver-setup').textContent.includes('14.230 MHz')");
 await ev("document.querySelector('.sheet-tabs [data-menu=satellites]').click();[...document.querySelectorAll('#satellite-presets button')].find(b=>b.textContent.includes('UMKA-1')).click()");
 await until("document.querySelector('#receiver-setup').textContent.includes('UMKA-1')");
 await ev("[...document.querySelectorAll('#satellite-buttons button')].find(b=>b.textContent==='Track UMKA-1').click()");
 await until("!document.querySelector('#station-menu-dialog').open");
 assert((await ev("document.querySelector('#control-message').textContent")).includes('UMKA-1 tracking selected'));
 // Dismiss the transient action notice for a clean idle-state screenshot.
 await ev("document.querySelector('#control-message').textContent=''");
 await new Promise(r=>setTimeout(r,300));
 const after=await ev("fetch('/api/status').then(r=>r.json()).then(d=>({tracker:d.tracker_pid,rtl:d.rtl_tcp_pid,target:d.norad_id}))");
 assert.equal(after.target,57172);if(before.tracker)assert.equal(before.tracker,after.tracker);if(before.rtl)assert.equal(before.rtl,after.rtl);
 await call('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
 assert(await ev("document.documentElement.scrollWidth<=window.innerWidth+1"));
 await ev("document.querySelector('.station-menu [data-menu=decoder]').click()");
 assert(await ev("document.querySelector('#station-menu-dialog').getBoundingClientRect().right<=window.innerWidth"));
 await ev("document.querySelector('#close-station-menu').click()");
 await call('Emulation.clearDeviceMetricsOverride');
 await new Promise(r=>setTimeout(r,500));
 const shot=await call('Page.captureScreenshot',{format:'png',captureBeyondViewport:true});fs.writeFileSync('tests/SATMACHINE_Compact_Dashboard.png',Buffer.from(shot.data,'base64'));
 assert.deepEqual(errors,[]);console.log('PASS: five top menus, all controls retained, only selected panel visible, Escape/Close work, preset selection works, Track action closes menu, compact main spectrum placement, mobile width, no JS exceptions, continuous UMKA target/process preserved');
 await call('Browser.close');
})().catch(e=>{console.error(e);process.exitCode=1});
