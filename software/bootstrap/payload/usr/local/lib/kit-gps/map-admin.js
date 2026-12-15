const form = document.querySelector("#update");
const status = document.querySelector("#status");
const message = document.querySelector("#message");
form.onsubmit = async event => {
  event.preventDefault();
  const button = form.querySelector("button");
  button.disabled = true;
  try {
    const response = await fetch("update", {method:"POST", headers:{"X-Kit-Map-Update":"1"}, body:new URLSearchParams(new FormData(form))});
    message.textContent = response.ok ? "Update started." : "Update rejected (" + response.status + "). Check the current job and build date.";
  } catch {
    message.textContent = "The update service could not be reached.";
  } finally {
    button.disabled = false;
  }
};
async function refresh() {
  try {
    const response = await fetch("status", {cache:"no-store",signal:AbortSignal.timeout(4000)});
    if (!response.ok) throw new Error();
    const data = await response.json();
    status.textContent = data.state + " · " + data.detail + (data.downloaded ? " · " + (data.downloaded / 1e9).toFixed(2) + " GB downloaded" : "");
  } catch {
    status.textContent = "Update status unavailable.";
  } finally {
    setTimeout(refresh, 3000);
  }
}
refresh();
