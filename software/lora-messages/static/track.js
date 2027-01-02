// People on the map: positions shared by LoRa radios. Added to the kit's map page, and uses its `map`.
(() => {
  const COLORS = ["#4da3ff", "#ffb454", "#c792ea", "#5fd38d", "#ff7eb6", "#45d0d8", "#d9c34a", "#ff8a65"], PUBLIC = "#9fb0bb";
  const SAVED = "survival-kit-track-v2", markers = new Map(), DAY = 24;
  const imperial = /^en-(US|LR)|^my/i.test(navigator.language);
  // hidden: channels switched off. mode "all" shows everyone except "off"; mode "only" shows just "only". always: shown however old.
  const START = {hidden:[], hours:DAY, from:"", to:"", trails:false, mode:"all", off:[], only:[], always:[], names:{}, net:"", ear:"", exact:false, known:false, within:0};
  let choice = {...START}, data = null, seen = [], listed = [], failed = false, chosen = null, extra = new URLSearchParams(location.search).get("radio") || "";
  const asked = new Map();                                          // When this page asked a radio for its location
  try { choice = {...START, ...JSON.parse(localStorage.getItem(SAVED) ?? "{}")}; } catch {}
  for (const key of ["hidden", "off", "only", "always"]) if (!Array.isArray(choice[key])) choice[key] = [];
  if (!choice.names || typeof choice.names !== "object") choice.names = {};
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
  const span = element("div", undefined, "track-row"), from = element("input"), to = element("input"), who = element("select"), more = element("details"), reset = element("button", "Reset filters"), whoRow = element("div", undefined, "track-row");
  const ear = element("select"), net = element("select"), within = element("select"), exact = element("input"), known = element("input"), all = element("button", "Tick all"), none = element("button", "Untick all"), hiding = element("p", undefined, "track-hiding");
  const named = (text, control) => { const label = element("label"); if (control.type === "checkbox") label.append(control, " " + text); else label.append(text + " ", control); return label; };
  panel.open = true;
  state.setAttribute("role", "status");
  for (const [value, text] of [[.25, "Last 15 minutes"], [1, "Last hour"], [3, "Last 3 hours"], [6, "Last 6 hours"], [12, "Last 12 hours"], [24, "Last 24 hours"], [48, "Last 2 days"], [72, "Last 3 days"], [168, "Last 7 days"], ["span", "Between two times…"]]) hours.add(new Option(text, value));
  for (const [value, text] of [["all", "Everyone"], ["only", "Only radios I tick"]]) who.add(new Option(text, value));
  for (const [value, text] of [["", "Heard by anything"], ["radio", "Heard by the kit’s LoRa radio"], ["sdr", "Heard by the SDR"]]) ear.add(new Option(text, value));
  ear.setAttribute("aria-label", "Which receiver"); ear.hidden = true;
  for (const [value, text] of [["", "Both networks"], ["tastic", "Meshtastic"], ["core", "MeshCore"]]) net.add(new Option(text, value));
  const unit = imperial ? 1609.34 : 1000;
  for (const far of [0, 1, 5, 10, 25, 50, 100]) within.add(new Option(far ? "Within " + far + (imperial ? " mi" : " km") + " of the kit" : "Any distance", far));
  hours.setAttribute("aria-label", "How far back to show"); who.setAttribute("aria-label", "Whose radios to show"); net.setAttribute("aria-label", "Network"); within.setAttribute("aria-label", "Distance from the kit");
  from.type = to.type = "datetime-local"; exact.type = known.type = trails.type = "checkbox";
  find.type = "search"; find.placeholder = "Search by name or ID"; find.maxLength = 40; find.autocomplete = "off"; find.spellcheck = false;
  find.setAttribute("aria-label", "Search radios");
  function controls() {
    hours.value = choice.hours; if (!hours.value) hours.value = choice.hours = DAY;
    who.value = choice.mode; if (!who.value) who.value = choice.mode = "all";
    ear.value = choice.ear; if (ear.selectedIndex < 0) ear.value = choice.ear = "";
    net.value = choice.net; within.value = choice.within; exact.checked = choice.exact; known.checked = choice.known; trails.checked = choice.trails; from.value = choice.from; to.value = choice.to;
    span.hidden = choice.hours !== "span";
  }
  controls();
  more.open = Boolean(choice.net || choice.within || choice.exact || choice.known);
  const link = element("a", "Enter an access code");
  link.href = "/mesh/";
  locked.append(link, " to see private channels.");
  row.append(hours, ear, named("Trails", trails), fit); span.append(named("From", from), named("To", to));
  const moreRow = element("div", undefined, "track-row"); moreRow.append(net, within, named("Exact places only", exact), named("Known radios only", known));
  more.append(element("summary", "More filters"), moreRow);
  whoRow.append(named("Show", who), all, none);
  hiding.append(element("span"), " ", reset);
  const quiet = element("p", undefined, "track-hiding"); quiet.setAttribute("role", "status");
  const ears = element("div"); ears.dataset.listen = "";             // Filled by the SDR update, when it is installed
  // For admins: where the settings behind this map are
  const manage = element("p", undefined, "muted"), manageLink = element("a", "Location settings"), askLink = element("a", "Ask this radio on a schedule");
  manageLink.href = "/manager/mesh/#places"; askLink.href = "/manager/mesh/#ask-places"; manage.hidden = askLink.hidden = true; manage.append(manageLink);
  let mayManage = false;
  fetch("/login/state.json", {cache:"no-store"}).then(r => r.json()).then(me => { mayManage = Boolean(me.in && me.rights?.includes("lora")); manage.hidden = !mayManage; }).catch(() => {});
  panel.append(element("summary", "People"), state, quiet, hiding, ears, channels, locked, row, span, more, whoRow, find, list, manage);
  document.querySelector(".side").prepend(panel);

  const color = conv => {
    const known = data.channels.filter(c => !c.public && c.conv !== "own").map(c => c.conv).sort();
    return conv === "own" ? "#e8eef2" : conv.startsWith("pub:") ? PUBLIC : COLORS[Math.max(0, known.indexOf(conv)) % COLORS.length];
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
  // Latitude and longitude. A rounded position gets only the digits that mean something.
  const digits = p => { const s = spread(p); return !s ? 5 : s > 5000 ? 1 : s > 500 ? 2 : s > 50 ? 3 : 4; };
  const latLong = p => p.lat.toFixed(digits(p)) + ", " + p.lon.toFixed(digits(p));
  const latLongText = p => (spread(p) ? "About lat " : "Lat ") + p.lat.toFixed(digits(p)) + ", long " + p.lon.toFixed(digits(p));
  const channelName = conv => data.channels.find(c => c.conv === conv)?.name ?? conv.slice(4);
  const about = p => [ago(p.at), p.kit ? "the kit’s own radio" : "", fromKit(p), spread(p) ? "approximate, within " + length(spread(p)) : "",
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

  const isNet = (p, name) => (/^(kit|manet):/.test(p.id) ? "kits" : p.id.startsWith("core:") || p.id.startsWith("pin:") ? "core" : "tastic") === name;
  const metresFromKit = p => { const kit = typeof position !== "undefined" && position; return kit ? new maplibregl.LngLat(kit[0], kit[1]).distanceTo(new maplibregl.LngLat(p.lon, p.lat)) : null; };
  const isTicked = id => choice.mode === "only" ? choice.only.includes(id) : !choice.off.includes(id);
  function tick(ids, on) {
    const key = choice.mode === "only" ? "only" : "off", add = choice.mode === "only" ? on : !on;
    choice[key] = add ? [...new Set([...choice[key], ...ids])].slice(-300) : choice[key].filter(x => !ids.includes(x));
    remember(); save(); draw();
  }
  function remember() {                                             // Names of chosen radios, for when they have no recent place
    const keep = new Set([...choice.only, ...choice.always]), names = {};
    for (const id of keep) names[id] = data.people.find(p => p.id === id)?.name ?? choice.names[id] ?? id;
    choice.names = names;
  }

  function lost(picked) {
    const each = data.notices.each, reasons = new Map(), said = new Set();
    for (const conv of picked) if (each[conv]) { if (each[conv].why) reasons.set(each[conv].why, [...(reasons.get(each[conv].why) ?? []), each[conv].name]); else said.add(each[conv].text); }
    for (const [why, names] of reasons) said.add("The kit cannot receive " + names.slice(0, -1).join(", ") + (names.length > 1 ? " and " : "") + names.at(-1) + " now: " + why + ". What you see may be old.");
    return [...said].join(" ");
  }
  function draw() {
    // One marker for each person: their newest position on the channels that are switched on.
    const newest = new Map(), everyone = new Set(data.people.map(p => p.id));
    const passes = p => p.id === extra || !choice.hidden.includes(p.conv) && (!choice.net || isNet(p, choice.net)) && (!choice.exact || !spread(p)) && (!choice.known || p.known)
      && (!choice.within || (d => d === null || d <= choice.within * unit)(metresFromKit(p)));
    for (const p of data.people) if (passes(p) && (newest.get(p.id)?.at ?? 0) < p.at) newest.set(p.id, p);
    const words = find.value.trim().toLowerCase();
    if (words) for (const [id, p] of newest) if (!p.name.toLowerCase().includes(words) && !id.toLowerCase().includes(words)) newest.delete(id);
    const order = (a, b) => a.conv.startsWith("pub:") - b.conv.startsWith("pub:") || b.at - a.at;
    listed = [...newest.values()].sort((a, b) => isTicked(b.id) - isTicked(a.id) || order(a, b));
    for (const id of [...newest.keys()]) if (!isTicked(id) && id !== extra) newest.delete(id);
    seen = [...newest.values()].sort(order);
    if (chosen && !listed.some(p => p.id === chosen)) chosen = null;
    if (extra && data.fresh) { data.fresh = false; const wanted = seen.find(p => p.id === extra); if (wanted) setTimeout(() => show(extra)); }

    for (const [id, marker] of markers) if (!newest.has(id)) { marker.remove(); markers.delete(id); }
    for (const p of seen) {
      let marker = markers.get(p.id);
      if (!marker) {
        const node = element("div", undefined, "track-marker");
        node.append(element("span"), element("b"));
        marker = new maplibregl.Marker({element:node}).setLngLat([p.lon, p.lat])
          .setPopup(new maplibregl.Popup({offset:14, className:"track-popup"})).addTo(map);
        node.addEventListener("click", () => { choose(p.id, false); });
        markers.set(p.id, marker);
      }
      const node = marker.getElement(), old = data.now - p.at, body = element("div"), options = element("button", "Options");
      node.style.setProperty("--track", color(p.conv));
      node.dataset.age = old < 1800 ? "new" : old < 7200 ? "older" : "old";
      node.dataset.public = p.conv.startsWith("pub:");
      node.classList.toggle("track-chosen", p.id === chosen);
      if (node.lastChild.dataset.name !== p.name) { node.lastChild.dataset.name = node.lastChild.textContent = p.name; node.size = null; }
      node.setAttribute("aria-label", p.name + ", " + ago(p.at));
      options.onclick = () => { choose(p.id, false); panel.open = true; actions.scrollIntoView({block:"nearest"}); };
      body.append(element("strong", p.name), element("div", channelName(p.conv)), element("div", latLongText(p), "track-latlong"), ...about(p).map(text => element("div", text)), options);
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
    arrange();

    const signature = JSON.stringify([data.channels, choice.hidden]);
    if (channels.dataset.drawn !== signature) {
      channels.dataset.drawn = signature;
      channels.replaceChildren(...[...data.channels].sort((a, b) => a.public - b.public).map(c => {
        const label = element("label"), box = element("input"), dot = element("i");
        box.type = "checkbox"; box.checked = !choice.hidden.includes(c.conv);
        box.onchange = () => { choice.hidden = box.checked ? choice.hidden.filter(x => x !== c.conv) : [...choice.hidden, c.conv]; save(); draw(); };
        dot.style.background = color(c.conv);
        label.append(box, dot, c.name + (c.public ? " (public)" : "") + (c.quiet ? " – not receiving" : ""));
        return label;
      }));
    }
    // Names channels only when someone chose some of them; otherwise one sentence without names
    const cannot = choice.hidden.length ? lost(data.channels.filter(c => !choice.hidden.includes(c.conv)).map(c => c.conv)) : data.notices.any;
    ear.hidden = !data.ears && !choice.ear;
    quiet.hidden = !cannot; if (quiet.textContent !== cannot) quiet.textContent = cannot;
    locked.hidden = data.full;
    fit.disabled = !seen.length;
    fit.textContent = words ? "Show matches" : "Show everyone";
    const total = everyone.size, away = choice.mode === "only" ? choice.only.filter(id => !everyone.has(id)) : [];
    state.textContent = (failed ? "Messages is not responding. Showing the last known places. " : data.connected || data.notices.any ? "" : "The kit’s radio is not connected. ") +
      (words && !listed.length ? "No radio matches “" + find.value.trim() + "” with these filters."
        : seen.length ? seen.length + (seen.length === 1 ? " radio" : " radios") + " on the map." : total ? "No radio passes your filters." : "No positions heard in this time. Radios share only if location is turned on for a channel.")
      + (away.length ? " No place in this time for: " + away.slice(0, 5).map(id => choice.names[id] ?? id).join(", ") + (away.length > 5 ? " and " + (away.length - 5) + " more" : "") + "." : "");
    const filtered = choice.hidden.length || choice.hours !== DAY || choice.mode !== "all" || choice.off.length || choice.always.length || choice.ear || choice.net || choice.exact || choice.known || choice.within, missing = total - seen.length;
    hiding.hidden = !filtered && !words;
    hiding.firstChild.textContent = missing > 0 ? "Your filters hide " + missing + (missing === 1 ? " radio." : " radios.") : "You changed the filters.";
    all.disabled = none.disabled = !listed.length;

    const rows = listed.slice(0, 80).map(p => [p.id, p.name, color(p.conv), about(p).slice(0, p.kit ? 3 : 2).join(" · "), isTicked(p.id), choice.always.includes(p.id), p.id === chosen, (spread(p) ? "about " : "") + latLong(p)]), text = JSON.stringify(rows);
    if (list.dataset.drawn !== text) {
      list.dataset.drawn = text;
      const active = document.activeElement, back = list.contains(active) ? active : null, key = back?.dataset.key, top = list.scrollTop;
      list.replaceChildren(...rows.map(([id, name, tint, line, on, always, open, where]) => {
        const item = element("li"), head = element("div", undefined, "track-person"), box = element("input"), button = element("button"), dot = element("i"), words = element("span");
        box.type = "checkbox"; box.checked = on; box.setAttribute("aria-label", "Show " + name + " on the map"); box.dataset.key = "box " + id;
        box.onchange = () => tick([id], box.checked);
        dot.style.background = tint;
        words.append(element("strong", name + (always ? " 📌" : "")), element("small", line), element("small", where));
        button.append(dot, words); button.dataset.key = "row " + id; button.setAttribute("aria-expanded", open);
        button.onclick = () => chosen === id ? choose(null) : choose(id, true);
        head.append(box, button); item.append(head);
        item.classList.toggle("track-unticked", !on); item.classList.toggle("track-open", open);
        if (open) item.append(actions);
        return item;
      }));
      list.scrollTop = top;
      if (back) (back.isConnected ? back : [...list.querySelectorAll("[data-key]")].find(n => n.dataset.key === key))?.focus({preventScroll:true});
    }
    drawActions();
  }

  // ---- What you can do for one radio ----
  const actions = element("div", undefined, "track-actions"), form = element("form"), toWho = element("select"), author = element("input"), message = element("input"), send = element("button", "Send"), ask = element("button", "Ask for location"), said = element("p", undefined, "muted");
  const zoom = element("button", "Zoom to it"), alone = element("button", "Show only this one"), always = element("input"), past = element("a", "History"), spot = element("div", undefined, "track-row"), where = element("span", undefined, "track-latlong"), copy = element("button", "Copy"), noSend = element("p", undefined, "muted");
  always.type = "checkbox"; send.type = "submit"; said.setAttribute("role", "status"); copy.setAttribute("aria-label", "Copy latitude and longitude"); for (const b of [ask, zoom, alone, copy]) b.type = "button";
  author.placeholder = "Your name"; author.maxLength = 20; author.required = true; author.setAttribute("aria-label", "Your name"); author.autocomplete = "nickname";
  message.placeholder = "Message"; message.maxLength = 200; message.required = true; message.setAttribute("aria-label", "Message"); message.autocomplete = "off"; toWho.setAttribute("aria-label", "Send to");
  try { author.value = localStorage.getItem("kit-mesh-name") || ""; } catch {}
  for (const [name, node] of [["to", toWho], ["author", author], ["text", message], ["send", send], ["ask", ask], ["zoom", zoom], ["alone", alone], ["always", always], ["copy", copy]]) node.dataset.key = "do " + name;
  const line = element("div", undefined, "track-row"), tools = element("div", undefined, "track-row");
  line.append(message, send); form.append(toWho, author, line); tools.append(ask, zoom, alone, past, askLink);
  spot.append(where, copy); actions.append(spot, tools, named("Always show, even when its place is old", always), form, noSend, said);
  async function call(path, body) {
    const response = await fetch("/mesh/" + path, {method:"POST", headers:{"Content-Type":"application/json", "X-Kit-Mesh-Request":"1"}, body:JSON.stringify(body), signal:AbortSignal.timeout(20000)});
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || "The kit could not do that.");
    return result;
  }
  const person = () => listed.find(p => p.id === chosen);
  function drawActions() {
    const p = person();
    if (!p) return;
    askLink.hidden = !(mayManage && p.ask && p.conv.startsWith("prv:"));
    if (where.textContent !== latLongText(p)) where.textContent = latLongText(p);
    const lists = [];
    if (p.dm) lists.push(["dm:" + p.id, "Only " + p.name + " (private)"]);
    if (data.mine.includes(p.conv) && data.unlocked) lists.push([p.conv, "Everyone on " + channelName(p.conv) + (p.conv.startsWith("pub:") ? " (public)" : "")]);
    const drawn = JSON.stringify([p.id, lists]);
    if (toWho.dataset.drawn !== drawn) { toWho.dataset.drawn = drawn; toWho.replaceChildren(...lists.map(([value, text]) => new Option(text, value))); }
    form.hidden = !lists.length || !data.sending;
    noSend.hidden = !form.hidden; noSend.textContent = p.conv === "own" ? "The kit sends its messages through this radio." : !data.unlocked ? "To message this radio, enter an access code on Messages." : !data.sending ? "The kit operator has paused sending." : "The kit cannot message this radio yet.";
    ask.hidden = !p.ask || !data.sending; always.checked = choice.always.includes(p.id);
    past.href = "/mesh/radios/?find=" + encodeURIComponent(p.id); past.hidden = !data.unlocked || p.id.startsWith("pin:");
    alone.textContent = choice.mode === "only" && choice.only.length === 1 && choice.only[0] === p.id ? "Show everyone" : "Show only this one";
    const at = asked.get(p.id);
    if (at) say(p.at > at ? "It answered. Its place is up to date." : data.now - at < 90 ? "Asked. Waiting for an answer, which can take a minute." : "No answer. It may be out of range, have no location, or not share it on this channel.");
    if (at && p.at > at) asked.delete(p.id);
  }
  const say = text => { if (said.textContent !== text) said.textContent = text; };
  function choose(id, move) {
    if (chosen !== id) say("");
    chosen = id; draw();
    if (id && move) show(id);
  }
  ask.onclick = async () => {
    const p = person();
    if (!p || !(window.kitAsk && await kitAsk({title:"Ask " + p.name + " for its location?", yes:"Ask", once:"ask-place", why:"The kit sends a radio signal, which anyone nearby can detect. The radio answers with its place on the channel it shares it on, so everyone on that channel can receive it. You are asked once per visit."}))) return;
    ask.disabled = true;
    try { const {now} = await call("ask", {node:p.id}); asked.set(p.id, now); say("Asked. Waiting for an answer, which can take a minute."); } catch (error) { say(error.message); }
    ask.disabled = false;
  };
  copy.onclick = async () => {
    const text = latLong(person());
    try { await navigator.clipboard.writeText(text); say("Copied " + text + "."); }
    catch { getSelection().selectAllChildren(where); let done = false; try { done = document.execCommand("copy"); } catch {} say(done ? "Copied." : "Could not copy. The text is selected, so you can copy it yourself."); }      // Browsers allow the first way only over HTTPS
  };
  zoom.onclick = () => show(chosen);
  alone.onclick = () => { const only = alone.textContent === "Show everyone"; choice.mode = only ? "all" : "only"; choice.only = only ? [] : [chosen]; remember(); save(); controls(); draw(); };
  always.onchange = () => { choice.always = always.checked ? [...choice.always, chosen].slice(-40) : choice.always.filter(x => x !== chosen); remember(); save(); load(); };
  form.onsubmit = async event => {
    event.preventDefault();
    const conv = toWho.value;
    if (conv.startsWith("pub:") && !(window.kitAsk && await kitAsk({title:"Send on a public channel?", yes:"Send", once:"public", why:"Anyone with a radio in range can read this and save it, together with the name you typed and the kit’s radio name. You cannot take it back. You are asked once per visit."}))) return;
    send.disabled = true;
    try {
      const {id} = await call("send", {conv, author:author.value, text:message.value});
      try { localStorage.setItem("kit-mesh-name", author.value); sessionStorage.setItem("kit-bar-sent", JSON.stringify([...JSON.parse(sessionStorage.getItem("kit-bar-sent") || "[]").slice(-40), id])); } catch {}
      message.value = ""; say("Sent by radio. Replies appear in Messages.");
    } catch (error) { say(error.name === "TimeoutError" ? "The kit did not answer. Check Messages before sending again." : error.message); }
    send.disabled = false;
  };

  // ---- Names that do not cover each other ----
  // Each name tries the places around its dot. If all are taken it stays hidden until there is room, or until you point at or choose the radio.
  let waiting = false;
  function arrange() { if (!waiting) { waiting = true; requestAnimationFrame(() => { waiting = false; layout(); }); } }
  function layout() {
    const size = map.getContainer().getBoundingClientRect(), taken = [], spots = [];
    for (const p of seen) {
      const marker = markers.get(p.id), node = marker?.getElement(), at = marker && map.project(marker.getLngLat());
      if (!node || at.x < -40 || at.y < -40 || at.x > size.width + 40 || at.y > size.height + 40) continue;
      const tag = node.lastChild;
      node.size ??= tag.offsetWidth ? [tag.offsetWidth, tag.offsetHeight] : null;
      spots.push({p, node, tag, at, first:p.id === chosen ? 0 : node.matches(":hover, :focus-visible") ? 1 : choice.always.includes(p.id) ? 2 : 3});
      taken.push([at.x - 10, at.y - 10, at.x + 10, at.y + 10, p.id]);
    }
    const shown = [], lost = [], hits = (a, b) => a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];
    for (const s of spots.sort((a, b) => a.first - b.first)) {
      const [w, h] = s.node.size ?? [80, 22], g = 13;
      const options = [[g, -h / 2], [-g - w, -h / 2], [-w / 2, -g - h], [-w / 2, g], [g - 3, -h - 4], [g - 3, 4], [-g - w + 3, -h - 4], [-g - w + 3, 4], [g, -1.6 * h - 6], [g, .6 * h + 6], [-g - w, -1.6 * h - 6], [-g - w, .6 * h + 6]];
      const spot = options.find(([x, y]) => { const box = [s.at.x + x - 2, s.at.y + y - 1, s.at.x + x + w + 2, s.at.y + y + h + 1]; return !taken.some(t => t[4] !== s.p.id && hits(box, t)); }) ?? (s.first < 2 ? options[0] : null);
      s.node.classList.toggle("track-quiet", !spot);
      s.node.style.zIndex = s.first < 2 ? 3 : spot ? 2 : 1;
      const [x, y] = spot ?? options[0];
      s.tag.style.left = 9 + x + "px"; s.tag.style.top = 9 + y + "px";
      if (spot) { taken.push([s.at.x + x, s.at.y + y, s.at.x + x + w, s.at.y + y + h, ""]); shown.push(s); } else lost.push(s);
      delete s.tag.dataset.more;
    }
    for (const s of lost) {                                         // A nearby name tells how many others are there
      const near = shown.map(o => [Math.hypot(o.at.x - s.at.x, o.at.y - s.at.y), o]).sort((a, b) => a[0] - b[0])[0];
      if (near && near[0] < 60) near[1].tag.dataset.more = "+" + (Number((near[1].tag.dataset.more ?? "0").replace("+", "")) + 1);
    }
  }
  map.on("move", arrange); map.on("resize", arrange);

  function show(id) {
    const p = seen.find(x => x.id === id);
    if (!p) return;
    if (chosen !== id) { chosen = id; draw(); }
    map.flyTo({center:[p.lon, p.lat], zoom:Math.max(map.getZoom(), spread(p) ? 11 : 16)});
  }
  // ---- Keeping the map in view ----
  // On a big enough screen the map stays put and only the panel beside it scrolls. On a small one, a button that moves the map also scrolls back to it.
  const side = document.querySelector(".side"), card = document.querySelector(".map-card"), layoutBox = document.querySelector(".layout"), wide = matchMedia("(min-width:801px)");
  let size = "", pressed = 0;
  function fitScreen() {
    const free = innerHeight - (layoutBox.getBoundingClientRect().top + scrollY) - 14, fits = wide.matches && innerHeight >= 520, next = fits ? Math.round(free >= 420 ? free : innerHeight - 24) + "px" : "";
    if (next === size) return;
    size = next; layoutBox.classList.toggle("map-stays", fits); layoutBox.style.setProperty("--map-height", next || "auto"); map.resize();
  }
  fitScreen(); addEventListener("resize", fitScreen); new ResizeObserver(fitScreen).observe(document.querySelector(".hero"));
  function toMap() {
    const box = card.getBoundingClientRect(), visible = Math.min(box.bottom, innerHeight) - Math.max(box.top, 0);
    if (visible < Math.min(box.height, innerHeight) * .75) card.scrollIntoView({block:"start"});
  }
  layoutBox.addEventListener("click", event => {
    const button = event.target.closest("button, a, select, input");
    pressed = button && side.contains(button) | card.contains(button) && !button.closest("#map") && !button.dataset.key?.startsWith("row ") ? Date.now() : 0;      // A row in the list opens its options there
    if (button?.id === "waypoint-add") setTimeout(toMap);
    if (pressed) setTimeout(() => { if (pressed && map.isMoving()) { pressed = 0; toMap(); } }, 60);        // It may already have been moving
  }, true);
  map.on("movestart", event => { if (!event.originalEvent && Date.now() - pressed < 1500) { pressed = 0; toMap(); } });

  find.oninput = () => { if (data) draw(); };
  find.onkeydown = event => {
    if (event.key === "Enter" && seen.length) { event.preventDefault(); if (seen.length === 1) choose(seen[0].id, true); else fit.click(); }
    if (event.key === "Escape") { find.value = ""; if (data) draw(); }
  };
  fit.onclick = () => {
    const box = new maplibregl.LngLatBounds();
    for (const p of seen) box.extend([p.lon, p.lat]);
    if (typeof position !== "undefined" && position) box.extend(position);
    map.fitBounds(box, {padding:70, maxZoom:14});
  };
  const time = node => node.value ? new Date(node.value).getTime() / 1000 : 0, stamp = at => { const d = new Date(at - new Date().getTimezoneOffset() * 60000); return d.toISOString().slice(0, 16); };
  hours.onchange = () => {
    choice.hours = hours.value === "span" ? "span" : Number(hours.value);
    if (choice.hours === "span" && !choice.from) { choice.from = stamp(Date.now() - 86400000); choice.to = stamp(Date.now()); }
    save(); controls(); load();
  };
  from.onchange = to.onchange = () => { choice.from = from.value; choice.to = to.value; save(); load(); };
  trails.onchange = () => { choice.trails = trails.checked; save(); load(); };
  ear.onchange = () => { choice.ear = ear.value; save(); load(); };
  who.onchange = () => { choice.mode = who.value; save(); draw(); };
  net.onchange = within.onchange = exact.onchange = known.onchange = () => { Object.assign(choice, {net:net.value, within:Number(within.value), exact:exact.checked, known:known.checked}); save(); draw(); };
  all.onclick = () => tick(listed.map(p => p.id), true);
  none.onclick = () => tick(listed.map(p => p.id), false);
  reset.onclick = () => { choice = {...START, trails:choice.trails}; find.value = ""; extra = ""; save(); controls(); load(); };
  function query() {
    let back = choice.hours, until = "";
    if (back === "span") {
      const start = time(from), end = Math.min(time(to) || Infinity, Date.now() / 1000 - 1);
      if (start && end > start) { back = Math.min(168, (end - start) / 3600); until = "&until=" + end; } else back = DAY;
    }
    const keep = [...new Set([...choice.always, ...(extra ? [extra] : [])])];
    return "hours=" + back + until + (choice.trails ? "&trails=1" : "") + (choice.ear ? "&ear=" + choice.ear : "") + (keep.length ? "&always=" + encodeURIComponent(keep.join(",")) : "");
  }

  let wanted = 0;
  async function load() {
    const ask = ++wanted;
    try {
      const response = await fetch("/mesh/positions.json?" + query(), {cache:"no-store", signal:AbortSignal.timeout(8000)});
      if (!response.ok) throw new Error();
      const answer = await response.json();
      if (ask !== wanted) return;                                   // A newer choice is already on its way
      answer.fresh = !data; data = answer; failed = false;
    } catch { if (ask !== wanted) return; failed = true; }
    if (data) draw(); else state.textContent = "Messages is not responding, so radios cannot be shown.";
  }
  document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
  (async function tick() { if (!document.hidden) await load(); setTimeout(tick, 10000); })();
})();

// The line between the map and the panels beside it can be dragged, on screens wide enough for both. Each device keeps its own size.
(() => {
  const layout = document.querySelector(".layout"), card = layout?.querySelector(".map-card"), side = layout?.querySelector(".side"), KEY = "survival-kit-map-side";
  if (!card || !side) return;
  const root = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16, least = 15 * root, mapLeast = 20 * root, wide = matchMedia("(min-width:1000px)");
  const bar = document.createElement("div");
  bar.className = "map-sizer"; bar.tabIndex = 0; bar.title = "Drag to make the map smaller or larger. Double-click for the usual size.";
  for (const [name, value] of [["role", "separator"], ["aria-orientation", "vertical"], ["aria-label", "Size of the map"]]) bar.setAttribute(name, value);
  card.after(bar);
  let want = 0;                                                       // Width of the panels. 0: the usual layout
  try { want = Number(localStorage.getItem(KEY)) || 0; } catch {}
  const most = () => Math.max(least, layout.clientWidth - mapLeast - 30);
  function fit() {
    const on = wide.matches, width = on && want ? Math.min(Math.max(want, least), most()) : 0;
    layout.classList.toggle("map-sized", on); layout.style.setProperty("--side", width ? Math.round(width) + "px" : "19rem");
    side.classList.toggle("side-wide", (width || 19 * root) >= 35 * root);
    if (on) { const room = layout.clientWidth - 30; bar.setAttribute("aria-valuemin", Math.round(mapLeast / room * 100)); bar.setAttribute("aria-valuemax", Math.round((room - least) / room * 100)); bar.setAttribute("aria-valuenow", Math.round((room - (width || 19 * root)) / room * 100)); }
    map.resize(); dispatchEvent(new Event("resize"));
  }
  const keep = () => { try { want ? localStorage.setItem(KEY, Math.round(want)) : localStorage.removeItem(KEY); } catch {} };
  const set = value => { want = Math.min(Math.max(value, least), most()); fit(); };
  let from = null;
  bar.onpointerdown = event => { if (event.button) return; event.preventDefault(); bar.focus(); bar.setPointerCapture(event.pointerId); from = [event.clientX, side.offsetWidth]; layout.classList.add("map-sizing"); };
  bar.onpointermove = event => { if (from) set(from[1] + from[0] - event.clientX); };
  bar.onpointerup = bar.onpointercancel = () => { if (!from) return; from = null; layout.classList.remove("map-sizing"); keep(); };
  bar.ondblclick = () => { want = 0; fit(); keep(); };
  bar.onkeydown = event => {
    const step = {ArrowLeft:40, ArrowRight:-40}[event.key];
    if (step) set(side.offsetWidth + step); else if (event.key === "Home") set(most()); else if (event.key === "End") set(least); else return;
    event.preventDefault(); keep();
  };
  let last = innerWidth;
  addEventListener("resize", () => { if (innerWidth !== last) { last = innerWidth; fit(); } });
  fit();
})();
