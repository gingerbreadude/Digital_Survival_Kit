// Someone came over a plain link. Find out if the secure address works on this device, then go there. Otherwise explain and let the person choose.
(async () => {
  const $ = id => document.getElementById(id), raw = location.search.startsWith("?to=") ? location.search.slice(4) : "/";
  let to = "/";                                                                // Only a page of this kit
  try { const url = new URL(raw, location.origin); if (/^\/(?![\/\\])/.test(raw) && url.origin === location.origin && !url.pathname.startsWith("/secure")) to = url.pathname + url.search; } catch {}
  if (location.protocol === "https:") return location.replace(to);
  const get = async path => { const r = await fetch(path, {cache: "no-store"}); if (!r.ok) throw 0; return r.json(); };
  let info = {kind: "off"}, link = {link: "plain", plain: "first"};
  try { [info, link] = await Promise.all([get("/trust/info.json"), get("/secure/link.json")]); } catch {}
  if (info.kind === "off" || link.link === "here") return location.replace(to);
  const here = "https://" + location.hostname, named = info.host ? "https://" + info.host : here;
  const tries = info.kind === "given" ? [named] : [...new Set([here, named])];
  // An answer means that the name resolves and this browser trusts the certificate
  const works = async base => { try { await fetch(base + "/secure/link.json", {mode: "no-cors", cache: "no-store", signal: AbortSignal.timeout(5000)}); return true; } catch { return false; } };
  for (const base of tries) if (await works(base)) return location.replace(base + to);
  const own = info.kind === "own", ended = own && info.prefer === "given" && info.given;
  $("go-title").textContent = "Use the secure address";
  $("go-text").textContent = "The link you used is not encrypted. Others on this network could read or change what you see and send.";
  $("go-why").textContent = ended ? (info.given.expires * 1000 < Date.now() ? "The kit’s outside certificate has ended and has not been renewed, so the kit uses its own until a new one arrives." : "The kit’s outside certificate does not fit its name, so the kit uses its own.")
    : own ? "The kit uses a certificate it made itself." : "This device could not open " + info.host + ". It may not find that name on this network, or its clock may be wrong.";
  $("go-secure").href = (own ? here : named) + to;
  $("go-own").hidden = !own;
  if (!own && here !== named) { $("go-other").href = here + to; $("go-other-row").hidden = false; }
  $("go-choices").hidden = false;
  $("go-plain-box").hidden = link.plain === "only" || link.private === "https" && /^\/(login|manager)(\/|$)/.test(to);
  $("go-closed").hidden = link.private !== "https";
  $("go-plain").onclick = () => { document.cookie = "kit_plain=1; path=/; SameSite=Lax"; location.replace(to); };
})();
