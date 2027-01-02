(() => {
  const $ = id => document.getElementById(id), video = $("tv-video");
  const el = (tag, text = "", name) => { const item = document.createElement(tag); item.textContent = text; if (name) item.className = name; return item; };
  const viewer = [...crypto.getRandomValues(new Uint8Array(12))].map(b => b.toString(16).padStart(2, "0")).join("");
  let state = {channels: [], playing: [], most: 1}, wanted = null, playing = "", stopPlayer = () => {}, turn = 0;
  const label = c => (c.number ? c.number + " " : "") + c.name;
  async function ask(what, body = {}, more = {}) {
    const answer = await fetch("/tv/api/" + what, {method: "POST", headers: {"Content-Type": "application/json", "X-Kit-Mesh-Request": "1"}, body: JSON.stringify({viewer, ...body}), ...more});
    const data = await answer.json().catch(() => ({}));
    if (!answer.ok) throw Object.assign(new Error(data.error || "The kit did not answer. Try again."), {told: true});
    return data;
  }
  function note(text) { $("tv-note").textContent = text; $("tv-note").hidden = !text; }
  function say(text) { $("tv-said").textContent = text; }

  // Player: Safari on phones plays the stream itself. Other browsers get it piece by piece.
  function codecs(bytes) {
    const at = word => { const want = [...word].map(c => c.charCodeAt(0)); return bytes.findIndex((b, i) => b === want[0] && want.every((w, n) => bytes[i + n] === w)); };
    const found = [], h264 = at("avcC");
    if (h264 > 0) found.push("avc1." + [...bytes.slice(h264 + 5, h264 + 8)].map(b => b.toString(16).padStart(2, "0")).join(""));
    if (at("mp4a") > 0) found.push("mp4a.40.2");
    return `video/mp4; codecs="${found.join(",")}"`;
  }
  function play(address) {
    stopPlayer();
    const mine = {}, folder = address.replace(/[^/]*$/, "");
    let live = true, url = "";
    const started = () => { video.play().then(() => { $("tv-play").hidden = true; }, () => { if (live) { $("tv-play").hidden = false; say("Select Play to start."); } }); };
    stopPlayer = () => { live = false; stopPlayer = () => {}; video.pause(); video.removeAttribute("src"); video.load(); if (url) URL.revokeObjectURL(url); };
    if (!window.MediaSource) { video.src = address; started(); return; }
    const source = new MediaSource();
    url = URL.createObjectURL(source); video.src = url;
    const bytes = async path => { const r = await fetch(folder + path, {cache: "no-store"}); if (!r.ok) throw new Error("gone"); return new Uint8Array(await r.arrayBuffer()); };
    const step = (buffer, work) => new Promise((done, bad) => { buffer.addEventListener("updateend", done, {once: true}); buffer.addEventListener("error", bad, {once: true}); work(); });
    source.addEventListener("sourceopen", async () => {
      let buffer = null, next = -1, begun = false, misses = 0;
      while (live) {
        try {
          const answer = await fetch(address, {cache: "no-store"});
          if (!answer.ok) throw new Error("gone");
          const lines = (await answer.text()).split("\n"), first = Number((lines.find(l => l.startsWith("#EXT-X-MEDIA-SEQUENCE")) ?? ":0").split(":")[1]), parts = lines.filter(l => l && !l.startsWith("#"));
          if (!buffer) {
            const head = await bytes("init.mp4"), kind = codecs(head);
            if (!MediaSource.isTypeSupported(kind)) { live = false; say("This browser cannot play this channel’s video format. Try another browser."); return; }
            buffer = source.addSourceBuffer(kind);
            await step(buffer, () => buffer.appendBuffer(head));
          }
          if (next < first) next = next < 0 ? first + Math.max(0, parts.length - 3) : first;      // Start near the live end, or skip what is gone
          for (; live && next < first + parts.length; next++) {
            const piece = await bytes(parts[next - first]);
            if (!live) return;
            await step(buffer, () => buffer.appendBuffer(piece));
          }
          const have = video.buffered, count = have.length;
          if (count) {
            const end = have.end(count - 1), at = video.currentTime;
            if (!begun) { begun = true; video.currentTime = have.start(0); started(); }
            else if (at < have.start(0) || (!video.paused && end - at > 24)) video.currentTime = Math.max(have.start(count - 1), end - 6);
            else for (let i = 0; i + 1 < count; i++) if (at >= have.end(i) - .3 && at < have.start(i + 1)) video.currentTime = have.start(i + 1) + .05;      // Over a gap in the signal
            if (have.start(0) < video.currentTime - 60) await step(buffer, () => buffer.remove(0, video.currentTime - 30));
          }
          misses = 0;
        } catch (error) {
          if (++misses > 8 && live) { say("The picture stopped. Select the channel again."); return; }
        }
        await new Promise(done => setTimeout(done, 1000));
      }
    }, {once: true});
    return mine;
  }

  // Choosing -----------------------------------------------------------
  function show(answer) {
    if (answer.state === "on" && answer.stream && answer.stream !== playing) { playing = answer.stream; say(""); play(playing); }
    else if (answer.state === "starting") { if (playing) { stopPlayer(); playing = ""; } say(answer.said || "Tuning in. This takes about 5 to 10 seconds…"); }
    else if (answer.state === "failed") { quit(); note(answer.said); look(); }
  }
  async function watch(channel) {
    const now = ++turn;
    stopPlayer(); playing = ""; wanted = channel; note(""); $("tv-play").hidden = true;
    $("tv-now").textContent = label(channel); say("Tuning in. This takes about 5 to 10 seconds…"); $("tv-screen").hidden = false; $("tv-screen").scrollIntoView({block: "start"});
    try { const answer = await ask("watch", {channel: channel.id}); if (now === turn) show(answer); }
    catch (error) { if (now === turn) { quit(); note(error.told ? error.message : "The kit did not answer. Try again."); } }
    look();
  }
  function quit() { turn++; stopPlayer(); wanted = null; playing = ""; $("tv-screen").hidden = true; }
  async function alive() {
    if (wanted) {
      const now = turn;
      try {
        const answer = await ask("here");
        if (now === turn && answer.state === "off") { const back = wanted; watch(back); }      // This page slept, so the kit freed the tuner
        else if (now === turn) show(answer);
      } catch (error) { if (now === turn && error.told) { quit(); note(error.message); look(); } }
    }
    setTimeout(alive, wanted && !playing ? 1000 : 5000);
  }
  const signIn = () => { const link = el("a", "Sign in"); link.href = "/login/?next=/tv/"; return link; };
  function draw() {
    const find = $("tv-find").value.trim().toLowerCase(), shown = state.channels.filter(c => !find || (label(c) + " " + c.group).toLowerCase().includes(find)), box = $("tv-channels");
    if (state.closed) return box.replaceChildren(el("p", state.who === "off" ? "TV is off on this kit." : "TV is kept for some accounts on this kit. Sign in with one that may watch."), ...(state.who === "off" ? [] : [signIn()]));
    if (!state.channels.length) return box.replaceChildren(el("p", "There are no channels yet. An admin can add an HDHomeRun tuner or a channel list under Set up TV."));
    const groups = new Map([["Favorites", shown.filter(c => c.first)]]);
    for (const c of shown.filter(c => !c.first).slice(0, 400)) groups.set(c.group, [...(groups.get(c.group) ?? []), c]);
    const out = [];
    for (const [name, list] of groups) {
      if (!list.length) continue;
      if (name) out.push(el("h2", name));
      const grid = el("div", "", "tv-grid");
      for (const c of list) {
        const button = el("button", "", "tv-channel"), on = state.playing.find(p => p.channel === c.id);
        button.type = "button"; button.append(el("strong", c.number || c.name), el("span", c.number ? c.name : ""));
        if (c.why) { button.disabled = true; button.append(el("small", "Cannot play: " + c.why)); } else if (on) button.append(el("small", "Playing now")); else if (c.quiet) button.append(el("small", "No signal at the last check"));
        if (wanted?.id === c.id) button.setAttribute("aria-current", "true");
        button.onclick = () => watch(c); grid.append(button);
      }
      out.push(grid);
    }
    if (shown.length > 400) out.push(el("p", "There are more channels. Type a name to find them."));
    box.replaceChildren(...(out.length ? out : [el("p", "Nothing matches.")]));
  }
  async function look() {
    try { const answer = await fetch("/tv/api/view", {cache: "no-store"}); if (!answer.ok) throw 0; state = await answer.json(); draw(); }
    catch { if (!state.channels.length) $("tv-channels").textContent = "The list could not load. Reload this page."; }
  }
  $("tv-find").oninput = draw;
  $("tv-play").onclick = () => { $("tv-play").hidden = true; say(""); video.play().catch(() => {}); };
  $("tv-stop").onclick = () => { quit(); ask("leave").catch(() => {}).then(look); };
  addEventListener("pagehide", () => { if (wanted) ask("leave", {}, {keepalive: true}).catch(() => {}); });
  setInterval(() => { if (!document.hidden) look(); }, 15000);
  look(); alive();
})();
