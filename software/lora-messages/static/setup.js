// Radio settings, and private channels going to and from other radios. Admin page only. Shares $, data, element, ask, act, post and base with mesh.js.
if (admin) (() => {
  // Name, what it does, and what to know before choosing it
  const FEW = "A router always passes messages on, even when others already did. In a poor spot it uses up the hops and the air that better placed radios need, and that slows the mesh for everyone in range.";
  const QUIET = "Other people’s apps may show this radio as one that does not read messages.";
  const ROLES = {CLIENT:["Normal", "Sends and receives, and passes on messages when no other radio did."],
    CLIENT_BASE:["Base station", "Like Normal, but always passes on messages from and to its favorite radios. For a strong radio on a roof or in an attic."],
    CLIENT_MUTE:["Quiet", "Does not pass on other people’s messages. For a second radio next to another one."],
    CLIENT_HIDDEN:["Hidden", "Sends as little as possible, to save power or stay unnoticed."],
    ROUTER:["Router (repeater)", "Always passes messages on first. Only for a high place with a wide view and steady power. Meshtastic retired its older Repeater role, and this replaces it.", FEW + " " + QUIET],
    ROUTER_LATE:["Late router (repeater)", "Always passes messages on, but after everyone else. Covers a dead spot without getting in the way of better placed radios.", FEW + " " + QUIET],
    TRACKER:["Tracker", "Puts sending its location first.", QUIET], SENSOR:["Sensor", "Puts sending sensor readings first.", QUIET],
    LOST_AND_FOUND:["Lost and found", "Regularly sends its location as a message on its main channel, so it can be found.", "Its location goes out as a message on its main channel. If that channel is public, everyone in range can read it. " + QUIET],
    TAK:["TAK", "For use with the ATAK app. Sends less on its own."], TAK_TRACKER:["TAK tracker", "Sends its position in the form ATAK uses.", QUIET]};
  const PRESET = {LONG_FAST:"LongFast: the usual one", LONG_MODERATE:"LongModerate", LONG_SLOW:"LongSlow: farthest", LONG_TURBO:"LongTurbo", MEDIUM_FAST:"MediumFast", MEDIUM_SLOW:"MediumSlow", SHORT_FAST:"ShortFast", SHORT_SLOW:"ShortSlow", SHORT_TURBO:"ShortTurbo: fastest", CUSTOM:"Custom, set in an app"};
  const time = s => s < 60 ? s + " seconds" : s < 3600 ? Math.round(s / 60) + " minutes" : s === 3600 ? "1 hour" : Math.round(s / 3600) + " hours";
  const plain = conv => conv.slice(4), WAIT = "The radio restarts now, so it disconnects for up to a minute.";
  const LOCATION = "Everyone who has that channel can see where this radio is, wherever it goes. It keeps doing so away from the kit, until someone turns it off.";
  const fill = (select, rows, value) => { select.replaceChildren(...rows.map(([v, text]) => new Option(text, v))); select.value = value; };
  // A list of tick boxes. Redraws only when the choices change, so half-made choices stay.
  function boxes(box, rows, ticked) {
    const drawn = JSON.stringify([rows, ticked]);
    if (box.dataset.drawn === drawn) return false;
    box.dataset.drawn = drawn;
    box.replaceChildren(...rows.map(([value, text, off]) => { const label = element("label"), input = element("input"); input.type = "checkbox"; input.value = value; input.checked = ticked.includes(value); input.disabled = Boolean(off); label.append(input, " " + text); return label; }));
    return true;
  }
  // Time zones: the kit's own, UTC, then every other one
  function clocks(select, first, value, own = true) {
    const name = $("zone-list").dataset.kit.replaceAll("_", " "), all = [...$("zone-list").content.children].map(o => [o.value, o.textContent]);
    const usual = data?.setup?.zone_default || "kit", kit = "same as the kit" + (name ? " (" + name + ")" : "");
    fill(select, [...first, ...(own ? [["default", "Default: " + (usual === "kit" ? kit : usual === "utc" ? "UTC" : usual.replaceAll("_", " "))]] : []), ...(name ? [["kit", "Same as the kit (" + name + ")"]] : []), ["utc", "UTC"], ...all], value);
  }
  const ticked = box => [...box.querySelectorAll("input:checked")].map(i => i.value);

  // The same choices for a radio being set up and one that is plugged in: which channels, GPS, and where its location goes.
  function giver(id) {
    const names = $(id + "-names"), gps = $(id + "-gps"), place = $(id + "-place"), also = $(id + "-also"), rest = $(id + "-rest");
    let main = "";
    const sync = () => {
      const have = ticked(names), was = place.dataset.touched ? place.value : main;
      fill(place, [["", "Nobody"], ...have.map(n => [n, n + (n === main ? " (the kit’s main channel)" : "")])], have.includes(was) ? was : place.dataset.touched && !place.value ? "" : have.includes(main) ? main : "");
      const more = have.filter(n => n !== place.value);
      boxes(also, more.map(n => [n, n]), ticked(also).filter(n => more.includes(n)));
      rest.hidden = !place.value || !more.length;
      place.parentElement.hidden = !have.length;
    };
    const zone = $(id + "-zone");
    names.onchange = sync; place.onchange = () => { place.dataset.touched = "1"; sync(); };
    return {
      draw(rows, first) { main = first; if (boxes(names, rows.map(n => [n, n + (n === first ? " (main)" : "")]), [first].filter(Boolean))) { delete place.dataset.touched; sync(); } },
      read: () => ({names:ticked(names), gps:gps.checked, place:place.value, also:place.value ? ticked(also) : [], zone:zone.value, manage:$(id + "-manage").checked}),
      text() { const v = this.read(); return (v.names.length ? "It gets " + v.names.join(", ") + "." : "It gets no private channel, so it cannot talk privately with the kit.") + (v.gps ? " Its GPS is turned on" : " Its GPS stays off") + (v.place ? ", and it shares its location on " + [v.place, ...v.also].join(", ") + "." : ". It shares its location with nobody."); },
    };
  }
  window.kitRoles = {ROLES, PRESET, LOCATION, fill, time};
  const fresh = giver("new"), plugged = giver("give");
  let usual = null;
  function defaults(chosen) {                    // Redrawn only when the default changes, so half-made choices stay
    if (chosen === usual) return;
    const first = usual === null; usual = chosen;
    clocks($("zone-default"), [], chosen, false); clocks($("new-zone"), [], first ? "default" : $("new-zone").value); clocks($("give-zone"), [["", "Leave it as it is"]], first ? "" : $("give-zone").value);
    $("set-form").dataset.drawn = "";
  }
  $("zone-form").onsubmit = event => { event.preventDefault(); act(async () => { const {restart} = await post(base + "setup", {action:"clock", zone:$("zone-default").value}); notice("Saved." + (restart ? " " + WAIT : "")); }); };

  function show() {
    const s = data.setup, r = s.settings, connected = data.radio.connected, stranger = connected && !data.radio.home;
    defaults(s.zone_default);
    // Set up a new radio
    $("new-options").hidden = $("flash-kind").value !== "meshtastic";
    $("new-none").hidden = s.names.length > 0; $("new-channels").hidden = !s.names.length;
    fresh.draw(s.names, s.main);
    // A radio that is plugged in
    const can = stranger && data.saved.length > 0 && data.radio.via === "usb";
    $("give-form").hidden = !can; if (can) plugged.draw(s.names, s.main);
    if (can) $("pair-state").textContent = "“" + data.radio.name + "” " + (data.paired ? "has all of the kit’s private channels. You can still set its GPS and location here." : "can get the kit’s private channels. It keeps its own channels.");
    // Channels it has and the kit does not
    const offer = s.offer, list = offer.channels;
    $("bring").hidden = !list.length && !offer.waiting.length && !offer.note;
    boxes($("bring-list"), list.map(c => [String(c.index), c.name + (c.state === "taken" ? " (the kit has a different channel with this name)" : c.state === "waiting" ? " (chosen)" : ""), c.state !== "new"]), []);
    $("bring-go").hidden = !list.some(c => c.state === "new"); $("bring-intro").hidden = !list.length;
    $("bring-warning").hidden = !offer.warning || !list.length; $("bring-warning").textContent = offer.warning && "The kit may not hear people on these channels. " + offer.warning;
    $("bring-waiting").hidden = !offer.waiting.length && !offer.note;
    $("bring-text").textContent = offer.note || "Waiting for the kit’s own radio: " + offer.waiting.join(", ") + ". Connect " + (data.radio.home_name || "it") + " to finish.";
    $("bring-drop").hidden = !offer.waiting.length;
    // Main channel
    const drawn = JSON.stringify([s.names, s.main]);
    $("main-form").hidden = s.names.length < 2;
    if ($("main-channel").dataset.drawn !== drawn) { $("main-channel").dataset.drawn = drawn; fill($("main-channel"), s.names.map(n => [n, n]), s.main); }
    // Settings of the connected radio
    $("set-none").hidden = Boolean(r); $("set-form").hidden = !r;
    if (!r) return;
    $("set-who").textContent = data.radio.name + (data.radio.home ? ", the kit’s own radio" : "");
    const now = JSON.stringify(r);
    if ($("set-form").dataset.drawn === now) return;
    $("set-form").dataset.drawn = now;
    $("set-gps").checked = r.gps; $("set-smart").checked = r.smart;
    $("set-gps-note").textContent = r.missing ? "This radio says it has no GPS. If you added one, turn this on." : r.fixed ? "The radio reports a fixed place that was set in an app." : "Needs a GPS module on the radio, and uses more battery.";
    fill($("set-every"), [...new Set([120, 300, 900, 1800, 3600, 10800, r.every])].sort((a, b) => a - b).map(v => [v, time(v)]), r.every);
    fill($("set-role"), r.roles.map(v => [v, ROLES[v]?.[0] || v]), r.role);
    fill($("set-preset"), r.presets.map(v => [v, (PRESET[v] || v) + (v === r.kit_preset && !data.radio.home ? " – same as the kit" : "")]), r.preset); about();
    fill($("set-hops"), [...new Set([1, 2, 3, 4, 5, 6, 7, r.hops])].map(v => [v, v + (v === 3 ? " (normal)" : "")]), r.hops);
    fill($("set-screen"), [...new Set([0, 15, 30, 60, 300, 600, r.screen])].map(v => [v, v === 0 ? "The radio’s default" : v > 1e6 ? "Always" : time(v)]), r.screen);
    clocks($("set-zone"), r.zone === "other" ? [["other", "Another time zone, set in an app"]] : [], r.zone);
    fill($("set-place"), [["", "Nobody"], ...r.channels.map(c => [c, plain(c)])], r.channels.includes(r.place) ? r.place : r.also[0] || "");
    $("set-where").hidden = r.managed; $("set-managed").hidden = !r.managed; $("set-public").hidden = !r.public || r.managed;
    more(r.also);
  }
  function about() {
    const r = data.setup.settings, preset = $("set-preset").value;
    $("set-role-about").textContent = ROLES[$("set-role").value]?.[1] || "This role was set in an app.";
    $("set-preset-about").textContent = "Radios hear each other only with the same LoRa speed. Slower ones reach farther, faster ones carry more messages." + (!data.radio.home && r.kit_preset && preset !== r.kit_preset ? " The kit uses " + PRESET[r.kit_preset].split(":")[0] + ", so it cannot hear this radio on this one." : "");
  }
  $("set-role").onchange = $("set-preset").onchange = about;
  function more(on) {
    const r = data.setup.settings, rest = r.channels.filter(c => c !== $("set-place").value);
    boxes($("set-also"), rest.map(c => [c, plain(c)]), on.filter(c => rest.includes(c)));
    $("set-rest").hidden = !$("set-place").value || !rest.length;
  }
  $("set-place").onchange = () => more(ticked($("set-also")));
  $("set-form").onsubmit = async event => {
    event.preventDefault();
    const r = data.setup.settings, id = r.id, place = $("set-place").value, also = place ? ticked($("set-also")) : [];
    const body = {action:"save", id, gps:$("set-gps").checked, smart:$("set-smart").checked, every:Number($("set-every").value), role:$("set-role").value, hops:Number($("set-hops").value), screen:Number($("set-screen").value), zone:$("set-zone").value, preset:$("set-preset").value};
    const risks = [body.role !== r.role && ROLES[body.role]?.[2], body.preset !== r.preset && (data.radio.home ? "The kit moves to another LoRa speed. It no longer hears anyone who stays on the old one, including your own radios, until you change them too." : "This radio only hears others with the same LoRa speed." + (body.preset !== r.kit_preset && r.kit_preset ? " The kit uses another one, so they can no longer reach each other." : ""))].filter(Boolean);
    const moved = !r.managed && (r.public || place !== r.place || JSON.stringify([...also].sort()) !== JSON.stringify([...r.also].sort()));
    if (moved) Object.assign(body, {place, also});
    const added = moved ? [place, ...also].filter(c => c && c !== r.place && !r.also.includes(c)) : [];
    if (!await ask(added.length || body.gps && !r.gps && (place || r.managed) ? {title:"Share the location of " + data.radio.name + "?", about:(added.length ? "It will share on " + [place, ...also].map(plain).join(", ") + ". " : "Its GPS is turned on. ") + WAIT, yes:"Save", why:[LOCATION, ...risks].join(" ")}
      : {title:"Change the settings of " + data.radio.name + "?", about:WAIT, yes:"Save", why:risks.length ? risks.join(" ") : "Wrong settings can make a radio harder to reach. You can change them back here."})) return;
    act(async () => { const {restart} = await post(base + "setup", body); notice(restart ? "Saved. " + WAIT : "Saved. The radio did not need to restart."); $("set-form").dataset.drawn = ""; });
  };
  $("give-form").onsubmit = async event => {
    event.preventDefault();
    const v = plugged.read(), id = data.radio.id, name = data.radio.name;
    if (!v.names.length) { notice("Tick at least one channel."); return; }
    if (await ask({title:"Set up " + name + "?", about:plugged.text() + " It also learns how to message the kit privately. " + WAIT, yes:"Set it up", why:"Whoever holds this radio can read and write on those channels, even away from the kit. If it is lost or stolen, you need new channels." + (v.place ? " " + LOCATION : "")}))
      act(async () => { await post(base + "setup", {action:"give", id, ...v}); notice(name + " is set up. " + WAIT + " After that you can unplug it."); });
  };
  $("bring-form").onsubmit = async event => {
    event.preventDefault();
    const channels = ticked($("bring-list")).map(Number), id = data.radio.id, names = data.setup.offer.channels.filter(c => channels.includes(c.index)).map(c => c.name).join(", ");
    if (!channels.length) { notice("Tick at least one channel."); return; }
    if (await ask({title:"Add " + names + " to the kit?", about:"The channels go on the kit’s own radio the next time it is connected.", yes:"Add to the kit", why:"The kit will hold these channels’ keys. Kit admins, and guests you give an access code, can then read and write there. Check that the people on those channels agree."}))
      act(async () => { await post(base + "setup", {action:"bring", id, channels}); notice("Saved. Now connect the kit’s own radio."); });
  };
  $("bring-drop").onclick = () => act(() => post(base + "setup", {action:"drop"}));
  $("main-form").onsubmit = event => { event.preventDefault(); act(async () => { await post(base + "setup", {action:"main", name:$("main-channel").value}); notice("Saved. New radios start with this channel ticked."); }); };
  window.kitNewRadio = {read: () => $("flash-kind").value === "meshtastic" ? fresh.read() : {}, text: () => $("flash-kind").value === "meshtastic" ? "\n" + fresh.text() : ""};
  // Where the kit's own location goes besides the main choice
  const trackMore = () => {
    const main = $("track-conv").value, rows = data.channels.filter(c => c.net === "tastic" && c.conv !== main).map(c => [c.conv, c.name + (c.public ? " (public, approximate)" : " (exact)")]);
    boxes($("track-also"), rows, $("track-also").dataset.touched ? ticked($("track-also")) : data.track.more);
    $("track-rest").hidden = main === "off" || !rows.length;
  };
  $("track-also").onchange = () => { $("track-also").dataset.touched = "1"; };
  $("track-conv").addEventListener("change", trackMore);
  window.kitTrackMore = () => { const found = $("track-rest").hidden ? [] : ticked($("track-also")); return found; };
  window.kitTrackSaved = () => { delete $("track-also").dataset.touched; };
  const draw = render;
  render = function () { draw(); show(); trackMore(); };
})();
