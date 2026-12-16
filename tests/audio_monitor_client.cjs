/* Offline UI test: AudioContext, fetch and timers are all fakes. No sound/network. */
const fs=require('fs'),vm=require('vm'),assert=require('assert');
(async()=>{
 const events={},timers=new Map(),sources=[],contexts=[],calls=[];let seq=0;
 const element=()=>({style:{},options:[],before(){},after(){},add(o){this.options.push(o)},replaceChildren(o){this.options=[o]},get length(){return this.options.length},value:'0.5',textContent:'',attrs:{},listeners:{},setAttribute(k,v){this.attrs[k]=v;},addEventListener(k,fn){this.listeners[k]=fn;}});
 const elements={'pass-audio-toggle':element(),'pass-audio-status':element(),'pass-audio-volume':element()};
 const button=elements['pass-audio-toggle'],label=elements['pass-audio-status'];
 let response={state:'recording',session:'pass1',cursor:2,sample_rate:48000,reset:true,pcm:Buffer.from([0,128,255,127]).toString('base64'),satellite:'SYNTHETIC'};
 class Audio {
  constructor(){this.state='running';this.currentTime=0;this.destination={};contexts.push(this);}
  async setSinkId(id){if(id==='blocked')throw Error('Denied');this.sinkId=id;}
  resume(){return Promise.resolve();}
  close(){this.closed=true;return Promise.resolve();}
  createGain(){this.gain={gain:{value:0},connect(){}};return this.gain;}
  createBuffer(channels,n,rate){this.samples=new Float32Array(n);return {getChannelData:()=>this.samples,duration:n/rate};}
  createBufferSource(){const s={connect(){},start(t){this.started=t;},stop(){this.stopped=true;}};sources.push(s);return s;}
 }
 const sandbox={document:{getElementById:id=>elements[id]},window:{AudioContext:Audio,addEventListener:(k,v)=>events[k]=v},AbortController,
  atob:x=>Buffer.from(x,'base64').toString('binary'),console,
  setTimeout:(fn,ms)=>{const id=++seq;timers.set(id,{fn,ms});return id;},clearTimeout:id=>timers.delete(id),
  fetch:async(url,options)=>{calls.push({url,options});if(expired&&url.startsWith('/api/audio')){expired=false;return {status:403,ok:false};}return {ok:true,json:async()=>url==='/api/controls'?{token:'test-token'}:response};}};
 let available=[{kind:'audiooutput',deviceId:'default',label:'System default'},{kind:'audiooutput',deviceId:'hdmi',label:'Monitor'}];
 let select,expired=false;
 sandbox.document.createElement=tag=>{const e=element();if(tag==='select')select=e;return e;};
 sandbox.Option=function(label,value){this.label=label;this.value=value;};
 sandbox.window.navigator={mediaDevices:{enumerateDevices:async()=>available,addEventListener:(k,v)=>events[k]=v}};
 button.click=()=>button.listeners.click();
 vm.runInNewContext(fs.readFileSync(require('path').join(__dirname,'../static/audio.js'),'utf8'),sandbox);
 assert.equal(calls.length,0,'off by default');
 await button.listeners.click();await new Promise(r=>setImmediate(r));
 assert.equal(button.attrs['aria-pressed'],'true');assert(label.textContent.includes('SYNTHETIC'));
 assert.equal(sources.length,1);assert.equal(contexts[0].samples[0],-1);assert(contexts[0].samples[1]>.999);
 assert.equal(calls[1].options.headers['X-Station-Token'],'test-token');
 elements['pass-audio-volume'].value='0.25';elements['pass-audio-volume'].listeners.input();assert.equal(contexts[0].gain.gain.value,.25);
 assert.equal(select.length,2);
 select.value='hdmi';await select.onchange();assert.equal(contexts[0].sinkId,'hdmi');
 select.value='blocked';await select.onchange();assert.equal(select.value,'hdmi');
 available=available.slice(0,1);await events.devicechange();assert.equal(contexts[0].sinkId,'');
 expired=true;
 const pending=[...timers].find(([id,t])=>t.ms===400);timers.delete(pending[0]);await pending[1].fn();
 assert.equal(calls.at(-1).url,'/api/controls');
 response={state:'waiting'};
 const timer=[...timers].find(([id,t])=>t.ms===400);timers.delete(timer[0]);await timer[1].fn();await new Promise(r=>setImmediate(r));
 assert(label.textContent.includes('waiting for a pass'));assert(sources[0].stopped);
 await button.listeners.click();assert.equal(button.attrs['aria-pressed'],'false');assert(contexts[0].closed);assert.equal(timers.size,0);
 response={state:'recording',session:'ham',terrestrial:true,monitor_only:true,cursor:2,sample_rate:24000,pcm:Buffer.from([48,0,208,255]).toString('base64'),satellite:'HAM'};
 sandbox.window.enableHamSound();await new Promise(r=>setImmediate(r));
 assert(contexts[1].samples[0]>.05);assert(label.textContent.includes('audio only'));events.pagehide();assert(contexts[1].closed);
 console.log('Fake browser audio controls: default off, PCM playback, gain, pass end, stop, page exit passed');
})().catch(error=>{console.error(error);process.exit(1);});
