// Accounts & sign-ins
(() => {
  const $ = id => document.getElementById(id), el = (tag, text, kind) => { const e = document.createElement(tag); if (text !== undefined) e.textContent = text; if (kind) e.className = kind; return e; };
  const when = at => new Date(at * 1000).toLocaleString([], {month:"short", day:"numeric", hour:"numeric", minute:"2-digit"});
  const TYPE = {owner:"Owner", admin:"Admin", basic:"Basic"};
  let data = null, drawn = {};
  const say = text => { $("said").hidden = !text; $("said").textContent = text; };
  async function talk(path, body) {
    const answer = await fetch("/manager/sign-in/" + path, body ? {method:"POST", headers:{"Content-Type":"application/json", "X-Kit-Request":"1"}, body:JSON.stringify(body)} : {});
    const found = await answer.json().catch(() => ({}));
    if (!answer.ok) throw new Error(found.error || "The kit did not answer. Try again.");
    return found;
  }
  const names = rights => rights.map(key => data.areas[key]).join(", ");
  const does = p => p.kind === "basic" ? "Basic account. It manages nothing." : p.all ? "Admin for everything except accounts." : "Admin for: " + names(p.rights) + ".";
  function drawMe() {
    const kind = data.owner ? "owner" : data.admin ? "admin" : "basic";
    $("me-about").textContent = "You are signed in as " + data.me + ". " + (data.owner ? "You are the kit’s owner: you can do everything, and change or undo what any admin set. Your password is changed at the kit’s own keyboard."
      : data.admin ? "Admin for: " + names(data.rights) + ". The kit’s owner can change that." : "This is a basic account. It can use the controls that are kept for accounts. The kit’s owner can let it manage parts of the kit.");
    $("me-about").dataset.kind = TYPE[kind]; $("own").hidden = data.owner; $("people-box").hidden = !data.people; $("person").hidden = !data.owner; $("controls-box").hidden = !data.controls.length;
    for (const box of document.querySelectorAll("[data-log]")) box.hidden = !data.sees;
    $("devices-title").textContent = data.sees ? "Signed-in devices" : "Where you are signed in";
  }
  function drawControls() {
    $("controls-about").textContent = "These start open to everyone. " + (data.owner ? "Admins can change the ones they manage. What you choose here counts over theirs, and you can keep them from changing it." : "You can change them here unless the kit’s owner decided.");
    $("controls").replaceChildren(...data.controls.map(c => {
      const row = el("li"), words = el("div"), pick = el("select"), keep = el("input"), hold = el("label", undefined, "tick");
      for (const value of ["everyone", "accounts", "admins", "off"].filter(v => v in c.levels)) { const o = el("option", c.levels[value]); o.value = value; pick.append(o); }
      pick.value = c.level; pick.disabled = keep.disabled = !c.can; pick.setAttribute("aria-label", c.name);
      keep.type = "checkbox"; keep.checked = Boolean(c.held); hold.append(keep, el("span", "Only I can change this"));
      words.append(el("strong", c.name), el("div", c.held ? "Decided by the kit’s owner." : c.by ? "Set by " + c.by + ", " + when(c.at) + "." : "Nobody changed this yet.", "muted"));
      const save = async () => { try { if (await window.kitControl(c.app, pick.value, keep.checked)) say("Saved."); } catch (error) { say(error.message); } drawn.controls = ""; await load(); };
      pick.onchange = save; keep.onchange = save;
      const over = data.overrides.find(o => o.apps.includes(c.app)), mine = over?.mine && over.app === c.app, critical = el("button", mine ? "End override" : "Critical use…"); critical.type = "button";
      if (over) words.append(el("div", over.app === c.app ? (over.mine ? "You are" : over.by + " is") + " holding this for a critical service." : "Closed while " + (over.mine ? "you hold" : over.by + " holds") + " the receiver for something else.", "sign-over"));
      critical.onclick = async () => { try { if (mine) { await window.kitOverrideEnd(c.app); say("The override has ended."); } else if (await window.kitOverride(c.app)) say("The override is on. Every page reminds you until it ends."); } catch (error) { say(error.message); } drawn.controls = ""; await load(); };
      row.append(words, pick, ...(data.owner ? [hold] : []), critical); return row;
    }));
  }
  async function act(body, done) { try { await talk("act", body); say(done); await load(); } catch (error) { say(error.message); } }
  const changed = (name, value) => { const text = JSON.stringify(value); if (drawn[name] === text) return false; drawn[name] = text; return true; };
  function item(main, more, text, run) {
    const row = el("li"), words = el("div"), button = el("button", text); button.type = "button"; button.onclick = run;
    words.append(el("strong", main), el("div", more, "muted")); row.append(words); if (text) row.append(button); return row;
  }
  function draw() {
    if (changed("me", [data.me, data.owner, data.admin, data.rights, data.sees])) drawMe();
    if (changed("controls", [data.controls, data.owner, data.overrides.map(o => [o.app, o.by])])) drawControls();
    if (data.sees) if (changed("locked", [data.locked, Math.floor(data.now / 60)])) $("locked").replaceChildren(...(data.locked.length ? data.locked.map(d => item(d.client + (d.device ? " · " + d.device : ""),
      d.kind + ". " + (d.held ? "Locked out " + d.times + " times. Stays locked out until you allow it." : "Can try again at " + when(d.until) + "."), "Allow", async () => {
        if (!await window.kitAsk({title:"Allow " + d.client + " again?", about:"It can try codes again right away. It still needs a correct one.", why:"This device entered many wrong codes. Allow it only if you know who uses it. If not, someone may be guessing your codes.", yes:"Allow"})) return;
        act({do:"allow", value:d.client}, d.client + " can try again.");
      })) : [el("li", "No device is locked out.")]));
    if (data.people && changed("people", [data.people, data.main, data.me, data.owner])) {
      $("people").replaceChildren(...data.main.map(name => item(name + (name === data.me ? " (you)" : ""), "The kit’s owner. Manages everything, and the other accounts.", "", null)),
        ...data.people.map(p => {
          const row = item(p.name + (p.name === data.me ? " (you)" : ""), does(p) + " Added by " + p.by + ", " + when(p.added) + ". " + (p.last ? "Last signed in " + when(p.last) + "." : "Has not signed in yet."), data.owner ? "Remove" : "", async () => {
            if (!await window.kitAsk({title:"Remove " + p.name + "?", about:"Every device signed in as " + p.name + " is signed out at once.", why:"They can no longer sign in. Channels kept with the account close too. Access codes that they know keep working, so change those too if you no longer trust them.", yes:"Remove"})) return;
            act({do:"remove", name:p.name}, p.name + " is removed.");
          });
          if (data.owner) { const again = el("button", "New password"); again.type = "button"; again.onclick = () => edit(p, "reset"); const may = el("button", "Change access"); may.type = "button"; may.onclick = () => edit(p, "rights"); row.lastChild.before(may, again); }
          return row;
        }));
    }
    if (data.sees && changed("minutes", data.minutes)) $("minutes").value = data.minutes;
    if (changed("devices", data.devices)) $("devices").replaceChildren(...data.devices.map(d => item(d.device + (d.me ? " (this device)" : ""), d.name + " at " + d.client + ". Last used " + when(d.last) + "." + (d.keep ? "" : " Ends when its browser closes."), d.me || !d.can ? "" : "Sign out", () => act({do:"out", value:d.id}, "That device is signed out."))));
    $("all-out").hidden = data.devices.filter(d => !d.me && d.can).length === 0;
  }
  async function load() { data = await talk("state.json"); draw(); }
  // One form for three jobs: a new account, what an account may do, or its password
  let editing = null;
  const kind = () => document.querySelector("input[name=kind]:checked").value, ticks = () => [...document.querySelectorAll("input[name=right]")];
  function showRights() {
    $("person-rights").hidden = kind() !== "admin" || editing?.job === "reset";
    for (const box of ticks()) box.disabled = $("right-all").checked;
  }
  function edit(person, job) {
    editing = person && {name: person.name, job};
    $("person-name").value = person ? person.name : ""; $("person-name").disabled = Boolean(person); $("person-password").value = ""; $("person-stop").hidden = !person;
    $("person-pass").hidden = job === "rights"; $("person-password").required = job !== "rights";
    document.querySelector(`input[name=kind][value=${person ? person.kind : "basic"}]`).checked = true; $("right-all").checked = Boolean(person?.all);
    for (const box of ticks()) box.checked = Boolean(person && !person.all && person.rights.includes(box.value));
    $("person").querySelector("fieldset").hidden = job === "reset"; showRights();
    $("person-title").textContent = !person ? "Add an account" : job === "rights" ? "What " + person.name + " may do" : "New password for " + person.name;
    $("person-go").textContent = !person ? "Add account" : job === "rights" ? "Save access" : "Save new password";
    if (person) { $("person-title").scrollIntoView({block:"center"}); (job === "rights" ? document.querySelector("input[name=kind]:checked") : $("person-password")).focus(); }
  }
  for (const box of document.querySelectorAll("input[name=kind], #right-all")) box.onchange = showRights;
  $("person-stop").onclick = () => edit(null);
  $("person").onsubmit = async event => {
    event.preventDefault(); const name = $("person-name").value.trim(), password = $("person-password").value, job = editing?.job || "person", type = kind();
    const rights = type === "basic" ? [] : $("right-all").checked ? "*" : ticks().filter(box => box.checked).map(box => box.value);
    if (job !== "reset" && type === "admin" && !rights.length) return say("Choose at least one thing that this admin may manage.");
    const strong = rights === "*" || rights.includes("network") || rights.includes("care"), list = rights === "*" ? "everything except accounts" : type === "admin" ? names(rights) : "";
    const risk = type === "basic" ? "They can use every control that is kept for accounts. They cannot change how the kit is set up." : strong ? "With this access, someone could take over the whole kit: read every message and code, change its network, or install software. Choose it only for people you trust with all of that." : "They can change these parts of the kit for everyone: " + list + ".";
    if (!await window.kitAsk(job === "reset" ? {title:"Set a new password for " + name + "?", about:"Tell " + name + " the new password in person. They can change it here.", why:"Every device signed in as " + name + " is signed out.", yes:"Save"}
      : job === "rights" ? {title:"Change what " + name + " may do?", about:type === "basic" ? name + " becomes a basic account." : name + " manages: " + list + ".", why:risk + " This counts at once, also where they are signed in now.", yes:"Save"}
      : {title:"Add " + name + " as " + (type === "admin" ? "an admin?" : "a basic account?"), about:"Tell them the password in person. They can change it here.", why:risk, yes:"Add"})) return;
    try { await talk("act", {do:job, name, password, kind:type, rights}); edit(null); say(job === "reset" ? "The new password is saved." : job === "rights" ? "Saved." : name + " can sign in now."); await load(); } catch (error) { say(error.message); }
  };
  $("own").onsubmit = async event => {
    event.preventDefault();
    try { await talk("act", {do:"own", old:$("own-old").value, password:$("own-new").value}); $("own").reset(); say("Your password is changed. Your other devices are signed out."); } catch (error) { say(error.message); }
  };
  $("stay").onsubmit = async event => {
    event.preventDefault(); const value = Number($("minutes").value);
    if (value > 1440 && value > data.minutes && !await window.kitAsk({title:"Stay signed in longer?", about:"Devices stay signed in for up to " + $("minutes").selectedOptions[0].textContent + " without use.", why:"Anyone who picks up a signed-in phone or laptop can manage the kit until then.", yes:"Save"})) return;
    act({do:"stay", value}, "Saved.");
  };
  $("all-out").onclick = () => act({do:"others"}, "Every other device is signed out.");
  (async function tick() { if (!document.hidden) try { await load(); } catch (error) { say(error.message); } setTimeout(tick, 10000); })();
})();
