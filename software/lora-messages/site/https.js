(() => {
  const $ = id => document.getElementById(id), day = seconds => new Date(seconds * 1000).toLocaleDateString([], {dateStyle: "long"});
  const say = text => { $("tls-said").textContent = text; $("tls-said").hidden = !text; if (text) $("tls-said").scrollIntoView({block: "nearest"}); };
  const ask = question => window.kitAsk ? kitAsk(question) : (say("The confirmation window did not load, so nothing was changed. Reload the page and try again."), Promise.resolve(false));
  let state = null, busy = false;
  async function send(body, done) {
    if (busy) return false;
    busy = true; say("Working…");
    try {
      const response = await fetch("/manager/mesh/https", {method: "POST", headers: {"Content-Type": "application/json", "X-Kit-Mesh-Request": "1"}, body: JSON.stringify(body), signal: AbortSignal.timeout(90000)});
      if (!response.ok) throw new Error((await response.json().catch(() => ({}))).error || "The kit could not do that.");
      say(done); return true;
    } catch (error) { say(error.name === "TimeoutError" || error instanceof TypeError ? "The connection closed while the certificate changed. Reload the page to see the result." : error.message); return false; }
    finally { busy = false; delete $("tls-mode").dataset.touched; delete $("tls-plain").dataset.touched; delete $("tls-name").dataset.touched; await look(); }
  }
  async function look() {
    try { state = await (await fetch("/trust/info.json", {cache: "no-store", signal: AbortSignal.timeout(6000)})).json(); } catch { if (!state) $("tls-now").textContent = "The HTTPS settings are not available right now."; return; }
    const given = state.given;
    $("tls-now").textContent = state.kind === "off" ? "HTTPS is off." : state.kind === "own" ? "On, with the kit’s own certificate. The kit renews it by itself. Address: https://" + state.host + "/" : "On at https://" + state.host + "/ with a certificate from " + given.maker + ", until " + day(state.expires) + ".";
    $("tls-note").textContent = state.prefer !== "given" || state.kind === "given" ? (given && state.kind === "given" && given.expires * 1000 < Date.now() + 21 * 864e5 ? "It ends soon and has not been renewed. Connect the kit to the network that delivers it, or add a new one below." : "")
      : !given ? "No outside certificate has been added yet, so the kit uses its own." : !given.fits ? "The outside certificate is for another name, so the kit uses its own." : "The outside certificate ended on " + day(given.expires) + ", so the kit uses its own. A new one takes over as soon as it arrives.";
    $("tls-note").hidden = !$("tls-note").textContent;
    if (!$("tls-mode").dataset.touched) for (const box of $("tls-mode").elements.mode) box.checked = box.value === state.prefer;
    for (const box of [...$("tls-plain").elements.plain, $("tls-plain").elements.private[0]]) box.disabled = state.kind === "off";
    if (!$("tls-plain").dataset.touched) { for (const name of ["plain", "private"]) for (const box of $("tls-plain").elements[name]) box.checked = box.value === (state[name] || {plain: "first", private: "https"}[name]); $("tls-warn").checked = state.warn !== false; $("tls-hotspot").checked = state.hotspot === "trust"; }
    if (!$("tls-name").dataset.touched) $("tls-host").value = state.name;
  }
  for (const id of ["tls-mode", "tls-plain", "tls-name"]) $(id).oninput = () => { $(id).dataset.touched = "1"; };
  const WHY = {
    own: "Browsers show a warning until each device installs the kit’s certificate. People who get used to clicking past warnings may miss a real attack, so ask them to install it.",
    given: "The kit shows this name to every device that connects, and public certificates are listed on the internet for anyone to search.",
    off: "Without encryption, others on the same network can read what people send, including access codes and your admin password. Alerts in browsers stop too. Private messages then need the admin sign-in instead of an access code.",
  };
  $("tls-mode").onsubmit = async event => {
    event.preventDefault();
    const mode = $("tls-mode").elements.mode.value;
    if (!mode || mode === state?.prefer) return say("Nothing to change.");
    if (await ask({title: {own: "Use the kit’s own certificate?", given: "Use a certificate from outside?", off: "Turn HTTPS off?"}[mode], yes: {own: "Use the kit’s own", given: "Use it", off: "Turn off"}[mode], why: WHY[mode]})) await send({action: mode}, mode === "off" ? "HTTPS is off. Use http:// addresses from now on." : "Saved.");
  };
  const DEFAULTS = {plain: "first", private: "https", warn: true, hotspot: "same"};
  $("tls-plain").onsubmit = async event => {
    event.preventDefault();
    const form = $("tls-plain").elements, now = Object.fromEntries(Object.keys(DEFAULTS).map(k => [k, state?.[k] ?? DEFAULTS[k]]));
    const rules = {plain: form.plain.value, private: form.private.value, warn: $("tls-warn").checked, hotspot: $("tls-hotspot").checked ? "trust" : "same"};
    const changed = Object.keys(rules).filter(k => rules[k] !== now[k]);
    if (!state || !changed.length) return say("Nothing to change.");
    const why = {plain: {first: "People who cannot use HTTPS may go on without it. Someone on the same network could then read or change the pages they see.",
        only: "Devices that cannot open the secure address are locked out. The kit’s own screen always works.",
        both: "Someone on the same network can read what people open and change it on the way, including downloads."},
      private: {https: "Anyone who signed in or entered a code over a plain link has to do it again over HTTPS.",
        admin: "Someone on the same network can read the admin password on the way and then control the kit.",
        codes: "Someone on the same network can read access codes, private messages, and the admin password on the way."},
      warn: {true: "People on a plain link will see that it is not encrypted.", false: "People will not notice that others on the network can read what they send."},
      hotspot: {trust: "Everyone who knows the hotspot’s password can record what others send on it, and pose as the kit.", same: "Devices on the hotspot follow the rules above."}};
    if (await ask({title: "Change the rules for plain links?", yes: "Save", why: changed.map(k => why[k][rules[k]]).join(" ")})) await send({action: "links", rules}, "Saved.");
  };
  $("tls-name").onsubmit = async event => {
    event.preventDefault();
    const name = $("tls-host").value.trim().toLowerCase();
    if (name === state?.name) return say("Nothing to change.");
    if (await ask({title: name ? "Name the kit " + name + "?" : "Remove the kit’s name?", about: "The radio page restarts, so anyone listening loses sound for a moment. On the kit’s hotspot, the name changes after the next restart.", yes: name ? "Use this name" : "Remove name",
      why: "The kit shows its name to every device that connects over HTTPS. Do not use a name that points to you if you want to stay anonymous. A certificate for the old name stops being used, and people may have to install the kit’s own certificate again."})) await send({action: "name", name}, "Saved.");
  };
  $("tls-files").onchange = async () => { try { $("tls-pem").value = (await Promise.all([...$("tls-files").files].slice(0, 6).map(f => f.size < 60000 ? f.text() : ""))).join("\n"); } catch { say("Those files could not be read."); } };
  $("tls-add").onsubmit = async event => {
    event.preventDefault();
    const pem = $("tls-pem").value, plain = location.protocol !== "https:" && !/^(localhost|127\.0\.0\.1)$/.test(location.hostname);
    if (!/BEGIN CERTIFICATE/.test(pem) || !/PRIVATE KEY/.test(pem)) return say("Add both the certificate and its private key.");
    if (!await ask({title: "Use this certificate?", yes: "Check and use", why: (plain ? "THIS PAGE IS NOT ENCRYPTED, so others on this network could copy the private key and pose as the kit. Use the kit’s own screen or its https:// address instead. " : "") + "Anyone who gets the private key can pose as the kit. " + WHY.given})) return;
    if (await send({action: "upload", pem, private: $("tls-private").checked}, "The certificate is saved.")) $("tls-add").reset();
  };
  $("tls-renew").onclick = async () => { if (await ask({title: "Make a new certificate for the kit?", yes: "Make a new one", why: "Devices that trust the old one will show warnings again until people install the new one. They should also remove the old one, because whoever copied its key could still pose as the kit."})) await send({action: "renew"}, "The kit has a new certificate of its own."); };
  look(); setInterval(() => { if (!busy) look(); }, 8000);
})();
