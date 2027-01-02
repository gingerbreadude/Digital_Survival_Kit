(async () => {
  const $ = id => document.getElementById(id), about = {tv: ["TV", "/tv/", "is"], video: ["Videos", "/videos/", "are"], sdr: ["The radio receiver", "/radio/", "is"]}[new URLSearchParams(location.search).get("off")];
  async function look() {
    try {
      const state = await (await fetch("/power/state.json", {cache: "no-store"})).json(), key = new URLSearchParams(location.search).get("off");
      const off = about && state.on && state.choices[key];
      $("low-title").textContent = !about ? "Low power mode is " + (state.on ? "on" : "off") : about[0] + " " + about[2] + (off ? " off to save power" : " available again");
      $("low-text").textContent = state.on ? "The kit is in low power mode, so its battery lasts longer." : "The kit runs normally.";
      $("low-back").hidden = !about || off; if (about) $("low-page").href = about[1];
    } catch {}
  }
  look(); setInterval(look, 10000);
})();
