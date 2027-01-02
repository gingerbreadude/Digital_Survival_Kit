"use strict";
const $ = id => document.getElementById(id), token = document.querySelector('meta[name="control-token"]').content;
const MODES = {fm: "narrow FM", wbfm: "broadcast FM", am: "AM", usb: "upper sideband", lsb: "lower sideband"};
const WEATHER = hz => hz >= 162.39e6 && hz <= 162.56e6;
const BANDS = [["FM broadcast", 88, 108], ["Aircraft", 118, 137], ["Ham 2 m", 144, 148], ["Marine and rail", 156, 162], ["Ham 70 cm", 420, 450], ["FRS and GMRS", 462, 468]];
let state = null, stations = [], types = [], busy = false, wantsAudio = false, draft = false, tab = "", editing = false, files = [], alertsSeen = -1, sweptAt = null, offline = false;
const el = (tag, text = "", name = "") => { const node = document.createElement(tag); if (text) node.textContent = text; if (name) node.className = name; return node; };
const button = (text, press, name = "") => { const b = el("button", text, name); b.type = "button"; b.onclick = press; return b; };
const mhz = hz => (hz / 1e6).toFixed(4).replace(/0+$/, "").replace(/\.$/, "") + " MHz";
const same = (a, b) => Boolean(a && b) && Object.keys({...a, ...b}).every(k => a[k] === b[k]);
const near = (a, b) => Boolean(a && b) && a.frequency === b.frequency && a.mode === b.mode;
const nameOf = s => stations.find(c => near(c.settings, s))?.name || (WEATHER(s.frequency) ? "Weather radio" : "");
const live = () => ["starting", "listening", "seeking"].includes(state?.status), may = () => Boolean(state?.access.can_control), admin = () => Boolean(state?.access.is_admin);
const time = (seconds, h = Math.floor(seconds / 3600), two = n => String(Math.floor(n)).padStart(2, "0")) => (h ? h + ":" + two(seconds / 60 % 60) : Math.floor(seconds / 60)) + ":" + two(seconds % 60);
const when = at => new Date(at * 1000).toLocaleString([], {month: "short", day: "numeric", hour: "2-digit", minute: "2-digit"});

async function api(path, body) {
  let response, result;
  try { response = await fetch(path, {cache: "no-store", signal: AbortSignal.timeout(20000), ...(body ? {method: "POST", headers: {"Content-Type": "application/json", "X-Control-Token": token}, body: JSON.stringify(body)} : {})}); } catch { throw new Error("The radio did not answer. Check that you are on the kit’s network."); }
  try { result = await response.json(); } catch { throw new Error("The radio did not answer properly. Reload the page."); }
  if (!response.ok) throw new Error(result.error || "That did not work.");
  return result;
}
function say(text, bad = false) { $("message").textContent = text; $("message").classList.toggle("bad", bad); }
async function act(work) {                                             // One thing at a time. Stop is the exception
  if (busy) return;
  busy = true; say(""); draw();
  try { await work(); } catch (error) { say(error.message, true); } finally { busy = false; await refresh(); }
}
const ask = about => window.kitAsk ? window.kitAsk(about) : Promise.resolve(confirm(about.title + "\n\n" + about.why));
function askName(title, value = "", label = "Name") {
  const box = $("namer"), text = $("namer-text");
  $("namer-title").textContent = title; $("namer-label").textContent = label; text.value = value; box.returnValue = "";
  return new Promise(done => { box.onclose = () => done(box.returnValue === "yes" ? text.value.trim() : ""); box.showModal(); text.select(); });
}
$("namer-no").onclick = () => $("namer").close();

// ---- Sound. The bar on every page uses openAudio and stopAudio too ----
const audio = $("audio"), playback = $("playback");
function stopAudio() { wantsAudio = false; audio.pause(); audio.removeAttribute("src"); audio.load(); draw(); }
async function openAudio() {
  wantsAudio = true; playback.pause();
  audio.src = "audio.mp3?t=" + Date.now();
  try { await audio.play(); } catch (error) { if (error.name === "NotAllowedError") say("Press play below to hear it."); }
  draw();
}
audio.addEventListener("pause", () => { if (!audio.ended && !audio.error) { wantsAudio = false; draw(); } });
audio.addEventListener("play", () => { wantsAudio = true; playback.pause(); draw(); });
playback.addEventListener("play", () => { if (wantsAudio) stopAudio(); });

// ---- Changing what everyone hears ----
// Answers what to send along, or null if the person changed their mind. Asks only when it takes something away from somebody.
async function interrupt(what) {
  const now = state = await api("api/status"), others = now.listeners - (wantsAudio && !audio.paused ? 1 : 0), stops = [];
  if (live()) {
    if (others > 0) stops.push(others === 1 ? "Someone else is listening now." : others + " others are listening now.");
    if (now.recording) stops.push("The recording that is running ends and is saved.");
    if (now.scanner) stops.push("The scan of saved stations ends.");
  }
  if (now.status === "scanning") stops.push("The search for signals ends.");
  if (now.lora) {
    const about = {title: "Stop LoRa listening?", yes: "Use the radio", about: "The receiver is listening for LoRa messages now.", why: "The receiver does one job at a time. LoRa listening pauses until the radio is turned off."};
    if (!await (admin() && window.kitHoldFirst ? window.kitHoldFirst("radio", about) : ask(about))) return null;
  } else if (stops.length && !await ask({title: what, about: stops.join("\n"), yes: "Continue", why: "The kit has one receiver, so everyone hears the same station."})) return null;
  return {confirm_interrupt: true, expected_settings: now.settings};
}
async function play(settings) {
  const now = await interrupt("Change the station for everyone?");
  if (!now) return;
  const from = state?.settings?.frequency;
  state = await api("api/tune", {...settings, ...now});
  draft = false; fill(state.settings); await openAudio();
  try { window.kitBar?.antenna?.(settings.frequency, from); } catch {}
}
function chosen() {
  const width = $("bandwidth").value;
  return {frequency: Math.round(Number($("frequency").value) * 1e6), mode: $("mode").value, gain: $("gain-mode").value === "auto" ? "auto" : Number($("gain").value), squelch: Number($("squelch").value), ppm: Number($("ppm").value),
    bandwidth: width === "default" ? width : width === "custom" ? Math.round(Number($("custom").value) * 1000) : Number(width)};
}
function widths() {
  const wide = $("mode").value === "wbfm";
  for (const o of $("bandwidth").options) if (o.dataset.group) o.hidden = o.disabled = (o.dataset.group === "wide") !== wide;
  if ($("bandwidth").selectedOptions[0]?.disabled) $("bandwidth").value = "default";
  $("custom-label").hidden = $("bandwidth").value !== "custom"; $("gain-label").hidden = $("gain-mode").value === "auto"; $("squelch").disabled = wide;
}
function fill(s, frequency = true) {
  if (!s) return;
  if (frequency) $("frequency").value = String(Number((s.frequency / 1e6).toFixed(6)));
  $("mode").value = s.mode; widths();
  const offered = [...$("bandwidth").options].some(o => o.value === String(s.bandwidth) && !o.disabled);
  $("bandwidth").value = offered ? String(s.bandwidth) : "custom"; if (!offered) $("custom").value = s.bandwidth / 1000;
  $("gain-mode").value = s.gain === "auto" ? "auto" : "manual"; if (s.gain !== "auto") $("gain").value = s.gain;
  $("squelch").value = s.squelch; $("ppm").value = s.ppm; widths();
}
const touched = () => { draft = true; widths(); draw(); };
for (const id of ["frequency", "mode", "bandwidth", "custom", "gain-mode", "gain", "squelch", "ppm"]) $(id).addEventListener("input", touched);
const tuneChosen = () => { if (!$("tune-form").reportValidity()) return; for (const f of document.querySelectorAll("#settings input")) if (!f.checkValidity()) { show("settings"); f.reportValidity(); return; } act(() => play(chosen())); };
$("tune-form").onsubmit = e => { e.preventDefault(); tuneChosen(); };
$("apply").onclick = tuneChosen;
function step(way) {                                                   // As far apart as stations usually are there
  const now = Number($("frequency").value) * 1e6, mode = $("mode").value, by = mode === "wbfm" ? 200000 : mode === "am" ? now < 30e6 ? 5000 : 25000 : mode === "fm" ? WEATHER(now) ? 25000 : 12500 : 500;
  const base = mode === "wbfm" ? 100000 : 0, next = (Math.round((now - base) / by) + way) * by + base;
  $("frequency").value = String(Number((Math.min(1766e6, Math.max(.5e6, next)) / 1e6).toFixed(6))); touched();
  if (state?.status === "listening" && may()) { clearTimeout(step.soon); step.soon = setTimeout(tuneChosen, 700); }      // After the last press
}
$("down").onclick = () => step(-1); $("up").onclick = () => step(1);
$("listen").onclick = () => wantsAudio && live() ? stopAudio() : live() ? openAudio() : act(() => play(chosen()));
$("stop").onclick = async () => {                                      // Never waits for anything else on this page
  const others = (state?.listeners || 0) - (wantsAudio && !audio.paused ? 1 : 0);
  if ((others > 0 || state?.recording) && !await ask({title: "Turn the receiver off?", about: [others > 0 ? "Others are listening now." : "", state?.recording ? "The recording that is running ends and is saved." : ""].filter(Boolean).join("\n"), yes: "Turn off", why: "This stops the radio for everyone."})) return;
  say(""); stopAudio();
  try { state = await api("api/stop", {}); } catch (error) { say(error.message, true); }
  draw();
};
$("record").onclick = () => act(async () => {
  if (!state.recording) { await api("api/record/start", {}); return; }
  const name = state.recording; await api("api/record/stop", {}); await loadFiles();
  const made = files.find(f => f.name === name), title = made && !made.named ? await askName("Name this recording", made.title) : "";
  if (title) showFiles(await api("api/recordings/rename", {name, title}));
  say("Saved under Recordings.");
});
$("save-station").onclick = () => act(async () => {
  const s = chosen(), name = await askName("Save " + mhz(s.frequency), nameOf(s));
  if (!name) return;
  await api("api/channels", {name, settings: s}); await loadStations(); say("“" + name + "” is saved.");
});

// ---- Stations ----
async function loadStations(list) { stations = list || await api("api/channels"); drawStations(); drawTicks(); }
function drawStations() {
  const change = (c, body, path = "") => act(async () => { await api("api/channels" + path, {id: c.id, ...body}); await loadStations(); });
  $("station-list").replaceChildren(...stations.length ? stations.map(c => {
    const box = el("div", "", "tile"), b = button("", () => act(() => play(c.settings)), live() && near(c.settings, state.settings) ? "now-on" : "");
    b.append(el("span", c.name), el("small", mhz(c.settings.frequency) + " · " + MODES[c.settings.mode])); b.disabled = busy || !may(); box.append(b);
    if (editing && admin()) {
      const row = el("div", "", "row"), tool = (text, label, press) => { const t = button(text, press); t.setAttribute("aria-label", label + " " + c.name); t.disabled = busy; row.append(t); };
      tool("▲", "Move up", () => change(c, {by: -1}, "/move")); tool("▼", "Move down", () => change(c, {by: 1}, "/move"));
      tool("Rename", "Rename", async () => { const name = await askName("Rename this station", c.name); if (name) change(c, {name, settings: c.settings}); });
      tool("Delete", "Delete", async () => { if (await ask({title: "Delete “" + c.name + "”?", yes: "Delete", why: "It disappears for everyone who uses this kit."})) change(c, {}, "/delete"); });
      box.append(row);
    }
    return box;
  }) : [el("p", "No saved stations yet. Tune to one and select Save station.", "muted")]);
}
$("edit-stations").onclick = () => { editing = !editing; draw(); drawStations(); };

// ---- Scan ----
const unticked = () => { try { return new Set(JSON.parse(localStorage.getItem("kit-radio-skip")) || stations.filter(c => WEATHER(c.settings.frequency)).map(c => c.id)); } catch { return new Set(); } };
function drawTicks() {
  const off = unticked();
  $("scan-list").replaceChildren(...stations.length ? stations.map(c => {
    const label = el("label"), box = el("input"); box.type = "checkbox"; box.value = c.id; box.checked = !off.has(c.id);
    box.onchange = () => { try { localStorage.setItem("kit-radio-skip", JSON.stringify([...$("scan-list").querySelectorAll("input:not(:checked)")].map(b => b.value))); } catch {} };
    label.append(box, el("span", c.name)); return label;
  }) : [el("p", "Save some stations first.", "muted")]);
}
$("scan-form").onsubmit = e => { e.preventDefault(); act(async () => {
  const ids = [...$("scan-list").querySelectorAll("input:checked")].map(b => b.value);
  if (!ids.length) throw new Error("Tick at least one station.");
  const now = await interrupt("Start scanning?"); if (!now) return;
  state = await api("api/scanner", {...now, stations: ids, stay: Number($("scan-stayfor").value), sensitivity: $("scan-level").value}); await openAudio();
}); };
$("scan-stay").onclick = () => act(() => api("api/scanner/stay", {})); $("scan-skip").onclick = () => act(() => api("api/scanner/skip", {})); $("scan-stop").onclick = () => $("stop").onclick();
async function look(low, high) {
  const now = await interrupt("Look for signals?"); if (!now) return;
  $("low").value = low; $("high").value = high; $("sweep").hidden = true;
  state = await api("api/sweep", {...now, low: low * 1e6, high: high * 1e6}); if (wantsAudio) stopAudio();
}
$("bands").append(...BANDS.map(([name, low, high]) => button(name, () => act(() => look(low, high)))));
$("band-form").onsubmit = e => { e.preventDefault(); act(() => look(Number($("low").value), Number($("high").value))); };
const modeAt = hz => hz >= 87.5e6 && hz <= 108.1e6 ? "wbfm" : hz < 30e6 || hz >= 108.1e6 && hz <= 137e6 ? "am" : "fm";
const plain = hz => ({frequency: Math.round(hz), mode: modeAt(hz), gain: "auto", squelch: 0, ppm: state?.settings?.ppm || 0, bandwidth: "default"});
const tidy = hz => { const by = hz >= 87.5e6 && hz <= 108.1e6 ? 100000 : 2500; return Math.round(hz / by) * by; };
let sweep = null;
async function loadSweep() {
  sweep = await api("api/sweep"); $("sweep").hidden = !sweep.points;
  if (!sweep.points) return;
  const c = $("plot"), g = c.getContext("2d"), levels = sweep.points.map(p => p[1]), low = Math.min(...levels) - 2, high = Math.max(...levels, low + 25) + 3;
  g.clearRect(0, 0, c.width, c.height); g.beginPath(); g.strokeStyle = getComputedStyle(document.body).getPropertyValue("--accent"); g.lineWidth = 1.5;
  sweep.points.forEach(([hz, db], i) => { const x = (hz - sweep.low) / (sweep.high - sweep.low) * c.width, y = c.height - (db - low) / (high - low) * c.height; i ? g.lineTo(x, y) : g.moveTo(x, y); }); g.stroke();
  $("plot-low").textContent = mhz(sweep.low); $("plot-high").textContent = mhz(sweep.high); $("plot-at").textContent = when(sweep.at);
  $("peaks").replaceChildren(...sweep.peaks.length ? sweep.peaks.map(([hz, above]) => { const s = plain(tidy(hz)), b = button("", () => act(() => play(s))); b.append(el("span", nameOf(s) || mhz(s.frequency)), el("small", (nameOf(s) ? mhz(s.frequency) + " · " : "") + word(above).toLowerCase())); b.disabled = busy || !may(); return b; }) : [el("p", "Nothing stood out. Stations that only talk now and then may have been quiet.", "muted")]);
}
$("plot").onclick = e => { if (may() && sweep?.points) act(() => play(plain(tidy(sweep.low + e.offsetX / $("plot").clientWidth * (sweep.high - sweep.low))))); };

// ---- Waterfall: only while it can be seen ----
let row = 0, shownBand = "", paused = false, fetching = false, floor = null;
const fall = $("fall"), trace = $("trace"), paint = fall.getContext("2d", {willReadFrequently: false}), lines = trace.getContext("2d");
const colors = Array.from({length: 256}, (_, i) => { const t = i / 255, mix = (a, b, f) => a.map((v, k) => v + (b[k] - v) * f), stops = [[6, 14, 24], [14, 62, 110], [60, 180, 220], [250, 220, 120], [255, 255, 245]], at = Math.min(3.999, t * 4); return mix(stops[Math.floor(at)], stops[Math.floor(at) + 1], at % 1); });
const ofLora = () => state?.status === "idle" && !!state.lora;      // The receiver is listening for LoRa, and shows what it hears meanwhile
async function water() {
  if (fetching || paused || document.hidden || tab !== "waterfall" || !["listening", "watching"].includes(state?.status) && !ofLora()) return;
  fetching = true;
  try {
    const answer = await fetch(`api/waterfall?after=${row}&span=${ofLora() ? 0 : $("span").value}&bins=${fall.width}`, {cache: "no-store", signal: AbortSignal.timeout(8000)}); if (!answer.ok) return;
    const data = new DataView(await answer.arrayBuffer()), count = data.getUint16(4, true), bins = data.getUint16(6, true), image = paint.createImageData(bins, 1);
    row = data.getUint32(0, true);
    for (let i = 0, at = 8; i < count; i++, at += 8 + bins) {
      const low = data.getUint32(at, true), wide = data.getUint32(at + 4, true), points = new Uint8Array(data.buffer, at + 8, bins), middle = Uint8Array.from(points).sort()[bins >> 1];
      if (shownBand !== low + "/" + wide) { shownBand = low + "/" + wide; floor = null; paint.clearRect(0, 0, fall.width, fall.height); $("scale-low").textContent = mhz(low); $("scale-mid").textContent = mhz(Math.round((low + wide / 2) / 100) * 100); $("scale-high").textContent = mhz(low + wide); }
      floor = floor === null ? middle : floor * .9 + middle * .1;
      for (let k = 0; k < bins; k++) { const c = colors[Math.max(0, Math.min(255, Math.round((points[k] - floor + 8) * 3)))]; image.data.set([c[0], c[1], c[2], 255], k * 4); }
      paint.drawImage(fall, 0, 0, fall.width, fall.height - 1, 0, 1, fall.width, fall.height - 1); paint.putImageData(image, 0, 0);
      if (i === count - 1) { lines.clearRect(0, 0, trace.width, trace.height); lines.beginPath(); lines.strokeStyle = getComputedStyle(document.body).getPropertyValue("--accent"); points.forEach((v, k) => lines.lineTo(k, trace.height - 8 - Math.max(0, v - floor + 8) * .8)); lines.stroke(); }
    }
  } catch {} finally { fetching = false; }
}
setInterval(water, 600);
$("pause").onclick = () => { paused = !paused; $("pause").textContent = paused ? "Go on" : "Pause"; };
$("span").onchange = () => { row = Math.max(0, row - 40); shownBand = ""; };
fall.onclick = trace.onclick = e => { const [low, wide] = shownBand.split("/").map(Number); if (wide && may() && !ofLora()) act(() => play({...state.settings, frequency: Math.round((low + e.offsetX / e.target.clientWidth * wide) / (state.settings.mode === "wbfm" ? 100000 : 2500)) * (state.settings.mode === "wbfm" ? 100000 : 2500)})); };

// ---- Recordings ----
function showFiles(found) { files = found.recordings; drawFiles(); $("recordings-note").textContent = (files.length ? "" : "No recordings yet. Turn on a station and select Record. ") + "Space left: about " + Math.max(0, Math.floor((found.free - 256e6) / 28.8e6)).toLocaleString() + " hours of recording."; }
async function loadFiles() { showFiles(await api("api/recordings")); }
function drawFiles() {
  $("recording-list").replaceChildren(...files.map(f => {
    const item = el("div", "", "item"), row = el("div", "", "row"), url = "recordings/" + encodeURIComponent(f.name), save = el("a", "Download", "button");
    item.append(el("strong", f.title), el("div", [when(f.started), time(f.seconds), f.frequency && f.title !== mhz(f.frequency) ? mhz(f.frequency) : "", (f.bytes < 1e5 ? "under 0.1" : (f.bytes / 1e6).toFixed(1)) + " MB", f.automatic ? "made by the kit" : ""].filter(Boolean).join(" · "), "muted"));
    save.href = url + "?save"; save.setAttribute("download", "");
    if (may()) row.append(button("Play", () => playFile(f.title, f.name)), save);
    if (may() && (!f.named || admin())) row.append(button("Rename", async () => { const title = await askName("Name this recording", f.title); if (title) act(async () => showFiles(await api("api/recordings/rename", {name: f.name, title}))); }));
    if (may() && admin()) row.append(button("Delete", async () => { if (await ask({title: "Delete “" + f.title + "”?", yes: "Delete", why: "The recording is gone for good, for everyone."})) act(async () => showFiles(await api("api/recordings/delete", {name: f.name, confirm: true}))); }));
    item.append(row); return item;
  }));
  if (files.length && !may()) $("recording-list").prepend(el("p", "Recordings are kept for those who may use the radio controls.", "muted"));
}
function playFile(title, name) { show("recordings"); $("playing").hidden = false; $("playing-name").textContent = title; playback.src = "recordings/" + encodeURIComponent(name); playback.play().catch(() => {}); $("playing").scrollIntoView({block: "nearest"}); }

// ---- Weather ----
async function loadAlerts(found) {
  found ||= await api("api/alerts"); alertsSeen = Math.max(0, ...found.alerts.map(a => a.id));
  const now = Date.now() / 1000;
  $("alerts").replaceChildren(...found.alerts.length ? found.alerts.toReversed().slice(0, 20).map(a => {
    const old = a.until < now, item = el("div", "", "item " + a.level + (old ? " old" : ""));
    item.append(el("strong", a.name), el("div", a.where), el("div", "Heard " + when(a.at) + (a.level === "test" ? "" : old ? " · over" : " · until " + when(a.until)), "muted"));
    if (a.recording && may()) { const row = el("div", "", "row"); row.append(button("Hear the message", () => playFile(a.name, a.recording))); item.append(row); }
    return item;
  }) : [el("p", "No alerts heard yet. A weekly test usually comes midweek, and shows that it works.", "muted")]);
  const c = found.choices; $("watch").checked = c.watch; $("watches").checked = c.watches; $("weather-station").value = c.frequency || "";
  if (document.activeElement !== $("places")) $("places").value = c.places.map(p => p.code + " " + p.name).join("\n");
}
const choose = body => act(async () => { try { await loadAlerts(await api("api/weather", body)); } catch (error) { await loadAlerts(); throw error; } });
$("watch").onchange = () => choose({watch: $("watch").checked}); $("watches").onchange = () => choose({watches: $("watches").checked}); $("weather-station").onchange = () => { if ($("weather-station").value) choose({frequency: Number($("weather-station").value)}); };
$("places-form").onsubmit = e => { e.preventDefault(); choose({places: $("places").value.split("\n").map(l => l.trim()).filter(Boolean).map(l => { const [, code, name] = l.match(/^(\S+)\s*(.*)$/); return {code, name}; })}).then(() => { if (!$("message").textContent) say("Places saved."); }); };
$("weather-test").onclick = () => act(async () => { await loadAlerts(await api("api/weather/test", {})); say("A test alert is on its way to the kit’s screen, and to phones that get these alerts."); });
let finding = null;                                                    // What to do with the strongest station: play it, or choose it for alerts
const WEAK = " It is weak, so the kit may miss alerts. Try another spot, or move the antenna.";
const find = listen => act(async () => { const now = await interrupt("Look for weather radio?"); if (!now) return; if (wantsAudio) stopAudio(); finding = {listen, at: state.found?.at}; if (listen) { audio.src = ""; } state = await api("api/weather/find", {...now, listen}); });
$("weather-listen").onclick = () => find(true); $("weather-find").onclick = () => find(false);

// ---- Settings ----
$("reset").onclick = () => { $("bandwidth").value = "default"; $("gain-mode").value = "auto"; $("squelch").value = 0; $("ppm").value = 0; touched(); };
$("squelch-set").onclick = () => { $("squelch").value = Math.min(32768, Math.ceil(state.squelch.power * 1.4) + 1); touched(); say("Filled in. Select Tune with these to use it."); };
async function loadTypes(list) {
  types = list || await api("api/signal-types");
  $("types").replaceChildren(...types.map(t => button(t.name, () => { fill({...chosen(), ...t.settings}, false); touched(); say("Settings for " + t.name + " filled in."); })));
}
$("save-type").onclick = () => act(async () => { const name = await askName("Name this signal type"); if (name) { const {frequency, ...settings} = chosen(); await loadTypes(await api("api/signal-types", {name, settings})); } });
$("edit-types").onclick = () => act(async () => { const name = await askName("Delete a signal type", "", "Its name"); if (!name) return; const t = types.find(t => t.name.toLowerCase() === name.toLowerCase()); if (!t) throw new Error("There is no type with that name."); await loadTypes(await api("api/signal-types/delete", {id: t.id})); });
for (const [id, level] of [["admin-lock", "accounts"], ["admin-unlock", "everyone"]]) $(id).onclick = () => act(async () => { if (await window.kitControl("radio", level)) say(level === "everyone" ? "Everyone can use the controls now." : "The controls are kept for accounts and the kit’s own screen. Everyone can still listen."); });
$("admin-hold").onclick = () => act(async () => { if (await window.kitOverride("radio")) say("The override is on. Nobody else can change the radio until it ends."); });

// ---- Tabs ----
const tabs = [...document.querySelectorAll("[data-tab]")];
function show(name, focus = false) {
  tab = name;
  for (const t of tabs) { const on = t.dataset.tab === name; t.setAttribute("aria-selected", String(on)); t.tabIndex = on ? 0 : -1; $(t.dataset.tab).hidden = !on; if (on) { if (focus) t.focus(); t.parentNode.scrollLeft = t.offsetLeft - t.parentNode.clientWidth / 2 + t.clientWidth / 2; } }
  const load = {recordings: loadFiles, weather: loadAlerts, scan: loadSweep}[name];
  load?.().catch(error => say(error.message, true)); draw();
}
tabs.forEach((t, i) => { t.onclick = () => { show(t.dataset.tab); history.replaceState(null, "", "#" + t.dataset.tab); }; t.onkeydown = e => { const to = {ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1}[e.key]; if (to !== undefined) { e.preventDefault(); show(tabs[(to + tabs.length) % tabs.length].dataset.tab, true); } }; });
const fromAddress = () => show(tabs.some(t => t.dataset.tab === location.hash.slice(1)) ? location.hash.slice(1) : "stations");
addEventListener("hashchange", fromAddress);

// ---- What is going on ----
const word = db => db === null || db === undefined ? "" : db < 6 ? "No signal" : db < 12 ? "Weak" : db < 22 ? "Good" : "Strong";
let drawnStations = "";
function draw() {
  if (!state) return;
  const s = state.settings, on = live(), a = state.access, can = may(), manage = admin(), hearing = wantsAudio && on;
  $("status").textContent = {idle: state.lora ? "Listening for LoRa" : "Off", starting: "Starting", listening: state.scanner ? "Scan: on a station" : "On", seeking: "Scanning", scanning: "Looking for signals", watching: "Waiting for alerts"}[state.status] || state.status;
  const title = state.status === "seeking" ? "Scanning stations…" : state.status === "scanning" ? (state.sweep?.what === "weather" ? "Finding weather radio…" : "Looking for signals…") : state.status === "watching" ? "Waiting for weather alerts" : on && s ? nameOf(s) || mhz(s.frequency) : state.lora ? "Listening for LoRa messages" : "The receiver is off";
  $("now-name").textContent = title;
  $("now-about").textContent = on && state.status !== "seeking" ? mhz(s.frequency) + " · " + MODES[s.mode] + (state.listeners > 1 ? " · " + state.listeners + " listening" : "") : state.lora === "locked" ? "An admin keeps the receiver on LoRa listening." : state.lora ? "That pauses while the radio is on." : state.status === "watching" ? "Turn on any station when you like." : "";
  const level = state.status === "listening" || state.status === "watching" ? state.signal : null, lit = level === null ? 0 : Math.max(0, Math.min(8, Math.round((level - 3) / 4)));
  [...$("meter").querySelectorAll("i")].forEach((bar, i) => bar.classList.toggle("lit", i < lit)); $("meter-word").textContent = word(level);
  $("meter").setAttribute("aria-valuenow", String(Math.max(0, Math.min(40, Math.round(level || 0))))); $("meter").setAttribute("aria-valuetext", word(level) || "Off");
  $("listen").textContent = hearing ? "Mute here" : on ? "Listen here" : "Listen"; $("listen").className = hearing ? "" : "primary"; $("listen").disabled = busy || !on && !can;
  $("stop").disabled = !can || ["idle", "watching"].includes(state.status);
  for (const id of ["tune", "apply", "down", "up", "save-station", "save-type", "edit-types", "scan-start", "band-start", "weather-listen", "weather-find", "scan-stay", "scan-skip", "admin-lock", "admin-unlock", "admin-hold", "weather-test"]) $(id).disabled = busy || !can && !id.startsWith("admin");
  for (const b of [...$("bands").children, ...$("peaks").querySelectorAll("button")]) b.disabled = busy || !can;
  $("record").disabled = busy || !can || state.status !== "listening" || Boolean(state.scanner); $("record").textContent = state.recording ? "End recording " + time(state.recording_seconds) : "Record"; $("record").classList.toggle("on", Boolean(state.recording));
  $("edit-stations").hidden = !manage || !stations.length; $("edit-stations").textContent = editing ? "Done" : "Edit the list"; $("save-type").hidden = $("edit-types").hidden = $("weather-admin").hidden = !manage;
  const scan = state.scanner; $("scan-now").hidden = !scan; $("scan-form").hidden = Boolean(scan); $("scan-stay").disabled = $("scan-skip").disabled = busy || !can || !scan?.on; $("scan-stop").disabled = !can;
  $("scan-note").textContent = scan ? scan.on ? "On " + scan.on.name + ". It goes on when the station is quiet." : "Listening for a signal on " + scan.count + (scan.count === 1 ? " station." : " stations.") : "Steps through the stations you tick, and stops on one while someone is talking.";
  $("sweep-bar").hidden = state.status !== "scanning"; $("sweep-bar").value = state.sweep?.part || 0;
  const w = state.weather; $("weather-state").textContent = w.hearing ? "The kit is on the weather station now and notices alerts." : w.watch ? state.lora ? "Alerts are on, but LoRa listening has the receiver. They start when that is turned off." : "Alerts are on. The kit goes back to the weather station when the receiver is free." : "The kit notices alerts only while weather radio is playing.";
  $("squelch-note").textContent = $("mode").value === "wbfm" ? "Broadcast FM has no squelch." : "Squelch mutes the noise between calls." + (state.squelch ? " Level now: " + state.squelch.power + (state.squelch.threshold ? ", muted below " + state.squelch.threshold + "." : ".") : ""); $("squelch-set").disabled = !state.squelch || $("mode").value === "wbfm";
  $("span").parentElement.hidden = ofLora(); fall.classList.toggle("still", !can || ofLora());
  $("fall-note").textContent = ["listening", "watching"].includes(state.status) ? can ? "Select a bright line to tune to it." : "" : ofLora() ? "This is what the receiver hears while it listens for LoRa messages. They look like bright stripes in the middle, also those the kit cannot read. Weak ones can be read without showing here." + (can ? " To look at other frequencies, turn on a station. LoRa listening pauses meanwhile." : "") : "Turn on a station to see the signals around it.";
  $("lock-state").textContent = {everyone: "Open to everyone", accounts: "Kept for accounts", admins: "Kept for radio admins", held: "In critical use"}[a.level] || "Locked";
  $("lock-description").textContent = {everyone: "Anyone on the kit can change the station and record. No account is needed.", accounts: "People with an account, and the kit’s own screen, can change the station and record. Everyone can listen.", held: "An admin is using the receiver for a critical service. When that ends, the controls are as they were before."}[a.level] || "Only admins who manage the radio can change the station and record. Everyone can listen.";
  $("lock-actions").hidden = $("lock-more").hidden = !manage; $("admin-lock").hidden = a.locked; $("admin-unlock").hidden = !a.locked || a.held; $("admin-hold").hidden = a.held;
  if (!can && !$("message").textContent) { say(a.held ? "An admin is using the receiver for a critical service. You can still listen." : "The controls are kept for some accounts. You can still listen. "); if (!a.held && !a.account) { const sign = el("a", "Sign in"); sign.href = "/login/?next=/radio/"; $("message").append(sign); } draw.locked = true; }
  else if (can && draw.locked) { draw.locked = false; say(""); }
  const key = JSON.stringify([on, s, busy, can, manage, editing, stations]); if (key !== drawnStations) { drawnStations = key; drawStations(); if (tab === "recordings") drawFiles(); }
}
let lastError = "", lastNotice = "";
async function refresh() {
  try {
    const now = await api("api/status"); state = now;
    if (offline) { offline = false; say(""); }
    if (!draft && !busy && document.activeElement !== $("frequency")) fill(now.settings);
    if (!busy) {
      if (now.error !== lastError) { lastError = now.error; if (now.error) say(now.error, true); }
      if (now.record_notice !== lastNotice) { lastNotice = now.record_notice; if (lastNotice) say(lastNotice); }
    }
    if (finding && now.status !== "scanning") {
      const {listen, at} = finding; finding = null;
      if (now.found && now.found.at !== at && !now.error) { if (listen) { openAudio(); if (now.found.weak) say("Found " + mhz(now.found.stations[0].frequency) + "." + WEAK); } else await api("api/weather", {frequency: now.found.stations[0].frequency}).then(loadAlerts).then(() => say("Clearest here: " + mhz(now.found.stations[0].frequency) + "." + (now.found.weak ? WEAK : ""))); }
    } else if (wantsAudio && !busy && live() && (audio.ended || audio.error)) openAudio();
    if (now.weather.last !== alertsSeen && tab === "weather") await loadAlerts();
    if (now.swept !== sweptAt) { sweptAt = now.swept; if (tab === "scan") await loadSweep(); }
    draw();
  } catch (error) { offline = true; say(error.message, true); }
}
(async () => {
  await refresh(); fromAddress();
  await Promise.all([loadStations(), loadTypes()]).catch(error => say(error.message, true)); draw();
  const again = async () => { if (!document.hidden || wantsAudio) await refresh(); setTimeout(again, document.hidden ? 5000 : state && ["scanning", "seeking", "starting"].includes(state.status) ? 700 : 1500); };
  setTimeout(again, 1500); document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
})();
