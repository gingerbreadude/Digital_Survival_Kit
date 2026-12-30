// The library keeps its own port, so its pages stay separate from the kit's controls.
const show = () => {
  const url = new URL(location.protocol + "//" + location.hostname + (location.protocol === "https:" ? ":8444" : ":8080") + "/"), wanted = location.hash.slice(1);
  document.getElementById("library").src = url.origin + (/^\/(?!\/)/.test(wanted) ? wanted : "/");
};
addEventListener("hashchange", show);
show();
