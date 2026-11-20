"use client";

import { ArrowLeft, Check, SkipForward } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useState } from "react";
import { apiFetch, POLL_INTERVAL_MS, postJson } from "./api";
import { AppHeader } from "./AppHeader";
import { AccountMenu } from "./auth";
import { useAppConfig } from "./cafeteria";
import styles from "./staff.module.css";

type Ticket = { id: string; number: number; status: "waiting" | "called" };

export function StaffConsole({ backHref, headerActions }: { backHref?: string; headerActions?: ReactNode }) {
  const [config] = useAppConfig();
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [connected, setConnected] = useState(false);

  const loadQueue = useCallback(async () => {
    try {
      const response = await apiFetch("/api/tickets/queue");
      if (!response.ok) throw new Error(response.status === 403 ? "Your account does not have staff access." : "Queue unavailable.");
      const result = await response.json();
      setTickets(result.tickets);
      setConnected(true);
      setMessage("");
    } catch (error) {
      setConnected(false);
      setMessage(error instanceof Error ? error.message : "Queue unavailable.");
    }
  }, []);

  useEffect(() => {
    void loadQueue();
    const timer = window.setInterval(() => void loadQueue(), POLL_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [loadQueue]);

  async function act(path: string) {
    setBusy(true);
    setMessage("");
    try {
      const response = await postJson(path);
      if (!response.ok) throw new Error(response.status === 404 ? "No waiting tickets." : "Action could not be completed.");
      await loadQueue();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Action failed.");
    } finally {
      setBusy(false);
    }
  }

  const waiting = tickets.filter((ticket) => ticket.status === "waiting").length;

  return (
    <div className={styles.page}>
      <AppHeader surface={config?.profile.name ?? "Cafeteria"} homeHref={backHref ?? "/"}>
        {backHref && <a className={styles.back} href={backHref}><ArrowLeft size={16} aria-hidden="true" /> Dashboard</a>}
        {headerActions}
        <AccountMenu />
      </AppHeader>
      <main className={styles.main}>
        <h1>Staff console</h1>
        <p className={styles.subtitle}>Call the next ticket and record completed service.</p>
        {message && <p className={styles.message} role="status">{message}</p>}
        {connected && (
          <section className={styles.panel}>
            <div className={styles.panelHeading}>
              <h2>Active tickets</h2>
              <button type="button" disabled={busy || waiting === 0} onClick={() => void act("/api/tickets/next")}><SkipForward size={17} aria-hidden="true" /> Call next</button>
            </div>
            <div className={styles.list}>
              {tickets.length === 0 && <p className={styles.empty}>No active tickets.</p>}
              {tickets.map((ticket) => (
                <div className={styles.row} key={ticket.id}>
                  <strong>#{ticket.number}</strong><span>{ticket.status}</span>
                  {ticket.status === "called" && <button type="button" disabled={busy} onClick={() => void act(`/api/tickets/${ticket.id}/complete`)}><Check size={16} aria-hidden="true" /> Complete</button>}
                </div>
              ))}
            </div>
          </section>
        )}
      </main>
    </div>
  );
}
