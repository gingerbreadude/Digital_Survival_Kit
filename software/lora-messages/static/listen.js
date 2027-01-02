// "Listen on LoRa": lets the SDR dongle receive LoRa messages. Shown on Messages, Known radios and the map when the kit has the SDR update.
(() => {
  const shell = document.querySelector("main"), base = shell?.dataset.admin === "1" ? "/manager/mesh/" : "/mesh/";
  const element = (tag, text, name) => { const node = document.createElement(tag); if (text !== undefined) node.textContent = text; if (name) node.className = name; return node; };
  async function post(body) {
    const response = await fetch(base + "listen", {method:"POST", headers:{"Content-Type":"application/json", "X-Kit-Mesh-Request":"1"}, body:JSON.stringify(body), signal:AbortSignal.timeout(25000)});
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || "The kit could not do that.");
    return result;
  }
  // The antenna that suited a radio station may be the wrong length for LoRa
  let bar = null;
  async function antenna(before) {
    for (let i = 0; i < 5; i++) {
      const found = await fetch(base + "listen.json", {cache:"no-store"}).then(r => r.ok ? r.json() : {}).catch(() => ({}));
      if (found.near) return bar.antenna(found.near * 1e6, before);
      await new Promise(done => setTimeout(done, 2000));
    }
  }
  // Starts at once when the dongle is free. When the radio page is using it, says what would stop and asks first.
  const mine = () => { try { sessionStorage.setItem("kit-sdr-mine", Date.now()); } catch {} return true; };      // The bar does not tell people what they did themselves
  async function start() {
    mine();
    try { bar = window.kitBar || top.kitBar || null; } catch {}
    const before = bar?.tuned ? await bar.tuned() : null, tell = result => { if (bar?.antenna) antenna(before); return result; };
    const result = await post({do:"start"});
    if (!result.busy) return tell(result);
    if (!await (window.kitHoldFirst ? ask => kitHoldFirst("lora", ask) : kitAsk)({title:"Stop the radio and listen on LoRa?", yes:"Stop the radio",
      about:"The radio page is using the SDR now." + (result.recording ? " It is also recording. The recording ends here and is saved." : ""),
      why:"The SDR does one job at a time. The station stops for everyone who is listening, including alerts such as weather radio."})) return result;
    return tell(await post({do:"start", agreed:true}));
  }
  window.kitListen = start;
  if (document.getElementById("sdr") && base === "/manager/mesh/") return;      // This page has the full controls
  const box = element("div", undefined, "listen-lora"), text = element("span"), go = element("button", "Listen on LoRa"), swap = element("button"), stop = element("button", "Stop listening"), survey = element("a", "Survey the area"), water = element("a", "Waterfall");
  box.hidden = true; text.setAttribute("role", "status"); for (const b of [go, swap, stop]) b.type = "button";
  survey.href = base + "survey/"; survey.className = "mesh-button"; water.href = "/radio/#waterfall"; water.className = "mesh-button"; water.title = "See what the SDR hears"; if (top !== window) survey.target = water.target = "_top";
  box.append(text, go, swap, stop, water, survey);
  let now = null, busy = false, failed = "";
  const name = net => net === "core" ? "MeshCore" : "Meshtastic";
  function draw() {
    const s = now;
    box.hidden = !s || !s.ready || s.state === "missing" && s.mode !== "on";
    if (box.hidden) return;
    const free = s.can && !busy, say = {listening:"The SDR is listening on LoRa (" + name(s.net) + ").", starting:"The SDR is starting to listen on LoRa…", radio:"LoRa listening is paused: the radio page is using the SDR.",
      missing:"The SDR dongle is not plugged in.", waiting:"A LoRa radio is connected, so the SDR is not listening on LoRa.", off:"The SDR is not listening on LoRa.", survey:"The SDR is surveying the LoRa networks here."}[s.state] || s.problem || "The SDR has a problem.";
    const words = failed || say + (s.held ? "" : s.locked ? s.can ? " Kept for some accounts." : " The controls are kept for some accounts." : "");
    if (text.textContent !== words) text.textContent = words;
    box.classList.toggle("on", s.state === "listening");
    go.hidden = !free || !["radio", "waiting", "off"].includes(s.state);
    swap.hidden = stop.hidden = !free || !["listening", "starting"].includes(s.state);
    water.hidden = s.state !== "listening";
    survey.hidden = s.state === "missing"; survey.textContent = s.state === "survey" ? "See the survey" : "Survey the area";
    swap.textContent = "Switch to " + name(s.net === "core" ? "tastic" : "core");
  }
  async function load() {
    try {
      const response = await fetch(base + "listen.json", {cache:"no-store", signal:AbortSignal.timeout(8000)});
      if (response.ok) now = await response.json();
    } catch {}
    draw();
  }
  async function act(work) {
    busy = true; failed = ""; draw();
    try { await work(); } catch (error) { failed = error.message; setTimeout(() => { failed = ""; draw(); }, 8000); }
    busy = false; await load();
  }
  go.onclick = () => act(start);
  swap.onclick = async () => { const net = now.net === "core" ? "tastic" : "core"; if (window.kitRetuneAsk && !await kitRetuneAsk(net, now)) return; act(() => post({do:"net", net})); };
  stop.onclick = () => mine() && act(() => post({do:"stop"}));
  const place = () => {
    const slot = document.querySelector("[data-listen]");
    if (!slot) return setTimeout(place, 500);                                  // The map adds its panel later
    slot.replaceChildren(box);
    (async function tick() { if (!document.hidden) await load(); setTimeout(tick, now?.state === "starting" ? 2000 : 6000); })();
  };
  place();
})();
