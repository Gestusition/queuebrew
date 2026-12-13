import { readdirSync } from "node:fs";
import { resolve } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { type APIRequestContext, type BrowserContext, expect, type Page, request as playwrightRequest, test } from "@playwright/test";
import { apiURL, surfaces } from "./playwright.config";

const SENSOR = { "x-sensor-token": "e2e-sensor-token" };
const ADMIN = "admin@queuebrew.test";
const coveredRoutes = [
  "GET /api/health",
  "GET /api/config",
  "POST /api/admin/config",
  "GET /api/admin/model",
  "GET /api/admin/shift-plan",
  "GET /api/admin/shift-plan/work-samples",
  "POST /api/admin/shift-plan/work-samples",
  "POST /api/admin/shift-plan",
  "POST /api/admin/shift-plan/actual-now",
  "POST /api/admin/shift-plan/actual/confirm",
  "POST /api/admin/shift-plan/auto",
  "GET /api/admin/users",
  "POST /api/admin/users",
  "GET /api/auth/session",
  "POST /api/auth/dev-login",
  "POST /api/auth/logout",
  "GET /api/auth/google/login",
  "GET /api/auth/google/callback",
  "POST /api/auth/device/start",
  "POST /api/auth/device/poll",
  "GET /api/dashboard",
  "POST /api/observations",
  "POST /api/simulation/observations",
  "GET /api/simulation",
  "POST /api/simulation",
  "GET /api/simulation/clock",
  "POST /api/payments",
  "POST /api/payments/undo",
  "GET /api/payments/today",
  "POST /api/simulation/payments",
].sort();
const coveredPages: Record<keyof typeof surfaces, string[]> = {
  staff: ["/"],
  admin: ["/", "/staff"],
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
  // The session cookie belongs to the host, so one sign-in covers the staff and admin ports.
  const response = await context.request.post(`${surfaces.staff}/api/auth/dev-login`, { data: { email, role } });
  expect(response.status()).toBe(200);
}

function hideDevOverlay(page: Page) {
  return page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
}

const ACTUAL_NOW = "/api/admin/shift-plan/actual-now";
const CONFIRM_ACTUAL = "/api/admin/shift-plan/actual/confirm";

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
    const config = await (await request.get(`${apiURL}/api/config`)).json();
    expect(config.mode).toBe("live");
    expect(config.profile.stations.map((station: { id: string; staff: number }) => [station.id, station.staff]), "one serving counter and the register").toEqual([["serving", 2], ["payment", 1]]);
    expect(config.profile).toMatchObject({ waitAlertMinutes: 10 });
    const session = await (await request.get(`${apiURL}/api/auth/session`)).json();
    expect(session).toMatchObject({ user: null, providers: { google: false, googleDevice: false } });

    // Signed-out requests are rejected.
    for (const path of ["/api/dashboard", "/api/admin/model", "/api/admin/shift-plan", "/api/payments/today", "/api/simulation", "/api/admin/users"]) {
      expect((await request.get(`${apiURL}${path}`)).status(), path).toBe(401);
    }
    expect((await request.post(`${apiURL}/api/observations`, { data: { arrivals: 1 } })).status()).toBe(401);
    expect((await request.post(`${apiURL}/api/payments`, { data: { partySize: 1 } })).status()).toBe(401);
    expect((await request.post(`${apiURL}/api/payments/undo`)).status()).toBe(401);
    expect((await request.post(`${apiURL}${ACTUAL_NOW}`, { data: { serving: 3, payment: 2 } })).status()).toBe(401);
    expect((await request.post(`${apiURL}${CONFIRM_ACTUAL}`, { data: { date: "2026-01-05" } })).status()).toBe(401);
    const simulatedPayments = { eventId: crypto.randomUUID(), payments: [{ paidAt: new Date().toISOString(), partySize: 1 }] };
    expect((await request.post(`${apiURL}/api/simulation/payments`, { data: simulatedPayments })).status(), "the circuit needs the sensor token").toBe(401);
    expect((await request.post(`${apiURL}/api/simulation/payments`, { data: simulatedPayments, headers: SENSOR })).status(), "only while simulation mode is on").toBe(409);
    const simulatedEntries = { eventId: crypto.randomUUID(), entries: [{ recordedAt: new Date().toISOString() }] };
    expect((await request.post(`${apiURL}/api/simulation/observations`, { data: simulatedEntries })).status(), "the circuit needs the sensor token").toBe(401);
    expect((await request.post(`${apiURL}/api/simulation/observations`, { data: simulatedEntries, headers: SENSOR })).status(), "only while simulation mode is on").toBe(409);

    // Google flows are unavailable without configured clients.
    expect((await request.get(`${apiURL}/api/auth/google/login?origin=${encodeURIComponent(surfaces.staff)}`, { maxRedirects: 0 })).status()).toBe(503);
    expect((await request.post(`${apiURL}/api/auth/device/start`)).status()).toBe(503);
    expect((await request.post(`${apiURL}/api/auth/device/poll`, { data: { loginId: "unknown-login-id" } })).status()).toBe(410);
    const callback = await request.get(`${apiURL}/api/auth/google/callback?state=unknown&code=x`, { maxRedirects: 0 });
    expect(callback.status()).toBe(302);
    expect(callback.headers().location).toBe("/?signin=expired");

    const student = await apiAs("reader@queuebrew.test", "student");
    const admin = await apiAs(ADMIN, "student");
    try {
      expect((await (await admin.get("/api/auth/session")).json()).user.role, "ADMIN_EMAILS always sign in as admin").toBe("admin");
      const initial = await (await student.get("/api/dashboard")).json();
      expect(initial).toMatchObject({ hasData: false, lastEntryAt: null, exitsToday: 0, heatmap: [] });
      expect(initial.estimate, "no earlier day with payments: the plain model").toMatchObject({ method: "model", paceFactor: null, payRatio: null, paidToday: 0 });
      expect(initial.estimate).toMatchObject({
        entriesToday: 0, entriesLast15: 0, staffSource: "usual", waitAlertMinutes: 10, longWait: false,
      });
      expect(["ready", "closed"]).toContain(initial.estimate.status);
      expect(initial.estimate.staff, "no measured days: the usual staff").toEqual({ serving: 2, payment: 1 });
      expect(initial.estimate.plan, "plans come from measurements only").toMatchObject({ measured: false, needed: null, expectedToday: null, slots: [] });
      expect((await student.get("/api/admin/model")).status()).toBe(403);
      expect((await student.get("/api/admin/shift-plan")).status()).toBe(403);
      expect((await student.post(ACTUAL_NOW, { data: { serving: 3, payment: 2 } })).status()).toBe(403);
      expect((await student.post(CONFIRM_ACTUAL, { data: { date: "2026-01-05" } })).status()).toBe(403);
      expect((await student.get("/api/payments/today")).status()).toBe(403);
      expect((await student.post("/api/payments", { data: { partySize: 1 } })).status()).toBe(403);
      expect((await student.post("/api/payments/undo")).status()).toBe(403);
      const { waitMinutes, throughMinutes, plan: todayPlan, actions, ...today } = await (await admin.get("/api/payments/today")).json();
      // Door to register: closed (null) or the walk plus service with no queue.
      expect([null, 1.1], "no entries yet: only the walk and service").toContain(throughMinutes);
      expect(todayPlan.now.serving, "the staff console shows today's staffing").toBeGreaterThanOrEqual(2);
      expect(Array.isArray(actions)).toBe(true);
      expect(today).toEqual({
        payments: 0, peopleServed: 0, lastPaymentAt: null, waitAlertMinutes: 10, longWait: false, undoAvailable: false, maxPartySize: 10, mode: "live",
      });
      expect([null, 0], "no entries yet: no wait, or closed").toContain(waitMinutes);
      expect((await admin.post("/api/payments/undo")).status(), "nothing to undo yet").toBe(409);
      for (const partySize of [0, 11, 1.5, "2"]) {
        const invalid = await admin.post("/api/payments", { data: { partySize } });
        expect(invalid.status(), `party size ${partySize}`).toBe(400);
        expect(await invalid.text()).toContain("Invalid payment");
      }
      expect((await student.post("/api/admin/config", { data: config.stored })).status()).toBe(403);

      expect(await (await admin.get("/api/admin/model")).json()).toEqual({
        mode: "live",
        historyDays: 30,
        days: 0,
        serviceMinutes: 0.8,
        walkMinutes: 0.33,
        payRatio: null,
        overall: {
          count: 0, measuredMinutes: null, estimateMinutes: null, maeMinutes: null, biasMinutes: null,
          calibratedMinutes: null, calibratedMaeMinutes: null, calibratedBiasMinutes: null,
        },
        halfHours: [],
        simulationMaeMinutes: 0.503,
        modelError: null,
      });

      // Shift plans: the usual staff until a plan is saved for the date.
      expect(await (await admin.get("/api/admin/shift-plan?date=2026-01-05")).json()).toMatchObject({
        date: "2026-01-05", mode: "live", source: "usual", saved: false, rows: [], previous: null, maxStaff: 6, autoStaffing: true,
        actual: null, effectiveSource: "usual",
      });
      expect((await admin.post(CONFIRM_ACTUAL, { data: { date: "2026-01-05" } })).status()).toBe(404);
      expect((await admin.post(ACTUAL_NOW, { data: { serving: 3, payment: 2, expectedMode: "simulation" } })).status()).toBe(409);
      for (const [serving, payment] of [[0, 2], [3, 7], [true, 2], [3, 1.5]]) {
        expect((await admin.post(ACTUAL_NOW, { data: { serving, payment } })).status()).toBe(400);
      }
      const overlap = await admin.post("/api/admin/shift-plan", { data: { date: "2026-01-05", rows: [
        { station: "serving", start: "12:00", end: "13:00", staff: 2 },
        { station: "serving", start: "12:30", end: "13:30", staff: 3 },
      ] } });
      expect(overlap.status()).toBe(400);
      expect(await overlap.text()).toContain("Shifts at the serving station overlap");
      for (const row of [
        { station: "grill", start: "12:00", end: "13:00", staff: 2 },
        { station: "serving", start: "13:00", end: "12:00", staff: 2 },
        { station: "serving", start: "12:00", end: "13:00", staff: 0 },
        { station: "serving", start: "12:00", end: "13:00", staff: 7 },
      ]) {
        expect((await admin.post("/api/admin/shift-plan", { data: { date: "2026-01-05", rows: [row] } })).status(), JSON.stringify(row)).toBe(400);
      }
      expect((await student.post("/api/admin/shift-plan", { data: { date: "2026-01-05", rows: [] } })).status()).toBe(403);
      const plan = [
        { station: "payment", start: "12:00", end: "12:30", staff: 2 },
        { station: "serving", start: "12:00", end: "13:00", staff: 2 },
      ];
      const saved = await (await admin.post("/api/admin/shift-plan", { data: { date: "2026-01-05", rows: plan } })).json();
      expect(saved).toMatchObject({ saved: true, updatedBy: ADMIN, rows: [plan[1], plan[0]] });
      expect((await (await admin.get("/api/admin/shift-plan?date=2026-01-06")).json()).previous, "a new date offers the latest earlier plan")
        .toEqual({ date: "2026-01-05", rows: [plan[1], plan[0]] });
      expect((await admin.get("/api/admin/shift-plan?date=tomorrow")).status()).toBe(400);
      expect(await (await admin.get("/api/simulation")).json()).toEqual({ enabled: false });
      expect((await admin.post("/api/simulation", { data: { speed: 10 } })).status()).toBe(409);
      expect((await request.get(`${apiURL}/api/simulation/clock`, { headers: SENSOR })).status()).toBe(409);

      const invalidProfile = await admin.post("/api/admin/config", { data: { ...config.stored, closeTime: config.stored.openTime } });
      expect(invalidProfile.status()).toBe(400);
      expect(await invalidProfile.text()).toContain("Closing time must be after opening time");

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
      for (const url of [surfaces.staff, surfaces.admin]) {
        await page.goto(url);
        await expect(page.getByRole("heading", { name: "Sign in to QueueBrew" })).toBeVisible();
        await expect(page.getByText("Google sign-in is not configured on this server yet.")).toBeVisible();
        await expect(page.locator("body"), "the sign-in page offers only Google").not.toContainText(/development|password/i);
        await expect(page.getByRole("textbox")).toHaveCount(0);
      }
      // Students keep their role but no surface is open to them.
      await signIn(context, "walk-in@queuebrew.test", "student");
      await page.goto(surfaces.staff);
      await expect(page.getByRole("heading", { name: "No access" })).toBeVisible();
      await expect(page.getByText("signed in as student", { exact: false })).toBeVisible();
      await page.goto(surfaces.admin);
      await expect(page.getByRole("heading", { name: "No access" })).toBeVisible();
      await page.getByRole("button", { name: "Sign in with another account" }).click();
      await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
      await page.goto(surfaces.staff);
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
      const monthlyBreakdown = await page.getByRole("region", { name: "Door entries by service period over the last 30 days" }).innerText();
      expect(monthlyBreakdown).toContain("Peak");
      const monthlyChart = await page.getByRole("img", { name: "Door entries per day over the last 30 days" }).locator("path").getAttribute("d");
      const estimatedWait = page.locator("section").filter({ has: page.getByText("Estimated time to pay", { exact: true }) }).locator("strong");
      await expect(estimatedWait).toHaveText("7.5 min");
      await hideDevOverlay(page);
      await page.screenshot({ path: testInfo.outputPath("dashboard-demo-30.png"), fullPage: true });
      await page.getByRole("button", { name: "Dashboard date range" }).click();
      await page.getByRole("menuitemradio", { name: "Last 7 days" }).click();
      const weeklyBreakdown = await page.getByRole("region", { name: "Door entries by service period over the last 7 days" }).innerText();
      const weeklyChart = await page.getByRole("img", { name: "Door entries per day over the last 7 days" }).locator("path").getAttribute("d");
      expect(weeklyBreakdown).not.toBe(monthlyBreakdown);
      expect(weeklyChart).not.toBe(monthlyChart);
      await expect(estimatedWait).toHaveText("7.5 min");
      await page.screenshot({ path: testInfo.outputPath("dashboard-demo-7.png"), fullPage: true });
      await page.getByRole("button", { name: "Patterns" }).click();
      await expect(page.getByRole("heading", { name: "Entries by hour" })).toBeVisible();
      await expect(page.getByText("11:00", { exact: true })).toBeVisible();
      await page.getByRole("button", { name: "Model" }).click();
      await expect(page.getByRole("heading", { name: "Register check", exact: true })).toBeVisible();
      await expect(page.getByRole("cell", { name: "12:00" }), "demo register check by half-hour").toBeVisible();
      expect((await (await context.request.get(`${surfaces.admin}/api/admin/model`)).json()).overall.count, "demo data stays in the browser").toBe(0);
      await page.reload();
      await expect(page.getByText("Demo mode", { exact: true })).toBeVisible();
      expect((await (await context.request.get(`${surfaces.admin}/api/dashboard`)).json()).hasData).toBe(false);
      await page.getByRole("button", { name: "Settings" }).click();
      await page.getByRole("switch", { name: "Enable demo mode" }).click();
      await page.getByRole("button", { name: "Dashboard", exact: true }).click();
      await expect(page.getByText("Waiting for live sensor readings.", { exact: false })).toBeVisible();
      await expect(page.getByRole("link", { name: "Get a queue ticket" })).toHaveCount(0);
      await page.getByRole("link", { name: "Open staff console" }).click();
      await expect(page.getByRole("heading", { name: "Staff console" })).toBeVisible();
      await expect(page.getByRole("button", { name: "Payment done" })).toBeVisible();
    } finally {
      await context.close();
    }
  });

  test("door entries need the sensor token, survive retries, and update the live counts", async ({ browser, request }) => {
    const eventId = crypto.randomUUID();
    const crossing = { arrivals: 2, departures: 0, eventId };
    expect((await request.post(`${apiURL}/api/observations`, { data: crossing })).status()).toBe(401);
    expect((await request.post(`${apiURL}/api/observations`, { data: crossing, headers: { "x-sensor-token": "wrong" } })).status()).toBe(401);
    expect((await request.post(`${apiURL}/api/observations`, { data: { arrivals: -1 }, headers: SENSOR })).status()).toBe(400);
    for (const extra of [{ recordedAt: new Date().toISOString() }, { source: "simulation" }, { observedWaitMinutes: 3 }]) {
      const refused = await request.post(`${apiURL}/api/observations`, { data: { arrivals: 1, ...extra }, headers: SENSOR });
      expect(refused.status(), `the sensor path refuses ${Object.keys(extra)[0]}`).toBe(400);
    }

    const accepted = await request.post(`${apiURL}/api/observations`, { data: crossing, headers: SENSOR });
    expect(accepted.status()).toBe(201);
    expect(await accepted.json()).toEqual({ recorded: true });
    const retry = await request.post(`${apiURL}/api/observations`, { data: crossing, headers: SENSOR });
    expect(retry.status()).toBe(200);
    expect(await retry.json()).toEqual({ duplicate: true });

    const context = await browser.newContext();
    try {
      await signIn(context, "counter@queuebrew.test", "staff");
      const page = await context.newPage();
      await page.goto(surfaces.staff);
      const wait = page.locator("section div").filter({ has: page.getByText("Estimated time to pay", { exact: true }) }).locator("strong");
      await expect(wait).toHaveText(/^(\d+ s|\d+(\.\d)? min|No estimate)$/);
      const departure = await request.post(`${apiURL}/api/observations`, {
        data: { arrivals: 0, departures: 1, eventId: crypto.randomUUID() },
        headers: SENSOR,
      });
      expect(departure.status(), "exits are stored as raw readings").toBe(201);
      const dashboard = await (await context.request.get(`${surfaces.staff}/api/dashboard`)).json();
      expect(dashboard, "exits are counted for today on their own").toMatchObject({ hasData: true, dataSource: "sensor", exitsToday: 1 });
      expect(dashboard.estimate, "exits do not change the entry counts").toMatchObject({ entriesToday: 2, entriesLast15: 2 });
      expect(dashboard.heatmap.reduce((sum: number, cell: { entries: number }) => sum + cell.entries, 0)).toBe(2);
    } finally {
      await context.close();
    }

    const admin = await browser.newContext();
    try {
      await signIn(admin, ADMIN, "admin");
      const page = await admin.newPage();
      await page.goto(surfaces.admin);
      const entriesToday = page.locator("section").filter({ has: page.getByText("Entries today", { exact: true }) }).locator("strong");
      await expect(entriesToday, "today's entries, of the customers expected when any are").toHaveText(/^2( of \d+)?$/);
      const exitsToday = page.locator("section").filter({ has: page.getByText("Exits today", { exact: true }) }).locator("strong");
      await expect(exitsToday, "today's exits shown beside the entries").toHaveText("1");
      await expect(page.getByText("Waiting for live sensor readings.", { exact: false })).toHaveCount(0);
    } finally {
      await admin.close();
    }
  });

  test("admins edit the cafeteria profile and the shift plan, and manage roles", async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width: 1280, height: 1000 } });
    try {
      await signIn(context, ADMIN, "admin");
      const page = await context.newPage();
      await page.goto(surfaces.admin);
      await page.getByRole("button", { name: "Settings" }).click();
      await expect(page.getByRole("heading", { name: "Cafeteria profile" })).toBeVisible();
      await expect(page.getByRole("heading", { name: "Simulation" })).toHaveCount(0);
      await page.getByRole("spinbutton", { name: /^Long wait alert/ }).fill("12");
      await expect(page.getByRole("spinbutton", { name: /^Door to line walk/ })).toHaveValue("20");
      await page.getByLabel("Main dish name").fill("Main course");
      await expect(page.getByLabel("Soup seconds per customer")).toHaveValue("6.1");
      await expect(page.getByLabel("Side dish seconds per customer")).toHaveValue("8.72");
      // Expected customers and the arrival pattern follow measured days by default; with none yet, the entered values stay editable.
      for (const name of ["Automatic expected customers", "Automatic arrival pattern"]) {
        await expect(page.getByRole("switch", { name })).toHaveAttribute("aria-checked", "true");
      }
      await expect(page.getByText("No measured days yet:", { exact: false })).toHaveCount(2);
      await expect(page.getByRole("spinbutton", { name: "Monday" })).toBeEditable();
      await page.getByRole("switch", { name: "Automatic arrival pattern" }).click();
      await page.getByRole("button", { name: "Save profile" }).click();
      await expect(page.getByText("Settings saved.", { exact: false })).toBeVisible();
      const saved = await (await context.request.get(`${surfaces.admin}/api/config`)).json();
      expect(saved.profile.waitAlertMinutes).toBe(12);
      expect(saved.stored).toMatchObject({ autoDailyCustomers: true, autoArrivalPattern: false });
      expect(saved.measured).toMatchObject({ days: 0, dailyCustomers: {}, arrivalShares: null });
      expect(saved.profile.stations[0]).toMatchObject({ id: "serving", staff: 2 });
      expect(saved.profile.stations[0].tasks.map((task: { id: string }) => task.id)).toEqual(["soup", "side", "main"]);
      expect(saved.profile.stations[0].tasks[2]).toEqual({ id: "main", name: "Main course", seconds: 19.26, sdSeconds: 4 });

      await page.getByLabel("Closing time").fill("05:00");
      await page.getByRole("button", { name: "Save profile" }).click();
      await expect(page.getByText("Closing time must be after opening time", { exact: false })).toBeVisible();
      await page.getByRole("button", { name: "Discard changes" }).click();

      await page.getByLabel("Add by email before first sign-in").fill("new-staff@queuebrew.test");
      await page.getByRole("button", { name: "Save role" }).click();
      await expect(page.getByText("new-staff@queuebrew.test is now staff.")).toBeVisible();
      await expect(page.getByLabel("Role for new-staff@queuebrew.test")).toHaveValue("staff");

      // Without measured days there is no automatic plan or expected count; the usual staff apply.
      await page.getByRole("button", { name: "Shifts", exact: true }).click();
      const automatic = page.getByRole("switch", { name: "Plan the staff automatically" });
      await expect(automatic).toHaveAttribute("aria-checked", "true");
      await expect(page.getByText("No measured days yet.", { exact: false })).toBeVisible();
      const unmeasured = await (await context.request.get(`${surfaces.admin}/api/admin/shift-plan`)).json();
      expect(unmeasured).toMatchObject({ source: "usual", autoStaffing: true, rows: [], suggestion: { measured: false, expectedCustomers: null, slots: [] } });
      expect((await (await context.request.get(`${surfaces.admin}/api/admin/shift-plan?date=2026-01-05`)).json()).suggestion.measured).toBe(false);
      await page.getByRole("button", { name: "Dashboard", exact: true }).click();
      await expect(page.getByText("The daily plan is built from measured days only.", { exact: false })).toBeVisible();
      await page.getByRole("button", { name: "Shifts", exact: true }).click();

      // A plan saved by hand replaces it for the day, until the automatic plan is chosen again.
      const removeButtons = page.getByRole("button", { name: /^Remove shift/ });
      while (await removeButtons.count()) await removeButtons.first().click();
      await page.getByRole("button", { name: "Add shift" }).click();
      const plannedShiftEditor = page.locator('[aria-labelledby="shift-plan-heading"]');
      await plannedShiftEditor.getByRole("combobox", { name: "Station" }).selectOption("serving");
      await page.getByLabel("From").fill("11:30");
      await page.getByLabel("To", { exact: true }).fill("13:00");
      await page.getByLabel("Staff", { exact: true }).fill("3");
      await page.getByRole("button", { name: "Save shift plan" }).click();
      await expect(page.getByRole("status")).toContainText("Shift plan saved for");
      await expect(page.getByText(`Plan saved by hand by ${ADMIN}`, { exact: false })).toBeVisible();
      const today = await (await context.request.get(`${surfaces.admin}/api/admin/shift-plan`)).json();
      expect(today).toMatchObject({ source: "manual", saved: true, rows: [{ station: "serving", start: "11:30", end: "13:00", staff: 3 }] });
      expect(today.date).toBe(today.today);
      await page.getByLabel("To", { exact: true }).fill("11:00");
      await page.getByRole("button", { name: "Save shift plan" }).click();
      await expect(page.getByRole("status")).toContainText("Shift end must be after its start");
      await page.getByRole("button", { name: "Use automatic plan" }).click();
      await expect(page.getByRole("status")).toContainText("Saved plan removed");
      expect((await (await context.request.get(`${surfaces.admin}/api/admin/shift-plan`)).json()).source, "no measured days yet").toBe("usual");

      // Turned off, the page says the usual staff apply; turned back on, it waits for measurements again.
      await automatic.click();
      await expect(automatic).toHaveAttribute("aria-checked", "false");
      await expect(page.getByText("Estimates use the usual staff of every station.", { exact: false })).toBeVisible();
      expect((await (await context.request.get(`${surfaces.admin}/api/config`)).json()).profile.autoStaffing).toBe(false);
      await automatic.click();
      await expect(automatic).toHaveAttribute("aria-checked", "true");
      await expect(page.getByText("the automatic plan needs measured days", { exact: false })).toBeVisible();
    } finally {
      await context.close();
    }
  });

  test("admins switch simulation mode on and off without mixing simulated and live records", async ({ browser, request }, testInfo) => {
    const admin = await browser.newContext({ viewport: { width: 1280, height: 1000 } });
    try {
      await signIn(admin, ADMIN, "admin");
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

      // The virtual circuit reads the clock and the day's plan with the sensor token, then posts tagged entries.
      const clock = await (await request.get(`${apiURL}/api/simulation/clock`, { headers: SENSOR })).json();
      expect(clock).toMatchObject({ enabled: true, paused: false });
      expect(Array.isArray(clock.shiftPlan), "the simulated day's automatic plan").toBe(true);
      const simulated = await request.post(`${apiURL}/api/simulation/observations`, {
        data: { eventId: crypto.randomUUID(), entries: [{ recordedAt: clock.clock, arrivals: 7 }] },
        headers: SENSOR,
      });
      expect(simulated.status()).toBe(201);
      expect(await simulated.json()).toEqual({ inserted: 1 });
      const dashboard = await (await admin.request.get(`${surfaces.admin}/api/dashboard`)).json();
      expect(dashboard).toMatchObject({ dataSource: "simulation", estimate: { entriesToday: 7 } });

      // A real counter that stays connected keeps writing live data.
      const live = await request.post(`${apiURL}/api/observations`, { data: { arrivals: 1, eventId: crypto.randomUUID() }, headers: SENSOR });
      expect(live.status()).toBe(201);
      expect((await (await admin.request.get(`${surfaces.admin}/api/dashboard`)).json()).estimate.entriesToday).toBe(7);

      const slider = page.getByRole("slider", { name: /Simulation speed/ });
      await slider.fill("8");
      await expect.poll(async () => (await (await admin.request.get(`${surfaces.admin}/api/simulation`)).json()).speed).toBe(60);
      await page.getByRole("button", { name: "Pause" }).click();
      await expect(page.getByRole("button", { name: "Resume" })).toBeVisible();
      await hideDevOverlay(page);
      await page.screenshot({ path: testInfo.outputPath("admin-simulation.png"), fullPage: true });

      await page.getByRole("button", { name: "Resume" }).click();
      await simulationSwitch.click();
      await expect(simulationSwitch).toHaveAttribute("aria-checked", "false");
      await expect(page.getByRole("heading", { name: "Simulation" })).toHaveCount(0);
      expect((await request.get(`${apiURL}/api/simulation/clock`, { headers: SENSOR })).status()).toBe(409);
      expect((await (await admin.request.get(`${surfaces.admin}/api/dashboard`)).json())).toMatchObject({ dataSource: "sensor", estimate: { entriesToday: 3 } });
      const rejected = await request.post(`${apiURL}/api/simulation/observations`, {
        data: { eventId: crypto.randomUUID(), entries: [{ recordedAt: clock.clock }] },
        headers: SENSOR,
      });
      expect(rejected.status(), "the circuit cannot write while simulation mode is off").toBe(409);
    } finally {
      await admin.close();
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

  test("payments matched first in, first out to door entries check the wait estimate, and long waits alert staff", async ({ browser, request }, testInfo) => {
    test.setTimeout(100_000);
    const admin = await apiAs(ADMIN, "admin");
    try {
      const control = async (data: object) => {
        const response = await admin.post("/api/simulation", { data });
        expect(response.status()).toBe(200);
        return response.json();
      };
      const check = async () => (await (await admin.get("/api/admin/model")).json());
      // A fresh simulated day, run on to just past 11:40 and paused, keeps the arithmetic exact.
      await control({ enabled: true });
      let status = await control({ action: "next-day", paused: true, speed: 300 });
      const local = status.localClock as string;
      const at = (clock: string) => new Date(`${local.slice(0, 10)}T${clock}${local.slice(-6)}`);
      await control({ paused: false });
      await expect.poll(async () => new Date((await (await admin.get("/api/simulation")).json()).clock).getTime(), { timeout: 20_000 })
        .toBeGreaterThan(at("11:40:00").getTime());
      status = await control({ paused: true });
      const now = new Date(status.clock);
      expect((await check()).overall.count, "a new simulated day starts without payments").toBe(0);

      // The day's simulation plan reaches the circuit and stays out of the live plan of that date.
      const day = local.slice(0, 10);
      const plan = [{ station: "serving", start: "11:30", end: "13:00", staff: 3 }];
      expect((await admin.post("/api/admin/shift-plan", { data: { date: day, rows: plan } })).status()).toBe(200);
      expect((await (await request.get(`${apiURL}/api/simulation/clock`, { headers: SENSOR })).json()).shiftPlan).toEqual(plan);
      const planned = (await (await admin.get("/api/dashboard")).json()).estimate;
      expect(planned.staff).toEqual({ serving: 3, payment: 1 });
      // The dashboard and staff console read the day's plan: staffing now, and the next change at 13:00.
      expect(planned.plan).toMatchObject({ source: "manual", now: { serving: 3, payment: 1 }, next: { at: "13:00", serving: 2, payment: 1 } });
      expect(planned.plan, "no earlier measured day and no entries yet: nothing is estimated from the profile").toMatchObject({ measured: false, needed: null, slots: [] });

      // Times relative to the paused clock keep the register busy: it is never idle for 3 minutes.
      const ago = (minutes: number) => new Date(now.getTime() - minutes * 60_000);
      const entries = { eventId: crypto.randomUUID(), entries: [
        { recordedAt: ago(8).toISOString(), arrivals: 3 },
        { recordedAt: ago(7).toISOString(), arrivals: 2 },
      ] };
      const posted = await request.post(`${apiURL}/api/simulation/observations`, { data: entries, headers: SENSOR });
      expect(await posted.json()).toEqual({ inserted: 2 });
      expect(await (await request.post(`${apiURL}/api/simulation/observations`, { data: entries, headers: SENSOR })).json(),
        "retried entry batches are deduplicated").toEqual({ duplicate: true });
      const staleEntry = await request.post(`${apiURL}/api/simulation/observations`, {
        data: { eventId: crypto.randomUUID(), entries: [{ recordedAt: new Date(now.getTime() - 25 * 3_600_000).toISOString() }] },
        headers: SENSOR,
      });
      expect(staleEntry.status(), "recordedAt must fall within the simulated day").toBe(400);
      expect(await staleEntry.text()).toContain("Invalid observation");

      const batch = { eventId: crypto.randomUUID(), payments: [
        { paidAt: ago(4.5).toISOString(), partySize: 1 },
        { paidAt: ago(2.5).toISOString(), partySize: 2 },
      ] };
      const paid = await request.post(`${apiURL}/api/simulation/payments`, { data: batch, headers: SENSOR });
      expect(paid.status()).toBe(201);
      expect(await paid.json()).toEqual({ inserted: 2 });
      expect(await (await request.post(`${apiURL}/api/simulation/payments`, { data: batch, headers: SENSOR })).json(),
        "retried batches are deduplicated").toEqual({ duplicate: true });
      const stale = await request.post(`${apiURL}/api/simulation/payments`, {
        data: { eventId: crypto.randomUUID(), payments: [{ paidAt: new Date(now.getTime() - 25 * 3_600_000).toISOString(), partySize: 1 }] },
        headers: SENSOR,
      });
      expect(stale.status(), "paidAt must fall within the simulated day").toBe(400);

      // A group of two pays at the register on the paused simulated clock.
      const group = await admin.post("/api/payments", { data: { partySize: 2, eventId: crypto.randomUUID() } });
      expect(group.status()).toBe(201);
      expect(new Date((await group.json()).paidAt).getTime()).toBe(now.getTime());
      const today = await (await admin.get("/api/payments/today")).json();
      expect(today).toMatchObject({ payments: 3, peopleServed: 5, undoAvailable: true, mode: "simulation" });
      expect(typeof today.waitMinutes).toBe("number");

      // Entries 8 minutes ago x3 and 7 minutes ago x2 are paid 4.5 and 2.5 minutes ago and now; service and the
      // 20-second door to line walk are excluded.
      const service = 0.795 + 20 / 60;
      const measured = [8 - 4.5, 8 - 2.5, 8 - 2.5, 7, 7].map((wait) => Math.max(0, wait - service));
      const full = await check();
      expect(full).toMatchObject({ mode: "simulation", days: 1, serviceMinutes: 0.8, walkMinutes: 0.33, modelError: null });
      expect(full.overall.count).toBe(5);
      expect(full.overall.measuredMinutes).toBeCloseTo(measured.reduce((sum, value) => sum + value, 0) / 5, 1);
      expect(full.halfHours.map((row: { start: string; count: number }) => [row.start, row.count])).toEqual([["11:30", 5]]);
      expect(full.overall.maeMinutes).toBeGreaterThanOrEqual(0);

      expect((await admin.post("/api/payments/undo")).status()).toBe(200);
      expect(await (await admin.get("/api/payments/today")).json()).toMatchObject({ payments: 2, peopleServed: 3, undoAvailable: false });
      expect((await check()).overall.count).toBe(3);

      // A burst at the door pushes the estimate over the profile's alert, and both apps show it without any setup.
      const burst = Array.from({ length: 120 }, (_, index) => ({ recordedAt: new Date(at("11:37:00").getTime() + index * 1_000).toISOString() }));
      expect((await request.post(`${apiURL}/api/simulation/observations`, { data: { eventId: crypto.randomUUID(), entries: burst }, headers: SENSOR })).status()).toBe(201);
      const crowded = await (await admin.get("/api/payments/today")).json();
      expect(crowded, "the profile test set the alert to 12 minutes").toMatchObject({ longWait: true, waitAlertMinutes: 12 });
      expect(crowded.waitMinutes).toBeGreaterThanOrEqual(12);
      const alertContext = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
      try {
        await signIn(alertContext, "alerted@queuebrew.test", "staff");
        const page = await alertContext.newPage();
        await page.goto(surfaces.staff);
        const longWait = page.getByRole("alert").filter({ hasText: "Long wait" });
        await expect(longWait).toContainText(`Long wait: about ${Math.round(crowded.waitMinutes)} min`);
        await hideDevOverlay(page);
        await page.screenshot({ path: testInfo.outputPath("staff-long-wait.png"), fullPage: true });
        await signIn(alertContext, ADMIN, "admin");
        await page.goto(surfaces.admin);
        const todo = page.getByRole("list", { name: "What to do now" });
        await expect(todo).toContainText("Long wait: about");
        await expect(todo).toContainText("Send one more person to the");
        await expect(page.getByRole("heading", { name: "Daily plan" }), "no measured day before this simulated day").toBeVisible();
        await expect(todo, "the live door counts call for more people now").toContainText("Add people now:");
        await expect(page.locator("section").filter({ has: page.getByText("Staff needed", { exact: true }) }).locator("strong").first()).toHaveText(/^\d+ \/ \d+$/);
        await hideDevOverlay(page);
        await page.screenshot({ path: testInfo.outputPath("admin-long-wait.png"), fullPage: true });

        // Admins can adjust current staffing directly from the Staff now card during service.
        const staffNow = page.locator("section").filter({ has: page.getByText("Staff now", { exact: true }) });
        await expect(staffNow.locator("strong")).toHaveText("3 / 1");
        await staffNow.getByRole("button", { name: "Change staff now" }).click();
        await expect(staffNow.getByLabel("Serving counter")).toBeFocused();
        await staffNow.getByLabel("Serving counter").fill("4");
        await staffNow.getByLabel("Register").fill("2");
        await staffNow.getByRole("button", { name: /^Save from \d{2}:\d{2}$/ }).click();
        await expect(staffNow.getByRole("status")).toContainText("Saved from");
        await expect(staffNow.locator("strong")).toHaveText("4 / 2");
        const updatedPlan = await (await admin.get(`/api/admin/shift-plan?date=${day}`)).json();
        const effectiveFrom = (status.localClock as string).slice(11, 16);
        expect(updatedPlan).toMatchObject({
          source: "manual", saved: true, rows: plan, effectiveSource: "actual",
          actual: { confirmedAt: null, confirmedBy: null, rows: [
            { station: "serving", start: effectiveFrom, end: "15:00", staff: 4 },
            { station: "payment", start: effectiveFrom, end: "15:00", staff: 2 },
          ] },
        });
        expect((await admin.post(CONFIRM_ACTUAL, { data: { date: day, expectedMode: "simulation" } })).status()).toBe(409);
        const circuit = await (await request.get(`${apiURL}/api/simulation/clock`, { headers: SENSOR })).json();
        expect(circuit.shiftPlan).toEqual(expect.arrayContaining([
          expect.objectContaining({ station: "serving", start: "11:30", end: effectiveFrom, staff: 3 }),
          ...updatedPlan.actual.rows,
        ]));
        expect((await (await admin.get("/api/dashboard")).json()).estimate).toMatchObject({
          staffSource: "actual", staff: { serving: 4, payment: 2 }, plan: { now: { serving: 4, payment: 2 } },
        });
        const staffPage = await alertContext.newPage();
        await staffPage.goto(surfaces.staff);
        const nowRow = staffPage.getByRole("region", { name: "Staff per job" }).getByRole("row", { name: /^Now / });
        await expect(nowRow.getByRole("cell")).toHaveText(["Now", "2", "2", "2"]);
        expect((await check()).overall.count, "staffing changes preserve measured payments").toBe(3);
        await staffPage.close();

        await control({ paused: false });
        await expect.poll(async () => new Date((await (await admin.get("/api/simulation")).json()).clock).getTime())
          .toBeGreaterThan(now.getTime() + 2 * 60_000);
        const later = await control({ paused: true });
        const correctedFrom = (later.localClock as string).slice(11, 16);
        const corrected = await admin.post(ACTUAL_NOW, { data: { serving: 5, payment: 2, expectedMode: "simulation" } });
        expect(corrected.status()).toBe(200);
        expect(await corrected.json()).toMatchObject({
          effectiveFrom: correctedFrom, rows: plan, effectiveSource: "actual",
          actual: { rows: expect.arrayContaining([
            { station: "serving", start: effectiveFrom, end: correctedFrom, staff: 4 },
            { station: "serving", start: correctedFrom, end: "15:00", staff: 5 },
          ]) },
        });

        await control({ action: "next-day", paused: true });
        await page.getByRole("button", { name: "Shifts", exact: true }).click();
        const serviceDate = page.getByLabel("Service date");
        await expect(serviceDate).not.toHaveValue(day);
        await expect(page.getByRole("button", { name: "Save shift plan" })).toBeEnabled();
        await serviceDate.fill(day);
        const actual = page.getByRole("region", { name: "Actual staffing" });
        const plannedEditor = page.getByRole("region", { name: "Shift plan", exact: true });
        const confirm = actual.getByRole("button", { name: "Confirm actual plan" });
        await expect(confirm).toBeEnabled();
        await expect(plannedEditor.getByLabel("Staff", { exact: true })).toHaveValue("3");
        await expect(actual.getByText("Recorded staffing is awaiting confirmation.")).toBeVisible();
        await expect(actual.getByRole("row", { name: `Serving counter ${effectiveFrom} ${correctedFrom} 4` })).toBeVisible();
        await expect(actual.getByRole("row", { name: `Serving counter ${correctedFrom} 15:00 5` })).toBeVisible();
        const confirmTarget = (await confirm.boundingBox())!;
        expect(confirmTarget.width).toBeGreaterThanOrEqual(44);
        expect(confirmTarget.height).toBeGreaterThanOrEqual(44);
        const axeTags = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];
        expect((await new AxeBuilder({ page }).withTags(axeTags).analyze()).violations, "actual staffing confirmation").toEqual([]);
        await page.screenshot({ path: testInfo.outputPath("actual-staffing-unconfirmed.png"), fullPage: true });
        await confirm.focus();
        await expect(confirm).toBeFocused();
        await page.keyboard.press("Enter");
        await expect(actual.getByRole("status")).toHaveText("Actual plan confirmed.");
        await expect(actual.getByText("Confirmed actual staffing", { exact: false })).toBeVisible();
        expect(await (await admin.get(`/api/admin/shift-plan?date=${day}`)).json()).toMatchObject({
          source: "manual", rows: plan, effectiveSource: "actual",
          actual: { confirmedAt: expect.any(String), confirmedBy: ADMIN },
        });

        for (const width of [320, 390, 1440]) {
          await page.setViewportSize({ width, height: width === 1440 ? 900 : 844 });
          const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
          expect(overflow, `actual staffing at ${width}px`).toBeLessThanOrEqual(1);
          const violations = (await new AxeBuilder({ page }).withTags(axeTags).analyze()).violations;
          expect(violations, `actual staffing accessibility at ${width}px`).toEqual([]);
          await page.screenshot({ path: testInfo.outputPath(`actual-staffing-${width}.png`), fullPage: true });
        }
      } finally {
        await alertContext.close();
      }

      await control({ paused: false });
      await control({ enabled: false });
      expect((await (await admin.get("/api/payments/today")).json()).mode, "simulated payments stay in simulation").toBe("live");
      expect((await check()).mode, "the check follows the active mode").toBe("live");
      expect(await (await admin.get(`/api/admin/shift-plan?date=${day}`)).json(), "neither simulation plan is live").toMatchObject({
        mode: "live", saved: false, actual: null,
      });
    } finally {
      await admin.dispose();
    }
  });

  test("Payment done presses calibrate the line pace once an earlier day has payments", async ({ request }) => {
    const admin = await apiAs(ADMIN, "admin");
    try {
      const control = async (data: object) => {
        const response = await admin.post("/api/simulation", { data });
        expect(response.status()).toBe(200);
        return response.json();
      };
      const post = (path: string, data: object) => request.post(`${apiURL}${path}`, { data, headers: SENSOR });
      // Two fresh simulated days on, so the calendar day before has no other test's records.
      await control({ enabled: true });
      await control({ action: "next-day", paused: true });
      let status = await control({ action: "next-day", paused: true, speed: 300 });
      const local = status.localClock as string;
      const at = (clock: string, daysBack = 0) =>
        new Date(new Date(`${local.slice(0, 10)}T${clock}${local.slice(-6)}`).getTime() - daysBack * 86_400_000);
      const every = (start: Date, count: number, seconds: number) =>
        Array.from({ length: count }, (_, index) => new Date(start.getTime() + index * seconds * 1_000).toISOString());
      await control({ paused: false });
      await expect.poll(async () => new Date((await (await admin.get("/api/simulation")).json()).clock).getTime(), { timeout: 25_000 })
        .toBeGreaterThan(at("11:52:00").getTime());
      status = await control({ paused: true });

      // Yesterday everyone who entered paid, so the pay ratio is 1.
      expect((await post("/api/simulation/observations", { eventId: crypto.randomUUID(),
        entries: every(at("12:00:00", 1), 80, 30).map((recordedAt) => ({ recordedAt })) })).status()).toBe(201);
      expect((await post("/api/simulation/payments", { eventId: crypto.randomUUID(),
        payments: every(at("12:01:00", 1), 80, 30).map((paidAt) => ({ paidAt, partySize: 1 })) })).status()).toBe(201);

      // Today a busy line from 11:30, but the register pays only one person every 30 seconds:
      // slower than the measured pace, so the calibrated estimate is longer.
      expect((await post("/api/simulation/observations", { eventId: crypto.randomUUID(),
        entries: every(at("11:30:00"), 60, 15).map((recordedAt) => ({ recordedAt })) })).status()).toBe(201);
      expect((await post("/api/simulation/payments", { eventId: crypto.randomUUID(),
        payments: every(at("11:31:00"), 40, 30).map((paidAt) => ({ paidAt, partySize: 1 })) })).status()).toBe(201);
      const estimate = (await (await admin.get("/api/dashboard")).json()).estimate;
      expect(estimate).toMatchObject({ status: "ready", method: "calibrated", payRatio: 1, paidToday: 40, paceNote: null });
      expect(estimate.paceFactor).toBeGreaterThanOrEqual(0.5);
      expect(estimate.paceFactor, "the register is slower than the measured pace").toBeLessThan(0.94);
      const check = await (await admin.get("/api/admin/model")).json();
      expect(check).toMatchObject({ mode: "simulation", payRatio: 1, modelError: null });
      expect(check.overall.count).toBeGreaterThan(0);
      expect(check.overall.calibratedMaeMinutes).not.toBeNull();

      // Yesterday was measured, so today has an automatic plan built from it, and the live door
      // counts of today give the staff needed for the next half hour.
      const shifts = await (await admin.get("/api/admin/shift-plan")).json();
      expect(shifts).toMatchObject({ source: "auto", suggestion: { measured: true } });
      expect(shifts.suggestion.customersFrom, "only measured simulated days count").toBeGreaterThanOrEqual(1);
      expect(shifts.suggestion.expectedCustomers).toBeGreaterThanOrEqual(80);
      expect(shifts.suggestion.slots[1].soup + shifts.suggestion.slots[1].main, "the counter's people are split between its two steps")
        .toBe(shifts.suggestion.slots[1].serving);
      expect(estimate.plan).toMatchObject({ measured: true, isToday: true });
      expect(estimate.plan.needed.serving).toBeGreaterThanOrEqual(1);
      expect(estimate.plan.needed.ratePerMinute, "60 entries from 11:30 to 11:45, none since").toBeGreaterThanOrEqual(0);

      await control({ paused: false });
      await control({ enabled: false });
    } finally {
      await admin.dispose();
    }
  });

  test("the register check recomputes estimates from actual staffing for the same measured cohort", async ({ request }) => {
    const admin = await apiAs("actual-staffing-replay@queuebrew.test", "admin");
    const control = async (data: object) => {
      const response = await admin.post("/api/simulation", { data });
      expect(response.status()).toBe(200);
      return response.json();
    };
    const check = async () => (await (await admin.get("/api/admin/model")).json()).overall;
    try {
      const opening = await control({ enabled: true, action: "next-day", paused: true, speed: 300 });
      const local = opening.localClock as string;
      const day = local.slice(0, 10);
      const at = (time: string) => new Date(`${day}T${time}${local.slice(-6)}`).getTime();
      const planUrl = `/api/admin/shift-plan?date=${day}`;
      const plan = ["serving", "payment"].map((station) => ({ station, start: "11:30", end: "15:00", staff: 1 }));
      expect((await admin.post("/api/admin/shift-plan", { data: { date: day, rows: plan } })).status()).toBe(200);
      const advance = async () => {
        await control({ paused: false });
        await expect.poll(async () => new Date((await (await admin.get("/api/simulation")).json()).clock).getTime())
          .toBeGreaterThan(at("11:40:00"));
        await control({ paused: true });
      };
      await advance();
      const entries = Array.from({ length: 60 }, (_, index) => ({
        recordedAt: new Date(at("11:31:00") + index * 1_000).toISOString(),
      }));
      const payments = Array.from({ length: 6 }, (_, index) => ({
        paidAt: new Date(at("11:34:00") + index * 16_000).toISOString(), partySize: 10,
      }));
      expect((await request.post(`${apiURL}/api/simulation/observations`, {
        data: { eventId: crypto.randomUUID(), entries }, headers: SENSOR,
      })).status()).toBe(201);
      expect((await request.post(`${apiURL}/api/simulation/payments`, {
        data: { eventId: crypto.randomUUID(), payments }, headers: SENSOR,
      })).status()).toBe(201);
      const planned = await check();
      expect(planned.count).toBeGreaterThanOrEqual(60);
      expect(await (await admin.get(planUrl)).json()).toMatchObject({ actual: null, effectiveSource: "manual" });

      // Restarting the virtual clock lets us replay the same stored history under the observed staffing.
      await control({ action: "restart-day", paused: true });
      const recorded = await admin.post(ACTUAL_NOW, { data: { serving: 4, payment: 2, expectedMode: "simulation" } });
      expect(recorded.status()).toBe(200);
      expect(await recorded.json()).toMatchObject({ effectiveFrom: "11:30", rows: plan, effectiveSource: "actual" });
      await advance();
      const actual = await check();
      expect(actual.count).toBe(planned.count);
      expect(actual.measuredMinutes).toBe(planned.measuredMinutes);
      expect(actual.estimateMinutes, "better staffing changes the estimate for the same entrants").toBeLessThan(planned.estimateMinutes);

      expect((await admin.post("/api/admin/shift-plan/auto", { data: { date: day } })).status()).toBe(200);
      expect(await (await admin.get(planUrl)).json()).toMatchObject({
        saved: false, effectiveSource: "actual", actual: { rows: [
          { station: "serving", start: "11:30", end: "15:00", staff: 4 },
          { station: "payment", start: "11:30", end: "15:00", staff: 2 },
        ] },
      });
      expect(await check()).toEqual(actual);
    } finally {
      await control({ enabled: false });
      await admin.dispose();
    }
  });

  test("staff, admin, and sign-in pages fit phone and desktop layouts and pass accessibility checks", async ({ browser }, testInfo) => {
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
      await page.goto(surfaces.staff);
      await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
      await audit(page, "sign-in-mobile");
    } finally {
      await signedOut.close();
    }

    const mobile = await browser.newContext({ reducedMotion: "reduce", viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
    try {
      await signIn(mobile, "phone@queuebrew.test", "staff");
      const page = await mobile.newPage();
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
      await page.goto(surfaces.staff);
      await expect(page.getByRole("heading", { name: "Staff console" })).toBeVisible();
      await audit(page, "staff-desktop");
      await page.goto(surfaces.admin);
      await page.getByRole("button", { name: "Settings" }).click();
      await expect(page.getByRole("heading", { name: "People and roles" })).toBeVisible();
      await audit(page, "admin-settings-desktop");
      await page.getByRole("button", { name: "Shifts", exact: true }).click();
      await expect(page.getByRole("button", { name: "Save shift plan" })).toBeVisible();
      await audit(page, "admin-shifts-desktop");
      await page.getByRole("button", { name: "Model" }).click();
      await expect(page.getByRole("heading", { name: "Register check by half-hour" })).toBeVisible();
      await audit(page, "admin-model-desktop");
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

    // Staff writes are keyed by user; retried presses reuse their event id, so only new presses count.
    const eager = await apiAs("eager@queuebrew.test", "staff");
    const patient = await apiAs("patient@queuebrew.test", "staff");
    try {
      const statuses = [];
      for (let attempt = 0; attempt < 20; attempt += 1) statuses.push((await eager.post("/api/payments", { data: { partySize: 1 } })).status());
      expect(statuses).toEqual(Array(20).fill(201));
      const limited = await eager.post("/api/payments", { data: { partySize: 1 } });
      expect(limited.status()).toBe(429);
      expect(await limited.text()).toContain("Too many requests");
      expect((await patient.post("/api/payments", { data: { partySize: 1 } })).status()).toBe(201);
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

test("admins record observed station utilization beside the IE reference", async ({ browser }, testInfo) => {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 } });
  try {
    expect((await context.request.post(surfaces.admin + "/api/auth/dev-login", { data: { email: ADMIN, role: "admin" } })).status()).toBe(200);
    const page = await context.newPage();
    await page.goto(surfaces.admin);
    await page.getByRole("button", { name: "Shifts", exact: true }).click();
    await expect(page.getByRole("button", { name: "Save shift plan" })).toBeEnabled();
    await page.getByLabel("Service date").fill("2026-11-30");
    const panel = page.getByRole("region", { name: "IE staffing and observed utilization" });
    await expect(panel).toContainText("early main-dish helper");
    await expect(panel).toContainText("Unobserved");
    await panel.getByLabel("Observation start").fill("12:00");
    await panel.getByLabel("Observation end").fill("12:30");
    await panel.getByLabel("Staffed server-minutes").fill("30");
    await panel.getByLabel("Busy server-minutes").fill("15");
    await panel.getByRole("button", { name: "Save work observation" }).press("Enter");
    await expect(panel).toContainText("50% · 15 busy / 30 staffed");
    for (const width of [390, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      expect((await panel.getByRole("button", { name: "Save work observation" }).boundingBox())?.height).toBeGreaterThanOrEqual(44);
      const results = await new AxeBuilder({ page }).include('[aria-labelledby="station-work-title"]')
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
      expect(results.violations).toEqual([]);
      await panel.screenshot({ path: testInfo.outputPath(`station-work-${width}.png`) });
    }
  } finally {
    await context.close();
  }
});
