(() => {
  const $ = id => document.getElementById(id);
  let state = null, busy = false, touched = {fan: false, gps: false, battery: false}, note = "";
  const pin = p => "GPIO " + p + " (header pin " + state.header[p] + ")";
  function fill(box, rows, value) {
    const sign = JSON.stringify(rows);
    if (box.dataset.drawn !== sign) { box.dataset.drawn = sign; box.replaceChildren(...rows.map(([v, text]) => new Option(text, v))); }
    box.value = String(value);
  }
  function draw() {
    $("pins-note").hidden = !note; $("pins-note").textContent = note;
    if (!state) return;
    for (const item of document.querySelectorAll("form button, form input, form select")) item.disabled = busy || !state.ready || !state.can;
    if (!state.ready || !state.can) { $("fan-now").textContent = $("gps-now").textContent = $("battery-now").textContent = state.ready ? "This computer has no pins that the kit can switch." : "This is not set up on this kit yet."; return; }
    const {fan, gps, now} = state;
    $("fan-hot").textContent = state.hot;
    $("fan-now").textContent = !fan.use ? "The kit does not switch a fan." : !now ? "The fan program is not running. The fan should be on." : "The fan is " + (now.on ? "on" : "off") + (now.testing ? " for a test" : "") + (now.heat === null ? "." : ". The processor is at " + Math.round(now.heat) + " °C.");
    if (!touched.fan) {
      $("fan-use").checked = fan.use; $("fan-mode").value = fan.mode; $("fan-on").value = fan.on; $("fan-off").value = fan.off; $("fan-low").value = fan.low ? "1" : "";
      fill($("fan-pin"), [...new Set([...state.free, ...(fan.use ? [fan.pin] : [])])].sort((a, b) => a - b).map(p => [p, pin(p)]), fan.pin);
    }
    $("fan-heat").hidden = $("fan-mode").value !== "auto"; $("fan-test").disabled ||= !fan.use || !now;
    battery(); drawings();
    $("gps-form").hidden = !gps;
    if (!gps) { $("gps-now").textContent = "This kit’s GPS is set up in another way, so its pins cannot be changed here."; return; }
    $("gps-now").textContent = "Timing on " + pin(gps.pps) + ". The kit sends on " + pin(state.serial[gps.serial][0]) + " and listens on " + pin(state.serial[gps.serial][1]) + "." + (state.restart ? " These pins are used after the next restart." : "");
    if (!touched.gps) {
      fill($("gps-pps"), [...new Set([...state.free, gps.pps])].sort((a, b) => a - b).map(p => [p, pin(p)]), gps.pps);
      fill($("gps-serial"), Object.entries(state.serial).map(([k, [out, into]]) => [k, "kit sends on GPIO " + out + " (pin " + state.header[out] + "), listens on GPIO " + into + " (pin " + state.header[into] + ")"]), gps.serial);
    }
  }
  function battery() {
    const cell = state.battery, now = state.meter, h = n => n + (n === 1 ? " hour" : " hours");
    $("battery-now").textContent = !cell.use ? "Not used. This is optional: the kit works without it." : state.restart_battery ? "Restart the kit to turn on the monitor’s pins." : !now ? "The battery program is not running." : now.fault ||
      now.volts.toFixed(2) + " V. " + (now.amps < -.02 ? "Charging with " + (-now.amps).toFixed(2) + " A" : "The kit uses " + now.amps.toFixed(2) + " A, " + now.watts.toFixed(1) + " W") + ". " + (now.share === null ? "The charge level shows after the battery has been full once." : (now.sure ? "" : "About ") + now.share + " % left" + (now.hours ? ", " + (now.amps < 0 ? "full in about " : "enough for about ") + h(now.hours) : "") + "." + (now.sure ? "" : " This is a guess until the battery is full again, because the kit was off.")) + (now.over ? " The current is higher than this module can measure." : "");
    if (!touched.battery) {
      $("battery-use").checked = cell.use; $("battery-saver").checked = cell.saver; $("battery-reverse").checked = cell.reverse;
      for (const key of ["capacity", "shunt", "full", "empty"]) $("battery-" + key).value = cell[key];
      $("battery-low").value = String(cell.low); if ($("battery-low").value === "") { $("battery-low").append(new Option(cell.low + " % is left", cell.low)); $("battery-low").value = String(cell.low); }
      fill($("battery-address"), Array.from({length: 16}, (_, i) => [64 + i, "0x" + (64 + i).toString(16) + (i ? "" : " (usual)")]), cell.address);
      const rows = [...new Set([...state.pairs, ...(cell.use ? [cell.pair] : [])])]; fill($("battery-pair"), rows.map(p => { const [d, c] = p.split("-"); return [p, "data on GPIO " + d + " (pin " + state.header[d] + "), clock on GPIO " + c + " (pin " + state.header[c] + ")"]; }), rows.includes(cell.pair) ? cell.pair : rows[0] ?? "");
    }
    $("battery-rest").hidden = !$("battery-use").checked; $("battery-charged").hidden = !cell.use; $("battery-charged").disabled ||= !now || Boolean(now.fault);
    if (!state.pairs.length && !cell.use) { $("battery-now").textContent = "No pins for a battery monitor are free, or this is not a Raspberry Pi 5."; $("battery-form").hidden = true; }
  }
  // The wiring diagrams show the pins that are chosen in the form right now
  const sheets = {};
  async function drawings() {
    for (const box of document.querySelectorAll("[data-drawing]")) {
      const name = box.dataset.drawing;
      if (!sheets[name]) { sheets[name] = fetch("/wiki/hardware/" + name + ".svg").then(a => a.ok ? a.text() : Promise.reject()).then(text => { box.replaceChildren(document.importNode(new DOMParser().parseFromString(text, "image/svg+xml").documentElement, true)); }).catch(() => { delete sheets[name]; }); }
      await sheets[name];
      const put = (key, p, what) => { const spot = box.querySelector("[data-pin=" + key + "]"); if (spot && p) spot.textContent = state.header[p] + " · GPIO" + p + (what ? " " + what : ""); };
      if (name === "fan") put("fan", $("fan-pin").value, "");
      if (name === "gps" && state.gps) { const [out, into] = state.serial[$("gps-serial").value] || []; put("tx", out, "sends"); put("rx", into, "listens"); put("pps", $("gps-pps").value, "timing"); }
      if (name === "battery") { const [d, c] = ($("battery-pair").value || "2-3").split("-"); put("sda", d, "data"); put("scl", c, "clock"); }
    }
  }
  async function look() { try { const answer = await fetch("/manager/mesh/pins.json", {cache: "no-store"}); if (answer.ok) { state = await answer.json(); draw(); } } catch {} }
  async function send(body, form, done) {
    busy = true; note = ""; draw();
    try {
      const answer = await fetch("/manager/mesh/pins", {method: "POST", headers: {"Content-Type": "application/json", "X-Kit-Mesh-Request": "1"}, body: JSON.stringify(body)});
      if (answer.ok) { note = done; if (form) touched[form] = false; } else note = (await answer.json().catch(() => ({}))).error || "The kit could not do that.";
    } catch { note = "The kit did not answer. Try again."; }
    busy = false; await look(); draw(); if (note) $("pins-note").scrollIntoView({block: "nearest"});
  }
  const ask = question => window.kitAsk ? kitAsk(question) : (note = "The confirmation window did not load, so nothing was changed. Reload the page and try again.", draw(), Promise.resolve(false));
  $("fan-form").onsubmit = async event => {
    event.preventDefault();
    const old = state.fan, fan = {use: $("fan-use").checked, mode: $("fan-mode").value, on: Number($("fan-on").value), off: Number($("fan-off").value), low: Boolean($("fan-low").value), pin: Number($("fan-pin").value)};
    if (fan.off > fan.on - 3) { note = "The fan must go off at least 3 °C below the temperature where it goes on."; return draw(); }
    if (fan.use && (!old.use || old.pin !== fan.pin || old.low !== fan.low) && !await ask({title: "Switch the fan on " + pin(fan.pin) + "?", yes: "Use this pin", about: "The kit starts using it at once. Then run the fan for 10 seconds to check it.", why: "If the fan is not wired to this pin, it stops cooling the kit. If something else is wired to it, that could be damaged."})) return;
    if (old.use && !fan.use && !await ask({title: "Stop switching the fan?", yes: "Stop", why: "The kit lets go of the pin, so the fan will probably stop. A hot kit slows down and can turn itself off."})) return;
    send({action: "fan", fan}, "fan", fan.use ? "Saved. Run the fan for 10 seconds to check it." : "Saved. The kit does not switch a fan now.");
  };
  $("fan-test").onclick = () => send({action: "test"}, "", "The fan runs for 10 seconds. If you do not hear it, check the pin and the wiring.");
  $("gps-form").onsubmit = async event => {
    event.preventDefault();
    const pps = Number($("gps-pps").value), serial = Number($("gps-serial").value), [out, into] = state.serial[serial];
    if (pps === state.gps.pps && serial === state.gps.serial) { note = "Those are the pins in use, so nothing changed."; return draw(); }
    if (pps === out || pps === into) { note = "The timing signal and the serial data need different pins."; return draw(); }
    if (await ask({title: "Move the GPS receiver to other pins?", yes: "Save GPS pins", about: "Timing: " + pin(pps) + ".\nReceiver TX to " + pin(into) + ", receiver RX to " + pin(out) + ".\nThe change starts with the next restart.", why: "Until the wires match, the kit has no position and no GPS time. This also changes the Raspberry Pi’s start-up settings. The kit keeps a copy of the old ones."}))
      send({action: "gps", pps, serial}, "gps", "Saved. Shut the kit down, move the wires, and start it again.");
  };
  $("fan-form").oninput = () => { touched.fan = true; draw(); }; $("gps-form").oninput = () => { touched.gps = true; drawings(); }; $("battery-form").oninput = () => { touched.battery = true; draw(); };
  $("battery-form").onsubmit = async event => {
    event.preventDefault();
    const old = state.battery, number = key => Number($("battery-" + key).value), battery = $("battery-use").checked ? {use: true, pair: $("battery-pair").value, address: number("address"), shunt: number("shunt"), capacity: number("capacity"), full: number("full"), empty: number("empty"), low: number("low"), saver: $("battery-saver").checked, reverse: $("battery-reverse").checked} : {use: false}, move = battery.use && (!old.use || old.pair !== battery.pair);
    if (battery.use && battery.empty >= battery.full) { note = "The full voltage must be higher than the empty one."; return draw(); }
    if (move) { const [d, c] = battery.pair.split("-"); if (!await ask({title: "Use these pins for the battery monitor?", yes: "Use these pins", about: "SDA to " + pin(d) + ", SCL to " + pin(c) + ".\nThe change starts with the next restart.", why: "This changes the Raspberry Pi’s start-up settings. The module needs 3.3 V: with 5 V it can destroy the Raspberry Pi. A module with too small a shunt can overheat."})) return; }
    send({action: "battery", battery}, "battery", move ? "Saved. Restart the kit to turn on the monitor’s pins." : "Saved.");
  };
  $("battery-charged").onclick = () => send({action: "full"}, "", "The kit now counts from a full battery.");
  look().then(() => send({action: "look"}, "", "")); setInterval(() => { if (!busy) look(); }, 3000);
})();
