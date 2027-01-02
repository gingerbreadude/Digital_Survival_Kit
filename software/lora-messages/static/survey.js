// LoRa survey: which network is used most around the kit.
(() => {
  const $ = id => document.getElementById(id), base = document.querySelector("main").dataset.admin === "1" ? "/manager/mesh/" : "/mesh/";
  const element = (tag, text, name) => { const node = document.createElement(tag); if (text !== undefined) node.textContent = text; if (name) node.className = name; return node; };
  const many = (n, one, more) => n + " " + (n === 1 ? one : more);
  let data = null, drawn = "", busy = false;
  const notice = text => { $("notice").textContent = text; $("notice").hidden = !text; };
  async function post(body) {
    const response = await fetch(base + "survey", {method:"POST", headers:{"Content-Type":"application/json", "X-Kit-Mesh-Request":"1"}, body:JSON.stringify(body), signal:AbortSignal.timeout(25000)});
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || "The kit could not do that.");
    return result;
  }
  const time = seconds => { const m = Math.max(1, Math.round(seconds / 60)); return m < 90 ? "about " + many(m, "minute", "minutes") : "about " + (m / 60).toFixed(1) + " hours"; };
  function table(rows, best, index) {
    const wrap = element("div", undefined, "survey-scroll"), t = element("table", undefined, "survey-table"), head = element("tr");
    for (const [text, about] of [["Network"], ["Radios", "Different radios heard. MeshCore packets name only the radios that repeated them, so its number can be low."], ["Direct", "Heard without another radio in between"], ["Packets", "Different packets heard"], ["Public", "Packets the kit could read, because they are on a public channel or one of its own"], ["Air in use", "Share of the time that packets fill. From 25% on it is crowded."], ["Best signal", "Higher is better. Below −10 dB is weak."], ["Listened"]]) {
      const cell = element("th", text); cell.scope = "col"; if (about) cell.title = about; head.append(cell);
    }
    const top = element("thead"), body = element("tbody"); top.append(head); t.append(top, body);
    rows.map((r, i) => [r, i]).sort((a, b) => index === undefined ? b[0].radios - a[0].radios || b[0].packets - a[0].packets || a[1] - b[1] : a[1] - b[1]).forEach(([r, i]) => {
      const row = element("tr", undefined, i === best ? "best" : i === index ? "now" : ""), name = element("th"); name.scope = "row";
      name.append(element("strong", r.name), element("small", r.mhz + " MHz" + (r.mine ? " · the kit’s setting" : "") + (i === index ? " · listening now" : "")));
      row.append(name);
      const none = !r.seconds;
      for (const text of [none ? "–" : r.radios, none ? "–" : r.direct, none ? "–" : r.packets, none ? "–" : r.open, none ? "–" : r.busy && r.busy < .01 ? "under 1%" : Math.round(r.busy * 100) + "%", r.snr === null ? "–" : r.snr + " dB", none ? "–" : r.seconds < 90 ? r.seconds + " s" : Math.round(r.seconds / 60) + " min"]) row.append(element("td", String(text)));
      body.append(row);
    });
    wrap.tabIndex = 0; wrap.setAttribute("role", "region"); wrap.setAttribute("aria-label", "Survey results"); wrap.append(t);
    return wrap;
  }
  function result(p, open) {
    const box = element(open ? "section" : "details", undefined, "panel survey-result"), when = new Date(p.at * 1000).toLocaleString([], {dateStyle:"medium", timeStyle:"short"});
    const about = when + (p.place ? " · near " + p.place[0].toFixed(2) + ", " + p.place[1].toFixed(2) : "") + " · " + many(p.minutes, "minute", "minutes") + " each" + (p.whole ? "" : " · stopped early");
    if (open) box.append(element("h2", p.advice.title), element("p", p.advice.text), element("p", about, "muted"));
    else { const head = element("summary"); head.append(element("strong", p.advice.title), element("span", " " + about, "muted")); box.append(head, element("p", p.advice.text)); }
    box.append(table(p.rows, p.advice.best));
    return box;
  }
  function draw() {
    const run = data.running, signature = JSON.stringify([data, busy]);
    if (signature === drawn) return;
    drawn = signature;
    $("none").hidden = data.ready; $("controls").hidden = !data.ready;
    $("begin").hidden = !!run; $("going").hidden = !run;
    $("start").disabled = $("stop").disabled = busy || !data.can;
    $("locked").hidden = data.can || !!data.held; $("held").hidden = data.can || !data.held;
    $("lengths").querySelectorAll("option").forEach(o => { o.textContent = o.dataset.name + ": " + many(+o.value, "minute", "minutes") + " each, " + time(data.settings * o.value * 63) + " in all"; });
    $("problem").textContent = run ? "" : data.problem; $("problem").hidden = !$("problem").textContent;
    if (run) {
      $("bar").value = run.done; $("state").textContent = run.paused || "Listening to " + run.rows[run.index].name + ". " + time(run.left)[0].toUpperCase() + time(run.left).slice(1) + " left.";
      const box = $("live"), at = box.firstChild?.scrollLeft ?? 0; box.replaceChildren(table(run.rows, undefined, run.index)); box.firstChild.scrollLeft = at;
    }
    const open = new Set([...document.querySelectorAll("#past details[open]")].map(d => d.dataset.at));
    $("past").replaceChildren(...data.past.map((p, i) => { const box = result(p, !i); box.dataset.at = p.at; if (open.has(String(p.at))) box.open = true; return box; }));
    $("forget").hidden = !data.admin || !data.past.length;
  }
  async function load() {
    try {
      const response = await fetch(base + "survey.json", {cache:"no-store", signal:AbortSignal.timeout(8000)});
      if (response.ok) { data = await response.json(); draw(); }
    } catch {}
  }
  async function act(work) {
    busy = true; notice(""); if (data) draw();
    try { await work(); } catch (error) { notice(error.message); }
    busy = false; await load();
  }
  $("start").onclick = () => act(async () => {
    const minutes = +$("lengths").value, needs = Math.ceil(data.settings * minutes * 63 / 60) + 1;
    const now = await fetch(base + "listen.json", {cache:"no-store"}).then(r => r.ok ? r.json() : {}).catch(() => ({})), ask = window.kitHoldFirst ? what => kitHoldFirst("lora", what, needs) : async what => what ? kitAsk(what) : true;
    if (now.state !== "radio" && !await ask(null)) return;                   // The radio is not in the way. Only admins are asked something here
    const found = now.state === "radio" ? {busy:true} : await post({do:"start", minutes});
    if (!found.busy) return;
    if (await (now.state === "radio" ? ask : kitAsk)({title:"Stop the radio and start the survey?", yes:"Stop the radio",
      about:"The radio page is using the SDR now." + " If it is recording, the recording ends here and is saved.",
      why:"The SDR does one job at a time. The station stops for everyone who is listening, including alerts such as weather radio."})) await post({do:"start", minutes, agreed:true});
  });
  $("stop").onclick = () => act(() => post({do:"stop"}));
  $("forget").onclick = () => act(async () => { if (await kitAsk({title:"Delete all survey results?", about:"This removes the saved surveys from the kit.", why:"They cannot be brought back.", yes:"Delete"})) await post({do:"forget"}); });
  (async function tick() { if (!document.hidden) await load(); setTimeout(tick, data?.running ? 2000 : 8000); })();
})();
