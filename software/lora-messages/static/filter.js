// A search box above every list of radios or files that is long enough to need one. Admin page only. Shares $, admin and element with mesh.js.
if (admin) (() => {
  const LISTS = {links:"Search connections", "bt-found":"Search found radios", "manage-pick":"Search radios to manage", "fw-list":"Search firmware", "flash-copies":"Search saved copies by radio, kind or date", "ask-radios":"Search radios to ask", "move-radios":"Search radios to move"}, FROM = 4;
  for (const [id, label] of Object.entries(LISTS)) {
    const list = $(id);
    if (!list) continue;
    const box = element("input", undefined, "list-find"), none = element("p", "Nothing in this list matches.", "muted");
    box.type = "search"; box.placeholder = label; box.setAttribute("aria-label", label); box.autocomplete = "off"; box.spellcheck = false; box.maxLength = 40; none.setAttribute("role", "status"); none.hidden = true;
    list.before(box); list.after(none);
    const sift = () => {
      const items = [...list.children], words = box.value.toLowerCase().split(/\s+/).filter(Boolean);
      box.hidden = list.hidden || items.length < FROM;
      if (box.hidden) box.value = "";
      let shown = 0;
      for (const item of items) {
        const text = (item.textContent + " " + (item.dataset.find || "")).toLowerCase(), hit = box.hidden || words.every(w => text.includes(w));
        item.classList.toggle("list-miss", !hit); shown += hit;
      }
      none.hidden = box.hidden || shown > 0;
    };
    box.oninput = sift;
    box.onkeydown = event => { if (event.key === "Enter") event.preventDefault(); if (event.key === "Escape") { box.value = ""; sift(); } };
    new MutationObserver(sift).observe(list, {childList:true, attributes:true, attributeFilter:["hidden"]});
    sift();
  }
})();
