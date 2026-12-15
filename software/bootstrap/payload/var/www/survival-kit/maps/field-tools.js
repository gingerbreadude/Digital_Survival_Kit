const layerOptions = {
  "Terrain shading": ["field-hillshade"],
  "Water": ["water", "waterways"],
  "Vegetation": ["land"],
  "Roads": ["roads", "road-names"],
  "Trails": ["field-trails"],
  "Places": ["places"],
  "Boundaries": ["boundary"],
  "Campgrounds, shelters and drinking water": ["field-pois"]
};
const layerPanel = document.querySelector("#field-layers");

async function initializeFieldLayers() {
  const before = "land";
  const pathKinds = ["in", ["get","pmap:kind"], ["literal",["path","track"]]];
  for (const id of ["roads", "road-names"]) map.setFilter(id, ["!", pathKinds]);
  map.addLayer({id:"field-trails", type:"line", source, "source-layer":"roads", minzoom:10,
    filter:pathKinds,
    paint:{"line-color":"#744b22","line-width":2,"line-dasharray":[2,2]}}, "road-names");
  map.addLayer({id:"field-pois", type:"symbol", source, "source-layer":"pois", minzoom:11,
    filter:["in", ["get","pmap:kind"], ["literal",["camp_site","shelter","drinking_water","alpine_hut","wilderness_hut"]]],
    layout:{"text-field":["coalesce",["get","name"],["get","pmap:kind"]],"text-font":["Noto Sans Regular"],"text-size":12},
    paint:{"text-color":"#215d41","text-halo-color":"#fff","text-halo-width":2}});
  try {
    const terrain = new URL(window.kitRegion ? "regions/"+window.kitRegion.id+"/terrain.pmtiles" : "no-local-terrain.pmtiles", location.href);
    if ((await fetch(terrain, {method:"HEAD"})).ok) {
      map.addSource("field-elevation", {type:"raster-dem", url:"pmtiles://" + terrain.href, tileSize:512,
        encoding:"terrarium", attribution:'© <a href="https://mapterhorn.com/attribution">Mapterhorn</a>'});
      map.addLayer({id:"field-hillshade",type:"hillshade",source:"field-elevation",
        paint:{"hillshade-exaggeration":0.35}}, before);
    }
  } finally {
    for (const [name, ids] of Object.entries(layerOptions)) {
      const layers = ids.filter(id => map.getLayer(id));
      if (!layers.length) continue;
      const label = document.createElement("label");
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.checked = true;
      const apply = () => layers.forEach(id => map.setLayoutProperty(id,"visibility",checkbox.checked ? "visible" : "none"));
      checkbox.onchange = apply;
      label.append(checkbox, " " + name);
      layerPanel.append(label);
    }
  }
}
if (map.loaded()) initializeFieldLayers();
else map.once("load", initializeFieldLayers);

const constellation = document.querySelector("#field-constellation");
const satelliteList = document.querySelector("#field-satellites");
const receiverClock = document.querySelector("#field-utc");
const names = ["GPS","SBAS","Galileo","BeiDou","IMES","QZSS","GLONASS","NavIC"];
let sky = [];
let constellationCounts = [];
let latestFix = {};
function showSky() {
  const sourceNames = new Set(sky.filter(s=>s.used).map(s=>names[s.gnssid] ?? "Unidentified"));
  for (const group of constellationCounts) if(group.used > 0) sourceNames.add(names[group.gnssid] ?? "Unidentified");
  document.querySelector("#fix-source").textContent = latestFix.lat === undefined
    ? "Waiting for a valid receiver fix."
    : (latestFix.mode === 3 ? "3D fix" : "2D fix") + (sourceNames.size ? " · Using " + [...sourceNames].join(" + ") : " · Satellite source details pending");
  const detail = document.querySelector("#satellite-detail");
  detail.replaceChildren();
  const list = document.createElement("ul");
  for(const sat of sky) {
    const name = names[sat.gnssid] ?? "Unidentified";
    if(constellation.value !== "all" && constellation.value !== name) continue;
    const item=document.createElement("li");
    item.textContent=name+" "+(sat.svid ?? sat.PRN ?? "?")+" · "+(sat.used ? "Used in fix" : "Tracked")+
      (Number.isFinite(sat.ss) ? " · "+sat.ss+" dB-Hz" : "");
    list.append(item);
  }
  detail.append(list);
  detail.style.maxHeight="14rem";
  detail.style.overflow="auto";

  const grouped = new Map();
  for (const sat of sky) {
    const name = names[sat.gnssid] ?? "Unidentified";
    if (constellation.value !== "all" && constellation.value !== name) continue;
    const stats = grouped.get(name) ?? {visible:0, used:0};
    stats.visible++;
    if (sat.used) stats.used++;
    grouped.set(name, stats);
  }
  for (const stats of constellationCounts) {
    const name = names[stats.gnssid] ?? "Unidentified";
    if ((constellation.value === "all" || constellation.value === name) && !grouped.has(name)) {
      grouped.set(name, stats);
    }
  }
  satelliteList.textContent = [...grouped].map(([name, stats]) =>
    name + " · " + (stats.used === null ? "usage unavailable" : stats.used + " used") + " / " + stats.visible + " reported"
  ).join(" | ") || "No satellites reported for this view.";
}
for (const name of [...names, "Unidentified"]) constellation.add(new Option(name, name));
constellation.onchange = showSky;
async function updateFieldData() {
  try {
    const response = await fetch("position.json", {cache:"no-store"});
    if (!response.ok) throw new Error();
    const data = await response.json();
    latestFix = data;
    sky = Array.isArray(data.satellites) ? data.satellites : [];
    constellationCounts = Array.isArray(data.constellations) ? data.constellations : [];
    receiverClock.textContent = data.time ? "Receiver UTC " + data.time : "Receiver UTC unavailable";
  } catch {
    sky = [];
    constellationCounts = [];
    latestFix = {};
    receiverClock.textContent = "Receiver UTC unavailable";
  }
  showSky();
  setTimeout(updateFieldData, 2000);
}
updateFieldData();

const timerDisplay = document.querySelector("#field-stopwatch");
const toggle = document.querySelector("#field-toggle");
let started = null;
let elapsed = 0;
function renderTimer() {
  const seconds = Math.floor((elapsed + (started === null ? 0 : performance.now() - started)) / 1000);
  timerDisplay.textContent = [Math.floor(seconds / 3600),Math.floor(seconds / 60) % 60,seconds % 60]
    .map(value => String(value).padStart(2,"0")).join(":");
}
toggle.onclick = () => {
  if (started === null) {
    started = performance.now();
  } else {
    elapsed += performance.now() - started;
    started = null;
  }
  toggle.textContent = started === null ? "Start" : "Pause";
  renderTimer();
};
document.querySelector("#field-reset").onclick = () => {
  elapsed = 0;
  if (started !== null) started = performance.now();
  renderTimer();
};
setInterval(renderTimer, 200);
