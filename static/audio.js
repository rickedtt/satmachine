/* Optional receive-audio playback; reads bounded snapshots, never microphone/SDR access. */
(()=>{
'use strict';
const button=document.getElementById('pass-audio-toggle');
const label=document.getElementById('pass-audio-status');
const volume=document.getElementById('pass-audio-volume');
let enabled=false,context=null,gain=null,token='',session='',cursor=0,next=0,generation=0,timer=null,request=null;
const playing=new Set();
function clearQueue(){for(const source of playing){try{source.stop()}catch(_){}}playing.clear();next=0;}
function stop(){
 enabled=false;generation++;clearTimeout(timer);request?.abort();clearQueue();
 context?.close().catch(()=>{});context=null;session='';cursor=0;
 button.textContent='Listen to pass';button.setAttribute('aria-pressed','false');label.textContent='Sound off';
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
window.enableHamSound=()=>{if(!enabled)button.click();};
button.addEventListener('click',async()=>{
 if(enabled){stop();return;}
 enabled=true;const version=++generation;
 button.textContent='Stop listening';button.setAttribute('aria-pressed','true');
 label.textContent='Starting pass audio…';
 try{
  const Audio=window.AudioContext||window.webkitAudioContext;
  context=new Audio();gain=context.createGain();gain.gain.value=Number(volume.value);gain.connect(context.destination);
  await context.resume();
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
