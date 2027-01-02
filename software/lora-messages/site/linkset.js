(() => {
  const $ = id => document.getElementById(id), el = (tag, text = "") => { const item = document.createElement(tag); item.textContent = text; return item; };
  let state = null, busy = false, code = "", files = [], from = null, named = false, drawn = "";
  const say = text => { $("kits-said").textContent = text; $("kits-said").hidden = !text; };
  const ask = question => window.kitAsk ? kitAsk(question) : (say("The confirmation window did not load, so nothing was changed. Reload the page and try again."), Promise.resolve(false));
  const size = bytes => bytes >= 1e9 ? (bytes / 1e9).toFixed(1) + " GB" : bytes >= 1e6 ? Math.round(bytes / 1e6) + " MB" : Math.max(1, Math.round(bytes / 1e3)) + " KB";
  async function post(body) {
    const answer = await fetch("/manager/mesh/kits", {method: "POST", headers: {"Content-Type": "application/json", "X-Kit-Mesh-Request": "1"}, body: JSON.stringify(body)});
    const data = await answer.json().catch(() => ({}));
    if (!answer.ok) throw new Error(data.error || "The kit could not do that.");
    return data;
  }
  async function send(body, done, wait = "Saving…") {
    if (busy) return null;
    busy = true; say(wait);
    let data = null;
    try { data = await post(body); say(done); } catch (error) { say(error instanceof TypeError ? "The kit did not answer. Try again." : error.message); } finally { busy = false; }
    drawn = ""; await look();
    return data;
  }
  function tick(text, on, change, note = "") {
    const row = el("label"), box = el("input"), words = el("span", text);
    row.className = "net-choice"; box.type = "checkbox"; box.checked = on; box.onchange = async () => { if (!await change(box.checked)) box.checked = !box.checked; };
    if (note) { const more = el("span", note); more.className = "muted"; words.append(more); }
    row.append(box, words); return row;
  }
  const SHARE = [["places", "Places of people on shared channels", "", null],
    ["files", "Files: let linked kits copy this kit’s files, videos, maps, and archives", "Only what every guest of this kit can open already.", null],
    ["self", "This kit’s own location", "From its GPS, on the maps of all linked kits.", {title: "Share this kit’s location?", why: "Every linked kit then shows where this kit is, and keeps that for a while even after you stop.", yes: "Share location"}]];
  function draw() {
    $("kits-off").hidden = state.on; $("kits-on").hidden = !state.on;
    if (!named) { named = true; $("kits-first-name").value = $("kits-name").value = state.name; }
    $("kits-found").replaceChildren(...(state.kits.length ? state.kits.map(k => {
      const item = el("li"), about = el("div"), minutes = Math.max(1, Math.round((state.now - k.last) / 60));
      about.append(el("strong", k.name), el("span", ` · ${k.here ? "in reach" : "last reached " + (minutes < 120 ? minutes + " min" : Math.round(minutes / 60) + " h") + " ago"} · ${k.address}`));
      if (k.here) about.append(el("div", (k.both ? k.both + (k.both === 1 ? " radio channel" : " radio channels") + " shared by both" : "No radio channel is ticked on both kits") + (Math.abs(k.clock) > 60 ? ". Its clock differs, so times are corrected" : "")));
      item.append(about);
      if (k.here && k.url) { const open = el("a", "Open"); open.href = k.url; item.append(open); }
      if (k.here && k.files) { const look = el("button", "Copy files…"); look.type = "button"; look.onclick = () => browse(k); item.append(look); }
      const drop = el("button", "Forget"); drop.type = "button"; drop.onclick = async () => { if (await ask({title: `Forget ${k.name}?`, about: "It comes back by itself if it still has the link code and is in reach.", why: "To keep a kit out for good, unlink this kit and make a new code for the others.", yes: "Forget"})) send({action: "forget", id: k.id}, "Forgotten."); };
      item.append(drop); return item;
    }) : [el("li", "No other kit yet. It needs the same link code, and a ticked network that both are on.")]), ...state.waiting.map(address => {
      const item = el("li"), drop = el("button", "Remove"); drop.type = "button"; drop.onclick = () => send({action: "address", address, on: false}, "Removed.");
      item.append(el("div", address + " does not answer yet"), drop); return item;
    }));
    $("kits-strangers").hidden = !state.strangers; $("kits-strangers").textContent = "A kit with a different link code is nearby. To link it, enter this kit’s code there.";
    $("kits-networks").replaceChildren(...(state.hotspot ? [el("p", "The kit’s own hotspot is always included.")] : []), ...(state.networks.length ? state.networks.map(n => tick(`${n.name} (${n.address})`, n.on, async on => {
      if (on && !await ask({title: `Look for kits on ${n.name}?`, about: n.waits ? "This also answers the open question about this network: the kit’s pages stay closed there." : "", why: "Others on that network can then see that a kit is there, but without the link code they learn nothing from it.", yes: "Look there"})) return false;
      return Boolean(await send({action: "network", id: n.id, on}, on ? "The kit looks there now." : "The kit no longer looks there."));
    })) : [el("p", "The kit is on no network now.")]));
    $("kits-share").replaceChildren(...SHARE.map(([what, text, note, question]) => tick(text, state[what], async on => (!on || !question || await ask(question)) && Boolean(await send({action: "set", what, on}, "Saved.")), note)));
    $("kits-channels").replaceChildren(...(state.channels.length ? state.channels.map(c => tick((c.public ? "" : "🔒 ") + c.name + (c.away ? " (its radio is not connected)" : ""), c.on, async on => {
      if (on && !await ask({title: `Share ${c.name} with linked kits?`, why: c.public ? "Linked kits that also tick this channel then keep its messages and places." : "Messages and exact places on this private channel then also reach linked kits that have its key and tick it, and everyone who can read the channel there.", yes: "Share"})) return false;
      return Boolean(await send({action: "share", conv: c.conv, on}, on ? "Shared. Tick it on the other kit too." : "No longer shared."));
    })) : [el("p", "Connect a radio to choose its channels.")]));
    if (!code) $("kits-code").textContent = "•••• •••• •••• •••• •••• •••• ••••";
    const m = state.manet;
    $("manet-state").textContent = m ? `Connected to a node at ${m.address}${m.gateway ? ", which is a mesh gate" : ""}. The mesh has ${m.nodes.length} ${m.nodes.length === 1 ? "node" : "nodes"}. ${state.manet_said}` : "No OpenMANET node is connected. The kit works without one.";
    $("manet-nodes").replaceChildren(...(m ? [...m.nodes.map(n => { const item = el("li"), box = el("div"); box.append(el("strong", n.name), el("span", " · " + n.address + (n.place ? ` · ${n.place[0].toFixed(5)}, ${n.place[1].toFixed(5)}` : ""))); item.append(box); return item; }),
      ...m.neighbors.map(n => el("li", `Direct neighbor ${n.name}${n.signal === null ? "" : ", signal " + n.signal}`))] : []));
    $("manet-open").hidden = !m; if (m) $("manet-open").href = `http://${m.address}:8080/`;
    $("manet-places-row").hidden = !state.on || !(m || state.nodes); $("manet-places").checked = state.nodes;
  }
  function drawFiles() {
    const find = $("kits-files-find").value.trim().toLowerCase(), KIND = {video: "Video", maps: "Map", library: "Archive", files: "File"}, shown = files.filter(f => !find || (f.name + " " + f.topic + " " + KIND[f.kind]).toLowerCase().includes(find));
    $("kits-files-list").replaceChildren(...(shown.length ? shown.slice(0, 200).map(f => {
      const item = el("li"), box = el("div"), get = el("button", f.have ? "Already here" : "Copy"); get.type = "button"; get.disabled = f.have;
      box.append(el("strong", f.name), el("span", ` · ${KIND[f.kind]}, ${size(f.size)}`));
      get.onclick = async () => {
        if (f.size > 1e9 && !await ask({title: `Copy ${size(f.size)}?`, why: "This can take hours or days on a mesh, and slows it down for everyone. It goes on by itself after a break.", yes: "Copy"})) return;
        if (await send({action: "copy", id: from, file: f}, "Copying. See Upload to the kit for its progress.", "Starting…")) { f.have = true; drawFiles(); }
      };
      item.append(box, get); return item;
    }) : [el("li", files.length ? "Nothing matches." : "That kit has no files to copy.")]));
  }
  async function browse(kit) {
    const answer = await send({action: "browse", id: kit.id}, "", "Asking the other kit…");
    if (!answer) return;
    files = answer.files; from = kit.id; $("kits-files-title").textContent = "Files on " + kit.name; $("kits-files").hidden = false; drawFiles(); $("kits-files").scrollIntoView();
  }
  async function look() {
    try {
      const answer = await fetch("/manager/mesh/kits.json", {cache: "no-store"}); if (!answer.ok) throw 0;
      state = await answer.json();
      const now = JSON.stringify({...state, now: Math.floor(state.now / 60), kits: state.kits.map(k => ({...k, last: Math.floor(k.last / 60)}))});
      if (now !== drawn && !document.querySelector("dialog[open]")) { drawn = now; draw(); }
    } catch { if (!state) say("The Messages service does not answer. Reload this page."); }
  }
  $("kits-create").onclick = () => send({action: "create", name: $("kits-first-name").value}, "This kit has a link code now. Show it below and enter it on the other kit.");
  $("kits-join").onsubmit = event => { event.preventDefault(); send({action: "join", code: $("kits-code-in").value, name: $("kits-first-name").value}, "Linked. Now tick the network both kits are on."); };
  $("kits-show").onclick = async () => {
    if (code) { code = ""; $("kits-show").textContent = "Show code"; return draw(); }
    if (!await ask({title: "Show the link code?", why: "Anyone with this code can link a kit, read “Between kits”, and copy the files this kit shares.", yes: "Show code"})) return;
    try { code = (await post({action: "code"})).code; $("kits-code").textContent = code.match(/.{4}/g).join(" "); $("kits-show").textContent = "Hide code"; } catch (error) { say(error.message); }
  };
  $("kits-leave").onclick = async () => { if (await ask({title: "Unlink this kit?", about: "Messages and files that already came over stay here.", why: "The other kits can no longer reach this one. To link again you need the code from another kit, or a new one.", yes: "Unlink"})) { code = ""; $("kits-show").textContent = "Show code"; $("kits-files").hidden = true; send({action: "leave"}, "This kit is on its own again."); } };
  $("kits-name-form").onsubmit = event => { event.preventDefault(); send({action: "name", name: $("kits-name").value}, "Saved."); };
  $("kits-address").onsubmit = async event => { event.preventDefault(); if (await send({action: "address", address: $("kits-address-in").value}, "The kit looks there now.")) $("kits-address").reset(); };
  $("manet-form").onsubmit = event => { event.preventDefault(); send({action: "node", address: $("manet-address").value}, $("manet-address").value.trim() ? "Found the node." : "The kit looks by itself again.", "Looking…"); };
  $("manet-places").onchange = async () => { const on = $("manet-places").checked; if (!await send({action: "set", what: "nodes", on}, "Saved.")) $("manet-places").checked = !on; };
  $("kits-files-find").oninput = drawFiles;
  look(); setInterval(() => { if (!document.hidden && !busy) look(); }, 5000);
})();
