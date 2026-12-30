// Asks what to do when the kit joins a new network. It stays until someone answers, dismisses it, or the network is gone.
// It shows on the kit's own screen, and to an admin on the administration pages. Answering needs the admin sign-in.
(() => {
  if (window !== top || window.kitNetwork) return;
  window.kitNetwork = true;
  const managing = location.pathname.startsWith("/manager/"), from = managing ? "/manager/mesh/network.json" : "/mesh/network.json";
  if (location.pathname === "/manager/network/") return;                        // That page asks by itself
  const el = (tag, text, name) => { const node = document.createElement(tag); if (text) node.textContent = text; if (name) node.className = name; return node; };
  const dismissed = key => { try { return localStorage.getItem("kit-network-later") === key; } catch { return false; } };
  let box = null, shown = "";
  const close = () => { box?.remove(); box = null; shown = ""; };
  function show(ask) {
    close(); shown = ask.key;
    box = el("section", "", "kit-net"); box.setAttribute("role", "region"); box.setAttribute("aria-label", "New network");
    const note = el("p", "", "kit-net-note"), row = el("div", "", "kit-ask-row"), use = el("button", "Keep current settings", "primary"), serve = el("button", "Open to everyone"), later = el("button", "Not now"), more = el("a", "More choices");
    note.setAttribute("role", "status"); note.hidden = true; more.href = "/manager/network/";
    const choose = async (button, mode) => {
      if (mode === "serve" && !(window.kitAsk && await kitAsk(kitNetworkWhy(ask.name)))) return;
      for (const b of [serve, use, later]) b.disabled = true;
      try {
        const response = await fetch("/manager/mesh/network", {method: "POST", headers: {"Content-Type": "application/json", "X-Kit-Mesh-Request": "1"}, body: JSON.stringify(mode === "serve" ? {action: "set", id: ask.id, mode, only: [], ssh: true} : {action: "keep", id: ask.id}), signal: AbortSignal.timeout(90000)});
        if (response.status === 401) throw new Error("Sign in as the kit admin to choose.");
        if (!response.ok) throw new Error((await response.json().catch(() => ({}))).error || "The kit could not save that. Try again.");
        close();
      } catch (error) {
        note.textContent = error.name === "TimeoutError" ? "The kit did not answer. Try again." : error.message; note.hidden = false;
        for (const b of [serve, use, later]) b.disabled = false;
      }
    };
    serve.onclick = () => choose(serve, "serve"); use.onclick = () => choose(use, "use");
    later.onclick = () => { try { localStorage.setItem("kit-network-later", ask.key); } catch {} close(); };
    for (const b of [serve, use, later]) b.type = "button";
    row.append(use, serve, later, more);
    const now = ask.known && ask.mode === "serve" ? (ask.only.length ? "serve the kit to " + ask.only.join(", ") : "serve the kit to everyone") : "closed. The kit uses the connection, but nobody on the network can open the kit";
    box.append(el("h2", ask.known ? "The kit is back on a known network" : "The kit joined a new network"), el("p", ask.name + ". It stays closed until you choose."), el("p", "Current settings: " + now + "."));
    if (ask.kind === "wifi" && !ask.hotspot) box.append(el("p", "The kit’s own hotspot is off while it uses this Wi-Fi. While this network is closed, only the kit’s own screen can open the kit.", "kit-net-note"));
    box.append(note, row); document.body.append(box);
  }
  async function look() {
    let wait = 8000;
    try {
      const response = await fetch(from, {cache: "no-store", signal: AbortSignal.timeout(6000)});
      if (response.status === 401 || response.status === 403 || response.status === 404) return;
      const state = await response.json();
      if (state.stop) return;                                                  // Not the kit's own screen
      if (!state.ask || dismissed(state.ask.key)) close(); else if (shown !== state.ask.key) show(state.ask);
    } catch { wait = 15000; }
    setTimeout(look, wait);
  }
  look();
})();
// While the kit uses its own certificate, offer it once to people on the secure pages.
(async () => {
  if (window !== top || location.protocol !== "https:" || /^\/(trust|manager)\//.test(location.pathname)) return;
  try {
    const info = await (await fetch("/trust/info.json", {cache: "no-store"})).json();
    if (info.kind !== "own" || localStorage.getItem("kit-trust-later") === info.print) return;
    const el = (tag, text, name) => { const node = document.createElement(tag); node.textContent = text; if (name) node.className = name; return node; };
    const box = el("section", "", "kit-net"), row = el("div", "", "kit-ask-row"), go = el("button", "Show me how", "primary"), no = el("button", "Not now");
    box.setAttribute("role", "region"); box.setAttribute("aria-label", "The kit’s certificate"); go.type = no.type = "button";
    const later = () => { localStorage.setItem("kit-trust-later", info.print); box.remove(); };
    go.onclick = () => { later(); location.href = "/trust/"; }; no.onclick = later;
    row.append(go, no);
    box.append(el("h2", "Want to stop the security warning?"), el("p", "The kit is offline, so it uses a certificate it made itself. You can install it once so this device trusts the kit. Everything works without it too."), row);
    document.body.append(box);
  } catch {}
})();
