const radio = new URL(location.href);
radio.port = "8092";
radio.pathname = "/";
radio.search = "";
radio.hash = "admin-note";
document.querySelector("#radio-admin").href = radio.href;
const form = document.querySelector("#library-download");
const message = document.querySelector("#library-message");
const status = document.querySelector("#library-status");
form.onsubmit = async event => {
  event.preventDefault();
  const button = form.querySelector("button");
  button.disabled = true;
  try {
    const response = await fetch("library/download", {
      method:"POST", headers:{"X-Kit-Library-Update":"1"}, body:new URLSearchParams(new FormData(form))
    });
    message.textContent = await response.text();
  } catch {
    message.textContent = "Could not reach the library manager.";
  } finally {
    button.disabled = false;
  }
};
async function refresh() {
  try {
    const response = await fetch("library/download-status", {cache:"no-store", signal:AbortSignal.timeout(4000)});
    if (!response.ok) throw new Error();
    const data = await response.json();
    status.textContent = data.state + " · " + data.detail + (data.bytes ? " · " + (data.bytes / 1e9).toFixed(2) + " GB downloaded" : "");
  } catch {
    status.textContent = "Library download status unavailable.";
  } finally {
    setTimeout(refresh, 3000);
  }
}
refresh();

const category = form.elements.category;
const filename = form.elements.filename;
const browse = document.querySelector("#browse-library");
const filter = document.querySelector("#library-filter");
const results = document.querySelector("#library-results");
const catalogMessage = document.querySelector("#catalog-message");
let catalogEntries = [];
let installed = new Set();
function renderCatalog() {
  const query = filter.value.trim().toLowerCase();
  const matches = catalogEntries.filter(name => name.toLowerCase().includes(query));
  results.replaceChildren();
  for (const name of matches.slice(0,150)) {
    const row = document.createElement("li");
    const choose = document.createElement("button");
    choose.type = "button";
    choose.textContent = name + (installed.has(name) ? " · Installed" : "");
    choose.disabled = installed.has(name);
    choose.onclick = () => {
      filename.value = name;
      message.textContent = "Selected " + name + ". Select Download to save it on the kit.";
      form.scrollIntoView({block:"center",behavior:"smooth"});
    };
    row.append(choose);
    results.append(row);
  }
  catalogMessage.textContent = matches.length + " archives match" +
    (matches.length > 150 ? ". Showing the first 150. Narrow your search." : ".");
}
browse.onclick = async () => {
  browse.disabled = true;
  catalogMessage.textContent = "Loading the Kiwix catalog through the kit…";
  try {
    const response = await fetch("library/catalog?category=" + encodeURIComponent(category.value), {signal:AbortSignal.timeout(35000)});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error);
    catalogEntries = data.entries;
    installed = new Set(data.installed);
    renderCatalog();
  } catch (error) {
    catalogMessage.textContent = error.message || "The catalog could not be reached.";
  } finally { browse.disabled = false; }
};
filter.oninput = renderCatalog;
async function loadCategories() {
  try {
    const response = await fetch("library/catalog", {signal:AbortSignal.timeout(35000)});
    if (!response.ok) return;
    const data = await response.json();
    const list = document.querySelector("#library-categories");
    for (const name of data.entries) list.append(new Option(name,name));
  } catch {}
}
loadCategories();

