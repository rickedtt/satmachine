/* Optional receive-audio playback; reads bounded snapshots, never microphone/SDR access. */
(()=>{
'use strict';
const button=document.getElementById('pass-audio-toggle');
const label=document.getElementById('pass-audio-status');
const volume=document.getElementById('pass-audio-volume');
let enabled=false,context=null,gain=null,token='',session='',cursor=0,next=0,generation=0,timer=null,request=null;
const playing=new Set();
const devices=window.navigator?.mediaDevices;
let sink='',output,routeNote;
const routeMessage=text=>{if(routeNote)routeNote.textContent=text;};
async function applyOutput(id){
 const target=context;
 if(target&&target.state!=='closed'){
  if(typeof target.setSinkId!=='function'&&id)throw Error('Use system audio settings');
  if(typeof target.setSinkId==='function'&&target.sinkId!==id)await target.setSinkId(id);
 }
 sink=id;
 try{window.localStorage?.setItem('sstv-output',id);}catch(_){}
 routeMessage('');
}
async function listOutputs(){
 if(!output)return;
 try{
  const available=(await devices.enumerateDevices()).filter(d=>d.kind==='audiooutput');
  const system=available.find(d=>d.deviceId==='default');
  output.replaceChildren(new Option(system?.label||'System default',''));
  for(const item of available){
   if(item.deviceId&&item.deviceId!=='default'&&item.deviceId!=='communications')
    output.add(new Option(item.label||'Output '+output.length,item.deviceId));
  }
  if(sink&&!available.some(d=>d.deviceId===sink)){
   await applyOutput('');
   routeMessage('Output unavailable · using system default');
  }else if(output.length===1&&!devices.selectAudioOutput){
   routeMessage('Choose the output in system sound settings');
  }
  output.value=sink;
 }catch(_){routeMessage('Check system audio output');}
}
function setupOutputs(){
 if(!document.createElement)return;
 output=document.createElement('select');
 output.id='sstv-output';output.setAttribute('aria-label','Receiver audio output');
 output.style.cssText='max-width:225px;background:#091821;color:#b8e7f2;border:1px solid #345367;border-radius:5px;padding:5px';
 output.add(new Option('System default',''));
 routeNote=document.createElement('span');routeNote.className='tiny';routeNote.setAttribute('role','status');
 label.before(output,routeNote);
 const Audio=window.AudioContext||window.webkitAudioContext;
 if(!devices?.enumerateDevices||!Audio?.prototype?.setSinkId){
  output.disabled=true;routeMessage('Use system sound settings');return;
 }
 try{sink=window.localStorage?.getItem('sstv-output')||'';}catch(_){}
 output.onchange=async()=>{
  output.disabled=true;
  try{await applyOutput(output.value);}
  catch(_){output.value=sink;routeMessage('Output switch failed · check device access');}
  finally{output.disabled=false;}
 };
 if(devices.selectAudioOutput){
  const choose=document.createElement('button');choose.textContent='Choose speaker';
  choose.onclick=async()=>{
   try{const chosen=await devices.selectAudioOutput();await applyOutput(chosen.deviceId);await listOutputs();}
   catch(_){routeMessage('Output unchanged');}
  };
  output.after(choose);
 }
 devices.addEventListener?.('devicechange',listOutputs);
 listOutputs();
}
setupOutputs();

function clearQueue(){for(const source of playing){try{source.stop()}catch(_){}}playing.clear();next=0;}
function stop(){
 enabled=false;generation++;clearTimeout(timer);request?.abort();clearQueue();
 context?.close().catch(()=>{});context=null;session='';cursor=0;
 button.textContent='Play in browser';button.setAttribute('aria-pressed','false');label.textContent='Browser off';
}
async function poll(version){
 if(!enabled||version!==generation)return;
 try{
  request=new AbortController();
  const timeout=setTimeout(()=>request?.abort(),4000);
  let response;
  try{response=await fetch('/api/audio?cursor='+cursor+'&session='+encodeURIComponent(session),
   {headers:{'X-Station-Token':token},signal:request.signal,cache:'no-store'});}
  finally{clearTimeout(timeout);}
  if(!enabled||version!==generation)return;
  if(response.status===403){
   const fresh=await fetch('/api/controls',{cache:'no-store'});
   if(!fresh.ok)throw Error('Reload dashboard to reconnect');
   const updated=await fresh.json();
   if(version!==generation)return;
   token=updated.token;clearQueue();session='';cursor=0;
   label.textContent='Reconnecting audio…';return;
  }
  if(!response.ok)throw Error('Audio unavailable ('+response.status+')');
  const data=await response.json();
  if(!enabled||version!==generation)return;
  if(data.state!=='recording'){
   clearQueue();session='';cursor=0;label.textContent='Sound on · waiting for a pass';
  }else{
   if(data.reset||session!==data.session)clearQueue();
   session=data.session;cursor=data.cursor;
   if(context.state!=='running')throw Error('Playback paused by browser; turn sound off and on');
   const bytes=atob(data.pcm||'');
   if(bytes.length){
    const buffer=context.createBuffer(1,bytes.length/2,data.sample_rate),samples=buffer.getChannelData(0);
    for(let i=0;i<samples.length;i++){let v=bytes.charCodeAt(i*2)|(bytes.charCodeAt(i*2+1)<<8);samples[i]=(v>=32768?v-65536:v)/32768;}
    if(data.terrestrial){
     // Normalize quiet USB audio for the speaker only. Keep loud signals bounded.
     let power=0;
     for(const sample of samples)power+=sample*sample;
     const boost=Math.min(100,.12/Math.max(.0001,Math.sqrt(power/samples.length)));
     for(let i=0;i<samples.length;i++)samples[i]=Math.tanh(samples[i]*boost);
    }
    if(next>context.currentTime+2)clearQueue();
    const source=context.createBufferSource();source.buffer=buffer;source.connect(gain);
    playing.add(source);source.onended=()=>playing.delete(source);
    next=Math.max(next,context.currentTime+.08);source.start(next);next+=buffer.duration;
   }
   label.textContent='Listening · '+data.satellite+(data.monitor_only?' · audio only':data.terrestrial?' · recording':' · buffered pass audio');
  }
 }catch(error){
  if(!enabled||version!==generation)return;
  clearQueue();session='';cursor=0;
  label.textContent='Audio interrupted · retrying';
  if(error.message.includes('Playback paused')){stop();label.textContent=error.message;return;}
 }finally{
  if(enabled&&version===generation)timer=setTimeout(()=>poll(version),400);
 }
}
button.textContent='Play in browser';
window.enableHamSound=()=>{if(!enabled)button.click();};
button.addEventListener('click',async()=>{
 if(enabled){stop();return;}
 enabled=true;const version=++generation;
 button.textContent='Mute browser';button.setAttribute('aria-pressed','true');
 label.textContent='Starting pass audio…';
 try{
  const Audio=window.AudioContext||window.webkitAudioContext;
  context=new Audio();gain=context.createGain();gain.gain.value=Number(volume.value);gain.connect(context.destination);
  await context.resume();
  if(!enabled||version!==generation)return;
  if(sink){
   try{await applyOutput(sink);}
   catch(_){sink='';if(output)output.value='';routeMessage('Output unavailable · using system default');}
  }
  const response=await fetch('/api/controls',{cache:'no-store'});
  if(!response.ok)throw Error('Dashboard controls unavailable');
  const controls=await response.json();
  if(!enabled||version!==generation)return;
  token=controls.token;poll(version);
 }catch(error){if(version===generation){stop();label.textContent='Unable to start audio: '+error.message;}}
});
volume.addEventListener('input',()=>{if(gain)gain.gain.value=Number(volume.value);});
window.addEventListener('pagehide',stop);
})();
