'use strict';
const $ = id => document.getElementById(id);
const token = document.querySelector('meta[name="control-token"]').content;
let pending = false, lastSpectrum = null, plotted = null, lastError = '', savedChannels=[], signalTypes=[], wantsAudio=false, streamSettings=null;
let waterfallSequence=0, waterfallPaused=false, waterfallBusy=false, waterfallBounds=null, tunedFrequency=null, waterfallCenter=null;
let adminSignedIn=false;
let draftDirty=false, loadedSettingsSignature=null;
function sameSettings(a,b){return !!a&&!!b&&Object.keys(a).every(key=>a[key]===b[key])&&Object.keys(a).length===Object.keys(b).length;}
$('tune-form').addEventListener('input',()=>{draftDirty=true;});
$('tune-form').addEventListener('change',()=>{draftDirty=true;});
async function api(path, data) {
  const response = await fetch(path, data === undefined ? {} : {method:'POST',headers:{'Content-Type':'application/json','X-Control-Token':token},body:JSON.stringify(data)});
  let body; try {body = await response.json();} catch {throw Error(`Request failed (${response.status}). Reload the page if this persists.`);}
  if (!response.ok) throw Error(body.error || `Request failed (${response.status})`);
  return body;
}
function stopAudio(){ wantsAudio=false; $('audio').pause(); $('audio').removeAttribute('src'); $('audio').load(); }
async function openAudio(settings){wantsAudio=true;streamSettings=JSON.stringify(settings);$('audio').src='/audio.mp3?t='+Date.now();try{await $('audio').play();}catch{show('Press Play on the audio control to listen.');}}
$('listen-current').onclick=()=>action(async()=>{const state=await api('/api/status');if(state.status!=='listening')throw Error('No station is currently tuned.');await openAudio(state.settings);});
function adminAction(fn){$('admin-feedback').textContent='';action(async()=>{try{await fn();}catch(error){$('admin-feedback').textContent=error.message;throw error;}});}
$('admin-login').onclick=()=>{if(!$('admin-password').reportValidity())return;adminAction(async()=>{const password=$('admin-password').value;$('admin-password').value='';await api('/api/admin/login',{password});$('admin-feedback').textContent='Signed in as admin.';});};
$('admin-setup').onclick=()=>{if(!$('admin-password').reportValidity())return;adminAction(async()=>{const password=$('admin-password').value;$('admin-password').value='';await api('/api/admin/setup',{password});$('admin-feedback').textContent='Password saved. You are signed in as admin. Controls remain open until you lock them.';});};
$('admin-lock').onclick=()=>adminAction(async()=>{await api('/api/admin/lock',{locked:true});$('admin-feedback').textContent='Receiver controls locked. Listeners can keep listening.';});
$('admin-unlock').onclick=()=>adminAction(async()=>{await api('/api/admin/lock',{locked:false});$('admin-feedback').textContent='Receiver controls are now open to everyone.';});
$('admin-logout').onclick=()=>adminAction(async()=>{await api('/api/admin/logout',{});$('admin-feedback').textContent='Signed out. Lock state is unchanged.';});
if($('reset-admin-password'))$('reset-admin-password').onclick=()=>{if(!$('reset-password').reportValidity()||!$('reset-confirmation').reportValidity())return;const password=$('reset-password').value,confirmation=$('reset-confirmation').value;if(password!==confirmation){$('reset-feedback').textContent='Passwords do not match. Nothing changed.';return;}$('reset-password').value='';$('reset-confirmation').value='';action(async()=>{try{await api('/api/admin/reset',{password,confirmation});$('reset-feedback').textContent='Password reset. Sign in with the new password. Previous admin sessions are signed out; lock state is unchanged.';}catch(error){$('reset-feedback').textContent=error.message;throw error;}});};
function show(message){ $('message').textContent = message; }
async function action(fn){
  if (pending) return;
  pending = true; document.querySelectorAll('button').forEach(b=>b.disabled=true); show('');
  try { await fn(); } catch(error){show(error.message);} finally {pending=false; await refresh();}
}
function config(){return {frequency:Math.round(Number($('frequency').value)*1e6),mode:$('mode').value,gain:$('gain-mode').value==='auto'?'auto':Number($('gain').value),squelch:Number($('squelch').value),ppm:Number($('ppm').value),bandwidth:$('bandwidth').value==='custom'?Math.round(Number($('custom-bandwidth').value)*1000):$('bandwidth').value==='default'?'default':Number($('bandwidth').value),audio_rate:$('audio-rate').value==='default'?'default':Number($('audio-rate').value)};}
function summary(){const c=config();$('settings-summary').textContent=`Gain: ${c.gain==='auto'?'automatic':c.gain+' dB'} · bandwidth: ${c.bandwidth==='default'?'default':Number(c.bandwidth)/1000+' kHz'} · audio rate: ${c.audio_rate==='default'?'default':Number(c.audio_rate)/1000+' kHz'}`;}
function selectTab(advanced){$('advanced-panel').hidden=!advanced;$('basic-panel').hidden=advanced;for(const [id,selected] of [['basic-tab',!advanced],['advanced-tab',advanced]]){$(id).setAttribute('aria-selected',String(selected));$(id).tabIndex=selected?0:-1;}}
$('basic-tab').onclick=()=>selectTab(false);$('advanced-tab').onclick=()=>selectTab(true);
for(const id of ['basic-tab','advanced-tab'])$(id).onkeydown=e=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();const advanced=e.key==='End'||(e.key!=='Home'&&id==='basic-tab');selectTab(advanced);$(advanced?'advanced-tab':'basic-tab').focus();}};
$('gain-mode').onchange=()=>{$('gain').disabled=$('gain-mode').value==='auto';summary();};
function customWidthVisibility(){const custom=$('bandwidth').value==='custom';$('custom-width-label').hidden=!custom;$('custom-bandwidth').disabled=!custom;}
$('bandwidth').onchange=()=>{customWidthVisibility();summary();};
document.querySelectorAll('#advanced-panel input,#advanced-panel select').forEach(el=>el.addEventListener('change',summary));
$('reset-settings').onclick=()=>{draftDirty=true;$('gain-mode').value='auto';$('gain').value='28';$('gain').disabled=true;$('audio-rate').value='default';$('squelch').value='0';$('ppm').value='0';bandwidthOptions(true);summary();};
function bandwidthOptions(reset=false){
  const wide=$('mode').value==='wbfm',select=$('bandwidth');
  for(const option of select.options){
    if(option.value==='default'){option.textContent=`Default for mode (${wide?'170':'24'} kHz)`;continue;}
    if(option.value==='custom')continue;
    option.disabled=option.hidden=option.dataset.group!==(wide?'wide':'narrow');
  }
  if(reset||select.selectedOptions[0].disabled)select.value='default';
  customWidthVisibility();
  $('custom-bandwidth').min=wide?'75':'6';$('custom-bandwidth').max=wide?'300':'96';
  if(reset)$('custom-bandwidth').value=wide?'170':'24';
  $('bandwidth-note').textContent=wide?'Default preserves the broadcast FM preset. A narrower width can reduce interference but may distort wide signals.':'Default preserves the original 24 kHz setting. Try 12–12.5 kHz for narrow FM or 6–8 kHz for AM and sideband speech; too narrow can distort or muffle audio.';
  summary();
}
$('mode').addEventListener('change',()=>bandwidthOptions(true));
$('tune-form').addEventListener('invalid',e=>{if(e.target.closest('#basic-panel'))selectTab(false);else if(e.target.closest('#advanced-panel'))selectTab(true);},true);
$('tune-form').addEventListener('submit',e=>{e.preventDefault(); action(async()=>{
  const wanted=config(),current=await api('/api/status');
  const changed=['starting','listening'].includes(current.status)&&!sameSettings(wanted,current.settings);
  if(changed&&!window.confirm(`Change the shared receiver from ${(current.settings.frequency/1e6).toFixed(6)} MHz (${current.settings.mode.toUpperCase()}) to ${(wanted.frequency/1e6).toFixed(6)} MHz (${wanted.mode.toUpperCase()}), using the displayed settings? This affects ALL listeners${current.recording?' and finishes the active recording':''}. Continue?`))return;
  const state=await api('/api/tune',{...wanted,confirm_interrupt:changed,expected_settings:current.settings});
  applyReceiverSettings(state.settings,false,true);stopAudio();await openAudio(state.settings);
});});
$('stop').onclick=()=>action(async()=>{stopAudio();await api('/api/stop',{});});
$('record').onclick=()=>action(()=>api('/api/record/start',{}));
$('record-stop').onclick=()=>action(async()=>{await api('/api/record/stop',{});await files();});
async function channels(selected=$('channel').value){savedChannels=await api('/api/channels');$('channel').replaceChildren(new Option('Choose a channel…',''));$('channel-shortcuts').replaceChildren();for(const c of savedChannels){$('channel').append(new Option(c.name,c.id));const button=document.createElement('button');button.type='button';button.textContent=c.name;button.onclick=()=>{$('channel').value=c.id;$('load-channel').onclick();};$('channel-shortcuts').append(button);}$('channel').value=selected;}
function applyReceiverSettings(s,keepFrequency=false,shared=false){draftDirty=!shared;if(shared)loadedSettingsSignature=JSON.stringify(s);if(!keepFrequency)$('frequency').value=s.frequency/1e6;$('mode').value=s.mode;bandwidthOptions(true);const width=String(s.bandwidth);const offered=[...$('bandwidth').options].find(o=>o.value===width&&!o.disabled);$('bandwidth').value=offered?width:'custom';if(!offered)$('custom-bandwidth').value=Number(s.bandwidth)/1000;customWidthVisibility();$('gain-mode').value=s.gain==='auto'?'auto':'manual';$('gain').disabled=s.gain==='auto';if(s.gain!=='auto')$('gain').value=s.gain;$('audio-rate').value=String(s.audio_rate||'default');$('squelch').value=s.squelch;$('ppm').value=s.ppm;summary();}
function applyType(c){applyReceiverSettings(c.settings,true);$('signal-type').value=c.id;$('signal-name').value=c.name;show('Signal type settings loaded. Frequency unchanged. Press Tune & listen to apply.');}
async function types(selected=$('signal-type').value){signalTypes=await api('/api/signal-types');$('signal-type').replaceChildren(new Option('Choose a signal type…',''));$('signal-shortcuts').replaceChildren();for(const c of signalTypes){$('signal-type').append(new Option(c.name,c.id));const button=document.createElement('button');button.type='button';button.textContent=c.name;button.onclick=()=>{applyType(c);selectTab(false);};$('signal-shortcuts').append(button);}$('signal-type').value=selected;}
$('signal-type').onchange=()=>{const c=signalTypes.find(c=>c.id===$('signal-type').value);if(c)applyType(c);};
$('save-type').onclick=()=>action(async()=>{const c=await api('/api/signal-types',{name:$('signal-name').value,settings:config()});await types(c.id);show('Signal type defaults saved.');});
$('update-type').onclick=()=>action(async()=>{if(!$('signal-type').value)throw Error('Choose a signal type first.');const c=await api('/api/signal-types',{id:$('signal-type').value,name:$('signal-name').value,settings:config()});await types(c.id);show('Signal type defaults updated.');});
$('channel').onchange=()=>{const c=savedChannels.find(c=>c.id===$('channel').value);$('channel-name').value=c?c.name:'';};
$('save-channel').onclick=()=>action(async()=>{const c=await api('/api/channels',{name:$('channel-name').value,settings:config()});await channels(c.id);show('Channel and settings saved on the kit.');});
$('update-channel').onclick=()=>action(async()=>{if(!$('channel').value)throw Error('Choose a saved channel to update.');const c=await api('/api/channels',{id:$('channel').value,name:$('channel-name').value,settings:config()});await channels(c.id);show('Saved channel updated.');});
$('load-channel').onclick=()=>{const c=savedChannels.find(c=>c.id===$('channel').value);if(!c){show('Choose a saved channel first.');return;}applyReceiverSettings(c.settings);$('channel-name').value=c.name;summary();selectTab(false);show('Channel settings loaded. Press Tune & listen to apply.');};
document.querySelectorAll('[data-frequency]').forEach(b=>b.onclick=()=>{$('frequency').value=b.dataset.frequency;$('mode').value=b.dataset.mode;bandwidthOptions(true);});
$('scan-form').addEventListener('submit',e=>{e.preventDefault();action(async()=>{
  const current=await api('/api/status');
  if(current.access.locked)throw Error('Unlock receiver controls before scanning.');
  if(current.recording)throw Error('Finish the current recording before scanning.');
  if(current.status==='listening'&&!window.confirm(`The receiver is tuned to ${(current.settings.frequency/1e6).toFixed(6)} MHz. This survey will stop live audio for ALL listeners. Continue?`))return;
  stopAudio(); $('status').textContent='Scanning';
  const state=await api('/api/spectrum',{low:Number($('low').value)*1e6,high:Number($('high').value)*1e6,confirm_interrupt:current.status==='listening',expected_frequency:current.settings?.frequency});draw(state.spectrum);
});});
if($('waterfall-tune-form'))$('waterfall-tune-form').addEventListener('submit',e=>{e.preventDefault();action(async()=>{
  const current=await api('/api/status'),frequency=Math.round(Number($('waterfall-frequency').value)*1e6);
  const changed=current.status==='listening'&&frequency!==current.settings.frequency;
  if(current.access.locked&&changed)throw Error('Unlock receiver controls before changing the tuned frequency.');
  if(current.recording&&changed)throw Error('Finish the current recording before changing frequency.');
  if(changed&&!window.confirm(`Change the shared receiver from ${(current.settings.frequency/1e6).toFixed(6)} MHz to ${(frequency/1e6).toFixed(6)} MHz? This changes the station heard by ALL listeners. Your browser audio will be muted. Continue?`))return;
  const state=await api('/api/waterfall/tune',{frequency,settings:config(),confirm_interrupt:changed,expected_frequency:current.settings?.frequency});
  stopAudio();tunedFrequency=state.settings.frequency;waterfallPaused=false;$('waterfall-pause').textContent='Pause display';resetWaterfall();
  show('Waterfall running with audio muted here. Other listeners can listen to the tuned station.');
});});
async function files(){
  const list=await api('/api/recordings');$('recordings').replaceChildren();
  if(!list.length){$('recordings').textContent='No completed recordings yet.';return;}
  list.forEach(item=>{const row=document.createElement('div');row.className='recording-row';const title=document.createElement('div');title.className='muted';title.textContent=item.name+' · '+(item.bytes/1048576).toFixed(1)+' MB';const actions=document.createElement('div');actions.className='actions';const link=document.createElement('a');link.className='export-button';link.href='/recordings/'+encodeURIComponent(item.name);link.download=item.name;link.textContent='Export WAV';const remove=document.createElement('button');remove.type='button';remove.className='delete-recording';remove.textContent='Delete';remove.disabled=!adminSignedIn||pending;remove.title='Requires admin sign-in';remove.onclick=()=>{if(!window.confirm(`Permanently delete ${item.name}? This cannot be undone.`))return;action(async()=>{await api('/api/recordings/delete',{name:item.name,confirm:true});await files();show('Recording deleted.');});};actions.append(link,remove);row.append(title,actions);$('recordings').append(row);});
}
async function refresh(){
  try{
    const state=await api('/api/status');$('status').textContent=state.status;
    if(state.settings&&!draftDirty&&!pending&&JSON.stringify(state.settings)!==loadedSettingsSignature)applyReceiverSettings(state.settings,false,true);
    $('squelch-status').textContent=state.settings?.mode==='wbfm'?'Squelch is unavailable in broadcast FM.':state.squelch?`Measured level: ${state.squelch.power} · applied threshold: ${state.squelch.threshold} · ${state.squelch.threshold===0?'squelch off':state.squelch.closed?'muted':'open'}`:'Measured level appears while receiving. Set the threshold above the idle noise level, below the wanted signal.';
    tunedFrequency=state.settings?state.settings.frequency:null;
    const access=state.access;
    adminSignedIn=access.is_admin;
    $('lock-state').textContent=access.locked?'Currently locked':'Currently open';
    $('admin-configured').textContent=access.configured?(access.is_admin?'Admin password configured · signed in':'Admin password configured · not signed in'):'Admin password has not been set.';
    $('lock-description').textContent=access.locked?(access.is_admin?'You are signed in as admin and can control the receiver. Other listeners cannot change it.':'Receiver controls are locked. You can listen to the current station and download recordings.'):'Everyone can tune while controls are open. Locking reserves controls for the admin while everyone can listen.';
    $('admin-auth').hidden=access.is_admin||(!access.configured&&!access.can_setup)||(access.configured&&!access.can_login);
    $('admin-login').hidden=!access.configured;
    $('admin-setup').hidden=access.configured||!access.can_setup;
    $('admin-password').autocomplete=access.configured?'current-password':'new-password';
    if($('local-password-reset'))$('local-password-reset').hidden=!access.can_reset;
    $('admin-lock').hidden=!access.is_admin||access.locked;
    $('admin-unlock').hidden=!access.is_admin||!access.locked;
    $('admin-logout').hidden=!access.is_admin;
    $('admin-note').textContent=access.configured?(access.can_login?'Signing out does not remove an active lock. Admin sign-in lasts up to 12 hours.':'Manage the admin lock on the kit at http://127.0.0.1:8092 or through the SSH tunnel; network listeners can keep listening.'):access.can_setup?'Set the first admin password here (12–256 characters). Keep it out of chat.':'Admin setup must be completed on the kit at http://127.0.0.1:8092 or through the SSH tunnel.';
    $('current-station').textContent=state.settings?`${state.status==='listening'?'Now tuned':'Receiver off · last settings'}: ${(state.settings.frequency/1e6).toFixed(6)} MHz · ${state.settings.mode.toUpperCase()}`:'No live station is tuned.';
    $('record-status').textContent=state.recording?`Recording · ${state.recording_seconds.toFixed(0)} s`:'Not recording';
    document.querySelectorAll('button').forEach(b=>b.disabled=pending);
    if(!pending){for(const id of ['listen','stop','scan','record','record-stop','save-channel','update-channel','reset-settings'])$(id).disabled=!access.can_control;$('record').disabled=!access.can_control||state.status!=='listening'||!!state.recording;$('record-stop').disabled=!access.can_control||!state.recording;$('scan').disabled=!access.can_control||!!state.recording;}
    $('listen-current').disabled=pending||state.status!=='listening';
    if($('waterfall-start'))$('waterfall-start').disabled=pending||access.locked;
    if($('waterfall-control-note'))$('waterfall-control-note').textContent=access.locked?'Receiver controls are locked. The live waterfall remains viewable; unlock controls to start or change tuning.':'Start without playing audio here. Changing an active station requires confirmation and affects all listeners.';
    if(!pending)$('scan').disabled=access.locked||!!state.recording;
    $('save-type').disabled=pending||!access.is_admin;$('update-type').disabled=pending||!access.is_admin;
    document.querySelectorAll('.delete-recording').forEach(button=>button.disabled=pending||!access.is_admin);
    if(wantsAudio&&!pending&&state.status==='listening'&&(streamSettings!==JSON.stringify(state.settings)||$('audio').ended||$('audio').error))openAudio(state.settings);
    if(state.error && state.error!==lastError){show(state.error);lastError=state.error;}
    if(state.record_notice) show(state.record_notice);
    if(state.spectrum && state.spectrum.captured!==lastSpectrum)draw(state.spectrum);
  }catch(error){show('Connection lost. Check the kit network or SSH tunnel. '+error.message);}
}
function draw(spectrum){
  if(!spectrum)return;lastSpectrum=spectrum.captured;plotted=spectrum;
  const canvas=$('spectrum'),ctx=canvas.getContext('2d'),points=spectrum.points;
  const left=56,right=680,top=18,bottom=214,minF=points[0][0],maxF=points[points.length-1][0];
  const powers=points.map(p=>p[1]),minP=Math.floor(Math.min(...powers)/10)*10,maxP=Math.max(minP+10,Math.ceil(Math.max(...powers)/10)*10);
  ctx.clearRect(0,0,700,260);ctx.font='12px system-ui';
  for(let i=0;i<=4;i++){const y=top+(bottom-top)*i/4;ctx.strokeStyle='#34444e';ctx.beginPath();ctx.moveTo(left,y);ctx.lineTo(right,y);ctx.stroke();ctx.fillStyle='#a7bac6';ctx.fillText((maxP-(maxP-minP)*i/4).toFixed(0),8,y+4);}
  ctx.strokeStyle='#70d9ad';ctx.beginPath();points.forEach(([f,p],i)=>{const x=left+(f-minF)/Math.max(1,maxF-minF)*(right-left),y=bottom-(p-minP)/(maxP-minP)*(bottom-top);i?ctx.lineTo(x,y):ctx.moveTo(x,y);});ctx.stroke();
  ctx.fillStyle='#a7bac6';ctx.fillText((minF/1e6).toFixed(3)+' MHz',left,243);ctx.fillText((maxF/1e6).toFixed(3)+' MHz',right-110,243);
  $('spectrum-caption').textContent='Relative receiver power · '+new Date(spectrum.captured).toLocaleTimeString()+'. Click a peak to select its frequency.';
}
$('spectrum').onclick=e=>{if(!plotted)return;const rect=e.target.getBoundingClientRect(),x=(e.clientX-rect.left)*700/rect.width;if(x<56||x>680)return;const points=plotted.points;const f=points[0][0]+(x-56)/624*(points[points.length-1][0]-points[0][0]);if($('waterfall-frequency'))$('waterfall-frequency').value=(f/1e6).toFixed(6);show('Survey frequency selected. Use Start waterfall; active reception changes require confirmation.');};
function resetWaterfall(){const c=$('waterfall');c.getContext('2d').clearRect(0,0,c.width,c.height);waterfallCenter=null;}
for(const id of ['waterfall-span','waterfall-floor','waterfall-ceiling'])$(id).onchange=resetWaterfall;
$('waterfall-pause').onclick=()=>{waterfallPaused=!waterfallPaused;$('waterfall-pause').textContent=waterfallPaused?'Resume display':'Pause display';};
function drawLive(row){
  const center=tunedFrequency||row.center,span=Math.min(Number($('waterfall-span').value)||row.rate,row.rate);
  const low=center-span/2,high=center+span/2,identity=`${row.center}:${row.rate}:${span}`;
  if(identity!==waterfallCenter){resetWaterfall();waterfallCenter=identity;}
  waterfallBounds=[low,high];
  const floor=Number($('waterfall-floor').value),ceiling=Math.max(floor+5,Number($('waterfall-ceiling').value));
  const values=[];
  for(let x=0;x<700;x++){const f=low+(x+.5)*span/700,position=(f-row.center+row.rate/2)/row.rate*row.power.length-.5;const index=Math.max(0,Math.min(row.power.length-1,Math.round(position)));values.push(row.power[index]);}
  const canvas=$('waterfall'),ctx=canvas.getContext('2d');ctx.drawImage(canvas,0,0,700,279,0,1,700,279);
  const image=ctx.createImageData(700,1);
  const colors=[[8,14,40],[18,50,150],[20,185,220],[255,190,35],[255,255,245]];
  for(let x=0;x<700;x++){const v=Math.max(0,Math.min(1,(values[x]-floor)/(ceiling-floor)))*4,index=Math.min(3,Math.floor(v)),mix=v-index;for(let channel=0;channel<3;channel++)image.data[x*4+channel]=Math.round(colors[index][channel]*(1-mix)+colors[index+1][channel]*mix);image.data[x*4+3]=255;}ctx.putImageData(image,0,0);
  const plot=$('live-spectrum'),p=plot.getContext('2d');p.clearRect(0,0,700,180);p.strokeStyle='#34444e';p.font='11px system-ui';p.fillStyle='#a7bac6';
  for(let i=0;i<4;i++){const y=10+i*40;p.beginPath();p.moveTo(0,y);p.lineTo(700,y);p.stroke();p.fillText((ceiling-(ceiling-floor)*i/3).toFixed(0),4,y+11);}
  p.strokeStyle='#70d9ad';p.beginPath();values.forEach((v,x)=>{const y=140-Math.max(0,Math.min(1,(v-floor)/(ceiling-floor)))*130;x?p.lineTo(x,y):p.moveTo(x,y);});p.stroke();p.strokeStyle='#f1c779';p.beginPath();p.moveTo(350,0);p.lineTo(350,145);p.stroke();
  p.fillStyle='#a7bac6';p.fillText((low/1e6).toFixed(4)+' MHz',4,169);p.fillText((center/1e6).toFixed(4),300,169);p.fillText((high/1e6).toFixed(4)+' MHz',590,169);
  $('waterfall-caption').textContent=`Live · ${(center/1e6).toFixed(6)} MHz · ${(span/1000).toFixed(0)} kHz span · about 10 rows/second · relative dBFS`;
}
for(const id of ['waterfall','live-spectrum'])$(id).onclick=e=>{if(!waterfallBounds)return;const rect=e.target.getBoundingClientRect(),fraction=(e.clientX-rect.left)/rect.width;const frequency=waterfallBounds[0]+fraction*(waterfallBounds[1]-waterfallBounds[0]);if(frequency<500000||frequency>1766000000)return;if($('waterfall-frequency'))$('waterfall-frequency').value=(frequency/1e6).toFixed(6);show('Frequency selected. Use Start waterfall to apply; changing an active station requires confirmation.');};
async function pollWaterfall(){if(waterfallBusy)return;waterfallBusy=true;try{const result=await api('/api/waterfall?after='+waterfallSequence);waterfallSequence=result.latest;if(!waterfallPaused)for(const row of result.rows)drawLive(row);if(!result.active&&!waterfallPaused)$('waterfall-caption').textContent='Tune a station to start the live waterfall.';}catch{}finally{waterfallBusy=false;}}
bandwidthOptions();refresh();channels().catch(e=>show(e.message));types().catch(e=>show(e.message));files().catch(e=>show(e.message));setInterval(refresh,2000);setInterval(()=>files().catch(()=>{}),10000);
setInterval(pollWaterfall,500);pollWaterfall();
