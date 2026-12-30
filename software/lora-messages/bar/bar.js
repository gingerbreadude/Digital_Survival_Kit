// Menu, messages and radio on every page of the kit. While you listen, links open inside this page so the sound never stops.
(() => {
  if (window.kitBar) return;
  const LIBRARY = "/library/", RADIO = "/radio/", MESH = "/mesh/";
  const read = (box, key, other) => { try { return JSON.parse(box.getItem(key)) ?? other; } catch { return other; } };
  const save = (box, key, value) => { try { box.setItem(key, JSON.stringify(value)); } catch {} };

  // The radio and library have their own ports. These addresses show them with this bar.
  function kitUrl(href) {
    let url;
    try { url = new URL(href, location.href); } catch { return null; }
    if (!/^https?:$/.test(url.protocol)) return null;
    if (url.origin === location.origin) return url;
    if (url.hostname !== location.hostname && !/^survival-kit(\.local|\.home\.arpa)?$/.test(url.hostname)) return null;
    if (url.port === "8092" && url.pathname === "/") return new URL(RADIO + url.hash, location.origin);
    if (url.port === "8080") return new URL(LIBRARY + (url.pathname === "/" && !url.search && !url.hash ? "" : "#" + url.pathname + url.search + url.hash), location.origin);
    return null;
  }
  // The message board lives inside Messages. Its own page stays as a spare for when Messages is down.
  if (/^\/(manager\/)?board\/$/.test(location.pathname)) fetch("/mesh/status.json", {cache: "no-store"}).then(r => { if (r.ok) location.replace(location.pathname.replace("board/", "mesh/#board")); }).catch(() => {});
  const linkOf = event => event.target.closest?.("a[href]");
  addEventListener("click", event => {
    const link = linkOf(event), url = link && kitUrl(link.href);
    if (url && url.origin !== new URL(link.href).origin) link.href = url.href;
  }, true);

  // ---- Inside the page that keeps the sound going ----
  let host = null;
  try { if (window !== top) host = top.kitBar || null; } catch {}
  if (window !== top) {
    if (!host) return;
    addEventListener("click", event => {                                   // Outside sites refuse to open inside another page
      const link = linkOf(event);
      if (link && !link.target && /^https?:$/.test(link.protocol) && link.origin !== location.origin) link.target = "_top";
    }, true);
    addEventListener("hashchange", () => host.sync());
    if (location.pathname === RADIO) addEventListener("load", () => host.adopt(window));
    addEventListener("pagehide", () => host.release(window));
    return;
  }

  // ---- The bar itself ----
  const el = (tag, className, text) => { const n = document.createElement(tag); if (className) n.className = className; if (text !== undefined) n.textContent = text; return n; };
  const button = (text, className, work) => { const b = el("button", className, text); b.type = "button"; b.onclick = work; return b; };
  const style = el("link"); style.rel = "stylesheet"; style.href = "/bar/bar.css"; document.head.append(style);
  const root = el("aside", "kit-bar"); root.setAttribute("aria-label", "Menu, messages and radio");
  const toasts = el("div", "kit-bar-toasts"); toasts.setAttribute("role", "status");
  const icon = path => { const s = document.createElementNS("http://www.w3.org/2000/svg", "svg"), p = document.createElementNS(s.namespaceURI, "path"); s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("aria-hidden", "true"); p.setAttribute("d", path); s.append(p); return s; };
  function chip(path, name, work) {
    const b = button("", "kit-bar-chip", work), label = el("span", "kit-bar-label"), badge = el("span", "kit-bar-badge");
    b.append(icon(path), label, badge); b.setAttribute("aria-label", name); b.setAttribute("aria-expanded", "false"); badge.hidden = true;
    return {b, label, badge, name};
  }
  const radioChip = chip("M4 10v4M8 7v10M12 4v16M16 7v10M20 10v4", "Radio", () => open("radio"));
  const mailChip = chip("M21 4H3v13h5l4 4 4-4h5V4ZM7 9h10M7 13h6", "Messages", () => open("mail"));
  const menuChip = chip("M4 6h16M4 12h16M4 18h16", "Menu", () => open("menu")), menuBox = el("div", "kit-bar-panel");      // Not a nav element: pages style theirs
  menuChip.label.textContent = "Menu"; menuBox.setAttribute("role", "navigation"); menuBox.setAttribute("aria-label", "Menu"); menuBox.hidden = true;
  const chips = {radio: radioChip, mail: mailChip, menu: menuChip};
  const row = el("div", "kit-bar-row"), radioBox = el("section", "kit-bar-panel"), mailBox = el("section", "kit-bar-panel");
  row.append(menuChip.b, radioChip.b, mailChip.b); root.append(toasts, menuBox, radioBox, mailBox, row);
  radioBox.hidden = mailBox.hidden = true;
  radioBox.setAttribute("aria-label", "Radio"); mailBox.setAttribute("aria-label", "Messages");

  // ---- Changing pages while listening ----
  const home = {title: document.title};
  let frame = null, shown = null;                                          // "menu", "radio", "mail" or null
  const place = () => { try { return frame ? frame.contentWindow.location : location; } catch { return location; } };
  function go(url) {
    if (frame) { frame.contentWindow.location.href = url; return; }
    document.querySelectorAll("video, audio").forEach(media => { if (media !== pageAudio()) media.pause(); });
    home.title = document.title;
    history.pushState({kitBar: 1}, "", url);
    frame = el("iframe", "kit-bar-frame"); frame.title = "Page"; frame.allow = "fullscreen; geolocation; clipboard-write; autoplay";
    frame.onload = sync; frame.src = url;
    root.before(frame); document.documentElement.classList.add("kit-bar-shell");
    layout();
  }
  function close() {
    if (!frame) return;
    const old = frame; frame = null;
    release(old.contentWindow); old.remove();
    document.documentElement.classList.remove("kit-bar-shell"); document.title = home.title;
    if (radioPage()) adopt(window);
    layout();
  }
  function sync() {
    if (!frame) return;
    let url, title;
    try { url = frame.contentWindow.location; title = frame.contentDocument.title; if (url.protocol === "about:") return; url.href; } catch { return; }
    if (radioPage() && url.pathname === RADIO) {                           // The first page is the radio page already
      history.replaceState(null, "", url.href); close(); return;
    }
    history.replaceState({kitBar: 1}, "", url.href); document.title = title;
    layout();
  }
  addEventListener("popstate", event => { if (event.state?.kitBar) { if (!frame) location.reload(); } else close(); });
  addEventListener("click", event => {
    const link = linkOf(event);
    if (!wanted || event.defaultPrevented || event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || !link || link.download || link.hasAttribute("download") || link.target && link.target !== "_self") return;
    const url = kitUrl(link.href);
    if (!url || url.origin !== location.origin || /\.(apk|zip|gz|wav|mp3|pdf|gpx|md)$/i.test(url.pathname)) return;
    if (!frame && url.pathname === location.pathname && url.search === location.search && !root.contains(link)) return;      // A jump within this page
    event.preventDefault();
    go(url.href);
  });

  // ---- Radio ----
  const own = new Audio(); own.preload = "none";
  let wanted = read(sessionStorage, "kit-listening", false), page = null, blocked = false, state = null, stations = null, token = "", signature = "", problem = "", busy = false;
  const startPath = location.pathname, radioPage = () => startPath === RADIO;      // The address changes later; the first page does not
  const pageAudio = () => { try { return page?.document.getElementById("audio") || null; } catch { return null; } };
  const want = on => { wanted = on; save(sessionStorage, "kit-listening", on); if (!on) blocked = false; };
  async function call(path, body) {
    const response = await fetch(RADIO + path, {cache: "no-store", signal: AbortSignal.timeout(15000), ...(body ? {method: "POST", headers: {"Content-Type": "application/json", "X-Control-Token": token}, body: JSON.stringify(body)} : {})});
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw Object.assign(new Error(result.error || "The radio did not answer."), {status: response.status});
    return result;
  }
  async function post(path, body) {                                        // The radio accepts changes only with a token from its own page
    const fresh = async () => { token = new DOMParser().parseFromString(await (await fetch(RADIO, {cache: "no-store"})).text(), "text/html").querySelector('meta[name="control-token"]')?.content || ""; };
    if (!token) await fresh();
    try { return await call(path, body); } catch (error) { if (error.status !== 403) throw error; await fresh(); return call(path, body); }
  }
  async function play() {
    want(true); signature = JSON.stringify(state.settings);
    if (pageAudio()) { page.openAudio(state.settings); return; }
    own.src = RADIO + "audio.mp3?t=" + Date.now();
    try { await own.play(); blocked = false; } catch (error) { if (error.name === "NotAllowedError") blocked = true; }
    drawRadio();
  }
  own.addEventListener("playing", () => drawRadio());
  const silence = () => { own.pause(); own.removeAttribute("src"); own.load(); };
  function stop() { want(false); if (pageAudio()) page.stopAudio(); silence(); drawRadio(); }
  function adopt(win) {                                                    // The Radio page has its own player: use that one
    const audio = win.document.getElementById("audio");
    if (!audio || radioPage() && win !== window) return;                   // Only one player at a time
    page = win;
    if (!audio.kitBar) {
      audio.kitBar = true;
      audio.addEventListener("play", () => { if (page === win) { want(true); drawRadio(); } });
      audio.addEventListener("playing", () => { if (page === win) silence(); });      // No gap: the old sound ends when the new one starts
      audio.addEventListener("pause", () => { if (page === win && !audio.ended) { want(false); drawRadio(); } });
    }
    if (wanted && audio.paused) { poll().then(() => { if (wanted && state?.status === "listening" && page === win && audio.paused) win.openAudio(state.settings); }); }
  }
  function release(win) {
    if (page !== win) return;
    page = null;
    if (wanted && state?.status === "listening") play();
  }
  async function poll() {
    try { state = await call("api/status"); problem = ""; } catch { state = null; problem = "The radio is not available."; }
    if (wanted && state?.status === "listening" && !pageAudio() && !blocked && (own.paused || own.ended || own.error || signature !== JSON.stringify(state.settings))) play();
    drawRadio();
  }
  async function tune(station) {
    if (busy) return;
    busy = true; drawRadio();
    try {
      state = await call("api/status");
      const body = {...station.settings};
      if (state.status === "listening" || state.status === "starting") {
        if (!equal(state.settings, station.settings) && !confirm("This changes the station for everyone listening to the kit. Continue?")) return;
        Object.assign(body, {confirm_interrupt: true, expected_settings: state.settings});
      }
      if (state.lora && !confirm("The kit is using this receiver to listen for LoRa messages. Playing a station interrupts that. Continue?")) return;
      state = await post("api/tune", body); problem = "";
      if (!wanted || blocked || own.paused && !pageAudio() || signature !== JSON.stringify(state.settings)) play();      // Not awaited: a slow start must not lock the list
    } catch (error) { problem = error.message; } finally { busy = false; drawRadio(); }
  }
  const mhz = settings => (settings.frequency / 1e6).toFixed(3).replace(/0+$/, "").replace(/\.$/, "") + " MHz";
  const equal = (a, b) => Object.keys({...a, ...b}).every(k => a[k] === b[k]);
  const same = (a, b) => a.frequency === b.frequency && a.mode === b.mode;
  const station = () => state?.settings ? (stations || []).find(s => same(s.settings, state.settings))?.name || mhz(state.settings) : "";
  const nowTitle = el("strong"), nowText = el("p"), listen = button("Listen", "primary", () => wanted && !blocked ? stop() : state?.status === "listening" ? play() : null), list = el("div", "kit-bar-stations");
  nowText.setAttribute("role", "status");
  radioBox.append(head("Radio", RADIO, "Open radio"), nowTitle, nowText, listen, el("h3", "", "Saved stations"), list);
  let radioDrawn = "";
  function drawRadio() {
    const on = state?.status === "listening", hearing = wanted && on && !blocked;
    radioChip.b.classList.toggle("on", hearing); radioChip.b.classList.toggle("ask", blocked);
    radioChip.label.textContent = blocked ? "Tap to keep listening" : hearing ? station() : "";
    radioChip.b.setAttribute("aria-label", "Radio" + (radioChip.label.textContent ? ": " + radioChip.label.textContent : ""));
    if (hearing && navigator.mediaSession) try { navigator.mediaSession.metadata = new MediaMetadata({title: station(), artist: "Survival Kit radio"}); } catch {}
    const starting = !pageAudio() && own.readyState < 3;
    const drawn = JSON.stringify([state?.status, state?.settings, state?.access?.can_control, state?.lora, stations, problem, busy, wanted, blocked, starting]);
    if (drawn === radioDrawn) return;
    radioDrawn = drawn;
    nowTitle.textContent = on ? station() : "No station is on";
    nowText.textContent = problem || (busy ? "Tuning…" : on ? (hearing && starting ? "Starting the sound…" : hearing ? "Playing on this device. It keeps playing when you change pages." : "On now. Everyone hears the same station.") : state?.lora ? "The receiver is listening for LoRa messages. Choosing a station interrupts that." : "Choose a saved station to start the radio.");
    nowText.classList.toggle("warn", Boolean(problem));
    listen.hidden = !on; listen.textContent = blocked ? "Keep listening" : wanted ? "Stop listening" : "Listen"; listen.className = wanted && !blocked ? "" : "primary";
    const locked = state && state.access && !state.access.can_control;
    list.replaceChildren(...(locked ? [el("p", "", "The kit operator has locked the station. You can still listen.")] : stations?.length ? stations.map(s => {
      const b = button("", on && same(s.settings, state.settings) ? "now" : "", () => tune(s)); b.disabled = busy;
      b.append(el("span", "", s.name), el("small", "", mhz(s.settings)));
      return b;
    }) : [el("p", "", "No saved stations. Add some on the Radio page.")]));
  }

  // ---- Messages ----
  const pick = el("select"), log = el("div", "kit-bar-log"), form = el("form"), author = el("input"), text = el("input"), send = el("button", "primary", "Send"), mailNote = el("p"), code = el("form"), codeText = el("input"), codeSend = el("button", "", "Open");
  pick.setAttribute("aria-label", "Conversation"); log.tabIndex = 0; log.setAttribute("role", "log"); log.setAttribute("aria-label", "Messages");
  author.placeholder = "Your name"; author.maxLength = 20; author.autocomplete = "nickname"; author.setAttribute("aria-label", "Your name"); author.required = true;
  text.placeholder = "Message"; text.maxLength = 220; text.autocomplete = "off"; text.setAttribute("aria-label", "Message"); text.required = true;
  codeText.placeholder = "Access code"; codeText.maxLength = 12; codeText.autocomplete = "off"; codeText.setAttribute("aria-label", "Access code"); codeText.required = true;
  send.type = codeSend.type = "submit"; mailNote.setAttribute("role", "status");
  const line = el("div", "kit-bar-send"); line.append(text, send); form.append(author, line); code.append(codeText, codeSend); code.className = "kit-bar-send";
  const toBoard = el("a", "", "Open the message board"); toBoard.href = MESH + "#board"; toBoard.hidden = true;
  toBoard.addEventListener("click", () => open(null));
  mailBox.append(head("Messages", MESH, "Open messages"), pick, log, mailNote, toBoard, form, code);
  let inbox = null, conv = read(sessionStorage, "kit-bar-conv", ""), logDrawn = "", first = true, warned = "";
  const seen = new Set(), key = c => c.startsWith("dm:") ? "dm" : c;
  author.value = (() => { try { return localStorage.getItem("kit-mesh-name") || ""; } catch { return ""; } })();
  text.value = read(sessionStorage, "kit-bar-draft", ""); text.oninput = () => save(sessionStorage, "kit-bar-draft", text.value);
  const choices = () => ({active: false, sound: true, on: {}, ...read(localStorage, "kit-alerts", {})});      // Shared with the Messages page
  const wants = c => choices().on[key(c)] ?? !c.startsWith("pub:");
  async function mailCall(path, body) {
    const response = await fetch(MESH + path, {cache: "no-store", signal: AbortSignal.timeout(20000), ...(body ? {method: "POST", headers: {"Content-Type": "application/json", "X-Kit-Mesh-Request": "1"}, body: JSON.stringify(body)} : {})});
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || "The kit could not do that.");
    return result;
  }
  function parts(m) {                                                      // Website messages start with their author: "Sam: hello"
    const cut = m.web ? m.body.indexOf(": ") : -1;
    return cut > 0 ? [m.body.slice(0, cut), m.body.slice(cut + 2)] : [m.outgoing ? "Kit" : m.name, m.body];
  }
  const BOARD = "board";                                                   // Posts from the message board. Negative numbers never count as new messages
  let board = null;
  async function fetchBoard() {
    try {
      const response = await fetch("/board/", {cache: "no-store", signal: AbortSignal.timeout(8000)});
      if (!response.ok) throw new Error();
      const page = new DOMParser().parseFromString(await response.text(), "text/html"), say = (p, what) => p.querySelector(what)?.textContent.trim() || "";
      board = [...page.querySelectorAll(".board-post")].map((p, i) => ({id: -1 - i, conv: BOARD, outgoing: false, web: false, status: "", at: Date.parse(say(p, "time").replace(" UTC", "Z").replace(" ", "T")) / 1000 || 0,
        name: (p.querySelectorAll(".board-tag").length > 1 ? "📌 " : "") + say(p, "strong"), body: p.querySelector(":scope > p")?.textContent || ""})).reverse();
    } catch { board = null; }
  }
  const labelOf = c => { const found = inbox.list.find(x => x.conv === c); return found ? found.name : c.slice(4); };
  async function fetchMail() {
    let next;
    try { next = await mailCall("inbox.json"); } catch { if (shown === "mail") note("Messages are not available right now."); return; }
    if (warned === "Messages are not available right now.") note("");
    inbox = next;
    if (shown === "mail" && conv === BOARD) await fetchBoard();
    inbox.list.push({conv: BOARD, name: "Message board", public: true, live: true}); inbox.messages.push(...board || []);
    const reading = read(localStorage, "kit-bar-read", null) || {all: Math.max(0, ...inbox.messages.map(m => m.id))};
    if (!inbox.list.some(c => c.conv === conv)) conv = (inbox.list.find(c => !c.public) || inbox.list[0])?.conv || "";
    const onPage = place().pathname.endsWith(MESH), last = c => Math.max(0, ...inbox.messages.filter(m => m.conv === c).map(m => m.id));
    if (onPage) inbox.list.forEach(c => { reading[c.conv] = Math.max(reading[c.conv] || 0, last(c.conv)); });
    else if (shown === "mail" && !document.hidden && conv) reading[conv] = Math.max(reading[conv] || 0, last(conv));
    save(localStorage, "kit-bar-read", reading);
    const fresh = inbox.messages.filter(m => (!m.outgoing || m.web) && !read(sessionStorage, "kit-bar-sent", []).includes(m.id) && m.id > Math.max(reading.all || 0, reading[m.conv] || 0));
    const count = fresh.filter(m => wants(m.conv)).length;
    inbox.unread = Object.fromEntries(inbox.list.map(c => [c.conv, fresh.filter(m => m.conv === c.conv).length]));
    mailChip.badge.hidden = !count; mailChip.badge.textContent = count > 99 ? "99+" : count; mailChip.b.setAttribute("aria-label", "Messages" + (count ? ": " + count + " new" : ""));
    for (const m of inbox.messages) {
      if (seen.has(m.id)) continue;
      seen.add(m.id);
      if (first || onPage || sending || !fresh.includes(m) || inbox.now - m.at > 180 || !choices().active || !wants(m.conv) || shown === "mail" && conv === m.conv && !document.hidden) continue;
      alertFor(m);
    }
    first = false;
    drawMail();
  }
  let audio = null, sending = false;
  function alertFor(m) {
    const [who, body] = parts(m), title = who + " · " + labelOf(m.conv);
    if (choices().sound) try {
      audio ??= new AudioContext(); audio.resume();
      [[880, 0], [1175, .16]].forEach(([pitch, at]) => {
        const tone = audio.createOscillator(), level = audio.createGain(), start = audio.currentTime + at;
        tone.frequency.value = pitch; level.gain.setValueAtTime(.0001, start); level.gain.exponentialRampToValueAtTime(.25, start + .02); level.gain.exponentialRampToValueAtTime(.0001, start + .35);
        tone.connect(level).connect(audio.destination); tone.start(start); tone.stop(start + .4);
      });
    } catch {}
    const card = button("", "kit-bar-toast", () => { card.remove(); conv = m.conv; save(sessionStorage, "kit-bar-conv", conv); if (shown !== "mail") open("mail"); else fetchMail(); });
    card.append(el("strong", "", title), el("span", "", body)); toasts.append(card);
    while (toasts.children.length > 3) toasts.firstChild.remove();
    setTimeout(() => card.remove(), 12000);
    if (document.hidden && window.isSecureContext && window.Notification?.permission === "granted")
      navigator.serviceWorker.getRegistration(MESH).then(w => w?.showNotification(title, {body, tag: "kit-" + m.id, icon: "/mesh/static/alert.png", silent: true})).catch(() => {});
  }
  const note = message => { warned = message; mailNote.textContent = message; mailNote.hidden = !message; };
  function drawMail() {
    if (shown !== "mail" || !inbox) return;
    const options = JSON.stringify(inbox.list.map(c => [c, inbox.unread[c.conv]]));
    if (pick.dataset.drawn !== options) {
      pick.dataset.drawn = options;
      pick.replaceChildren(...inbox.list.map(c => new Option((c.public ? "" : c.conv.startsWith("dm:") ? "✉ " : "🔒 ") + c.name + (inbox.unread[c.conv] ? " (" + inbox.unread[c.conv] + " new)" : ""), c.conv)));
    }
    pick.value = conv;
    const mine = inbox.messages.filter(m => m.conv === conv), chosen = inbox.list.find(c => c.conv === conv), drawn = JSON.stringify([conv, mine.map(m => [m.id, m.status])]);
    if (drawn !== logDrawn) {
      logDrawn = drawn;
      const down = log.scrollHeight - log.scrollTop - log.clientHeight < 60 || log.dataset.conv !== conv; log.dataset.conv = conv;
      log.replaceChildren(...(mine.length ? mine.map(m => {
        const [who, body] = parts(m), item = el("div", "kit-bar-message" + (m.outgoing ? " out" : "")), day = new Date(m.at * 1000);
        item.append(el("small", "", who + " · " + day.toLocaleString([], {...(day.toDateString() === new Date().toDateString() ? {} : {month: "short", day: "numeric"}), hour: "numeric", minute: "2-digit"}) + (m.status === "failed" ? " · Not sent" : m.status === "sdr" ? " · Heard by the SDR" : "")), el("div", "", body));
        return item;
      }) : [el("p", "", "No messages here yet.")]));
      if (down) log.scrollTop = log.scrollHeight;
    }
    form.hidden = !(inbox.unlocked && inbox.sending && chosen) || conv === BOARD; toBoard.hidden = conv !== BOARD;
    send.disabled = sending || !chosen?.live;
    code.hidden = inbox.unlocked || conv === BOARD;
    if (!warned || warned === "Enter an access code to reply." || warned.startsWith("The radio for")) note(conv === BOARD ? "" : !inbox.unlocked ? "Enter an access code to reply." : chosen && !chosen.live ? "The radio for this channel is not connected." : "");
  }
  pick.onchange = () => { conv = pick.value; save(sessionStorage, "kit-bar-conv", conv); note(""); fetchMail(); };
  form.onsubmit = async event => {
    event.preventDefault();
    if (sending) return;
    const to = conv;
    if (to.startsWith("pub:") && !(window.kitAsk && await kitAsk({title: "Send on a public channel?", yes: "Send", once: "public", why: "Anyone with a radio in range can read this and save it, together with the name you typed and the kit’s radio name. You cannot take it back. For private messages, choose a channel with a lock. You are asked once per visit."}))) return;
    if (sending) return;
    sending = true; send.disabled = true; note("");
    try {
      const {id} = await mailCall("send", {conv: to, author: author.value, text: text.value});
      save(sessionStorage, "kit-bar-sent", [...read(sessionStorage, "kit-bar-sent", []).slice(-40), id]);
      text.value = ""; save(sessionStorage, "kit-bar-draft", "");
      try { localStorage.setItem("kit-mesh-name", author.value); } catch {}
      await fetchMail();
    } catch (error) { note(error.name === "TimeoutError" ? "The kit did not answer. Check the messages before sending again." : error.message); }
    sending = false; drawMail();
  };
  code.onsubmit = async event => {
    event.preventDefault();
    try { await mailCall("unlock", {code: codeText.value}); codeText.value = ""; note(""); conv = ""; await fetchMail(); } catch (error) { note(error.message); }
  };

  // ---- Menu ----
  const PAGES = [
    ["Find your way", [["Maps & GPS", "/maps/"], ["Topo sheets", "/topo/"], ["Clock & timers", "/clock/"]]],
    ["Talk & listen", [["Messages", MESH], ["Radio", RADIO]]],
    ["Learn", [["Reference library", LIBRARY], ["Video library", "/videos/"], ["Kit guide", "/wiki/"]]],
    ["About this kit", [["Join & share this kit", "/start/"], ["Secure connection", "/trust/"], ["Kit health", "/health/"], ["Equipment & wiring", "/reference/"], ["Administration", "/manager/"]]],
  ];
  const ADMIN = ["Administration", [["All settings", "/manager/"], ["Messages & radios", "/manager/mesh/"], ["Message board", "/manager/mesh/#board"], ["Quick connect", "/manager/connect/"], ["Admin guide", "/manager/wiki/"], ["Networks", "/manager/network/"], ["HTTPS", "/manager/https/"], ["Downloads", "/manager/downloads/"], ["Maps", "/manager/maps/"], ["Videos", "/manager/videos/"], ["Add to the library", "/manager/archives/"], ["Choose the library archive", "/manager/library/"]]];
  function drawMenu() {
    const path = place().pathname, managing = path.startsWith("/manager/"), groups = managing ? [ADMIN, ...PAGES] : PAGES, home = el("a", "", "Kit Home");
    home.href = "/"; home.className = "kit-bar-home";
    const top = el("div", "kit-bar-head"), shut = button("×", "kit-bar-close", () => { open(null); menuChip.b.focus(); }); shut.setAttribute("aria-label", "Close");
    top.append(el("h2", "", "Menu"), home, shut);
    menuBox.replaceChildren(top, ...groups.map(([title, pages]) => {
      const box = el("section"), links = el("div", "kit-bar-links");
      links.append(...pages.filter(([, href]) => !(managing && title !== "Administration" && href === "/manager/")).map(([name, href]) => {
        const link = el("a", "", name); link.href = href;
        if (path === href) link.setAttribute("aria-current", "page");
        return link;
      }));
      box.append(el("h3", "", title), links);
      return box;
    }));
    menuBox.scrollTop = 0;
  }
  menuBox.addEventListener("click", event => { if (linkOf(event)) open(null); });

  // ---- Opening and closing ----
  function head(title, href, more) {
    const box = el("div", "kit-bar-head"), link = el("a", "", more); link.href = href;
    link.addEventListener("click", () => open(null));
    const shut = button("×", "kit-bar-close", () => { const was = shown; open(null); chips[was]?.b.focus(); }); shut.setAttribute("aria-label", "Close");
    box.append(el("h2", "", title), link, shut);
    return box;
  }
  async function open(name) {
    if (name === "radio" && blocked) { await poll(); if (state?.status === "listening") { play(); return; } }
    shown = shown === name ? null : name;
    save(sessionStorage, "kit-bar-open", shown === "menu" ? null : shown);
    menuBox.hidden = shown !== "menu"; radioBox.hidden = shown !== "radio"; mailBox.hidden = shown !== "mail";
    menuChip.b.setAttribute("aria-expanded", shown === "menu");
    if (shown === "menu") drawMenu();
    radioChip.b.setAttribute("aria-expanded", shown === "radio"); mailChip.b.setAttribute("aria-expanded", shown === "mail");
    if (shown === "radio") { poll(); call("api/channels").then(found => { stations = found; drawRadio(); }).catch(() => {}); }
    if (shown === "mail") { drawMail(); fetchMail(); }
  }
  addEventListener("keydown", event => { if (event.key === "Escape" && shown && root.contains(event.target)) { const was = shown; open(null); chips[was]?.b.focus(); } });
  function layout() {                                                      // A page does not need a second copy of itself
    const path = place().pathname, mail = path.endsWith(MESH), radio = path === RADIO;
    mailChip.b.hidden = mail; radioChip.b.hidden = radio; menuChip.b.hidden = path === "/";      // The homepage is the menu
    if (path === "/" && shown === "menu") open(null);
    if (mail && shown === "mail" || radio && shown === "radio") open(null);
  }
  addEventListener("pointerdown", () => { if (blocked && wanted && state?.status === "listening") play(); }, true);      // Browsers may need one tap before sound

  let mailAt = 0, radioAt = 0;
  function tick() {
    const now = Date.now();
    if (now - mailAt >= (document.hidden ? 30000 : shown === "mail" ? 4000 : 10000)) { mailAt = now; fetchMail(); }
    if ((wanted || shown === "radio") && now - radioAt >= 5000) { radioAt = now; poll(); }
  }
  window.kitBar = {adopt, release, sync};
  const start = () => {
    document.body.append(root); layout();
    const before = read(sessionStorage, "kit-bar-open", null);
    if (before && !chips[before]?.b.hidden) open(before);
    if (wanted && !stations) call("api/channels").then(found => { stations = found; drawRadio(); }).catch(() => {});
    if (radioPage()) { const ready = () => adopt(window); document.readyState === "complete" ? ready() : addEventListener("load", ready); }
    drawRadio(); tick(); setInterval(tick, 1000);
  };
  document.body ? start() : addEventListener("DOMContentLoaded", start);
})();
