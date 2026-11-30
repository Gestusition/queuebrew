"use client";

import { ArrowLeft, Check, Minus, Plus, RotateCcw } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useState } from "react";
import { apiFetch, POLL_INTERVAL_MS, postJson } from "./api";
import { AppHeader } from "./AppHeader";
import { AccountMenu } from "./auth";
import { formatWait, useAppConfig } from "./cafeteria";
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
        <p className={styles.subtitle}>Press Payment done each time a customer or a group paying together finishes at the register.</p>
        {error && <p className={styles.error} role="alert">{error}</p>}
        {today && (
          <>
            {today.mode === "simulation" && <p className={styles.notice}>Simulation mode is on. Payments are saved to the simulation, not live history.</p>}
            {today.longWait && today.waitMinutes !== null && (
              <div className={styles.longWait} role="alert">
                <strong>Long wait: about {Math.round(today.waitMinutes)} min</strong>
                <span>Someone entering now is estimated to queue at least {today.waitAlertMinutes} minutes. Ask an admin to add staff in the shift plan.</span>
              </div>
            )}
            <section className={styles.today} aria-label="Staffing today">
              <StaffingLine plan={today.plan} profile={config?.profile ?? null} />
              <ActionList actions={today.actions.filter((action) => action.kind === "change" || action.kind === "addNow")} profile={config?.profile ?? null} />
            </section>
            <section className={styles.panel} aria-labelledby="register-heading">
              <h2 id="register-heading">Register</h2>
              <div className={styles.party}>
                <span id="party-label">Party size</span>
                <div className={styles.stepper} role="group" aria-labelledby="party-label">
                  <button type="button" aria-label="Decrease party size" disabled={busy || partySize <= 1} onClick={() => setPartySize((size) => Math.max(1, size - 1))}><Minus size={20} aria-hidden="true" /></button>
                  <span className={styles.count} aria-live="polite" data-party-size>{partySize}</span>
                  <button type="button" aria-label="Increase party size" disabled={busy || partySize >= maxParty} onClick={() => setPartySize((size) => Math.min(maxParty, size + 1))}><Plus size={20} aria-hidden="true" /></button>
                </div>
              </div>
              <button type="button" className={styles.paid} disabled={busy} onClick={paymentDone}><Check size={26} aria-hidden="true" /> Payment done</button>
              <p className={styles.message} role="status">{message}</p>
              <button type="button" className={styles.undo} disabled={busy || !today.undoAvailable} onClick={undo}><RotateCcw size={15} aria-hidden="true" /> Undo last payment</button>
            </section>
            <section className={styles.stats} aria-label="Today at the register">
              <div><span>Estimated time to pay</span><strong>{today.throughMinutes === null ? "No estimate" : formatWait(today.throughMinutes)}</strong></div>
              <div><span>Served today</span><strong>{today.peopleServed}</strong></div>
              <div><span>Last payment</span><strong>{lastPayment}</strong></div>
            </section>
          </>
        )}
      </main>
    </div>
  );
}
