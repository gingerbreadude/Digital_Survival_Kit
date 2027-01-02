(() => {
  const $ = id => document.getElementById(id), el = (tag, text = "") => { const item = document.createElement(tag); item.textContent = text; return item; };
  const size = bytes => bytes >= 1e9 ? (bytes / 1e9).toFixed(1) + " GB" : bytes >= 1e6 ? Math.round(bytes / 1e6) + " MB" : Math.max(1, Math.round(bytes / 1e3)) + " KB";
  const day = at => new Date(at * 1000).toLocaleString([], {dateStyle: "medium", timeStyle: "short"}), many = (n, word) => n + " " + word + (n === 1 ? "" : "s");
  const ask = question => window.kitAsk ? kitAsk(question) : (say("The confirmation window did not load, so nothing was changed. Reload the page and try again."), Promise.resolve(false));
  const kind = () => document.querySelector("[name=kind]:checked").value, ABOUT = {
    backup: "Your settings, messages, channel keys, access codes, sign-ins and networks, in one locked file. For a kit that still works, or together with the installer.",
    installer: "The system for an empty drive, a program to write it, and all software of this kit. Works without internet. It has no messages, keys or passwords. The kit needs the internet to make it the first time. After that it can make it without.",
    full: "The installer, your locked settings, and all maps, videos, library archives and shared files. For a new or larger drive. This can take hours. Making it again in the same place checks every file that is already there, and copies only what changed or is damaged.",
    flash: "Everything on the chosen drive is erased. It gets a fresh system with the offline installer on it, so no other computer is needed. In the new Pi, one command turns it into a kit.",
    clone: "Everything on the chosen drive is erased. It becomes an exact copy of this kit that starts in another Raspberry Pi 5, with all messages, keys and maps. It is not locked with a password."};
  let asked = "", state = null, sending = false, note = null, going = "", drawn = {};
  const say = text => { note = text ? {text, at: Date.now()} : null; draw(); if (text) $("care-job").scrollIntoView({block: "nearest"}); };

  async function send(body) {
    if (sending) return false;
    sending = true; draw();
    try {
      const response = await fetch("/manager/mesh/care", {method: "POST", headers: {"Content-Type": "application/json", "X-Kit-Mesh-Request": "1"}, body: JSON.stringify(body), signal: AbortSignal.timeout(45000)});
      if (!response.ok) throw new Error((await response.json().catch(() => ({}))).error || "The kit could not do that.");
      note = null; return true;
    } catch (error) { say(error instanceof TypeError || error.name === "TimeoutError" ? "The kit did not answer. Try again." : error.message); return false; }
    finally { sending = false; await look(); }
  }
  function keep(key, value) { value = JSON.stringify(value); if (drawn[key] === value) return true; drawn[key] = value; return false; }
  function pick(box, rows) {
    const chosen = box.value;
    box.replaceChildren(...rows.map(([value, text]) => { const option = el("option", text); option.value = value; return option; }));
    if (rows.some(r => r[0] === chosen)) box.value = chosen;
  }

  function draw() {
    const job = state?.job, working = Boolean(state?.busy || sending || job?.state === "working");
    for (const button of document.querySelectorAll("main button")) button.disabled = working || !state?.ready || Boolean(going);
    const show = going ? {restart: ["Restarting…", "This page comes back by itself in a minute or two."], shutdown: ["Shutting down…", "Wait until the light on the kit turns red or goes out, about 15 seconds. Then it is safe to unplug. To start the kit again, press its power button, or unplug it and plug it back in."]}[going]
      : note ? [note.text, ""] : sending && !job ? ["Starting…", ""] : job && job.state === "working" ? [job.step + (job.percent === null || job.percent === undefined ? "…" : "… " + job.percent + "%"), ["update", "file"].includes(job.what) ? "You can leave this page. The kit goes on by itself, and pages may stop for a moment. Do not unplug it." : ""]
      : job && state.now - (job.ended ?? 0) < 86400 ? [job.said, ""] : null;
    $("care-job").hidden = !show;
    if (show) { if ($("care-step").textContent !== show[0]) $("care-step").textContent = show[0]; $("care-said").textContent = show[1]; }
    $("care-job").classList.toggle("care-bad", !going && !note && (job?.state === "failed" || Boolean(job?.worry)));
    const percent = !going && !note && job?.state === "working" ? job.percent : null;
    $("care-bar").hidden = percent === null || percent === undefined; $("care-bar").value = percent ?? 0;
    const detail = !going && !note && job?.state === "working" && job.detail || "";
    $("care-detail").hidden = !detail; $("care-detail").textContent = detail;
    if (!state) return;
    if (!state.ready) { $("care-last").textContent = $("update-now").textContent = "This part is not installed yet."; return; }

    const last = state.last_backup;
    $("care-last").textContent = last ? "Last configuration backup: " + day(last.at) + (last.where === "kit" ? ", on the kit itself." : last.where === "share" ? ", on the network share." : ", on a USB drive.") + (state.now - last.at > 30 * 86400 ? " That is over a month ago." : "") : "There is no backup yet.";
    if (state.last_full) $("care-last").textContent += " Last full backup: " + day(state.last_full.at) + ".";
    const back = state.last_restore;
    if (back) $("care-last").textContent += " Last restore: " + day(back.at) + (back.wrong?.length ? ". Not everything came back: " + back.wrong.join(", ") + "." : ". Everything came back.");
    const r = state.recovery, parts = r?.problems ?? [];
    $("recovery").hidden = !r; $("recovery-more").hidden = !parts.length;
    if (r) $("recovery-now").textContent = {
      missing: "Not ready. " + many(parts.length, "part") + " of the offline installer " + (parts.length === 1 ? "is" : "are") + " missing or damaged. “Refresh” downloads only what is needed.",
      stored: "The parts are on the kit, but nobody has checked them since they changed. Select “Check now”.",
      checked: "Every part is complete and undamaged, checked " + day(r.at) + ". " + (r.trial === false ? "But the trial installation did not work out. Refresh it while there is internet." : "The installation itself was not tried."),
      tested: "Ready. Checked " + day(r.at) + ": every part is undamaged, and a trial showed that all software can be installed without internet. Only a real installation on a spare drive proves everything."}[r.stage] ?? "";
    if (!keep("recovery", parts)) $("recovery-list").replaceChildren(...parts.map(p => el("li", p.what + ": " + p.why + " (" + p.name + ")")));
    if (!keep("attention", state.attention)) $("attention").replaceChildren(...(state.attention ?? []).map(a => {
      const box = el("section"), list = el("ol"), done = el("button", "I have dealt with this"), tools = el("div"); box.className = "panel care-bad"; tools.className = "join-tools";
      for (const step of a.steps) { const [words, command] = step.split(/: (?=sudo )/), row = el("li", words + (command ? ": " : "")); if (command) row.append(el("code", command)); list.append(row); }
      done.onclick = async () => { if (await ask({title: "Remove this warning?", yes: "Remove it", about: "The kit keeps the note and the older data on its drive.", why: "If part of a restore is still missing, nothing else will remind you of it."})) send({action: "settled", id: a.id}); };
      tools.append(done); box.append(el("h2", "⚠ " + a.title), el("p", a.text + " It happened " + day(a.at) + "."), list, tools);
      if (a.files?.length) { const kept = el("p", "Kept as evidence: " + a.files.join(", ")); kept.className = "muted"; box.append(kept); }
      return box;
    }));
    for (const k of ["backup", "installer", "full", "flash", "clone"]) $("size-" + k).textContent = !state.sizes?.[k] ? "" : k === "flash" ? "· a drive of 16 GB or more" : (k === "clone" ? "· a drive of " : "· about ") + size(state.sizes[k]) + (k === "clone" ? " or more" : k === "installer" && state.sizes.offline !== undefined ? state.sizes.offline ? ", ready to make without internet" : ", needs the internet now" : "");
    $("kind-about").textContent = ABOUT[kind()]; const locked = ["backup", "full"].includes(kind()), erase = ["flash", "clone"].includes(kind());
    $("backup-lock").hidden = !locked; $("backup-password").required = $("backup-again").required = locked;
    $("flash-more").hidden = kind() !== "flash"; $("flash-password").required = $("flash-again").required = kind() === "flash"; $("where-word").textContent = erase ? "Drive to erase" : "Save it to";
    $("backup-go").textContent = erase ? "Erase and write" : "Make it"; $("backup-go").classList.toggle("primary", !erase);
    if (!keep("settings", state.backups)) pick($("flash-settings"), [["", "None: start fresh"], ...(state.backups ?? []).map(b => [b.name, "Backup from " + day(b.at)])]);
    if (!keep("places", [state.drives, state.disks, state.share, kind()])) {
      if (erase) pick($("backup-where"), state.disks.filter(d => !d.ro).map(d => [d.path, d.name + (d.labels.length ? " “" + d.labels.join(", ") + "”" : "") + ", " + size(d.size)]));
      else pick($("backup-where"), [...state.drives.filter(d => !d.ro).map(d => [d.path, d.name + " (USB, " + size(d.size) + ")"]), ...state.share ? [["share", "Network share " + state.share]] : [], ...kind() === "full" ? [] : [["kit", "The kit, to download here"]]]);
    }
    const where = $("backup-where").value, disk = erase ? state.disks.find(d => d.path === where) : null, room = erase ? disk && {free: disk.size} : state.room?.where === where ? state.room : null, need = state.sizes?.[kind()] ?? 0;
    $("backup-room").textContent = !where && erase ? "Connect the drive or card by USB." : !where ? "Connect a USB drive or set up a network share. The kit cannot keep its own full backup." : !room ? (working ? "" : "Checking the space…") : room.free === null ? room.why : erase ? (room.free < need ? "This drive is too small." : "") : size(room.free) + " free" + (room.free < need ? ". That may not be enough." : "");
    $("backup-room").classList.toggle("net-warn", Boolean(room && (room.free === null || room.free < need)) || !where);
    $("backup-go").disabled ||= !where || room?.free === null || Boolean(erase && room && room.free < need);
    if (where && !room && !erase && !working && !going && asked !== where) { asked = where; send({action: "measure", where}); }
    $("share-now").textContent = state.share ? "Set up: " + state.share : "Not set up yet."; $("share-forget").hidden = !state.share;
    if (!keep("drives", state.drives)) {
      pick($("usb-drive"), state.drives.map(d => [d.path, d.name + " (" + size(d.size) + ")"]));
      $("usb").hidden = !state.drives.length;
    }
    if (!keep("backups", [state.backups, state.installer])) {
      const file = (name, text, bytes) => { const row = el("li"), link = el("a", "Download"); link.href = "/manager/backups/" + encodeURIComponent(name); link.download = name; row.append(el("span", text + (bytes ? " · " + size(bytes) : "") + " "), link); return row; };
      const own = state.backups ?? [], blank = state.installer;
      $("backup-list").replaceChildren(...own.map(b => file(b.name, "Configuration, " + day(b.at), b.size)), ...own.length ? [file("How to put your settings back.html", "Instructions for it")] : [], ...blank ? [file(blank.name, "Offline installer, " + day(blank.at) + ", with instructions", blank.size)] : []);
      $("made").hidden = !own.length && !blank;
    }

    const u = state.updates;
    $("update-now").textContent = state.restart ? "Restart the kit to finish the last update." : !u ? "The kit has not looked for updates yet." : u.count ? many(u.count, "update") + " waiting" + (u.security ? ", " + u.security + " of them security fixes" : "") + ". Download: " + size(u.size) + ". Checked " + day(u.at) + "."
      : "Up to date when last checked, " + day(u.at) + ".";
    $("update-go").hidden = !u?.count;
    $("file-kinds").textContent = state.accepted.join(", ");

    const found = state.drives.some(d => d.path === state.found?.drive) ? state.found : null;
    if (!keep("found", found)) $("usb-files").replaceChildren(...(found?.files ?? []).map(f => {
      const row = el("li"), button = el("button", "Check"); button.onclick = () => send({action: "look", where: found.drive, name: f.name});
      row.append(el("span", f.name + " · " + size(f.size) + " "), button); return row;
    }));
    const f = state.file; $("file-found").hidden = !f;
    if (f && !keep("file", f)) {
      $("file-name").textContent = f.name; $("file-password").value = "";
      $("file-check").textContent = (f.matched ? "The checksum matches. " : "Compare this checksum with the one published by whoever made the file. ") + "SHA-256: " + f.sha256;
      const kit = f.items.filter(i => i.kind === "kit"), packages = f.items.filter(i => i.kind === "package");
      $("file-items").replaceChildren(...kit.map(i => el("li", i.name + " " + i.version + (i.have ? " (now " + i.have + ")" : "") + (i.sums ? " · " + many(i.sums, "file") + " checked" : i.sums === null ? " · no checksum list inside" : ""))),
        ...packages.slice(0, 60).map(i => el("li", i.name + " " + i.version + (i.have ? " (now " + i.have + ")" : " (new)") + (i.known ? "" : " · not signed"))), ...packages.length > 60 ? [el("li", "and " + (f.count - kit.length - 60) + " more")] : []);
      $("file-note").textContent = [kit.length ? "Kit updates carry no signature that the kit can check. Only install one from someone you trust." : "", f.unknown ? many(f.unknown, "package") + " did not come from Debian or Raspberry Pi, as far as the kit can tell." : "",
        !f.ask ? "" : "It gets full control of the kit, so your password is needed."].filter(Boolean).join(" ") || "";
      if (!f.ask) $("file-check").textContent += " Every package is signed by Debian or Raspberry Pi.";
      $("file-found").scrollIntoView({block: "nearest"});
      $("file-ask").hidden = !f.ask; $("file-password").required = f.ask;
    }
    const up = state.uptime; $("power-up").textContent = up === null ? "" : "On for " + (up < 5400 ? many(Math.max(1, Math.round(up / 60)), "minute") : up < 172800 ? many(Math.round(up / 3600), "hour") : many(Math.round(up / 86400), "day")) + ".";
  }

  let before = null;
  async function look() {
    try {
      const response = await fetch("/manager/mesh/care.json", {cache: "no-store", signal: AbortSignal.timeout(8000)});
      if (response.status === 401 || response.status === 403) { if (going !== "shutdown") location.reload(); return; }
      if (!response.ok) throw new Error();
      state = await response.json();
      if (going && before !== null && state.uptime < before) { going = ""; before = null; say("The kit is back."); }
    } catch { if (!state) { $("care-last").textContent = "The kit does not answer right now."; } }
    draw();
  }
  const power = (what, question) => async () => { if (await ask(question)) { before = state?.uptime ?? null; if (await send({action: what})) { going = what; draw(); $("care-job").scrollIntoView({block: "center"}); } } };
  const STOPS = "Everyone using the kit is cut off: messages, alerts, the hotspot, maps, and radio. Recordings and downloads that are running stop.";
  $("power-restart").onclick = power("restart", {title: "Restart the kit?", yes: "Restart", about: "It takes one to two minutes.", why: STOPS});
  $("power-off").onclick = power("shutdown", {title: "Shut the kit down?", yes: "Shut down", about: "Somebody must be at the kit to turn it on again.", why: STOPS});

  const plain = () => location.protocol !== "https:" && !/^(localhost|127\.0\.0\.1)$/.test(location.hostname) ? "THIS PAGE IS NOT ENCRYPTED, so others on this network could see the password. Use the kit’s own screen or its https:// address instead. " : "";
  for (const box of document.querySelectorAll("[name=kind]")) box.onchange = () => draw();
  $("backup-where").onchange = () => { asked = ""; draw(); };
  $("backup-form").onsubmit = async event => {
    event.preventDefault();
    const what = kind(), password = $("backup-password").value, where = $("backup-where").value;
    if (["backup", "full"].includes(what) && password !== $("backup-again").value) return say("The two passwords are not the same.");
    if (what === "flash" && $("flash-password").value !== $("flash-again").value) return say("The two passwords are not the same.");
    const disk = state.disks.find(d => d.path === where);
    if (["flash", "clone"].includes(what)) {
      if (!disk) return say("Choose the drive again.");
      const name = disk.name + (disk.labels.length ? " “" + disk.labels.join(", ") + "”" : "") + ", " + size(disk.size);
      if (!await ask({title: "Erase " + name + "?", yes: "Erase it", about: "EVERYTHING on this drive is lost, and nobody can bring it back. " + (what === "clone" ? "Copying can take hours. Near the end, the kit’s services stop for a few minutes." : "It takes about 20 minutes."),
        why: plain() + (what === "clone" ? "The drive will hold every message, key and password of this kit, and it is not locked. Anyone who has it can read them." : "The new Pi gets the password you chose. The kit also downloads what is missing, so the makers of that software see your internet address.")})) return;
      if (await send({action: what, where, id: disk.id, ...what === "flash" ? {password: $("flash-password").value, settings: $("flash-settings").value} : {}})) $("flash-password").value = $("flash-again").value = "";
      return;
    }
    const question = {
      backup: {title: "Make a configuration backup?", yes: "Back up", about: "It takes a few minutes. Everything keeps working.", why: plain() + "The file holds your messages, channel keys, and access codes. Anyone who has both the file and its password can read all of it."},
      installer: {title: "Make the offline installer?", yes: "Make it", about: "It takes about 10 minutes, and longer the first time. Everything keeps working.", why: "The kit downloads what is missing from Raspberry Pi, Debian and GitHub, which then see your internet address. The installer has no keys or passwords, but it has this kit’s name and look, so do not publish it."},
      full: {title: "Make a full backup?", yes: "Start", about: "This can take hours. Use steady power, and leave the drive connected. Everything keeps working, but pages may be slower.", why: plain() + "Your settings are locked with the password. Maps, videos and shared files are not: anyone who has the drive or can open the share can see them. The kit also downloads what is missing for the installer, so the makers of that software see your internet address."}}[what];
    if (!await ask(question)) return;
    if (await send({action: what, where, ...what === "installer" ? {} : {password}})) { $("backup-password").value = $("backup-again").value = ""; asked = ""; }
  };
  $("share-form").onsubmit = async event => {
    event.preventDefault();
    if (!await ask({title: "Use this network share?", yes: "Test and save", about: "The kit signs in and writes a small test file.", why: plain() + "The kit keeps this password so it can sign in again. Use an account that can only open this folder."})) return;
    if (await send({action: "share", address: $("share-address").value, user: $("share-user").value, password: $("share-password").value})) $("share-password").value = "";
  };
  $("recovery-check").onclick = () => send({action: "verify"});
  $("recovery-get").onclick = async () => { if (await ask({title: "Refresh the offline installer?", yes: "Use the internet", about: "The kit downloads what is missing, damaged or out of date, then checks everything. Until that is done, it keeps the parts it has.", why: "Raspberry Pi, Debian and GitHub see your internet address and what the kit downloads."})) send({action: "refresh"}); };
  $("share-forget").onclick = () => { asked = ""; send({action: "unshare"}); };
  $("update-check").onclick = async () => { if (await ask({title: "Look for updates?", yes: "Use the internet", once: "internet", why: "The kit works offline. This contacts Debian and Raspberry Pi, which see your internet address and which packages the kit asks for."})) send({action: "check"}); };
  $("update-go").onclick = async () => { if (await ask({title: "Install " + many(state.updates.count, "update") + "?", yes: "Install", about: "It downloads " + size(state.updates.size) + " and can take half an hour or more. Use steady power, not a battery that is running low. Pages, messages, and the hotspot may stop for a moment.",
    why: "The update servers see your internet address and what the kit downloads. An update can change how something works. The kit saves its settings first, but it cannot take system updates back."})) send({action: "update"}); };

  $("file-form").onsubmit = event => {
    event.preventDefault();
    const file = $("file-pick").files[0], sum = $("file-sum").value.trim();
    if (!file) return;
    if (!state.accepted.some(e => file.name.toLowerCase().endsWith(e))) return say("The kit accepts " + state.accepted.join(", ") + ".");
    if (sum && !/^[0-9a-f]{64}$/i.test(sum)) return say("A SHA-256 checksum has 64 letters and numbers.");
    if (file.size > state.largest) return say("That file is too large to upload. Put it on a USB drive instead.");
    const up = new XMLHttpRequest(); sending = true;
    up.open("POST", "/manager/mesh/care/upload"); up.setRequestHeader("X-Kit-Mesh-Request", "1"); up.setRequestHeader("X-File-Name", encodeURIComponent(file.name));
    up.upload.onprogress = e => { note = {text: "Uploading… " + Math.floor(e.loaded * 100 / e.total) + "%"}; draw(); };
    up.onloadend = async () => {
      sending = false; let answer = {}; try { answer = JSON.parse(up.responseText); } catch {}
      if (up.status !== 200) return say(answer.error || "The upload did not finish. Try again.");
      note = null; if (await send({action: "look", where: "upload", name: answer.name, sha256: sum})) $("file-form").reset();
    };
    up.send(file); say("Uploading…");
  };
  $("usb-look").onclick = () => send({action: "find", where: $("usb-drive").value});
  $("file-drop").onclick = () => send({action: "drop"});
  $("file-install").onsubmit = async event => {
    event.preventDefault(); const f = state.file;
    if (await ask({title: "Install " + f.name + "?", yes: "Install", about: "The kit saves its settings first. Do not unplug it until it is done.", why: f.ask ? "What is in this file gets full control of the kit: every message, key, and password on it. The kit cannot tell who made it. Install it only if you trust where it came from."
      : "The packages are genuine, but an update can change how something works, and the kit cannot take it back."})) { if (await send({action: "install", id: f.id, password: $("file-password").value})) $("file-password").value = ""; }
  };
  look(); (function again() { setTimeout(async () => { if (!sending) await look(); again(); }, state?.busy || going ? 2000 : 6000); })();
})();
