(()=>{
let token='',signature='';
const q=id=>document.getElementById(id);
function text(tag,value){const e=document.createElement(tag);e.textContent=value;return e}
async function post(path,body){const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-Station-Token':token},body:JSON.stringify(body)});const d=await r.json();if(!r.ok)throw Error(d.error||r.status);q('control-message').textContent=d.message;await refresh();window.stationMenu?.actionDone(path);return d}
function action(label,fn){const b=text('button',label);b.onclick=async()=>{b.disabled=true;try{await fn()}catch(e){q('control-message').textContent=e.message}finally{b.disabled=false}};return b}
function local(utc){if(!utc)return '';const d=new Date(utc);const parts=new Intl.DateTimeFormat('sv-SE',{timeZone:'America/Chicago',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'}).format(d).replace(' ','T');const mo=Number(new Intl.DateTimeFormat('en-US',{timeZone:'America/Chicago',month:'numeric'}).format(d));return parts+(mo>=3&&mo<=11?offset(d):'-06:00')}
function offset(d){const s=new Intl.DateTimeFormat('en',{timeZone:'America/Chicago',timeZoneName:'shortOffset'}).format(d);return s.includes('GMT-5')?'-05:00':'-06:00'}
let tuning=false;
async function tuneHam(p,mode){
 if(tuning)return;
 tuning=true;

 const notice=q('control-message');
 try{
  const status=async()=>{
   const reply=await fetch('/api/status',{cache:'no-store'});
   if(!reply.ok)throw Error('Unable to check receiver status');
   return reply.json();
  };
  const before=await status();
  const listening=(before.state==='recording'||before.state==='monitoring')&&before.terrestrial;
  if((before.state==='recording'||before.state==='monitoring')&&!listening)throw Error('Satellite recording in progress. Try again after the pass.');
  const saved=await post('/api/preset',{preset_id:p.id,mode});
  if(window.stationPresetSelection?.id!==p.id||saved.frequency_hz!==p.frequency_hz)
   throw Error('Preset changed. Select your frequency again.');
  // Already listening: the receiver retunes itself to the newly selected preset.
  if(!listening)await post('/api/listen',{});
  const target=(p.frequency_hz/1e6).toFixed(3)+' MHz '+p.modulation;
  notice.textContent='Switching to '+target+'…';
  for(let i=0;i<20;i++){
   await new Promise(resolve=>setTimeout(resolve,500));
   const live=await status();
   if(['monitoring','recording'].includes(live.state)&&live.terrestrial&&live.tuned_frequency_hz===p.frequency_hz){
    notice.textContent='Listening on '+target+' · Recording is optional.';
    return;
   }
  }
  throw Error('Could not confirm reception on '+target+'. Check the receiver status.');
 }finally{tuning=false;}
}
async function refresh(){
 const r=await fetch('/api/controls');const d=await r.json();token=d.token;
 if(!q('frequency-presets').children.length){
  const setup=document.createElement('input');
  setup.type='checkbox';setup.id='ham-setup-only';
  const option=text('label',' Load only to adjust decoder settings');
  option.prepend(setup);
  q('frequency-presets').before(text('p','Select a frequency to hear it continuously. Recording is off by default.'),option);
  const modeBox=q('decoder-mode');modeBox.append(new Option('Auto — detect from VIS','Auto'));
  for(const m of d.decoder_modes)modeBox.append(new Option(m.name,m.id));modeBox.append(new Option('DRM / EasyPal digital SSTV','DRM'));
  const key=s=>s.toLowerCase().replace(/[^a-z0-9]/g,'');
  const modeId=value=>{const k=key(value);return d.decoder_modes.find(m=>key(m.name)===k||key(m.id)===k)?.id||value};
  modeBox.onchange=()=>{if(window.stationPresetSelection?.id)post('/api/preset',{preset_id:window.stationPresetSelection.id,mode:modeBox.value}).catch(e=>q('control-message').textContent=e.message)};
  for(const p of d.presets){
   const label=p.name+' '+(p.frequency_hz/1e6).toFixed(p.frequency_hz%1000?4:3)+' · '+p.modulation;
   const b=action(label,()=>p.kind==='terrestrial'&&!setup.checked
    ?tuneHam(p,p.mode):post('/api/preset',{preset_id:p.id}));
   if(p.mode==='KG-STV')b.disabled=true;b.title=p.notes+' · '+p.mode;
   if(p.kind==='satellite')q('satellite-presets').append(b);
   else q(p.notes.includes('ARRL')?'frequency-presets':'regional-presets').append(b);
  }
  for(const sat of d.satellites){const b=action('Track '+sat.name,()=>{
   const selected=window.stationPresetSelection;
   const body={norad_id:sat.norad_id};
   if(selected?.kind==='satellite'&&selected.norad_id===sat.norad_id){body.preset_id=selected.id;body.mode=q('decoder-mode').value}
   return post('/api/track',body);
  });b.dataset.norad=sat.norad_id;b.disabled=!sat.orbit_fresh;b.title=sat.orbit_fresh?(sat.notes||'Continuous tracking and next visible pass'):'Fresh TLE unavailable; preset remains available';q('satellite-buttons').append(b)}
  const untracked=d.presets.find(p=>p.name==='JAMX01');if(untracked){const b=text('button','JAMX01 · orbit unconfirmed');b.disabled=true;b.title=untracked.notes;q('satellite-buttons').append(b)}
  q('decoder-coverage').textContent=d.decoder_modes.length+' analog modes installed: '+d.decoder_modes.map(m=>m.name).join(', ')+'. DRM/EasyPal receive backend is also installed. Legacy AVT188/125BW and KG-STV are not supported. Installed does not mean independently field-tested.';
 }
 window.stationPresetSelection=d.preset_selection;
 const selected=d.preset_selection;
 q('receiver-setup').textContent=selected.id?'Loaded setup: '+selected.name+' · '+(selected.frequency_hz/1e6).toFixed(3)+' MHz · '+selected.modulation+' · '+selected.mode+' · '+selected.notes:'Choose a ham-band or satellite downlink preset.';
 const norm=v=>String(v).toLowerCase().replace(/[^a-z0-9]/g,'');const mode=d.decoder_modes.find(m=>[norm(m.name),norm(m.id)].includes(norm(selected.mode)));
 if(selected.mode)q('decoder-mode').value=mode?.id||selected.mode;
 q('listen-ham').disabled=selected.kind!=='terrestrial'||selected.mode==='KG-STV';
 const freshCount=d.satellites.filter(s=>s.orbit_fresh).length;
 q('orbit-summary').textContent='Automatic Keps / TLE · '+freshCount+'/'+d.satellites.length+' fresh · once a day';
 q('orbit-status').replaceChildren();
 for(const sat of d.satellites){
  const row=text('p',sat.name+' · '+(sat.orbit_fresh?'FRESH':'UNAVAILABLE / STALE')+' · epoch '+(sat.orbit_epoch_utc?new Date(sat.orbit_epoch_utc).toLocaleString('en-US',{timeZone:'America/Chicago',timeZoneName:'short'}):'unknown')+' · downloaded '+(sat.orbit_download_utc?new Date(sat.orbit_download_utc).toLocaleString('en-US',{timeZone:'America/Chicago',timeZoneName:'short'}):'never')+' · last check '+(sat.orbit_check.outcome||'not yet run'));
  q('orbit-status').append(row);
  const b=document.querySelector('[data-norad="'+sat.norad_id+'"]');if(b)b.disabled=!sat.orbit_fresh;
 }
 q('orbit-status').append(text('p','JAMX01: verified orbital identity unavailable; no fabricated Keps or pass times.'));
 q('pending-count').textContent=d.candidates.length;window.stationMenu?.update(d);
 q('discovery-sources').textContent=d.sources.map(s=>s.checked_utc+' · '+s.detail).join('\n');
 const sig=JSON.stringify(d.candidates);if(sig===signature)return;signature=sig;q('pending-events').replaceChildren();
 for(const e of d.candidates){
 const box=document.createElement('div');box.className='event-review';box.append(text('h3',e.satellite+' · '+e.date_text));
 const link=text('a',e.source_title||'Announcement');link.href=e.source_url;link.target='_blank';link.rel='noopener noreferrer';box.append(link);for(const source of (e.sources||[])){if(source.source_url===e.source_url)continue;const a=text('a',' · '+source.source_title);a.href=source.source_url;a.target='_blank';a.rel='noopener noreferrer';box.append(a)}
 box.append(text('p',JSON.parse(e.warnings||'[]').join(' · ')));
 const fields={};for(const [key,label,value] of [['start_utc','Start (Central, include -06:00 or -05:00)',local(e.start_utc)],['end_utc','End (Central, include offset)',local(e.end_utc)],['frequency_hz','Frequency Hz',e.frequency_hz],['mode','Mode',e.mode]]){
 const l=text('label',label+' ');const i=document.createElement('input');i.value=value??'';i.name=key;i.placeholder=key.includes('utc')?'2026-12-15T00:00:00-06:00':'';l.append(i);fields[key]=i;box.append(l);}
 const evidence=document.createElement('details');evidence.append(text('summary','Announcement evidence'),text('p',e.evidence));box.append(evidence);
 box.append(action('Approve this date block',()=>post('/api/review',{id:e.id,action:'approve',...Object.fromEntries(Object.entries(fields).map(([k,v])=>[k,v.value]))})),action('Dismiss',()=>post('/api/review',{id:e.id,action:'dismiss'})));q('pending-events').append(box);
 }
}
const stationSound=q('station-speaker'),speakerLevel=q('station-volume');
let nativeOn=false,changingSpeaker=false;
window.showStationSpeaker=s=>{
 if(changingSpeaker)return;
 nativeOn=!!s.station_speaker;
 stationSound.textContent=nativeOn?'Mute station speakers':'Play on station speakers';
 stationSound.disabled=!nativeOn&&!['monitoring','recording'].includes(s.state);
 stationSound.setAttribute('aria-pressed',String(nativeOn));
 if(document.activeElement!==speakerLevel)speakerLevel.value=s.station_volume??.7;
};
async function speakerChange(body){
 changingSpeaker=true;stationSound.disabled=true;
 try{await post('/api/station-speaker',body);}
 catch(e){q('control-message').textContent=e.message;}
 finally{changingSpeaker=false;stationSound.disabled=false;}
}
stationSound.onclick=()=>speakerChange({enabled:!nativeOn});
speakerLevel.onchange=()=>speakerChange({volume:Number(speakerLevel.value)});
const satelliteSave=q('sat-save');
let savePass=true,changingSave=false;
window.updatePassPreference=s=>{
 if(changingSave||typeof s.next_pass_save_audio!=='boolean')return;
 savePass=s.next_pass_save_audio;
 satelliteSave.disabled=false;
 satelliteSave.setAttribute('aria-pressed',String(savePass));
 satelliteSave.textContent=savePass?'Recording · On':'Recording · Off (images still decode)';
 satelliteSave.title='Turn recording off to save disk space. Images still decode live; the pass audio is just not kept, so it cannot be re-decoded later. Applies from the next pass and stays until you turn it back on.';
};
satelliteSave.onclick=async()=>{
 if(changingSave)return;
 changingSave=true;satelliteSave.disabled=true;
 try{
  await post('/api/satellite-audio',{enabled:!savePass});
  const current=await (await fetch('/api/status',{cache:'no-store'})).json();
  changingSave=false;window.updatePassPreference(current);
 }catch(e){q('control-message').textContent=e.message;}
 finally{changingSave=false;satelliteSave.disabled=false;}
};
const record=q('ham-record');
let hamSession='',recording=false;
window.updateHamRecord=s=>{
 hamSession=s.terrestrial&&['monitoring','recording'].includes(s.state)?s.ham_session:'';
 record.hidden=!hamSession;
 recording=s.state==='recording';
 record.textContent=recording?'Stop recording':'Start recording';
 record.setAttribute('aria-pressed',String(recording));
 if(s.record_error)q('control-message').textContent=s.record_error;
};
record.onclick=async()=>{
 if(!hamSession||record.disabled)return;
 record.disabled=true;
 try{
  const session=hamSession,enabled=!recording;
  await post('/api/ham-record',{session,enabled});
  for(let i=0;i<12;i++){
   await new Promise(resolve=>setTimeout(resolve,250));
   const live=await (await fetch('/api/status',{cache:'no-store'})).json();
   if(live.ham_session!==session)throw Error('Ham reception ended');
   if(live.record_error)throw Error(live.record_error);
   if((live.state==='recording')===enabled){
    window.updateHamRecord(live);
    q('control-message').textContent=enabled?'Recording and decoding ham audio':'Recording saved · listening continues';
    return;
   }
  }
  throw Error('Recording change unconfirmed. Check receiver status.');
 }catch(e){q('control-message').textContent=e.message;}
 finally{record.disabled=false;}
};
q('listen-ham').onclick=async()=>{try{await tuneHam(window.stationPresetSelection,q('decoder-mode').value)}catch(e){q('control-message').textContent=e.message}};
q('stop-listen').onclick=()=>post('/api/stop-listen',{}).catch(e=>q('control-message').textContent=e.message);
q('refresh-orbits').onclick=()=>post('/api/refresh-orbits',{}).catch(e=>q('control-message').textContent=e.message);
q('discover-now').onclick=()=>post('/api/discover',{}).catch(e=>q('control-message').textContent=e.message);
refresh().catch(e=>q('control-message').textContent=e.message);setInterval(()=>refresh().catch(()=>{}),15000);
})();
