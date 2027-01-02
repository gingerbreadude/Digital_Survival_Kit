// Alerts on this device: popup and sound while a Messages page is open, and one-tap links for the ntfy app.
(() => {
  const $ = id => document.getElementById(id), KEY = "kit-alerts";
  const read = () => { try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch { return {}; } };
  const choices = {active:false, sound:true, on:{}, ...read()};
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify(choices)); } catch {} };
  const seen = new Set(), canNotify = window.isSecureContext && "Notification" in window;
  const android = /Android/i.test(navigator.userAgent), apple = /iPhone|iPad/i.test(navigator.userAgent);
  let topics = [], known = new Set(), audio = null, first = true, drawn = "", lastSound = 0;
  const keyOf = conv => conv.startsWith("dm:") ? "dm" : conv;
  // Private channels and direct messages start on; public channels start off.
  const wants = key => choices.on[key] ?? !key.startsWith("pub:");

  let trust = false;                                                      // The kit uses its own certificate, which people can install
  fetch("/trust/info.json", {cache:"no-store"}).then(r => r.ok ? r.json() : {}).then(info => { trust = info.kind === "own"; }).catch(() => {});
  function chime() {
    if (!choices.sound || Date.now() - lastSound < 3000) return;
    lastSound = Date.now();
    try {
      audio ??= new AudioContext();
      audio.resume();
      [[880, 0], [1175, .16]].forEach(([pitch, at]) => {
        const tone = audio.createOscillator(), level = audio.createGain(), start = audio.currentTime + at;
        tone.frequency.value = pitch;
        level.gain.setValueAtTime(.0001, start);
        level.gain.exponentialRampToValueAtTime(.25, start + .02);
        level.gain.exponentialRampToValueAtTime(.0001, start + .35);
        tone.connect(level).connect(audio.destination);
        tone.start(start); tone.stop(start + .4);
      });
    } catch {}
  }
  function toast(title, body) {
    const card = document.createElement("div"), head = document.createElement("strong"), text = document.createElement("p");
    card.className = "mesh-toast"; head.textContent = title; text.textContent = body;
    card.append(head, text);
    card.onclick = () => card.remove();
    $("toasts").append(card);
    while ($("toasts").children.length > 3) $("toasts").firstChild.remove();
    setTimeout(() => card.remove(), 12000);
  }
  async function popup(title, body, tag) {
    if (document.hidden && canNotify && Notification.permission === "granted") {
      try {
        const worker = await navigator.serviceWorker.getRegistration("/mesh/");
        if (worker) return await worker.showNotification(title, {body, tag, icon:"/mesh/static/alert.png", silent:!choices.sound});
      } catch {}
    }
    toast(title, body);
  }
  async function turnOn() {
    choices.active = true;
    // Someone who can only see public channels means those when they ask for alerts.
    if (!topics.some(t => wants(t.conv))) topics.forEach(t => { choices.on[t.conv] = true; });
    save();
    chime();
    if (canNotify) {
      try {
        await navigator.serviceWorker.register("/mesh/sw.js", {scope:"/mesh/"});
        if (Notification.permission === "default") await Notification.requestPermission();
      } catch {}
    }
    drawn = "";
  }

  // A message this device sent should not alert it.
  window.kitSent = id => seen.add(id);
  window.kitAlerts = (data, current) => {
    const names = Object.fromEntries((data.push?.topics || []).map(t => [t.conv, t.name]));
    // Entering a code reveals earlier private messages; those are not new.
    const before = known;
    known = new Set([...before, ...(data.push?.topics || []).map(t => t.conv)]);
    for (const m of data.messages) {
      if (seen.has(m.id) || (m.web && window.kitSending)) continue;
      seen.add(m.id);
      const key = keyOf(m.conv);
      if (first || (!key.startsWith("pub:") && !before.has(key)) || (m.outgoing && !m.web) || m.hush || data.now - m.at > 180 || !choices.active || !wants(key)) continue;
      chime();
      if (document.hidden || m.conv !== current) {
        // Website messages carry their author at the start: "Sam: hello"
        const cut = m.web ? m.body.indexOf(": ") : -1;
        popup((cut > 0 ? m.body.slice(0, cut) : m.name) + " · " + (names[key] || "Message"), cut > 0 ? m.body.slice(cut + 2) : m.body, "kit-" + m.id);
      }
    }
    first = false;
    draw(data);
  };

  function draw(data) {
    const push = data.push;
    if (!push) return;
    topics = push.topics;
    const blocked = canNotify && Notification.permission === "denied";
    const state = JSON.stringify([push, choices, blocked, canNotify && Notification.permission]);
    if (state === drawn) return;
    drawn = state;
    $("device-toggle").textContent = choices.active ? "Mute on this device" : "Turn on alerts";
    $("device-toggle").className = choices.active ? "" : "primary";
    $("device-state").textContent = !choices.active ? "Get a popup and a sound when a message arrives."
      : blocked ? "Your browser is blocking notifications for the kit, so alerts only show inside this page. You can allow them in the browser’s site settings."
      : canNotify && Notification.permission === "granted" ? (android ? "Alerts work while you are looking at this page. Android stops them when you leave the browser, so use the ntfy app below for those." : "Alerts appear while this page is open, even behind other windows.")
      : "Alerts show inside this page while it is open.";
    const secure = $("device-secure");
    secure.hidden = window.isSecureContext || !push.host && !trust;
    if (!push.host) secure.querySelector("a").href = "/trust/";
    else secure.querySelector("a").href = "https://" + push.host + "/mesh/";
    $("device-list").replaceChildren(...[...push.topics.filter(t => t.conv !== "weather").map(t => [t.conv, t.conv === "seen" ? "Known radios coming on the air" : t.name + (t.public ? " (public)" : ""), wants(t.conv)]), ["sound", "Play a sound", choices.sound]].map(([key, name, on]) => {
      const label = document.createElement("label"), box = document.createElement("input");
      box.type = "checkbox"; box.checked = on;
      box.onchange = () => { if (key === "sound") choices.sound = box.checked; else choices.on[key] = box.checked; save(); if (choices.sound) chime(); };
      label.append(box, " " + name);
      return label;
    }));
    $("device-list").hidden = !choices.active;
    $("app-box").hidden = !push.ready;
    $("app-get").hidden = !push.app || apple;
    $("app-note").textContent = apple ? "Closed-page alerts are not available on iPhone or iPad without internet. Pair your own Meshtastic radio and use the Meshtastic app instead."
      : "On Android, the ntfy app alerts you even when this page is closed, as long as you are on the kit’s network. Install it, then tap a channel to subscribe. Mute or remove channels in the app.";
    const host = push.host || location.hostname;
    $("app-links").hidden = !android;
    $("app-links").replaceChildren(...push.topics.map(t => {
      const link = document.createElement("a");
      link.className = "mesh-button"; link.textContent = "Subscribe: " + t.name;
      link.href = "ntfy://" + host + ":" + push.port + "/" + t.topic + "?display=" + encodeURIComponent("Kit: " + t.name) + (push.host ? "" : "&secure=false");
      return link;
    }));
    $("app-desktop").hidden = android || apple;
  }
  $("device-toggle").onclick = async () => {
    if (choices.active) { choices.active = false; save(); drawn = ""; } else await turnOn();
    if (typeof load === "function") load();
  };
  // Browsers need one tap before a page may play sound.
  addEventListener("pointerdown", () => { if (choices.active && choices.sound) { audio ??= new AudioContext(); audio.resume(); } }, {once:true});
})();
