(() => {
  const $ = id => document.getElementById(id), look = window.kitLook;
  let kit = {default: {id: "kit"}, shared: []}, boss = false, draft = null, note = "";
  const say = text => { note = text; $("look-note").textContent = text; $("look-note").hidden = !text; if (text) $("look-note").scrollIntoView({block: "nearest"}); };
  const KIT = {bg: "#0b111a", panel: "#121b27", text: "#eef3f9", accent: "#4cc3ee", second: "#f0925a"};
  function picture(theme) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"); svg.setAttribute("viewBox", "0 0 120 54"); svg.setAttribute("aria-hidden", "true"); svg.setAttribute("preserveAspectRatio", "none");
    for (const [x, y, w, h, key] of [[0, 0, 120, 54, "bg"], [0, 0, 120, 4, "second"], [8, 12, 104, 34, "panel"], [15, 19, 52, 4, "text"], [15, 27, 36, 4, "text"], [82, 32, 24, 9, "accent"]]) { const box = document.createElementNS("http://www.w3.org/2000/svg", "rect"); for (const [k, v] of Object.entries({x, y, width: w, height: h, fill: theme[key]})) box.setAttribute(k, v); svg.append(box); }
    return svg;
  }
  function tile(name, theme, on, pick) {
    const box = document.createElement("button"), text = document.createElement("span"); box.type = "button"; text.textContent = name; box.setAttribute("aria-pressed", String(on)); box.append(picture(theme), text); box.onclick = pick; return box;
  }
  function choose(choice) { try { look.choose(choice); say(""); } catch { say("This browser could not keep the theme. Its storage may be full or turned off."); } draft = null; draw(); }
  const failed = error => say(error?.message && error.name === "Error" ? error.message : "The kit did not answer. Try again.");
  function draw() {
    const mine = look.mine(), names = {...Object.fromEntries(Object.entries(look.BUILT).map(([id, t]) => [id, t.name])), ...Object.fromEntries(kit.shared.map(t => [t.id, t.name]))};
    const std = kit.default.theme || look.BUILT[kit.default.id] || look.BUILT.kit;
    $("looks").replaceChildren(tile("Kit’s default (" + (names[kit.default.id] || "Kit look") + ")", std.bg ? std : KIT, !mine, () => choose(null)),
      ...Object.entries(look.BUILT).map(([id, theme]) => tile(theme.name, theme.bg ? theme : KIT, mine?.id === id, () => choose({id}))),
      ...kit.shared.map(theme => tile(theme.name, theme, mine?.shared === theme.id, async () => { try { const answer = await fetch("/mesh/look/" + theme.id + ".json"); if (!answer.ok) throw 0; choose({own: look.check(await answer.json()), shared: theme.id}); } catch (error) { failed(error); } })),
      ...(mine?.own && !mine.shared ? [tile(mine.own.name, mine.own, true, () => {})] : []));
    if (!draft) { const now = look.current(); draft = {...(now.bg ? now : {...KIT}), name: mine?.own ? now.name : "My theme"}; fill(); }
    $("boss").hidden = $("own-share").hidden = !boss;
    if (boss) {
      const options = Object.entries(names).map(([id, name]) => new Option(name, id)); $("boss-default").replaceChildren(...options); $("boss-default").value = kit.default.id;
      $("boss-list").replaceChildren(...kit.shared.map(theme => { const row = document.createElement("li"), text = document.createElement("div"), off = document.createElement("button"); text.textContent = theme.name; off.textContent = "Remove"; off.type = "button"; off.setAttribute("aria-label", "Remove " + theme.name); off.onclick = () => admin({action: "remove", id: theme.id}, "Removed. Devices that already use it keep it."); row.append(text, off); return row; }));
    }
  }
  function fill() {
    $("own-name").value = draft.name; for (const key of look.KEYS) $("own-" + key).value = draft[key];
    $("no-logo").hidden = !draft.logo; $("no-background").hidden = !draft.background; $("own-hard").textContent = look.hard(draft);
  }
  const preview = () => { look.show(draft); fill(); };
  async function admin(body, done) {
    try {
      const answer = await fetch("/manager/mesh/look", {method: "POST", headers: {"Content-Type": "application/json", "X-Kit-Mesh-Request": "1"}, body: JSON.stringify(body)});
      if (!answer.ok) throw new Error((await answer.json().catch(() => ({}))).error || "The kit could not do that.");
      say(done);
    } catch (error) { failed(error); }
    await load();
  }
  // Pictures are drawn again at a sensible size, which also drops where and when they were taken
  async function shrink(file, key) {
    const image = await createImageBitmap(file).catch(() => { throw new Error("This picture could not be opened. Use a PNG, JPEG, or WebP."); });
    let size = key === "logo" ? 480 : 1600;
    for (let turn = 0; turn < 6; turn++, size *= .75) {
      const scale = Math.min(1, size / Math.max(image.width, image.height)), canvas = document.createElement("canvas");
      canvas.width = Math.max(1, Math.round(image.width * scale)); canvas.height = Math.max(1, Math.round(image.height * scale)); canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
      const data = canvas.toDataURL(key === "logo" ? "image/png" : "image/jpeg", .8);
      if (data.length <= look.LIMIT[key]) return data;
    }
    throw new Error("This picture is too large.");
  }
  for (const key of look.KEYS) $("own-" + key).oninput = event => { draft[key] = event.target.value; preview(); };
  $("own-name").oninput = event => { draft.name = event.target.value; };
  for (const key of ["logo", "background"]) {
    $("own-" + key).onchange = async event => { const file = event.target.files[0]; if (!file) return; try { draft[key] = await shrink(file, key); say(""); preview(); } catch (error) { failed(error); } event.target.value = ""; };
    $("no-" + key).onclick = () => { delete draft[key]; preview(); };
  }
  $("look-open").onchange = async event => {
    const file = event.target.files[0]; if (!file) return;
    try { if (file.size > 900000) throw new Error("This file is too large for a kit theme."); let data; try { data = JSON.parse(await file.text()); } catch { throw new Error("This is not a kit theme."); } draft = look.check(data); preview(); say("This is a preview. Select Use this theme to keep it."); $("own").scrollIntoView({block: "center"}); } catch (error) { failed(error); }
    event.target.value = "";
  };
  $("own").onsubmit = event => { event.preventDefault(); try { const own = look.check(draft); choose({own}); if (!note) say(look.hard(own) || "Your theme is on."); } catch (error) { failed(error); } };
  $("own-save").onclick = () => { try { const own = look.check(draft), link = document.createElement("a"); link.href = URL.createObjectURL(new Blob([JSON.stringify({kit_theme: 1, ...own}, null, 1)], {type: "application/json"})); link.download = (own.name.replace(/[^a-z0-9]+/gi, "-").replace(/^-|-$/g, "").toLowerCase() || "my-theme") + ".kit-theme.json"; link.click(); setTimeout(() => URL.revokeObjectURL(link.href), 5000); } catch (error) { failed(error); } };
  $("own-share").onclick = () => { try { admin({action: "share", theme: look.check(draft)}, "Shared. Everyone can choose it now."); } catch (error) { failed(error); } };
  $("boss-default").onchange = event => admin({action: "default", id: event.target.value}, "Saved. This is the default now.");
  async function load() {
    try { kit = await look.fresh(); } catch {}
    try { const answer = await fetch("/manager/mesh/look.json", {cache: "no-store"}); boss = answer.ok && (await answer.json()).admin === true; } catch { boss = false; }
    draw();
  }
  draw(); load();
})();
