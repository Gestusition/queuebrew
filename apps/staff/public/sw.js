self.addEventListener("push", (event) => {
  let payload = { title: "QueueBrew", body: "Check the cafeteria wait estimate." };
  try {
    const data = event.data?.json();
    if (typeof data?.title === "string" && typeof data.body === "string") payload = data;
  } catch {
    // A malformed payload can still show the standard alert.
  }
  event.waitUntil(self.registration.showNotification(payload.title, {
    body: payload.body,
    icon: "/icon.svg",
    tag: "queuebrew-long-wait",
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const existing = windows.find((client) => client.url.startsWith(self.registration.scope));
    if (existing) return existing.focus();
    return self.clients.openWindow(self.registration.scope);
  })());
});
