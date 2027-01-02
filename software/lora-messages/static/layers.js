// The layers on the offline map: vegetation at every zoom, trails that stand out, and symbols for places outdoors.
// Everything here is already in the downloaded maps. field-tools.js draws the first version, and this replaces parts of it.
(() => {
  "use strict";
  const panel = document.querySelector("#field-layers");
  if (!panel || typeof map === "undefined" || typeof source === "undefined") return;
  const KIND = ["coalesce", ["get", "kind"], ["get", "pmap:kind"], ""], DETAIL = ["coalesce", ["get", "kind_detail"], ""], NAME = ["coalesce", ["get", "name"], ""];
  const among = (what, list) => ["in", what, ["literal", list]], FONT = ["Noto Sans Regular"];
  const GREENS = [      // Shown in the list, in this order
    ["Forest", "#7fae78", ["wood", "forest"]], ["Grass and meadow", "#c5dc9c", ["grassland", "meadow", "grass", "village_green"]], ["Scrub", "#c3bd83", ["scrub", "heath"]],
    ["Wetland", "#8fc4b4", ["wetland"]], ["Farmland", "#ece0b0", ["farmland", "orchard", "vineyard", "farmyard", "allotments"]]];
  const PARKS = ["park", "nature_reserve", "national_park", "protected_area", "recreation_ground", "golf_course", "garden", "dog_park", "cemetery"];
  const GROUND = ["bare_rock", "sand", "beach", "glacier"];
  const STREETSIDE = ["sidewalk", "crossing", "driveway", "corridor"], PATH = ["any", among(KIND, ["path", "track"]), among(DETAIL, ["path", "track", "bridleway"])];
  // Symbols: name, color, drawing (24 x 24), the kinds of places in the map data, and what to call one that has no name
  const SIGNS = {
    camp: ["#2f6b3a", "M12 4 3 20h6l3-6 3 6h6Z", {camp_site: "Campground", caravan_site: "RV campground", camp_pitch: "Campsite"}],
    shelter: ["#8a4b12", "M3 12 12 4l9 8h-3v8h-4v-5h-4v5H6v-8Z", {shelter: "Shelter", alpine_hut: "Mountain hut", wilderness_hut: "Hut", lean_to: "Lean-to"}],
    water: ["#1769aa", "M12 3c4 5 6 8 6 11a6 6 0 0 1-12 0c0-3 2-6 6-11Z", {drinking_water: "Drinking water", water_point: "Water point"}],
    spring: ["#2a8f9e", "M3 8c3-3 6-3 9 0s6 3 9 0v3c-3 3-6 3-9 0s-6-3-9 0Zm0 7c3-3 6-3 9 0s6 3 9 0v3c-3 3-6 3-9 0s-6-3-9 0Z", {spring: "Spring"}],
    trailhead: ["#7a3e9d", "M11 3h2v2h6l3 3-3 3h-6v10h-2v-7H5l-3-2.500L5 9h6Z", {trailhead: "Trailhead"}],
    ranger: ["#a33b2a", "M6 3h2v1h11l-3 4 3 4H8v9H6Z", {ranger_station: "Ranger station"}],
    toilet: ["#4a5a68", "M7 3a2 2 0 1 1 0 4 2 2 0 0 1 0-4Zm10 0a2 2 0 1 1 0 4 2 2 0 0 1 0-4ZM4 8h6v7H9v6H5v-6H4Zm11 0h4l2 8h-2v5h-4v-5h-2Z", {toilets: "Toilets"}],
    picnic: ["#6b7a1f", "M5 6h14v3h-3l1.200 3H22v3h-3.600L20 20h-3l-2-5H9l-2 5H4l1.600-5H2v-3h4.800L8 9H5Z", {picnic_site: "Picnic area", picnic_table: "Picnic table"}]
  };
  const LATE = ["picnic_table", "camp_pitch"];      // Many close together, so only from nearby
  function draw(color, path) {
    const size = 48, canvas = document.createElement("canvas"), pen = canvas.getContext("2d");
    canvas.width = canvas.height = size;
    pen.beginPath(); pen.arc(24, 24, 22, 0, 2 * Math.PI); pen.fillStyle = color; pen.fill(); pen.lineWidth = 3; pen.strokeStyle = "#fff"; pen.stroke();
    pen.translate(10, 10); pen.scale(28 / 24, 28 / 24); pen.fillStyle = "#fff"; pen.fill(new Path2D(path));
    return canvas;
  }
  const pictures = Object.fromEntries(Object.entries(SIGNS).map(([id, [color, path]]) => [id, draw(color, path)]));

  function places(id, signs) {      // One layer for a row in the list
    const pairs = signs.flatMap(sign => Object.entries(SIGNS[sign][2]).map(([kind, name]) => [kind, sign, name])), match = at => ["match", KIND, ...pairs.flatMap(p => [p[0], p[at]]), ""];
    map.addLayer({id, type: "symbol", source, "source-layer": "pois", minzoom: 10,
      filter: ["all", among(KIND, pairs.map(p => p[0])), ["step", ["zoom"], ["!", among(KIND, LATE)], 16, true]],
      layout: {"icon-image": ["concat", "outdoor-", match(1)], "icon-size": ["interpolate", ["linear"], ["zoom"], 10, .7, 16, 1], "icon-padding": 1, "symbol-sort-key": ["match", KIND, LATE, 2, 1],
        "text-field": ["step", ["zoom"], "", 12, ["case", ["!=", NAME, ""], NAME, among(KIND, LATE), "", match(2)]], "text-font": FONT, "text-size": 12, "text-anchor": "top", "text-offset": [0, 1.1], "text-optional": true, "text-max-width": 9},
      paint: {"text-color": "#1d3b2a", "text-halo-color": "#fff", "text-halo-width": 1.8}});
  }
  function build() {
    const all = GREENS.flatMap(g => g[2]);
    map.setLayerZoomRange("land", 0, 8);      // The worldwide overview is only in the map data for far away. Closer in, the detailed areas take over
    map.setFilter("water", among(["geometry-type"], ["Polygon", "MultiPolygon"]));      // Streams are lines. Filled, they looked like lakes that do not exist
    map.setPaintProperty("waterways", "line-width", ["interpolate", ["linear"], ["zoom"], 8, .6, 12, 1.2, 16, 3]);
    map.addLayer({id: "field-parks", type: "fill", source, "source-layer": "landuse", minzoom: 8, filter: among(KIND, PARKS), paint: {"fill-color": "#b9dca8", "fill-opacity": .3}}, "water");
    map.addLayer({id: "field-green", type: "fill", source, "source-layer": "landuse", minzoom: 8, filter: among(KIND, all), paint: {"fill-color": ["match", KIND, ...GREENS.flatMap(g => [g[2], g[1]]), "#c5dc9c"], "fill-opacity": .62}}, "water");
    map.addLayer({id: "field-ground", type: "fill", source, "source-layer": "landuse", minzoom: 8, filter: among(KIND, GROUND), paint: {"fill-color": ["match", KIND, "glacier", "#e9f4fa", ["sand", "beach"], "#efe2b4", "#cfc8bd"], "fill-opacity": .6}}, "water");
    map.removeLayer("field-trails"); map.removeLayer("field-pois");
    const width = more => ["interpolate", ["linear"], ["zoom"], 11, 1.2 + more, 14, 2.4 + more, 17, 4 + more], trail = ["all", PATH, ["!", among(DETAIL, STREETSIDE)]], round = {"line-join": "round"};
    map.addLayer({id: "field-walks", type: "line", source, "source-layer": "roads", minzoom: 15, filter: ["all", PATH, among(DETAIL, STREETSIDE)], paint: {"line-color": "#b0a79a", "line-width": 1}}, "road-names");
    map.addLayer({id: "field-trail-edge", type: "line", source, "source-layer": "roads", minzoom: 11, filter: trail, layout: round, paint: {"line-color": "#fff", "line-width": width(2.4), "line-opacity": .85}}, "road-names");
    map.addLayer({id: "field-trails", type: "line", source, "source-layer": "roads", minzoom: 11, filter: trail, layout: round, paint: {"line-color": "#a3390f", "line-width": width(0), "line-dasharray": [3, 1]}}, "road-names");
    map.addLayer({id: "field-trail-names", type: "symbol", source, "source-layer": "roads", minzoom: 13, filter: trail,
      layout: {"symbol-placement": "line", "text-field": NAME, "text-font": FONT, "text-size": 12}, paint: {"text-color": "#7d2a09", "text-halo-color": "#fff", "text-halo-width": 1.8}}, "places");
    for (const [id, picture] of Object.entries(pictures)) if (!map.hasImage("outdoor-" + id)) map.addImage("outdoor-" + id, picture.getContext("2d").getImageData(0, 0, 48, 48), {pixelRatio: 2});
    places("field-more", ["trailhead", "ranger", "toilet", "picnic"]); places("field-water", ["water", "spring"]); places("field-camps", ["camp", "shelter"]);      // The last one wins where there is no room
    for (const id of ["track-area", "track-edge", "track-trail"]) if (map.getLayer(id)) map.moveLayer(id);
  }

  // The list. "from" is the zoom where the map data starts, and "all" where it is complete
  const ROWS = [
    {name: "Terrain shading", ids: ["field-hillshade"]}, {name: "Water", ids: ["water", "waterways"]},
    {name: "Vegetation", ids: ["land", "field-parks", "field-green", "field-ground"], colors: [...GREENS.map(g => [g[0], g[1]]), ["Parks", "#dcedd3"], ["Rock and sand", "#dcd5c4"]]},
    {name: "Roads", ids: ["roads", "road-names", "field-walks"]}, {name: "Trails", ids: ["field-trail-edge", "field-trails", "field-trail-names"], from: 12, all: 13, missing: "most trails"},
    {name: "Campgrounds and shelters", ids: ["field-camps"], signs: ["camp", "shelter"], from: 11, all: 15, missing: "shelters and small campsites"},
    {name: "Drinking water and springs", ids: ["field-water"], signs: ["water", "spring"], from: 15, all: 15},
    {name: "Trailheads, ranger stations, toilets and picnic areas", ids: ["field-more"], signs: ["trailhead", "ranger", "toilet", "picnic"], from: 15, all: 15},
    {name: "Places", ids: ["places"]}, {name: "Boundaries", ids: ["boundary"]}];
  const el = (tag, text, className) => { const n = document.createElement(tag); if (text) n.textContent = text; if (className) n.className = className; return n; };
  function list() {
    const style = el("style", "#field-layers .layer-key{display:flex;flex-wrap:wrap;gap:.2rem .7rem;margin:0 0 .3rem 1.8rem;font-size:.8rem;color:var(--muted)}#field-layers .layer-key span{display:inline-flex;align-items:center;gap:.3rem}" +
      "#field-layers .layer-key i{width:14px;height:14px;border-radius:3px;border:1px solid #0005}#field-layers .layer-key img{width:18px;height:18px}#field-layers .layer-zoom{justify-self:start;margin:0 0 .4rem 1.8rem;min-height:40px;padding:.3rem .7rem;font-size:.82rem;text-align:left}#field-layers .layer-zoom[hidden]{display:none}");
    document.head.append(style); panel.replaceChildren();
    for (const row of ROWS) {
      row.ids = row.ids.filter(id => map.getLayer(id));
      if (!row.ids.length) continue;
      const label = el("label"), box = el("input"); box.type = "checkbox"; box.checked = true; row.box = box;
      box.onchange = () => { for (const id of row.ids) map.setLayoutProperty(id, "visibility", box.checked ? "visible" : "none"); hints(); };
      label.append(box, " " + row.name); panel.append(label);
      if (row.colors || row.signs) {
        const key = el("div", "", "layer-key");
        for (const [name, color] of row.colors || []) { const item = el("span"), dot = el("i"); dot.style.background = color; item.append(dot, name); key.append(item); }
        for (const sign of row.signs || []) { const item = el("span"), picture = el("img"); picture.src = pictures[sign].toDataURL(); picture.alt = ""; item.append(picture, Object.values(SIGNS[sign][2])[0]); key.append(item); }
        panel.append(key);
      }
      if (row.from) { row.hint = el("button", "", "layer-zoom"); row.hint.type = "button"; row.hint.hidden = true; row.hint.onclick = () => map.easeTo({zoom: map.getZoom() < row.from ? row.from : row.all}); panel.append(row.hint); }
    }
    const note = el("p", "Places and trails come from OpenStreetMap, and some are missing. Treat spring water before you drink it.", "muted"); note.style.fontSize = ".8rem"; panel.append(note);
    map.on("zoomend", hints); hints();
  }
  function hints() {
    const zoom = map.getZoom() + .01;
    for (const row of ROWS) if (row.hint) {
      row.hint.hidden = !row.box.checked || zoom >= row.all;
      const text = zoom < row.from ? "Zoom in to see these" : "Zoom in for " + row.missing;
      if (row.hint.textContent !== text) row.hint.textContent = text;
    }
  }
  let tries = 0;
  (function wait() {      // field-tools.js makes its list last
    if (map.getLayer("field-pois") && panel.children.length) { try { build(); } catch (error) { console.error("Map layers", error); } list(); }
    else if (++tries < 300) setTimeout(wait, 200);
  })();
})();
