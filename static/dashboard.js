/* SATMACHINE: bounded-rate local dashboard rendering. No receiver controls here. */
'use strict';
const $=id=>document.getElementById(id);
let statusData={},spectrumTarget=[],spectrumShown=[],spectrumTimer=null,imageKey=null;
const spectrumCanvas=$('spectrum'),spectrumContext=spectrumCanvas.getContext('2d');
const reduceMotion=window.matchMedia('(prefers-reduced-motion: reduce)').matches;
function sizeCanvas(canvas){
 const rect=canvas.getBoundingClientRect(),ratio=Math.min(window.devicePixelRatio||1,1.25);
 const width=Math.max(1,Math.round(rect.width)),height=Math.max(1,Math.round(rect.height));
 if(canvas.width!==Math.round(width*ratio)||canvas.height!==Math.round(height*ratio)){canvas.width=Math.round(width*ratio);canvas.height=Math.round(height*ratio);}
 canvas.getContext('2d').setTransform(ratio,0,0,ratio,0,0);
 return [width,height];
}
function spectrumFrame(){
 spectrumTimer=null;
 if(document.hidden)return;
 const [w,h]=sizeCanvas(spectrumCanvas),ctx=spectrumContext,pad={l:43,r:12,t:16,b:30},pw=w-pad.l-pad.r,ph=h-pad.t-pad.b;
 ctx.clearRect(0,0,w,h);ctx.fillStyle='#040c13';ctx.fillRect(0,0,w,h);
 ctx.font='10px ui-monospace,monospace';ctx.lineWidth=1;
 for(let i=0;i<=4;i++){let y=pad.t+i*ph/4;ctx.strokeStyle='#142b3b';ctx.beginPath();ctx.moveTo(pad.l,y);ctx.lineTo(w-pad.r,y);ctx.stroke();ctx.fillStyle='#688898';ctx.fillText(String(-20-i*22.5),5,y+3);}
 const center=statusData.tuned_frequency_hz||statusData.planned_frequency_hz,span=statusData.spectrum_span_hz||240000;
 for(let i=0;i<=4;i++){let px=pad.l+i*pw/4;ctx.strokeStyle=i===2?'#2c5760':'#102331';ctx.beginPath();ctx.moveTo(px,pad.t);ctx.lineTo(px,h-pad.b);ctx.stroke();if(center){ctx.fillStyle='#6e909f';ctx.textAlign=i===0?'left':i===4?'right':'center';ctx.fillText((statusData.spectrum_audio?(i/4*span/1000).toFixed(1):((center+(i/4-.5)*span)/1e6).toFixed(3)),px,h-10);}}
 ctx.textAlign='left';
 if(!spectrumTarget.length){ctx.fillStyle='#6e929f';ctx.font='12px system-ui';ctx.fillText('Waiting for live spectrum',pad.l+15,h/2);return;}
 if(spectrumShown.length!==spectrumTarget.length)spectrumShown=spectrumTarget.slice();
 let moving=false;
 for(let i=0;i<spectrumTarget.length;i++){let delta=spectrumTarget[i]-spectrumShown[i];spectrumShown[i]+=reduceMotion?delta:delta*.24;if(Math.abs(delta)>.15)moving=true;}
 const yFor=v=>pad.t+(Math.max(-110,Math.min(-20,v))+20)/-90*ph;
 ctx.beginPath();spectrumShown.forEach((v,i)=>{const px=pad.l+i*pw/(spectrumShown.length-1),py=yFor(v);i?ctx.lineTo(px,py):ctx.moveTo(px,py);});
 ctx.strokeStyle='#61d8e7';ctx.lineWidth=1.5;ctx.stroke();
 ctx.lineTo(w-pad.r,h-pad.b);ctx.lineTo(pad.l,h-pad.b);ctx.closePath();const fill=ctx.createLinearGradient(0,pad.t,0,h-pad.b);fill.addColorStop(0,'rgba(71,190,210,.15)');fill.addColorStop(1,'rgba(71,190,210,.01)');ctx.fillStyle=fill;ctx.fill();
 if(moving&&!reduceMotion)spectrumTimer=setTimeout(spectrumFrame,100);
}
function queueSpectrum(data){
 const raw=data.spectrum_dbfs||[],next=[];
 // Max-pool narrow peaks rather than decimating away a carrier.
 for(let i=0;i<raw.length;i+=2)next.push(Math.max(...raw.slice(i,i+2)));
 spectrumTarget=next;
 if(!spectrumTimer)spectrumFrame();
}
async function getJSON(path){const r=await fetch(path,{cache:'no-store',signal:AbortSignal.timeout(5000)});if(!r.ok)throw Error(path+' HTTP '+r.status);return r.json();}
async function updateStatus(){
 const s=await getJSON('/api/status');statusData=s;window.showStationSpeaker?.(s);window.updateHamRecord?.(s);window.updatePassPreference?.(s);
 const state=s.state||'idle';$('state').textContent=(state==='recording'&&s.save_pass_audio===false?'DECODING':state.toUpperCase());$('state').className='value '+(['tracking','recording','monitoring'].includes(state)?'live':'');
 $('gain-mode').textContent='Gain · '+(s.gain_control_mode||'—');$('satellite').textContent=s.satellite||'—';$('norad').textContent='NORAD '+(s.norad_id||'—');
 const frequency=s.tuned_frequency_hz||s.planned_frequency_hz;
 $('frequency-label').textContent=s.tuned_frequency_hz?'Tuned frequency':'Next downlink';$('frequency').textContent=frequency?(frequency/1e6).toFixed(6)+' MHz':'—';
 $('nominal-frequency').textContent=s.nominal_frequency_hz?'Nominal '+(s.nominal_frequency_hz/1e6).toFixed(3)+' MHz':'Nominal downlink —';
 $('doppler').textContent=s.doppler_hz!=null?(s.doppler_hz>=0?'+':'')+Math.round(s.doppler_hz).toLocaleString()+' Hz':'—';
 $('signal').textContent=s.signal_rms_dbfs!=null?s.signal_rms_dbfs.toFixed(1)+' dBFS':'—';
 $('elevation').textContent=s.elevation_degrees!=null?s.elevation_degrees.toFixed(1)+'°':'—';
 $('horizon-status').textContent=s.elevation_degrees!=null?(s.elevation_degrees<0?'Below station horizon':'Above station horizon'):'—';
 $('horizon-status').className='meta '+(s.elevation_degrees!=null&&s.elevation_degrees>=0?'station-active':'');
 $('next-pass').textContent=s.next_pass_local?'Next pass · '+s.next_pass_local:'No pass currently scheduled';
 const age=s.updated_utc?Math.max(0,Math.round((Date.now()-Date.parse(s.updated_utc))/1000)):null;
 $('updated').textContent=(age!=null?'Receiver update '+age+'s ago':'Waiting for receiver')+' · Email '+(s.email_status||'—');
 $('tracking-mode').textContent=state==='monitoring'?'HAM AUDIO ONLY / AUTO RETURN':s.terrestrial?'HAM-BAND RX / AUTO RETURN':state==='recording'?(s.save_pass_audio===false?'DECODING / WAV OFF':'RECORDING / RX ONLY'):'CONTINUOUS / RX ONLY';
 $('spectrum-title').textContent=s.spectrum_audio?'Terrestrial audio spectrum':s.spectrum_kind&&s.spectrum_kind.includes('HF audio')?'HF audio spectrum':'Live RF spectrum';
 $('spectrum-span').textContent=((s.spectrum_span_hz||240000)/1000).toFixed(0)+(s.spectrum_audio?' kHz audio · kHz':' kHz span · MHz');
 queueSpectrum(s);
}
async function updateDecode(){
 const d=await getJSON('/api/decode');
 $('decode-status').textContent=(d.test?'LOCAL HT TEST — ':'')+(d.mode?d.mode+' · ':'')+(d.status||'Waiting for reception')+(d.progress_percent!=null?' · '+d.progress_percent+'% audio received':'')+(d.best_effort?' · best effort':'');
 $('decode-badge').textContent=d.mode?d.mode.toUpperCase():'WAITING FOR HEADER';
 const img=$('live-preview');
 if(d.url){if(img.dataset.url!==d.url){img.src=d.url;img.dataset.url=d.url;}img.style.display='block';$('preview-placeholder').style.display='none';}
 else{img.style.display='none';$('preview-placeholder').style.display='block';}
}
async function updateImages(){
 const images=await getJSON('/api/images'),key=images.map(i=>i.name+'|'+i.url).join('\n');
 if(key===imageKey)return;imageKey=key;const container=$('images');container.replaceChildren();
 if(!images.length){const empty=document.createElement('div');empty.className='empty';empty.textContent='No decoded images yet. Saved receptions will appear here.';container.append(empty);return;}
 for(const item of images){const link=document.createElement('a');link.className='received-item';link.href=item.url;link.target='_blank';link.rel='noopener';const img=document.createElement('img');img.src=item.url;img.loading='lazy';img.decoding='async';img.alt=item.name;const label=document.createElement('span');label.textContent=item.name;link.append(img,label);container.append(link);}
}

const globeCanvas=$('globe'),globeContext=globeCanvas.getContext('2d');
let globeData=null,land=null,graticule=null,follow=true,rotation=[85.95,-36.25,0],drag=null,lastDrag=0;
const worldPromise=getJSON('/assets/globe/land-110m.json').then(topology=>{land=topojson.feature(topology,topology.objects.land);graticule=d3.geoGraticule10();});
const coord=(v,positive,negative)=>Math.abs(v).toFixed(2)+'°'+(v>=0?positive:negative);
function paintGlobe(){
 if(document.hidden||!globeData||!land)return;
 const [w,h]=sizeCanvas(globeCanvas),ctx=globeContext,r=Math.min(w*.43,h*.45),cx=w/2,cy=h/2;
 if(follow)rotation=[-globeData.longitude_deg,-globeData.latitude_deg,0];
 const projection=d3.geoOrthographic().rotate(rotation).translate([cx,cy]).scale(r).clipAngle(90).precision(.65),path=d3.geoPath(projection,ctx);
 ctx.clearRect(0,0,w,h);ctx.fillStyle='#040c13';ctx.fillRect(0,0,w,h);
 const sphere={type:'Sphere'};ctx.beginPath();path(sphere);const ocean=ctx.createRadialGradient(cx-r*.3,cy-r*.4,r*.15,cx,cy,r*1.1);ocean.addColorStop(0,'#102b3b');ocean.addColorStop(1,'#06101a');ctx.fillStyle=ocean;ctx.fill();
 ctx.beginPath();path(graticule);ctx.strokeStyle='#1c3b4c';ctx.lineWidth=.6;ctx.stroke();
 ctx.beginPath();path(land);ctx.fillStyle='#22424b';ctx.fill();ctx.strokeStyle='#3c626b';ctx.lineWidth=.55;ctx.stroke();
 const sat=[globeData.longitude_deg,globeData.latitude_deg],station=[globeData.station.longitude_deg,globeData.station.latitude_deg];
 const footprint=d3.geoCircle().center(sat).radius(globeData.footprint_angular_radius_deg).precision(2)();
 ctx.beginPath();path(footprint);ctx.fillStyle='rgba(247,188,105,.09)';ctx.fill();ctx.strokeStyle='#f7bc69';ctx.lineWidth=1.5;ctx.stroke();
 // D3 clips the ground track at the globe limb and handles longitude wrapping.
 const track=globeData.ground_track;
 if(track){
  ctx.save();ctx.lineJoin='round';ctx.lineCap='round';
  if(track.past&&track.past.length>1){ctx.beginPath();path({type:'LineString',coordinates:track.past});ctx.strokeStyle='rgba(138,177,193,.6)';ctx.lineWidth=1.2;ctx.stroke();}
  if(track.future&&track.future.length>1){ctx.beginPath();path({type:'LineString',coordinates:track.future});ctx.strokeStyle='#7ce5e9';ctx.lineWidth=1.6;ctx.setLineDash([5,4]);ctx.stroke();ctx.setLineDash([]);}
  ctx.restore();
 }
 ctx.beginPath();path(sphere);ctx.strokeStyle='#386575';ctx.lineWidth=1.2;ctx.stroke();
 const center=projection.invert([cx,cy]),visible=point=>d3.geoDistance(point,center)<Math.PI/2-.002;
 // Arrowheads follow increasing time, with a projected local tangent.
 if(track&&track.future){
  for(const seconds of [120,480,900]){
   const i=Math.round(seconds/track.step_seconds),points=track.future;
   if(i<1||i>=points.length-1||!visible(points[i-1])||!visible(points[i])||!visible(points[i+1]))continue;
   const a=projection(points[i-1]),b=projection(points[i]),c=projection(points[i+1]),angle=Math.atan2(c[1]-a[1],c[0]-a[0]);
   ctx.save();ctx.translate(b[0],b[1]);ctx.rotate(angle);ctx.beginPath();ctx.moveTo(6,0);ctx.lineTo(-4,-4);ctx.lineTo(-2,0);ctx.lineTo(-4,4);ctx.closePath();ctx.fillStyle='#a3f4ed';ctx.strokeStyle='#06202b';ctx.lineWidth=1;ctx.fill();ctx.stroke();ctx.restore();
  }
 }
 function marker(point,color,label,satellite){
  if(!visible(point))return;const [px,py]=projection(point);ctx.save();ctx.translate(px,py);ctx.strokeStyle=color;ctx.fillStyle='#07131d';ctx.lineWidth=1.4;
  if(satellite){ctx.strokeRect(-4,-4,8,8);ctx.fillRect(-3,-3,6,6);ctx.strokeRect(-12,-3,6,6);ctx.strokeRect(6,-3,6,6);ctx.beginPath();ctx.moveTo(-6,0);ctx.lineTo(6,0);ctx.stroke();}
  else{ctx.beginPath();ctx.arc(0,0,4,0,Math.PI*2);ctx.fillStyle=color;ctx.fill();ctx.beginPath();ctx.arc(0,0,8,0,Math.PI*2);ctx.stroke();}
  ctx.font='10px system-ui';ctx.strokeStyle='#04101a';ctx.lineWidth=3;ctx.strokeText(label,12,-10);ctx.fillStyle=color;ctx.fillText(label,12,-10);ctx.restore();
 }
 marker(station,'#f58cb3',globeData.station?.call||'Station',false);marker(sat,'#78e6ef',globeData.satellite,true);
 $('follow-satellite').setAttribute('aria-pressed',String(follow));
 const far=!visible(sat)?' · Satellite on far side; choose Follow':'';
 $('globe-title').textContent=globeData.satellite+' · current position';
 $('globe-info').textContent=coord(globeData.latitude_deg,'N','S')+'  '+coord(globeData.longitude_deg,'E','W')+'  · '+Math.round(globeData.altitude_km)+' km altitude\n'+Math.round(globeData.footprint_radius_km).toLocaleString()+' km footprint radius · '+(globeData.above_station_horizon?'Above your horizon':'Below your horizon')+far+(!globeData.tle_fresh?' · ORBIT DATA STALE':'');
 $('footprint-label').textContent=globeData.footprint_minimum_elevation_deg+'° geometric footprint';
}
async function updateGlobe(){if(document.hidden)return;await worldPromise;globeData=await getJSON('/api/globe');paintGlobe();}
$('follow-satellite').addEventListener('click',()=>{follow=true;paintGlobe();});
$('home-view').addEventListener('click',()=>{if(globeData){follow=false;rotation=[-globeData.station.longitude_deg,-globeData.station.latitude_deg,0];paintGlobe();}});
globeCanvas.addEventListener('pointerdown',event=>{follow=false;drag={x:event.clientX,y:event.clientY,rotation:rotation.slice()};globeCanvas.setPointerCapture(event.pointerId);});
globeCanvas.addEventListener('pointermove',event=>{if(!drag||performance.now()-lastDrag<40)return;lastDrag=performance.now();rotation=[drag.rotation[0]+(event.clientX-drag.x)*.35,Math.max(-89,Math.min(89,drag.rotation[1]-(event.clientY-drag.y)*.35)),0];paintGlobe();});
for(const name of ['pointerup','pointercancel'])globeCanvas.addEventListener(name,()=>{drag=null;});
let resizeTimer=null;new ResizeObserver(()=>{clearTimeout(resizeTimer);resizeTimer=setTimeout(()=>{spectrumFrame();paintGlobe();},100);}).observe(document.querySelector('.visual-grid'));

function poll(fn,interval,onError){
 let busy=false,timer=null;
 async function tick(){clearTimeout(timer);if(busy)return;busy=true;try{await fn();}catch(e){console.warn(e);if(onError)onError(e);}finally{busy=false;timer=setTimeout(tick,document.hidden?Math.max(interval,10000):interval);}}
 return {tick};
}
const polls=[
 poll(updateStatus,1000,()=>{$('updated').textContent='Receiver status temporarily unavailable';$('state').textContent='CHECK LINK';}),
 poll(updateDecode,2000,()=>{$('decode-status').textContent='Decoder status temporarily unavailable';}),
 poll(updateImages,10000),
 poll(updateGlobe,5000,()=>{$('globe-info').textContent='Orbital display temporarily unavailable; reception is independent.';})
];
for(const p of polls)p.tick();
function updateClock(){$('station-clock').textContent=new Intl.DateTimeFormat('en-US',{timeZone:'America/Chicago',month:'short',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',timeZoneName:'short'}).format(new Date());}
updateClock();setInterval(()=>{if(!document.hidden)updateClock();},1000);
document.addEventListener('visibilitychange',()=>{if(document.hidden){clearTimeout(spectrumTimer);spectrumTimer=null;}else{for(const p of polls)p.tick();updateClock();}});
