(()=>{
'use strict';
const dialog=document.getElementById('station-menu-dialog');
const titles={satellites:'Satellites',frequencies:'Ham-band presets',decoder:'Decoder settings',events:'Event discovery & approval',orbits:'Kepler / TLE data'};
let opener=null;
function open(section,button){
 if(!titles[section])return;
 if(!dialog.open)opener=button;
 document.getElementById('menu-title').textContent=titles[section];
 document.querySelectorAll('[data-menu-panel]').forEach(p=>p.hidden=p.dataset.menuPanel!==section);
 dialog.querySelectorAll('[data-menu]').forEach(b=>b.setAttribute('aria-current',b.dataset.menu===section?'page':'false'));
 if(!dialog.open)dialog.showModal();
 document.getElementById('close-station-menu').focus();
}
function close(){if(dialog.open)dialog.close();}
document.querySelectorAll('[data-menu]').forEach(b=>b.addEventListener('click',()=>open(b.dataset.menu,b)));
document.getElementById('close-station-menu').addEventListener('click',close);
dialog.addEventListener('click',e=>{if(e.target===dialog){const r=dialog.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)close();}});
dialog.addEventListener('close',()=>{if(opener?.isConnected)opener.focus()});
const notice=document.getElementById('control-message');
new MutationObserver(()=>{notice.hidden=!notice.textContent.trim();const feedback=document.getElementById("menu-feedback");feedback.textContent=notice.textContent;feedback.hidden=notice.hidden;}).observe(notice,{childList:true,subtree:true,characterData:true});
window.stationMenu={
 update(data){
 document.getElementById('menu-event-count').textContent=data.candidates.length;
 document.getElementById('menu-orbit-count').textContent=data.satellites.filter(s=>s.orbit_fresh).length+'/'+data.satellites.length;
 },
 actionDone(path){if(path==='/api/track'||path==='/api/listen'||path==='/api/stop-listen')close();}
};
})();