import { readdirSync } from "node:fs";
import { resolve } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { type APIRequestContext, type BrowserContext, expect, type Page, request as playwrightRequest, test } from "@playwright/test";
import { apiURL, surfaces } from "./playwright.config";

const SENSOR = { "x-sensor-token": "e2e-sensor-token" };
const ADMIN = "admin@queuebrew.test";
const coveredRoutes = [
  "GET /api/health",
  "GET /health",
  "GET /api/config",
  "POST /api/admin/config",
  "GET /api/admin/users",
  "POST /api/admin/users",
  "GET /api/auth/session",
  "POST /api/auth/dev-login",
  "POST /api/auth/logout",
  "GET /api/auth/google/login",
  "GET /api/auth/google/callback",
  "POST /api/auth/device/start",
  "POST /api/auth/device/poll",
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
  "GET /api/simulation",
  "POST /api/simulation",
  "GET /api/simulation/clock",
  "POST /api/payments",
  "POST /api/payments/undo",
  "GET /api/payments/today",
  "POST /api/simulation/payments",
].sort();
const coveredPages: Record<keyof typeof surfaces, string[]> = {
  ticket: ["/", "/ticket"],
  staff: ["/"],
  admin: ["/", "/staff", "/ticket"],
};

function discoverPages(directory: string, segments: string[] = []): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    if (entry.isFile() && entry.name === "page.tsx") return [`/${segments.join("/")}`];
    if (!entry.isDirectory() || entry.name.startsWith("@")) return [];
    const next = entry.name.startsWith("(") && entry.name.endsWith(")") ? segments : [...segments, entry.name];
    return discoverPages(resolve(directory, entry.name), next);
  });
}

async function apiAs(email: string, role: "student" | "staff" | "admin"): Promise<APIRequestContext> {
  const context = await playwrightRequest.newContext({ baseURL: apiURL });
  const response = await context.post("/api/auth/dev-login", { data: { email, role } });
  expect(response.status()).toBe(200);
  return context;
}

async function signIn(context: BrowserContext, email: string, role: "student" | "staff" | "admin") {
  // The session cookie belongs to the host, so one sign-in covers the ticket, staff, and admin ports.
  const response = await context.request.post(`${surfaces.ticket}/api/auth/dev-login`, { data: { email, role } });
  expect(response.status()).toBe(200);
}

function hideDevOverlay(page: Page) {
  return page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
}

test.describe.serial("live cafeteria journey", () => {
  test("every API route has an initial-state and access contract", async ({ request }) => {
    const schemaResponse = await request.get(`${apiURL}/openapi.json`);
    expect(schemaResponse.status()).toBe(200);
    const schema = await schemaResponse.json();
    const declaredRoutes = Object.entries(schema.paths as Record<string, Record<string, unknown>>)
      .flatMap(([path, methods]) => Object.keys(methods).map((method) => `${method.toUpperCase()} ${path}`))
      .sort();
    expect(declaredRoutes, "Add a behavior check and update coveredRoutes when an API route changes.").toEqual(coveredRoutes);

    // Public routes.
    expect(await (await request.get(`${apiURL}/api/health`)).json()).toEqual({ status: "ok" });
    expect(await (await request.get(`${apiURL}/health`)).json()).toMatchObject({ ready: false, samples: 0 });
    const config = await (await request.get(`${apiURL}/api/config`)).json();
    expect(config.mode).toBe("live");
    expect(config.profile.menuCategories).toEqual(["standard", "special"]);
    const session = await (await request.get(`${apiURL}/api/auth/session`)).json();
    expect(session).toMatchObject({ user: null, providers: { google: false, googleDevice: false } });
    expect(await (await request.get(`${apiURL}/api/push/config`)).json()).toEqual({ enabled: false, publicKey: "" });

    // Signed-out requests are rejected.
    for (const path of ["/api/dashboard", "/api/plan", "/plan", "/api/tickets/queue", "/api/payments/today", "/api/simulation", "/api/admin/users"]) {
      expect((await request.get(`${apiURL}${path}`)).status(), path).toBe(401);
    }
    expect((await request.post(`${apiURL}/api/tickets`, { data: {} })).status()).toBe(401);
    expect((await request.post(`${apiURL}/api/observations`, { data: { arrivals: 1 } })).status()).toBe(401);
    expect((await request.post(`${apiURL}/api/payments`, { data: { partySize: 1 } })).status()).toBe(401);
    expect((await request.post(`${apiURL}/api/payments/undo`)).status()).toBe(401);
    const simulatedPayments = { eventId: crypto.randomUUID(), payments: [{ paidAt: new Date().toISOString(), partySize: 1 }] };
    expect((await request.post(`${apiURL}/api/simulation/payments`, { data: simulatedPayments })).status(), "the circuit needs the sensor token").toBe(401);
    expect((await request.post(`${apiURL}/api/simulation/payments`, { data: simulatedPayments, headers: SENSOR })).status(), "only while simulation mode is on").toBe(409);

    // Google flows are unavailable without configured clients.
    expect((await request.get(`${apiURL}/api/auth/google/login?origin=${encodeURIComponent(surfaces.ticket)}`, { maxRedirects: 0 })).status()).toBe(503);
    expect((await request.post(`${apiURL}/api/auth/device/start`)).status()).toBe(503);
    expect((await request.post(`${apiURL}/api/auth/device/poll`, { data: { loginId: "unknown-login-id" } })).status()).toBe(410);
    const callback = await request.get(`${apiURL}/api/auth/google/callback?state=unknown&code=x`, { maxRedirects: 0 });
    expect(callback.status()).toBe(302);
    expect(callback.headers().location).toBe("/?signin=expired");

    const student = await apiAs("reader@queuebrew.test", "student");
    const admin = await apiAs(ADMIN, "student");
    try {
      expect((await (await admin.get("/api/auth/session")).json()).user.role, "ADMIN_EMAILS always sign in as admin").toBe("admin");
      expect((await (await student.get("/api/dashboard")).json())).toMatchObject({ hasData: false, waitingTickets: 0 });
      expect((await student.get("/api/tickets/queue")).status()).toBe(403);
      expect((await student.get("/api/plan")).status()).toBe(403);
      expect((await student.get("/api/payments/today")).status()).toBe(403);
      expect((await student.post("/api/payments", { data: { partySize: 1 } })).status()).toBe(403);
      expect((await student.post("/api/payments/undo")).status()).toBe(403);
      expect(await (await admin.get("/api/payments/today")).json()).toEqual({
        payments: 0,
        peopleServed: 0,
        lastPaymentAt: null,
        occupancy: 0,
        undoAvailable: false,
        maxPartySize: 10,
        mode: "live",
      });
      expect((await admin.post("/api/payments/undo")).status(), "nothing to undo yet").toBe(409);
      for (const partySize of [0, 11, 1.5, "2"]) {
        const invalid = await admin.post("/api/payments", { data: { partySize } });
        expect(invalid.status(), `party size ${partySize}`).toBe(400);
        expect(await invalid.text()).toContain("Invalid payment");
      }
      expect((await student.post("/api/admin/config", { data: config.profile })).status()).toBe(403);

      for (const path of ["/api/plan", "/plan"]) {
        expect(await (await admin.get(path)).json()).toMatchObject({ status: "needs-arrival-data", serviceSource: "profile", hours: [], shifts: [] });
      }
      for (const path of ["/api/predict", "/predict"]) {
        const response = await admin.get(`${path}?occupancy=0&hour=12`);
        expect(response.status()).toBe(503);
        expect(await response.text()).toContain("Arrival and service readings are required");
      }
      expect((await admin.get("/api/predict?occupancy=-1&hour=25")).status()).toBe(400);
      for (const path of ["/api/arena.csv", "/arena.csv"]) {
        const response = await admin.get(path);
        expect(response.headers()["content-type"]).toContain("text/csv");
        expect(await response.text()).toContain("hour,arrival_rate_per_hour,mean_service_seconds");
      }
      expect(await (await admin.get("/api/simulation")).json()).toEqual({ enabled: false });
      expect((await admin.post("/api/simulation", { data: { speed: 10 } })).status()).toBe(409);
      expect((await request.get(`${apiURL}/api/simulation/clock`, { headers: SENSOR })).status()).toBe(409);

      const disabledSubscription = await student.post(`/api/tickets/${crypto.randomUUID()}/subscription`, {
        data: { endpoint: "https://fcm.googleapis.com/fcm/send/example", expirationTime: null, keys: { p256dh: "a".repeat(40), auth: "b".repeat(16) } },
      });
      expect(disabledSubscription.status()).toBe(503);
      expect(await (await admin.get("/api/tickets/queue")).json()).toEqual({ tickets: [] });
      expect((await admin.post("/api/tickets/next")).status()).toBe(404);
      expect((await admin.get("/api/tickets/not-a-ticket")).status()).toBe(404);
      expect((await admin.post("/api/tickets/not-a-ticket/cancel")).status()).toBe(404);
      expect((await admin.post("/api/tickets/not-a-ticket/complete")).status()).toBe(404);
      expect((await student.post("/api/tickets", { data: { menuCategory: "invalid" } })).status()).toBe(400);

      const invalidProfile = await admin.post("/api/admin/config", { data: { ...config.profile, closeHour: config.profile.openHour } });
      expect(invalidProfile.status()).toBe(400);
      expect(await invalidProfile.text()).toContain("Closing hour must be after opening hour");

      const users = await (await admin.get("/api/admin/users")).json();
      expect(users.bootstrapAdmins).toEqual([ADMIN]);
      expect(users.users.map((user: { email: string }) => user.email)).toEqual(expect.arrayContaining([ADMIN, "reader@queuebrew.test"]));
      expect((await admin.post("/api/admin/users", { data: { email: ADMIN, role: "staff" } })).status(), "admins keep their own role").toBe(409);
      // Admin accounts, including ADMIN_EMAILS ones, are managed here rather than pinned by configuration.
      expect((await admin.post("/api/admin/users", { data: { email: "deputy@queuebrew.test", role: "admin" } })).status()).toBe(200);
      const deputy = await apiAs("deputy@queuebrew.test", "student");
      try {
        expect((await (await deputy.get("/api/auth/session")).json()).user.role).toBe("admin");
        expect((await deputy.post("/api/admin/users", { data: { email: ADMIN, role: "staff" } })).status()).toBe(200);
        expect((await (await admin.get("/api/auth/session")).json()).user.role).toBe("staff");
        expect((await deputy.post("/api/admin/users", { data: { email: ADMIN, role: "admin" } })).status()).toBe(200);
        expect((await admin.post("/api/admin/users", { data: { email: "deputy@queuebrew.test", role: "student" } })).status()).toBe(200);
        expect((await deputy.get("/api/admin/users")).status()).toBe(403);
      } finally {
        await deputy.dispose();
      }

      expect((await student.post("/api/auth/logout")).status()).toBe(200);
      expect((await (await student.get("/api/auth/session")).json()).user).toBeNull();
      expect((await student.get("/api/dashboard")).status()).toBe(401);
    } finally {
      await Promise.all([student.dispose(), admin.dispose()]);
    }
  });

  test("each surface lists its pages and asks for sign-in before showing data", async ({ browser }) => {
    for (const app of Object.keys(surfaces) as (keyof typeof surfaces)[]) {
      expect(discoverPages(resolve(__dirname, `../../apps/${app}/app`)).sort(), `Add a browser journey when an ${app} page changes.`)
        .toEqual([...coveredPages[app]].sort());
    }
    const context = await browser.newContext();
    try {
      const page = await context.newPage();
      for (const url of [surfaces.ticket, surfaces.staff, surfaces.admin]) {
        await page.goto(url);
        await expect(page.getByRole("heading", { name: "Sign in to QueueBrew" })).toBeVisible();
        await expect(page.getByText("Google sign-in is not configured on this server yet.")).toBeVisible();
        await expect(page.locator("body"), "the sign-in page offers only Google").not.toContainText(/development|password/i);
        await expect(page.getByRole("textbox")).toHaveCount(0);
      }
      await signIn(context, "walk-in@queuebrew.test", "student");
      await page.goto(surfaces.ticket);
      await expect(page.getByRole("heading", { name: "Your place in line." })).toBeVisible();
      await expect(page.getByText("Student", { exact: true })).toBeVisible();

      await page.goto(surfaces.staff);
      await expect(page.getByRole("heading", { name: "No access" })).toBeVisible();
      await page.goto(surfaces.admin);
      await expect(page.getByRole("heading", { name: "No access" })).toBeVisible();
      await page.getByRole("button", { name: "Sign in with another account" }).click();
      await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
      await page.goto(surfaces.ticket);
      await expect(page.getByRole("heading", { name: "Sign in" }), "signing out covers every port on the host").toBeVisible();
    } finally {
      await context.close();
    }
  });

  test("admin dashboard navigation and demo mode stay separate from live data", async ({ browser }, testInfo) => {
    const context = await browser.newContext({ viewport: { width: 1440, height: 1100 } });
    try {
      await signIn(context, ADMIN, "admin");
      const page = await context.newPage();
      await page.goto(surfaces.admin);
      await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible();
      await expect(page.getByText("Live", { exact: true })).toBeVisible();
      await expect(page.getByText("Waiting for live sensor readings.", { exact: false })).toBeVisible();
      await expect(page.locator("body")).not.toContainText("—");
      await page.getByRole("button", { name: "Settings" }).click();
      const demoSwitch = page.getByRole("switch", { name: "Enable demo mode" });
      await expect(demoSwitch).toHaveAttribute("aria-checked", "false");
      await demoSwitch.click();
      await expect(demoSwitch).toHaveAttribute("aria-checked", "true");
      await page.getByRole("button", { name: "Dashboard", exact: true }).click();
      await expect(page.getByText("Demo mode", { exact: true })).toBeVisible();
      const monthlyBreakdown = await page.getByRole("region", { name: "Service period occupancy over the last 30 days" }).innerText();
      expect(monthlyBreakdown).toContain("Peak");
      const monthlyChart = await page.getByRole("img", { name: "Peak queue length over the last 30 days" }).locator("path").getAttribute("d");
      const currentQueue = page.locator("section").filter({ has: page.getByText("Current queue", { exact: true }) }).locator("strong");
      const currentCount = await currentQueue.innerText();
      await hideDevOverlay(page);
      await page.screenshot({ path: testInfo.outputPath("dashboard-demo-30.png"), fullPage: true });
      await page.getByRole("button", { name: "Dashboard date range" }).click();
      await page.getByRole("menuitemradio", { name: "Last 7 days" }).click();
      const weeklyBreakdown = await page.getByRole("region", { name: "Service period occupancy over the last 7 days" }).innerText();
      const weeklyChart = await page.getByRole("img", { name: "Peak queue length over the last 7 days" }).locator("path").getAttribute("d");
      expect(weeklyBreakdown).not.toBe(monthlyBreakdown);
      expect(weeklyChart).not.toBe(monthlyChart);
      await expect(currentQueue).toHaveText(currentCount);
      await page.screenshot({ path: testInfo.outputPath("dashboard-demo-7.png"), fullPage: true });
      await page.getByRole("button", { name: "Patterns" }).click();
      await expect(page.getByRole("heading", { name: "Historical occupancy" })).toBeVisible();
      await expect(page.getByText("11:00", { exact: true })).toBeVisible();
      await page.reload();
      await expect(page.getByText("Demo mode", { exact: true })).toBeVisible();
      expect((await (await context.request.get(`${surfaces.admin}/api/dashboard`)).json()).hasData).toBe(false);
      await page.getByRole("button", { name: "Settings" }).click();
      await page.getByRole("switch", { name: "Enable demo mode" }).click();
      await page.getByRole("button", { name: "Dashboard", exact: true }).click();
      await expect(page.getByText("Waiting for live sensor readings.", { exact: false })).toBeVisible();
      await page.getByRole("link", { name: "Get a queue ticket" }).click();
      await expect(page.getByRole("heading", { name: "Your place in line." })).toBeVisible();
      await page.goto(`${surfaces.admin}/staff`);
      await expect(page.getByRole("heading", { name: "Staff console" })).toBeVisible();
    } finally {
      await context.close();
    }
  });

  test("students join, staff call and complete, and a student cancels on mobile", async ({ browser }) => {
    const first = await browser.newContext();
    const second = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
    const observer = await apiAs(ADMIN, "admin");
    try {
      await signIn(first, "first@queuebrew.test", "student");
      await signIn(second, "second@queuebrew.test", "student");
      const firstPage = await first.newPage();
      const secondPage = await second.newPage();

      await firstPage.goto(surfaces.ticket);
      await expect(firstPage.getByText("Sensor count unavailable.", { exact: false })).toBeVisible();
      await firstPage.getByRole("button", { name: "Take a ticket" }).click();
      await expect(firstPage.locator("[data-status='waiting']")).toHaveText("0 ahead of you");
      const firstID = new URL(firstPage.url()).searchParams.get("id");
      expect(firstID).toMatch(/^[0-9a-f-]{36}$/);
      const firstTicket = await (await observer.get(`/api/tickets/${firstID}`)).json();
      const repeat = await first.request.post(`${surfaces.ticket}/api/tickets`, { data: {} });
      expect(repeat.status(), "a student holds one active ticket").toBe(200);
      expect((await repeat.json()).id).toBe(firstID);

      await secondPage.goto(surfaces.ticket);
      await secondPage.getByLabel("Menu").selectOption("special");
      await secondPage.getByRole("button", { name: "Take a ticket" }).click();
      await expect(secondPage.locator("[data-status='waiting']")).toHaveText("1 ahead of you");
      const secondID = new URL(secondPage.url()).searchParams.get("id");
      const secondTicket = await (await observer.get(`/api/tickets/${secondID}`)).json();
      expect(secondTicket.number).toBe(firstTicket.number + 1);
      expect((await second.request.get(`${surfaces.ticket}/api/tickets/${firstID}`)).status(), "students cannot read other tickets").toBe(404);
      expect((await second.request.post(`${surfaces.ticket}/api/tickets/${firstID}/cancel`)).status()).toBe(404);

      const queue = await (await observer.get("/api/tickets/queue")).json();
      expect(queue.tickets.map((ticket: { id: string }) => ticket.id)).toEqual([firstID, secondID]);

      expect((await observer.post("/api/tickets/next")).status()).toBe(200);
      await expect.poll(async () => (await (await observer.get(`/api/tickets/${firstID}`)).json()).status).toBe("called");
      await expect.poll(async () => (await (await observer.get(`/api/tickets/${secondID}`)).json()).status).toBe("waiting");
      expect((await first.request.post(`${surfaces.ticket}/api/tickets/${firstID}/cancel`)).status()).toBe(409);
      await expect(firstPage.locator("[data-status='called']")).toHaveText("It's your turn", { timeout: 10_000 });
      await expect(secondPage.locator("[data-status='waiting']")).toHaveText("0 ahead of you", { timeout: 10_000 });

      expect((await observer.post(`/api/tickets/${firstID}/complete`)).status()).toBe(200);
      await expect(firstPage.locator("[data-status='completed']")).toHaveText("Service complete", { timeout: 10_000 });
      const completed = await (await observer.get(`/api/tickets/${firstID}`)).json();
      expect(completed.completedAt).toBeTruthy();
      expect((await observer.post(`/api/tickets/${firstID}/complete`)).status()).toBe(409);
      await firstPage.reload();
      await expect(firstPage.locator("[data-status='completed']")).toBeVisible();

      await secondPage.getByRole("button", { name: "Cancel ticket" }).click();
      await expect(secondPage.getByRole("status")).toContainText("Ticket cancelled");
      expect((await (await observer.get(`/api/tickets/${secondID}`)).json()).status).toBe("cancelled");
      await expect.poll(async () => (await (await observer.get("/api/dashboard")).json()).waitingTickets).toBe(0);
    } finally {
      await Promise.all([first.close(), second.close(), observer.dispose()]);
    }
  });

  test("sensor crossings need the sensor token, survive retries, and update the live count", async ({ browser, request }) => {
    const eventId = crypto.randomUUID();
    const crossing = { arrivals: 2, departures: 0, eventId };
    expect((await request.post(`${apiURL}/api/observations`, { data: crossing })).status()).toBe(401);
    expect((await request.post(`${apiURL}/api/observations`, { data: crossing, headers: { "x-sensor-token": "wrong" } })).status()).toBe(401);
    expect((await request.post(`${apiURL}/api/observations`, { data: { arrivals: -1 }, headers: SENSOR })).status()).toBe(400);
    const simulated = await request.post(`${apiURL}/api/observations`, {
      data: { arrivals: 1, recordedAt: new Date().toISOString() },
      headers: SENSOR,
    });
    expect(simulated.status(), "simulated timestamps are refused in live mode").toBe(400);

    const accepted = await request.post(`${apiURL}/api/observations`, { data: crossing, headers: SENSOR });
    expect(accepted.status()).toBe(201);
    expect((await accepted.json()).occupancy).toBe(2);
    const retry = await request.post(`${apiURL}/api/observations`, { data: crossing, headers: SENSOR });
    expect(retry.status()).toBe(200);
    expect(await retry.json()).toEqual({ duplicate: true });

    const context = await browser.newContext();
    try {
      await signIn(context, "counter@queuebrew.test", "student");
      const page = await context.newPage();
      await page.goto(surfaces.ticket);
      await expect(page.getByText("2 people")).toBeVisible();
      const departure = await request.post(`${apiURL}/api/observations`, {
        data: { arrivals: 0, departures: 1, eventId: crypto.randomUUID() },
        headers: SENSOR,
      });
      expect(departure.status()).toBe(201);
      await expect(page.getByText("1 person")).toBeVisible({ timeout: 10_000 });
      const dashboard = await (await context.request.get(`${surfaces.ticket}/api/dashboard`)).json();
      expect(dashboard).toMatchObject({ occupancy: 1, waitingTickets: 0, dataSource: "sensor" });
    } finally {
      await context.close();
    }

    const admin = await browser.newContext();
    try {
      await signIn(admin, ADMIN, "admin");
      const page = await admin.newPage();
      await page.goto(surfaces.admin);
      const currentQueue = page.locator("section").filter({ has: page.getByText("Current queue", { exact: true }) }).locator("strong");
      await expect(currentQueue).toHaveText("1");
      await expect(page.getByText("Waiting for live sensor readings.", { exact: false })).toHaveCount(0);
    } finally {
      await admin.close();
    }
  });

  test("admins edit the cafeteria profile and manage roles", async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width: 1280, height: 1000 } });
    try {
      await signIn(context, ADMIN, "admin");
      const page = await context.newPage();
      await page.goto(surfaces.admin);
      await page.getByRole("button", { name: "Settings" }).click();
      await expect(page.getByRole("heading", { name: "Cafeteria profile" })).toBeVisible();
      await expect(page.getByRole("heading", { name: "Simulation" })).toHaveCount(0);
      const alert = page.getByLabel("High demand alert");
      await alert.fill("42");
      await page.getByLabel("Menu categories (comma separated)").fill("standard, special, Vegan Bowl");
      await page.getByRole("button", { name: "Save profile" }).click();
      await expect(page.getByText("Settings saved.", { exact: false })).toBeVisible();
      const saved = await (await context.request.get(`${surfaces.admin}/api/config`)).json();
      expect(saved.profile.occupancyAlertThreshold).toBe(42);
      expect(saved.profile.menuCategories).toEqual(["standard", "special", "vegan-bowl"]);

      await page.getByLabel("Closing hour").fill("5");
      await page.getByRole("button", { name: "Save profile" }).click();
      await expect(page.getByText("Closing hour must be after opening hour", { exact: false })).toBeVisible();
      await page.getByRole("button", { name: "Discard changes" }).click();

      await page.getByLabel("Add by email before first sign-in").fill("new-staff@queuebrew.test");
      await page.getByRole("button", { name: "Save role" }).click();
      await expect(page.getByText("new-staff@queuebrew.test is now staff.")).toBeVisible();
      await expect(page.getByLabel("Role for new-staff@queuebrew.test")).toHaveValue("staff");

      const student = await browser.newContext();
      try {
        await signIn(student, "vegan@queuebrew.test", "student");
        const ticketPage = await student.newPage();
        await ticketPage.goto(surfaces.ticket);
        await expect(ticketPage.getByLabel("Menu").locator("option")).toHaveText(["Standard", "Special", "Vegan Bowl"]);
      } finally {
        await student.close();
      }
    } finally {
      await context.close();
    }
  });

  test("admins switch simulation mode on and off without mixing simulated and live records", async ({ browser, request }, testInfo) => {
    const admin = await browser.newContext({ viewport: { width: 1280, height: 1000 } });
    const student = await browser.newContext();
    try {
      await signIn(admin, ADMIN, "admin");
      await signIn(student, "sim-student@queuebrew.test", "student");
      const page = await admin.newPage();
      await page.goto(surfaces.admin);
      await page.getByRole("button", { name: "Settings" }).click();
      const simulationSwitch = page.getByRole("switch", { name: "Enable simulation mode" });
      await expect(simulationSwitch).toHaveAttribute("aria-checked", "false");
      await simulationSwitch.click();
      await expect(simulationSwitch).toHaveAttribute("aria-checked", "true");
      await expect(page.getByRole("heading", { name: "Simulation" })).toBeVisible();
      await expect(page.getByText("Virtual circuit not connected")).toBeVisible();
      await expect(page.getByText(/^Simulation \d/)).toBeVisible();
      expect((await (await request.get(`${apiURL}/api/config`)).json()).mode).toBe("simulation");

      // The virtual circuit reads the clock with the sensor token and posts tagged crossings.
      const clock = await (await request.get(`${apiURL}/api/simulation/clock`, { headers: SENSOR })).json();
      expect(clock).toMatchObject({ enabled: true, paused: false });
      const simulated = await request.post(`${apiURL}/api/observations`, {
        data: { arrivals: 7, departures: 2, eventId: crypto.randomUUID(), source: "simulation", recordedAt: clock.clock },
        headers: SENSOR,
      });
      expect(simulated.status()).toBe(201);
      expect((await simulated.json()).occupancy).toBe(5);
      const dashboard = await (await admin.request.get(`${surfaces.admin}/api/dashboard`)).json();
      expect(dashboard).toMatchObject({ occupancy: 5, dataSource: "simulation" });

      // A real counter that stays connected keeps writing live data.
      const live = await request.post(`${apiURL}/api/observations`, { data: { arrivals: 1, eventId: crypto.randomUUID() }, headers: SENSOR });
      expect((await live.json()).occupancy).toBe(2);
      expect((await (await admin.request.get(`${surfaces.admin}/api/dashboard`)).json()).occupancy).toBe(5);

      const slider = page.getByRole("slider", { name: /Simulation speed/ });
      await slider.fill("8");
      await expect.poll(async () => (await (await admin.request.get(`${surfaces.admin}/api/simulation`)).json()).speed).toBe(60);
      await page.getByRole("button", { name: "Pause" }).click();
      await expect(page.getByRole("button", { name: "Resume" })).toBeVisible();
      await hideDevOverlay(page);
      await page.screenshot({ path: testInfo.outputPath("admin-simulation.png"), fullPage: true });

      const ticketPage = await student.newPage();
      await ticketPage.goto(surfaces.ticket);
      await expect(ticketPage.getByText("5 people")).toBeVisible();
      await ticketPage.getByRole("button", { name: "Take a ticket" }).click();
      await expect(ticketPage.locator("[data-status='waiting']")).toHaveText("0 ahead of you");
      const queue = await (await admin.request.get(`${surfaces.admin}/api/tickets/queue`)).json();
      expect(queue.tickets).toHaveLength(1);

      await page.getByRole("button", { name: "Resume" }).click();
      await simulationSwitch.click();
      await expect(simulationSwitch).toHaveAttribute("aria-checked", "false");
      await expect(page.getByRole("heading", { name: "Simulation" })).toHaveCount(0);
      expect((await request.get(`${apiURL}/api/simulation/clock`, { headers: SENSOR })).status()).toBe(409);
      expect(await (await admin.request.get(`${surfaces.admin}/api/tickets/queue`)).json(), "simulated tickets stay in simulation").toEqual({ tickets: [] });
      expect((await (await admin.request.get(`${surfaces.admin}/api/dashboard`)).json())).toMatchObject({ occupancy: 2, dataSource: "sensor" });
      const rejected = await request.post(`${apiURL}/api/observations`, {
        data: { arrivals: 1, source: "simulation", eventId: crypto.randomUUID() },
        headers: SENSOR,
      });
      expect(rejected.status(), "the circuit cannot write while simulation mode is off").toBe(400);
      const departure = await request.post(`${apiURL}/api/observations`, { data: { departures: 1, eventId: crypto.randomUUID() }, headers: SENSOR });
      expect((await departure.json()).occupancy).toBe(1);
    } finally {
      await Promise.all([admin.close(), student.close()]);
    }
  });

  test("staff record payments at the register, including a group, and can undo the last one", async ({ browser }, testInfo) => {
    const staff = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
    const other = await apiAs("other-register@queuebrew.test", "staff");
    try {
      await signIn(staff, "cashier@queuebrew.test", "staff");
      const page = await staff.newPage();
      await page.goto(surfaces.staff);
      await expect(page.getByRole("heading", { name: "Register" })).toBeVisible();
      const stat = (label: string) => page.locator("section div").filter({ has: page.getByText(label, { exact: true }) }).locator("strong");
      await expect(stat("Served today")).toHaveText("0");
      await expect(stat("Last payment")).toHaveText("None yet");
      await expect(page.getByRole("button", { name: "Undo last payment" })).toBeDisabled();
      await expect(page.getByRole("button", { name: "Decrease party size" })).toBeDisabled();

      await page.getByRole("button", { name: "Payment done" }).click();
      await expect(page.getByRole("status")).toHaveText("Payment recorded for 1 person.");
      await expect(stat("Served today")).toHaveText("1");
      await expect(stat("Last payment")).toHaveText(/^\d{2}:\d{2}$/);

      for (let press = 0; press < 2; press += 1) await page.getByRole("button", { name: "Increase party size" }).click();
      await expect(page.locator("[data-party-size]")).toHaveText("3");
      await page.getByRole("button", { name: "Payment done" }).click();
      await expect(page.getByRole("status")).toHaveText("Payment recorded for 3 people.");
      await expect(page.locator("[data-party-size]"), "the party size resets after each payment").toHaveText("1");
      await expect(stat("Served today")).toHaveText("4");
      await hideDevOverlay(page);
      await page.screenshot({ path: testInfo.outputPath("staff-payments.png"), fullPage: true });

      // Undo removes only the caller's latest payment.
      expect((await other.post("/api/payments/undo")).status(), "another register has nothing to undo").toBe(409);
      await page.getByRole("button", { name: "Undo last payment" }).click();
      await expect(page.getByRole("status")).toHaveText("Removed the last payment (3 people).");
      await expect(stat("Served today")).toHaveText("1");
      const summary = await (await staff.request.get(`${surfaces.staff}/api/payments/today`)).json();
      expect(summary).toMatchObject({ payments: 1, peopleServed: 1, mode: "live" });

      // A retried press with the same event id is counted once.
      const eventId = crypto.randomUUID();
      expect((await other.post("/api/payments", { data: { partySize: 2, eventId } })).status()).toBe(201);
      const retry = await other.post("/api/payments", { data: { partySize: 2, eventId } });
      expect(retry.status()).toBe(200);
      expect(await retry.json()).toEqual({ duplicate: true });
      expect((await (await other.get("/api/payments/today")).json()).peopleServed).toBe(3);
    } finally {
      await Promise.all([staff.close(), other.dispose()]);
    }
  });

  test("payments matched first in, first out to entrance counts give measured waits", async ({ request }) => {
    const admin = await apiAs(ADMIN, "admin");
    try {
      const control = async (data: object) => {
        const response = await admin.post("/api/simulation", { data });
        expect(response.status()).toBe(200);
        return response.json();
      };
      // A fresh, paused simulated day keeps the arithmetic exact.
      await control({ enabled: true });
      const status = await control({ action: "next-day", paused: true });
      const clock = new Date(status.clock).getTime();
      const at = (minutes: number) => new Date(clock + minutes * 60_000).toISOString();
      const before = (await (await request.get(`${apiURL}/health`)).json()).samples;
      expect(before, "a new simulated day starts without payments").toBe(0);

      for (const [arrivals, minutes] of [[3, -10], [2, -9]]) {
        const crossing = await request.post(`${apiURL}/api/observations`, {
          data: { arrivals, eventId: crypto.randomUUID(), source: "simulation", recordedAt: at(minutes) },
          headers: SENSOR,
        });
        expect(crossing.status()).toBe(201);
      }
      const batch = { eventId: crypto.randomUUID(), payments: [{ paidAt: at(-8), partySize: 1 }, { paidAt: at(-6), partySize: 2 }] };
      const posted = await request.post(`${apiURL}/api/simulation/payments`, { data: batch, headers: SENSOR });
      expect(posted.status()).toBe(201);
      expect(await posted.json()).toEqual({ inserted: 2 });
      const repeated = await request.post(`${apiURL}/api/simulation/payments`, { data: batch, headers: SENSOR });
      expect(await repeated.json(), "retried batches are deduplicated").toEqual({ duplicate: true });
      const stale = await request.post(`${apiURL}/api/simulation/payments`, {
        data: { eventId: crypto.randomUUID(), payments: [{ paidAt: at(-60 * 25), partySize: 1 }] },
        headers: SENSOR,
      });
      expect(stale.status(), "paidAt must fall within the simulated day").toBe(400);

      // A group of two pays at the register on the paused simulated clock.
      const group = await admin.post("/api/payments", { data: { partySize: 2, eventId: crypto.randomUUID() } });
      expect(group.status()).toBe(201);
      expect(new Date((await group.json()).paidAt).getTime()).toBe(clock);
      expect(await (await admin.get("/api/payments/today")).json()).toMatchObject({
        payments: 3,
        peopleServed: 5,
        occupancy: 5,
        undoAvailable: true,
        mode: "simulation",
      });

      // Toggling the mode retrains: arrivals at -10, -10, -10, -9, -9 paid at -8, -6, -6, 0, 0.
      await control({ enabled: false });
      await control({ enabled: true });
      expect((await (await request.get(`${apiURL}/health`)).json()).samples).toBe(5);

      expect((await admin.post("/api/payments/undo")).status()).toBe(200);
      expect(await (await admin.get("/api/payments/today")).json()).toMatchObject({ payments: 2, peopleServed: 3, undoAvailable: false });
      await control({ enabled: false });
      await control({ enabled: true });
      expect((await (await request.get(`${apiURL}/health`)).json()).samples).toBe(3);

      await control({ paused: false });
      await control({ enabled: false });
      expect((await (await admin.get("/api/payments/today")).json()).mode, "simulated payments stay in simulation").toBe("live");
    } finally {
      await admin.dispose();
    }
  });

  test("ticket, staff, and sign-in pages fit phone and desktop layouts and pass accessibility checks", async ({ browser }, testInfo) => {
    async function audit(page: Page, label: string) {
      const horizontalOverflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      expect(horizontalOverflow, `${label} should not scroll horizontally`).toBeLessThanOrEqual(1);
      await hideDevOverlay(page);
      await page.screenshot({ path: testInfo.outputPath(`${label}.png`), fullPage: true });
      const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
      const violations = results.violations.map(({ id, nodes }) => ({
        id,
        nodes: nodes.map(({ target, any }) => ({ target, details: any.map(({ data }) => data) })),
      }));
      expect(violations, `${label}: ${JSON.stringify(violations, null, 2)}`).toEqual([]);
    }

    const signedOut = await browser.newContext({ reducedMotion: "reduce", viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
    try {
      const page = await signedOut.newPage();
      await page.goto(surfaces.ticket);
      await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
      await audit(page, "sign-in-mobile");
    } finally {
      await signedOut.close();
    }

    const mobile = await browser.newContext({ reducedMotion: "reduce", viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
    try {
      await signIn(mobile, "phone@queuebrew.test", "staff");
      const page = await mobile.newPage();
      await page.goto(surfaces.ticket);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await audit(page, "ticket-initial");
      await page.getByRole("button", { name: "Take a ticket" }).click();
      await expect(page.locator("[data-status='waiting']")).toHaveText("0 ahead of you");
      await audit(page, "ticket-active");
      await page.goto(surfaces.staff);
      await expect(page.getByRole("heading", { name: "Register" })).toBeVisible();
      await audit(page, "staff-register");
    } finally {
      await mobile.close();
    }

    const desktop = await browser.newContext({ reducedMotion: "reduce", viewport: { width: 1440, height: 900 } });
    try {
      await signIn(desktop, ADMIN, "admin");
      const page = await desktop.newPage();
      await page.goto(surfaces.ticket);
      const cards = page.locator("main section");
      await expect(cards).toHaveCount(2);
      const firstCard = await cards.nth(0).boundingBox();
      const secondCard = await cards.nth(1).boundingBox();
      expect(firstCard?.y).toBe(secondCard?.y);
      await audit(page, "ticket-desktop");
      await page.goto(surfaces.staff);
      await expect(page.getByRole("heading", { name: "Staff console" })).toBeVisible();
      await audit(page, "staff-desktop");
      await page.goto(surfaces.admin);
      await page.getByRole("button", { name: "Settings" }).click();
      await expect(page.getByRole("heading", { name: "People and roles" })).toBeVisible();
      await audit(page, "admin-settings-desktop");
    } finally {
      await desktop.close();
    }
  });

  test("rate limits refuse bursts per address and per user but never the sensor path", async ({ request }) => {
    // Sign-in is keyed by the forwarded client address; a separate address keeps its own budget.
    const burst = { "x-forwarded-for": "203.0.113.50" };
    for (let attempt = 0; attempt < 60; attempt += 1) {
      const response = await request.post(`${apiURL}/api/auth/dev-login`, { headers: burst, data: { email: "burst@queuebrew.test" } });
      expect(response.status(), `sign-in ${attempt + 1}`).toBe(200);
    }
    const refused = await request.post(`${apiURL}/api/auth/dev-login`, { headers: burst, data: { email: "burst@queuebrew.test" } });
    expect(refused.status()).toBe(429);
    expect(Number(refused.headers()["retry-after"])).toBeGreaterThan(0);
    expect((await request.post(`${apiURL}/api/auth/dev-login`, { headers: { "x-forwarded-for": "203.0.113.51" }, data: { email: "other@queuebrew.test" } })).status()).toBe(200);

    // Ticket actions are keyed by user. Taking a ticket again returns the active one, so a burst is harmless.
    const eager = await apiAs("eager@queuebrew.test", "student");
    const patient = await apiAs("patient@queuebrew.test", "student");
    try {
      const statuses = [];
      for (let attempt = 0; attempt < 20; attempt += 1) statuses.push((await eager.post("/api/tickets", { data: {} })).status());
      expect(statuses).toEqual([201, ...Array(19).fill(200)]);
      const limited = await eager.post("/api/tickets", { data: {} });
      expect(limited.status()).toBe(429);
      expect(await limited.text()).toContain("Too many requests");
      expect((await patient.post("/api/tickets", { data: {} })).status()).toBe(201);
      // Reads that pages poll stay available while writes are refused.
      expect((await eager.get("/api/dashboard")).status()).toBe(200);
    } finally {
      await Promise.all([eager.dispose(), patient.dispose()]);
    }

    // The bridge and virtual circuit post bursts of crossings; none of them may be refused.
    for (let index = 0; index < 150; index += 1) {
      const data = index % 2 === 0 ? { arrivals: 1 } : { departures: 1 };
      expect((await request.post(`${apiURL}/api/observations`, { headers: SENSOR, data })).status(), `observation ${index + 1}`).toBe(201);
    }
  });
});
