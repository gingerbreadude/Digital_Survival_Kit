const get = id => document.getElementById(id);
const states = {"*":"Selected", "+":"Combined", "-":"Available", "?":"Unavailable or settling", "x":"Disagrees", "~":"Too variable"};
const clock = get("clock");
const zoneSelect = get("time-zone");
const localZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
const zones = new Set(["UTC", localZone, ...(Intl.supportedValuesOf?.("timeZone") ?? [])]);
for (const zone of zones) zoneSelect.add(new Option(zone.replaceAll("_", " "), zone));
let savedZone;
try { savedZone = localStorage.getItem("kit-clock-zone"); } catch {}
zoneSelect.value = zones.has(savedZone) ? savedZone : "UTC";
let timeFormat, dateFormat;
function setZone() {
  const timeZone = zoneSelect.value;
  timeFormat = new Intl.DateTimeFormat("en-GB", {timeZone, hour:"2-digit", minute:"2-digit", second:"2-digit", timeZoneName:"short"});
  dateFormat = new Intl.DateTimeFormat("en-GB", {timeZone, dateStyle:"full"});
  try { localStorage.setItem("kit-clock-zone", timeZone); } catch {}
}
setZone();
zoneSelect.onchange = () => { setZone(); showClock(); };
const gpsZoneButton = get("gps-local-time");
const gpsZoneMessage = get("gps-zone-message");
gpsZoneButton.onclick = async () => {
  gpsZoneButton.disabled = true;
  gpsZoneMessage.textContent = "Checking the kit’s GPS position…";
  try {
    const response = await fetch("status.json", {cache:"no-store", signal:AbortSignal.timeout(4000)});
    if (!response.ok) throw new Error("Clock status unavailable. Try again.");
    const data = await response.json();
    const serverTime = Date.parse(response.headers.get("Date"));
    if (!Number.isFinite(serverTime) || !Number.isFinite(data.time) || Math.abs(serverTime-data.time)>10000) {
      throw new Error("GPS information is out of date. Try again.");
    }
    if (!data.gps_zone) throw new Error("A fresh GPS position is unavailable. Wait for a fix and try again.");
    const zone = new Intl.DateTimeFormat("en-GB", {timeZone:data.gps_zone}).resolvedOptions().timeZone;
    if (!zones.has(zone)) {
      zones.add(zone);
      zoneSelect.add(new Option(zone.replaceAll("_", " "), zone));
    }
    zoneSelect.value = zone;
    setZone();
    showClock();
    gpsZoneMessage.textContent = "GPS local time · " + zone.replaceAll("_", " ");
  } catch (error) {
    gpsZoneMessage.textContent = error.message || "The GPS time zone could not be selected.";
  } finally {
    gpsZoneButton.disabled = false;
  }
};
let sample;
let lastSeen = -Infinity;
function showClock() {
  if (!sample || performance.now() - lastSeen > 12000) {
    clock.textContent = "--:--:--";
    get("clock-date").textContent = "";
    return;
  }
  const date = new Date(sample.time + performance.now() - sample.local);
  clock.textContent = timeFormat.format(date);
  get("clock-date").textContent = dateFormat.format(date);
}
async function refresh() {
  try {
    const before = performance.now();
    const response = await fetch("status.json", {cache:"no-store", signal:AbortSignal.timeout(4000)});
    if (!response.ok) throw new Error();
    const data = await response.json();
    const after = performance.now();
    const serverDate = Date.parse(response.headers.get("Date"));
    if (!Number.isFinite(serverDate) || !Number.isFinite(data.time) || Math.abs(serverDate - data.time) > 10000) throw new Error();
    sample = {time:serverDate + 500, local:(before + after) / 2};
    lastSeen = after;
    const selected = data.sources.find(source => source.state === "*");
    get("sync").textContent = selected && data.leap === "Normal" ? "Synchronized · " + selected.name : "No synchronized source";
    get("tracking").textContent = data.stratum > 0 && data.leap === "Normal"
      ? "Stratum " + data.stratum + (data.offset === null ? "" : " · Last measured correction " + (data.offset * 1000).toFixed(3) + " ms") : "";
    const rows = data.sources.map(source => {
      const row = document.createElement("tr");
      const kind = source.mode === "#" ? "Local reference" : "Network";
      for (const value of [source.name, kind, states[source.state] ?? "Unknown", source.reach]) {
        const cell = document.createElement("td");
        cell.textContent = value;
        row.append(cell);
      }
      return row;
    });
    get("sources").replaceChildren(...rows);
  } catch {
    get("sync").textContent = "Clock status unavailable";
    get("tracking").textContent = "";
    get("sources").replaceChildren();
  } finally {
    showClock();
    setTimeout(refresh, 3000);
  }
}
function format(seconds) {
  return [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
    .map(value => String(value).padStart(2, "0")).join(":");
}
const timerKey='kit-timers-v1';
let timer={elapsed:0,started:null,remaining:300000,deadline:null,minutes:5,finished:false};
function loadTimers(){try{const v=JSON.parse(localStorage.getItem(timerKey));if(v&&[v.elapsed,v.remaining,v.minutes].every(x=>Number.isFinite(x)&&x>=0)&&[v.started,v.deadline].every(x=>x===null||Number.isFinite(x)))timer=v;}catch{}}
function saveTimers(){try{localStorage.setItem(timerKey,JSON.stringify(timer));}catch{get('count-status').textContent='Browser storage is unavailable; keep this page open.';}}
loadTimers();
const stopToggle=get('stop-toggle'),duration=get('duration'),countToggle=get('count-toggle'),countStatus=get('count-status');
const alertBox=document.createElement('div');alertBox.setAttribute('role','alert');alertBox.style.cssText='padding:1rem;border:3px solid #ffd166;border-radius:12px;background:#503c10;margin-top:1rem';
const alertText=document.createElement('strong');alertText.textContent='Time is up! ';const dismiss=document.createElement('button');dismiss.textContent='Dismiss alert';alertBox.append(alertText,dismiss);countStatus.after(alertBox);
const soundLabel=document.createElement('label'),sound=document.createElement('input');sound.type='checkbox';sound.checked=true;sound.style.width='auto';soundLabel.append(sound,' Sound while this page is open');alertBox.after(soundLabel);
let audio=null,lastBeep=0;const originalTitle=document.title;
function armSound(){if(sound.checked)try{audio??=new (window.AudioContext||window.webkitAudioContext)();audio.resume();}catch{}}
function beep(){if(!audio||!sound.checked||audio.state!=='running')return;const osc=audio.createOscillator(),gain=audio.createGain();osc.frequency.value=880;gain.gain.value=.12;osc.connect(gain);gain.connect(audio.destination);osc.start();osc.stop(audio.currentTime+.35);}
function controls(){duration.value=timer.minutes;duration.disabled=timer.deadline!==null;stopToggle.textContent=timer.started===null?'Start':'Pause';countToggle.textContent=timer.deadline===null?'Start / Resume':'Pause';alertBox.hidden=!timer.finished;document.title=timer.finished?'Timer finished · Survival Kit':originalTitle;}
dismiss.onclick=()=>{timer.finished=false;saveTimers();controls();};
stopToggle.onclick=()=>{const now=Date.now();if(timer.started===null)timer.started=now;else{timer.elapsed+=Math.max(0,now-timer.started);timer.started=null;}saveTimers();controls();};
get('stop-reset').onclick=()=>{timer.elapsed=0;if(timer.started!==null)timer.started=Date.now();saveTimers();controls();};
function resetCountdown(){if(!duration.reportValidity())return false;timer.minutes=duration.valueAsNumber;timer.remaining=timer.minutes*60000;timer.deadline=null;timer.finished=false;countStatus.textContent='';saveTimers();controls();return true;}
duration.onchange=resetCountdown;get('count-reset').onclick=()=>{duration.disabled=false;resetCountdown();};
countToggle.onclick=()=>{armSound();const now=Date.now();if(timer.deadline===null){if(!timer.remaining&&!resetCountdown())return;timer.deadline=now+timer.remaining;timer.finished=false;}else{timer.remaining=Math.max(0,timer.deadline-now);timer.deadline=null;}saveTimers();controls();};
function tickTimers(){const now=Date.now();get('stopwatch').textContent=format(Math.floor((timer.elapsed+(timer.started===null?0:Math.max(0,now-timer.started)))/1000));const left=timer.deadline===null?timer.remaining:Math.max(0,timer.deadline-now);get('countdown').textContent=format(Math.ceil(left/1000));if(timer.deadline!==null&&!left){timer.deadline=null;timer.remaining=0;timer.finished=true;saveTimers();controls();}if(timer.finished&&now-lastBeep>3000){beep();lastBeep=now;}}
window.addEventListener('storage',e=>{if(e.key===timerKey){loadTimers();controls();tickTimers();}});
controls();tickTimers();setInterval(()=>{showClock();tickTimers();},100);refresh();
const timerNote=document.createElement('p');timerNote.textContent='Timers are saved in this browser and continue through reloads. Return here to see an expired timer. Audible alerts need this page open and sound enabled. Changing your device clock affects running timers.';soundLabel.after(timerNote);
