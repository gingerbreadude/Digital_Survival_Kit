// Low power mode, on the page for backup, updates and power
(() => {
  const $ = id => document.getElementById("low-" + id), BOXES = ["tv", "video", "cpu", "sdr"];
  let state = null, busy = false, touched = false, said = "";
  const chosen = () => ({...Object.fromEntries(BOXES.map(key => [key, $(key).checked])), screen: Number($("screen").value)});
  function draw() {
    if (!state) return;
    const on = state.on, since = on && state.since ? " since " + new Date(state.since * 1000).toLocaleString([], {dateStyle: "medium", timeStyle: "short"}) : "";
    $("now").textContent = busy ? "Changing…" : said || (state.ready ? "Low power mode is " + (on ? "on" + since : "off") + "." : "Low power mode is not set up on this kit yet.");
    const b = state.board;
    $("board").textContent = b?.watts ? "The kit’s computer uses about " + b.watts.toFixed(1) + " watts now, without the screen, radios, and other USB devices." + (b.weak ? " Its power supply is too weak right now, so consider low power mode." : "") : "";
    if (!touched && state.choices) { for (const key of BOXES) $(key).checked = state.choices[key]; $("screen").value = state.choices.screen; }
    $("on").textContent = on ? "Save these choices" : "Turn low power mode on"; $("off").hidden = !on;
    for (const item of $("form").querySelectorAll("button, input, select")) item.disabled = busy || !state.ready;
  }
  async function look() { try { const answer = await fetch("/manager/mesh/power.json", {cache: "no-store"}); if (answer.ok) { state = await answer.json(); draw(); } } catch {} }
  async function set(on) {
    const body = {on, choices: chosen()};
    if (on && (!state.on || BOXES.some(key => body.choices[key] && !state.choices[key]))) {
      if (!window.kitAsk) { said = "The confirmation window did not load, so nothing was changed. Reload the page and try again."; return draw(); }
      if (!await kitAsk({title: "Save power now?", yes: "Save power", about: "Messages, maps, the library, and Wi-Fi keep working.", why: "Whatever you turn off stops at once for everyone, such as TV that is playing or a video being converted" + (body.choices.sdr ? ", or a radio recording" : "") + "."})) return;
    }
    busy = true; said = ""; draw();
    try {
      const answer = await fetch("/manager/mesh/power", {method: "POST", headers: {"Content-Type": "application/json", "X-Kit-Mesh-Request": "1"}, body: JSON.stringify(body)});
      if (!answer.ok) said = (await answer.json().catch(() => ({}))).error || "The kit could not do that."; else touched = false;
    } catch { said = "The kit did not answer. Try again."; }
    busy = false; await look();
  }
  $("form").onsubmit = event => { event.preventDefault(); set(true); }; $("off").onclick = () => set(false); $("form").onchange = () => { touched = true; };
  look(); setInterval(() => { if (!busy) look(); }, 5000);
})();
