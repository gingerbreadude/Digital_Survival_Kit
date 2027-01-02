const $ = id => document.getElementById(id);
const admin = document.querySelector("main").dataset.admin === "1";
const base = admin ? "/manager/mesh/" : "/mesh/";
const STATUS = {sending:"Sending…", relayed:"Picked up by another radio", delivered:"Delivered",
  unconfirmed:"Sent, but no radio confirmed it", failed:"Not sent", sent:"Sent", unknown:"Sent, delivery unknown", received:""};
const BOT = "bot";                                                 // The tab with all talk with the kit bot
let botWho = "", unreadNow = {};
let data = null, current = null, drawn = "", draftDm = null;

function notice(text) { $("notice").textContent = text; $("notice").hidden = !text; }
async function post(path, body = {}) {
  const response = await fetch(path, {method:"POST", headers:{"Content-Type":"application/json","X-Kit-Mesh-Request":"1"},
    body:JSON.stringify(body), signal:AbortSignal.timeout(path.endsWith("/radio") ? 45000 : 20000)});
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.error || "The kit could not complete that.");
  return result;
}
// Anything that affects security or privacy asks first and says why. Without that window nothing happens.
async function ask(question) {
  if (window.kitAsk) return kitAsk(question);
  notice("The confirmation window did not load, so nothing was changed. Reload the page and try again.");
  return false;
}
const HEARD = "Radio signals can be picked up by anyone in range and used to find where the kit is.";
async function act(work) {
  notice("");
  try { await work(); } catch (error) { notice(error.message || "The kit could not be reached."); }
  await load();
}
function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}
function ago(seconds) {
  if (!seconds) return "not heard yet";
  const minutes = Math.max(0, Math.round((data.now - seconds) / 60));
  return minutes < 1 ? "just now" : minutes < 60 ? minutes + " min ago" : minutes < 2880 ? Math.round(minutes / 60) + " h ago" : Math.round(minutes / 1440) + " days ago";
}
function conversations() {
  const list = data.channels.map(c => ({conv:c.conv, label:(c.public ? "" : "🔒 ") + c.name, live:true, public:c.public}));
  const add = (conv, label, live, open) => { if (!list.some(c => c.conv === conv)) list.push({conv, label, live, public:open}); };
  for (const [conv, name] of Object.entries(data.dms)) add(conv, "✉ " + name, true, false);
  if (draftDm && data.full) add(draftDm.conv, "✉ " + draftDm.name, true, false);
  // Keep history readable while the radio is unplugged or a channel is gone.
  for (const m of data.messages) if (!m.conv.startsWith("dm:"))
    add(m.conv, (m.conv.startsWith("prv:") ? "🔒 " : "") + m.conv.slice(4), false, m.conv.startsWith("pub:"));
  if (data.messages.some(m => m.bot) || data.bot && data.full && data.bot_tab) add(BOT, "🤖 Kit bot", false, false);
  return list;
}
const isIn = (m, conv) => conv === BOT ? m.bot : m.conv === conv && !m.bot;
// What this browser has read, shared with the message box in the bar (bar.js)
window.kitOpen = () => !document.hidden && $("chat").offsetParent !== null ? current : null;
function unread(list) {
  let reading = null;
  try { reading = JSON.parse(localStorage.getItem("kit-bar-read")); } catch {}
  const before = JSON.stringify(reading), last = c => Math.max(0, ...data.messages.filter(m => isIn(m, c)).map(m => m.id)), open = kitOpen();
  reading ??= {all:Math.max(0, ...data.messages.map(m => m.id))};
  for (const c of list) if (!c.conv.startsWith("dm:")) reading[c.conv] ??= last(c.conv);      // Opening a channel does not make its older messages new
  if (open) reading[open] = Math.max(reading[open] || 0, last(open));
  if (JSON.stringify(reading) !== before) {
    try { localStorage.setItem("kit-bar-read", JSON.stringify(reading)); top.dispatchEvent(new Event("kit-read")); } catch {}
  }
  return Object.fromEntries(list.map(c => [c.conv, data.messages.filter(m => isIn(m, c.conv) && (c.conv === BOT || !m.quiet) && (!m.outgoing || m.web) && m.id > Math.max(reading.all || 0, reading[c.conv] || 0)).length]));
}
let mayManage = false;                                               // Admins get a link from the bot's messages to its settings
fetch("/login/state.json", {cache:"no-store"}).then(r => r.json()).then(me => { mayManage = Boolean(me.in && me.rights?.some(r => r === "messages" || r === "lora")); }).catch(() => {});
function botPeople(messages) {                                     // Who wrote to the bot. Choosing one shows only that talk
  const box = $("bot-people"), people = new Map();
  box.hidden = current !== BOT || !messages.length;
  $("bot-manage").hidden = current !== BOT || !mayManage;
  if (box.hidden) return messages;
  for (const m of messages) if (m.peer) {
    const one = people.get(m.peer) || {name:data.nodes.find(n => n.id === m.peer)?.name || m.peer, count:0, at:0};
    if (!m.outgoing) { one.name = m.name; one.count++; } one.at = Math.max(one.at, m.at); people.set(m.peer, one);
  }
  if (!people.has(botWho)) botWho = "";
  const rows = [["", "Everyone"], ...[...people].sort((a, b) => b[1].at - a[1].at).map(([id, p]) => [id, p.name + " · " + p.count + " · " + ago(p.at)])], signature = JSON.stringify([rows, botWho]);
  if (box.dataset.drawn !== signature) {
    const focus = document.activeElement?.parentElement === box ? [...box.children].indexOf(document.activeElement) : -1;
    box.dataset.drawn = signature;
    box.replaceChildren(...rows.map(([id, label]) => { const pick = element("button", label); pick.type = "button"; pick.setAttribute("aria-pressed", id === botWho); pick.onclick = () => { botWho = id; render(); }; return pick; }));
    box.children[focus]?.focus();
  }
  return botWho ? messages.filter(m => m.peer === botWho) : messages;
}
const isKits = conv => data?.channels.some(c => c.conv === conv && c.net === "kits");
const isCore = conv => Boolean(conv && (conv.startsWith("dm:core:") || !conv.startsWith("dm:") && conv.endsWith(" (MeshCore)")));
const canPass = () => Boolean(data?.linked?.includes(current));
const written = () => { const text = $("text").value.trim(); return canPass() && $("important").checked && !/^!!/.test(text) ? "!! " + text : text; };
const PASSING = {waiting:"Waiting to be passed on", confirmed:"Passed on and confirmed by a radio", sent:"Passed on. MeshCore channels cannot confirm it", unconfirmed:"Passed on, not confirmed", failed:"NOT passed on", stopped:"Stopped"};
function showUrgent() {                                                // Important messages and what became of them
  const here = (data.urgent || []).filter(u => u.conv === current), fine = here.filter(u => ["confirmed", "sent"].includes(u.state)).slice(-2);
  const mine = here.filter(u => fine.includes(u) || !["confirmed", "sent"].includes(u.state)), signature = JSON.stringify(mine);
  $("important-row").hidden = !canPass();
  if ($("urgent").dataset.drawn === signature) return;
  $("urgent").dataset.drawn = signature;
  $("urgent").replaceChildren(...mine.map(u => {
    const bad = u.state === "failed" || u.state === "unconfirmed", item = element("div", undefined, bad ? "mesh-warn" : "muted"), clock = at => new Date(at * 1000).toLocaleTimeString([], {timeStyle:"short"});
    item.append(element("strong", "Important, " + clock(u.at) + ": "), (u.name ? u.name + ": " : "") + u.text, element("div",
      [(u.state === "sent" && u.why ? "Passed on" : PASSING[u.state]) + " · " + u.to, u.tries > 1 && u.state !== "unconfirmed" ? "sent " + u.tries + " times" : "", u.why, u.state === "waiting" ? "The kit keeps trying until " + clock(u.until) : ""].filter(Boolean).join(". ").replace(/\.\. /g, ". ")));
    if (admin && (bad || ["waiting", "stopped"].includes(u.state))) {
      const button = element("button", u.state === "waiting" ? "Stop trying" : "Try again"); button.type = "button";
      button.onclick = () => act(() => post(base + "bridge", {action:u.state === "waiting" ? "stop" : "retry", number:u.id}));
      item.append(button);
    }
    return item;
  }));
}
function count() {
  const used = new TextEncoder().encode($("author").value.trim() + ": " + written()).length;
  const left = (data ? data.channels.find(c => c.conv === current)?.max ?? (isCore(current) ? 158 : data.max) : 200) - used;
  $("count").textContent = left >= 0 ? left + " left" : -left + " too long";
  $("count").classList.toggle("over", left < 0);
  $("send").disabled = left < 0 || !data || !(isKits(current) || (isCore(current) ? data.core : data.radio).connected);
}
const megabytes = size => Math.max(1, Math.round(size / 1e6)) + " MB";
function showApps() {                                                 // What visitors can download
  const list = $("phone-app-list"), signature = JSON.stringify(data.apps);
  $("phone-apps").hidden = admin || !data.apps.length;
  if (admin || list.dataset.drawn === signature) return;
  list.dataset.drawn = signature;
  list.replaceChildren(...data.apps.map(a => {
    const item = element("li"), about = element("div"), get = element("a", "Download", "mesh-button"), more = element("details"), sum = element("code", a.sha256);
    get.href = "/mesh/apps/" + a.id + ".apk"; get.setAttribute("aria-label", "Download " + a.name);
    more.append(element("summary", "Check this file"), element("p", "SHA-256 checksum:", "muted"), sum,
      element("p", "To be sure, compare it with the checksum the app’s makers publish" + (a.source ? " at " + a.source : "") + ". " +
        (a.bundled ? "This is the copy the kit came with." : a.same_maker ? "Added by the kit operator. It is signed by the same makers as the copy the kit came with."
          : "Added by the kit operator. The kit cannot tell who made it, so install it only if you trust them."), "muted"));
    about.append(element("strong", a.name + " " + a.version), element("div", [a.about, megabytes(a.size)].filter(Boolean).join(" · "), "muted"), more);
    item.append(about, get);
    return item;
  }));
}
function showAppFiles() {                                             // The operator's choice of files
  const {groups, job} = data.app_files, list = $("app-files"), working = job?.state === "working", signature = JSON.stringify([groups, working]);
  $("app-job").hidden = !job; $("app-job-ok").hidden = working;
  if (job) {
    $("app-job-state").textContent = working ? "Getting the newest " + job.name + (job.percent === null ? "…" : ": " + job.percent + "%") : job.note;
    $("app-job-state").classList.toggle("mesh-warn", job.state === "failed");
  }
  if (list.dataset.drawn === signature) return;
  list.dataset.drawn = signature;
  list.replaceChildren(...groups.map(g => {
    const item = element("li"), about = element("div"), row = element("div", undefined, "mesh-row"), pick = element("select"), now = g.files.find(f => f.id === g.serve);
    pick.append(...g.files.map(f => new Option(f.version + (f.bundled ? " (came with the kit)" : f.same_maker ? " (same makers)" : " (maker not known)"), f.id)), new Option("Do not offer", ""));
    pick.value = g.serve; pick.setAttribute("aria-label", "Version of " + g.name + " to offer");
    pick.onchange = async () => { if (pick.value && !await ask({title:"Offer " + g.name + " " + pick.selectedOptions[0].textContent + "?", yes:"Offer it", why:APP_WHY})) { pick.value = g.serve; return; } act(() => post(base + "apps", {action:"choose", package:g.package, key:pick.value})); };
    about.append(element("strong", g.name), element("div", now ? "SHA-256 " + now.sha256 : "Not offered", "muted"));
    row.append(pick);
    if (g.latest) {
      const latest = element("button", "Get the newest");
      latest.disabled = working; latest.setAttribute("aria-label", "Get the newest " + g.name);
      latest.onclick = async () => await ask({title:"Get the newest " + g.name + " from the internet?", yes:"Use the internet", once:"internet", why:"The kit works offline. This contacts an outside site, which sees your internet address and which app you asked for. You are asked once per visit."}) && act(() => post(base + "apps", {action:"latest", package:g.package}));
      row.append(latest);
    }
    if (now && !now.bundled) {
      const drop = element("button", "Delete");
      drop.setAttribute("aria-label", "Delete " + g.name + " " + now.version);
      drop.onclick = () => confirm("Delete " + g.name + " " + now.version + " from the kit?") && act(() => post(base + "apps", {action:"delete", key:now.id}));
      row.append(drop);
    }
    item.append(about, row);
    return item;
  }));
}
const APP_WHY = "Guests trust the kit and install what it offers. A changed app could read their messages or spy on their phone. Use only a file from the app’s official site, and compare its SHA-256 checksum.";
function uploadApp() {
  const file = $("app-file").files[0], button = $("app-add").querySelector("button"), send = new XMLHttpRequest();
  if (!file) return;
  button.disabled = true; $("app-add-state").textContent = "Sending…";
  send.open("POST", base + "apps/upload");
  send.setRequestHeader("X-Kit-Mesh-Request", "1");
  send.setRequestHeader("Content-Type", "application/octet-stream");
  send.setRequestHeader("X-Expected-Sha256", $("app-sum").value.replace(/[^\x21-\x7e]/g, ""));
  send.upload.onprogress = event => { $("app-add-state").textContent = event.loaded < event.total ? "Sending: " + Math.floor(event.loaded * 100 / event.total) + "%" : "Checking the file…"; };
  send.onloadend = () => {
    let answer = {};
    try { answer = JSON.parse(send.responseText); } catch {}
    button.disabled = false;
    $("app-add-state").textContent = send.status === 200 ? "Added and now offered: " + answer.package + " " + answer.version + ". SHA-256 " + answer.sha256
      : answer.error || (send.status === 413 ? "That file is too large." : "The upload did not finish. Try again.");
    if (send.status === 200) $("app-add").reset();
    load();
  };
  send.send(file);
}
// The channels that the signed-in account opens
let keysDrawn = "";
function showKeys() {
  const box = $("my-keys"), mine = data.account, signature = JSON.stringify([mine, data.full, data.local, data.plain]);
  if (signature === keysDrawn) return;
  keysDrawn = signature; box.replaceChildren();
  if (admin || data.local || data.plain) return;
  if (!mine) {
    const line = element("p", "", "muted"), link = element("a", "Sign in"); link.href = "/login/?next=/mesh/";
    line.append(link, " first to keep codes with your account, for all your devices."); box.append(line); return;
  }
  box.append(element("p", "Signed in as " + mine.name + ". Codes you enter here are kept with your account.", "muted"));
  const list = element("ul", "", "mesh-links");
  const row = (name, about, conv) => {
    const item = element("li"), words = element("span", name + ": " + about); item.append(words);
    if (conv !== null) { const drop = element("button", "Remove"); drop.type = "button"; drop.setAttribute("aria-label", "Remove " + name + " from my account");
      drop.onclick = async () => await ask({title:"Remove " + name.replace("🔒 ", "") + " from your account?", yes:"Remove", why:"You need its access code to open it again, on all your devices."}) && act(async () => { await post("/mesh/keep", {do:"drop", conv}); notice("Removed from your account."); }); item.append(drop); }
    list.append(item);
  };
  if (mine.everything) row("Everything", "kept with your code", "");
  mine.kept.forEach(c => row("🔒 " + c.name, "kept with your code", c.conv)); mine.given.forEach(c => row("🔒 " + c.name, "opened for you by an admin", null));
  if (list.children.length) box.append(list);
  if (mine.loose) { const keep = element("button", "Keep this browser’s codes with my account"); keep.type = "button"; keep.onclick = () => act(async () => { await post("/mesh/keep", {do:"keep"}); notice("Kept with your account."); }); box.append(keep); }
}
// For admins: which channels each account opens
let accountsDrawn = "";
function showAccounts() {
  const all = data.accounts; $("accounts-box").hidden = !data.rights.includes("messages"); if ($("accounts-box").hidden) return;
  const pick = $("account-who"), channels = data.channel_codes, signature = JSON.stringify([all, channels.map(c => [c.conv, c.name]), pick.value]);
  if (signature === accountsDrawn) return;
  const focus = document.activeElement?.dataset?.give, chosen = pick.value;
  $("accounts-pick").hidden = !all?.length; $("accounts-none").textContent = !all ? "The kit cannot list the accounts right now." : all.length ? "" : "There are no accounts yet. The kit’s owner adds them under Accounts & sign-ins.";
  pick.replaceChildren(...(all || []).map(a => new Option(a.name, a.id))); if ((all || []).some(a => a.id === chosen)) pick.value = chosen;
  accountsDrawn = JSON.stringify([all, channels.map(c => [c.conv, c.name]), pick.value]);
  const one = (all || []).find(a => a.id === pick.value), box = $("account-channels"); box.replaceChildren(); $("account-note").textContent = "";
  if (!one) return;
  if (one.all) { $("account-note").textContent = one.name + " is an admin for messages or LoRa radios, so every channel is open already."; return; }
  const tick = (conv, name, on, hint) => {
    const label = element("label"), check = element("input"); check.type = "checkbox"; check.checked = on; check.dataset.give = conv || "all";
    check.onchange = async () => {
      const give = check.checked;
      const sure = await ask(give ? {title:"Open " + name + " for " + one.name + "?", yes:"Open channel", why:one.name + " can read this channel, also older messages, and write in it, on every device they sign in on. A new access code does not change that: untick it here to end it."}
        : {title:"Take " + name + " back from " + one.name + "?", yes:"Take back", why:"It closes on all their devices. If they know the access code they can enter it again, and phone alerts they set up keep coming. Replace the code to stop both."});
      if (!sure) { check.checked = !give; return; }
      accountsDrawn = ""; await act(async () => { await post(base + "account", {id:one.id, conv, on:give}); notice(give ? name + " is open for " + one.name + "." : name + " is closed for " + one.name + "."); });
    };
    label.append(check, " " + name + (hint ? " (" + hint + ")" : "")); box.append(label);
  };
  if (one.everything) tick("", "Everything", true, "with the Everything code, also direct messages");
  channels.forEach(c => tick(c.conv, c.name, one.given.includes(c.conv) || one.kept.includes(c.conv), one.given.includes(c.conv) ? "" : one.kept.includes(c.conv) ? "with their code" : ""));
  if (!channels.length) $("account-note").textContent = "There are no private channels yet.";
  if (focus) box.querySelector('[data-give="' + CSS.escape(focus) + '"]')?.focus();
}
let codesDrawn = "", bared = "", baredTimer;      // bared: the Everything code while it is shown
function bare(code) {
  clearTimeout(baredTimer); bared = code; codesDrawn = "";
  if (code) baredTimer = setTimeout(() => bare(""), 60000);
  if (data) showCodes(data.local ? $("kit-codes") : $("all-codes"), !data.local);
}
function showCodes(box, editable) {
  const codes = [...data.channel_codes.map(c => [c.conv, "🔒 " + c.name, c.code]), ["", "Everything", data.code ? bared || "••••••••" : "Not shown yet. Enter it once on any phone, or make a new one under Manage."]];
  const signature = JSON.stringify([codes, data.code_id]), refocus = document.activeElement?.id === "bare-code";
  if (signature === codesDrawn) return;
  codesDrawn = signature;
  box.replaceChildren(...codes.map(([conv, name, code]) => {
    const row = element("div");
    row.append(element("dt", name), element("dd", code));
    if (!conv && data.code) {
      const peek = element("button", bared ? "Hide" : "Show");
      peek.id = "bare-code"; peek.type = "button"; peek.setAttribute("aria-label", peek.textContent + " the Everything code");
      peek.onclick = () => bared ? bare("") : act(async () => { bare((await post(base + "code-show", {})).code); });
      if (!bared) row.children[1].setAttribute("aria-label", "Hidden");
      row.append(peek);
    }
    if (editable) {
      const button = element("button", "New code");
      button.setAttribute("aria-label", "New code for " + name);
      button.onclick = async () => await ask({title:"Replace the code for " + name.replace("🔒 ", "") + "?", yes:"Replace code",
        why:conv ? "The old code stops working, so everyone who used it loses this channel here until you give them the new one. Accounts that an admin opened the channel for keep it. It does not remove the channel from people’s own radios."
          : "This code opens every private channel and all direct messages. The old one stops working for everyone. Give the new one only to people who should read everything."}) && act(async () => {
        await post(base + "code", {conv});
        if (!conv) bare("");
        notice(conv ? "New code created." : "New code created. Select Show to see it.");
      });
      row.append(button);
    }
    return row;
  }));
  if (refocus) $("bare-code")?.focus();
}
addEventListener("pagehide", () => { if (bared) bare(""); });
const WIFI_NOTE = "The radio joins the kit’s Wi-Fi and its own Bluetooth turns off, so phones can no longer connect to it. " +
  "Guests on the kit’s Wi-Fi are kept away from it and from each other’s devices. " +
  "Someone who has the Wi-Fi password and special tools could still record the radio’s traffic, including private channel keys.";
const WIFI_WHY = "The kit’s Wi-Fi password is saved on the radio, so anyone who takes the radio could join the kit’s Wi-Fi.";
const MOVE_NOTE = "The Pi has one antenna for Wi-Fi and Bluetooth, so its 2.4 GHz Wi-Fi must be turned off while Bluetooth is on. The hotspot moves to 5 GHz: same name and password, but shorter range, and older 2.4 GHz-only devices cannot join. Everyone drops off for a few seconds. If this device cannot rejoin, use the kit’s own screen.";
const LINK = {connected:"Connected", connecting:"Connecting…", held:"Disconnected by you", broken:"Needs pairing again: forget it, then search", flashing:"Being set up"};
const KIND = {meshtastic:"Works with this kit’s messages and map, and with the Meshtastic phone app.",
  meshcore:"Works with the MeshCore phone app by Bluetooth. Choose the other version if this kit should use the radio.",
  meshcore_usb:"The kit can use it by USB, next to its Meshtastic radio, and pass messages between the two networks.",
  meshcore_repeater:"Passes on MeshCore messages for everyone in range, so they reach farther. It works on its own, high up and with steady power. The kit and phones cannot send messages through it by USB or Bluetooth."};
function setTune(tune) { ["mhz", "khz", "sf", "cr"].forEach((k, i) => { $("tune-" + k).value = tune[i]; }); }
function options(select, list, value) {
  const drawn = JSON.stringify(list);
  if (select.dataset.drawn === drawn) return;                       // Leaves a choice alone
  const before = select.dataset.drawn ? select.value : value;
  select.dataset.drawn = drawn;
  select.replaceChildren(...list.map(([key, name]) => new Option(name, key)));
  if (list.some(([key]) => key === before)) select.value = before;
}
function showFirmware(fw, flashing) {
  const job = fw.job, working = job?.state === "working", signature = JSON.stringify([fw, flashing]);
  $("fw").hidden = !fw.makers.length;
  if ($("fw-list").dataset.drawn === signature) return;
  $("fw-list").dataset.drawn = signature;
  $("fw-state").hidden = !job; $("fw-state").classList.toggle("mesh-warn", job?.state === "failed");
  $("fw-state").textContent = !job ? "" : working ? "Getting " + job.name + " firmware" + (job.percent === null ? "…" : ": " + job.percent + "%") : job.note;
  $("fw-list").replaceChildren(...fw.makers.map(m => {
    const item = element("li"), row = element("div", undefined, "mesh-row"), pick = element("select"), latest = element("button", "Get the newest");
    pick.append(...m.versions.map(v => new Option(v.version + (v.id ? "" : " (came with the kit)"), v.id))); pick.value = m.use; pick.disabled = flashing || working;
    pick.setAttribute("aria-label", m.name + " version for new radios");
    pick.onchange = () => act(() => post(base + "flash", {action:"version", key:m.maker, version:pick.value}));
    latest.type = "button"; latest.disabled = working; latest.setAttribute("aria-label", "Get the newest " + m.name + " firmware");
    latest.onclick = async () => await ask({title:"Get the newest " + m.name + " firmware from the internet?", about:m.maker === "meshtastic" ? "The download is about 200 MB. The kit keeps about 17 MB of it." : "The download is about 8 MB.", yes:"Use the internet", once:"internet", why:"The kit works offline. This contacts an outside site, which sees your internet address and which firmware you asked for. You are asked once per visit."}) && act(() => post(base + "flash", {action:"latest", key:m.maker}));
    row.append(pick, latest);
    if (m.use) {
      const drop = element("button", "Delete"); drop.type = "button"; drop.disabled = flashing || working; drop.setAttribute("aria-label", "Delete the chosen " + m.name + " version");
      drop.onclick = () => confirm("Delete this version of " + m.name + "? New radios get the one that came with the kit.") && act(() => post(base + "flash", {action:"remove", key:m.use}));
      row.append(drop);
    }
    item.append(element("strong", m.name), row);
    return item;
  }));
}
function showFlash() {
  const f = data.flash, job = f.job, working = job?.state === "working", plugged = f.radios.length > 0;
  $("flash").hidden = !f.ready;
  $("flash-none").hidden = plugged || !!job; $("flash-form").hidden = !plugged || !!job;
  options($("flash-radio"), f.radios.map(r => [r.key, r.name + " (" + r.id + ")"]));
  options($("flash-kind"), f.kinds.map(([key, name, version]) => [key, name + " " + version]), "meshtastic");
  options($("flash-region"), f.regions, f.region || "us");
  $("flash-about").textContent = KIND[$("flash-kind").value] || "";
  $("flash-secret-row").hidden = $("flash-kind").value !== "meshcore_repeater"; $("flash-secret").required = !$("flash-secret-row").hidden;
  showFirmware(f.firmware, working);
  $("flash-job").hidden = !job;
  if (job) {
    const text = working ? job.step + (job.percent === null ? "…" : ": " + job.percent + "%") + " Keep the radio plugged in." : job.note;
    if ($("flash-state").textContent !== text) $("flash-state").textContent = text;
    $("flash-state").classList.toggle("mesh-warn", job.state === "failed");
    $("flash-bar").hidden = !working; $("flash-ok").hidden = working;
    if (job.percent === null) $("flash-bar").removeAttribute("value"); else $("flash-bar").value = job.percent;
  }
  const signature = JSON.stringify([f.copies, working]);
  if ($("flash-copies").dataset.drawn === signature) return;
  $("flash-copies").dataset.drawn = signature;
  $("flash-saved").hidden = !f.copies.length;
  $("flash-copies").replaceChildren(...f.copies.map(c => {
    const item = element("li"), about = element("div"), row = element("div", undefined, "mesh-row"), when = new Date(c.at * 1000).toLocaleString([], {dateStyle:"medium", timeStyle:"short"});
    about.append(element("strong", c.name + " · " + c.kind), element("div", when + (c.here ? "" : " · plug in this radio to put it back"), "muted"));
    const back = element("button", "Put back"), drop = element("button", "Delete");
    back.disabled = !c.here || working; drop.disabled = working;
    back.setAttribute("aria-label", "Put back " + c.name + " from " + when); drop.setAttribute("aria-label", "Delete the copy of " + c.name + " from " + when);
    back.onclick = async () => await ask({title:"Put back the copy of " + c.name + "?", about:"Replaces everything on this radio with the copy from " + when + ".", yes:"Put back", why:"The radio gets back its old name, channel keys and location settings. Keys you have replaced since then return too, and the radio may share its location again."}) && act(() => post(base + "flash", {action:"restore", key:c.id}));
    drop.onclick = () => confirm("Delete this copy of “" + c.name + "”? This cannot be undone.") && act(() => post(base + "flash", {action:"delete", key:c.id}));
    row.append(back, drop); item.append(about, row);
    return item;
  }));
}
function showRadios() {
  const bt = data.bluetooth, pairing = bt.pairing, busy = pairing && ["connecting", "pin", "checking"].includes(pairing.stage);
  $("radio-auto").checked = data.radio_auto; $("radio-new").checked = data.radio_new; $("radio-new").disabled = !data.radio_auto;
  const rows = data.links.map(l => ({...l, last:l.last ? ago(l.last) : ""})), signature = JSON.stringify([rows, data.radio_auto]);
  if ($("links").dataset.drawn !== signature) {
    $("links").dataset.drawn = signature;
    $("links").replaceChildren(...rows.map(l => {
      const item = element("li"), about = element("div"), row = element("div", undefined, "mesh-row"); item.dataset.find = [l.node, l.key].filter(Boolean).join(" ");
      const via = {usb:"USB", wifi:"Wi-Fi", bt:"Bluetooth"}[l.kind];
      const other = l.mesh && l.mesh !== "meshcore";
      const state = l.mesh === "meshcore_repeater" && l.state !== "flashing" ? "A MeshCore repeater. It works on its own, so the kit does not use it" : l.mesh === "meshcore_phone" && l.state !== "flashing" ? "Set up for a phone, so the kit cannot use it" : other && l.state !== "flashing" ? "The kit cannot use this radio’s firmware" : l.mesh && l.silent && !["connected", "flashing", "held", "away"].includes(l.state) ? "Not answering. The phone version of MeshCore does not work by USB" : LINK[l.state] || (l.state === "away" ? "Not plugged in" : l.kind === "bt" && !data.air.bluetooth ? "Bluetooth is off" : l.kind !== "usb" ? (l.auto && data.radio_auto ? "Not connected. Connects when in range" : "Not connected") : "Plugged in, not connected");
      about.append(element("strong", l.name + " · " + (l.mesh === "meshcore" ? "MeshCore, " : "") + via), element("div", [l.home ? "The kit’s own radio" : "", state, l.last && l.state !== "connected" ? "last used " + l.last : ""].filter(Boolean).join(" · "), "muted"));
      const button = (text, action, question) => {
        const node = element("button", text);
        node.setAttribute("aria-label", text + " " + l.name + " by " + via);
        node.onclick = async () => (!question || (typeof question === "string" ? confirm(question) : await ask(question))) && act(() => post(base + "radio", {action, key:l.key}));
        row.append(node);
      };
      if (l.known && !other && l.state !== "flashing") {
        const label = element("label"), box = element("input");
        box.type = "checkbox"; box.checked = l.auto; box.disabled = !data.radio_auto;
        box.setAttribute("aria-label", "Connect to " + l.name + " by " + via + " automatically");
        box.onchange = () => act(() => post(base + "radio", {action:box.checked ? "auto" : "manual", key:l.key}));
        label.append(box, " Automatic"); row.append(label);
      }
      if (["connected", "connecting"].includes(l.state)) button("Disconnect", "disconnect");
      else if (!other && !["away", "broken", "flashing"].includes(l.state) && !(l.kind === "bt" && !data.air.bluetooth)) button("Connect", "connect");
      if (l.can_move && !l.mesh && !l.has_wifi) button("Move to Wi-Fi", "to_wifi", {title:"Move " + l.name + " to the kit’s Wi-Fi?", about:"The hotspot restarts, so everyone on it drops off for a few seconds.", yes:"Move to Wi-Fi", why:WIFI_WHY + " " + WIFI_NOTE});
      if (l.has_wifi) button("Turn off its Wi-Fi", "from_wifi", "Turn off Wi-Fi on “" + l.name + "”? Its Bluetooth comes back on after it restarts." + (l.kind === "wifi" ? " The kit will lose it until you connect it by USB or Bluetooth." : ""));
      if (l.known && l.state !== "flashing") button("Forget", "forget", "Forget “" + l.name + "” by " + via + "?" + ({bt:" You will need to pair it again to use it.", wifi:" It stays on the kit’s Wi-Fi until you turn that off on the radio."}[l.kind] || ""));
      item.append(about, row);
      return item;
    }));
    if (!rows.length) $("links").append(element("li", "No radios yet. Plug one in, or add one by Bluetooth.", "muted"));
  }
  const me = data.radio, named = JSON.stringify([me.id, me.name, me.short]);
  $("name-form").hidden = !me.connected;
  if (me.connected && $("name-form").dataset.drawn !== named) {      // Leaves half-typed names alone
    $("name-form").dataset.drawn = named;
    $("radio-name").value = me.name || ""; $("radio-short").value = me.short || "";
  }
  const core = data.core, titled = JSON.stringify([core.id, core.name]);
  $("core-form").hidden = !core.connected; $("core-home").hidden = core.home;
  $("core-state").textContent = "Uses " + core.mhz + " MHz. Its name is part of every message it sends. Announce it so MeshCore users nearby can send it private messages." +
    (core.home ? "" : " The bot and channel links are off because this is not the kit’s own MeshCore radio.");
  if (core.connected && $("core-form").dataset.drawn !== titled) { $("core-form").dataset.drawn = titled; $("core-name").value = core.name; }
  $("core-tune").hidden = !core.connected;
  if (core.connected && $("core-tune").dataset.drawn !== JSON.stringify(core.tune)) { $("core-tune").dataset.drawn = JSON.stringify(core.tune); setTune(core.tune); $("tune-place").value = ""; }
  const air = data.air;
  $("air-state").textContent = air.changing === "5ghz" ? "Moving the kit’s Wi-Fi to 5 GHz. Rejoin it if this page stops responding."
    : air.changing ? "Restarting the kit’s 2.4 GHz Wi-Fi. Rejoin it if this page stops responding."
    : air.waiting ? "Waiting for “" + air.waiting + "” to join the kit’s Wi-Fi. This can take 2 minutes. If it never appears, plug it in by USB and turn off its Wi-Fi above."
    : air.note ? air.note
    : air.mode === "wifi" ? "Pair the radio below. The kit then moves it to Wi-Fi and brings its 2.4 GHz hotspot back by itself."
    : air.moved ? "Bluetooth is on, and the kit’s 2.4 GHz Wi-Fi is off. The hotspot is on 5 GHz until you turn Bluetooth off."
    : air.bluetooth ? "Bluetooth is available."
    : "Wi-Fi setup uses Bluetooth once, then the radio joins the kit’s Wi-Fi and 2.4 GHz stays on. Connecting over Bluetooth keeps 2.4 GHz Wi-Fi off for as long as you use it.";
  $("air-wifi").hidden = $("air-bt").hidden = Boolean(air.moved || air.changing || air.mode || air.waiting);
  $("air-bt").hidden ||= air.bluetooth;
  $("air-off").hidden = !(air.moved || air.mode) || Boolean(air.changing);
  $("air-off").textContent = air.mode === "wifi" ? "Cancel setup" : "Turn Bluetooth off";
  $("bt-box").hidden = !air.bluetooth || Boolean(air.changing);
  $("bt-state").textContent = !bt.ready ? "Bluetooth is off on the kit."
    : pairing && pairing.stage === "connecting" ? "Contacting " + pairing.name + "…"
    : pairing && pairing.stage === "pin" ? "Type the PIN shown on " + pairing.name + " within " + Math.max(0, Math.round(pairing.until - data.now)) + " seconds. A radio without a screen usually uses 123456."
    : pairing && pairing.stage === "checking" ? "Checking the PIN…"
    : pairing && pairing.message ? pairing.name + ": " + pairing.message
    : bt.scanning ? "Searching for about 10 seconds…"
    : bt.found.length ? "Choose a radio to pair. Stay close enough to read its screen."
    : "Turn the radio on, keep it nearby, and disconnect any phone that is using it. It will not show up while a phone or the kit is connected to it.";
  const wasHidden = $("bt-pin-form").hidden;
  $("bt-pin-form").hidden = !(pairing && pairing.stage === "pin");
  if (wasHidden && !$("bt-pin-form").hidden) { $("bt-pin").value = ""; $("bt-pin").focus(); }
  $("bt-scan").disabled = !bt.ready || bt.scanning || busy;
  $("bt-cancel").hidden = !(pairing && pairing.stage === "pin");
  const found = busy ? [] : bt.found.filter(f => !f.known), drawn = JSON.stringify(found);
  if ($("bt-found").dataset.drawn !== drawn) {
    $("bt-found").dataset.drawn = drawn;
    $("bt-found").replaceChildren(...found.map(f => {
      const item = element("li"), button = element("button", "Pair");
      button.setAttribute("aria-label", "Pair " + f.name);
      button.onclick = async () => await ask({title:"Pair with " + f.name + "?", yes:"Pair", why:"The kit will trust this radio and send messages through it. Its owner could read them. Only pair a radio you can see and recognize, because a stranger’s radio can use any name."}) && act(() => post(base + "radio", {action:"pair", key:f.address}));
      item.append(element("div", f.name + (f.signal > -65 ? " · strong signal" : f.signal > -85 ? " · fair signal" : " · weak signal")), button);
      return item;
    }));
  }
}
const MIXED_WHY = "One of these channels is public. Everyone nearby will be able to read what people write on the private channel, and strangers will be able to write into it.";
function showBridge() {
  const sides = {tastic:data.channels.filter(c => c.net === "tastic"), core:data.channels.filter(c => c.net === "core")}, both = data.radio.connected && data.core.connected;
  const plain = c => c.name.replace(" (MeshCore)", "") + (c.public ? " (public)" : ""), free = side => sides[side].filter(c => !data.bridge.some(l => l[side] === c.conv)).map(c => [c.conv, plain(c)]);
  $("bridge").hidden = !data.core.known && !data.core.connected && !data.bridge.length;
  $("bridge-form").hidden = !both;
  $("bridge-need").textContent = both ? "" : "Connect both radios to link channels. Missing now: " + [!data.radio.connected && "the Meshtastic radio", !data.core.connected && "the MeshCore radio"].filter(Boolean).join(" and ") + ".";
  $("bridge-need").hidden = both;
  options($("bridge-tastic"), free("tastic"));
  options($("bridge-core"), [["new", "New private channel"], ...free("core")], "new");
  bridgeAbout();
  const signature = JSON.stringify(data.bridge);
  if ($("bridge-links").dataset.drawn === signature) return;
  $("bridge-links").dataset.drawn = signature;
  $("bridge-links").replaceChildren(...data.bridge.map(l => {
    const item = element("li"), about = element("div"), row = element("div", undefined, "mesh-row"), title = l.tastic_name + " ↔ " + l.core_name;
    about.append(element("strong", title), element("div", [l.ready ? "Working" : "Paused until both radios and channels are connected", l.mixed ? "public and private mixed" : "",
      l.skipped ? l.skipped + " not passed on in the last hour, to keep the air clear" : ""].filter(Boolean).join(" · "), "muted"));
    for (const [what, text] of [["messages", " Messages"], ["places", " Locations"]]) {
      const label = element("label"), box = element("input");
      box.type = "checkbox"; box.checked = l[what]; box.disabled = what === "places" && l.mixed;
      box.setAttribute("aria-label", "Pass" + text.toLowerCase() + " between " + title);
      box.onchange = async () => {
        const on = box.checked;
        if (on && !await ask(what === "places" ? {title:"Pass locations between these channels?", about:title, yes:"Pass locations", why:"Everyone on either channel will see where the people on the other one are, including the kit if it shares its location."}
          : {title:"Pass messages between these channels?", about:title, yes:"Pass messages", why:(l.mixed ? MIXED_WHY : "Everyone on either channel will read what people write on the other one.")})) { box.checked = false; return; }
        act(() => post(base + "bridge", {action:"change", id:l.id, what, on}));
      };
      label.append(box, text); row.append(label);
    }
    const drop = element("button", "Unlink");
    drop.setAttribute("aria-label", "Unlink " + title);
    drop.onclick = () => confirm("Stop passing anything between " + title + "? Both channels stay on their radios.") && act(() => post(base + "bridge", {action:"unlink", id:l.id}));
    row.append(drop); item.append(about, row);
    return item;
  }));
}
const mixedPick = () => { const t = $("bridge-tastic").value, c = $("bridge-core").value; return c !== "new" && t.slice(0, 3) !== c.slice(0, 3); };
function bridgeAbout() {
  const open = $("bridge-tastic").value.startsWith("pub:"), fresh = $("bridge-core").value === "new", mixed = mixedPick();
  $("bridge-places").disabled = mixed; if (mixed) $("bridge-places").checked = false;
  $("bridge-form").querySelector("button").disabled = open && fresh;
  $("bridge-about").classList.toggle("mesh-warn", mixed);
  $("bridge-about").textContent = open && fresh ? "Link a public channel to an existing MeshCore channel."
    : mixed ? "One channel is public. Everyone nearby could read the private channel’s messages, and strangers could write into it."
    : open ? "Both channels are public. The kit passes at most 8 messages every 10 minutes each way, and rounds locations to about 1 km."
    : (fresh ? "Creates a MeshCore channel with the same name. Share its QR code with your MeshCore users. " : "") + "People on both channels will read each other’s messages. MeshCore users appear on Meshtastic maps as pins if they announce their place and have written here in the last day.";
}
function render() {
  const list = conversations();
  if (!list.some(c => c.conv === current)) current = list.length ? list[0].conv : null;
  window.kitAlerts?.(data, current);
  const chosen = list.find(c => c.conv === current);
  const stranger = data.radio.connected && !data.radio.home;
  $("radio").textContent = !data.radio.connected && data.core.connected ? "Radio: " + data.core.name + " (MeshCore)" : data.radio.connected ? (data.core.connected ? "Radios: " + data.core.name + " (MeshCore), " : "Radio: ") + (data.radio.name || data.radio.id) + ({bt:" (Bluetooth)", wifi:" (Wi-Fi)"}[data.radio.via] || "") : data.radio.problem;
  $("radio").classList.toggle("off", !data.radio.connected && !data.core.connected || stranger);
  $("wrong-radio").hidden = !stranger;
  if (stranger) $("wrong-radio").textContent = "“" + data.radio.name + "” is connected instead of the kit’s own radio" + (data.radio.home_name ? ", “" + data.radio.home_name + "”" : "") +
    ". Messages sent here go out under its name, and the bot is off.";
  if (admin) { $("locked-out").hidden = !data.locked_out; $("locked-out").textContent = data.locked_out === 1 ? "A device is locked out until you allow it." : data.locked_out + " devices are locked out until you allow them."; }
  $("unlock-box").hidden = data.full && !(data.held && !data.local) && !(data.account && data.account.everything && !data.account.all); $("held").hidden = !data.held; $("unlock").hidden = data.full; if (data.full) $("unlock-title").textContent = "Access codes";
  showKeys(); if (admin) showAccounts();
  $("plain-box").hidden = !data.plain;
  if (data.plain) {                                              // An unencrypted link: no codes here
    const off = data.plain_rule === "admin"; $("unlock-box").hidden = true;
    $("plain-text").textContent = off ? "This link is not encrypted, so access codes do not work here. Private messages and writing need the admin sign-in." : "This link is not encrypted, so others on this network could read your access code and messages.";
    $("plain-go").href = off ? "/manager/mesh/" : "/secure/?to=/mesh/"; $("plain-go").textContent = off ? "Sign in as admin" : "Open the secure address";
  }
  if (!data.full) $("unlock-title").textContent = data.unlocked ? "Have a code for another channel?" : "Enter an access code to send";
  $("kit-code").hidden = !data.local;
  if (data.local) showCodes($("kit-codes"), false);
  if (admin) showCodes($("all-codes"), true);
  $("compose").hidden = !(data.unlocked && chosen && chosen.live && (data.sending || admin));
  $("about").textContent = !chosen ? "Connect a radio to begin."
    : current === BOT ? "Commands for the kit bot and its answers, from every channel you can open. Send ? on a private channel to see what it can do."
    : chosen.conv.startsWith("dm:") ? "Private message, encrypted so only that radio can read it. Received messages say if they were not encrypted."
    : isKits(current) ? "For the people on all linked kits. It does not go out by radio: the other kits collect it when they are in reach."
    : chosen.public ? "Public channel. Anyone nearby with a " + (isCore(current) ? "MeshCore" : "Meshtastic") + " radio can read this." : "Private channel. Only members with its key can read this.";
  const quiet = data.notices.each[current]?.text ?? data.notices.any;          // Names a channel only when it is the open one
  $("quiet").hidden = !quiet; if ($("quiet").textContent !== quiet) $("quiet").textContent = quiet;
  window.kitRetune?.($("quiet-do"), data.notices.each[current]?.why ? isCore(current) ? "core" : "tastic" : "", true);
  if (data.unlocked && !data.sending && !admin) $("about").textContent += " Sending is paused by the kit operator.";

  showUrgent();
  const messages = botPeople(data.messages.filter(m => isIn(m, current))); unreadNow = unread(list);
  const signature = JSON.stringify([current, botWho, unreadNow, list, messages.map(m => [m.id, m.status])]);
  if (signature !== drawn) {
    const box = $("messages"), first = !drawn || JSON.parse(drawn)[0] !== current;
    const atEnd = first || box.scrollHeight - box.scrollTop - box.clientHeight < 60;
    drawn = signature;
    $("tabs").replaceChildren(...list.map(c => {
      const tab = element("button", c.label);
      tab.type = "button";
      tab.setAttribute("aria-pressed", c.conv === current);
      if (unreadNow[c.conv]) { const mark = element("span", unreadNow[c.conv] > 99 ? "99+" : unreadNow[c.conv], "mesh-new"); mark.append(element("span", " new", "sr-only")); tab.append(mark); }
      tab.onclick = () => { current = c.conv; render(); };
      return tab;
    }));
    box.replaceChildren(...messages.map(m => {
      const item = element("article", undefined, "mesh-message" + (m.outgoing ? " out" : ""));
      const info = [new Date(m.at * 1000).toLocaleString([], {dateStyle:"short", timeStyle:"short"}), current === BOT ? list.find(c => c.conv === m.conv)?.label || (m.conv.startsWith("dm:") ? "✉ Direct message" : m.conv.slice(4)) : "", STATUS[m.status], m.detail].filter(Boolean).join(" · ");
      if (!m.outgoing) item.append(element("strong", m.name));
      else if (m.talk) item.append(element("strong", "Kit bot"));
      item.append(element("p", m.body), element("small", info));
      if (admin) {
        const remove = element("button", "Delete");
        remove.onclick = () => confirm("Delete this message from the kit? Other radios keep their copy.") && act(() => post(base + "delete/" + m.id));
        item.append(remove);
      }
      return item;
    }));
    if (!messages.length) box.append(element("p", "No messages yet.", "muted"));
    if (atEnd) box.scrollTop = box.scrollHeight;
  }
  $("node-note").textContent = data.nodes.length ? data.nodes.length + " heard" : "None heard yet. Many radios only announce themselves every few hours.";
  $("nodes").replaceChildren(...data.nodes.map(n => {
    const item = element("li");
    const signal = [ago(n.heard), n.hops === 0 ? "direct" : n.hops ? n.hops + " hops" : "", typeof n.snr === "number" ? "SNR " + n.snr + " dB" : "",
      n.battery ? (n.battery > 100 ? "powered" : "battery " + n.battery + "%") : ""].filter(Boolean).join(" · ");
    item.append(element("strong", n.name + (n.net === "core" ? " (MeshCore)" : "")), element("div", signal, "muted"));
    if (data.full && !n.secure && n.net !== "core") item.append(element("small", "Private messages not available yet", "muted"));
    if (data.full && n.secure) {
      const write = element("button", "Message");
      write.onclick = () => { draftDm = {conv:"dm:" + n.id, name:n.name}; current = draftDm.conv; render(); $("text").focus(); };
      item.append(write);
    }
    return item;
  }));
  if (admin) {
    $("code-state").textContent = "Each private channel has its own code, which opens only that channel. “Everything” opens all of them and direct messages, so keep it for yourself. Codes work on this website only: anyone with a channel’s QR code can still use it on their own radio.";
    for (const box of $("bot-show").querySelectorAll("input")) box.checked = data.bot_show[box.value];
    $("toggle-send").textContent = data.sending ? "Pause guest sending" : "Resume guest sending";
    const select = $("share-channel"), options = data.channels.filter(c => !c.public && c.net !== "kits");
    if (select.dataset.list !== JSON.stringify(options)) {
      select.dataset.list = JSON.stringify(options);
      select.replaceChildren(...options.map(c => new Option(c.name, c.conv)));
    }
    select.hidden = $("share").disabled = !options.length;
    const names = data.saved.join(", "), here = data.radio.connected;
    $("pair-state").textContent = !data.saved.length ? "Create a private channel first. The kit can then add it to other radios."
      : !here ? "Plug in the radio by USB, with its antenna attached."
      : !data.paired && data.radio.via !== "usb" ? "“" + data.radio.name + "” does not have " + names + " yet. Plug it in by USB to add it, which keeps the keys off the air."
      : !data.paired ? "“" + data.radio.name + "” does not have " + names + " yet. Pairing adds it and keeps the radio’s other channels."
      : stranger ? "“" + data.radio.name + "” is paired and has " + names + ". Connect the kit’s own radio again."
      : "Unplug the kit’s radio and plug in the one you want to set up. You can then choose which channels it gets: " + names + ". You can also share the QR code.";
    $("make-home").hidden = !stranger || !data.saved.length || (data.radio.via !== "usb" && !data.paired);
    showRadios();
    showBridge();
    showFlash();
    showAppFiles();
    $("toggle-bot").textContent = data.bot ? "Turn bot off" : "Turn bot on";
    const alerts = data.alerts;
    $("alert-state").textContent = !alerts.ready ? "The popup program is not running. It starts when someone is signed in to the kit’s desktop."
      : !alerts.muted ? "A popup appears over any app when a message arrives on:"
      : alerts.until ? "Muted until " + new Date(alerts.until * 1000).toLocaleTimeString([], {hour:"numeric", minute:"2-digit"}) + "." : "Muted until you unmute.";
    $("alert-hour").hidden = alerts.muted; $("alert-mute").textContent = alerts.muted ? "Unmute" : "Mute";
    $("alert-test").disabled = !alerts.ready;
    if (document.activeElement !== $("alert-rest")) $("alert-rest").value = alerts.rest;
    const screen = [["radio", "Keep it on while its page plays the radio"], ["video", "Keep it on while its page plays TV or a video"], ["live", "Keep it on for live pages: the map, radio, clock, and Kit health"], ["wake", "Wake it for a new alert"], ["start", "Turn it on when the kit starts. Otherwise it waits for a touch"]];
    if ($("alert-screen").dataset.drawn !== JSON.stringify(alerts.screen)) {
      $("alert-screen").dataset.drawn = JSON.stringify(alerts.screen);
      $("alert-screen").replaceChildren(...screen.map(([key, text]) => { const label = element("label"), box = element("input"); box.type = "checkbox"; box.value = "screen:" + key; box.checked = alerts.screen[key]; label.append(box, " " + text); return label; }));
    }
    const rows = [...alerts.channels.map(c => [c.key, c.name + (c.public ? " (public)" : ""), c.on]), ["sound", "Play a sound", alerts.sound], ["hide", "Hide message text", alerts.hide], ["full", "Open the kit’s page full screen when the kit starts", alerts.full]];
    const signature = JSON.stringify(rows);
    if ($("alert-list").dataset.drawn !== signature) {
      $("alert-list").dataset.drawn = signature;
      $("alert-list").replaceChildren(...rows.map(([key, text, on]) => {
        const label = element("label"), box = element("input");
        box.type = "checkbox"; box.value = key; box.checked = on;
        label.append(box, " " + text);
        return label;
      }));
    }
    const track = data.track, place = $("track-conv");
    const places = [["off", "Off"], ...data.channels.filter(c => c.net === "tastic").map(c => [c.conv, c.name + (c.public ? " (public, approximate)" : " (exact)")])];
    if (track.share !== "off" && !places.some(p => p[0] === track.share)) places.push([track.share, track.share.slice(4)]);
    const trackDrawn = JSON.stringify([places, track.share, track.every, data.setup.main]);
    if (place.dataset.drawn !== trackDrawn) {                       // Leaves an unsaved choice alone
      place.dataset.drawn = trackDrawn;
      place.replaceChildren(...places.map(([conv, name]) => new Option(name, conv)));
      place.value = track.share;
      if (!track.set && data.setup.main && places.some(p => p[0] === "prv:" + data.setup.main)) place.value = "prv:" + data.setup.main;      // Suggested, not saved yet
      $("track-every").value = track.every;
    }
    $("track-state").textContent = track.share === "off" ? "The kit is not sharing its location" + (track.set || place.value === "off" ? "." : " yet. Select Save to share it on " + data.setup.main + ".") + (track.fix ? "" : " Its GPS has no fix right now.")
      : [track.note || "Sharing.", track.last ? "Last sent " + ago(track.last) + "." : ""].filter(Boolean).join(" ");
    $("track-radio").hidden = track.share === "off" || !track.other;
    const asks = track.ask, asksDrawn = JSON.stringify([asks.every, asks.radios.map(r => [r.id, r.name, r.on])]);
    if ($("ask-radios").dataset.drawn !== asksDrawn) {              // Leaves an unsaved choice alone
      $("ask-radios").dataset.drawn = asksDrawn; $("ask-every").value = asks.every; $("ask-none").hidden = asks.radios.length > 0;
      $("ask-radios").replaceChildren(...asks.radios.map(r => {
        const label = element("label"), box = element("input");
        box.type = "checkbox"; box.value = r.id; box.checked = r.on; label.append(box, " " + r.name);
        return label;
      }));
    }
    const asking = asks.radios.filter(r => r.on);
    $("ask-state").textContent = !asking.length ? "The kit does not ask by itself."
      : asking.map(r => r.name + ": " + (r.place ? "location from " + ago(r.place) : "no location yet") + (r.asked ? ", asked " + ago(r.asked) : "") + ".").join(" ");
    $("bot-state").textContent = !data.bot ? "The bot is off." : data.bot_public ? "Answering everyone: private channels, the public channel and direct messages."
      : "Answering on private channels only.";
    $("toggle-public").textContent = data.bot_public ? "Stop public access" : "Allow public access";
    $("toggle-where").textContent = data.where ? "Stop sharing location" : "Allow “where” on private channels";
    $("toggle-public").hidden = $("toggle-where").hidden = !data.bot;
  }
  showApps();
  count();
}
let loading = null;
function load() {
  return loading ??= (async () => {
    try {
      const response = await fetch(base + "state.json", {cache:"no-store", signal:AbortSignal.timeout(8000)});
      if (!response.ok) throw new Error();
      data = await response.json();
      render();
    } catch { $("radio").textContent = "Kit not reachable"; $("radio").classList.add("off"); }
    finally { loading = null; }
  })();
}
try { $("author").value = localStorage.getItem("kit-mesh-name") || ""; } catch {}
$("author").oninput = $("text").oninput = count;
$("text").onkeydown = event => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); $("compose").requestSubmit(); } };
$("unlock").onsubmit = event => { event.preventDefault(); act(async () => { await post("/mesh/unlock", {code:$("code").value}); $("code").value = ""; }); };
const PUBLIC_ASK = {title:"Send on a public channel?", yes:"Send", once:"public", why:"Anyone with a radio in range can read this and save it, together with the name you typed and the kit’s radio name. You cannot take it back. For private messages, choose a channel with a lock. You are asked once per visit."};
$("compose").onsubmit = async event => {
  event.preventDefault();
  if ($("send").disabled) return;
  if (current?.startsWith("pub:") && !await ask(PUBLIC_ASK)) return;
  $("send").disabled = true;
  act(async () => {
    window.kitSending = true;
    try { window.kitSent?.((await post(base + "send", {conv:current, author:$("author").value, text:written()})).id); }
    finally { window.kitSending = false; }
    try { localStorage.setItem("kit-mesh-name", $("author").value); } catch {}
    $("text").value = ""; $("important").checked = false;
  });
};
$("important").onchange = count;
const NAME_WHY = "Every radio in range sees this name and may keep it, along with the old one. Do not use your own name, a call sign, or a place if you want to stay anonymous.";
if (admin) {
  $("toggle-send").onclick = async () => (data.sending || await ask({title:"Let guests send by radio again?", yes:"Resume sending", why:"Everyone with an access code will be able to make the kit send. " + HEARD})) && act(() => post(base + "sending"));
  $("add-channel").onsubmit = event => { event.preventDefault(); act(async () => { await post(base + "channel", {name:$("channel-name").value, net:$("channel-net").value}); $("channel-name").value = ""; notice("Channel created, with its own access code. Use Show QR code to invite people with their own radio."); }); };
  $("share").onclick = async () => { if (!await ask({title:"Show the QR code for " + $("share-channel").selectedOptions[0]?.textContent + "?", yes:"Show QR code", why:"The QR code holds the channel’s key. Anyone who scans or photographs the screen can read and write on the channel from then on, and you cannot remove them. The only way back is a new channel. Check who can see the screen."})) return; $("share-qr").src = base + "qr.svg?conv=" + encodeURIComponent($("share-channel").value); $("share-box").hidden = false; };
  $("make-home").onclick = async () => await ask({title:"Make " + data.radio.name + " the kit’s own radio?", yes:"Use this radio", why:"The kit takes its private channels and settings from its own radio. If this radio belongs to someone else, they hold the same keys as the kit."}) && act(() => post(base + "home", {id:data.radio.id}));
  const radioAct = (action, key = "") => act(() => post(base + "radio", {action, key}));
  $("air-wifi").onclick = async () => await ask({title:"Set up a radio on the kit’s Wi-Fi?", about:data.air.bluetooth ? "" : MOVE_NOTE + "\nThis lasts only until the radio is set up, or 10 minutes.", yes:"Start", why:WIFI_WHY + " " + WIFI_NOTE}) && radioAct("air_wifi");
  $("air-bt").onclick = async () => await ask({title:"Turn off 2.4 GHz Wi-Fi and use Bluetooth?", about:MOVE_NOTE + "\n2.4 GHz stays off until you turn Bluetooth off, even after a restart.", yes:"Use Bluetooth", why:"Some devices will lose the kit. Bluetooth also adds another signal that people nearby can notice."}) && radioAct("air_bt");
  $("air-off").onclick = () => confirm("Turn Bluetooth off and bring back the kit’s 2.4 GHz Wi-Fi? Everyone on the hotspot drops off for a few seconds.") && radioAct("air_off");
  $("bt-scan").onclick = () => radioAct("scan");
  $("bt-cancel").onclick = () => radioAct("cancel");
  $("bt-pin-form").onsubmit = event => { event.preventDefault(); radioAct("pin", $("bt-pin").value); };
  $("radio-auto").onchange = () => act(() => post(base + "option", {name:"radio_auto"}));
  $("radio-new").onchange = async () => { if ($("radio-new").checked && !await ask({title:"Connect to new radios without asking?", yes:"Turn on", why:"Anyone who can reach the kit’s USB ports could plug in a radio, and the kit would start using it. Leave this off if strangers can get to the kit."})) { $("radio-new").checked = false; return; } act(() => post(base + "option", {name:"radio_new"})); };
  $("bot-show").onchange = event => {
    act(() => post(base + "option", {name:"bot_" + event.target.value}));
  };
  $("toggle-bot").onclick = async () => (data.bot || await ask({title:"Turn on the kit bot?", yes:"Turn on", why:"The bot answers by radio on its own, which tells people the kit is here and switched on. " + HEARD})) && act(() => post(base + "option", {name:"bot"}));
  const setAlert = (key, value) => act(() => post(base + "alerts", {key, value}));
  $("account-who").onchange = showAccounts;
  $("alert-hour").onclick = () => setAlert("mute", 60);
  $("alert-mute").onclick = () => setAlert("mute", data.alerts.muted ? 0 : -1);
  $("alert-test").onclick = () => setAlert("test", true);
  $("forget").onclick = () => act(async () => { await post("/mesh/forget", {}); notice("Logged out. Private channels need their access code again."); });
  $("alert-rest").onchange = event => { setAlert("rest", Number(event.target.value)); event.target.blur(); };
  $("alert-screen").onchange = event => setAlert(event.target.value, event.target.checked);
  $("alert-list").onchange = event => setAlert(event.target.value, event.target.checked);
  $("app-add").onsubmit = async event => { event.preventDefault(); if (await ask({title:"Offer this app to guests?", yes:"Add app", why:APP_WHY + ($("app-sum").value.trim() ? "" : " You did not enter a checksum, so the kit cannot tell whether the file was changed.")})) uploadApp(); };
  $("app-job-ok").onclick = () => act(() => post(base + "apps", {action:"dismiss"}));
  $("flash-kind").onchange = () => render();
  $("flash-ok").onclick = () => act(() => post(base + "flash", {action:"dismiss"}));
  $("flash-form").onsubmit = async event => {
    event.preventDefault();
    const text = id => $(id).selectedOptions[0]?.textContent, keep = $("flash-backup").checked;
    if (await ask({title:"Set up this radio with " + text("flash-kind") + "?", about:"Only for a Heltec V4 with its standard small screen and its antenna attached. Other boards will not work with this firmware.\nThis erases “" + text("flash-radio") + "”." + (keep ? " A copy is saved first, so you can put it back later." : "") + kitNewRadio.text(), yes:"Erase and set up",
      why:(keep ? "Its name, channels and keys are erased. The saved copy on the kit holds those keys too." : "NO COPY IS SAVED, so its name, channels and keys are lost for good.") + " Afterward it sends its new name to every radio in range."})) act(async () => {
      await post(base + "flash", {action:"start", key:$("flash-radio").value, kind:$("flash-kind").value, region:$("flash-region").value, name:$("flash-name").value.trim(), backup:keep, ...($("flash-secret-row").hidden ? {} : {secret:$("flash-secret").value}), ...kitNewRadio.read()});
      $("flash-secret").value = "";
      $("flash-name").value = "";
    });
  };
  $("name-form").onsubmit = async event => {
    event.preventDefault();
    const id = data.radio.id, name = $("radio-name").value.trim(), short = $("radio-short").value.trim();
    if (await ask({title:"Rename " + data.radio.name + " to " + name + "?", about:"The radio restarts, so messages pause for up to a minute.", yes:"Rename", why:NAME_WHY})) act(async () => {
      await post(base + "name", {id, name, short});
      notice("Renamed. The radio is restarting. Other radios show the new name once they hear from it.");
    });
  };
  $("core-form").onsubmit = async event => { event.preventDefault(); if (await ask({title:"Rename " + data.core.name + " to " + $("core-name").value.trim() + "?", yes:"Rename", why:NAME_WHY})) act(async () => { await post(base + "core", {action:"rename", name:$("core-name").value}); notice("Renamed."); }); };
  $("tune-place").onchange = () => { const pick = $("tune-place").selectedOptions[0].dataset.tune; if (pick) setTune(JSON.parse(pick)); };
  $("core-tune").onsubmit = async event => {
    event.preventDefault();
    const [mhz, khz, sf, cr] = ["mhz", "khz", "sf", "cr"].map(k => Number($("tune-" + k).value));
    if (await ask({title:"Change " + data.core.name + " to " + mhz + " MHz?", about:"Bandwidth " + khz + " kHz, spreading factor " + sf + ", coding rate 4/" + cr + ".", yes:"Change frequency", why:"The kit then no longer hears MeshCore radios on the old settings, including repeaters and your own group, until they change too. Use only frequencies that are allowed where you are."}))
      act(async () => { await post(base + "core", {action:"tune", mhz, khz, sf, cr}); notice("Changed. Only MeshCore radios with the same settings can hear the kit now."); });
  };
  $("core-announce").onclick = async () => await ask({title:"Announce " + data.core.name + "?", yes:"Announce", why:"This tells every MeshCore radio in range, and any that pass it on, that the kit is here and what it is called. " + HEARD}) && act(async () => { await post(base + "core", {action:"announce"}); notice("Announced. MeshCore radios in range now know this radio."); });
  $("core-home").onclick = async () => await ask({title:"Make " + data.core.name + " the kit’s own MeshCore radio?", yes:"Use this radio", why:"The kit will use this radio’s identity and channels. If it belongs to someone else, they hold the same keys as the kit."}) && act(() => post(base + "core", {action:"home", key:data.core.id}));
  $("bridge-tastic").onchange = $("bridge-core").onchange = bridgeAbout;
  $("bridge-form").onsubmit = async event => {
    event.preventDefault();
    const text = id => $(id).selectedOptions[0]?.textContent, mixed = mixedPick();
    if (!await ask({title:"Link these two channels?", about:text("bridge-tastic") + " ↔ " + text("bridge-core"), yes:"Link", why:mixed ? MIXED_WHY : "Everyone on either channel will read what people write on the other one" + ($("bridge-places").checked ? " and see where they are" : "") + ". People on the channels are not told."})) return;
    act(async () => {
      await post(base + "bridge", {action:"link", tastic:$("bridge-tastic").value, core:$("bridge-core").value, messages:$("bridge-messages").checked, places:$("bridge-places").checked, agreed:mixed});
      notice("Linked. Messages now pass both ways.");
    });
  };
  $("track-form").onsubmit = async event => {
    event.preventDefault();
    const conv = $("track-conv").value;
    const more = conv === "off" ? [] : kitTrackMore(), added = [conv, ...more].filter(c => c !== "off" && c !== data.track.share && !data.track.more.includes(c)), open = added.some(c => c.startsWith("pub:"));
    if (added.length && !await ask({title:"Share the kit’s location on " + (added.length > 1 ? added.length + " channels" : added[0].slice(4)) + "?", about:"Location sharing is turned off on the radio’s channels that you did not choose.", yes:"Share location",
      why:(open ? "Anyone in radio range can see where the kit is, within about 1.5 km (1 mile)." : "Everyone on " + (added.length > 1 ? "those channels" : "that channel") + " can see exactly where the kit is.") + " Other people’s radios keep positions they have already received, even after you turn this off."})) return;
    act(() => post(base + "track", {action:"share", conv, more, every:Number($("track-every").value)}).then(kitTrackSaved));
  };
  $("track-radio").onclick = async () => await ask({title:"Share the kit’s location through " + data.radio.name + "?", about:"This changes which of its channels carry its location.", yes:"Share location", why:"Everyone on the chosen channel can see where the kit is. The radio keeps this setting when you use it elsewhere, so it will then share its own location there."}) && act(() => post(base + "track", {action:"radio", id:data.radio.id}));
  $("ask-form").onsubmit = async event => {
    event.preventDefault();
    const nodes = [...document.querySelectorAll("#ask-radios input:checked")].map(b => b.value), was = data.track.ask.radios.filter(r => r.on).map(r => r.id), added = nodes.filter(n => !was.includes(n));
    if (added.length && !await ask({title:"Let the kit ask by itself?", about:"The kit asks " + (nodes.length > 1 ? "these radios" : "this radio") + " whenever the last location is older than the time you chose.", yes:"Start asking",
      why:"Each question makes the kit and the other radio transmit, and people nearby can detect that. Everyone with that channel’s access code sees the locations on the map."})) return;
    act(async () => { await post(base + "track", {action:"ask", nodes, every:Number($("ask-every").value)}); notice(nodes.length ? "Saved. The kit now asks by itself." : "Saved. The kit does not ask by itself."); });
  };
  $("track-clear").onclick = () => confirm("Delete every radio position saved on the kit? This cannot be undone. New positions will still appear.") && act(async () => { await post(base + "track", {action:"clear"}); notice("Location history cleared."); });
  $("toggle-public").onclick = async () => (data.bot_public || await ask({title:"Let anyone nearby use the bot?", yes:"Allow", why:"Strangers in range will be able to make the kit answer, on the public channel and by direct message. That shows them the kit is here. " + HEARD})) && act(() => post(base + "option", {name:"bot_public"}));
  $("toggle-where").onclick = async () => (data.where || await ask({title:"Let the bot say where the kit is?", yes:"Allow", why:"Anyone on your private channels can ask for the kit’s exact location at any time, and you are not asked each time."})) && act(() => post(base + "option", {name:"bot_where"}));
  $("share-hide").onclick = () => { $("share-box").hidden = true; $("share-qr").removeAttribute("src"); };
}
(async function tick() { await load(); setTimeout(tick, admin && data && (data.app_files.job?.state === "working" || data.flash.job?.state === "working" || data.air.changing || data.air.waiting || data.bluetooth.scanning || data.bluetooth.pairing && !["failed", "done"].includes(data.bluetooth.pairing.stage) || data.links.some(l => l.state === "connecting")) ? 1000 : 4000); })();
