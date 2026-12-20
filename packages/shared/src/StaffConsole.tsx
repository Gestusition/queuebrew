"use client";

import { ArrowLeft, Minus, Plus, RotateCcw } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useState } from "react";
import { apiFetch, POLL_INTERVAL_MS, postJson } from "./api";
import { AppHeader } from "./AppHeader";
import { AccountMenu } from "./auth";
import { formatWait, useAppConfig } from "./cafeteria";
import { PushAlerts } from "./PushAlerts";
import { StaffSurvey } from "./StaffSurvey";
import styles from "./staff.module.css";
import { type Action, ActionList, StaffingLine, type TodayPlan } from "./today";

type Today = {
  payments: number;
  peopleServed: number;
  lastPaymentAt: string | null;
  waitMinutes: number | null;
  throughMinutes: number | null;
  waitAlertMinutes: number;
  longWait: boolean;
  plan: TodayPlan;
  actions: Action[];
  undoAvailable: boolean;
  maxPartySize: number;
  mode: "live" | "simulation";
};

// randomUUID needs a secure context, which phones on the LAN (plain HTTP) do not have.
function eventId(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

function people(count: number): string {
  return `${count} ${count === 1 ? "person" : "people"}`;
}

export function StaffConsole({ backHref, headerActions }: { backHref?: string; headerActions?: ReactNode }) {
  const [config] = useAppConfig();
  const [today, setToday] = useState<Today | null>(null);
  const [partySize, setPartySize] = useState(1);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const response = await apiFetch("/api/payments/today");
      if (!response.ok) throw new Error(response.status === 403 ? "Your account does not have staff access." : "Register summary unavailable.");
      setToday(await response.json());
      setError("");
    } catch (reason) {
      setToday(null);
      setError(reason instanceof Error ? reason.message : "Register summary unavailable.");
    }
  }, []);

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), POLL_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [load]);

  async function act(path: string, body: unknown, success: (result: { partySize: number }) => string) {
    setBusy(true);
    setMessage("");
    setError("");
    try {
      const response = await postJson(path, body);
      if (response.status === 409) throw new Error("There is no recent payment of yours to undo.");
      if (response.status === 429) throw new Error("Too many presses. Wait a moment and try again.");
      if (!response.ok) throw new Error("The payment could not be saved. Try again.");
      const result = await response.json();
      setMessage(result.duplicate ? "Payment already recorded." : success(result));
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Action failed.");
    } finally {
      setBusy(false);
    }
  }

  function paymentDone() {
    // One id per press, so a retried request is never counted twice.
    void act("/api/payments", { partySize, eventId: eventId() }, (result) => `Payment recorded for ${people(result.partySize)}.`);
    setPartySize(1);
  }

  function undo() {
    void act("/api/payments/undo", undefined, (result) => `Removed the last payment (${people(result.partySize)}).`);
  }

  const maxParty = today?.maxPartySize ?? 10;
  const lastPayment = today?.lastPaymentAt
    ? new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: config?.profile.timezone }).format(new Date(today.lastPaymentAt))
    : "None yet";

  return (
    <div className={styles.page}>
      <AppHeader surface={config?.profile.name ?? "Cafeteria"} homeHref={backHref ?? "/"}>
        {backHref && <a className={styles.back} href={backHref}><ArrowLeft size={16} aria-hidden="true" /> Dashboard</a>}
        {headerActions}
        <AccountMenu />
      </AppHeader>
      <main className={styles.main}>
        <h1>Staff console</h1>
        {!today && (error
          ? <p className={styles.error} role="alert">{error}</p>
          : <p className={styles.detail} role="status">Loading register information…</p>
        )}
        {today && (
          <>
            <div className={styles.workspace}>
              <section className={`${styles.card} ${styles.waitCard}`} aria-labelledby="wait-heading">
                <h2 id="wait-heading">Estimated wait</h2>
                <p className={styles.waitValue} data-available={today.waitMinutes !== null}>
                  {today.waitMinutes === null ? "No estimate" : formatWait(today.waitMinutes)}
                </p>
                <p className={styles.detail}>Queueing time for someone joining now.</p>
                <div role="alert">
                  {today.longWait && today.waitMinutes !== null && (
                    <div className={styles.longWait}>
                      <strong>Long wait</strong>
                      <span>The estimate is at least {today.waitAlertMinutes} minutes. Ask an admin to add staff in the shift plan.</span>
                    </div>
                  )}
                </div>
              </section>

              <section className={`${styles.card} ${styles.register}`} aria-labelledby="register-heading">
                <div>
                  <h2 id="register-heading" tabIndex={-1}>Register</h2>
                  <p className={styles.detail}>Record each customer or group after they pay.</p>
                  {today.mode === "simulation" && <p className={styles.notice}>Simulation mode is on. Payments are saved to simulation history.</p>}
                </div>
                <div className={styles.party}>
                  <span id="party-label">Party size</span>
                  <div className={styles.stepper} role="group" aria-labelledby="party-label">
                    <button type="button" aria-label="Decrease party size" disabled={busy || partySize <= 1} onClick={() => setPartySize((size) => Math.max(1, size - 1))}>
                      <Minus size={20} aria-hidden="true" />
                    </button>
                    <span className={styles.count} aria-live="polite" data-party-size>{partySize}</span>
                    <button type="button" aria-label="Increase party size" disabled={busy || partySize >= maxParty} onClick={() => setPartySize((size) => Math.min(maxParty, size + 1))}>
                      <Plus size={20} aria-hidden="true" />
                    </button>
                  </div>
                </div>
                <button type="button" className={styles.paid} disabled={busy} onClick={paymentDone}>Payment done</button>
                <button type="button" className={styles.undo} disabled={busy || !today.undoAvailable} onClick={undo}>
                  <RotateCcw size={16} aria-hidden="true" />
                  Undo last payment
                </button>
                <p className={styles.message} role="status">{message}</p>
                {error && <p className={styles.error} role="alert">{error}</p>}
              </section>
            </div>

            <StaffSurvey mode={today.mode} />

            <div className={styles.overview}>
              <section className={`${styles.card} ${styles.staffing}`} aria-labelledby="staffing-heading">
                <h2 id="staffing-heading">Staffing today</h2>
                <StaffingLine plan={today.plan} profile={config?.profile ?? null} />
                <ActionList actions={today.actions.filter((action) => action.kind === "change" || action.kind === "addNow")} profile={config?.profile ?? null} />
              </section>
              <section className={styles.card} aria-labelledby="stats-heading">
                <h2 id="stats-heading">Today at the register</h2>
                <dl className={styles.stats}>
                  <div><dt>Estimated time to pay</dt><dd>{today.throughMinutes === null ? "No estimate" : formatWait(today.throughMinutes)}</dd></div>
                  <div><dt>Served today</dt><dd>{today.peopleServed}</dd></div>
                  <div><dt>Last payment</dt><dd>{lastPayment}</dd></div>
                </dl>
                <PushAlerts />
              </section>
            </div>
          </>
        )}
      </main>
    </div>
  );
}
