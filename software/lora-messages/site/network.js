(() => {
  const $ = id => document.getElementById(id);
  const el = (tag, text, name) => { const node = document.createElement(tag); if (text !== undefined) node.textContent = text; if (name) node.className = name; return node; };
  const say = text => { $("net-said").textContent = text; $("net-said").hidden = !text; };
  let state = null, drawn = "", busy = false;
  const ask = question => window.kitAsk ? kitAsk(question) : (say("The confirmation window did not load, so nothing was changed. Reload the page and try again."), Promise.resolve(false));
  async function send(body, done) {
    if (busy) return;
    busy = true; say("Saving…");
    try {
      const response = await fetch("/manager/mesh/network", {method: "POST", headers: {"Content-Type": "application/json", "X-Kit-Mesh-Request": "1"}, body: JSON.stringify(body), signal: AbortSignal.timeout(90000)});
      if (!response.ok) throw new Error((await response.json().catch(() => ({}))).error || "The kit could not save that.");
      drawn = ""; say(done);
    } catch (error) {
      say(body.mode === "use" && body.id === state.yours && (error.name === "TimeoutError" || error instanceof TypeError) ? "Done. This page can no longer reach the kit through this network." : error.name === "TimeoutError" ? "The kit did not answer. Reload the page to see what it is set to." : error.message);
    } finally { busy = false; }
    await look();
  }
  function card(net) {
    const form = el("form", undefined, "net-card"), group = el("fieldset"), more = el("details"), list = el("textarea"), ssh = el("input"), row = el("div"), save = el("button", "Save", "primary");
    group.append(el("legend", net.name));
    group.append(el("p", (net.address ? "The kit’s address here is " + net.address + ". " : "") + (net.id === state.yours ? "You are using this network now." : ""), "muted"));
    if (net.waits) {
      const keep = el("button", "Keep current settings"); keep.type = "button";
      keep.onclick = () => send({action: "keep", id: net.id}, "Saved.");
      group.append(el("p", (net.known ? "Closed until you confirm the settings below, because the kit asks every time." : "New, so it is closed until you choose. The current setting is to just use the connection."), "net-warn"), keep);
    } else if (!net.known) group.append(el("p", "New. It follows your setting for new networks until you save a choice here.", "muted"));
    const radios = [["serve", "Serve the kit here", "People on this network can open the kit."], ["use", "Just use the connection", "The kit can use the network, but nobody on it can open the kit."]].map(([value, title, about]) => {
      const label = el("label", undefined, "net-choice"), box = el("input"), words = el("span");
      box.type = "radio"; box.name = "mode"; box.value = value; box.checked = net.mode === value; box.required = true;
      words.append(el("strong", title), el("span", about, "muted")); label.append(box, words); group.append(label);
      return box;
    });
    list.rows = 3; list.value = net.only.join("\n"); list.placeholder = "192.168.1.20\n192.168.1.0/24"; list.spellcheck = false;
    const who = el("label", "Serve only these addresses or ranges, one on each line. Leave it empty to serve everyone."), remote = el("label", undefined, "net-choice");
    who.append(list); ssh.type = "checkbox"; ssh.checked = net.ssh; remote.append(ssh, el("span", "Allow remote terminal (SSH) sign-in from this network. The address list does not limit it."));
    more.open = net.only.length > 0 || !net.ssh; more.append(el("summary", "Advanced"), who, remote);
    const follow = () => { list.disabled = !radios[0].checked; }; radios.forEach(r => r.onchange = follow); follow();
    row.append(save); group.append(more, row); form.append(group);
    form.oninput = () => { form.dataset.touched = "1"; };
    form.onsubmit = async event => {
      event.preventDefault();
      const mode = radios[0].checked ? "serve" : "use", only = mode === "serve" ? list.value.split(/[\s,]+/).filter(Boolean) : [], mine = net.id === state.yours;
      if (mode === "serve" && (net.waits || net.mode !== "serve" || net.only.length && !only.length) && !await ask(only.length ? {...kitNetworkWhy(net.name), why: "People at the addresses you listed will be able to open the kit. Addresses can be faked or reused by another device, so this keeps out casual visitors, not a determined attacker."} : kitNetworkWhy(net.name))) return;
      if (mode === "use" && net.mode === "serve" && !net.waits && !await ask({title: "Stop serving the kit on " + net.name + "?", yes: "Stop serving", why: (mine ? "You are using this network now, so this page will stop working as soon as you confirm. " : "") + "Everyone on this network loses the kit, including anyone who needs it in an emergency." + (state.hotspot ? " You can still open it from the kit’s hotspot or its own screen." : " The kit’s hotspot is off, so only its own screen can open it.")})) return;
      if (!ssh.checked && net.ssh && !await ask({title: "Block SSH from " + net.name + "?", yes: "Block SSH", why: "This closes a way in that attackers often try. It also closes yours: if the web pages stop working, you will need the kit’s hotspot or its own screen to repair it. If another computer on this network delivers the kit’s HTTPS certificate, renewals stop too."})) return;
      if (ssh.checked && !net.ssh && !await ask({title: "Allow SSH from " + net.name + "?", yes: "Allow SSH", why: "Anyone on this network can then try to sign in to the kit’s terminal, which controls everything on it. Use a strong password or a key."})) return;
      await send({action: "set", id: net.id, mode, only, ssh: ssh.checked}, "Saved.");
    };
    return form;
  }
  $("net-habits").oninput = () => { $("net-habits").dataset.touched = "1"; };
  $("net-habits").onsubmit = async event => {
    event.preventDefault();
    const now = $("net-new").value, known = $("net-known").value;
    if (now === "open" && state.new !== "open" && !await ask({title: "Open the kit on every new network?", yes: "Open by default", why: "Any network the kit joins, including one at a hotel or a stranger’s router, could open the kit at once, see its map position and try to sign in. Nobody is asked first."})) return;
    if (known === "keep" && state.known !== "keep" && !await ask({title: "Stop asking on known networks?", yes: "Stop asking", why: "The kit will open itself on networks you chose to serve before. Someone who copies such a network could reach the kit without anyone noticing."})) return;
    delete $("net-habits").dataset.touched;
    await send({action: "habits", new: now, known}, "Saved.");
  };
  function draw() {
    if (!$("net-habits").dataset.touched) { $("net-new").value = state.new; $("net-known").value = state.known; }
    const mark = JSON.stringify([state.networks, state.others, state.hotspot, state.yours]);
    if (mark === drawn || drawn && document.querySelector(".net-card[data-touched]") && JSON.stringify(state.networks.map(n => n.id)) === $("net-now").dataset.ids) return;      // Leaves half-made choices alone
    drawn = mark; $("net-now").dataset.ids = JSON.stringify(state.networks.map(n => n.id));
    $("net-now").replaceChildren(...(state.networks.length ? state.networks.map(card) : [el("p", state.missing ? "The network choice is not running on this kit, so every network is served." : "The kit is not on any other network.", "muted")]));
    $("net-hotspot").textContent = state.hotspot ? "On. People who join the kit’s own Wi-Fi can always open the kit." : "Off. The kit has one Wi-Fi radio, so its hotspot stops while it uses another Wi-Fi network.";
    $("net-old-box").hidden = !state.others.length;
    $("net-old").replaceChildren(...state.others.map(net => {
      const item = el("li"), drop = el("button", "Forget");
      drop.setAttribute("aria-label", "Forget " + net.name);
      drop.onclick = () => send({action: "forget", id: net.id}, "Forgotten. The kit asks again next time.");
      item.append(el("span", net.name + ": " + (net.mode === "serve" ? "serve the kit" + (net.only.length ? " to " + net.only.join(", ") : "") : "just use the connection") + " "), drop);
      return item;
    }));
  }
  async function look() {
    try {
      const response = await fetch("/manager/mesh/network.json", {cache: "no-store", signal: AbortSignal.timeout(8000)});
      if (!response.ok) throw new Error();
      state = await response.json(); draw();
    } catch { if (!state) $("net-now").replaceChildren(el("p", "The network settings are not available right now.", "muted")); }
  }
  (async function tick() { if (!busy) await look(); setTimeout(tick, 5000); })();
})();
