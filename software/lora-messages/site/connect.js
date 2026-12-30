(() => {
  const $ = id => document.getElementById(id);
  const el = (tag, text, name) => { const node = document.createElement(tag); if (text) node.textContent = text; if (name) node.className = name; return node; };
  const say = text => { $("join-said").textContent = text; $("join-said").hidden = !text; };
  let shown = false, drawn = "", timer = 0, changed = false;
  const ask = question => window.kitAsk ? kitAsk(question) : (say("The confirmation window did not load, so nothing is shown. Reload the page and try again."), Promise.resolve(false));
  function code(title, svg, lines) {
    const card = el("article", "", "join-card"), picture = document.importNode(new DOMParser().parseFromString(svg, "image/svg+xml").documentElement, true);
    picture.setAttribute("role", "img"); picture.setAttribute("aria-label", "QR code: " + title);
    card.append(el("h3", title), picture);
    for (const [name, value] of lines) { const line = el("p", name + " "); line.append(el("strong", value)); card.append(line); }
    return card;
  }
  function draw(sheet) {
    const mark = JSON.stringify(sheet);
    if (mark === drawn) return;
    if (drawn) { changed = true; say("The kit’s settings changed, so these codes are new. Replace any printed copies."); }
    drawn = mark;
    const cards = [];
    if (sheet.ssid) cards.push(code("1. Join the Wi-Fi", sheet.join, [["Wi-Fi name", sheet.ssid], sheet.password ? ["Password", sheet.password] : ["Password", "none"]]), code("2. Open the kit", sheet.open, [["Address", sheet.url]]));
    for (const net of sheet.networks) cards.push(code("Already on " + net.name + "?", net.open, [["Address", net.url]]));
    $("join-codes").replaceChildren(...cards);
    $("join-foot").textContent = (sheet.ssid ? "If the phone says there is no internet, choose to stay connected. " : "") + "Made on " + new Date().toLocaleDateString([], {dateStyle: "long"}) + ". Out of date if the Wi-Fi name, password, or address changes.";
    if (!cards.length) say("The kit has no hotspot and is not served on any network, so there is nothing to connect to.");
    else if (sheet.ssid && !sheet.on && !changed) say("The kit’s hotspot is off right now, so the first two codes work only when it is on again.");
    $("sheet").hidden = $("join-print").hidden = $("join-full").hidden = !cards.length;
  }
  async function load() {
    clearTimeout(timer);
    if (!shown) return;
    try {
      const response = await fetch("/manager/mesh/connect", {method: "POST", headers: {"Content-Type": "application/json", "X-Kit-Mesh-Request": "1"}, body: "{}", signal: AbortSignal.timeout(60000)});
      const sheet = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(sheet.error || "The kit could not read its settings.");
      if (shown) draw(sheet);
    } catch (error) { if (shown) say(drawn ? "The kit is not answering, so these codes may be out of date." : error.name === "TimeoutError" ? "The kit did not answer. Try again." : error.message); }
    if (shown) timer = setTimeout(load, 20000);
  }
  const buttons = () => { $("join-show").hidden = shown; $("join-hide").hidden = !shown; };
  $("join-show").onclick = async () => {
    if (!await ask({title: "Show the kit’s Wi-Fi password?", yes: "Show the codes", why: "Anyone who sees or photographs this sheet can join the kit’s Wi-Fi, from then on, and open its pages. A printed sheet can be lost or copied. To shut people out again, you have to change the Wi-Fi password. Check who can see the screen."})) return;
    shown = true; drawn = ""; changed = false; say(""); buttons(); load();
  };
  $("join-hide").onclick = () => { shown = false; clearTimeout(timer); drawn = ""; $("join-codes").replaceChildren(); $("sheet").hidden = $("join-print").hidden = $("join-full").hidden = true; say(""); buttons(); };
  $("join-print").onclick = async () => { await load(); print(); };
  $("join-full").onclick = () => $("sheet").requestFullscreen?.().catch(() => say("This browser does not allow full screen here."));
})();
