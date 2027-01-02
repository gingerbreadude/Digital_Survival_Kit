const $ = id => document.getElementById(id);
// Only what this account may open. The kit refuses the rest anyway
(async () => {
  let me;
  try { me = await (await fetch("/login/state.json", {cache: "no-store"})).json(); } catch { return; }
  if (!me.in || !me.closed) return;
  for (const item of document.querySelectorAll("#groups li")) {
    const path = new URL(item.querySelector("a").href).pathname, areas = item.dataset.area?.split(" ");
    if (me.closed.includes(path) || areas && !areas.some(area => me.rights.includes(area))) item.remove();
  }
  for (const group of document.querySelectorAll("#groups > section")) if (!group.querySelector("li")) group.remove();
  if ($("find").value.trim()) $("find").oninput();
})();

// Groups can be folded. This browser remembers it
const folded = () => { try { return JSON.parse(localStorage.getItem("kit-admin-folded")) || []; } catch { return []; } };
for (const group of document.querySelectorAll("#groups > section")) {
  const title = group.querySelector("h2"), name = title.textContent, button = document.createElement("button");
  const show = closed => { group.classList.toggle("folded", closed); button.setAttribute("aria-expanded", String(!closed)); };
  button.type = "button"; button.className = "fold"; button.textContent = name; title.replaceChildren(button); show(folded().includes(name));
  button.onclick = () => { const closed = !group.classList.contains("folded"); show(closed); try { localStorage.setItem("kit-admin-folded", JSON.stringify([...folded().filter(n => n !== name), ...closed ? [name] : []])); } catch {} };
}

// Find a setting. Titles count most, then descriptions and keywords. Words that mean the same count least
const SAME = ["restore recover recovery rebuild reinstall rescue", "backup clone duplicate image copy", "battery power energy runtime", "gps gnss satellite satellites position location", "radio sdr receiver frequency", "mesh lora meshtastic meshcore",
  "permission permissions account accounts user users access rights", "notification notifications alert alerts sound sounds popup", "storage disk drive space", "audit log logs logging history activity", "certificate https encryption tls", "wifi wireless hotspot network networks", "password passwords passcode", "temperature fan cooling heat", "update updates upgrade"].map(words => words.split(" "));
const split = text => text.toLowerCase().replace(/wi-fi/g, "wifi").split(/[^a-z0-9]+/).filter(Boolean);
// 10: the word is in the title. 5: a keyword. 1 to 3: only part of a word, or a word with the same meaning
const score = (word, title, about, keys) => {
  const starts = list => list.some(w => w.startsWith(word));
  if (title.includes(word)) return 10;
  if (starts(title)) return 8;
  const same = word.length < 3 ? [] : SAME.filter(group => group.some(w => w === word || word.length > 3 && w.startsWith(word))).flat();
  const more = same.some(w => title.includes(w)) ? 2 : 0;
  if (keys.includes(word)) return (about.includes(word) ? 6 : 5) + more;
  if (about.includes(word)) return 4 + more;
  if (starts(keys) || starts(about)) return 3 + more;
  return more ? more : same.some(w => keys.includes(w)) ? 1 : 0;
};
const FILLER = new Set("a an the to of my how do i can in on for and is where what".split(" "));
const search = text => {
  const all = split(text), useful = all.filter(w => !FILLER.has(w)), words = useful.length ? useful : all, phrase = words.join(" ");
  const found = [...document.querySelectorAll("#groups [data-words]")].map((item, at) => {
    const head = item.querySelector("strong, summary"), title = split(head.textContent), about = split(item.querySelector("a > span")?.textContent ?? ""), keys = split(item.dataset.words);
    const own = words.map(word => score(word, title, about, keys)), side = split(item.dataset.with ?? "");
    // data-with: words that fit here only next to one that is about this item, such as "restore" next to "radio"
    const points = own.map((n, i) => side.includes(words[i]) ? own.some((m, k) => k !== i && m >= 3) ? Math.max(n, 5) : 0 : n);
    const name = title.join(" "), exact = name === phrase ? 20 : name.startsWith(phrase) ? 10 : words.length > 1 && ` ${name} ${about.filter(w => !FILLER.has(w)).join(" ")} `.includes(` ${phrase} `) ? 5 : 0;
    return {item, at, points: points.every(Boolean) ? points.reduce((a, b) => a + b, 0) + exact : 0};
  }).filter(f => f.points).sort((a, b) => b.points - a.points || a.at - b.at);
  return found.some(f => f.points >= 3 * words.length) ? found.filter(f => f.points > words.length) : found;      // Good matches push out the weakest ones
};
$("find").oninput = () => {
  const text = $("find").value.trim(), found = text ? search(text) : [];
  $("groups").hidden = Boolean(text); $("results").hidden = !found.length; $("none").hidden = !text || Boolean(found.length);
  $("results").querySelector("ul").replaceChildren(...found.map(({item}) => {
    if (item.tagName !== "DETAILS") return item.cloneNode(true);
    const row = document.createElement("li"), copy = item.cloneNode(true); copy.open = found.length === 1; row.append(copy); return row;
  }));
  if (text && !found.length) {
    const tip = word => { const b = document.createElement("button"); b.type = "button"; b.textContent = word; b.onclick = () => { $("find").value = word; $("find").oninput(); $("find").focus(); }; return b; };
    const link = (href, words) => { const a = document.createElement("a"); a.href = href; a.textContent = words; return a; }, tips = document.createElement("span"); tips.className = "join-tools"; tips.append(...["backup", "restore", "accounts", "radio", "network", "storage"].map(tip));
    $("none").replaceChildren(`Nothing here matches “${text}”, or your account does not manage it. Try one word, such as:`, tips, "How-to pages are in the ", link("/manager/wiki/", "admin guide"), " and the ", link("/wiki/", "kit guide"), ".");
  }
};
$("find").onkeydown = event => {
  const first = $("results").querySelector("a");
  if (event.key === "Enter" && $("find").value.trim() && !$("results").hidden && first) first.click();
};

// What is working right now
let secure = null;
const certificate = () => {
  const left = secure?.given ? (secure.given.expires - Date.now() / 1000) / 86400 : 99;
  if (!secure || secure.prefer !== "given") return [];
  if (secure.kind === "own") return [[false, "Certificate not renewed. Using the kit’s own", "/manager/https/"]];
  return left < 21 ? [[false, "Certificate ends in " + Math.max(0, Math.floor(left)) + " days", "/manager/https/"]] : [];
};
let held = 0, heldAt = 0;
const waiting = () => held ? [[false, held === 1 ? "A file from a user waits for you" : held + " files from users wait for you", "/manager/add/"]] : [];
let care = null, cared = 0;                                       // Only for accounts that manage backups
const recovery = () => {
  if (!care?.ready) return [];
  const last = Math.max(care.last_backup?.at ?? 0, care.last_full?.at ?? 0), days = Math.floor((care.now - last) / 86400), stage = care.recovery?.stage, page = "/manager/care/#backup";
  return [
    ...(care.attention ?? []).map(a => [false, a.title, "/manager/care/"]),
    [last > 0 && days <= 30, !last ? "No backup yet" : days < 1 ? "Backed up today" : `Last backup ${days} day${days === 1 ? "" : "s"} ago`, page],
    ...stage ? [[["checked", "tested"].includes(stage) && care.recovery.trial !== false, {missing: "Offline recovery: parts are missing", stored: "Offline recovery: not checked", checked: care.recovery.trial === false ? "Offline recovery: the trial failed" : "Offline recovery: parts checked", tested: "Offline recovery is ready"}[stage], page]] : [],
    ...care.restart ? [[false, "Restart to finish an update", "/manager/care/#power"]] : [],
  ];
};
const rows = d => {
  const gps = d.fix_age !== null && d.fix_age < 10, low = d.free < 10 * 1073741824;
  return [
    [gps, gps ? "GPS has a fix" : "GPS has no fix", "/health/"],
    [Boolean(d.clock), d.clock ? "Time from " + d.clock : "Time is not synchronized", "/clock/"],
    [d.radio, d.radio ? "Radio page is up" : "Radio page is down", "/health/"],
    [Boolean(d.mesh?.connected), d.mesh?.connected ? "LoRa radio connected" : "No LoRa radio connected", "/manager/mesh/"],
    [!low, (d.free / 1073741824).toFixed(0) + " GiB free", "/health/"],
    ...certificate(), ...recovery(), ...waiting(),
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
    if (care !== false && Date.now() - cared > 60000) try { const r = await fetch("/manager/mesh/care.json", {cache:"no-store", signal:AbortSignal.timeout(8000)}); cared = Date.now(); care = r.ok ? await r.json() : [401, 403].includes(r.status) ? false : null; } catch { care = null; }
    if (held !== null && Date.now() - heldAt > 60000) try { const r = await fetch("/manager/mesh/add.json", {cache:"no-store", signal:AbortSignal.timeout(8000)}); heldAt = Date.now(); held = r.ok ? (await r.json()).jobs.filter(j => j.state === "held").length : [401, 403].includes(r.status) ? null : 0; } catch { held = 0; }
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
