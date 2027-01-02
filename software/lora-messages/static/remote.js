// Managing other Meshtastic radios by radio. Admin page only. Shares $, data, element, ask, act, post, notice, ago and base with mesh.js, and kitRoles with setup.js.
if (admin) (() => {
  const {ROLES, PRESET, LOCATION, fill, time} = kitRoles, EVERY = [120, 300, 900, 1800, 3600, 10800];
  const send = (action, id, more = {}) => post(base + "remote", {action, id, ...more});
  const CONTROL = "Whoever has the kit’s own radio, or can sign in here as an admin, can then change this radio from far away, including erasing it. Turning this off again needs the cable.";
  const AIR = "This is sent by radio. Others nearby can tell that the kit is transmitting, but cannot read it.";
  const TRAP = "Meshtastic cannot undo this by itself. If it goes wrong, someone has to reach the radio with a cable or a phone.";
  const button = (text, work, className) => { const b = element("button", text, className); b.type = "button"; b.onclick = work; return b; };
  const labelled = (text, field) => { const l = element("label", text + " "); l.append(field); return l; };
  const tick = (text, on) => { const l = element("label"), i = element("input"); i.type = "checkbox"; i.checked = on; l.append(i, " " + text); return [l, i]; };
  const row = (...items) => { const r = element("div", undefined, "mesh-row"); r.append(...items); return r; };
  const speed = p => (PRESET[p] || p).split(":")[0], area = code => data.remote.regions.find(r => r[0] === code)?.[1] || code;
  const cards = new Map(), opened = new Map();                         // Each radio's card, and the part of it that is open
  let picked = "";
  const notYet = () => element("p", "Select Check under Status first, so the kit knows what the radio has now.", "muted");
  const CAREFUL = "This can cut the radio off from you. The kit sends nothing unless the radio answers first, and you confirm with its name.";
  const part = (...items) => { const d = element("div"); d.append(...items); return d; };

  // Typing the name proves that the right radio is meant
  function risky(r, text, go) {
    const typed = element("input"); typed.autocomplete = "off"; typed.spellcheck = false; typed.size = 16; typed.required = true;
    const form = element("form"), yes = element("button", text, "danger"); form.append(row(labelled("Type " + r.name + " to confirm", typed), yes));
    form.onsubmit = event => { event.preventDefault(); if (typed.value.trim().toLowerCase() !== r.name.toLowerCase()) { notice("Type the radio’s name exactly as it is shown: " + r.name); return; } go(typed.value, () => { typed.value = ""; }); };
    return form;
  }

  function everyday(r) {
    const i = r.info, form = element("form"), name = element("input"), role = element("select"), every = element("select"), about = element("p", "", "muted");
    name.value = r.name; name.maxLength = 23; name.size = 16; name.required = true;
    fill(role, [...new Set([...data.remote.roles, i.role])].map(v => [v, ROLES[v]?.[0] || v]), i.role);
    fill(every, [...new Set([...EVERY, i.every])].sort((a, b) => a - b).map(v => [v, time(v)]), i.every);
    const [gpsLabel, gps] = tick("GPS on" + (i.missing ? " (it says it has none)" : ""), i.gps), [smartLabel, smart] = tick("Send its location sooner when it moves", i.smart), boxes = element("div", undefined, "mesh-checks");
    role.onchange = () => { about.textContent = ROLES[role.value]?.[1] || ""; }; role.onchange();
    boxes.append(gpsLabel, smartLabel); form.append(row(labelled("Name", name), labelled("Role", role), labelled("Sends its location every", every)), about, boxes, row(element("button", "Save by radio", "primary")));
    form.onsubmit = async event => {
      event.preventDefault();
      const body = {name:name.value.trim(), role:role.value, every:Number(every.value), gps:gps.checked, smart:smart.checked};
      if (body.name === r.name && body.role === i.role && body.every === i.every && body.gps === i.gps && body.smart === i.smart) { notice("Nothing was changed."); return; }
      const why = [body.role !== i.role && ROLES[body.role]?.[2], body.gps && !i.gps && LOCATION, AIR].filter(Boolean).join(" ");
      if (await ask({title:"Change " + r.name + " by radio?", about:"The radio restarts for most changes, and the kit checks that it kept them. This takes a minute or two.", yes:"Change it", why})) act(() => send("save", r.id, body));
    };
    return form;
  }

  function lora(r) {
    const region = element("select"), preset = element("select"), m = data.remote;
    fill(region, [...m.regions.filter(x => x[0] !== r.info.region), [r.info.region, area(r.info.region)]], r.info.region);
    const speeds = () => { const was = preset.value || r.info.preset, list = [...new Set([...m.presets, r.info.preset])].filter(p => !m.narrow.includes(region.value) || !m.wide.includes(p)); fill(preset, list.map(p => [p, PRESET[p] || p]), list.includes(was) ? was : "LONG_FAST"); };
    region.onchange = speeds; speeds();
    return part(element("p", CAREFUL, "muted"), element("p", "The radio leaves the network it is on now, and the kit loses it until the kit’s own radio uses the same speed and region. To move several radios, change the farthest one first and the kit’s own radio last.", "mesh-warn"),
      row(labelled("LoRa speed", preset), labelled("Used in", region)),
      risky(r, "Send new LoRa settings", async (typed, done) => {
        if (region.value === r.info.region && preset.value === r.info.preset) { notice("Nothing was changed."); return; }
        if (await ask({title:"Move " + r.name + " to " + speed(preset.value) + ", " + area(region.value) + "?", about:"It uses " + speed(r.info.preset) + ", " + area(r.info.region) + " now. The kit remembers that. Nothing is sent unless the radio answers first.", yes:"Move it", why:"The kit will not hear it any more, and neither will radios that stay behind. " + (region.value !== r.info.region ? "Using a region you are not in can be illegal. " : "") + TRAP}))
          { done(); act(() => send("lora", r.id, {region:region.value, preset:preset.value, typed})); }
      }));
  }

  function channels(r) {
    const body = element("div"), list = r.channels || [], own = data.setup.names.filter(n => !list.some(c => c.kit && c.name === n));
    body.append(element("p", CAREFUL, "muted"), element("p", r.channels ? "Read " + ago(r.channels_at) + ". This does not change who can manage the radio." : "Read them first. That takes a minute or two.", "muted"), row(button(r.channels ? "Read its channels again" : "Read its channels", () => act(() => send("look", r.id)))));
    if (r.channels) {
      const shown = element("ul"); shown.append(...list.map(c => element("li", c.name + (c.main ? " – main channel, cannot be changed by radio" : c.kit ? " – also on this kit" : "")))); body.append(shown);
      const pick = element("select"), choices = [...own.map(n => ["add:" + n, "Add " + n]), ...list.filter(c => !c.main).map(c => ["drop:" + c.index, "Remove " + c.name])];
      if (choices.length) {
        fill(pick, choices, choices[0][0]);
        body.append(row(labelled("Change", pick)), risky(r, "Send the change", async (typed, done) => {
          const [what, value] = [pick.value.slice(0, pick.value.indexOf(":")), pick.value.slice(pick.value.indexOf(":") + 1)], channel = what === "add" ? value : list.find(c => c.index === Number(value)).name;
          if (await ask(what === "add" ? {title:"Put " + channel + " on " + r.name + "?", about:"The kit reads its channels again first, and checks afterward that the radio kept it. Its location stays off this channel.", yes:"Add it", why:"Whoever holds that radio can then read and write on " + channel + ". The channel’s key goes over the air, encrypted so that only this radio can read it. By cable it never leaves the kit’s USB port."}
            : {title:"Remove " + channel + " from " + r.name + "?", about:"The kit reads its channels again first, and checks afterward that it is gone.", yes:"Remove it", why:"Whoever holds that radio can no longer talk on " + channel + ". If it shares its location there, that stops too. Someone who already copied the key still has it, so after a theft, make a new channel as well."}))
            { done(); act(() => send(what, r.id, {channel, typed, ...(what === "drop" ? {index:Number(value)} : {})})); }
        }));
      }
    }
    return body;
  }

  const erase = r => part(element("h4", "Erase it (factory reset)"), element("p", "For a radio that is lost or stolen: it forgets its channels, keys, name and settings. It also leaves the network for good, so this cannot be undone by radio. To use it again, set it up by cable.", "mesh-warn"),
    risky(r, "Erase this radio", async (typed, done) => {
      if (await ask({title:"Erase " + r.name + " by radio?", about:"Nothing is sent unless the radio answers first. The kit cannot check afterward that it worked.", yes:"Erase it", why:"Everything on it is gone, and the kit cannot reach it or see where it is any more. If you still hope to find it by its location, do not do this yet. Someone may already have copied its channel keys, so make new channels too."})) { done(); act(() => send("erase", r.id, {typed})); }
    }));

  const retire = r => part(element("h4", "Take it off the kit’s network"), element("p", "Removes the kit’s private channels from the radio. It keeps its other channels and settings. For a radio that should not be part of this kit any more.", "muted"),
    risky(r, "Take it off", async (typed, done) => {
      if (await ask({title:"Take " + r.name + " off the kit’s network?", about:"The kit reads its channels first, removes the kit’s private ones, and checks that they are gone. This takes a few minutes.", yes:"Take it off", why:"It can no longer read or write on the kit’s private channels, or share its location there. The kit can still manage it until someone ends that by cable. Someone who already copied the keys still has them, so after a theft, make new channels too."})) { done(); act(() => send("retire", r.id, {typed})); }
    }));

  function card(r) {
    const box = element("div", undefined, "manage-one"), i = r.info, m = data.remote, usable = !r.old && !r.erased;
    const say = [i && (ROLES[i.role]?.[0] || i.role), i && "Meshtastic " + i.version, i?.preset && speed(i.preset) + ", " + area(i.region), i && (i.gps ? "GPS on, location every " + time(i.every) : "GPS off"), r.checked ? "checked " + ago(r.checked) : "not checked yet"].filter(Boolean).join(" · ");
    const status = element("div");
    box.append(element("h3", r.name), element("p", say, "muted"), element("p", "", "muted heard"));
    if (r.old) box.append(element("p", "It allows the radio that the kit used before, not the one it uses now. Plug it into the kit to allow the new one.", "mesh-warn"));
    if (r.erased) box.append(element("p", (r.erased.sure ? "Erased by radio " : "The order to erase it was sent, without an answer, ") + ago(r.erased.at) + ".", "mesh-warn"));
    if (r.moved) box.append(element("p", (r.moved.sure ? "It moved to " : "It may have moved to ") + speed(r.moved.preset) + ", " + area(r.moved.region) + " " + ago(r.moved.at) + "." + (r.before ? " Before that it used " + speed(r.before.preset) + ", " + area(r.before.region) + "." : "") + " To reach it, give the kit’s own radio the same LoRa settings, then select Check.", "mesh-warn"));
    status.append(row(button("Check", () => act(() => send("check", r.id)), "primary"), button("Restart", async () => { if (await ask({title:"Restart " + r.name + " by radio?", about:"It is back after about half a minute.", yes:"Restart it", why:AIR + " People who use it are cut off for that time."})) act(() => send("restart", r.id)); }),
      button("Remove from this list", async () => { if (await ask({title:"Remove " + r.name + " from this list?", about:"Only the kit forgets it.", yes:"Remove it", why:"The radio itself still allows the kit’s radio to manage it. To end that, plug it into the kit and turn it off there."})) act(() => send("forget", r.id)); })));
    if (!usable) { box.append(status); return box; }
    if (!i) status.append(element("p", "Select Check to see what it has now. Then you can change its settings.", "muted"));
    const panels = [["Status", status], ["Settings", i ? everyday(r) : notYet()], ["LoRa network", i?.preset ? lora(r) : notYet(), true], ["Channels", channels(r), true], ["Take off or erase", part(element("p", CAREFUL, "muted"), retire(r), erase(r)), true]];
    const bar = element("div", undefined, "mesh-subtabs"); bar.setAttribute("role", "group"); bar.setAttribute("aria-label", "Parts of " + r.name);
    const turn = name => { opened.set(r.id, name); panels.forEach(([title, panel], n) => { panel.hidden = title !== name; bar.children[n].setAttribute("aria-pressed", String(title === name)); }); };
    bar.append(...panels.map(([title, , careful]) => { const b = button(title, () => turn(title), careful ? "careful" : ""); b.dataset.tab = title; return b; }));
    for (const [title, panel] of panels) panel.dataset.panel = title;
    box.append(bar, ...panels.map(p => p[1])); turn(panels.some(p => p[0] === opened.get(r.id)) ? opened.get(r.id) : "Status");
    return box;
  }

  let told = "";
  function show() {
    const proof = data.remote.proof, proving = proof?.state === "working";
    $("manage-proof").hidden = !proof;
    if (proof) { if ($("manage-proof").textContent !== proof.note) $("manage-proof").textContent = proof.note; $("manage-proof").className = proof.state === "failed" ? "mesh-warn" : ""; }
    if (told === "working" && proof && !proving) notice(proof.note);    // They may be on another tab by now
    told = proof?.state || "";
    const m = data.remote, here = m.here, job = m.job, working = job?.state === "working", name = id => m.radios.find(r => r.id === id)?.name || "The radio";
    $("manage-here").hidden = !here || proving;
    if (here) {
      $("manage-here-text").textContent = here.allowed ? "“" + data.radio.name + "” lets the kit manage it." : !m.ready ? "Connect the kit’s own radio once first, so the kit knows its key." : "“" + data.radio.name + "” does not let the kit manage it." + (here.usb ? "" : " Plug it in by USB to change that.");
      $("manage-allow").hidden = here.allowed || !here.usb || !m.ready; $("manage-stop").hidden = !here.allowed || !here.usb; $("manage-retire").hidden = !here.usb || !here.channels.length && !here.allowed;
    }
    $("new-manage").disabled = $("give-manage").disabled = !m.ready;
    const moving = job?.what === "move"; $("manage-job").hidden = !job || moving && !working; $("manage-job-ok").hidden = working || proving || (!job || moving) && !proof;
    if (job) { $("manage-job").textContent = (moving ? "Moving radios together" : name(job.id)) + ": " + (working ? job.step + "…" : job.note); $("manage-job").className = job.state === "failed" ? "mesh-warn" : ""; }
    $("manage-none").hidden = m.radios.length > 0;
    // A card is drawn again only when its radio changed, so half-made choices stay
    for (const [id, c] of cards) if (!m.radios.some(r => r.id === id)) { c.box.remove(); cards.delete(id); }
    for (const r of m.radios) {
      const {heard, battery, ...rest} = r, drawn = JSON.stringify([rest, data.setup.names]), old = cards.get(r.id);
      if (old?.drawn !== drawn) {
        const box = card(r);
        if (old) old.box.replaceWith(box); else $("manage-list").append(box);
        cards.set(r.id, {box, drawn});
      }
      const box = cards.get(r.id).box;
      box.querySelector(".heard").textContent = "Heard " + ago(heard) + (battery ? " · battery " + (battery > 100 ? "charging" : battery + "%") : "");
      for (const b of box.querySelectorAll("button")) b.disabled = !b.dataset.tab && (working || b.textContent !== "Remove from this list" && (!m.home || r.old));
    }
    if (job && job.state === "working" && job.id && job.id !== picked && !$("manage-list").contains(document.activeElement)) picked = job.id;
    if (!cards.has(picked)) picked = m.radios.find(r => r.id === here?.id)?.id || m.radios[0]?.id || "";
    for (const [id, c] of cards) c.box.hidden = id !== picked;
    const names = JSON.stringify([m.radios.map(r => [r.id, r.name]), picked]), pick = $("manage-pick");
    pick.hidden = m.radios.length < 2;
    if (pick.dataset.drawn !== names) {
      const held = pick.contains(document.activeElement); pick.dataset.drawn = names;
      pick.replaceChildren(...m.radios.map(r => { const b = button(r.name, () => { picked = r.id; show(); }); b.dataset.tab = r.name; b.setAttribute("aria-pressed", String(r.id === picked)); return b; }));
      if (held) pick.querySelector('[aria-pressed="true"]')?.focus();
    }
    for (const r of m.radios) if (r.checked) { const line = cards.get(r.id).box.children[1]; line.textContent = line.textContent.replace(/checked .*$/, "checked " + ago(r.checked)); }
  }
  $("manage-allow").onclick = async () => { const id = data.radio.id, name = data.radio.name; if (await ask({title:"Let the kit manage " + name + " by radio?", about:"The kit’s key goes on the radio. Its channels and settings stay as they are. It may restart.", yes:"Allow it", why:CONTROL})) act(async () => { await send("allow", id); notice("Sent to " + name + ". Keep it plugged in while the kit checks that it was kept."); }); };
  $("manage-stop").onclick = async () => { const id = data.radio.id, name = data.radio.name; if (await ask({title:"Stop letting the kit manage " + name + "?", about:"The kit’s key is taken off the radio. It may restart.", yes:"Stop it", why:"The kit cannot check, change or erase it by radio any more, even if it is lost."})) act(async () => { await send("disallow", id); notice("Sent to " + name + ". Keep it plugged in while the kit checks that it was kept."); }); };
  $("manage-retire").onclick = async () => { const {id, channels:list} = data.remote.here, name = data.radio.name; if (await ask({title:"Take " + name + " off the kit’s network?", about:(list.length ? "Removes " + list.join(", ") + " and the kit’s key from it. " : "Removes the kit’s key from it. ") + "Its other channels and settings stay. It may restart.", yes:"Take it off", why:"It can no longer talk on the kit’s private channels, and the kit cannot manage it. Someone who already copied the keys still has them."})) act(async () => { await send("retire-here", id); notice("Sent to " + name + ". Keep it plugged in while the kit checks that it was kept."); }); };
  $("manage-job-ok").onclick = () => act(() => send("dismiss", ""));
  const draw = render;
  render = function () { draw(); show(); };
})();
