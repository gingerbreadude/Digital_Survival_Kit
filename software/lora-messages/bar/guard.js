// One confirmation window for anything that affects the kit's security or gives away who or where it is. It always says why it asks.
// Messages calls kitAsk itself. The pages below belong to other services, so their buttons are caught here before they act.
(() => {
  if (window.kitAsk) return;
  const sheet = document.createElement("link");
  sheet.rel = "stylesheet"; sheet.href = "/bar/guard.css"; document.head.append(sheet);
  const el = (tag, text, name) => { const node = document.createElement(tag); if (text) node.textContent = text; if (name) node.className = name; return node; };
  let open = null;

  // ask({title, about, why, yes, once}) answers true only when the person selects the yes button. "once" asks once per visit.
  window.kitAsk = ({title, about = "", why, yes = "Continue", once = ""}) => {
    try { if (once && sessionStorage.getItem("kit-asked-" + once)) return Promise.resolve(true); } catch {}
    if (open) return Promise.resolve(false);
    const done = answer => { if (answer && once) try { sessionStorage.setItem("kit-asked-" + once, "1"); } catch {} return answer; };
    if (!window.HTMLDialogElement?.prototype.showModal) return Promise.resolve(done(confirm([title, about, "Why this asks: " + why].filter(Boolean).join("\n\n"))));
    return new Promise(resolve => {
      const box = el("dialog", "", "kit-ask"), heading = el("h2", title), reason = el("div", "", "kit-ask-why"), row = el("div", "", "kit-ask-row"), no = el("button", "Cancel"), go = el("button", yes, "primary");
      heading.id = "kit-ask-title"; reason.id = "kit-ask-why"; no.type = go.type = "button"; no.autofocus = true;
      box.setAttribute("aria-labelledby", heading.id); box.setAttribute("aria-describedby", reason.id);
      reason.append(el("strong", "Why this asks"), el("p", why));
      box.append(heading, ...about.split("\n").filter(Boolean).map(line => el("p", line)), reason, row);
      row.append(no, go);
      no.onclick = () => box.close(); go.onclick = () => box.close("yes");
      box.onclose = () => { open = null; box.remove(); resolve(done(box.returnValue === "yes")); };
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
