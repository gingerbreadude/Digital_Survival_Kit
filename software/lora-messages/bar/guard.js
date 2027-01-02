// Tells people when their link to the kit is not encrypted. Not on the kit's own screen.
(async () => {
  if (window !== top || location.protocol !== "http:" || window.kitPlain) return;
  window.kitPlain = true;
  try {
    const state = await (await fetch("/secure/link.json", {cache: "no-store"})).json();
    if (state.link !== "plain" || state.warn === false) return;
    const strip = document.createElement("div"), strong = document.createElement("strong"), off = state.kind === "off";
    strip.className = "kit-plain"; strip.setAttribute("role", "region"); strip.setAttribute("aria-label", "Connection warning");
    strong.textContent = "This link is not encrypted. ";
    strip.append(strong, "Others on this network could read or change what you see and send. " + ({https: "Private messages, access codes, and admin pages are closed here. ", admin: "Private messages need the admin sign-in here. ", codes: "That includes access codes and passwords. "}[state.private] || ""));
    if (!off) { const go = document.createElement("a"); go.href = "/secure/?to=" + location.pathname + location.search; go.textContent = "Use the secure address"; strip.append(go); }
    const add = () => document.body.prepend(strip);
    document.body ? add() : addEventListener("DOMContentLoaded", add);
  } catch {}
})();
// Low power mode: say so where people would miss something.
(async () => {
  if (window !== top || window.kitLow || !/^\/($|tv\/|videos\/|radio\/|health\/|manager\/$)/.test(location.pathname)) return;
  window.kitLow = true;
  try {
    const answer = await fetch("/power/state.json", {cache: "no-store"});
    if (!answer.ok) return;
    const state = await answer.json(), off = [["tv", "TV"], ["video", "videos"], ["sdr", "the radio receiver"]].filter(([key]) => state.choices[key]).map(([, name]) => name);
    if (!state.on) return;
    const strip = document.createElement("div"), strong = document.createElement("strong"), more = document.createElement("a");
    strip.className = "kit-plain kit-low"; strip.setAttribute("role", "region"); strip.setAttribute("aria-label", "Low power mode");
    strong.textContent = "Low power mode is on. "; more.href = "/power/"; more.textContent = "What this means";
    strip.append(strong, off.length ? "Off to save the battery: " + off.join(", ") + ". " : "", more);
    const add = () => document.body.prepend(strip);
    document.body ? add() : addEventListener("DOMContentLoaded", add);
  } catch {}
})();
// One confirmation window for anything that affects the kit's security or gives away who or where it is. It always says why it asks.
// Messages calls kitAsk itself. The pages below belong to other services, so their buttons are caught here before they act.
(() => {
  if (window.kitAsk) return;
  const sheet = document.createElement("link");
  sheet.rel = "stylesheet"; sheet.href = "/bar/guard.css"; document.head.append(sheet);
  const el = (tag, text, name) => { const node = document.createElement(tag); if (text) node.textContent = text; if (name) node.className = name; return node; };
  let open = null;

  // ask({title, about, why, yes, once}) answers true only when the person selects the yes button. "once" asks once per visit.
  // With pick: {label, options: [[value, text]], value} it also shows a choice, and answers {value} instead of true.
  window.kitAsk = ({title, about = "", why, yes = "Continue", once = "", pick = null}) => {
    try { if (once && sessionStorage.getItem("kit-asked-" + once)) return Promise.resolve(true); } catch {}
    if (open) return Promise.resolve(false);
    const done = answer => { if (answer && once) try { sessionStorage.setItem("kit-asked-" + once, "1"); } catch {} return answer; };
    if (!window.HTMLDialogElement?.prototype.showModal) { const agreed = done(confirm([title, about, "Why this asks: " + why].filter(Boolean).join("\n\n"))); return Promise.resolve(agreed && pick ? {value: pick.value ?? pick.options[0][0]} : agreed); }
    return new Promise(resolve => {
      const box = el("dialog", "", "kit-ask"), heading = el("h2", title), reason = el("div", "", "kit-ask-why"), row = el("div", "", "kit-ask-row"), no = el("button", "Cancel"), go = el("button", yes, "primary");
      heading.id = "kit-ask-title"; reason.id = "kit-ask-why"; no.type = go.type = "button"; no.autofocus = true;
      box.setAttribute("aria-labelledby", heading.id); box.setAttribute("aria-describedby", reason.id);
      reason.append(el("strong", "Why this asks"), el("p", why));
      box.append(heading, ...about.split("\n").filter(Boolean).map(line => el("p", line)), reason, row);
      const choice = pick && el("select");
      if (pick) {
        const label = el("label", pick.label, "kit-ask-pick");
        for (const [value, text] of pick.options) { const o = el("option", text); o.value = value; choice.append(o); }
        choice.value = pick.value ?? pick.options[0][0]; label.append(choice); row.before(label);
      }
      row.append(no, go);
      no.onclick = () => box.close(); go.onclick = () => box.close("yes");
      box.onclose = () => { open = null; box.remove(); const agreed = done(box.returnValue === "yes"); resolve(agreed && pick ? {value: choice.value} : agreed); };
      open = box; document.body.append(box); box.showModal(); no.focus();
    });
  };

  window.kitNetworkWhy = name => ({title: "Serve the kit on " + name + "?", yes: "Serve the kit", why: "Everyone on this network will be able to open the kit, see its map position and read its message board and public messages. The network can also see the kit’s name. On a shared network, such as a hotel or café, that includes strangers."});
  const text = id => document.getElementById(id)?.selectedOptions?.[0]?.textContent || "";
  const online = what => ({title: what, yes: "Use the internet", once: "internet",
    why: "The kit works offline. This contacts an outside site, which sees your internet address and what you asked for. Your internet provider can see which site it was. You are asked once per visit."});
  const place = what => ({title: what, yes: "Send this area",
    why: "The map servers see the exact area you ask for and your internet address. If that area is around the kit, it gives away where the kit is. For more privacy, choose a much larger area or download it before you travel."});
  // [what to catch, what to ask]. A rule that answers nothing lets the action through.
  const RULES = [
    ["click", "#create", () => location.pathname.startsWith("/manager/maps") && place("Download this map area?")],
    ["click", "#download-sheets", () => place("Download these topo sheets?")],
    ["click", "#area-list button", button => button.textContent === "Find US topo sheets" && place("Search for topo sheets of this area?")],
    ["submit", "#update", () => location.pathname.startsWith("/manager/maps") && online("Download a new world map?")],
    ["submit", '#youtube-search, form[action$="/online/download"], form[action="/manager/videos/add"]', () => online("Use the internet for videos?")],
    ["click", "#admin-unlock", () => ({title: "Open the receiver controls to everyone?", yes: "Open controls",
      why: "Anyone on the kit’s Wi-Fi will be able to change the station, stop the receiver, and start recordings. You are the only one who can now."})],
    ["click", "#admin-setup", () => ({title: "Set this receiver admin password?", yes: "Set password",
      why: "This password decides who can lock the receiver. Do not reuse a password from somewhere else, and keep it somewhere safe."})],
    ["click", "#reset-admin-password", () => ({title: "Replace the receiver admin password?", yes: "Replace password",
      why: "The current password stops working, so other admins who use it are locked out until you give them the new one."})],
    ["click", "#relay-links input[type=checkbox]", box => box.checked && (/locations/.test(box.getAttribute("aria-label")) ?
      {title: "Pass on locations the SDR hears?", yes: "Pass locations", why: "People on the second channel will see where people on the first one are. Those people are not told."} :
      {title: "Pass on messages the SDR hears?", yes: "Pass messages", why: "People on the second channel will read what others write on the first one. Those people are not told, and the kit starts sending by radio on its own."})],
    ["submit", "#relay-form", form => form.querySelector("#relay-source").value.slice(0, 3) === form.querySelector("#relay-to").value.slice(0, 3) && ({title: "Pass on what the SDR hears?", about: "From " + text("relay-source") + " to " + text("relay-to") + ".", yes: "Pass it on",
      why: "People on the second channel will read what others write on the first one. Those people are not told, and the kit starts sending by radio on its own."})],
    ["submit", 'form[action="/manager/board/code"]', () => ({title: "Create a new posting code?", yes: "Create code", why: "The old code stops working at once. Anyone you give the new one to can post to everybody on the kit’s Wi-Fi."})],
    ["submit", 'form[action="/manager/board/lock"]', form => /Reopen/.test(form.textContent) && {title: "Let guests post again?", yes: "Let guests post", why: "Everyone who still has the posting code can write to everybody on the kit’s Wi-Fi again."}],
  ];
  let passed = null;
  const guard = event => {
    if (!(event.target instanceof Element)) return;
    for (const [type, what, ask] of RULES) {
      const target = type === event.type && event.target.closest(what);
      if (!target || target.disabled) continue;
      if (passed === target) return;
      const question = ask(target);
      if (!question) continue;
      const before = target.type === "checkbox" ? !target.checked : null, label = target.getAttribute("aria-label"), by = event.submitter;
      event.preventDefault(); event.stopImmediatePropagation();
      kitAsk(question).then(yes => {
        if (!yes) return;
        // Lists redraw while the window is open, so find the same control again
        const now = target.isConnected ? target : label && [...document.querySelectorAll(what)].find(node => node.getAttribute("aria-label") === label);
        if (!now || now.disabled || before !== null && now.checked !== before) return alert("This page changed while you were deciding, so nothing was done. Please try again.");
        passed = now;
        try { if (type === "submit") now.requestSubmit(by?.isConnected ? by : undefined); else now.click(); } finally { passed = null; }
      });
      return;
    }
  };
  addEventListener("click", guard, true);
  addEventListener("submit", guard, true);
})();
// Lock or open the main controls of an app: radio, tv or lora. Answers false if the person changed their mind.
window.kitControl = async (app, level, held = false) => {
  const about = {radio: ["the radio", "Anyone who can open the kit can then change the station for all listeners, and record."], tv: ["TV", "Everyone who can open the kit, on its hotspot or on a network it serves, can then watch and use the tuner."],
    lora: ["LoRa listening", "Anyone who can open the kit can then start, stop or switch what the SDR listens for. That can stop the radio, or the messages it picks up."]}[app];
  if (level === "everyone" && !(window.kitAsk && await window.kitAsk({title: "Open " + about[0] + " to everyone?", why: about[1], yes: "Open to everyone"}))) return false;
  const answer = await fetch("/manager/sign-in/act", {method: "POST", headers: {"Content-Type": "application/json", "X-Kit-Request": "1"}, body: JSON.stringify({do: "control", app, level, held})});
  if (!answer.ok) throw new Error((await answer.json().catch(() => ({}))).error || "The kit could not save that. Try again.");
  return true;
};
// Critical use: an admin holds the radio, LoRa listening or TV, so that nobody else can interrupt it. The bar shows it while it lasts.
(() => {
  const WHAT = {radio: "the radio", lora: "LoRa listening", tv: "TV"}, LONG = [["15", "15 minutes"], ["30", "30 minutes"], ["60", "1 hour"], ["120", "2 hours"], ["240", "4 hours"], ["480", "8 hours"], ["1440", "24 hours"], ["0", "Until I turn it off"]];
  const WHY = {radio: "Nobody else can change the station, stop the receiver, record, or start LoRa listening. Alerts that someone else relies on may stop.", lora: "Nobody else can stop or switch LoRa listening or a survey, or use the radio. Alerts from a weather station stop while LoRa has the receiver.",
    tv: "Nobody else can change the channel. They can watch what is on."};
  const state = async () => { const answer = await fetch("/login/state.json", {cache: "no-store"}); if (!answer.ok) throw new Error("The kit did not answer. Try again."); return answer.json(); };
  async function send(body) {
    const answer = await fetch("/manager/sign-in/act", {method: "POST", headers: {"Content-Type": "application/json", "X-Kit-Request": "1"}, body: JSON.stringify(body)}), found = await answer.json().catch(() => ({}));
    if (answer.status === 409) return found;
    if (!answer.ok) throw new Error(found.error || "The kit could not do that. Try again.");
    try { (window.kitBar || top.kitBar)?.me?.(); } catch {}
    return null;
  }
  async function hold(app, minutes) {
    const other = await send({do: "override", app, minutes});
    if (!other) return true;
    const left = other.left === null ? "It has no end time." : "It ends in about " + Math.max(1, Math.round(other.left / 60)) + " min.";
    if (!await window.kitAsk({title: "Take over from " + other.by + "?", about: other.by + " is using " + WHAT[other.app] + " for a critical service. " + left, yes: "Take over",
      why: "What they are doing can stop at once. Ask them first if you can. The audit log shows that you took over."})) return false;
    await send({do: "override", app, minutes, take: true});
    return true;
  }
  // Asks how long, and starts or changes an override. Answers false if the person changed their mind.
  window.kitOverride = async (app, again = false) => {
    const answer = await window.kitAsk({title: (again ? "Change how long you hold " : "Hold ") + WHAT[app] + (again ? "?" : " for a critical service?"), why: WHY[app], yes: again ? "Save" : "Start override",
      about: "People on that page see that an admin is using it. You see a reminder on every page until it ends.", pick: {label: "How long, from now", options: LONG, value: "60"}});
    return Boolean(answer) && hold(app, +answer.value);
  };
  window.kitOverrideEnd = app => send({do: "release", app});
  // Before something starts that others could interrupt. Admins who manage it also choose whether to hold it. ask: what to confirm anyway. least: the minutes it needs.
  window.kitHoldFirst = async (app, ask = null, least = 0) => {
    const me = await state().catch(() => ({})), mine = (me.overrides || []).some(o => o.mine && o.app === app);
    if (!me.in || mine || !(me.rights || []).includes(app)) return ask ? window.kitAsk(ask) : true;
    const first = least ? (LONG.find(([value]) => +value >= least) || ["0"])[0] : "no";
    const answer = await window.kitAsk({title: "Keep others from interrupting?", about: "Without a hold, anyone who may use the controls can stop this.", yes: "Start", why: WHY[app], ...(ask || {}), pick: {label: "Hold it for a critical service", options: [["no", "Do not hold it"], ...LONG], value: first}});
    return Boolean(answer) && (answer.value === "no" || hold(app, +answer.value));
  };
})();
// A button beside a notice that a channel cannot be received: it points the SDR at that channel's kind of network.
// slot: where the button goes. net: "core", "tastic", or "" for none. more: also offer it when the SDR is not listening on LoRa at all.
// Asks before the SDR moves to another network, and says who notices. now: the answer of listen.json
window.kitRetuneAsk = async (net, now) => {
  const name = n => n === "core" ? "MeshCore" : "Meshtastic", left = net === "core" ? "tastic" : "core";
  const sure = await window.kitAsk({title: "Switch the SDR to " + name(net) + "?", yes: "Switch", about: "People who have Messages, the map, or the radio page open are told.",
    why: "The SDR hears one kind of network at a time, so it stops hearing " + name(left) + " for everyone. " + (now?.up?.[left] ? "The kit’s own " + name(left) + " radio still receives its channels." : "No " + name(left) + " radio is connected, so the kit gets no new " + name(left) + " messages or locations until someone switches back.")});
  if (sure) try { sessionStorage.setItem("kit-sdr-mine", Date.now()); } catch {}
  return Boolean(sure);
};
window.kitRetune = (() => {
  let now = null, asked = 0;
  const name = net => net === "core" ? "MeshCore" : "Meshtastic";
  async function call(body) {
    const answer = await fetch("/mesh/listen", {method: "POST", headers: {"Content-Type": "application/json", "X-Kit-Mesh-Request": "1"}, body: JSON.stringify(body), signal: AbortSignal.timeout(25000)});
    const result = await answer.json().catch(() => ({}));
    if (!answer.ok) throw new Error(result.error || "The kit could not do that.");
  }
  function draw(slot, more) {
    const net = slot.dataset.net, tuned = ["listening", "starting"].includes(now?.state), start = more && window.kitListen && ["radio", "off", "waiting"].includes(now?.state);
    if (slot.dataset.busy) return;
    slot.hidden = !net || !now?.ready || !now.can || !(tuned && now.net !== net || start) && !slot.dataset.said;
    const label = slot.hidden || !(tuned && now.net !== net || start) ? "" : (tuned ? "Switch the SDR to " : "Use the SDR for ") + name(net);
    if (slot.dataset.label === label + (slot.dataset.said || "")) return;
    slot.dataset.label = label + (slot.dataset.said || ""); slot.replaceChildren();
    if (label) {
      const go = document.createElement("button"); go.type = "button"; go.textContent = label; slot.append(go);
      go.onclick = async () => {
        if (tuned && !await window.kitRetuneAsk(net, now)) return;
        slot.dataset.busy = "1"; go.disabled = true; go.textContent = "Switching…"; slot.dataset.said = "";
        try { await call({do: "net", net}); if (!tuned) await window.kitListen(); } catch (error) { slot.dataset.said = error.message; setTimeout(() => { slot.dataset.said = ""; draw(slot, more); }, 8000); }
        slot.dataset.busy = ""; slot.dataset.label = "-"; asked = 0; window.kitRetune(slot, slot.dataset.net, more);
      };
    }
    if (slot.dataset.said) { const said = document.createElement("span"); said.setAttribute("role", "status"); said.textContent = slot.dataset.said; slot.append(said); }
  }
  return async (slot, net, more) => {
    slot.dataset.net = net || ""; draw(slot, more);
    if (!net || Date.now() - asked < 4000) return;
    asked = Date.now();
    try { const answer = await fetch("/mesh/listen.json", {cache: "no-store", signal: AbortSignal.timeout(8000)}); now = answer.ok ? await answer.json() : null; } catch { return; }
    draw(slot, more);
  };
})();
