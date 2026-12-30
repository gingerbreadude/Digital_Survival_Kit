// The kit guide has a space for everyone and one for admins. Old links to a section that moved still lead there.
(() => {
  const note = document.getElementById("wiki-moved");
  const look = () => {
    const id = decodeURIComponent(location.hash.slice(1));
    note.hidden = !id || !!document.getElementById(id);
    if (note.hidden) return;
    const admin = document.body.dataset.space === "admin", link = document.createElement("a");
    link.href = (admin ? "/wiki/#" : "/manager/wiki/#") + encodeURIComponent(id);
    link.textContent = admin ? "Look in the guide for everyone →" : "Open it in the admin guide →";
    note.replaceChildren("That part is not in this guide. ", link);
  };
  addEventListener("hashchange", look); look();
})();
