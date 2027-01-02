// Uploaded places, routes and map areas on the kit's map page. Uses its `map`.
(() => {
  const SAVED = "survival-kit-shared-v1", COLORS = ["#d6336c", "#1971c2", "#e8590c", "#6741d9", "#087f5b", "#a61e4d"], on = new Set(), base = new URL("/maps/", location.href);
  try { for (const id of JSON.parse(localStorage.getItem(SAVED) ?? "[]")) on.add(id); } catch {}
  const el = (tag, text = "", kind = "") => { const item = document.createElement(tag); item.textContent = text; if (kind) item.className = kind; return item; };
  const many = (n, word) => n ? n + " " + word + (n === 1 ? "" : "s") : "";
  const ready = new Promise(done => map.loaded() ? done() : map.once("load", done));

  // An uploaded map area that is not drawn like the kit's own maps lies on top of the world map
  async function area() {
    const mine = window.kitRegion, over = mine?.overlay;
    if (!over) return;
    await ready;
    const url = "pmtiles://" + new URL("regions/" + mine.id + "/map.pmtiles", base), credit = mine.attribution ? el("span", mine.attribution).innerHTML : "", ids = [];
    const add = layer => { map.addLayer({source: "uploaded", ...layer}, "places"); ids.push(layer.id); };
    if (over.type === "raster") {
      map.addSource("uploaded", {type: "raster", url, tileSize: 256, attribution: credit});
      add({id: "uploaded", type: "raster"});
    } else {
      map.addSource("uploaded", {type: "vector", url, attribution: credit});
      const drawn = {transportation: ["line", "#b0793c"], water: ["fill", "#8ec6e1"], waterway: ["line", "#8ec6e1"], boundary: ["line", "#7b758b"], building: ["fill", "#c9bba8"], landcover: ["fill", "#b8cfac"], landuse: ["fill", "#dfe3c8"], park: ["fill", "#c5dcb4"]};
      over.layers.forEach((name, n) => {
        const [kind, color] = drawn[name] ?? ["any", COLORS[n % COLORS.length]];
        if (kind !== "line") add({id: "up-fill-" + n, type: "fill", "source-layer": name, filter: ["==", ["geometry-type"], "Polygon"], paint: {"fill-color": color, "fill-opacity": kind === "fill" ? .6 : .2}});
        if (kind !== "fill") add({id: "up-line-" + n, type: "line", "source-layer": name, paint: {"line-color": color, "line-width": 1.5}});
        if (kind === "any") add({id: "up-dot-" + n, type: "circle", "source-layer": name, filter: ["==", ["geometry-type"], "Point"], paint: {"circle-color": color, "circle-radius": 4}});
      });
    }
    const box = document.querySelector("#field-layers"), label = el("label"), check = el("input"); check.type = "checkbox"; check.checked = true;
    check.onchange = () => ids.forEach(id => map.setLayoutProperty(id, "visibility", check.checked ? "visible" : "none"));
    label.append(check, " " + mine.name); box?.prepend(label);
  }

  function popup(at, item, name) {
    const box = el("div"); box.append(el("strong", item.name || name)); if (item.note) box.append(el("p", item.note));
    box.append(el("p", at.lat.toFixed(5) + ", " + at.lng.toFixed(5))); box.style.color = "#222";
    new maplibregl.Popup({maxWidth: "260px"}).setLngLat(at).setDOMContent(box).addTo(map);
  }
  async function show(item, color) {
    const id = "shared-" + item.id;
    if (map.getSource(id)) return;
    map.addSource(id, {type: "geojson", data: new URL("shared/" + item.id + "/places.geojson", base).href});
    const kind = is => ["==", ["geometry-type"], is];
    map.addLayer({id: id + "-area", type: "fill", source: id, filter: kind("Polygon"), paint: {"fill-color": color, "fill-opacity": .18}});
    map.addLayer({id: id + "-line", type: "line", source: id, filter: ["!=", ["geometry-type"], "Point"], paint: {"line-color": color, "line-width": 3}, layout: {"line-cap": "round", "line-join": "round"}});
    map.addLayer({id: id + "-dot", type: "circle", source: id, filter: kind("Point"), paint: {"circle-color": color, "circle-radius": 6, "circle-stroke-color": "#fff", "circle-stroke-width": 2}});
    map.addLayer({id: id + "-name", type: "symbol", source: id, filter: kind("Point"), layout: {"text-field": ["get", "name"], "text-font": ["Noto Sans Regular"], "text-size": 12, "text-offset": [0, 1.1], "text-anchor": "top", "text-optional": true}, paint: {"text-color": "#222", "text-halo-color": "#fff", "text-halo-width": 1.5}});
    for (const part of ["-dot", "-line", "-area"]) map.on("click", id + part, event => { if (event.originalEvent.kitShown) return; event.originalEvent.kitShown = true; popup(event.lngLat, event.features[0].properties, item.name); });
  }
  function hide(item) {
    const id = "shared-" + item.id;
    for (const part of ["-area", "-line", "-dot", "-name"]) if (map.getLayer(id + part)) map.removeLayer(id + part);
    if (map.getSource(id)) map.removeSource(id);
  }
  const look = item => { const [west, south, east, north] = item.bbox; map.fitBounds([[west, south], [east, north]], {padding: 50, maxZoom: 14}); };

  async function shared() {
    const answer = await fetch(new URL("shared/list.json", base), {cache: "no-store"}).catch(() => null);
    const list = answer?.ok ? await answer.json().catch(() => []) : [];
    if (!list.length) return;
    const panel = el("details", "", "panel"), rows = el("ul"); panel.id = "shared-places"; panel.open = on.size > 0; rows.style.cssText = "list-style:none;padding:0";
    panel.append(el("summary", "Shared places and routes"), el("p", "Added by the kit’s admins. Turn on what you want to see.", "muted"), rows);
    list.forEach((item, n) => {
      const row = el("li"), label = el("label"), check = el("input"), find = el("button", "Show on map"), save = el("a", "Download"), color = COLORS[n % COLORS.length], dot = el("span");
      dot.style.cssText = "display:inline-block;width:.7em;height:.7em;border-radius:50%;background:" + color; check.type = "checkbox"; check.checked = on.has(item.id);
      const turn = async () => { check.checked ? on.add(item.id) : on.delete(item.id); try { localStorage.setItem(SAVED, JSON.stringify([...on])); } catch {} await ready; check.checked ? show(item, color) : hide(item); };
      check.onchange = turn; find.onclick = async () => { check.checked = true; await turn(); look(item); };
      save.href = new URL("shared/" + item.id + "/" + item.file, base).href; save.download = item.name + item.file.replace(/^original/, "");
      label.append(check, " ", dot, " " + item.name);
      row.append(label, el("p", [many(item.places, "place"), many(item.routes, "route"), many(item.areas, "area")].filter(Boolean).join(", "), "muted"), find, " ", save); row.style.marginBottom = "1rem"; rows.append(row);
      if (check.checked) turn();
    });
    document.querySelector("#waypoint-tools")?.before(panel);
  }
  area().catch(() => { const status = document.querySelector("#coverage-title"); if (status) status.textContent += " (could not be drawn)"; });
  shared();
})();
