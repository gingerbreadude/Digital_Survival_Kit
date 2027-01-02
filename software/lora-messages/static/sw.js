// Lets phones show message alerts from the Messages page, and opens that page when one is tapped.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", event => event.waitUntil(self.clients.claim()));
self.addEventListener("notificationclick", event => {
  event.notification.close();
  event.waitUntil((async () => {
    if (event.notification.tag === "kit-seen") return self.clients.openWindow("/mesh/radios/");
    const open = await self.clients.matchAll({type:"window", includeUncontrolled:true});
    const page = open.find(c => new URL(c.url).pathname.endsWith("/mesh/"));
    return page ? page.focus() : self.clients.openWindow("/mesh/");
  })());
});
