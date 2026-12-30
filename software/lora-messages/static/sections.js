// Splits the Messages pages into sections, one shown at a time. An address such as #radios or #flash opens the right one.
// "data", "admin", "element" and "$" come from mesh.js.
(() => {
  const GROUPS = admin ? [
    ["overview", "Overview", ["overview"]],
    ["messages", "Messages", ["pinned", "unlock-box", "chat"]],
    ["board", "Message board", ["board"]],
    ["radio-setup", "Radios", ["radios", "flash", "give"]],
    ["channels", "Channels & codes", ["codes", "private"]],
    ["links-sdr", "Links & SDR", ["bridge", "sdr"], "Nothing to link yet. This opens up when the kit has a MeshCore radio or an SDR dongle for listening."],
    ["automatic", "Bot & location", ["kit-bot", "location"]],
    ["alerts-apps", "Alerts & apps", ["screen-alerts", "device", "app-choice"]],
  ] : [
    ["messages", "Messages", ["pinned", "unlock-box", "chat"]],
    ["board", "Message board", ["board"]],
    ["alerts", "Alerts", ["device"]],
    ["apps", "Phone apps", ["phone-apps"]],
    ["access", "Access codes", ["kit-code"]],
  ];
  const nav = $("sections"), tabs = new Map();
  const find = name => GROUPS.find(g => g[0] === name) || GROUPS.find(g => g[2].includes(name));
  let open = null;
  for (const [key, label] of GROUPS) {
    const tab = element("a", label);
    tab.href = "#" + key; tabs.set(key, tab); nav.append(tab);
  }
  // Sections of a group that hides them all have nothing to show (mesh.js decides that)
  const empty = group => group[2].every(id => !$(id) || $(id).hidden);
  function show(group) {
    open = group;
    for (const other of GROUPS) for (const id of other[2]) $(id)?.classList.toggle("mesh-off", other !== group);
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
    show(group);
    if (!jump) return;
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
      s && (s.ready || s.on) && ["SDR listening", !s.on ? "Off" : s.state === "listening" ? "Listening for " + (s.net === "core" ? "MeshCore" : "Meshtastic") : say("sdr-state"), "sdr", !s.on ? "off" : ["missing", "error"].includes(s.state) ? "bad" : s.state === "listening" ? "good" : "off"],
      data.bridge.length > 0 && ["Linked channels", working ? working + " working" : "Paused until both radios are connected", "bridge", working ? "good" : "off"],
      ["Guest sending", data.sending ? "On. Guests with a code can send" : "Paused", "codes", data.sending ? "good" : "off"],
      window.kitBoard?.() && ["Message board", kitBoard()[0], "board", kitBoard()[1]],
      ["Kit bot", say("bot-state"), "kit-bot", data.bot ? "good" : "off"],
      ["Kit location", t.share === "off" ? "Not shared" : say("track-state"), "location", t.share === "off" ? "off" : "good"],
      ["Popups on the kit’s screen", !a.ready ? "Not running. They start when someone signs in to the kit’s desktop" : a.muted ? say("alert-state") : "On", "screen-alerts", a.ready && !a.muted ? "good" : "off"],
    ].filter(Boolean);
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
    for (const group of GROUPS) tabs.get(group[0]).hidden = !group[3] && empty(group);
    if (tabs.get(open[0]).hidden) { show(GROUPS[0]); return; }
    $("section-empty").hidden = !empty(open) || !open[3];
    $("section-empty").textContent = open[3] || "";
    if (!admin) return;
    overview();
    const air = data.air, pairing = data.bluetooth.pairing, job = data.flash.job, pin = pairing?.stage === "pin";
    if (air.bluetooth || air.mode || air.waiting || air.changing || air.moved) { if (!$("wireless").dataset.opened) { $("wireless").dataset.opened = "1"; $("wireless").open = true; } }
    else delete $("wireless").dataset.opened;
    const tab = tabs.get("radio-setup"), busy = open[0] !== "radio-setup" && (pin || Boolean(job));
    tab.classList.toggle("mesh-dot", busy);
    if (busy) tab.setAttribute("aria-label", "Radios: needs a look"); else tab.removeAttribute("aria-label");
  }
  const draw = render;
  render = function () { draw(); refresh(); };
  addEventListener("hashchange", () => follow(true));
  follow(false);
  const started = setInterval(() => { if (data) { clearInterval(started); follow(location.hash.length > 1); } }, 50);
})();
