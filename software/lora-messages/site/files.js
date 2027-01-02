(() => {
  const $ = id => document.getElementById(id), el = (tag, text = "") => { const item = document.createElement(tag); item.textContent = text; return item; };
  const size = bytes => bytes >= 1e9 ? (bytes / 1e9).toFixed(1) + " GB" : bytes >= 1e6 ? Math.round(bytes / 1e6) + " MB" : Math.max(1, Math.round(bytes / 1e3)) + " KB";
  const OPENS = /\.(pdf|txt|md|jpe?g|png|webp|gif|mp3|ogg|opus|m4a|flac|wav)$/i;
  let files = [];
  function draw() {
    const find = $("files-find").value.trim().toLowerCase(), shown = files.filter(f => !find || (f.name + " " + f.file + " " + f.topic).toLowerCase().includes(find)), topics = new Map();
    for (const file of shown) topics.set(file.topic || "General", [...(topics.get(file.topic || "General") ?? []), file]);
    $("files-list").replaceChildren(...(shown.length ? [...topics].sort((a, b) => a[0].localeCompare(b[0])).flatMap(([topic, rows]) => {
      const list = el("ul"); list.className = "care-list";
      for (const file of rows.sort((a, b) => a.name.localeCompare(b.name))) {
        const item = el("li"), box = el("div"), url = "/files/get/" + file.id + "/" + encodeURIComponent(file.file), save = el("a", "Download");
        if (OPENS.test(file.file)) { const open = el("a", file.name); open.href = url; box.append(open); } else box.append(el("strong", file.name));
        box.append(el("span", " · " + file.file.split(".").pop().toUpperCase() + ", " + size(file.size) + (file.user ? ", sent in by a user" : "")));
        save.href = url; save.download = file.file; item.append(box, save); list.append(item);
      }
      return topics.size > 1 || topic !== "General" ? [el("h2", topic), list] : [list];
    }) : [el("p", files.length ? "Nothing matches." : "There are no files yet.")]));
  }
  $("files-find").oninput = draw;
  const list = () => fetch("/files/list.json", {cache: "no-store"}).then(r => r.status === 404 ? [] : r.ok ? r.json() : Promise.reject()).then(all => { files = all; draw(); }, () => { if (!files.length) $("files-list").textContent = "The list could not load. Reload this page."; });
  list();

  // Files from people without an admin account. This browser remembers the secret numbers of its uploads
  let rules = null, sending = "", mine = []; try { mine = JSON.parse(localStorage.getItem("kit-my-files")) || []; } catch {}
  const keep = () => { try { localStorage.setItem("kit-my-files", JSON.stringify(mine.slice(-20))); } catch {} }, say = text => { $("send-said").textContent = text; $("send-said").hidden = !text; };
  const wait = ms => new Promise(done => setTimeout(done, ms));
  async function call(path, body, raw) {
    const r = await fetch("/mesh/add" + path, {method: "POST", headers: {"Content-Type": raw ? "application/octet-stream" : "application/json", "X-Kit-Mesh-Request": "1"}, body: raw ? body : JSON.stringify(body), signal: AbortSignal.timeout(120000)}), answer = await r.json().catch(() => ({}));
    if (r.ok) return answer;
    const error = new Error(answer.error || "The kit could not do that."); error.kit = r.status < 500; throw error;
  }
  const STATE = {uploading: "Not finished. Choose the same file again to go on.", held: "Waiting for an admin to look at it", waiting: "Waiting its turn", working: "Being added", done: "On this page now", failed: "Not added", cancelled: "Not added"};
  async function look() {
    if (!mine.length) return $("send-mine").replaceChildren();
    let jobs; try { ({jobs} = await call("", {action: "look", ids: mine})); } catch { return; }
    if (!sending) { mine = mine.filter(id => jobs.some(j => j.id === id)); keep(); }
    $("send-mine").replaceChildren(...jobs.map(job => {
      const item = el("li"), box = el("div"), live = ["uploading", "held", "waiting", "working"].includes(job.state), going = job.id === sending && job.state === "uploading";
      box.append(el("strong", job.title), el("span", " · " + (going ? "Uploading, " + Math.floor(job.got * 100 / job.size) + "%" : STATE[job.state] + (["failed", "cancelled"].includes(job.state) && job.said ? ". " + job.said : ""))));
      const button = el("button", live ? "Cancel" : "Hide"); button.type = "button";
      button.onclick = async () => { if (live) try { if (going) sending = ""; await call("", {action: "cancel", id: job.id}); } catch (error) { say(error.message); } else { mine = mine.filter(id => id !== job.id); keep(); } look(); };
      item.append(box, button); return item;
    }));
    if (jobs.some(j => ["waiting", "working"].includes(j.state))) setTimeout(() => { look(); list(); }, 3000);
  }
  async function ready() {
    try { rules = await (await fetch("/mesh/add.json", {cache: "no-store"})).json(); } catch { return; }
    $("send").hidden = rules.who === "off" && !mine.length; $("send-form").hidden = !rules.may;
    $("send-pick").accept = rules.kinds.join(",");
    if (rules.may) $("send-about").textContent = "Documents, pictures, and sound, up to " + size(rules.most) + ". " + (rules.check ? "An admin looks at it first. Then everyone on the kit can see it." : "Everyone on the kit can see it right away.") + " Photos can contain the place where they were taken.";
    else if (rules.who === "accounts") { const a = el("a", "Sign in"); a.href = "/login/?next=/files/"; $("send-about").replaceChildren(a, " to add a file."); }
    else $("send-about").textContent = "Only admins can add files right now.";
    look();
  }
  $("send-pick").onchange = () => { const file = $("send-pick").files[0]; if (file) $("send-title").value = file.name.replace(/\.[^.]+$/, "").replaceAll("_", " ").slice(0, 120); };
  $("send-form").onsubmit = async event => {
    event.preventDefault(); const file = $("send-pick").files[0]; if (!file || sending) return;
    if (!rules.kinds.includes((file.name.match(/\.[^.]+$/)?.[0] ?? "").toLowerCase())) return say("The kit accepts " + rules.kinds.join(", ") + ".");
    if (file.size > rules.most) return say("That file is too large. Files can have up to " + size(rules.most) + ".");
    say(""); $("send-go").disabled = true;
    try {
      let job = await call("", {action: "begin", name: file.name, size: file.size, stamp: file.lastModified, title: $("send-title").value, topic: $("send-topic").value}), failed = 0;
      mine = [...mine.filter(id => id !== job.id), job.id]; keep(); sending = job.id; look();
      while (job.state === "uploading" && sending === job.id) {
        try { job = await call("/" + job.id + "?at=" + job.got, file.slice(job.got, job.got + rules.piece), true); failed = 0; }
        catch (error) { if (error.kit || error.name === "NotReadableError") throw error; failed += 1; say("No connection. It goes on by itself."); await wait(Math.min(15000, 1000 * failed)); continue; }
        say(""); look();
      }
      if (job.state !== "uploading") { say(job.state === "held" ? "Thank you. An admin looks at it first." : "Thank you. It appears on this page in a moment."); $("send-form").reset(); }
    } catch (error) { say(error.name === "NotReadableError" ? "That file changed or is gone. Choose it again." : error instanceof TypeError ? "The kit did not answer. Try again." : error.message); }
    sending = ""; $("send-go").disabled = false; look();
  };
  addEventListener("beforeunload", event => { if (sending) event.preventDefault(); });
  ready();
})();
