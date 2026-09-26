import { readdirSync } from "node:fs";
import { resolve } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const apiURL = "http://127.0.0.1:18080";
const sensorHeaders = { Authorization: "Bearer e2e-sensor-key" };
const staffHeaders = { Authorization: "Bearer e2e-staff-key" };
const coveredRoutes = [
  "GET /api/health",
  "GET /health",
  "GET /api/predict",
  "GET /predict",
  "GET /api/plan",
  "GET /plan",
  "GET /api/arena.csv",
  "GET /arena.csv",
  "GET /api/dashboard",
  "POST /api/observations",
  "GET /api/push/config",
  "POST /api/tickets/{ticket_id}/subscription",
  "POST /api/tickets",
  "GET /api/tickets/queue",
  "POST /api/tickets/next",
  "GET /api/tickets/{ticket_id}",
  "POST /api/tickets/{ticket_id}/cancel",
  "POST /api/tickets/{ticket_id}/complete",
].sort();
const coveredPages = ["/", "/staff", "/ticket"];

function discoverPages(directory: string, segments: string[] = []): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    if (entry.isFile() && entry.name === "page.tsx") return [`/${segments.join("/")}`];
    if (!entry.isDirectory() || entry.name.startsWith("@")) return [];
    const next = entry.name.startsWith("(") && entry.name.endsWith(")") ? segments : [...segments, entry.name];
    return discoverPages(resolve(directory, entry.name), next);
  });
}

test.describe.serial("live cafeteria journey", () => {
  test("every API route has an initial-state contract", async ({ request }) => {
    const schemaResponse = await request.get(`${apiURL}/openapi.json`);
    expect(schemaResponse.status()).toBe(200);
    const schema = await schemaResponse.json();
    const declaredRoutes = Object.entries(schema.paths as Record<string, Record<string, unknown>>)
      .flatMap(([path, methods]) => Object.keys(methods).map((method) => `${method.toUpperCase()} ${path}`))
      .sort();
    expect(declaredRoutes, "Add a behavior check and update coveredRoutes when an API route changes.").toEqual(coveredRoutes);

    const health = await request.get(`${apiURL}/api/health`);
    expect(health.status()).toBe(200);
    expect(await health.json()).toEqual({ status: "ok" });
    const modelHealth = await request.get(`${apiURL}/health`);
    expect(modelHealth.status()).toBe(200);
    expect(await modelHealth.json()).toMatchObject({ ready: false, samples: 0 });

    const dashboard = await request.get(`${apiURL}/api/dashboard`);
    expect(dashboard.status()).toBe(200);
    expect(await dashboard.json()).toMatchObject({ hasData: false, waitingTickets: 0 });
    for (const path of ["/api/plan", "/plan"]) {
      const response = await request.get(`${apiURL}${path}`);
      expect(response.status()).toBe(200);
      expect(await response.json()).toMatchObject({ status: "needs-arrival-data", hours: [], shifts: [] });
    }
    for (const path of ["/api/predict", "/predict"]) {
      const response = await request.get(`${apiURL}${path}?occupancy=0&hour=12`);
      expect(response.status()).toBe(503);
      expect(await response.text()).toContain("Arrival and service readings are required");
    }
    const invalidPrediction = await request.get(`${apiURL}/api/predict?occupancy=-1&hour=25`);
    expect(invalidPrediction.status()).toBe(400);
    for (const path of ["/api/arena.csv", "/arena.csv"]) {
      const response = await request.get(`${apiURL}${path}`);
      expect(response.status()).toBe(200);
      expect(response.headers()["content-type"]).toContain("text/csv");
      expect(await response.text()).toContain("hour,arrival_rate_per_hour,mean_service_seconds");
    }

    const pushConfig = await request.get(`${apiURL}/api/push/config`);
    expect(pushConfig.status()).toBe(200);
    expect(await pushConfig.json()).toEqual({ enabled: false, publicKey: "" });
    const disabledSubscription = await request.post(`${apiURL}/api/tickets/${crypto.randomUUID()}/subscription`, {
      data: { endpoint: "https://fcm.googleapis.com/fcm/send/example", keys: { p256dh: "a".repeat(40), auth: "b".repeat(16) } },
    });
    expect(disabledSubscription.status()).toBe(503);

    expect((await request.get(`${apiURL}/api/tickets/queue`)).status()).toBe(401);
    const staffQueue = await request.get(`${apiURL}/api/tickets/queue`, { headers: staffHeaders });
    expect(staffQueue.status()).toBe(200);
    expect(await staffQueue.json()).toEqual({ tickets: [] });
    expect((await request.post(`${apiURL}/api/tickets/next`, { headers: staffHeaders })).status()).toBe(404);
    expect((await request.get(`${apiURL}/api/tickets/not-a-ticket`)).status()).toBe(404);
    expect((await request.post(`${apiURL}/api/tickets/not-a-ticket/cancel`)).status()).toBe(404);
    expect((await request.post(`${apiURL}/api/tickets/not-a-ticket/complete`, { headers: staffHeaders })).status()).toBe(404);
    expect((await request.post(`${apiURL}/api/tickets`, { data: { menuCategory: "invalid" } })).status()).toBe(400);
  });

  test("dashboard navigation and demo mode stay separate from live data", async ({ browser, request }, testInfo) => {
    expect(discoverPages(resolve(__dirname, "../app")).sort(), "Add a browser journey when a frontend page changes.").toEqual(coveredPages);
    const context = await browser.newContext({ viewport: { width: 1440, height: 1100 } });
    try {
      const page = await context.newPage();
      await page.goto("/");
      await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible();
      await expect(page.getByText("Waiting for live sensor readings.", { exact: false })).toBeVisible();
      await page.getByRole("button", { name: "Settings" }).click();
      const demoSwitch = page.getByRole("switch", { name: "Enable demo mode" });
      await expect(demoSwitch).toHaveAttribute("aria-checked", "false");
      await demoSwitch.click();
      await expect(demoSwitch).toHaveAttribute("aria-checked", "true");
      await page.getByRole("button", { name: "Dashboard", exact: true }).click();
      await expect(page.getByText("Demo mode", { exact: true })).toBeVisible();
      const monthlyBreakdown = await page.getByRole("region", { name: "Service period occupancy over the last 30 days" }).innerText();
      const monthlyChart = await page.getByRole("img", { name: "Peak queue length over the last 30 days" }).locator("path").getAttribute("d");
      const currentQueue = page.locator("section").filter({ has: page.getByText("Current queue", { exact: true }) }).locator("strong");
      const currentCount = await currentQueue.innerText();
      await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
      await page.screenshot({ path: testInfo.outputPath("dashboard-demo-30.png"), fullPage: true });
      await page.getByRole("button", { name: "Dashboard date range" }).click();
      await page.getByRole("menuitemradio", { name: "Last 7 days" }).click();
      const weeklyBreakdown = await page.getByRole("region", { name: "Service period occupancy over the last 7 days" }).innerText();
      const weeklyChart = await page.getByRole("img", { name: "Peak queue length over the last 7 days" }).locator("path").getAttribute("d");
      expect(weeklyBreakdown).not.toBe(monthlyBreakdown);
      expect(weeklyChart).not.toBe(monthlyChart);
      await expect(currentQueue).toHaveText(currentCount);
      await page.screenshot({ path: testInfo.outputPath("dashboard-demo-7.png"), fullPage: true });
      await page.getByRole("button", { name: "Dashboard date range" }).click();
      await page.getByRole("menuitemradio", { name: "Last 30 days" }).click();
      await expect.poll(() => page.getByRole("region", { name: "Service period occupancy over the last 30 days" }).innerText()).toBe(monthlyBreakdown);
      await page.reload();
      await expect(page.getByText("Demo mode", { exact: true })).toBeVisible();
      expect((await (await request.get(`${apiURL}/api/dashboard`)).json()).hasData).toBe(false);
      await page.getByRole("button", { name: "Settings" }).click();
      await page.getByRole("switch", { name: "Enable demo mode" }).click();
      await page.getByRole("button", { name: "Dashboard", exact: true }).click();
      await expect(page.getByText("Waiting for live sensor readings.", { exact: false })).toBeVisible();
      await page.getByRole("link", { name: "Get a queue ticket" }).click();
      await expect(page.getByRole("heading", { name: "Your place in line." })).toBeVisible();
    } finally {
      await context.close();
    }
  });

  test("students join, staff call in order, and a student cancels on mobile", async ({ browser, request }) => {
    const first = await browser.newContext();
    const second = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
    const staff = await browser.newContext();
    try {
      const firstPage = await first.newPage();
      const secondPage = await second.newPage();
      const staffPage = await staff.newPage();

      await firstPage.goto("/ticket");
      await expect(firstPage.getByText("Sensor count unavailable.", { exact: false })).toBeVisible();
      await firstPage.getByRole("button", { name: "Take a ticket" }).click();
      await expect(firstPage.locator("[data-status='waiting']")).toHaveText("0 ahead of you");
      const firstID = new URL(firstPage.url()).searchParams.get("id");
      expect(firstID).toMatch(/^[0-9a-f-]{36}$/);
      const firstTicket = await (await request.get(`${apiURL}/api/tickets/${firstID}`)).json();

      await secondPage.goto("/ticket");
      await secondPage.getByLabel("Menu").selectOption("special");
      await secondPage.getByRole("button", { name: "Take a ticket" }).click();
      await expect(secondPage.locator("[data-status='waiting']")).toHaveText("1 ahead of you");
      const secondID = new URL(secondPage.url()).searchParams.get("id");
      const secondTicket = await (await request.get(`${apiURL}/api/tickets/${secondID}`)).json();
      expect(secondTicket.number).toBe(firstTicket.number + 1);

      await staffPage.goto("/staff");
      await staffPage.getByLabel("Staff API key").fill("wrong-key");
      await staffPage.getByRole("button", { name: "Connect" }).click();
      await expect(staffPage.getByRole("status")).toHaveText("Staff key is incorrect.");
      expect((await request.post(`${apiURL}/api/tickets/next`)).status()).toBe(401);
      await staffPage.getByLabel("Staff API key").fill("e2e-staff-key");
      await staffPage.getByRole("button", { name: "Connect" }).click();
      await expect(staffPage.getByRole("heading", { name: "Active tickets" })).toBeVisible();
      await expect(staffPage.getByText(`#${firstTicket.number}`)).toBeVisible();
      await expect(staffPage.getByText(`#${secondTicket.number}`)).toBeVisible();

      await staffPage.getByRole("button", { name: "Call next" }).click();
      await expect.poll(async () => (await (await request.get(`${apiURL}/api/tickets/${firstID}`)).json()).status).toBe("called");
      await expect.poll(async () => (await (await request.get(`${apiURL}/api/tickets/${secondID}`)).json()).status).toBe("waiting");
      expect((await request.post(`${apiURL}/api/tickets/${firstID}/cancel`)).status()).toBe(409);
      await expect(firstPage.locator("[data-status='called']")).toHaveText("It's your turn", { timeout: 10_000 });
      await expect(secondPage.locator("[data-status='waiting']")).toHaveText("0 ahead of you", { timeout: 10_000 });

      await staffPage.getByRole("button", { name: "Complete" }).click();
      await expect(firstPage.locator("[data-status='completed']")).toHaveText("Service complete", { timeout: 10_000 });
      const completed = await (await request.get(`${apiURL}/api/tickets/${firstID}`)).json();
      expect(completed.completedAt).toBeTruthy();
      expect((await request.post(`${apiURL}/api/tickets/${firstID}/complete`, { headers: { Authorization: "Bearer e2e-staff-key" } })).status()).toBe(409);
      await firstPage.reload();
      await expect(firstPage.locator("[data-status='completed']")).toBeVisible();

      await secondPage.getByRole("button", { name: "Cancel ticket" }).click();
      await expect(secondPage.getByRole("status")).toContainText("Ticket cancelled");
      expect((await (await request.get(`${apiURL}/api/tickets/${secondID}`)).json()).status).toBe("cancelled");
      await expect.poll(async () => (await (await request.get(`${apiURL}/api/dashboard`)).json()).waitingTickets).toBe(0);
    } finally {
      await Promise.all([first.close(), second.close(), staff.close()]);
    }
  });

  test("sensor crossings require a key, survive retries, and update the live count", async ({ page, request }) => {
    const eventId = crypto.randomUUID();
    const crossing = { arrivals: 2, departures: 0, eventId };
    const unauthorized = await request.post(`${apiURL}/api/observations`, { data: crossing });
    expect(unauthorized.status()).toBe(401);
    const invalid = await request.post(`${apiURL}/api/observations`, {
      headers: sensorHeaders,
      data: { arrivals: -1 },
    });
    expect(invalid.status()).toBe(400);

    const accepted = await request.post(`${apiURL}/api/observations`, { headers: sensorHeaders, data: crossing });
    expect(accepted.status()).toBe(201);
    expect((await accepted.json()).occupancy).toBe(2);
    const retry = await request.post(`${apiURL}/api/observations`, { headers: sensorHeaders, data: crossing });
    expect(retry.status()).toBe(200);
    expect(await retry.json()).toEqual({ duplicate: true });

    await page.goto("/ticket");
    await expect(page.getByText("2 people")).toBeVisible();
    const departure = await request.post(`${apiURL}/api/observations`, {
      headers: sensorHeaders,
      data: { arrivals: 0, departures: 1, eventId: crypto.randomUUID() },
    });
    expect(departure.status()).toBe(201);
    await expect(page.getByText("1 person")).toBeVisible({ timeout: 10_000 });
    const dashboard = await (await request.get(`${apiURL}/api/dashboard`)).json();
    expect(dashboard.occupancy).toBe(1);
    expect(dashboard.waitingTickets).toBe(0);
    expect(dashboard.dataSource).toBe("sensor");
    await page.goto("/");
    const currentQueue = page.locator("section").filter({ has: page.getByText("Current queue", { exact: true }) }).locator("strong");
    await expect(currentQueue).toHaveText("1");
    await expect(page.getByText("Waiting for live sensor readings.", { exact: false })).toHaveCount(0);
  });

  test("ticket and staff pages fit phone and desktop layouts and pass accessibility checks", async ({ browser }, testInfo) => {
    const context = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
    try {
      const page = await context.newPage();
      for (const route of ["/ticket", "/staff"]) {
        await page.goto(route);
        await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
        for (const state of ["initial", "active"]) {
          if (state === "active" && route === "/ticket") {
            await page.getByRole("button", { name: "Take a ticket" }).click();
            await expect(page.locator("[data-status='waiting']")).toHaveText("0 ahead of you");
          }
          if (state === "active" && route === "/staff") {
            await page.getByLabel("Staff API key").fill("e2e-staff-key");
            await page.getByRole("button", { name: "Connect" }).click();
            await expect(page.getByRole("heading", { name: "Active tickets" })).toBeVisible();
          }
          const horizontalOverflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
          expect(horizontalOverflow, `${route} ${state} should not scroll horizontally at 390px`).toBeLessThanOrEqual(1);
          await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
          await page.screenshot({ path: testInfo.outputPath(`${route.slice(1)}-${state}.png`), fullPage: true });
          const results = await new AxeBuilder({ page })
            .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
            .analyze();
          const violations = results.violations.map(({ id, nodes }) => ({
            id,
            nodes: nodes.map(({ target, any }) => ({ target, details: any.map(({ data }) => data) })),
          }));
          expect(violations, `${route} ${state}: ${JSON.stringify(violations, null, 2)}`).toEqual([]);
        }
      }
    } finally {
      await context.close();
    }

    const desktop = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    try {
      const page = await desktop.newPage();
      await page.goto("/ticket");
      const cards = page.locator("main section");
      await expect(cards).toHaveCount(2);
      const firstCard = await cards.nth(0).boundingBox();
      const secondCard = await cards.nth(1).boundingBox();
      expect(firstCard?.y).toBe(secondCard?.y);
      await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
      await page.screenshot({ path: testInfo.outputPath("ticket-desktop.png"), fullPage: true });
      await page.goto("/staff");
      await expect(page.getByRole("heading", { name: "Staff console" })).toBeVisible();
      await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
      await page.screenshot({ path: testInfo.outputPath("staff-desktop.png"), fullPage: true });
    } finally {
      await desktop.close();
    }
  });
});
