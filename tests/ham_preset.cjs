const assert=require('node:assert/strict'),fs=require('fs'),vm=require('vm');
const preset=JSON.parse(fs.readFileSync('config/presets.json')).terrestrial.find(p=>p.frequency_hz===14230000);
assert.equal(preset.modulation,'USB');
const nodes={},create=()=>({children:[],setAttribute(){},append(...a){this.children.push(...a)},prepend(){},before(){},replaceChildren(){},dataset:{}});
const get=id=>nodes[id]??=create();
let sound=0;let status={state:'tracking'},selected={},requests=[],confirm=true;
async function fetch(url,options={}){
 const req=JSON.parse(options.body||'{}');
 let data;
 if(url==='/api/status') data=status;
 else if(url==='/api/controls')data={token:'mock',presets:[preset],satellites:[],decoder_modes:[],preset_selection:selected,candidates:[],sources:[]};
 else{
  requests.push(url);
  if(url==='/api/preset'){assert.equal(req.preset_id,preset.id);selected=preset;data=preset;if(status.terrestrial)status.tuned_frequency_hz=preset.frequency_hz;}
  else if(url==='/api/listen'){if(confirm)status={state:'monitoring',ham_session:'test',terrestrial:true,tuned_frequency_hz:14230000};data={message:'queued'};}
  else if(url==='/api/ham-record'){assert.equal(req.session,'test');status.state=req.enabled?'recording':'monitoring';data={message:'ok'};}else if(url==='/api/station-speaker')data={message:'ok'};else throw Error(url);
 }
 return {ok:true,json:async()=>data};
}
(async()=>{
 const document={getElementById:get,createElement:()=>{const el=create();Object.defineProperty(el,'id',{set(id){nodes[id]=el}});return el},querySelector:()=>null};
 const windowMock={enableHamSound(){sound++}};
 vm.runInNewContext(fs.readFileSync('static/controls.js','utf8'),{document,fetch,window:windowMock,setInterval(){},setTimeout:fn=>fn(),Option:function(){}});
 await new Promise(r=>setImmediate(r));
 const click=get('frequency-presets').children[0].onclick;
 const started=click();assert.equal(sound,0);await started;assert.deepEqual(requests,['/api/preset','/api/listen']);assert.match(get('control-message').textContent,/Listening on 14.230 MHz USB/);
 assert.equal(status.state,'monitoring');
 await get('ham-record').onclick();assert.equal(status.state,'monitoring');
 windowMock.updateHamRecord(status);
 await get('ham-record').onclick();assert.equal(status.state,'recording');
 await get('ham-record').onclick();assert.equal(status.state,'monitoring');
 // Already listening on another band: retune via preset only, no second /api/listen.
 requests=[];status={state:'monitoring',ham_session:'old',terrestrial:true,tuned_frequency_hz:7171000};
 await click();assert.deepEqual(requests,['/api/preset']);assert.match(get('control-message').textContent,/Listening on 14.230 MHz USB/);
 requests=[];status={state:'recording'};await click();assert.deepEqual(requests,[]);
 status={state:'tracking'};confirm=false;await click();assert.match(get('control-message').textContent,/Could not confirm/);
 requests=[];get('ham-setup-only').checked=true;await click();assert.deepEqual(requests,['/api/preset']);
 windowMock.showStationSpeaker({station_speaker:true,station_volume:.25,state:'monitoring'});
 assert.equal(get('station-speaker').textContent,'Mute station speakers');
 await get('station-speaker').onclick();assert.equal(requests.at(-1),'/api/station-speaker');
 console.log('PASS: 14.230 USB, retune while listening, protected pass, unconfirmed switch, load only');
})().catch(e=>{console.error(e);process.exitCode=1});
