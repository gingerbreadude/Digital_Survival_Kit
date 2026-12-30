// People on the map: positions shared by LoRa radios. Added to the kit's map page, and uses its `map`.
(() => {
  const COLORS = ["#4da3ff", "#ffb454", "#c792ea", "#5fd38d", "#ff7eb6", "#45d0d8", "#d9c34a", "#ff8a65"], PUBLIC = "#9fb0bb";
  const SAVED = "survival-kit-track-v1", markers = new Map();
  const imperial = /^en-(US|LR)|^my/i.test(navigator.language);
  let choice = {hidden:[], hours:24, trails:false}, data = null, seen = [], failed = false;
  try { choice = {...choice, ...JSON.parse(localStorage.getItem(SAVED) ?? "{}")}; } catch {}
  if (!Array.isArray(choice.hidden)) choice.hidden = [];
  const save = () => { try { localStorage.setItem(SAVED, JSON.stringify(choice)); } catch {} };

  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  }
  const style = element("link");
  style.rel = "stylesheet"; style.href = "/mesh/static/track.css";
  document.head.append(style);

  const panel = element("details", undefined, "panel track-panel"), channels = element("div", undefined, "track-channels");
  const state = element("p", undefined, "muted"), list = element("ul", undefined, "track-list"), locked = element("p", undefined, "muted");
  const hours = element("select"), trails = element("input"), fit = element("button", "Show everyone"), find = element("input"), row = element("div", undefined, "track-row");
  panel.open = true;
  state.setAttribute("role", "status");
  for (const [value, text] of [[1, "Last hour"], [6, "Last 6 hours"], [24, "Last 24 hours"], [168, "Last 7 days"]]) hours.add(new Option(text, value));
  hours.value = choice.hours;
  if (!hours.value) hours.value = choice.hours = 24;
  hours.setAttribute("aria-label", "How far back to show");
  trails.type = "checkbox"; trails.checked = choice.trails;
  find.type = "search"; find.placeholder = "Search by name or ID"; find.maxLength = 40; find.autocomplete = "off"; find.spellcheck = false;
  find.setAttribute("aria-label", "Search radios");
  const trailLabel = element("label");
  trailLabel.append(trails, " Trails");
  const link = element("a", "Enter an access code");
  link.href = "/mesh/";
  locked.append(link, " to see private channels.");
  row.append(hours, trailLabel, fit);
  panel.append(element("summary", "People"), state, channels, locked, row, find, list);
  document.querySelector(".side").prepend(panel);

  const color = conv => {
    const known = data.channels.filter(c => !c.public).map(c => c.conv).sort();
    return conv.startsWith("pub:") ? PUBLIC : COLORS[Math.max(0, known.indexOf(conv)) % COLORS.length];
  };
  function ago(at) {
    const minutes = Math.max(0, Math.round((data.now - at) / 60));
    return minutes < 1 ? "just now" : minutes < 60 ? minutes + " min ago" : minutes < 2880 ? Math.round(minutes / 60) + " h ago" : Math.round(minutes / 1440) + " days ago";
  }
  // Radius in metres of the area a rounded position stands for. 0 when it is exact.
  const spread = p => p.bits > 0 && p.bits < 24 ? 2 ** (31 - p.bits) * 1e-7 * 111195 : 0;
  const length = m => imperial ? (m < 305 ? Math.round(m * 3.281) + " ft" : (m / 1609.34).toFixed(m < 16093 ? 1 : 0) + " mi")
    : m < 1000 ? Math.round(m) + " m" : (m / 1000).toFixed(m < 10000 ? 1 : 0) + " km";
  function fromKit(p) {
    const kit = typeof position !== "undefined" && position;       // Set by maps.js once the kit has a GPS fix
    if (!kit) return "";
    const rad = Math.PI / 180, a = kit[1] * rad, b = p.lat * rad, d = (p.lon - kit[0]) * rad;
    const far = new maplibregl.LngLat(kit[0], kit[1]).distanceTo(new maplibregl.LngLat(p.lon, p.lat));
    if (far < Math.max(20, spread(p))) return "near the kit";
    const angle = Math.atan2(Math.sin(d) * Math.cos(b), Math.cos(a) * Math.sin(b) - Math.sin(a) * Math.cos(b) * Math.cos(d)) / rad;
    return length(far) + " " + ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][(Math.round(angle / 45) + 8) % 8] + " of the kit";
  }
  const channelName = conv => data.channels.find(c => c.conv === conv)?.name ?? conv.slice(4);
  const about = p => [ago(p.at), fromKit(p), spread(p) ? "approximate, within " + length(spread(p)) : "",
    Number.isFinite(p.alt) && p.alt ? "altitude " + (imperial ? Math.round(p.alt * 3.281) + " ft" : p.alt + " m") : "",
    p.battery ? (p.battery > 100 ? "powered" : "battery " + p.battery + "%") : ""].filter(Boolean);

  function layers() {
    if (map.getSource("track")) return true;
    try {
      map.addSource("track", {type:"geojson", data:{type:"FeatureCollection", features:[]}});
      map.addLayer({id:"track-area", type:"fill", source:"track", filter:["==", ["geometry-type"], "Polygon"], paint:{"fill-color":["get", "color"], "fill-opacity":.16}});
      map.addLayer({id:"track-edge", type:"line", source:"track", filter:["==", ["geometry-type"], "Polygon"], paint:{"line-color":["get", "color"], "line-width":1.5, "line-dasharray":[3, 2]}});
      map.addLayer({id:"track-trail", type:"line", source:"track", filter:["==", ["geometry-type"], "LineString"], layout:{"line-join":"round", "line-cap":"round"}, paint:{"line-color":["get", "color"], "line-width":3, "line-opacity":.85}});
      return true;
    } catch { return false; }                                       // The map style is still loading
  }
  function circle(p, radius) {
    const ring = [];
    for (let i = 0; i <= 48; i++) {
      const angle = i / 48 * 2 * Math.PI;
      ring.push([p.lon + radius * Math.cos(angle) / (111195 * Math.max(.05, Math.cos(p.lat * Math.PI / 180))), p.lat + radius * Math.sin(angle) / 111195]);
    }
    return {type:"Polygon", coordinates:[ring]};
  }

  function draw() {
    // One marker for each person: their newest position on the channels that are switched on.
    const newest = new Map();
    for (const p of data.people) if (!choice.hidden.includes(p.conv) && (newest.get(p.id)?.at ?? 0) < p.at) newest.set(p.id, p);
    const words = find.value.trim().toLowerCase(), total = newest.size;
    if (words) for (const [id, p] of newest) if (!p.name.toLowerCase().includes(words) && !id.includes(words)) newest.delete(id);
    seen = [...newest.values()].sort((a, b) => a.conv.startsWith("pub:") - b.conv.startsWith("pub:") || b.at - a.at);

    for (const [id, marker] of markers) if (!newest.has(id)) { marker.remove(); markers.delete(id); }
    for (const p of seen) {
      let marker = markers.get(p.id);
      if (!marker) {
        const node = element("div", undefined, "track-marker");
        node.append(element("span"), element("b"));
        marker = new maplibregl.Marker({element:node, anchor:"left", offset:[-9, 0]}).setLngLat([p.lon, p.lat])
          .setPopup(new maplibregl.Popup({offset:14, className:"track-popup"})).addTo(map);
        markers.set(p.id, marker);
      }
      const node = marker.getElement(), old = data.now - p.at, body = element("div");
      node.style.setProperty("--track", color(p.conv));
      node.dataset.age = old < 1800 ? "new" : old < 7200 ? "older" : "old";
      node.dataset.public = p.conv.startsWith("pub:");
      node.lastChild.textContent = p.name;
      node.setAttribute("aria-label", p.name + ", " + ago(p.at));
      body.append(element("strong", p.name), element("div", channelName(p.conv)), ...about(p).map(text => element("div", text)));
      marker.setLngLat([p.lon, p.lat]).getPopup().setDOMContent(body);
    }
    if (layers()) {
      const features = [];
      for (const p of seen) {
        const properties = {color:color(p.conv)}, radius = spread(p);
        if (radius) features.push({type:"Feature", properties, geometry:circle(p, radius)});
        if (choice.trails && p.trail?.length > 1) features.push({type:"Feature", properties, geometry:{type:"LineString", coordinates:p.trail}});
      }
      map.getSource("track").setData({type:"FeatureCollection", features});
    } else map.once("styledata", draw);

    const signature = JSON.stringify([data.channels, choice.hidden]);
    if (channels.dataset.drawn !== signature) {
      channels.dataset.drawn = signature;
      channels.replaceChildren(...[...data.channels].sort((a, b) => a.public - b.public).map(c => {
        const label = element("label"), box = element("input"), dot = element("i");
        box.type = "checkbox"; box.checked = !choice.hidden.includes(c.conv);
        box.onchange = () => { choice.hidden = box.checked ? choice.hidden.filter(x => x !== c.conv) : [...choice.hidden, c.conv]; save(); draw(); };
        dot.style.background = color(c.conv);
        label.append(box, dot, c.name + (c.public ? " (public)" : ""));
        return label;
      }));
    }
    locked.hidden = data.full;
    fit.disabled = !seen.length;
    fit.textContent = words ? "Show matches" : "Show everyone";
    state.textContent = (failed ? "Messages is not responding. Showing the last known places. " : data.connected ? "" : "The kit’s radio is not connected. ") +
      (words ? (seen.length ? seen.length + " of " + total + " radios match" : "No radio matches “" + find.value.trim() + "” on these channels in this time.")
        : seen.length ? seen.length + (seen.length === 1 ? " radio" : " radios") + " on the map" : data.people.length ? "Every channel with a position is switched off." : "No positions heard in this time. Radios share only if location is turned on for a channel.");
    const rows = seen.slice(0, 60).map(p => [p.id, p.name, color(p.conv), about(p).slice(0, 2).join(" · ")]), listed = JSON.stringify(rows);
    if (list.dataset.drawn !== listed) {
      list.dataset.drawn = listed;
      list.replaceChildren(...rows.map(([id, name, tint, text]) => {
        const item = element("li"), button = element("button"), dot = element("i"), words = element("span");
        dot.style.background = tint;
        words.append(element("strong", name), element("small", text));
        button.append(dot, words);
        button.onclick = () => show(id);
        item.append(button);
        return item;
      }));
    }
  }
  function show(id) {
    const p = seen.find(x => x.id === id), marker = markers.get(id);
    if (!p) return;
    map.flyTo({center:[p.lon, p.lat], zoom:Math.max(map.getZoom(), spread(p) ? 11 : 14)});
    if (!marker.getPopup().isOpen()) marker.togglePopup();
  }
  find.oninput = () => { if (data) draw(); };
  find.onkeydown = event => {
    if (event.key === "Enter" && seen.length) { event.preventDefault(); if (seen.length === 1) show(seen[0].id); else fit.click(); }
    if (event.key === "Escape") { find.value = ""; if (data) draw(); }
  };
  fit.onclick = () => {
    const box = new maplibregl.LngLatBounds();
    for (const p of seen) box.extend([p.lon, p.lat]);
    if (typeof position !== "undefined" && position) box.extend(position);
    map.fitBounds(box, {padding:70, maxZoom:14});
  };
  hours.onchange = () => { choice.hours = Number(hours.value); save(); load(); };
  trails.onchange = () => { choice.trails = trails.checked; save(); load(); };

  let wanted = 0;
  async function load() {
    const ask = ++wanted;
    try {
      const response = await fetch("/mesh/positions.json?hours=" + choice.hours + (choice.trails ? "&trails=1" : ""), {cache:"no-store", signal:AbortSignal.timeout(8000)});
      if (!response.ok) throw new Error();
      const answer = await response.json();
      if (ask !== wanted) return;                                   // A newer choice is already on its way
      data = answer; failed = false;
    } catch { if (ask !== wanted) return; failed = true; }
    if (data) draw(); else state.textContent = "Messages is not responding, so radios cannot be shown.";
  }
  document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
  (async function tick() { if (!document.hidden) await load(); setTimeout(tick, 10000); })();
})();
