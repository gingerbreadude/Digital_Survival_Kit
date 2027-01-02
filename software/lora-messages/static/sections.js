// Splits the Messages pages into sections, one shown at a time. An address such as #radios or #flash opens the right one.
// "data", "admin", "element" and "$" come from mesh.js.
(() => {
  const GROUPS = admin ? [
    ["overview", "Overview", ["overview"]],
    ["messages", "Messages", ["pinned", "unlock-box", "chat"]],
    ["board", "Message board", ["board"]],
    ["radio-setup", "Radios", ["radios", "manage", "move", "settings", "flash", "give"]],
    ["channels", "Channels & codes", ["codes", "private"]],
    ["links-sdr", "Links & SDR", ["bridge", "sdr"], "Nothing to link yet. This opens up when the kit has a MeshCore radio or an SDR dongle for listening."],
    ["places", "Location", ["location", "ask-places"]],
    ["automatic", "Kit bot", ["kit-bot"]],
    ["alerts-apps", "Alerts & apps", ["screen-alerts", "device", "app-choice"]],
  ] : [
    ["messages", "Messages", ["pinned", "unlock-box", "chat"]],
    ["board", "Message board", ["board"]],
    ["alerts", "Alerts", ["device"]],
    ["apps", "Phone apps", ["phone-apps"]],
    ["access", "Access codes", ["kit-code"]],
  ];
  // Tabs with several parts show one at a time
  const PARTS = {radios:"Connections", manage:"Manage by radio", move:"Move together", settings:"Radio settings", flash:"Set up a new one", give:"Give channels", codes:"Access codes", private:"Private channels", bridge:"Link networks", sdr:"SDR listening",
    location:"Kit location", "ask-places":"Ask other radios", "screen-alerts":"Kit’s screen", device:"This device", "app-choice":"Phone apps"};
  const nav = $("sections"), subnav = $("subsections"), tabs = new Map();
  let part = "";                                                       // The open part, in a tab with several
  const find = name => GROUPS.find(g => g[0] === name) || GROUPS.find(g => g[2].includes(name) || name && $(name) && g[2].some(id => $(id)?.contains($(name))));
  let open = null;
  for (const [key, label] of GROUPS) {
    const tab = element("a", label);
    tab.href = "#" + key; tabs.set(key, tab); nav.append(tab);
  }
  // Sections of a group that hides them all have nothing to show (mesh.js decides that)
  const AREAS = {messages: ["codes", "board", "screen-alerts"], lora: ["radios", "manage", "move", "settings", "flash", "give", "private", "bridge", "sdr", "location", "ask-places", "app-choice"]};
  const closed = id => admin && data?.rights && Object.entries(AREAS).some(([area, ids]) => ids.includes(id) && !data.rights.includes(area));      // Not for this account
  const empty = group => group[2].every(id => !$(id) || $(id).hidden || closed(id));
  const parts = group => admin && group[2].length > 1 && PARTS[group[2][0]] ? group[2].filter(id => $(id) && !$(id).hidden && !closed(id)) : [];
  function divide(group) {                                             // Draws the parts of this tab, and shows the open one
    const ids = parts(group), busy = data?.flash?.job && open[2].includes("flash");
    if (!ids.includes(part)) part = ids[0] || "";
    for (const other of GROUPS) for (const id of other[2]) $(id)?.classList.toggle("mesh-off", other !== group || Boolean(part) && id !== part);
    const drawn = JSON.stringify([ids, part, Boolean(busy)]);
    subnav.hidden = ids.length < 2;
    if (subnav.dataset.drawn === drawn) return;
    const held = subnav.contains(document.activeElement) ? document.activeElement.getAttribute("href") : "";
    subnav.dataset.drawn = drawn;
    subnav.replaceChildren(...ids.map(id => {
      const link = element("a", PARTS[id]); link.href = "#" + id;
      if (id === part) link.setAttribute("aria-current", "true");
      if (id === "flash" && busy && part !== id) { link.classList.add("mesh-dot"); link.setAttribute("aria-label", PARTS[id] + ": needs a look"); }
      return link;
    }));
    if (held) subnav.querySelector('a[href="' + held + '"]')?.focus({preventScroll:true});
    const now = subnav.querySelector("[aria-current]");
    if (now) subnav.scrollTo({left:now.offsetLeft - (subnav.clientWidth - now.offsetWidth) / 2});
  }
  function show(group, name = "") {
    open = group; part = group[2].find(id => id === name || name && $(name) && $(id)?.contains($(name))) || "";
    divide(group);
    for (const [key, tab] of tabs) {
      if (key === group[0]) tab.setAttribute("aria-current", "true"); else tab.removeAttribute("aria-current");
    }
    const tab = tabs.get(group[0]);
    nav.scrollTo({left:tab.offsetLeft - (nav.clientWidth - tab.offsetWidth) / 2});      // Keeps the open one in view on phones
    if (group[2].includes("chat")) { const log = $("messages"); log.scrollTop = log.scrollHeight; }
    refresh();
  }
  function follow(jump) {
    const name = decodeURIComponent(location.hash.slice(1)), group = find(name) || GROUPS[0];
    show(group, name);
    if (!jump) return;
    if (name === part || !name || name === group[0]) { const top = (subnav.hidden ? nav : subnav).getBoundingClientRect(); if (top.top < 0 || top.top > innerHeight * .7) nav.scrollIntoView({block:"start"}); return; }
    const target = name !== group[0] && name !== group[2].find(id => $(id) && !$(id).hidden) && $(name);      // The first one is under the tabs already
    if (target && !target.hidden) target.scrollIntoView({block:"start"}); else scrollTo(0, 0);
  }
  const alerts = window.kitAlerts;                                     // A conversation in a closed section is not being read
  if (alerts) window.kitAlerts = (state, current) => alerts(state, open[2].includes("chat") ? current : null);

  function overview() {
    const s = data.sdr, a = data.alerts, t = data.track, say = id => $(id)?.textContent || "", working = data.bridge.filter(l => l.ready).length;
    const via = {usb:"by USB", wifi:"by Wi-Fi", bt:"by Bluetooth"}[data.radio.via] || "";
    const job = data.flash.job;
    const rows = [
      job && ["Radio setup", job.state === "working" ? job.step + "…" : job.note, "flash", job.state === "failed" ? "bad" : "good"],
      ["Meshtastic radio", data.radio.connected ? data.radio.name + " is connected " + via : "Not connected", "radios", data.radio.connected ? "good" : "bad"],
      (data.core.known || data.core.connected) && ["MeshCore radio", data.core.connected ? data.core.name + " is connected" : "Not connected", "radios", data.core.connected ? "good" : "off"],
      s && (s.ready || s.on) && ["SDR listening", !s.on ? s.state === "waiting" ? "Not needed: a LoRa radio is connected" : "Off" : s.state === "listening" ? "Listening for " + (s.net === "core" ? "MeshCore" : "Meshtastic") : say("sdr-state"), "sdr", !s.on ? "off" : ["missing", "error"].includes(s.state) ? "bad" : s.state === "listening" ? "good" : "off"],
      data.bridge.length > 0 && ["Linked channels", working ? working + " working" : "Paused until both radios are connected", "bridge", working ? "good" : "off"],
      ["Guest sending", data.sending ? "On. Guests with a code can send" : "Paused", "codes", data.sending ? "good" : "off"],
      window.kitBoard?.() && ["Message board", kitBoard()[0], "board", kitBoard()[1]],
      data.remote.move && !["planned", "stale", "done"].includes(data.remote.move.stage) && ["Moving radios to another speed", data.remote.move.stage === "paused" ? "Paused. Radios may be on different speeds" : data.remote.job?.step + "…", "move", data.remote.move.stage === "paused" ? "bad" : "good"],
      data.remote.radios.length > 0 && ["Radios the kit can manage", data.remote.job?.state === "working" ? data.remote.job.step + "…" : data.remote.radios.map(r => r.name).join(", "), "manage", "good"],
      ["Kit bot", say("bot-state"), "kit-bot", data.bot ? "good" : "off"],
      ["GPS of the connected radio", !data.setup.settings ? "" : (data.setup.settings.gps ? "On" : "Off") + (data.setup.settings.place ? ". Location goes to " + [data.setup.settings.place, ...data.setup.settings.also].map(c => c.slice(4)).join(", ") : ". Location goes to nobody"), "settings", data.setup.settings?.public ? "bad" : data.setup.settings?.gps ? "good" : "off"],
      ["Kit location", t.share === "off" ? "Not shared" : say("track-state"), "location", t.share === "off" ? "off" : "good"],
      ["Asking radios for their location", t.ask.radios.some(r => r.on) ? "On for " + t.ask.radios.filter(r => r.on).map(r => r.name).join(", ") : "Off", "ask-places", t.ask.radios.some(r => r.on) ? "good" : "off"],
      ["Popups on the kit’s screen", !a.ready ? "Not running. They start when someone signs in to the kit’s desktop" : a.muted ? say("alert-state") : "On", "screen-alerts", a.ready && !a.muted ? "good" : "off"],
    ].filter(row => row && row[1] && !closed(row[2]));
    const list = $("overview-now"), drawn = JSON.stringify(rows);
    if (list.dataset.drawn === drawn) return;
    const held = list.contains(document.activeElement) ? document.activeElement.getAttribute("href") : null;
    list.dataset.drawn = drawn;
    list.replaceChildren(...rows.map(([name, text, where, mood]) => {
      const item = element("li"), about = element("div"), change = element("a", mood === "bad" ? "Fix" : "Change", "mesh-button");
      about.append(element("strong", name), element("div", text, mood === "bad" ? "over" : "muted")); item.className = "now-" + mood;
      change.href = "#" + where; change.setAttribute("aria-label", change.textContent + ": " + name);
      item.append(about, change);
      return item;
    }));
    if (held) list.querySelector('a[href="' + held + '"]')?.focus();
  }
  function refresh() {
    if (!data) return;
    for (const ids of Object.values(AREAS)) for (const id of ids) $(id)?.classList.toggle("mesh-closed", closed(id));
    for (const group of GROUPS) tabs.get(group[0]).hidden = (!group[3] || group[2].every(closed)) && empty(group);
    if (tabs.get(open[0]).hidden) { show(GROUPS[0]); return; }
    $("section-empty").hidden = !empty(open) || !open[3];
    $("section-empty").textContent = open[3] || "";
    divide(open);
    if (!admin) return;
    overview();
    const air = data.air, pairing = data.bluetooth.pairing, job = data.flash.job, pin = pairing?.stage === "pin";
    if (air.bluetooth || air.mode || air.waiting || air.changing || air.moved) { if (!$("wireless").dataset.opened) { $("wireless").dataset.opened = "1"; $("wireless").open = true; } }
    else delete $("wireless").dataset.opened;
    const tab = tabs.get("radio-setup"), busy = open[0] !== "radio-setup" && (pin || Boolean(job));
    tab.classList.toggle("mesh-dot", busy);
    if (busy) tab.setAttribute("aria-label", "Radios: needs a look"); else tab.removeAttribute("aria-label");
  }
  // Find a setting: looks through the headings, labels and buttons of this page, so new settings are found by themselves
  const find_ = $("find-setting"), results = $("found-settings");
  const ALSO = {location:"share sharing position where tracking track map gps every interval kit", "ask-places":"schedule automatic regularly interval update track tracking position gps map request", "kit-bot":"help command ping where unread new count tab answers",
    radios:"connect disconnect bluetooth wifi wi-fi usb cable pair name rename frequency meshcore meshtastic wireless", settings:"gps position interval role name power clock time zone region channel", flash:"firmware install flash blank broken heltec restore copy version update meshcore meshtastic", move:"bulk several all many order farthest furthest lora speed preset migrate network together", manage:"remote remotely admin administration key lora speed region channel factory reset erase restart role name interval battery lost stolen deprovision retire remove take off network", give:"provision pair channel key radio another",
    codes:"password invite guest sending pause account unlock", private:"channel key invite share qr code create", board:"post notice pin moderate delete", bridge:"link relay pass meshcore meshtastic together", sdr:"listen dongle receiver tune switch network lora", "screen-alerts":"popup sound mute notification quiet urgent lockout", device:"notification push phone sound browser ntfy", "app-choice":"apk android iphone download install app"};
  const parts_ = group => parts(group).length;
  // Opens whatever the control is folded into, and marks it for a moment
  function point(node) {
    if (!node) return;
    for (let d = node.closest("details"); d; d = d.parentElement.closest("details")) d.open = true;
    const panel = node.closest("[data-panel]");                        // A closed part of one radio
    if (panel?.hidden) [...panel.parentElement.querySelectorAll("[data-tab]")].find(b => b.dataset.tab === panel.dataset.panel)?.click();
    const list = node.closest(".list-miss")?.parentElement, box = list?.previousElementSibling;      // Left out by the search above its list
    if (box) { box.value = ""; box.oninput(); }
    if (node.dataset.tab) node.click();
    node.scrollIntoView({block:"center"}); node.classList.add("mesh-point"); setTimeout(() => node.classList.remove("mesh-point"), 2500);
    const field = node.matches("button, summary") ? node : node.querySelector("input, select, button"); field?.focus({preventScroll:true});
  }
  addEventListener("keydown", event => { if (event.key === "/" && find_ && !event.ctrlKey && !event.metaKey && !event.altKey && !event.target.closest("input, textarea, select, dialog, [contenteditable]")) { event.preventDefault(); find_.focus(); } });
  function look(words, least) {                                       // Settings that have at least this many of the words
    const hits = [];
    if (words.length) for (const group of GROUPS) if (!tabs.get(group[0]).hidden) for (const id of group[2]) {
      const box = $(id);
      if (!box || box.hidden || id === "overview" || id === "chat" || closed(id)) continue;
      const title = box.querySelector("h2")?.textContent || group[1];
      const parts = [...box.querySelectorAll("h3, h4, label, button, summary, .mesh-links strong")].filter(n => !n.hidden && !n.closest("[hidden]:not([data-panel]), #ask-radios, #move-radios, #alert-list, #track-also")).map(n => ({node:n, text:n.tagName === "LABEL" ? [...n.childNodes].filter(c => c.nodeType === 3).map(c => c.textContent).join(" ").trim() : n.textContent.trim()})).filter(p => p.text);
      const has = (text, word) => (" " + text.toLowerCase().replace(/[^a-z0-9]+/g, " ")).includes(" " + word), fits = text => words.filter(w => has(text, w)).length >= least;
      const part = parts.find(p => fits(p.text)), rank = fits(title) ? 0 : fits(title + " " + ALSO[id]) ? 1 : part ? 2 : fits([title, group[1], PARTS[id], ALSO[id], ...parts.map(p => p.text)].join(" ")) ? 3 : -1;
      if (rank >= 0) hits.push([rank, id, title, part, group[1] + (PARTS[id] && parts_(group) > 1 ? " › " + PARTS[id] : "")]);
    }
    return hits;
  }
  function search() {
    const words = find_.value.toLowerCase().split(/[^a-z0-9]+/).filter(Boolean).map(w => w.length > 3 ? w.replace(/(ies|s)$/, "") : w);
    let hits = look(words, words.length);
    for (let n = words.length - 1; n > 0 && !hits.length; n--) hits = look(words.filter(w => w.length > 2), n);      // Nothing has every word: take what has most of them
    hits.sort((a, b) => a[0] - b[0]);
    results.replaceChildren(...hits.slice(0, 8).map(([rank, id, title, part, tab]) => {
      const item = element("li"), link = element("a", part && rank > 0 ? part.text : title);
      link.href = "#" + id; link.onclick = event => { event.preventDefault(); find_.value = ""; search(); if (location.hash !== "#" + id) history.pushState(null, "", "#" + id); follow(true); point(rank > 0 && part ? part.node : $(id).querySelector("h2")); };
      item.append(link, element("span", " in " + tab, "muted"));
      return item;
    }));
    if (words.length && !hits.length) results.append(element("li", "Nothing matches here. Try another word, or search all of Kit Administration.", "muted"));
    results.hidden = !words.length;
  }
  if (find_) { find_.oninput = search; find_.onkeydown = event => { if (event.key === "Escape") { find_.value = ""; search(); } const first = results.querySelector("a"); if (event.key === "Enter" && first) { event.preventDefault(); first.click(); } }; }
  const draw = render;
  render = function () { draw(); refresh(); };
  addEventListener("hashchange", () => follow(true));
  follow(false);
  const started = setInterval(() => { if (data) { clearInterval(started); follow(location.hash.length > 1); } }, 50);
})();
