const waypointPanel = document.querySelector("#waypoint-tools");
const waypointMessage = document.querySelector("#waypoint-message");
const waypointList = document.querySelector("#waypoint-list");
const waypointKey = "survival-kit-waypoints-v1";
const waypointMarkers = [];
const addWaypoint = document.querySelector("#waypoint-add");
let pickWaypoint = false;
function validPoint(point) {
  return typeof point?.name === "string" && point.name.trim().length > 0 && point.name.length <= 80 &&
    Number.isFinite(point.lon) && Math.abs(point.lon) <= 180 && Number.isFinite(point.lat) && Math.abs(point.lat) <= 90;
}
let waypoints = [];
try {
  const saved = JSON.parse(localStorage.getItem(waypointKey) ?? "[]");
  if (Array.isArray(saved)) waypoints = saved.filter(validPoint).slice(0,100);
} catch {}
function refreshWaypoints() {
  for (const marker of waypointMarkers.splice(0)) marker.remove();
  waypointList.replaceChildren();
  waypoints.forEach((point,index) => {
    const popup = new maplibregl.Popup({offset:20}).setText(point.name);
    waypointMarkers.push(new maplibregl.Marker({color:"#168765"}).setLngLat([point.lon,point.lat]).setPopup(popup).addTo(map));
    const row = document.createElement("li");
    const go = document.createElement("button");
    go.textContent = point.name;
    go.onclick = () => map.flyTo({center:[point.lon,point.lat],zoom:Math.max(map.getZoom(),12)});
    const remove = document.createElement("button");
    remove.textContent = "Remove";
    remove.setAttribute("aria-label","Remove " + point.name);
    remove.onclick = () => { waypoints.splice(index,1); saveWaypoints(); };
    row.append(go, " ", remove);
    waypointList.append(row);
  });
}
function saveWaypoints() {
  try {
    localStorage.setItem(waypointKey,JSON.stringify(waypoints));
    waypointMessage.textContent = "Saved in this browser.";
  } catch {
    waypointMessage.textContent = "Browser storage unavailable. Export GPX to keep changes.";
  }
  refreshWaypoints();
}
addWaypoint.onclick = () => {
  pickWaypoint = !pickWaypoint;
  addWaypoint.textContent = pickWaypoint ? "Cancel placement" : "Add on map";
  map.getCanvas().style.cursor = pickWaypoint ? "crosshair" : "";
  waypointMessage.textContent = pickWaypoint ? "Select a location on the map." : "";
};
function storePoint(lon,lat) {
  if (waypoints.length >= 100) {
    waypointMessage.textContent = "Maximum 100 waypoints. Export or remove some first.";
    return;
  }
  const name = window.prompt("Waypoint name", "Waypoint " + (waypoints.length + 1));
  if (!name?.trim()) return;
  const point = {name:name.trim().slice(0,80),lon,lat};
  if (!validPoint(point)) return;
  waypoints.push(point);
  saveWaypoints();
}
map.on("click", event => {
  if (!pickWaypoint) return;
  addWaypoint.click();
  const location = event.lngLat.wrap();
  storePoint(location.lng,location.lat);
});
document.querySelector("#waypoint-gps").onclick = async () => {
  try {
    const result = await fetch("position.json",{cache:"no-store",signal:AbortSignal.timeout(4000)});
    if (!result.ok) throw new Error();
    const fix = await result.json();
    if (!Number.isFinite(fix.lat) || !Number.isFinite(fix.lon)) throw new Error();
    storePoint(fix.lon,fix.lat);
  } catch {
    waypointMessage.textContent = "A live kit position is unavailable.";
  }
};
const ns = "http://www.topografix.com/GPX/1/1";
document.querySelector("#waypoint-export").onclick = () => {
  if (!waypoints.length) { waypointMessage.textContent = "Add a waypoint first."; return; }
  const xml = document.implementation.createDocument(ns,"gpx");
  xml.documentElement.setAttribute("version","1.1");
  xml.documentElement.setAttribute("creator","Survival Kit");
  for (const point of waypoints) {
    const item = xml.createElementNS(ns,"wpt");
    item.setAttribute("lat",point.lat);
    item.setAttribute("lon",point.lon);
    const name = xml.createElementNS(ns,"name");
    name.textContent = point.name;
    item.append(name);
    xml.documentElement.append(item);
  }
  const url = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(xml)],{type:"application/gpx+xml"}));
  const link = document.createElement("a");
  link.href = url;
  link.download = "survival-kit-waypoints.gpx";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};
document.querySelector("#waypoint-import").onchange = async event => {
  const file = event.target.files[0];
  event.target.value = "";
  if (!file) return;
  try {
    if (file.size > 2_000_000) throw new Error("Choose a GPX file smaller than 2 MB.");
    const text = await file.text();
    if (/<!DOCTYPE/i.test(text)) throw new Error("Unsupported GPX document type.");
    const xml = new DOMParser().parseFromString(text,"application/xml");
    if (xml.documentElement.localName !== "gpx") throw new Error("This file is not valid GPX.");
    const points = Array.from(xml.getElementsByTagNameNS("*","wpt"), (item,index) => ({
      name:(item.getElementsByTagNameNS("*","name")[0]?.textContent?.trim() || "Imported " + (index + 1)).slice(0,80),
      lat:Number.parseFloat(item.getAttribute("lat")),lon:Number.parseFloat(item.getAttribute("lon"))
    })).filter(validPoint);
    const room = 100 - waypoints.length;
    if (!points.length || room === 0) throw new Error("No waypoints could be added.");
    waypoints.push(...points.slice(0,room));
    saveWaypoints();
    waypointMessage.textContent += " Imported " + Math.min(points.length,room) + " waypoints.";
  } catch (error) {
    waypointMessage.textContent = error.message;
  }
};
if (map.loaded()) refreshWaypoints();
else map.once("load",refreshWaypoints);
