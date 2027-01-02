(async () => {
  const $ = id => document.getElementById(id);
  let info = {kind: "off"};
  try { const response = await fetch("/trust/info.json", {cache: "no-store"}); if (response.ok) info = await response.json(); } catch {}
  $("trust-now").textContent = info.kind === "own" ? "The kit uses a certificate it made itself, so it works without internet. Browsers warn about it until you install it once."
    : info.kind === "given" ? "Nothing to install. Your device already trusts the kit at its secure address." : "HTTPS is turned off on this kit, so links to it are not encrypted.";
  $("trust-own").hidden = info.kind !== "own";
  $("trust-print").textContent = info.print || "";
  const host = info.kind === "own" && (info.names.includes(location.hostname) || /^[\d.]+$/.test(location.hostname)) ? location.hostname : info.host;
  $("trust-go").href = "https://" + host + "/";
  if (info.kind === "given") { const link = document.createElement("a"); link.href = "https://" + info.host + "/"; link.textContent = " Open it →"; $("trust-now").append(link); }
})();
