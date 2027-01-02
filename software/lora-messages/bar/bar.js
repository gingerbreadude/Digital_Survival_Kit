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
  const jobsChip = chip("M12 3v11m0 0 4-4m-4 4-4-4M4 20h16", "Progress", () => open("jobs")), jobsBox = el("section", "kit-bar-panel"), jobsList = el("div", "kit-bar-jobs");
  jobsChip.b.hidden = jobsBox.hidden = true; jobsBox.setAttribute("aria-label", "Progress");
  const meChip = chip("M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8M4 21c0-4 3.6-6 8-6s8 2 8 6", "Account", () => me.in ? open("me") : location.href = "/login/?next=" + encodeURIComponent(place().pathname)), meBox = el("section", "kit-bar-panel");
  meChip.b.classList.add("kit-bar-me"); meChip.b.hidden = meBox.hidden = true; meBox.setAttribute("aria-label", "Account");
  const chips = {radio: radioChip, mail: mailChip, menu: menuChip, jobs: jobsChip, me: meChip};
  const row = el("div", "kit-bar-row"), radioBox = el("section", "kit-bar-panel"), mailBox = el("section", "kit-bar-panel");
  row.append(meChip.b, jobsChip.b, menuChip.b, radioChip.b, mailChip.b); const holdBox = el("section", "kit-bar-hold"); holdBox.hidden = true; holdBox.setAttribute("aria-label", "Critical use");
  root.append(toasts, holdBox, menuBox, radioBox, mailBox, jobsBox, meBox, row);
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

  // ---- The kit's own screen stays on while there is something to see or hear ----
  function stayOn() {
    const LIVE = /^\/(maps|radio|clock|health)\//;
    const what = () => {
      const pages = [document]; try { if (frame) pages.push(frame.contentDocument); } catch {}
      const plays = kind => pages.some(p => [...p?.querySelectorAll(kind) ?? []].some(m => !m.paused && !m.ended));
      return plays("video") ? "video" : !own.paused || plays("audio") ? "radio" : !document.hidden && LIVE.test(place().pathname) ? "live" : "";
    };
    const timer = setInterval(async () => {
      const now = what(); if (!now) return;
      try { if ((await fetch("/mesh/awake", {method: "POST", headers: {"Content-Type": "application/json", "X-Kit-Mesh-Request": "1"}, body: JSON.stringify({what: now})})).status === 403) clearInterval(timer); } catch {}      // Another device
    }, 20000);
  }

  // ---- Radio ----
  const own = new Audio(); own.preload = "none";
  let wanted = read(sessionStorage, "kit-listening", false), page = null, blocked = false, state = null, stations = null, token = "", problem = "", busy = false;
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
    want(true);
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
    if (wanted && audio.paused) { poll().then(() => { if (wanted && live(state) && page === win && audio.paused) win.openAudio(state.settings); }); }
  }
  function release(win) {
    if (page !== win) return;
    page = null;
    if (wanted && live(state)) play();
  }
  // ---- Antenna tip: the SDR moved to a very different frequency, so its antenna needs another length ----
  let tip = null;
  const loraHz = () => fetch(MESH + "listen.json", {cache: "no-store"}).then(r => r.ok ? r.json() : {}).then(s => s.near ? s.near * 1e6 : null).catch(() => null);
  async function tuned(now) {                                              // What the antenna was last used for
    try { now ??= await call("api/status"); } catch { return null; }
    return now.lora === "listening" ? loraHz() : now.settings?.frequency || null;
  }
  function advice(hz) {
    const mhz = hz / 1e6, cm = 7125 / mhz, long = `${cm < 10 ? cm.toFixed(1) : Math.round(cm)} cm (${(cm / 2.54).toFixed(cm < 10 ? 1 : 0)} in)`;      // A quarter wave, a little shorter in metal
    if (mhz < 30) return "Use a long wire, several meters or more, as high and as far from electronics as you can. A short whip hears little down here.";
    if (cm > 100) return "Use the longest telescopic antenna you have, pulled out all the way: about " + long + " is ideal.";
    if (mhz >= 850 && mhz <= 930) return `Use a LoRa antenna made for this band, or set a whip, or each arm of a dipole, to about ${long}. Stand it upright.`;
    return `Set a telescopic whip, or each arm of a dipole, to about ${long}.` + (mhz >= 87 && mhz <= 108.5 ? " For FM stations, try it both upright and flat." : " Stand it upright.");
  }
  function antenna(hz, before) {
    const from = before || read(localStorage, "kit-antenna", null);
    if (!hz) return;
    save(localStorage, "kit-antenna", hz);
    if (!from || Math.max(hz / from, from / hz) < 1.3) return;              // Near enough for the same antenna
    tip?.remove();
    tip = el("section", "kit-bar-tip"); tip.setAttribute("role", "status");
    tip.append(el("strong", "", "Adjust the SDR's antenna"), el("p", "", `The SDR moved from ${mhz({frequency: from})} to ${hz >= 850e6 && hz <= 930e6 ? "LoRa, near " : ""}${mhz({frequency: hz})}. ${advice(hz)}`),
      el("p", "kit-bar-small", "This is for the SDR dongle only. Never take the antenna off a LoRa radio that is on: sending without one can damage it."), button("Dismiss", "", () => { tip.remove(); tip = null; }));
    toasts.before(tip);
  }
  async function watchRadio() {                                            // The radio page has its own buttons, so look at what it did
    if (place().pathname !== RADIO || !state || state.status !== "listening" && state.lora !== "listening") return;
    antenna(await tuned(state));
  }
  const live = s => s?.status === "listening" || s?.status === "seeking" || s?.status === "starting";      // Seeking: scanning the saved stations
  const others = s => (s.listeners || 0) - (wanted && !own.paused || pageAudio() && !pageAudio().paused ? 1 : 0);
  async function poll() {
    try { state = await call("api/status"); problem = ""; } catch { state = null; problem = "The radio is not available."; }
    watchRadio();
    if (wanted && live(state) && !pageAudio() && !blocked && (own.paused || own.ended || own.error)) play();      // A new station comes through the same stream
    drawRadio();
  }
  async function tune(station) {
    if (busy) return;
    busy = true; drawRadio();
    try {
      state = await call("api/status");
      const body = {...station.settings};
      if (live(state)) {
        const ends = [others(state) > 0 ? "Others are listening now, and everyone hears the same station." : "", state.recording ? "The recording that is running ends and is saved." : "", state.scanner ? "The scan of saved stations ends." : ""].filter(Boolean);
        if (!equal(state.settings, station.settings) && ends.length && !confirm("Change the station? " + ends.join(" "))) return;
        Object.assign(body, {confirm_interrupt: true, expected_settings: state.settings});
      }
      if (state.lora && !confirm("The kit is using this receiver to listen for LoRa messages. Playing a station interrupts that. Continue?")) return;
      const before = await tuned(state);
      state = await post("api/tune", body); problem = "";
      antenna(station.settings.frequency, before);
      if (!wanted || blocked || own.paused && !pageAudio()) play();      // Not awaited: a slow start must not lock the list
    } catch (error) { problem = error.message; } finally { busy = false; drawRadio(); }
  }
  const mhz = settings => (settings.frequency / 1e6).toFixed(3).replace(/0+$/, "").replace(/\.$/, "") + " MHz";
  const equal = (a, b) => Object.keys({...a, ...b}).every(k => a[k] === b[k]);
  const same = (a, b) => a.frequency === b.frequency && a.mode === b.mode;
  const station = () => state?.status === "seeking" ? "Scanning stations…" : state?.settings ? (stations || []).find(s => same(s.settings, state.settings))?.name || mhz(state.settings) : "";
  const nowTitle = el("strong"), nowText = el("p"), listen = button("Listen", "primary", () => wanted && !blocked ? stop() : live(state) ? play() : null), list = el("div", "kit-bar-stations");
  nowText.setAttribute("role", "status");
  radioBox.append(head("Radio", RADIO, "Open radio"), nowTitle, nowText, listen, el("h3", "", "Saved stations"), list);
  let radioDrawn = "";
  function drawRadio() {
    const on = live(state), hearing = wanted && on && !blocked;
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
    list.replaceChildren(...(locked ? [el("p", "", "Changing the station is kept for some accounts. You can still listen.")] : stations?.length ? stations.map(s => {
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
  const quiet = el("p", "kit-bar-quiet"); quiet.setAttribute("role", "status"); quiet.hidden = true;
  const retune = el("div", "kit-bar-send"); retune.hidden = true;
  mailBox.append(head("Messages", MESH, "Open messages"), pick, quiet, retune, log, mailNote, toBoard, form, code);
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
  const BOT = "bot", homeOf = m => m.bot ? BOT : m.conv, isIn = (m, c) => homeOf(m) === c;      // Talk with the kit bot, from all channels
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
    if (inbox.messages.some(m => m.bot)) inbox.list.push({conv: BOT, name: "Kit bot", public: true, live: false});
    inbox.list.push({conv: BOARD, name: "Message board", public: true, live: true}); inbox.messages.push(...board || []);
    const reading = read(localStorage, "kit-bar-read", null) || {all: Math.max(0, ...inbox.messages.map(m => m.id))};
    if (!inbox.list.some(c => c.conv === conv)) conv = (inbox.list.find(c => !c.public) || inbox.list[0])?.conv || "";
    const onPage = place().pathname.endsWith(MESH), last = c => Math.max(0, ...inbox.messages.filter(m => isIn(m, c)).map(m => m.id));
    for (const c of inbox.list) if (!c.conv.startsWith("dm:") && c.conv !== BOARD) reading[c.conv] ??= last(c.conv);      // Opening a channel does not make its older messages new
    if (onPage) { let at = null; try { at = (frame ? frame.contentWindow : window).kitOpen?.(); } catch {} if (at) reading[at] = Math.max(reading[at] || 0, last(at)); }
    if (shown === "mail" && !document.hidden && conv) reading[conv] = Math.max(reading[conv] || 0, last(conv));
    save(localStorage, "kit-bar-read", reading);
    const fresh = inbox.messages.filter(m => (!m.outgoing || m.web) && !read(sessionStorage, "kit-bar-sent", []).includes(m.id) && m.id > (reading.all || 0)), isNew = (m, c) => isIn(m, c) && m.id > (reading[c] || 0);
    const count = fresh.filter(m => !m.quiet && wants(m.conv) && isNew(m, homeOf(m))).length;
    inbox.unread = Object.fromEntries(inbox.list.map(c => [c.conv, fresh.filter(m => isNew(m, c.conv) && (c.conv === BOT || !m.quiet)).length]));
    mailChip.badge.hidden = !count; mailChip.badge.textContent = count > 99 ? "99+" : count; mailChip.b.setAttribute("aria-label", "Messages" + (count ? ": " + count + " new" : ""));
    for (const m of inbox.messages) {
      if (seen.has(m.id)) continue;
      seen.add(m.id);
      if (first || onPage || sending || !fresh.includes(m) || !isNew(m, homeOf(m)) || m.hush || inbox.now - m.at > 180 || !choices().active || !wants(m.conv) || shown === "mail" && conv === homeOf(m) && !document.hidden) continue;
      alertFor(m);
    }
    first = false;
    noticeArrivals(next.seen || [], next.now); noticeSdr(next.sdr);
    drawMail();
  }

  // ---- Known radios coming on the air ----
  // An event counts as told only once its popup is shown, so changing pages while it waits for others loses nothing.
  function noticeArrivals(events, now) {
    const newest = Math.max(0, ...events.map(e => e.id)), told = read(localStorage, "kit-seen-last", null), mine = {mode: "private", chosen: [], never: [], ...read(localStorage, "kit-seen", {})};
    const wanted_ = e => mine.mode === "chosen" ? mine.chosen.includes(e.node) : mine.mode === "private" && e.known && !mine.never.includes(e.node);
    const fresh = told === null || !choices().active || choices().on.seen === false ? [] : events.filter(e => e.id > told && wanted_(e)), arrivals = fresh.filter((e, i) => fresh.findIndex(o => o.node === e.node) === i);
    const since = arrivals.length ? read(sessionStorage, "kit-seen-wait", null) || Date.now() : null;
    save(sessionStorage, "kit-seen-wait", since);
    if (since && Date.now() - since < 25000) return;                         // Several together make one popup
    save(sessionStorage, "kit-seen-wait", null);
    if (told === null || newest > told) save(localStorage, "kit-seen-last", newest);
    if (!arrivals.length) return;
    const names = arrivals.map(a => a.name), one = names.length === 1;
    toastFor(one ? names[0] : names.length + " known radios are on the network", one ? "Is on the network now" : names.slice(0, 5).join(", ") + (names.length > 5 ? " and " + (names.length - 5) + " more" : ""), "kit-seen", () => { const url = new URL(MESH + "radios/", location.origin).href; if (wanted) go(url); else location.href = url; });
  }
  // The SDR moved to another network, or between LoRa and the radio page: tell people on a page that uses it, unless they did it
  let sdrWas = null;
  function noticeSdr(s) {
    const is = s?.state === "listening" ? s.net : ["radio", "off"].includes(s?.state) ? s.state : null, was = sdrWas, path = place().pathname, mine = Date.now() - read(sessionStorage, "kit-sdr-mine", 0) < 40000;
    if (!is) return;
    sdrWas = is;
    if (!was || was === is || mine || is === "radio" && path === RADIO || !(path.includes(MESH) || path.startsWith("/maps/") || path === RADIO)) return;
    const name = n => ({core: "MeshCore", tastic: "Meshtastic"})[n];
    toastFor(name(is) ? "The SDR now listens to " + name(is) : is === "radio" ? "The radio page is using the SDR" : "The SDR stopped listening on LoRa",
      name(was) ? "It no longer hears " + name(was) + "." + (is === "core" || is === "tastic" ? " Someone switched it." : "") : was === "radio" ? "The radio page no longer has it." : "Someone started it.", "kit-sdr", () => {}, true);
  }
  let audio = null, sending = false;
  function alertFor(m) {
    const [who, body] = parts(m), title = who + " · " + labelOf(m.conv);
    toastFor(title, body, "kit-" + m.id, () => { conv = homeOf(m); save(sessionStorage, "kit-bar-conv", conv); if (shown !== "mail") open("mail"); else fetchMail(); });
  }
  function toastFor(title, body, tag, work, hush) {
    if (choices().sound && !hush) try {
      audio ??= new AudioContext(); audio.resume();
      [[880, 0], [1175, .16]].forEach(([pitch, at]) => {
        const tone = audio.createOscillator(), level = audio.createGain(), start = audio.currentTime + at;
        tone.frequency.value = pitch; level.gain.setValueAtTime(.0001, start); level.gain.exponentialRampToValueAtTime(.25, start + .02); level.gain.exponentialRampToValueAtTime(.0001, start + .35);
        tone.connect(level).connect(audio.destination); tone.start(start); tone.stop(start + .4);
      });
    } catch {}
    const card = button("", "kit-bar-toast", () => { card.remove(); work(); });
    card.append(el("strong", "", title), el("span", "", body)); toasts.append(card);
    while (toasts.children.length > 3) toasts.firstChild.remove();
    setTimeout(() => card.remove(), 12000);
    if (document.hidden && window.isSecureContext && window.Notification?.permission === "granted")
      navigator.serviceWorker.getRegistration(MESH).then(w => w?.showNotification(title, {body, tag, icon: "/mesh/static/alert.png", silent: true})).catch(() => {});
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
    const mine = inbox.messages.filter(m => isIn(m, conv)), chosen = inbox.list.find(c => c.conv === conv), drawn = JSON.stringify([conv, mine.map(m => [m.id, m.status])]);
    const cannot = chosen?.quiet || ""; quiet.hidden = !cannot; if (quiet.textContent !== cannot) quiet.textContent = cannot;
    window.kitRetune?.(retune, chosen?.lost || "");
    if (drawn !== logDrawn) {
      logDrawn = drawn;
      const down = log.scrollHeight - log.scrollTop - log.clientHeight < 60 || log.dataset.conv !== conv; log.dataset.conv = conv;
      log.replaceChildren(...(mine.length ? mine.map(m => {
        const [who, body] = parts(m), item = el("div", "kit-bar-message" + (m.outgoing ? " out" : "")), day = new Date(m.at * 1000);
        item.append(el("small", "", (m.outgoing && m.talk ? "Kit bot" : who) + " · " + (conv === BOT ? labelOf(m.conv) + " · " : "") + day.toLocaleString([], {...(day.toDateString() === new Date().toDateString() ? {} : {month: "short", day: "numeric"}), hour: "numeric", minute: "2-digit"}) + (m.status === "failed" ? " · Not sent" : m.status === "sdr" ? " · Heard by the SDR" : "")), el("div", "", body));
        return item;
      }) : [el("p", "", "No messages here yet.")]));
      if (down) log.scrollTop = log.scrollHeight;
    }
    form.hidden = !(inbox.unlocked && inbox.sending && chosen) || conv === BOARD || conv === BOT; toBoard.hidden = conv !== BOARD;
    send.disabled = sending || !chosen?.live;
    code.hidden = inbox.unlocked || conv === BOARD || conv === BOT;
    if (!warned || warned === "Enter an access code to reply." || warned.startsWith("The radio for")) note(conv === BOARD || conv === BOT ? "" : !inbox.unlocked ? "Enter an access code to reply." : chosen && !chosen.live && !cannot ? "The radio for this channel is not connected." : "");
  }
  addEventListener("kit-read", () => fetchMail());                          // Something was read on the Messages page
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
    ["Talk & listen", [["Messages", MESH], ["Known radios", MESH + "radios/"], ["LoRa survey", MESH + "survey/"], ["Radio", RADIO]]],
    ["Learn", [["Reference library", LIBRARY], ["Video library", "/videos/"], ["TV", "/tv/"], ["Files", "/files/"], ["Linked kits", "/kits/"], ["Kit guide", "/wiki/"]]],
    ["About this kit", [["Join & share this kit", "/start/"], ["Secure connection", "/trust/"], ["Kit health", "/health/"], ["Colors & themes", "/themes/"], ["Kit hardware", "/wiki/#kit-hardware"], ["Equipment & wiring", "/reference/"], ["Administration", "/manager/"]]],
  ];
  const ADMIN = ["Administration", [["All settings", "/manager/"], ["Messages & radios", "/manager/mesh/"], ["Location & tracking", "/manager/mesh/#places"], ["Kit bot", "/manager/mesh/#kit-bot"], ["Message board", "/manager/mesh/#board"], ["Quick connect", "/manager/connect/"], ["Admin guide", "/manager/wiki/"], ["Networks", "/manager/network/"], ["Accounts & sign-ins", "/manager/sign-in/"], ["HTTPS", "/manager/https/"], ["Upload to the kit", "/manager/add/"], ["Downloads", "/manager/downloads/"], ["Maps", "/manager/maps/"], ["Videos", "/manager/videos/"], ["Add to the library", "/manager/archives/"], ["Choose the library archive", "/manager/library/"]]];
  function drawMenu() {
    const path = place().pathname, managing = path.startsWith("/manager/"), groups = managing && me.admin ? [ADMIN, ...PAGES] : PAGES, home = el("a", "", "Kit Home");
    home.href = "/"; home.className = "kit-bar-home";
    const top = el("div", "kit-bar-head"), shut = button("×", "kit-bar-close", () => { open(null); menuChip.b.focus(); }); shut.setAttribute("aria-label", "Close");
    top.append(el("h2", "", "Menu"), home, shut);
    menuBox.replaceChildren(top, ...groups.map(([title, pages]) => {
      const box = el("section"), links = el("div", "kit-bar-links");
      links.append(...pages.concat(title === "About this kit" ? [me.in ? ["Your account", "/manager/sign-in/"] : ["Sign in", "/login/?next=" + encodeURIComponent(path)]] : []).filter(([, href]) => !(title !== "Administration" && (managing && me.admin || me.in && !me.admin) && href === "/manager/") && !(me.in && me.closed.includes(href.split("#")[0]))).map(([name, href]) => {
        const link = el("a", "", name); link.href = href;
        if (path === href) link.setAttribute("aria-current", "page");
        return link;
      }));
      box.append(el("h3", "", title), links);
      return box;
    }));
    menuBox.scrollTop = 0;
    drawOut();
  }
  // Log out of everything this browser is signed in to
  async function drawOut() {
    const ask = path => fetch(path, {cache: "no-store"}).then(r => r.ok ? r.json() : {}).catch(() => ({}));
    const [boss, codes] = await Promise.all([ask("/login/state.json"), ask(MESH + "held.json")]);
    menuBox.querySelector(".kit-bar-out")?.remove();
    const names = [boss.in && "your account, " + boss.name, codes.held && "Messages with an access code"].filter(Boolean);
    if (!names.length) return;
    const box = el("section", "kit-bar-out"), out = button("Log out", "", async () => {
      out.disabled = true;
      try {
        if (boss.in) await fetch("/login/out", {method: "POST", headers: {"X-Kit-Request": "1"}}).then(r => { if (!r.ok) throw 0; });
        if (codes.held) await fetch(MESH + "forget", {method: "POST", headers: {"Content-Type": "application/json", "X-Kit-Mesh-Request": "1"}, body: "{}"}).then(r => { if (!r.ok) throw 0; });
        location.href = "/";
      } catch { out.disabled = false; said.textContent = "That did not finish. Try again."; }
    }), said = el("p", "", "Signed in to " + names.join(", and to ") + ".");
    box.append(el("h3", "", "Your sign-ins"), said, out); menuBox.append(box);
  }
  menuBox.addEventListener("click", event => { if (linkOf(event)) open(null); });

  // ---- Who is signed in. Shown on every page ----
  let me = {in: false, name: "", admin: false, owner: false, rights: [], closed: [], may: []};
  async function lookMe() {
    try { const r = await fetch("/login/state.json", {cache: "no-store", signal: AbortSignal.timeout(8000)}); if (!r.ok) return; me = {...me, ...await r.json()}; for (const o of me.overrides || []) o.ends = o.left === null ? 0 : Date.now() + o.left * 1000; } catch { return; }      // Not reachable just now: keep what is shown
    jobs.boss = me.in && me.admin; if (!jobs.boss) jobs.kit = jobs.queue = [];
    drawMe(); drawHold(); drawJobs();
  }
  function drawMe() {
    const home = place().pathname === "/";
    meChip.b.hidden = !me.in && !home;                                     // Elsewhere, Sign in is in the menu
    meChip.label.textContent = me.in ? me.name : "Sign in";
    meChip.b.setAttribute("aria-label", me.in ? "Signed in as " + me.name : "Sign in"); meChip.b.title = me.in ? "Signed in as " + me.name : "";
    if (!me.in && shown === "me") open(null);
  }
  // ---- Critical use: an admin holds an app. The admin sees it on every page, everyone else where it matters ----
  const WHAT = {radio: "the radio", lora: "LoRa listening", tv: "TV"}, WHERE = {radio: /^\/radio\//, lora: /^\/(manager\/)?(mesh|maps)\//, tv: /^\/(manager\/)?tv\//}, ALWAYS = /^\/manager\/care\//;
  const REST = {radio: "You can listen, but not change the station or LoRa listening.", lora: "You cannot stop it or use the radio until it ends.", tv: "You can watch what is on, but not change the channel."};
  let holdDrawn = "", holdSaid = "";
  const until = o => { if (!o.ends) return ""; const left = Math.max(0, o.ends - Date.now()) / 60000; return left < 1 ? "Less than a minute left." : left < 90 ? Math.round(left) + " min left." : "Until " + new Date(o.ends).toLocaleString([], {...(left > 720 ? {weekday: "short"} : {}), hour: "numeric", minute: "2-digit"}) + "."; };
  const soon = o => o.mine && o.ends && o.ends - Date.now() < 300000;
  async function holdDo(work) { holdSaid = ""; try { await work(); } catch (error) { holdSaid = error.message; } holdDrawn = ""; await lookMe(); if (shown === "me") drawAccount(); }
  function drawHold() {
    const path = place().pathname, list = (me.overrides || []).filter(o => !(o.ends && o.ends <= Date.now()) && (o.mine || o.apps.some(app => WHERE[app].test(path)) || wanted && o.apps.includes("radio") || me.admin && ALWAYS.test(path)));
    const text = o => o.mine ? (soon(o) ? "Your override ends soon: " : "Override on: you hold ") + WHAT[o.app] + ". " + (until(o) || "It stays on until you turn it off.") : (o.by || "An admin") + " is using " + WHAT[o.app] + " for a critical service. " + REST[o.app] + " " + until(o);
    const now = JSON.stringify([list.map(o => [o.app, text(o), o.take, o.end]), holdSaid]);
    if (now === holdDrawn) return;
    const at = holdBox.contains(document.activeElement) ? [...holdBox.querySelectorAll("button")].indexOf(document.activeElement) : -1, fresh = holdBox.hidden && list.length;
    holdDrawn = now; holdBox.hidden = !list.length; holdBox.classList.toggle("soon", list.some(soon)); document.documentElement.classList.toggle("kit-bar-holding", !holdBox.hidden && !/^\/maps\//.test(path));
    holdBox.replaceChildren(...list.map(o => {
      const line = el("div", "kit-bar-hold-line"), words = el("p", "", text(o)), acts = el("div", "kit-bar-hold-acts");
      if (o.mine) acts.append(button("Change time", "", () => holdDo(() => window.kitOverride(o.app, true))));
      if (o.take) acts.append(button("Take over…", "", () => holdDo(() => window.kitOverride(o.app))));
      if (o.end) acts.append(button(o.mine ? "End override" : "End it", "", () => holdDo(() => window.kitOverrideEnd(o.app))));
      line.append(words, ...(acts.childNodes.length ? [acts] : [])); return line;
    }), ...(holdSaid ? [el("p", "", holdSaid)] : []));
    if (at >= 0) holdBox.querySelectorAll("button")[at]?.focus();
    if (fresh) holdBox.setAttribute("role", "status");
  }
  function critical() {                                                      // For the account panel
    const mine = (me.overrides || []).filter(o => o.mine).map(o => o.app), box = el("div", "kit-bar-critical"), able = ["radio", "lora", "tv"].filter(app => (me.rights || []).includes(app) && !mine.includes(app));
    if (!able.length) return [];
    box.append(el("h3", "", "Critical use"), el("p", "", "Hold something so that nobody else can interrupt it."));
    for (const app of able) box.append(button("Hold " + WHAT[app] + "…", "", () => holdDo(async () => { if (await window.kitOverride(app)) open(null); })));
    return [box];
  }
  function drawAccount() {
    const top = el("div", "kit-bar-head"), shut = button("×", "kit-bar-close", () => { open(null); meChip.b.focus(); }), links = el("div", "kit-bar-links"), said = el("p");
    shut.setAttribute("aria-label", "Close"); said.setAttribute("role", "status"); top.append(el("h2", "", "Signed in"), shut);
    for (const [text, href] of [["Your account", "/manager/sign-in/"], ...(me.admin ? [["Kit Administration", "/manager/"]] : [])]) { const a = el("a", "", text); a.href = href; a.addEventListener("click", () => open(null)); links.append(a); }
    const out = button("Sign out", "", async () => {
      out.disabled = true;
      try { const r = await fetch("/login/out", {method: "POST", headers: {"X-Kit-Request": "1"}}); if (!r.ok) throw 0; open(null); if (place().pathname.startsWith("/manager/")) location.href = "/"; else location.reload(); }
      catch { out.disabled = false; said.textContent = "That did not finish. Try again."; }
    });
    meBox.replaceChildren(top, el("strong", "", me.name), el("p", "", me.owner ? "The kit’s owner. You can change everything." : me.admin ? "Admin account." : "Basic account."), links, ...critical(), out, said);
    if ((me.overrides || []).some(o => o.mine)) said.textContent = "Your override stays on if you sign out.";
  }

  // ---- What the kit is busy with: updates, downloads, backups, uploads. Only for a signed-in admin ----
  const jobs = {boss: false, asked: 0, at: 0, slow: 0, kit: [], queue: [], busy: false, cards: new Map()};
  const ended = () => read(sessionStorage, "kit-bar-jobs", []);
  const getJson = async path => { const r = await fetch(path, {cache: "no-store", signal: AbortSignal.timeout(8000)}); if (r.status === 401 || r.status === 403) { jobs.boss = false; jobs.kit = jobs.queue = []; } if (!r.ok) throw 0; return r.json(); };
  const mb = n => n >= 1e9 ? (n / 1e9).toFixed(2) + " GB" : Math.round(n / 1e6) + " MB";
  async function lookJobs() {
    if (jobs.busy) return;
    jobs.busy = true;
    const now = Date.now();
    try {
      if (jobs.boss) {
        jobs.kit = (await getJson("/manager/mesh/jobs.json")).jobs;
        if (jobs.boss && !me.closed.includes("/manager/downloads/") && (now - jobs.slow > 15000 || jobs.queue.length)) {     // The queues for maps, the library and videos
          jobs.slow = now;
          jobs.queue = (await getJson("/manager/downloads/status")).flatMap(owner => owner.jobs || []).filter(j => ["Queued", "Running", "Cancelling"].includes(j.state)).map(j => ({
            key: "queue-" + j.id, title: j.title, page: "/manager/downloads/", state: "working", text: j.state === "Queued" ? "Waiting for its turn" : j.detail || "Downloading",
            percent: j.total ? Math.min(99, Math.floor(j.downloaded * 100 / j.total)) : null, detail: j.downloaded ? mb(j.downloaded) + (j.total ? " of " + mb(j.total) : "") : ""}));
        }
      }
    } catch {}                                                                 // The kit may restart a service during an update. Keep what is shown
    jobs.busy = false; drawJobs();
  }
  function drawJobs() {
    const gone = ended(), all = [...jobs.kit, ...jobs.queue].filter(j => !gone.includes(j.key)), path = place().pathname, rows = all.filter(j => j.page !== path);      // That page shows it itself
    const live = rows.filter(j => j.state === "working"), bad = rows.some(j => j.state === "failed"), known = live.filter(j => typeof j.percent === "number");
    jobsChip.b.hidden = !rows.length;
    if (!rows.length && shown === "jobs") open(null);
    const label = live.length ? known.length ? known[0].percent + "%" : "Busy" : bad ? "Failed" : "Done";
    if (jobsChip.label.textContent !== label) jobsChip.label.textContent = label;
    jobsChip.b.setAttribute("aria-label", "Progress: " + label); jobsChip.b.classList.toggle("bad", bad); jobsChip.b.classList.toggle("on", !bad && Boolean(live.length));
    jobsChip.badge.hidden = rows.length < 2; jobsChip.badge.textContent = rows.length;
    for (const [key, card] of jobs.cards) if (!rows.some(j => j.key === key)) { card.box.remove(); jobs.cards.delete(key); }
    for (const j of rows) {
      let card = jobs.cards.get(j.key);
      if (!card) {                                                             // Kept while it lives, so a tap never hits a button that was just replaced
        card = {box: el("article"), title: el("strong"), text: el("p"), bar: el("progress"), detail: el("small"), more: el("a", "", "Open its page"), drop: button("Dismiss", "", () => { save(sessionStorage, "kit-bar-jobs", [...ended().slice(-30), j.key]); drawJobs(); })};
        card.bar.max = 100; card.more.href = j.page; card.more.addEventListener("click", () => open(null));
        card.box.append(card.title, card.text, card.bar, card.detail, card.more, card.drop); jobsList.append(card.box); jobs.cards.set(j.key, card);
      }
      const working = j.state === "working", number = typeof j.percent === "number";
      card.title.textContent = j.title; card.text.textContent = j.text + (working ? number ? "… " + j.percent + "%" : "…" : ""); card.text.classList.toggle("warn", j.state === "failed");
      card.bar.hidden = !working; if (number) card.bar.value = j.percent; else card.bar.removeAttribute("value");
      card.bar.setAttribute("aria-label", j.title); card.detail.textContent = j.detail; card.detail.hidden = !j.detail; card.drop.hidden = working;
    }
  }

  // ---- Opening and closing ----
  function head(title, href, more) {
    const box = el("div", "kit-bar-head"), link = el("a", "", more); link.href = href;
    link.addEventListener("click", () => open(null));
    const shut = button("×", "kit-bar-close", () => { const was = shown; open(null); chips[was]?.b.focus(); }); shut.setAttribute("aria-label", "Close");
    box.append(el("h2", "", title), link, shut);
    return box;
  }
  async function open(name) {
    if (name === "radio" && blocked) { await poll(); if (live(state)) { play(); return; } }
    shown = shown === name ? null : name;
    save(sessionStorage, "kit-bar-open", ["menu", "jobs", "me"].includes(shown) ? null : shown);
    menuBox.hidden = shown !== "menu"; radioBox.hidden = shown !== "radio"; mailBox.hidden = shown !== "mail"; jobsBox.hidden = shown !== "jobs"; meBox.hidden = shown !== "me";
    meChip.b.setAttribute("aria-expanded", shown === "me"); if (shown === "me") drawAccount();
    menuChip.b.setAttribute("aria-expanded", shown === "menu");
    if (shown === "menu") drawMenu();
    radioChip.b.setAttribute("aria-expanded", shown === "radio"); mailChip.b.setAttribute("aria-expanded", shown === "mail"); jobsChip.b.setAttribute("aria-expanded", shown === "jobs");
    if (shown === "radio") { poll(); call("api/channels").then(found => { stations = found; drawRadio(); }).catch(() => {}); }
    if (shown === "mail") { drawMail(); fetchMail(); }
  }
  addEventListener("keydown", event => { if (event.key === "Escape" && shown && root.contains(event.target)) { const was = shown; open(null); chips[was]?.b.focus(); } });
  function layout() {                                                      // A page does not need a second copy of itself
    const path = place().pathname, mail = path.endsWith(MESH), radio = path === RADIO;
    mailChip.b.hidden = mail; radioChip.b.hidden = radio; menuChip.b.hidden = path === "/";      // The homepage is the menu
    if (path === "/" && shown === "menu") open(null);
    if (mail && shown === "mail" || radio && shown === "radio") open(null);
    drawJobs(); lookMe();
  }
  addEventListener("pointerdown", () => { if (blocked && wanted && live(state)) play(); }, true);      // Browsers may need one tap before sound

  { const top = el("div", "kit-bar-head"), shut = button("×", "kit-bar-close", () => { open(null); jobsChip.b.focus(); }); shut.setAttribute("aria-label", "Close"); top.append(el("h2", "", "Progress"), shut); jobsBox.append(top, jobsList); }
  let mailAt = 0, radioAt = 0, meAt = Date.now();
  function tick() {
    const now = Date.now();
    if (!document.hidden && now - meAt >= 10000) { meAt = now; lookMe(); }
    if (!document.hidden) drawHold();
    if (jobs.boss && now - jobs.at >= ( document.hidden ? 30000 : [...jobs.kit, ...jobs.queue].some(j => j.state === "working") ? 2000 : 8000)) { jobs.at = now; lookJobs(); }
    if (now - mailAt >= (document.hidden ? 30000 : shown === "mail" ? 4000 : 10000)) { mailAt = now; fetchMail(); }
    if ((wanted || shown === "radio" || place().pathname === RADIO) && now - radioAt >= 5000) { radioAt = now; poll(); }
  }
  window.kitBar = {adopt, release, sync, tuned, antenna, me: lookMe};
  const start = () => {
    document.body.append(root); layout();
    const before = read(sessionStorage, "kit-bar-open", null);
    if (before && !chips[before]?.b.hidden) open(before);
    if (wanted && !stations) call("api/channels").then(found => { stations = found; drawRadio(); }).catch(() => {});
    if (radioPage()) { const ready = () => adopt(window); document.readyState === "complete" ? ready() : addEventListener("load", ready); }
    drawRadio(); tick(); setInterval(tick, 1000);
    if (/^(127\.0\.0\.1|localhost|\[::1\]|survival-kit(\.local|\.home\.arpa)?)$/.test(location.hostname)) stayOn();
  };
  document.body ? start() : addEventListener("DOMContentLoaded", start);
})();
