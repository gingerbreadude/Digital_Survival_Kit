(() => {
  const box = document.getElementById("kits-list"), el = (tag, text = "") => { const item = document.createElement(tag); item.textContent = text; return item; };
  async function look() {
    try {
      const answer = await fetch("/mesh/kits.json", {cache: "no-store"});
      if (!answer.ok) throw 0;
      const {on, kits, now} = await answer.json(), list = el("ul");
      if (!on || !kits.length) return box.replaceChildren(el("p", on ? "This kit is linked, but no other kit has been in reach yet." : "This kit is not linked to other kits. An admin can link kits that share a network, for example an OpenMANET mesh."));
      list.className = "care-list";
      for (const kit of kits.sort((a, b) => b.here - a.here || a.name.localeCompare(b.name))) {
        const item = el("li"), about = el("div"), minutes = Math.max(1, Math.round((now - kit.last) / 60));
        about.append(el("strong", kit.name), el("span", " · " + (kit.here ? "in reach" : "last reached " + (minutes < 120 ? minutes + " min" : Math.round(minutes / 60) + " h") + " ago")));
        item.append(about);
        if (kit.here && kit.url) { const open = el("a", "Open this kit"); open.href = kit.url; item.append(open); } else if (kit.here) item.append(el("span", "Its pages are closed on this network"));
        list.append(item);
      }
      box.replaceChildren(list, el("p", "Messages written in “Between kits” on the Messages page reach the people on all of them."));
    } catch { if (box.textContent === "Loading…") box.textContent = "The list could not load. Reload this page."; }
  }
  look(); setInterval(() => { if (!document.hidden) look(); }, 10000);
})();
