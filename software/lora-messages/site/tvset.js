(() => {
  const $ = id => document.getElementById(id), el = (tag, text = "") => { const item = document.createElement(tag); item.textContent = text; return item; };
  let state = null, busy = false, filled = false;
  const say = text => { $("set-said").textContent = text; $("set-said").hidden = !text; };
  const ask = question => window.kitAsk ? kitAsk(question) : (say("The confirmation window did not load, so nothing was changed. Reload the page and try again."), Promise.resolve(false));
  async function send(body, done, wait = "Saving…") {
    if (busy) return false;
    busy = true; say(wait);
    let good = false;
    try {
      const file = body instanceof File, answer = await fetch("/manager/tv/api/" + (file ? "file" : "change"), {method: "POST", headers: {"X-Kit-Mesh-Request": "1", ...(file ? {"X-Name": encodeURIComponent($("list-name").value || body.name.replace(/\.[^.]*$/, "")), "Content-Type": "application/octet-stream"} : {"Content-Type": "application/json"})}, body: file ? body : JSON.stringify(body)});
      if (!answer.ok) throw new Error((await answer.json().catch(() => ({}))).error || "The kit could not save that.");
      say(done); good = true;
    } catch (error) { say(error instanceof TypeError ? "The kit did not answer. Try again." : error.message); } finally { busy = false; }
    await look();
    return good;
  }
  function draw() {
    $("set-sources").replaceChildren(...(state.sources.length ? state.sources.map(s => {
      const item = el("li"), box = el("div"), again = el("button", "Load again"), drop = el("button", "Remove");
      box.append(el("strong", s.name), el("span", ` · ${s.count} channels${s.tuners ? `, ${s.tuners} tuners` : ""} · ${s.file ? "from a file" : s.address} · loaded ${new Date(s.at * 1000).toLocaleDateString()}`));
      again.type = drop.type = "button"; again.onclick = () => send({action: "again", id: s.id}, "The channel list is up to date.", "Loading the channels…");
      drop.onclick = async () => { if (await ask({title: `Remove ${s.name}?`, why: "Its channels disappear from the TV page, and anyone who is watching one is cut off. You can add it again later.", yes: "Remove"})) send({action: "remove", id: s.id}, "Removed."); };
      item.append(box, ...(s.file ? [] : [again]), drop); return item;
    }) : [el("li", "Nothing added yet.")]));
    if (!filled) { filled = true; for (const [name, value] of [["who", state.who], ["most", String(state.most)]]) document.querySelector(`input[name=${name}][value="${value}"]`).checked = true; }
    $("set-playing").textContent = state.playing.length ? "Playing now: " + state.playing.map(p => `${p.name} (${p.viewers} watching)`).join(", ") : "Nothing is playing.";
    $("set-stop").hidden = !state.playing.length;
    const find = $("set-find").value.trim().toLowerCase(), rows = state.all.filter(c => !find || `${c.number} ${c.name} ${c.group}`.toLowerCase().includes(find));
    $("set-channels").replaceChildren(...rows.slice(0, 300).map(c => {
      const row = el("label"), tick = el("input"); tick.type = "checkbox"; tick.checked = c.on;
      tick.onchange = () => send({action: "hide", channel: c.id, on: tick.checked}, tick.checked ? `${c.name} is shown.` : `${c.name} is hidden.`);
      row.append(tick, " " + (c.number + " " + c.name).trim() + (c.why ? ` (cannot play: ${c.why})` : "")); return row;
    }), ...(rows.length > 300 ? [el("p", "There are more. Type a name to find them.")] : rows.length ? [] : [el("p", state.all.length ? "Nothing matches." : "Add a tuner or a list first.")]));
  }
  async function look() {
    try { const answer = await fetch("/manager/tv/api/view", {cache: "no-store"}); if (!answer.ok) throw 0; state = await answer.json(); draw(); }
    catch { if (!state) say("The TV service does not answer. Reload this page."); }
  }
  $("set-tuner").onsubmit = event => { event.preventDefault(); send({action: "tuner", address: $("tuner-address").value}, "The HDHomeRun is added.", "Looking for the HDHomeRun…"); };
  $("set-list").onsubmit = async event => {
    event.preventDefault();
    const file = $("list-file").files[0];
    if (!file && !$("list-address").value.trim()) return say("Enter the list’s address, or choose a file.");
    if (file && file.size > 5e6) return say("That list is too large.");
    if (await send(file || {action: "list", name: $("list-name").value, address: $("list-address").value}, "The channel list is added.", "Loading the channels…")) $("set-list").reset();
  };
  $("set-who").onsubmit = async event => {
    event.preventDefault();
    const form = new FormData($("set-who")), who = form.get("who"), most = Number(form.get("most"));
    if (state.playing.length && most !== state.most && !await ask({title: "Change this while someone is watching?", why: "The channels that are playing now stop. People can start them again.", yes: "Change it"})) return;
    try { if (who !== state.who && !await kitControl("tv", who)) return; } catch (error) { return say(error.message); }
    send({action: "settings", most}, "Saved.");
  };
  $("set-stop").onclick = async () => { if (await ask({title: "Stop all channels?", why: "Everyone who is watching is cut off. They can start a channel again.", yes: "Stop"})) send({action: "stop"}, "Stopped."); };
  $("set-find").oninput = () => state && draw();
  setInterval(() => { if (!document.hidden && !busy) look(); }, 5000); look();
})();
