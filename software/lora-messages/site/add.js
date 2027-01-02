(() => {
  const $ = id => document.getElementById(id), el = (tag, text = "") => { const item = document.createElement(tag); item.textContent = text; return item; };
  const size = bytes => bytes >= 1e9 ? (bytes / 1e9).toFixed(1) + " GB" : bytes >= 1e6 ? Math.round(bytes / 1e6) + " MB" : Math.max(1, Math.round(bytes / 1e3)) + " KB";
  const NAMES = {video: "Videos", maps: "Maps", library: "Library", files: "Files"}, wanted = new URLSearchParams(location.search).get("for");
  const ACCEPTS = {video: "Videos", maps: "Map areas (.pmtiles, .mbtiles), and places and routes (all others)", library: "Library archives, such as Wikipedia", files: "Files page: documents, pictures, and sound"};
  const wait = ms => new Promise(done => setTimeout(done, ms));
  let state = null, rows = [], sending = new Map(), queue = Promise.resolve(), drawn = "";
  const say = text => { $("add-note").textContent = text; $("add-note").hidden = !text; if (text) $("add-note").scrollIntoView({block: "nearest"}); };
  const ending = name => (name.match(/\.[^.]+$/)?.[0] ?? "").toLowerCase();
  const fits = name => Object.keys(state?.kinds ?? {}).filter(kind => state.kinds[kind].includes(ending(name)));

  async function call(path, body, raw) {
    const response = await fetch("/manager/mesh/add" + path, {method: "POST", headers: {"Content-Type": raw ? "application/octet-stream" : "application/json", "X-Kit-Mesh-Request": "1"}, body: raw ? body : JSON.stringify(body), signal: AbortSignal.timeout(120000)});
    const answer = await response.json().catch(() => ({}));
    if (response.ok) return answer;
    const error = new Error(response.status === 401 ? "Your sign-in ended. Reload this page, sign in, and choose the same file again: it goes on where it stopped." : answer.error || "The kit could not do that.");
    error.kit = response.status < 500; throw error;
  }

  async function upload(row) {
    let job;
    try { job = await call("", {action: "begin", kind: row.kind, name: row.file.name, size: row.file.size, stamp: row.file.lastModified, title: row.title, topic: row.topic, sha256: row.sum}); }
    catch (error) { return say(row.file.name + ": " + (error.kit ? error.message : "the kit did not answer. Try again.")); }
    sending.set(job.id, true); await look();
    let failed = 0;
    while (job.state === "uploading" && sending.get(job.id)) {
      try { job = await call("/" + job.id + "?at=" + job.got, row.file.slice(job.got, job.got + state.piece), true); failed = 0; show(job); }
      catch (error) {
        if (error.kit) { say(row.file.name + ": " + error.message); break; }
        if (error.name === "NotReadableError") { say(row.file.name + " changed or is gone. Choose it again."); break; }
        failed += 1; job.said = "No connection. It goes on by itself."; show(job); await wait(Math.min(15000, 1000 * failed));
      }
    }
    sending.delete(job.id); await look();
  }
  function show(job) { const at = state.jobs.findIndex(j => j.id === job.id); if (at >= 0) state.jobs[at] = {...state.jobs[at], ...job}; draw(); }

  function choose() {
    const files = [...$("add-pick").files]; say("");
    for (const file of files) {
      const kinds = fits(file.name);
      if (!kinds.length) { say("The kit does not accept " + (ending(file.name) || "files without an ending") + " files. See “What the kit accepts”."); continue; }
      rows.push({file, kinds, kind: kinds.includes(wanted) ? wanted : kinds[0], title: file.name.replace(/\.[^.]+$/, "").replaceAll("_", " ").slice(0, 120), topic: "", sum: ""});
    }
    $("add-pick").value = ""; chosen();
  }
  function chosen() {
    $("add-chosen").replaceChildren(...rows.map(row => {
      const item = el("li"), box = el("div"), label = (text, input) => { const l = el("label", text + " "); l.append(input); return l; };
      const title = el("input"); title.value = row.title; title.maxLength = 120; title.oninput = () => { row.title = title.value; };
      box.append(el("strong", row.file.name), el("span", " · " + size(row.file.size)), el("br"), label("Name", title), " ");
      if (row.kinds.length > 1) { const to = el("select"); for (const kind of row.kinds) { const o = el("option", NAMES[kind]); o.value = kind; to.append(o); } to.value = row.kind; to.onchange = () => { row.kind = to.value; chosen(); }; box.append(label("Add to", to), " "); }
      else box.append(el("span", "Goes to " + NAMES[row.kind] + ". "));
      if (row.kind === "video" || row.kind === "files") { const topic = el("input"); topic.value = row.topic; topic.maxLength = 60; topic.placeholder = "optional"; topic.size = 12; topic.oninput = () => { row.topic = topic.value; }; box.append(label("Topic", topic)); }
      const more = el("details"), sum = el("input"); sum.value = row.sum; sum.maxLength = 120; sum.size = 40; sum.autocapitalize = "none"; sum.spellcheck = false; sum.oninput = () => { row.sum = sum.value; };
      more.append(el("summary", "Check a SHA-256 checksum"), sum); more.open = Boolean(row.sum); box.append(more);
      const drop = el("button", "Remove"); drop.onclick = () => { rows = rows.filter(r => r !== row); chosen(); };
      item.append(box, drop); return item;
    }));
    $("add-go").hidden = $("add-clear").hidden = !rows.length; $("add-go").textContent = rows.length > 1 ? "Upload " + rows.length + " files" : "Upload";
  }

  const STATE = {uploading: "Not finished. Choose the same file again to go on.", waiting: "Waiting its turn", working: "Working", done: "Done", failed: "Failed", cancelled: "Cancelled"};
  let shared = "";
  function drawShare() {
    const held = state.jobs.filter(j => j.state === "held"), s = state.share; $("held").hidden = !held.length; $("share").hidden = !s;
    const now = JSON.stringify(held);
    if ($("held-list").dataset.now !== now) {
      $("held-list").dataset.now = now;
      $("held-list").replaceChildren(...held.map(job => {
        const item = el("li"), box = el("div"), tools = el("div"), look = el("a", "Download to check"), yes = el("button", "Add it"), no = el("button", "Delete"); tools.className = "join-tools"; look.href = "/manager/mesh/add/" + job.id + "/file"; look.download = job.name;
        box.append(el("strong", job.title), el("br"), el("span", job.name + " · " + size(job.size) + " · from " + job.by + ", " + new Date(job.at * 1000).toLocaleString([], {dateStyle: "medium", timeStyle: "short"})));
        const run = (action, button) => async () => { button.disabled = true; try { await call("", {action, id: job.id}); } catch (error) { say(error.message); } await look2(); };
        yes.onclick = run("approve", yes); no.onclick = async () => { if (await kitAsk({title: "Delete " + job.title + "?", about: "It is not added, and the kit deletes it.", yes: "Delete"})) run("cancel", no)(); };
        tools.append(look, yes, no); item.append(box, tools); return item;
      }));
    }
    if (!s) return;
    $("share-used").textContent = "Files from users take " + size(s.used) + " now. Each person can have five files under way.";
    const rules = JSON.stringify([s.who, s.check, s.most, s.room]); if (rules === shared) return; shared = rules;
    for (const [id, list, unit] of [["share-most", s.mosts, " MB"], ["share-room", s.rooms, " GB"]]) $(id).replaceChildren(...list.map(n => { const o = el("option", n + unit); o.value = n; return o; }));
    $("share-who").value = s.who; $("share-check").checked = s.check; $("share-most").value = s.most; $("share-room").value = s.room;
  }
  const look2 = () => look();
  $("share-form").onsubmit = async event => {
    event.preventDefault(); const who = $("share-who").value, check = $("share-check").checked, before = state.share;
    const wider = ["off", "accounts", "everyone"].indexOf(who) > ["off", "accounts", "everyone"].indexOf(before.who) || who !== "off" && before.check && !check;
    if (wider) {
      if (!window.kitAsk) return say("The confirmation window did not load, so nothing was changed. Reload the page and try again.");
      if (!await kitAsk({title: who === "everyone" ? "Let everyone send in files?" : "Let people with an account send in files?", yes: "Allow it", about: check ? "You find new files on this page, under “Waiting for you”." : "New files are on the Files page right away, without a check.",
        why: (who === "everyone" ? "Anyone who can open the kit can use its storage, up to the limit, and you only see their network address. " : "") + (check ? "A file can be harmful to the device that opens it, so look at who sent it before you add it." : "Others could open harmful or unwanted files before an admin sees them.")})) return;
    }
    try { await call("", {action: "share", who, check, most: Number($("share-most").value), room: Number($("share-room").value)}); shared = ""; say("Saved."); } catch (error) { say(error.message); } await look();
  };
  function draw() {
    if (!state) return;
    if (!state.ready) { $("add-free").textContent = "Uploads are not set up on this kit yet."; $("add-pick").disabled = true; return; }
    $("add-free").textContent = size(state.free) + " free for new files. Leave this page open until a file is uploaded. After that, the kit goes on by itself.";
    drawShare(); const jobs = state.jobs.filter(j => j.state !== "held"), now = JSON.stringify([jobs, [...sending.keys()]]);
    if (now !== drawn) {
      drawn = now;
      $("add-jobs").replaceChildren(...jobs.map(job => {
        const item = el("li"), box = el("div"), live = ["uploading", "waiting", "working"].includes(job.state), going = sending.has(job.id);
        const percent = job.state === "uploading" ? Math.floor(job.got * 100 / job.size) : job.state === "working" ? job.percent : null;
        box.append(el("strong", (job.removing ? "Remove " : "") + job.title), el("br"), el("span", going && job.state === "uploading" ? (job.said || "Uploading") + " · " + percent + "% of " + size(job.size) : job.state === "working" && job.said ? job.said + (percent === null ? "…" : " · " + percent + "%") : job.by && job.state === "uploading" ? "On its way, from " + job.by : STATE[job.state] + (job.said ? ". " + job.said : "")));
        if (live && percent !== null) { const bar = el("progress"); bar.max = 100; bar.value = percent; bar.setAttribute("aria-label", job.title); box.append(bar); }
        if (job.state === "failed") item.className = "add-failed";
        const button = el("button", live ? "Cancel" : "Clear"); button.onclick = async () => { button.disabled = true; sending.delete(job.id); try { await call("", {action: "cancel", id: job.id}); } catch (error) { say(error.message); } await look(); };
        item.append(box, button); return item;
      }));
    }
    const have = JSON.stringify(state.have);
    if ($("add-have").dataset.now !== have) {
      $("add-have").dataset.now = have; $("add-have").replaceChildren();
      for (const [key, kind, title] of [["areas", "maps", "Uploaded map areas"], ["places", "maps", "Places and routes"], ["library", "library", "Library archives"], ["files", "files", "Files"]]) {
        if (!state.have[key].length) continue;
        const list = el("ul"); list.className = "care-list";
        for (const thing of state.have[key]) {
          const item = el("li"), button = el("button", "Remove");
          button.onclick = async () => {
            if (!window.kitAsk) return say("The confirmation window did not load, so nothing was changed. Reload the page and try again.");
            if (!await kitAsk({title: "Remove " + thing.name + "?", about: "It is deleted from the kit, for everyone. To get it back, you upload or download it again.", yes: "Remove"})) return;
            try { await call("", {action: "remove", kind, target: thing.id, title: thing.name}); } catch (error) { say(error.message); } await look();
          };
          item.append(el("span", thing.name + (thing.size ? " · " + size(thing.size) : "")), button); list.append(item);
        }
        $("add-have").append(el("h3", title), list);
      }
      if (!$("add-have").children.length) $("add-have").append(el("p", "Nothing uploaded yet."));
    }
    if (!$("add-kinds").children.length) for (const kind of Object.keys(state.kinds)) $("add-kinds").append(el("dt", ACCEPTS[kind]), el("dd", state.kinds[kind].join(" ")));
  }
  async function look() {
    try {
      const response = await fetch("/manager/mesh/add.json", {cache: "no-store", signal: AbortSignal.timeout(8000)});
      if (!response.ok) throw 0;
      const next = await response.json();
      for (const job of next.jobs) { const mine = sending.has(job.id) && state?.jobs.find(j => j.id === job.id); if (mine && mine.got > job.got) job.got = mine.got; }
      state = next; draw();
    } catch { if (!state) $("add-free").textContent = "The kit did not answer. Trying again…"; }
  }
  $("add-pick").onchange = choose;
  $("add-clear").onclick = () => { rows = []; chosen(); };
  $("add-go").onclick = () => { const now = rows; rows = []; chosen(); for (const row of now) queue = queue.then(() => upload(row)); };
  addEventListener("beforeunload", event => { if (sending.size) event.preventDefault(); });
  look(); setInterval(look, 2500);
})();
