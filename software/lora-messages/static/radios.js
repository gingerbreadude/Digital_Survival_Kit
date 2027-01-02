// Known radios: who has been heard, how often, and who sets off an alert.
// On the admin page the choices are for the kit's own screen and phone app alerts. Elsewhere they are for this device only.
(() => {
  const $ = id => document.getElementById(id), admin = document.querySelector("main").dataset.admin === "1", base = admin ? "/manager/mesh/" : "/mesh/";
  const element = (tag, text, name) => { const node = document.createElement(tag); if (text !== undefined) node.textContent = text; if (name) node.className = name; return node; };
  const read = (key, other) => { try { return {...other, ...JSON.parse(localStorage.getItem(key) ?? "{}")}; } catch { return other; } };
  let data = null, mine = read("kit-seen", {mode:"private", chosen:[], never:[]});
  const notice = text => { $("notice").textContent = text; $("notice").hidden = !text; };
  $("find").value = new URLSearchParams(location.search).get("find") ?? "";
  if ($("find").value) $("group").value = "all";
  function ago(at) {
    const minutes = Math.max(0, Math.round((data.now - at) / 60));
    return minutes < 1 ? "just now" : minutes < 60 ? minutes + " min ago" : minutes < 2880 ? Math.round(minutes / 60) + " h ago" : Math.round(minutes / 1440) + " days ago";
  }
  const many = (n, one, more) => n + " " + (n === 1 ? one : more);
  const choices = () => admin ? data.choices : mine;
  const alerts = r => { const c = choices(); return c.mode === "chosen" ? c.chosen.includes(r.id) : c.mode === "private" && r.known && !c.never.includes(r.id); };
  async function post(path, body) {
    const response = await fetch(base + path, {method:"POST", headers:{"Content-Type":"application/json", "X-Kit-Mesh-Request":"1"}, body:JSON.stringify(body), signal:AbortSignal.timeout(20000)});
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || "The kit could not do that.");
    return result;
  }
  async function change(key, value, node = "") {
    notice("");
    try {
      if (admin) await post("seen", {key, value, node});
      else {
        mine = read("kit-seen", {mode:"private", chosen:[], never:[]});
        if (key === "mode") mine.mode = value;
        else { mine.chosen = mine.chosen.filter(x => x !== node).concat(value ? node : []).slice(-200); mine.never = mine.never.filter(x => x !== node).concat(value ? [] : node).slice(-200); }
        localStorage.setItem("kit-seen", JSON.stringify(mine));
      }
    } catch (error) { notice(error.message); }
    load();
  }
  function bars(days) {
    const box = element("div", undefined, "seen-bars"), best = days.reduce((a, b) => a + (b > 0), 0);
    box.setAttribute("role", "img"); box.setAttribute("aria-label", "Heard on " + many(best, "day", "days") + " of the last 14. Today in " + many(days[13], "hour", "hours") + ".");
    days.forEach((hours, i) => { const bar = element("i"); bar.style.height = hours ? 12 + Math.min(24, hours) / 24 * 88 + "%" : "3px"; bar.className = hours ? "on" : ""; bar.title = (i === 13 ? "Last 24 hours" : many(13 - i, "day", "days") + " before that") + ": " + many(hours, "hour", "hours"); box.append(bar); });
    return box;
  }
  let drawn = "";
  function draw() {
    $("locked").hidden = !data.locked; $("alerts").hidden = $("list").hidden = data.locked;
    if (data.locked) return;
    const quiet = data.notices.any; $("quiet").hidden = !quiet; if ($("quiet").textContent !== quiet) $("quiet").textContent = quiet;
    const c = choices(), device = read("kit-alerts", {active:false, on:{}});
    if (document.activeElement !== $("mode")) $("mode").value = c.mode;
    if (admin && document.activeElement !== $("away")) $("away").value = c.away;
    const off = $("alerts-off"), silent = admin ? !data.on : !device.active || device.on.seen === false;
    off.hidden = !silent || c.mode === "off";
    if (!off.dataset.drawn) {
      off.dataset.drawn = "1";
      const link = element("a", admin ? "Turn on “Known radios coming on the air”" : "Turn on alerts on this device");
      link.href = admin ? "/manager/mesh/#screen-alerts" : "/mesh/#device";
      off.append(admin ? "The kit’s screen does not show these now. " : "Alerts are off on this device, so nothing pops up. ", link, ".");
    }
    const words = $("find").value.trim().toLowerCase(), group = $("group").value, order = $("order").value;
    const rows = data.radios.filter(r => (group === "all" || (group === "on" ? r.on : r.known)) && (!words || r.name.toLowerCase().includes(words) || r.id.toLowerCase().includes(words)));
    rows.sort((a, b) => order === "name" ? a.name.localeCompare(b.name) : order === "hours" ? b.hours - a.hours || b.packets - a.packets : b.last - a.last);
    $("count").textContent = many(data.radios.filter(r => r.known && r.on).length, "known radio", "known radios") + " on the air. " + (rows.length === data.radios.length ? "" : "Showing " + rows.length + " of " + data.radios.length + ".");
    const text = JSON.stringify([rows.map(r => [r, ago(r.last), alerts(r)]), c.mode]);
    if (text === drawn) return;
    drawn = text;
    const key = document.activeElement?.dataset?.key;
    $("radios").replaceChildren(...(rows.length ? rows : [null]).map(r => {
      const item = element("li");
      if (!r) { item.textContent = words ? "No radio matches." : group === "known" ? "No radio has been heard on your private channels in the last 30 days." : "No radio heard yet."; return item; }
      const about = element("div"), title = element("strong", r.name), side = element("div", undefined, "mesh-row"), label = element("label"), box = element("input"), map = element("a", "On the map", "mesh-button");
      about.append(title, element("span", r.on ? "On the air" : "Quiet", r.on ? "seen-on" : "seen-off"),
        element("div", ["Heard " + ago(r.last), r.on && data.now - r.since > 120 ? "here since " + ago(r.since).replace(" ago", "") : "", r.hops === 0 ? "direct" : r.hops ? many(r.hops, "hop", "hops") : "", r.battery ? (r.battery > 100 ? "powered" : "battery " + r.battery + "%") : ""].filter(Boolean).join(" · "), "muted"),
        element("div", "Last 30 days: came on the air " + many(r.times, "time", "times") + ", heard in " + many(r.hours, "hour", "hours") + ", " + many(r.packets, "packet", "packets") + ". First heard " + ago(r.first) + ".", "muted"),
        element("div", (r.net === "core" ? "MeshCore" : "Meshtastic") + (r.channels.length ? " · " + r.channels.join(", ") : "") + " · " + r.id, "muted"));
      box.type = "checkbox"; box.checked = alerts(r); box.disabled = c.mode === "off" || c.mode === "private" && !r.known; box.dataset.key = "a" + r.id;
      box.onchange = () => change("alert", box.checked, r.id);
      label.append(box, " Alert me"); label.title = box.disabled && c.mode !== "off" ? "Choose “Only radios I tick” to be alerted about this one" : "";
      map.href = "/maps/?radio=" + encodeURIComponent(r.id);
      side.append(label, map);
      if (admin) {
        const forget = element("button", "Forget"); forget.dataset.key = "f" + r.id; forget.setAttribute("aria-label", "Forget the history of " + r.name);
        forget.onclick = async () => { if (confirm("Delete the history of “" + r.name + "”? This cannot be undone. It appears again when the kit next hears it.")) { try { await post("seen", {key:"forget", node:r.id}); } catch (error) { notice(error.message); } load(); } };
        side.append(forget);
      }
      item.append(about, bars(r.days), side);
      return item;
    }));
    if (key) [...document.querySelectorAll("[data-key]")].find(n => n.dataset.key === key)?.focus({preventScroll:true});
  }
  async function load() {
    try {
      const response = await fetch(base + "radios.json", {cache:"no-store", signal:AbortSignal.timeout(8000)});
      if (!response.ok) throw new Error();
      data = await response.json(); if ($("notice").textContent === "Messages is not responding.") notice("");
      draw();
    } catch { notice("Messages is not responding."); }
  }
  $("mode").onchange = () => change("mode", $("mode").value);
  if (admin) $("away").onchange = () => change("away", Number($("away").value));
  $("find").oninput = $("group").onchange = $("order").onchange = () => { if (data) draw(); };
  (async function tick() { if (!document.hidden) await load(); setTimeout(tick, 15000); })();
})();
