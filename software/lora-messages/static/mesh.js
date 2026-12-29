const $ = id => document.getElementById(id);
const admin = document.querySelector("main").dataset.admin === "1";
const base = admin ? "/manager/mesh/" : "/mesh/";
const STATUS = {sending:"Sending…", relayed:"Picked up by another radio", delivered:"Delivered",
  unconfirmed:"Sent, but no radio confirmed it", failed:"Not sent", unknown:"Sent, delivery unknown", received:""};
let data = null, current = null, drawn = "", draftDm = null;

function notice(text) { $("notice").textContent = text; $("notice").hidden = !text; }
async function post(path, body = {}) {
  const response = await fetch(path, {method:"POST", headers:{"Content-Type":"application/json","X-Kit-Mesh-Request":"1"},
    body:JSON.stringify(body), signal:AbortSignal.timeout(path.endsWith("/radio") ? 45000 : 20000)});
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.error || "The kit could not complete that.");
  return result;
}
async function act(work) {
  notice("");
  try { await work(); } catch (error) { notice(error.message || "The kit could not be reached."); }
  await load();
}
function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}
function ago(seconds) {
  if (!seconds) return "not heard yet";
  const minutes = Math.max(0, Math.round((data.now - seconds) / 60));
  return minutes < 1 ? "just now" : minutes < 60 ? minutes + " min ago" : minutes < 2880 ? Math.round(minutes / 60) + " h ago" : Math.round(minutes / 1440) + " days ago";
}
function conversations() {
  const list = data.channels.map(c => ({conv:c.conv, label:(c.public ? "" : "🔒 ") + c.name, live:true, public:c.public}));
  const add = (conv, label, live, open) => { if (!list.some(c => c.conv === conv)) list.push({conv, label, live, public:open}); };
  for (const [conv, name] of Object.entries(data.dms)) add(conv, "✉ " + name, true, false);
  if (draftDm && data.full) add(draftDm.conv, "✉ " + draftDm.name, true, false);
  // Keep history readable while the radio is unplugged or a channel is gone.
  for (const m of data.messages) if (!m.conv.startsWith("dm:"))
    add(m.conv, (m.conv.startsWith("prv:") ? "🔒 " : "") + m.conv.slice(4), false, m.conv.startsWith("pub:"));
  return list;
}
function count() {
  const used = new TextEncoder().encode($("author").value.trim() + ": " + $("text").value.trim()).length;
  const left = (data ? data.max : 200) - used;
  $("count").textContent = left >= 0 ? left + " left" : -left + " too long";
  $("count").classList.toggle("over", left < 0);
  $("send").disabled = left < 0 || !data || !data.radio.connected;
}
let codesDrawn = "";
function showCodes(box, editable) {
  const codes = [...data.channel_codes.map(c => [c.conv, "🔒 " + c.name, c.code]), ["", "Everything", data.code || "Not shown yet. Enter it once on any phone, or make a new one under Manage."]];
  const signature = JSON.stringify(codes);
  if (signature === codesDrawn) return;
  codesDrawn = signature;
  box.replaceChildren(...codes.map(([conv, name, code]) => {
    const row = element("div");
    row.append(element("dt", name), element("dd", code));
    if (editable) {
      const button = element("button", "New code");
      button.setAttribute("aria-label", "New code for " + name);
      button.onclick = () => confirm(conv ? "Replace the code for " + name + "? People who used it lose access to that channel here until they enter the new one."
        : "Replace the “Everything” code? People who used it need to enter the new one. Channel codes stay the same.") && act(async () => {
        await post(base + "code", {conv});
        notice("New code created.");
      });
      row.append(button);
    }
    return row;
  }));
}
const WIFI_NOTE = "The radio joins the kit’s Wi-Fi and its own Bluetooth turns off, so phones can no longer connect to it. " +
  "Guests on the kit’s Wi-Fi are kept away from it and from each other’s devices. " +
  "Someone who has the Wi-Fi password and special tools could still record the radio’s traffic, including private channel keys.";
const MOVE_NOTE = "The Pi has one antenna for Wi-Fi and Bluetooth, so its 2.4 GHz Wi-Fi must be turned off while Bluetooth is on. The hotspot moves to 5 GHz: same name and password, but shorter range, and older 2.4 GHz-only devices cannot join. Everyone drops off for a few seconds. If this device cannot rejoin, use the kit’s own screen.";
const LINK = {connected:"Connected", connecting:"Connecting…", held:"Disconnected by you", broken:"Needs pairing again: forget it, then search"};
function showRadios() {
  const bt = data.bluetooth, pairing = bt.pairing, busy = pairing && ["connecting", "pin", "checking"].includes(pairing.stage);
  $("radio-auto").checked = data.radio_auto; $("radio-new").checked = data.radio_new; $("radio-new").disabled = !data.radio_auto;
  const rows = data.links.map(l => ({...l, last:l.last ? ago(l.last) : ""})), signature = JSON.stringify([rows, data.radio_auto]);
  if ($("links").dataset.drawn !== signature) {
    $("links").dataset.drawn = signature;
    $("links").replaceChildren(...rows.map(l => {
      const item = element("li"), about = element("div"), row = element("div", undefined, "mesh-row"), via = {usb:"USB", wifi:"Wi-Fi", bt:"Bluetooth"}[l.kind];
      const state = LINK[l.state] || (l.state === "away" ? "Not plugged in" : l.kind === "bt" && !data.air.bluetooth ? "Bluetooth is off" : l.kind !== "usb" ? (l.auto && data.radio_auto ? "Not connected. Connects when in range" : "Not connected") : "Plugged in, not connected");
      about.append(element("strong", l.name + " · " + via), element("div", [l.home ? "The kit’s own radio" : "", state, l.last && l.state !== "connected" ? "last used " + l.last : ""].filter(Boolean).join(" · "), "muted"));
      const button = (text, action, ask) => {
        const node = element("button", text);
        node.setAttribute("aria-label", text + " " + l.name + " by " + via);
        node.onclick = () => (!ask || confirm(ask)) && act(() => post(base + "radio", {action, key:l.key}));
        row.append(node);
      };
      if (l.known) {
        const label = element("label"), box = element("input");
        box.type = "checkbox"; box.checked = l.auto; box.disabled = !data.radio_auto;
        box.setAttribute("aria-label", "Connect to " + l.name + " by " + via + " automatically");
        box.onchange = () => act(() => post(base + "radio", {action:box.checked ? "auto" : "manual", key:l.key}));
        label.append(box, " Automatic"); row.append(label);
      }
      if (["connected", "connecting"].includes(l.state)) button("Disconnect", "disconnect");
      else if (!["away", "broken"].includes(l.state) && !(l.kind === "bt" && !data.air.bluetooth)) button("Connect", "connect");
      if (l.can_move && !l.has_wifi) button("Move to Wi-Fi", "to_wifi", WIFI_NOTE + "\n\nMove “" + l.name + "” to the kit’s Wi-Fi? The hotspot restarts, so everyone on it drops off for a few seconds.");
      if (l.has_wifi) button("Turn off its Wi-Fi", "from_wifi", "Turn off Wi-Fi on “" + l.name + "”? Its Bluetooth comes back on after it restarts." + (l.kind === "wifi" ? " The kit will lose it until you connect it by USB or Bluetooth." : ""));
      if (l.known) button("Forget", "forget", "Forget “" + l.name + "” by " + via + "?" + ({bt:" You will need to pair it again to use it.", wifi:" It stays on the kit’s Wi-Fi until you turn that off on the radio."}[l.kind] || ""));
      item.append(about, row);
      return item;
    }));
    if (!rows.length) $("links").append(element("li", "No radios yet. Plug one in, or add one by Bluetooth.", "muted"));
  }
  const air = data.air;
  $("air-state").textContent = air.changing === "5ghz" ? "Moving the kit’s Wi-Fi to 5 GHz. Rejoin it if this page stops responding."
    : air.changing ? "Restarting the kit’s 2.4 GHz Wi-Fi. Rejoin it if this page stops responding."
    : air.waiting ? "Waiting for “" + air.waiting + "” to join the kit’s Wi-Fi. This can take 2 minutes. If it never appears, plug it in by USB and turn off its Wi-Fi above."
    : air.note ? air.note
    : air.mode === "wifi" ? "Pair the radio below. The kit then moves it to Wi-Fi and brings its 2.4 GHz hotspot back by itself."
    : air.moved ? "Bluetooth is on, and the kit’s 2.4 GHz Wi-Fi is off. The hotspot is on 5 GHz until you turn Bluetooth off."
    : air.bluetooth ? "Bluetooth is available."
    : "Wi-Fi setup uses Bluetooth once, then the radio joins the kit’s Wi-Fi and 2.4 GHz stays on. Connecting over Bluetooth keeps 2.4 GHz Wi-Fi off for as long as you use it.";
  $("air-wifi").hidden = $("air-bt").hidden = Boolean(air.moved || air.changing || air.mode || air.waiting);
  $("air-bt").hidden ||= air.bluetooth;
  $("air-off").hidden = !(air.moved || air.mode) || Boolean(air.changing);
  $("air-off").textContent = air.mode === "wifi" ? "Cancel setup" : "Turn Bluetooth off";
  $("bt-box").hidden = !air.bluetooth || Boolean(air.changing);
  $("bt-state").textContent = !bt.ready ? "Bluetooth is off on the kit."
    : pairing && pairing.stage === "connecting" ? "Contacting " + pairing.name + "…"
    : pairing && pairing.stage === "pin" ? "Type the PIN shown on " + pairing.name + " within " + Math.max(0, Math.round(pairing.until - data.now)) + " seconds. A radio without a screen usually uses 123456."
    : pairing && pairing.stage === "checking" ? "Checking the PIN…"
    : pairing && pairing.message ? pairing.name + ": " + pairing.message
    : bt.scanning ? "Searching for about 10 seconds…"
    : bt.found.length ? "Choose a radio to pair. Stay close enough to read its screen."
    : "Turn the radio on, keep it nearby, and disconnect any phone that is using it. It will not show up while a phone or the kit is connected to it.";
  const wasHidden = $("bt-pin-form").hidden;
  $("bt-pin-form").hidden = !(pairing && pairing.stage === "pin");
  if (wasHidden && !$("bt-pin-form").hidden) { $("bt-pin").value = ""; $("bt-pin").focus(); }
  $("bt-scan").disabled = !bt.ready || bt.scanning || busy;
  $("bt-cancel").hidden = !(pairing && pairing.stage === "pin");
  const found = busy ? [] : bt.found.filter(f => !f.known), drawn = JSON.stringify(found);
  if ($("bt-found").dataset.drawn !== drawn) {
    $("bt-found").dataset.drawn = drawn;
    $("bt-found").replaceChildren(...found.map(f => {
      const item = element("li"), button = element("button", "Pair");
      button.setAttribute("aria-label", "Pair " + f.name);
      button.onclick = () => act(() => post(base + "radio", {action:"pair", key:f.address}));
      item.append(element("div", f.name + (f.signal > -65 ? " · strong signal" : f.signal > -85 ? " · fair signal" : " · weak signal")), button);
      return item;
    }));
  }
}
function render() {
  const list = conversations();
  if (!list.some(c => c.conv === current)) current = list.length ? list[0].conv : null;
  window.kitAlerts?.(data, current);
  const chosen = list.find(c => c.conv === current);
  const stranger = data.radio.connected && !data.radio.home;
  $("radio").textContent = data.radio.connected ? "Radio: " + (data.radio.name || data.radio.id) + ({bt:" (Bluetooth)", wifi:" (Wi-Fi)"}[data.radio.via] || "") : data.radio.problem;
  $("radio").classList.toggle("off", !data.radio.connected || stranger);
  $("wrong-radio").hidden = !stranger;
  if (stranger) $("wrong-radio").textContent = "“" + data.radio.name + "” is connected instead of the kit’s own radio" + (data.radio.home_name ? ", “" + data.radio.home_name + "”" : "") +
    ". Messages sent here go out under its name, and the bot is off.";
  $("unlock-box").hidden = data.full;
  $("unlock-title").textContent = data.unlocked ? "Have a code for another channel?" : "Enter an access code to send";
  $("kit-code").hidden = !data.local;
  if (data.local) showCodes($("kit-codes"), false);
  if (admin) showCodes($("all-codes"), true);
  $("compose").hidden = !(data.unlocked && chosen && chosen.live && (data.sending || admin));
  $("about").textContent = !chosen ? "Connect the Meshtastic radio to begin."
    : chosen.conv.startsWith("dm:") ? "Private message, encrypted so only that radio can read it. Received messages say if they were not encrypted."
    : chosen.public ? "Public channel. Anyone nearby with a Meshtastic radio can read this." : "Private channel. Only members with its key can read this.";
  if (data.unlocked && !data.sending && !admin) $("about").textContent += " Sending is paused by the kit operator.";

  const messages = data.messages.filter(m => m.conv === current);
  const signature = JSON.stringify([current, list, messages.map(m => [m.id, m.status])]);
  if (signature !== drawn) {
    const box = $("messages"), first = !drawn || JSON.parse(drawn)[0] !== current;
    const atEnd = first || box.scrollHeight - box.scrollTop - box.clientHeight < 60;
    drawn = signature;
    $("tabs").replaceChildren(...list.map(c => {
      const tab = element("button", c.label);
      tab.type = "button";
      tab.setAttribute("aria-pressed", c.conv === current);
      tab.onclick = () => { current = c.conv; render(); };
      return tab;
    }));
    box.replaceChildren(...messages.map(m => {
      const item = element("article", undefined, "mesh-message" + (m.outgoing ? " out" : ""));
      const info = [new Date(m.at * 1000).toLocaleString([], {dateStyle:"short", timeStyle:"short"}), STATUS[m.status], m.detail].filter(Boolean).join(" · ");
      if (!m.outgoing) item.append(element("strong", m.name));
      item.append(element("p", m.body), element("small", info));
      if (admin) {
        const remove = element("button", "Delete");
        remove.onclick = () => confirm("Delete this message from the kit? Other radios keep their copy.") && act(() => post(base + "delete/" + m.id));
        item.append(remove);
      }
      return item;
    }));
    if (!messages.length) box.append(element("p", "No messages yet.", "muted"));
    if (atEnd) box.scrollTop = box.scrollHeight;
  }
  $("node-note").textContent = data.nodes.length ? data.nodes.length + " heard" : "None heard yet. Many radios only announce themselves every few hours.";
  $("nodes").replaceChildren(...data.nodes.map(n => {
    const item = element("li");
    const signal = [ago(n.heard), n.hops === 0 ? "direct" : n.hops ? n.hops + " hops" : "", typeof n.snr === "number" ? "SNR " + n.snr + " dB" : "",
      n.battery ? (n.battery > 100 ? "powered" : "battery " + n.battery + "%") : ""].filter(Boolean).join(" · ");
    item.append(element("strong", n.name), element("div", signal, "muted"));
    if (data.full && !n.secure) item.append(element("small", "Private messages not available yet", "muted"));
    if (data.full && n.secure) {
      const write = element("button", "Message");
      write.onclick = () => { draftDm = {conv:"dm:" + n.id, name:n.name}; current = draftDm.conv; render(); $("text").focus(); };
      item.append(write);
    }
    return item;
  }));
  if (admin) {
    $("code-state").textContent = "Each private channel has its own code, which opens only that channel. “Everything” opens all of them and direct messages, so keep it for yourself. Codes work on this website only: anyone with a channel’s QR code can still use it on their own radio.";
    $("toggle-send").textContent = data.sending ? "Pause guest sending" : "Resume guest sending";
    const select = $("share-channel"), options = data.channels.filter(c => !c.public);
    if (select.dataset.list !== JSON.stringify(options)) {
      select.dataset.list = JSON.stringify(options);
      select.replaceChildren(...options.map(c => new Option(c.name, c.conv)));
    }
    select.hidden = $("share").disabled = !options.length;
    const names = data.saved.join(", "), here = data.radio.connected;
    $("pair-state").textContent = !data.saved.length ? "Create a private channel first. The kit can then add it to other radios."
      : !here ? "Plug in the radio by USB, with its antenna attached."
      : !data.paired && data.radio.via !== "usb" ? "“" + data.radio.name + "” does not have " + names + " yet. Plug it in by USB to add it, which keeps the keys off the air."
      : !data.paired ? "“" + data.radio.name + "” does not have " + names + " yet. Pairing adds it and keeps the radio’s other channels."
      : stranger ? "“" + data.radio.name + "” is paired and has " + names + ". Connect the kit’s own radio again."
      : "Unplug the kit’s radio and plug in the one you want to pair. Pairing gives it " + names + ". You can also share the QR code.";
    $("pair").hidden = !here || !data.saved.length || data.paired || data.radio.via !== "usb";
    $("make-home").hidden = !stranger || !data.saved.length || (data.radio.via !== "usb" && !data.paired);
    showRadios();
    $("toggle-bot").textContent = data.bot ? "Turn bot off" : "Turn bot on";
    const alerts = data.alerts;
    $("alert-state").textContent = !alerts.ready ? "The popup program is not running. It starts when someone is signed in to the kit’s desktop."
      : !alerts.muted ? "A popup appears over any app when a message arrives on:"
      : alerts.until ? "Muted until " + new Date(alerts.until * 1000).toLocaleTimeString([], {hour:"numeric", minute:"2-digit"}) + "." : "Muted until you unmute.";
    $("alert-hour").hidden = alerts.muted; $("alert-mute").textContent = alerts.muted ? "Unmute" : "Mute";
    $("alert-test").disabled = !alerts.ready;
    const rows = [...alerts.channels.map(c => [c.key, c.name + (c.public ? " (public)" : ""), c.on]), ["sound", "Play a sound", alerts.sound], ["hide", "Hide message text", alerts.hide]];
    const signature = JSON.stringify(rows);
    if ($("alert-list").dataset.drawn !== signature) {
      $("alert-list").dataset.drawn = signature;
      $("alert-list").replaceChildren(...rows.map(([key, text, on]) => {
        const label = element("label"), box = element("input");
        box.type = "checkbox"; box.value = key; box.checked = on;
        label.append(box, " " + text);
        return label;
      }));
    }
    $("bot-state").textContent = !data.bot ? "The bot is off." : data.bot_public ? "Answering everyone: private channels, the public channel and direct messages."
      : "Answering on private channels only.";
    $("toggle-public").textContent = data.bot_public ? "Stop public access" : "Allow public access";
    $("toggle-where").textContent = data.where ? "Stop sharing location" : "Allow “where” on private channels";
    $("toggle-public").hidden = $("toggle-where").hidden = !data.bot;
  }
  count();
}
let loading = null;
function load() {
  return loading ??= (async () => {
    try {
      const response = await fetch(base + "state.json", {cache:"no-store", signal:AbortSignal.timeout(8000)});
      if (!response.ok) throw new Error();
      data = await response.json();
      render();
    } catch { $("radio").textContent = "Kit not reachable"; $("radio").classList.add("off"); }
    finally { loading = null; }
  })();
}
try { $("author").value = localStorage.getItem("kit-mesh-name") || ""; } catch {}
$("author").oninput = $("text").oninput = count;
$("text").onkeydown = event => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); $("compose").requestSubmit(); } };
$("unlock").onsubmit = event => { event.preventDefault(); act(async () => { await post("/mesh/unlock", {code:$("code").value}); $("code").value = ""; }); };
$("compose").onsubmit = event => {
  event.preventDefault();
  if ($("send").disabled) return;
  $("send").disabled = true;
  act(async () => {
    window.kitSending = true;
    try { window.kitSent?.((await post(base + "send", {conv:current, author:$("author").value, text:$("text").value})).id); }
    finally { window.kitSending = false; }
    try { localStorage.setItem("kit-mesh-name", $("author").value); } catch {}
    $("text").value = "";
  });
};
if (admin) {
  $("toggle-send").onclick = () => act(() => post(base + "sending"));
  $("add-channel").onsubmit = event => { event.preventDefault(); act(async () => { await post(base + "channel", {name:$("channel-name").value}); $("channel-name").value = ""; notice("Channel created, with its own access code. Use Show QR code to invite people with their own radio."); }); };
  $("share").onclick = () => { $("share-qr").src = base + "qr.svg?conv=" + encodeURIComponent($("share-channel").value); $("share-box").hidden = false; };
  $("pair").onclick = () => act(async () => { await post(base + "pair", {id:data.radio.id}); notice("Paired. A new radio may restart once."); });
  $("make-home").onclick = () => confirm("Use “" + data.radio.name + "” as the kit’s own radio from now on?") && act(() => post(base + "home", {id:data.radio.id}));
  const radioAct = (action, key = "") => act(() => post(base + "radio", {action, key}));
  $("air-wifi").onclick = () => confirm((data.air.bluetooth ? "" : MOVE_NOTE + "\n\nThis lasts only until the radio is set up, or 10 minutes.\n\n") + WIFI_NOTE + "\n\nStart?") && radioAct("air_wifi");
  $("air-bt").onclick = () => confirm(MOVE_NOTE + "\n\n2.4 GHz stays off until you turn Bluetooth off, even after a restart.\n\nTurn off 2.4 GHz Wi-Fi and use Bluetooth?") && radioAct("air_bt");
  $("air-off").onclick = () => confirm("Turn Bluetooth off and bring back the kit’s 2.4 GHz Wi-Fi? Everyone on the hotspot drops off for a few seconds.") && radioAct("air_off");
  $("bt-scan").onclick = () => radioAct("scan");
  $("bt-cancel").onclick = () => radioAct("cancel");
  $("bt-pin-form").onsubmit = event => { event.preventDefault(); radioAct("pin", $("bt-pin").value); };
  $("radio-auto").onchange = () => act(() => post(base + "option", {name:"radio_auto"}));
  $("radio-new").onchange = () => act(() => post(base + "option", {name:"radio_new"}));
  $("toggle-bot").onclick = () => act(() => post(base + "option", {name:"bot"}));
  const setAlert = (key, value) => act(() => post(base + "alerts", {key, value}));
  $("alert-hour").onclick = () => setAlert("mute", 60);
  $("alert-mute").onclick = () => setAlert("mute", data.alerts.muted ? 0 : -1);
  $("alert-test").onclick = () => setAlert("test", true);
  $("alert-list").onchange = event => setAlert(event.target.value, event.target.checked);
  $("toggle-public").onclick = () => (data.bot_public || confirm("Anyone in radio range will be able to use the bot, on the public channel and by direct message. Allow it?")) && act(() => post(base + "option", {name:"bot_public"}));
  $("toggle-where").onclick = () => (data.where || confirm("Anyone on your private channels will be able to ask for the kit’s exact location. Allow it?")) && act(() => post(base + "option", {name:"bot_where"}));
  $("share-hide").onclick = () => { $("share-box").hidden = true; $("share-qr").removeAttribute("src"); };
}
(async function tick() { await load(); setTimeout(tick, admin && data && (data.air.changing || data.air.waiting || data.bluetooth.scanning || data.bluetooth.pairing && !["failed", "done"].includes(data.bluetooth.pairing.stage) || data.links.some(l => l.state === "connecting")) ? 1000 : 4000); })();
