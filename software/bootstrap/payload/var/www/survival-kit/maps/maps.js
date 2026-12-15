const base = new URL(".", location.href);
maplibregl.addProtocol("pmtiles", new pmtiles.Protocol().tile);
const world = !window.kitRegion;
const localArea = window.kitRegion;
const source = "basemap";
if (world) document.querySelector("#coverage-title").textContent = "Worldwide offline map";
const map = new maplibregl.Map({
  container: "map", center: localArea ? [(localArea.bbox[0]+localArea.bbox[2])/2,(localArea.bbox[1]+localArea.bbox[3])/2] : window.kitMapCenter, zoom: world ? 4 : 6,
  style: {version: 8, glyphs: base.href + "fonts/{fontstack}/{range}.pbf",
    sources: {[source]: {type: "vector", url: "pmtiles://" + new URL(localArea ? "regions/"+localArea.id+"/map.pmtiles" : "world.pmtiles", base),
      attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a> · Protomaps'}},
    layers: [
      {id: "background", type: "background", paint: {"background-color": "#faf6e9"}},
      {id: "land", type: "fill", source, "source-layer": "landcover", paint: {"fill-color": "#b8cfac", "fill-opacity": .48}},
      {id: "water", type: "fill", source, "source-layer": "water", paint: {"fill-color": "#8ec6e1"}},
      {id: "waterways", type: "line", source, "source-layer": "water", paint: {"line-color": "#8ec6e1"}},
      {id: "boundary", type: "line", source, "source-layer": "boundaries", paint: {"line-color": "#7b758b", "line-dasharray": [3,2]}},
      {id: "roads", type: "line", source, "source-layer": "roads",
        paint: {"line-color": ["match",["get","pmap:kind"],"highway","#df8c4f","major_road","#cb9e62","path","#8b7959","#c3b5a3"],
        "line-width": ["interpolate",["linear"],["zoom"],6,0.65,15,3]}},
      {id: "road-names", type: "symbol", source, "source-layer": "roads", minzoom: 12,
        layout: {"symbol-placement":"line","text-field":["coalesce",["get","name"],["get","ref"],""],"text-font":["Noto Sans Regular"],"text-size":11},
        paint: {"text-halo-color":"#fff","text-halo-width":1.5}},
      {id: "places", type: "symbol", source, "source-layer": "places",
        layout: {"text-field":["coalesce",["get","name"],""],"text-font":["Noto Sans Regular"],"text-size":13},
        paint: {"text-color":"#26343a","text-halo-color":"#fff","text-halo-width":1.5}}
    ]}
});
if (localArea) map.fitBounds([[localArea.bbox[0],localArea.bbox[1]],[localArea.bbox[2],localArea.bbox[3]]], {padding:30,animate:false});
map.addControl(new maplibregl.NavigationControl());
map.addControl(new maplibregl.ScaleControl());
const marker = new maplibregl.Marker({color:"#c02740"});
const status = document.querySelector("#status");
const locate = document.querySelector("#locate");
let position;
locate.onclick = () => map.flyTo({center: position, zoom: Math.max(map.getZoom(), 12)});
async function updateGPS() {
  try {
    const response = await fetch("position.json", {cache:"no-store"});
    if (!response.ok) throw new Error("GPS service unavailable");
    const fix = await response.json();
    if (!Number.isFinite(fix.lat) || !Number.isFinite(fix.lon)) {
      status.textContent = "Waiting for a satellite fix";
      marker.remove();
      locate.disabled = true;
      return;
    }
    position = [fix.lon, fix.lat];
    marker.setLngLat(position).addTo(map);
    status.textContent = "Kit GPS · " + fix.lat.toFixed(5) + ", " + fix.lon.toFixed(5);
    locate.disabled = false;
  } catch {
    status.textContent = "GPS service unavailable";
    marker.remove();
    locate.disabled = true;
  } finally {
    setTimeout(updateGPS, 3000);
  }
}
updateGPS();
