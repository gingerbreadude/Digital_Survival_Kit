// Audit log: who did what, and when
(() => {
  const $ = id => document.getElementById(id), el = (tag, text, kind) => { const e = document.createElement(tag); if (text !== undefined) e.textContent = text; if (kind) e.className = kind; return e; };
  const when = at => new Date(at * 1000).toLocaleString([], {month:"short", day:"numeric", hour:"numeric", minute:"2-digit"}), dayName = at => new Date(at * 1000).toLocaleDateString([], {weekday:"short", month:"short", day:"numeric"});
  const count = (n, one, many) => `${n.toLocaleString()} ${n === 1 ? one : many}`;
  let day = 0, last = 0, asked = 0, timer;
  const say = text => { $("said").hidden = !text; $("said").textContent = text; };
  const chosen = () => {
    const q = new URLSearchParams({days: $("days").value, zone: -new Date().getTimezoneOffset()});
    for (const [name, id] of [["sort", "sort"], ["who", "who"], ["q", "find"]]) if ($(id).value.trim()) q.set(name, $(id).value.trim());
    if (day) q.set("day", day);
    return q;
  };
  const line = r => {
    const tr = el("tr"), what = el("td", (r.alert ? "⚠ " : "") + r.what, r.alert ? "bad" : ""), from = el("td", r.client);
    if (r.target) what.append(el("small", r.target));
    if (r.device) from.append(el("small", r.device));
    tr.append(el("td", when(r.at)), el("td", r.who || "–"), what, from);
    return tr;
  };
  const tile = (name, n, note, sort) => {
    const li = el("li"), b = el("button"); b.type = "button"; b.append(el("span", name), el("strong", n.toLocaleString()), el("small", note));
    b.setAttribute("aria-pressed", String($("sort").value === sort)); b.onclick = () => { $("sort").value = $("sort").value === sort ? "" : sort; load(); };
    li.append(b); return li;
  };
  const chart = days => {
    const most = Math.max(1, ...days.map(d => d.n)), box = $("chart"), known = new Map(days.map(d => [new Date(d.at * 1000).toDateString(), d])), all = [], length = day ? 1 : Number($("days").value);
    const today = new Date(); today.setHours(12, 0, 0, 0);
    const first = day ? new Date((day + 43200) * 1000) : new Date(today); if (!day) first.setDate(first.getDate() - length);
    for (const d = new Date(first); d <= (day ? first : today); d.setDate(d.getDate() + 1)) { const start = new Date(d); start.setHours(0, 0, 0, 0); all.push({at: start / 1000, n: (known.get(d.toDateString()) || {n: 0}).n}); }
    const shown = length > 90 ? all.slice(-90) : all;
    box.replaceChildren(...shown.map((d, i) => {
      const b = el("button"), bar = el("span"); b.type = "button"; bar.style.height = d.n ? Math.max(3, d.n / most * 100) + "%" : "0"; b.append(bar);
      const text = `${dayName(d.at)}: ${count(d.n, "entry", "entries")}`; b.setAttribute("aria-label", text); b.title = text;
      b.onmouseenter = b.onfocus = () => $("chart-tip").textContent = text; b.onclick = () => { day = day ? 0 : d.at; load(); };
      if (i === 0 || i === shown.length - 1) b.append(el("small", new Date(d.at * 1000).toLocaleDateString([], {month:"short", day:"numeric"})));
      return b;
    }));
    $("chart-title").textContent = day ? `Only ${dayName(day)}` : length > 90 ? "Entries each day, last 90 days" : "Entries each day";
    $("chart-tip").textContent = day ? "Select the bar again to see the whole period." : `Most on one day: ${most.toLocaleString()}. Select a day to see only that day.`;
  };
  async function load(older) {
    const mine = ++asked, q = chosen(); if (older) q.set("before", last);
    let d;
    try {
      const r = await fetch("/manager/audit/data.json?" + q, {cache: "no-store"});
      if (r.status === 401) { location.href = "/login/?next=/manager/audit/"; return; }
      if (!r.ok) throw new Error(r.status === 403 ? "Your account cannot see the audit log. The kit’s owner can allow it under Accounts & sign-ins." : "The kit could not read the log. Try again.");
      d = await r.json();
    } catch (error) { if (mine === asked) say(error instanceof TypeError ? "The kit does not answer. Check your connection, then try again." : error.message); return; }
    if (mine !== asked) return;
    say("");
    if (d.rows.length) last = d.rows[d.rows.length - 1].id;
    $("older").hidden = !d.more;
    if (older) { $("log").append(...d.rows.map(line)); $("count").dataset.shown = Number($("count").dataset.shown) + d.rows.length; }
    else {
      const s = d.sorts, n = key => s[key] || 0;
      $("log").replaceChildren(...d.rows.map(line)); $("count").dataset.shown = d.rows.length; $("count").dataset.total = d.total;
      $("tiles").replaceChildren(tile("Changes", n("change"), "Settings, files and radios", "change"), tile("Accounts & access", n("account"), "Accounts, rights and overrides", "account"), tile("Sign-ins", n("sign"), "In and out", "sign"),
        tile("Wrong tries", n("bad"), d.locked ? count(d.locked, "device is locked out now", "devices are locked out now") : "No device is locked out now", "bad"), tile("The kit itself", n("kit"), "Starts, backups and updates", "kit"));
      $("look").hidden = !d.look.length;
      $("look-list").replaceChildren(...d.look.map(r => { const li = el("li"), box = el("div"); box.append(el("strong", "⚠ " + r.what + (r.n > 1 ? `, ${r.n.toLocaleString()} times` : "")), el("small", [(r.n > 1 ? "last " : "") + when(r.at), r.who, r.client, r.target].filter(Boolean).join(" · "))); li.append(box); return li; }));
      $("people").replaceChildren(...d.people.sort((a, b) => b.changes - a.changes || b.last - a.last).map(p => { const tr = el("tr"), name = el("td"), b = el("button", p.name, "audit-name"); b.type = "button"; b.title = "Show only this account"; b.onclick = () => { $("who").value = p.name; load(); }; name.append(b); tr.append(name, el("td", p.changes.toLocaleString()), el("td", p.signs.toLocaleString()), el("td", when(p.last))); return tr; }));
      if (!d.people.length) { const tr = el("tr"), td = el("td", "No account did anything in this period."); td.colSpan = 4; tr.append(td); $("people").append(tr); }
      const who = $("who").value, names = [...new Set([...d.everyone, ...(who ? [who] : [])])];
      $("who").replaceChildren(new Option("Anyone", ""), ...names.map(name => new Option(name, name))); $("who").value = who;
      chart(d.days);
    }
    const shown = Number($("count").dataset.shown), total = Number($("count").dataset.total);
    $("count").textContent = total ? `Showing ${shown.toLocaleString()} of ${count(total, "entry", "entries")}, newest first.` : "Nothing matches. Choose a longer period, or clear the filters.";
    const filtered = day || $("sort").value || $("who").value || $("find").value.trim(); $("clear").hidden = !filtered;
    const file = chosen(); file.delete("zone"); $("save").href = "/manager/audit/log.csv?" + file;
  }
  $("filters").onsubmit = e => { e.preventDefault(); load(); };
  $("days").onchange = () => { day = 0; load(); }; $("sort").onchange = $("who").onchange = () => load();
  $("find").oninput = () => { clearTimeout(timer); timer = setTimeout(load, 300); };
  $("clear").onclick = () => { day = 0; $("sort").value = $("who").value = $("find").value = ""; load(); };
  $("older").onclick = () => load(true);
  const start = new URLSearchParams(location.search).get("sort"); if (start && [...$("sort").options].some(o => o.value === start)) $("sort").value = start;
  load();
})();
