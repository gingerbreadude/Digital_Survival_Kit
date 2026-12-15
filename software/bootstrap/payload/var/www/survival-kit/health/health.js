const board = document.querySelector("#checks");
const freshness = document.querySelector("#freshness");
const radio = new URL(location.href);
radio.port = "8092";
radio.pathname = "/";
radio.hash = "channel-shortcuts";
document.querySelector("#weather").href = radio.href;
const size = bytes => (bytes / 1073741824).toFixed(1) + " GiB";
const date = value => value ? new Date(value * 1000).toLocaleString() : "Unavailable";
function card(name, value, detail, ok) {
  const section = document.createElement("section");
  section.className = "panel";
  const heading = document.createElement("h2");
  heading.textContent = name;
  const badge = document.createElement("strong");
  badge.className = ok ? "good" : "warn";
  badge.textContent = value;
  const description = document.createElement("p");
  description.className = "muted";
  description.textContent = detail;
  section.append(heading,badge,description);
  return section;
}
async function refresh() {
  try {
    const response = await fetch("status.json", {cache:"no-store", signal:AbortSignal.timeout(4000)});
    if (!response.ok) throw new Error();
    const d = await response.json();
    const serverTime = Date.parse(response.headers.get("Date")) / 1000;
    if (!Number.isFinite(serverTime) || Math.abs(serverTime - d.sample) > 20) throw new Error();
    const gps = d.fix_age !== null && d.fix_age < 10;
    board.replaceChildren(
      card("GPS",gps ? "Live fix" : "No fresh fix",gps ? d.fix_age.toFixed(1) + " seconds old" : "Check receiver and antenna.",gps),
      card("Time",d.clock ?? "Unsynchronized",d.clock === "PPS" ? "Receiver pulse selected" : "Selected system clock reference",d.clock === "PPS"),
      card("Radio",d.radio ? "Available" : "Unavailable",d.radio ? "SDR service is responding." : "SDR service did not respond.",d.radio),
      card("Storage",size(d.free) + " free",size(d.total) + " total on kit storage",d.free > 10 * 1073741824),
      card("Local maps",d.local_area ?? "World overview",d.area_count + " saved areas · Selection follows the default area or current GPS location",Boolean(d.local_area)),
      card("World map",d.world ? "Installed" : "Pending",
        d.world ? "Published " + date(d.world) : "The worldwide archive will appear after verification.",Boolean(d.world)),
      card("Offline library",d.library ?? "Unavailable",d.library_download ? "Most recent managed download " + date(d.library_download) : "No managed archive download recorded.",Boolean(d.library))
    );
    freshness.textContent = "Live · " + new Date().toLocaleTimeString();
  } catch {
    freshness.textContent = "Health data unavailable";
    board.replaceChildren();
  } finally {
    setTimeout(refresh, 4000);
  }
}
refresh();
