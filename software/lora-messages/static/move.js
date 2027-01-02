// Moving several radios to another LoRa speed. Admin page only. Shares $, data, element, ask, act, post, notice and base with mesh.js, and kitRoles with setup.js.
if (admin) (() => {
  const {PRESET, fill} = kitRoles, speed = p => (PRESET[p] || p).split(":")[0], send = (action, more = {}) => post(base + "remote", {action, id:"", ...more});
  const STATE = {waiting:"waiting", sending:"being told now", moved:"told to move", unsure:"told to move, but it did not confirm", stuck:"did not answer or did not change", here:"arrived", missing:"no answer on the new speed yet", left:"left behind", silent:"did not answer, so it stays behind"};
  const TRAP = "Radios on different speeds cannot hear each other. Anyone whose radio is not in this list is cut off from the group until they change theirs. A radio that does not arrive needs a cable or a phone.";
  const count = n => n + (n === 1 ? " radio" : " radios");
  const button = (text, work, className) => { const b = element("button", text, className); b.type = "button"; b.onclick = work; return b; };
  const sure = (action, question) => async () => { if (!question || await ask(question)) act(() => send(action)); };
  const way = r => r.hops === null ? "distance unknown" : r.hops === 0 ? "heard directly" + (r.snr === null ? "" : ", signal " + r.snr + " dB") : r.hops + (r.hops === 1 ? " radio" : " radios") + " in between" + (r.through?.length ? ": " + r.through.join(", ") : r.traced ? "" : ", which ones is unknown");
  function show() {
    const m = data.remote, p = m.move, able = m.radios.filter(r => !r.old && !r.erased), job = m.job?.what === "move" ? m.job : null, working = job?.state === "working", busy = m.job?.state === "working";
    const stage = p?.stage || "", planning = working && !["moving", "kit", "check"].includes(stage), choosing = !working && ["", "stale"].includes(stage);
    $("move-none").hidden = able.length > 0 || Boolean(p); $("move-form").hidden = !choosing || !able.length;
    const list = JSON.stringify(able.map(r => [r.id, r.name]));
    if ($("move-radios").dataset.drawn !== list) {
      const off = [...$("move-radios").querySelectorAll("input:not(:checked)")].map(b => b.value); $("move-radios").dataset.drawn = list;
      $("move-radios").replaceChildren(...able.map(r => { const l = element("label"), i = element("input"); i.type = "checkbox"; i.value = r.id; i.checked = !off.includes(r.id); l.append(i, " " + r.name); return l; }));
    }
    const now = data.setup.settings?.preset, region = m.regions.find(r => r[0] === able[0]?.info?.region)?.[0], speeds = m.presets.filter(v => v !== now && !(m.narrow.includes(region) && m.wide.includes(v))), key = JSON.stringify(speeds);
    if ($("move-preset").dataset.drawn !== key) { const was = $("move-preset").value; $("move-preset").dataset.drawn = key; fill($("move-preset"), speeds.map(v => [v, PRESET[v] || v]), speeds.includes(was) ? was : speeds.find(v => v === "MEDIUM_FAST") || speeds[0]); }
    $("move-form").querySelector("button").disabled = busy || !m.home;
    const text = working ? job.step + "…" : !m.home && (choosing && able.length || stage === "paused") ? "Connect the kit’s own radio first. Other radios only listen to that one." : stage === "stale" ? "The plan is more than half an hour old. Radios may have moved around, so make a new one." : p?.note || (job?.state === "failed" ? job.note : "");
    $("move-note").hidden = !text; if ($("move-note").textContent !== text) $("move-note").textContent = text;
    $("move-note").className = !working && (job?.state === "failed" || stage === "paused") ? "mesh-warn" : "";
    $("move-plan").hidden = !p || stage === "stale" || planning;
    if (!p) return;
    const drawn = JSON.stringify([p, working, busy, m.home]);
    if ($("move-plan").dataset.drawn === drawn) return;
    $("move-plan").dataset.drawn = drawn;
    const going = p.radios.filter(r => r.state !== "silent"), moved = p.radios.some(r => ["moved", "unsure", "missing", "here", "sending"].includes(r.state)), stuck = p.radios.find(r => r.state === "stuck"), lost = p.radios.filter(r => r.state === "missing"), plan = stage === "planned";
    $("move-title").textContent = (p.back ? "Back from " : "From ") + speed(p.was) + " to " + speed(p.target);
    $("move-order").replaceChildren(...going.map(r => { const li = element("li"); li.append(element("strong", r.name), " – " + (plan ? way(r) : STATE[r.state])); return li; }), (() => { const li = element("li"); li.append(element("strong", p.home), " – the kit’s own radio, " + (["check", "done"].includes(stage) ? "changed" : stage === "kit" ? "changing now" : "last")); return li; })());
    const silent = p.radios.filter(r => r.state === "silent").map(r => r.name), others = plan ? (data.track?.ask?.radios || []).filter(r => !p.radios.some(x => x.id === r.id)).map(r => r.name) : [];
    const warn = [!plan && silent.length && silent.join(", ") + " did not answer before the move, and stayed on " + speed(p.was) + ".", plan && silent.length && "No answer from " + silent.join(", ") + ". Moving now leaves " + (silent.length > 1 ? "them" : "it") + " behind. Make the plan again when " + (silent.length > 1 ? "they are" : "it is") + " on and in range.",
      plan && p.stays.length && p.stays.join(", ") + " passes messages on for radios in this plan, but does not move. Some of them may be out of reach afterward.",
      others.length && "Also heard on the kit’s private channels, but not in this plan: " + others.slice(0, 12).join(", ") + (others.length > 12 ? " and " + (others.length - 12) + " more" : "") + ". They are cut off until someone changes them."].filter(Boolean);
    $("move-warn").replaceChildren(...warn.map(t => element("p", t, "mesh-warn")));
    $("move-confirm").hidden = !plan || working; $("move-confirm").querySelector("button").disabled = busy || !m.home;
    const back = button("Bring them back", sure("move-back", {title:"Bring the radios back to " + speed(p.was) + "?", about:"The kit’s own radio changes to " + speed(p.target) + ", sends the others back, and returns.", yes:"Bring them back", why:"Everyone is cut off for a few minutes while this runs. A radio that does not answer stays where it is."})), paused = stage === "paused", done = stage === "done";
    const row = working ? [] : [paused && button("Continue", sure("move-go"), "primary"), paused && stuck && button("Leave " + stuck.name + " behind", sure("move-skip", {title:"Leave " + stuck.name + " behind?", about:"The other radios move on without it.", yes:"Leave it", why:stuck.name + " stays on " + speed(p.was) + ". The group cannot hear it until someone changes it."})),
      done && lost.length && button("Check again", sure("move-check"), "primary"), done && lost.length && button("Look for them on " + speed(p.was), sure("move-find", {title:"Look for " + lost.map(r => r.name).join(", ") + " on " + speed(p.was) + "?", about:"The kit’s own radio goes back to " + speed(p.was) + " for a few minutes, tells any radio it finds there to move, and returns.", yes:"Look for them", why:"The radios that have moved cannot reach the kit during that time."})),
      (paused || done) && moved && back, (plan || done || paused && !moved) && button(plan ? "Start over" : done ? "Finish" : "Stop", sure("move-close"))].filter(Boolean);
    for (const b of row) b.disabled = busy || !m.home && !["Start over", "Finish", "Stop"].includes(b.textContent);
    $("move-buttons").replaceChildren(...row);
  }
  $("move-form").onsubmit = event => { event.preventDefault(); const radios = [...$("move-radios").querySelectorAll("input:checked")].map(b => b.value); if (!radios.length) { notice("Tick at least one radio."); return; } act(() => send("move-plan", {radios, preset:$("move-preset").value})); };
  $("move-confirm").onsubmit = async event => {
    event.preventDefault();
    const p = data.remote.move, typed = $("move-typed").value;
    if (typed.trim().toLowerCase() !== "move") { notice("Type MOVE to confirm."); return; }
    if (await ask({title:"Move " + count(p.radios.filter(r => r.state === "waiting").length) + " and the kit to " + speed(p.target) + "?", about:"This takes a few minutes for each radio. If one does not answer, the kit stops and asks you. Keep the kit on.", yes:"Move them", why:TRAP})) { $("move-typed").value = ""; act(() => send("move-start", {typed})); }
  };
  const draw = render;
  render = function () { draw(); show(); };
})();
