const get = id => document.getElementById(id), make = (tag, text, name) => { const node = document.createElement(tag); if (text !== undefined) node.textContent = text; if (name) node.className = name; return node; };
const kept = { read(key) { try { return localStorage.getItem(key); } catch { return null; } }, write(key, value) { try { localStorage.setItem(key, value); return true; } catch { return false; } } };
const json = async (url, seconds = 4) => { const answer = await fetch(url, {cache: "no-store", signal: AbortSignal.timeout(seconds * 1000)}); if (!answer.ok) throw Object.assign(new Error(), {status: answer.status}); return answer; };

// ---- The clock ----
const zoneSelect = get("time-zone"), here = Intl.DateTimeFormat().resolvedOptions().timeZone;
const zones = new Set(["UTC", here, ...(Intl.supportedValuesOf?.("timeZone") ?? [])]);
for (const zone of zones) zoneSelect.add(new Option(zone.replaceAll("_", " "), zone));
// The page before this one kept UTC even if nobody chose it, so only another zone counts as a choice from then
let old = kept.read("kit-clock-zone"), chosen = kept.read("kit-clock-zone-2") || (old && old !== "UTC" ? old : ""), twelve = kept.read("kit-clock-12") === "1";
let timeFormat, partFormat, dateFormat;
const utcFormat = new Intl.DateTimeFormat("en-GB", {timeZone: "UTC", dateStyle: "medium", timeStyle: "medium"});
function addZone(zone) { if (!zones.has(zone)) { zones.add(zone); zoneSelect.add(new Option(zone.replaceAll("_", " "), zone)); } }
function setZone(zone) {
  addZone(zone); zoneSelect.value = zone;
  timeFormat = new Intl.DateTimeFormat("en-US", {timeZone: zone, hour: twelve ? "numeric" : "2-digit", minute: "2-digit", second: "2-digit", hourCycle: twelve ? "h12" : "h23"});
  partFormat = new Intl.DateTimeFormat("en-US", {timeZone: zone, timeZoneName: "short"});
  dateFormat = new Intl.DateTimeFormat(undefined, {timeZone: zone, dateStyle: "full"});
  get("hours").textContent = twelve ? "24-hour clock" : "12-hour clock";
  showClock();
}
function keepZone(zone) { chosen = zone; kept.write("kit-clock-zone-2", zone); setZone(zone); }
zoneSelect.onchange = () => { get("gps-zone-message").textContent = ""; keepZone(zoneSelect.value); };
get("hours").onclick = () => { twelve = !twelve; kept.write("kit-clock-12", twelve ? "1" : "0"); setZone(zoneSelect.value); };
get("gps-local-time").onclick = () => {
  let zone = status?.gps_zone;
  try { zone = zone && new Intl.DateTimeFormat("en", {timeZone: zone}).resolvedOptions().timeZone; } catch { zone = ""; }
  if (!zone) { get("gps-zone-message").textContent = "The kit has no GPS position now. Wait for a fix, or choose a zone."; return; }
  keepZone(zone); get("gps-zone-message").textContent = "This is the time zone where the kit is now.";
};
for (let i = 0; i < 60; i++) { const line = document.createElementNS("http://www.w3.org/2000/svg", "line"); line.setAttribute("y1", i % 5 ? -87 : -80); line.setAttribute("y2", -90); line.setAttribute("transform", "rotate(" + i * 6 + ")"); if (!(i % 5)) line.setAttribute("class", "five"); get("marks").append(line); }

let sample = null, seen = -Infinity, status = null, drawn = "";
// Keeps the sample with the shortest way here, which is the most exact one, for a minute
function take(time, before, after) {
  const now = {time, local: (before + after) / 2, unsure: (after - before) / 2, at: after};
  if (!sample || now.unsure <= sample.unsure || after - sample.at > 60000 || Math.abs(sample.time + now.local - sample.local - time) > now.unsure + sample.unsure + 50) sample = now;
  seen = after;
}
const kitNow = () => sample && performance.now() - seen < 15000 ? sample.time + performance.now() - sample.local : null;
function showClock() {
  const now = kitNow();
  if (now === null) { if (drawn) { get("clock").textContent = "--:--:--"; get("clock-date").textContent = get("clock-utc").textContent = ""; drawn = ""; } return; }
  const date = new Date(now), key = Math.floor(now / 1000) + zoneSelect.value + twelve;
  if (key === drawn) return;
  drawn = key;
  const parts = timeFormat.formatToParts(date), part = type => parts.find(p => p.type === type)?.value ?? "", h = Number(part("hour")), m = Number(part("minute")), s = Number(part("second"));
  const zone = partFormat.formatToParts(date).find(p => p.type === "timeZoneName")?.value || "";
  get("clock").replaceChildren([part("hour"), part("minute"), part("second")].join(":"), make("small", [part("dayPeriod"), zone].filter(Boolean).join(" ")));
  get("clock-date").textContent = dateFormat.format(date);
  get("clock-utc").textContent = (zone === "UTC" ? "" : "UTC " + utcFormat.format(date) + ". ") + apart(now);
  for (const [id, turn] of [["hand-h", (h % 12) * 30 + m / 2], ["hand-m", m * 6 + s / 10], ["hand-s", s * 6]]) get(id).setAttribute("transform", "rotate(" + turn + ")");
}
// How this device's own clock compares. Less than the network's own delay is not worth saying
function apart(now) {
  const off = (Date.now() - now) / 1000, size = Math.abs(off);
  if (size < Math.max(.3, sample.unsure / 500)) return "This device agrees with the kit.";
  const many = size < 10 ? size.toFixed(1) + " seconds" : size < 120 ? Math.round(size) + " seconds" : size < 7200 ? Math.round(size / 60) + " minutes" : size < 172800 ? Math.round(size / 3600) + " hours" : Math.round(size / 86400) + " days";
  return "This device is " + many + (off > 0 ? " ahead of" : " behind") + " the kit.";
}
get("big").hidden = !document.fullscreenEnabled;
get("big").onclick = () => document.fullscreenElement ? document.exitFullscreen() : get("clock-main").requestFullscreen().catch(() => {});
document.addEventListener("fullscreenchange", () => { get("big").textContent = document.fullscreenElement ? "Leave full screen" : "Full screen"; });

// ---- Where the time comes from ----
const STATES = {"*": "In use", "+": "Used together", "-": "Works, not needed", "?": "No answer yet", "0": "No signal now", "x": "Disagrees, so it is ignored", "~": "Too unsteady"};
const gps = s => s.mode === "#", best = list => ["*", "+", "-", "~", "x", "0", "?"].find(k => list.some(s => s.state === k));
let setup = null;
function drawSources() {
  const d = status, line = get("sync"), used = d?.leap === "Normal" ? d.sources.find(s => s.state === "*") : null;
  line.className = "clock-state " + (used ? "good" : "bad");
  line.textContent = !d ? "The kit does not say how exact its clock is" : used ? gps(used) ? "Set by GPS" : "Set by network time" : "Not set by GPS or a network now, so it may drift";
  const choice = setup?.ready ? setup.source : "", off = {gps: choice === "network", net: choice === "gps"};
  get("source-choice").textContent = {auto: "The kit uses GPS when it has a signal, otherwise the network.", gps: "An admin set this kit to use only GPS.", network: "An admin set this kit to use only the network."}[choice] || "";
  const mine = d?.sources.filter(gps) || [], net = d?.sources.filter(s => !gps(s)) || [], rows = [];
  const say = (list, no) => no ? "Not used, by choice" : STATES[best(list)] || "Unknown";
  if (mine.length) rows.push(["GPS", say(mine, off.gps), !off.gps && mine.some(s => "*+".includes(s.state))]);
  rows.push(["Network", net.length ? say(net, off.net) + (off.net ? "" : ". " + net.length + (net.length === 1 ? " server" : " servers")) : "No time server found", !off.net && net.some(s => "*+".includes(s.state))]);
  get("source-list").replaceChildren(...(d ? rows : []).map(([name, text, on]) => { const row = make("li"); row.append(make("strong", name), make("span", text, on ? "used" : "")); return row; }));
  get("tracking").textContent = used && d.offset !== null ? "Last correction: " + (Math.abs(d.offset) < .001 ? "less than a thousandth of a second." : (Math.abs(d.offset) * 1000).toFixed(0) + " thousandths of a second.") : "";
  get("sources").replaceChildren(...(d?.sources || []).map(s => { const row = make("tr"), no = gps(s) ? off.gps : off.net; for (const text of [s.name, gps(s) ? "Satellites" : "Network", no ? "Not used" : STATES[s.state] ?? "Unknown", s.reach]) row.append(make("td", text)); return row; }));
}

// ---- Time for other devices ----
function drawShare() {
  const s = setup, on = Boolean(s?.ready && s.serve), ip = /^\d+\.\d+\.\d+\.\d+$/.test(location.hostname) && !location.hostname.startsWith("127.") ? location.hostname : s?.address || s?.name || "";
  get("share-state").textContent = !s?.ready ? "This kit does not give the time to other devices yet." : !on ? "An admin turned this off." : !s.open ? "The kit is closed on your network, so devices here cannot get the time from it." : "Computers, cameras and other equipment on this network can get their time from the kit, also without internet.";
  get("share-how").hidden = !on || !s.open || !ip;
  if (get("share-how").hidden || get("share-address").textContent === ip) return;
  get("share-address").textContent = ip; get("share-name").textContent = s.name; get("share-same").hidden = ip === s.name;
  get("how-windows").textContent = 'w32tm /config /manualpeerlist:"' + ip + '" /syncfromflags:manual /update\nnet stop w32time\nnet start w32time\nw32tm /resync';
  get("how-linux").textContent = "sudo mkdir -p /etc/systemd/timesyncd.conf.d\nprintf '[Time]\\nNTP=" + ip + "\\n' | sudo tee /etc/systemd/timesyncd.conf.d/kit.conf\nsudo systemctl restart systemd-timesyncd";
  get("how-chrony").textContent = "server " + ip + " iburst";
}
get("share-copy").onclick = async () => {
  const text = get("share-address").textContent; let done = false;
  try { await navigator.clipboard.writeText(text); done = true; } catch { getSelection().selectAllChildren(get("share-address")); try { done = document.execCommand("copy"); } catch {} }
  get("share-copy").textContent = done ? "Copied" : "Selected"; setTimeout(() => { get("share-copy").textContent = "Copy"; }, 2500);
};

async function refresh() {
  try {
    const before = performance.now(), answer = await json("/clock/status.json"), data = await answer.json(), after = performance.now(), server = Date.parse(answer.headers.get("Date"));
    if (!Number.isFinite(server) || !Number.isFinite(data.time) || Math.abs(server - data.time) > 10000) throw new Error();
    // A source that stopped answering can stay selected when nothing may replace it
    data.sources = data.sources.map(s => s.reach === "0" && "*+-".includes(s.state) ? {...s, state: "0"} : s);
    status = data;
    if (!setup?.now) take(server + 500, before - 500, after + 500);      // Without the Messages service: to the second
    if (!chosen && !drawn) setZone(data.gps_zone || here);
  } catch { status = null; }
  drawSources(); setTimeout(refresh, document.hidden ? 15000 : 3000);
}
async function exact() {
  try { const before = performance.now(), data = await (await json("/mesh/clock.json")).json(); setup = data; take(data.now, before, performance.now()); } catch { if (setup) setup = {...setup, now: 0}; }
  drawShare(); drawAdmin(); setTimeout(exact, document.hidden ? 15000 : 5000);
}

// ---- Settings, for admins who may change them ----
let allowed = false, touched = false, busy = false;
const form = get("clock-form"), picked = () => ({source: form.elements.source.value, serve: get("serve").checked});
function drawAdmin() {
  get("clock-admin").hidden = !allowed || !setup?.ready;
  if (!setup) return;
  if (!touched && !busy) { form.elements.source.value = setup.source; get("serve").checked = setup.serve; }
  const now = picked(); get("clock-save").disabled = busy || now.source === setup.source && now.serve === setup.serve;
}
form.onchange = () => { touched = true; get("clock-said").textContent = ""; drawAdmin(); };
form.onsubmit = async event => {
  event.preventDefault();
  const want = picked(), body = {}, why = [];
  if (want.source !== setup.source) { body.source = want.source; why.push({auto: "Messages, alerts and recordings all use this clock. It follows GPS, or the network when GPS has no signal.", gps: "Messages, alerts and recordings all use this clock. Without a GPS signal, such as indoors, nothing corrects it.", network: "Messages, alerts and recordings all use this clock. Whoever runs the time servers on this network then decides what time the kit has."}[want.source]); }
  if (want.serve !== setup.serve) { body.serve = want.serve; why.push(want.serve ? "Devices on networks where the kit is open can then reach one more service on it." : "Devices that get their time from this kit lose it, and their clocks may drift."); }
  if (!window.kitAsk) { get("clock-said").textContent = "The confirmation window did not load, so nothing was changed. Reload the page and try again."; return; }
  if (!await kitAsk({title: "Change the kit’s clock settings?", yes: "Change", about: [body.source && "New source: " + {auto: "automatic", gps: "only GPS", network: "only the network"}[body.source] + ".", "serve" in body && "Time for other devices: " + (body.serve ? "on." : "off.")].filter(Boolean).join(" "), why: why.join(" ")})) return;
  busy = true; get("clock-said").textContent = "Changing…"; drawAdmin();
  try {
    const answer = await fetch("/manager/mesh/clock", {method: "POST", headers: {"Content-Type": "application/json", "X-Kit-Mesh-Request": "1"}, body: JSON.stringify(body), signal: AbortSignal.timeout(75000)});
    if (!answer.ok) throw new Error((await answer.json().catch(() => ({}))).error || "The kit could not do that.");
    setup = {...setup, ...body}; touched = false; get("clock-said").textContent = "Saved. The kit may need a minute to settle on a source.";
  } catch (error) { get("clock-said").textContent = error.name === "TimeoutError" || error instanceof TypeError ? "The kit did not answer. Try again." : error.message; }
  busy = false; drawShare(); drawSources(); drawAdmin();
};

// ---- Timers ----
const pad = n => String(n).padStart(2, "0"), format = s => [Math.floor(s / 3600), Math.floor(s / 60) % 60, s % 60].map(pad).join(":");
const KEY = "kit-timers-v1", title = document.title;
let timer = {elapsed: 0, started: null, remaining: 300000, deadline: null, minutes: 5, finished: false};
function loadTimers() { try { const v = JSON.parse(kept.read(KEY)); if (v && [v.elapsed, v.remaining, v.minutes].every(x => Number.isFinite(x) && x >= 0) && [v.started, v.deadline].every(x => x === null || Number.isFinite(x))) timer = v; } catch {} }
function saveTimers() { if (!kept.write(KEY, JSON.stringify(timer))) get("count-status").textContent = "This browser cannot keep timers, so leave this page open."; }
const duration = get("duration"), sound = get("sound"); let audio = null, beeped = 0;
function arm() { if (sound.checked) try { audio ??= new (window.AudioContext || window.webkitAudioContext)(); audio.resume(); } catch {} }
function beep() { if (!audio || !sound.checked || audio.state !== "running") return; const tone = audio.createOscillator(), gain = audio.createGain(); tone.frequency.value = 880; gain.gain.value = .12; tone.connect(gain); gain.connect(audio.destination); tone.start(); tone.stop(audio.currentTime + .35); }
function controls() {
  const on = timer.deadline !== null, part = timer.remaining > 0 && timer.remaining < timer.minutes * 60000;
  if (document.activeElement !== duration) duration.value = timer.minutes;
  duration.disabled = on; for (const b of get("presets").querySelectorAll("button")) b.disabled = on;
  get("stop-toggle").textContent = timer.started !== null ? "Pause" : timer.elapsed ? "Resume" : "Start"; get("count-toggle").textContent = on ? "Pause" : part ? "Resume" : "Start";
  get("count-over").hidden = !timer.finished; document.title = timer.finished ? "Time is up · Survival Kit" : title;
}
get("count-dismiss").onclick = () => { timer.finished = false; resetCountdown(); };
get("stop-toggle").onclick = () => { const now = Date.now(); if (timer.started === null) timer.started = now; else { timer.elapsed += Math.max(0, now - timer.started); timer.started = null; } saveTimers(); controls(); };
get("stop-reset").onclick = () => { timer.elapsed = 0; if (timer.started !== null) timer.started = Date.now(); saveTimers(); controls(); };
function resetCountdown() { if (!duration.reportValidity()) return false; timer.minutes = duration.valueAsNumber; timer.remaining = timer.minutes * 60000; timer.deadline = null; timer.finished = false; get("count-status").textContent = ""; saveTimers(); controls(); return true; }
duration.onchange = resetCountdown; get("count-reset").onclick = () => { duration.disabled = false; duration.value = timer.minutes; resetCountdown(); };
get("presets").onclick = event => { const minutes = event.target.dataset?.minutes; if (minutes) { duration.value = minutes; resetCountdown(); } };
get("count-toggle").onclick = () => { arm(); const now = Date.now(); if (timer.deadline === null) { if (!timer.remaining && !resetCountdown()) return; timer.deadline = now + timer.remaining; timer.finished = false; } else { timer.remaining = Math.max(0, timer.deadline - now); timer.deadline = null; } saveTimers(); controls(); };
function tick() {
  const now = Date.now(), left = timer.deadline === null ? timer.remaining : Math.max(0, timer.deadline - now), put = (id, text) => { if (get(id).textContent !== text) get(id).textContent = text; };
  put("stopwatch", format(Math.floor((timer.elapsed + (timer.started === null ? 0 : Math.max(0, now - timer.started))) / 1000))); put("countdown", format(Math.ceil(left / 1000)));
  get("count-bar").value = timer.minutes ? 1 - Math.min(1, left / (timer.minutes * 60000)) : 0;
  if (timer.deadline !== null && !left) { timer.deadline = null; timer.remaining = 0; timer.finished = true; saveTimers(); controls(); }
  if (timer.finished && now - beeped > 3000) { beep(); beeped = now; }
}
addEventListener("storage", event => { if (event.key === KEY) { loadTimers(); controls(); tick(); } });
loadTimers(); controls(); tick(); setZone(chosen || here); drawn = ""; setInterval(() => { showClock(); tick(); }, 100); refresh(); exact();
// Asks quietly whether this account may change the settings
fetch("/login/state.json", {cache: "no-store"}).then(r => r.ok ? r.json() : {}).then(me => { allowed = Boolean(me.owner || me.rights?.includes("network")); drawAdmin(); }).catch(() => {});
