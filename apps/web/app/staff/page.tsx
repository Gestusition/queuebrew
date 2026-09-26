"use client";

import { Coffee } from "@phosphor-icons/react";
import { ArrowLeft, Check, SkipForward } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { apiUrl } from "../../lib/api";
import styles from "./staff.module.css";

type Ticket = { id: string; number: number; status: "waiting" | "called" };

export default function StaffPage() {
  const [key, setKey] = useState("");
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [connected, setConnected] = useState(false);

  const loadQueue = useCallback(async () => {
    if (!key) return;
    try {
      const response = await fetch(apiUrl("/api/tickets/queue"), {
        headers: { Authorization: `Bearer ${key}` },
        cache: "no-store",
      });
      if (!response.ok) throw new Error(response.status === 401 ? "Staff key is incorrect." : "Queue unavailable.");
      const result = await response.json();
      setTickets(result.tickets);
      setConnected(true);
      setMessage("");
    } catch (error) {
      setConnected(false);
      setMessage(error instanceof Error ? error.message : "Queue unavailable.");
    }
  }, [key]);

  useEffect(() => {
    if (!connected) return;
    const timer = window.setInterval(() => void loadQueue(), 5000);
    return () => window.clearInterval(timer);
  }, [connected, loadQueue]);

  async function act(path: string) {
    setBusy(true);
    setMessage("");
    try {
      const response = await fetch(apiUrl(path), {
        method: "POST",
        headers: { Authorization: `Bearer ${key}` },
      });
      if (!response.ok) throw new Error(response.status === 404 ? "No waiting tickets." : "Action could not be completed.");
      await loadQueue();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Action failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <div className={styles.headerInner}>
          <div className={styles.identity}>
            <a className={styles.brand} href="/"><span className={styles.mark}><Coffee size={19} weight="bold" /></span>QueueBrew</a>
            <span className={styles.identitySlash} aria-hidden="true">/</span>
            <span className={styles.workspaceAvatar} aria-hidden="true">C</span>
            <strong className={styles.workspaceName}>Cafeteria</strong>
          </div>
          <a className={styles.back} href="/"><ArrowLeft size={16} /> Dashboard</a>
        </div>
      </header>
      <main className={styles.main}>
        <h1>Staff console</h1>
        <p className={styles.subtitle}>Call the next ticket and record completed service.</p>
        <form className={styles.keyForm} onSubmit={(event) => { event.preventDefault(); void loadQueue(); }}>
          <label htmlFor="staff-key">Staff API key</label>
          <div><input id="staff-key" type="password" autoComplete="off" value={key} onChange={(event) => setKey(event.target.value)} required />
            <button type="submit">Connect</button></div>
          <span>The key stays in this page's memory and is cleared when the page closes.</span>
        </form>
        {message && <p className={styles.message} role="status">{message}</p>}
        {connected && (
          <section className={styles.panel}>
            <div className={styles.panelHeading}><h2>Active tickets</h2><button type="button" disabled={busy} onClick={() => void act("/api/tickets/next")}><SkipForward size={17} /> Call next</button></div>
            <div className={styles.list}>
              {tickets.length === 0 && <p className={styles.empty}>No active tickets.</p>}
              {tickets.map((ticket) => (
                <div className={styles.row} key={ticket.id}>
                  <strong>#{ticket.number}</strong><span>{ticket.status}</span>
                  {ticket.status === "called" && <button type="button" disabled={busy} onClick={() => void act(`/api/tickets/${ticket.id}/complete`)}><Check size={16} /> Complete</button>}
                </div>
              ))}
            </div>
          </section>
        )}
      </main>
    </div>
  );
}
