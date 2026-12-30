const $ = id => document.getElementById(id);
const radio = new URL(location.href);
radio.protocol = "http:"; radio.port = "8092"; radio.pathname = "/"; radio.search = ""; radio.hash = "admin-note";
$("radio-admin").href = radio.href;

// Find a setting
$("find").oninput = () => {
  const words = $("find").value.toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);
  let any = false;
  for (const group of $("groups").children) {
    const title = group.querySelector("h2").textContent;
    let shown = 0;
    for (const item of group.querySelectorAll("[data-words]")) {
      const text = " " + (title + " " + item.textContent + " " + item.dataset.words).toLowerCase().replace(/[^a-z0-9]+/g, " ");
      item.hidden = !words.every(word => text.includes(" " + word));
      if (!item.hidden) shown++;
      if (item.tagName === "DETAILS") item.open = !item.hidden && words.length > 0;
    }
    group.hidden = !shown; any ||= shown > 0;
  }
  $("none").hidden = any;
};
$("find").onkeydown = event => {
  if (event.key !== "Enter") return;
  const found = [...$("groups").querySelectorAll("li[data-words]:not([hidden]) a")].filter(a => !a.closest("section").hidden);
  if ($("find").value.trim() && found.length === 1) found[0].click();
};

// What is working right now
let secure = null;
const certificate = () => {
  const left = secure?.given ? (secure.given.expires - Date.now() / 1000) / 86400 : 99;
  if (!secure || secure.prefer !== "given") return [];
  if (secure.kind === "own") return [[false, "Certificate not renewed. Using the kit’s own", "/manager/https/"]];
  return left < 21 ? [[false, "Certificate ends in " + Math.max(0, Math.floor(left)) + " days", "/manager/https/"]] : [];
};
const rows = d => {
  const gps = d.fix_age !== null && d.fix_age < 10, low = d.free < 10 * 1073741824;
  return [
    [gps, gps ? "GPS has a fix" : "GPS has no fix", "/health/"],
    [Boolean(d.clock), d.clock ? "Time from " + d.clock : "Time is not synchronized", "/clock/"],
    [d.radio, d.radio ? "Radio page is up" : "Radio page is down", "/health/"],
    [Boolean(d.mesh?.connected), d.mesh?.connected ? "LoRa radio connected" : "No LoRa radio connected", "/manager/mesh/"],
    [!low, (d.free / 1073741824).toFixed(0) + " GiB free", "/health/"],
    ...certificate(),
  ];
};
let drawn = "";
async function refresh() {
  let list;
  try {
    const response = await fetch("/health/status.json", {cache:"no-store", signal:AbortSignal.timeout(4000)});
    if (!response.ok) throw new Error();
    const d = await response.json(), now = Date.parse(response.headers.get("Date")) / 1000;
    if (!Number.isFinite(now) || Math.abs(now - d.sample) > 20) throw new Error();
    try { const r = await fetch("/trust/info.json", {cache:"no-store", signal:AbortSignal.timeout(3000)}); secure = r.ok ? await r.json() : null; } catch {}
    list = rows(d);
  } catch { list = [[false, "The kit’s status is not available", "/health/"]]; }
  if (JSON.stringify(list) !== drawn) {
    drawn = JSON.stringify(list);
    $("now").replaceChildren(...list.map(([good, text, href]) => {
      const item = document.createElement("li"), link = document.createElement("a");
      item.className = good ? "good" : "bad"; link.href = href; link.textContent = text; item.append(link);
      return item;
    }));
  }
  setTimeout(refresh, 5000);
}
refresh();
