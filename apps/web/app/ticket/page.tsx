"use client";

import { Coffee } from "@phosphor-icons/react";
import { ArrowLeft, Bell, Clock3, Ticket as TicketIcon } from "lucide-react";
import { useEffect, useState } from "react";
import { apiUrl } from "../../lib/api";
import styles from "./ticket.module.css";

type Ticket = {
  id: string;
  number: number;
  status: "waiting" | "called" | "completed" | "cancelled";
  waitingAhead: number;
};
type Queue = { hasData: boolean; occupancy: number; prediction: { waitMinutes: number } | null };

function vapidKeyBytes(key: string): Uint8Array<ArrayBuffer> {
  const padded = key.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(key.length / 4) * 4, "=");
  const bytes = Uint8Array.from(atob(padded), (character) => character.charCodeAt(0));
  return bytes;
}

export default function TicketPage() {
  const [ticket, setTicket] = useState<Ticket | null>(null);
  const [ticketID, setTicketID] = useState<string | null>(null);
  const [queue, setQueue] = useState<Queue | null>(null);
  const [pushKey, setPushKey] = useState("");
  const [menuCategory, setMenuCategory] = useState("standard");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  useEffect(() => {
    const saved = new URLSearchParams(window.location.search).get("id") ?? window.localStorage.getItem("queuebrew-ticket-id");
    if (saved && /^[0-9a-fA-F-]{36}$/.test(saved)) setTicketID(saved);
    void fetch(apiUrl("/api/push/config")).then((response) => response.json()).then((data) => {
      if (data.enabled) setPushKey(data.publicKey);
    }).catch(() => {});
  }, []);

  useEffect(() => {
    let active = true;
    async function refresh() {
      try {
        const response = await fetch(apiUrl("/api/dashboard"), { cache: "no-store" });
        if (response.ok && active) setQueue(await response.json());
        if (ticketID) {
          const ticketResponse = await fetch(apiUrl(`/api/tickets/${ticketID}`), { cache: "no-store" });
          if (ticketResponse.ok && active) setTicket(await ticketResponse.json());
        }
      } catch {
        if (active) setMessage("Live status is temporarily unavailable.");
      }
    }
    void refresh();
    const timer = window.setInterval(() => void refresh(), 5000);
    return () => { active = false; window.clearInterval(timer); };
  }, [ticketID]);

  async function joinQueue() {
    setBusy(true);
    setMessage("");
    try {
      const response = await fetch(apiUrl("/api/tickets"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ menuCategory }),
      });
      if (!response.ok) throw new Error("Could not issue a ticket");
      const next: Ticket = await response.json();
      setTicket(next);
      setTicketID(next.id);
      window.localStorage.setItem("queuebrew-ticket-id", next.id);
      window.history.replaceState({}, "", `/ticket?id=${next.id}`);
    } catch {
      setMessage("Could not issue a ticket. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  function clearCurrentTicket() {
    window.localStorage.removeItem("queuebrew-ticket-id");
    window.history.replaceState({}, "", "/ticket");
    setTicket(null);
    setTicketID(null);
    setMessage("");
  }

  async function cancelWaitingTicket() {
    if (!ticket || ticket.status !== "waiting") return;
    setBusy(true);
    setMessage("");
    try {
      const response = await fetch(apiUrl(`/api/tickets/${ticket.id}/cancel`), { method: "POST" });
      if (!response.ok) throw new Error("Could not cancel the ticket.");
      clearCurrentTicket();
      setMessage("Ticket cancelled. You can take another ticket.");
    } catch {
      setMessage("Could not cancel the ticket. Refresh its status and try again.");
    } finally {
      setBusy(false);
    }
  }

  async function enableNotifications() {
    if (!ticket || !pushKey) return;
    setMessage("");
    try {
      const permission = await Notification.requestPermission();
      if (permission !== "granted") { setMessage("Notification permission was not granted."); return; }
      const registration = await navigator.serviceWorker.register("/sw.js");
      const subscription = await registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: vapidKeyBytes(pushKey),
      });
      const response = await fetch(apiUrl(`/api/tickets/${ticket.id}/subscription`), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(subscription),
      });
      if (!response.ok) throw new Error("Subscription could not be saved");
      setMessage("Turn notifications enabled for this ticket.");
    } catch {
      setMessage("Could not enable notifications on this browser.");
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
        <div className={styles.heading}><h1>Your place in line.</h1><p>Take a ticket and follow its status here.</p></div>
        <div className={styles.grid}>
          <section className={styles.card}>
            <div className={styles.cardLabel}><TicketIcon size={18} /> Your ticket</div>
            <div className={styles.cardBody}>
            {ticket ? (
              <>
                <div className={styles.ticketNumber}>#{ticket.number}</div>
                <div className={styles.status} data-status={ticket.status}>{ticket.status === "waiting" ? `${ticket.waitingAhead} ahead of you` : ticket.status === "called" ? "It's your turn" : ticket.status === "completed" ? "Service complete" : "Ticket cancelled"}</div>
                {ticket.status === "waiting" && <p className={styles.ticketRule}>This device shows one active ticket at a time. Cancel it if you leave the queue.</p>}
                {ticket.status === "called" && <p className={styles.ticketRule}>Staff will complete this ticket after service. You can then take another.</p>}
                {ticket.status === "waiting" && pushKey && (
                  <button className={styles.secondaryButton} type="button" onClick={enableNotifications}><Bell size={16} /> Notify me when called</button>
                )}
                {ticket.status === "waiting" && (
                  <button className={styles.cancelButton} type="button" disabled={busy} onClick={cancelWaitingTicket}>Cancel ticket</button>
                )}
                {(ticket.status === "completed" || ticket.status === "cancelled") && (
                  <button className={styles.primaryButton} type="button" onClick={clearCurrentTicket}>Take another ticket</button>
                )}
              </>
            ) : (
              <>
                <p className={styles.empty}>You do not have an active ticket on this device.</p>
                <label className={styles.menuLabel} htmlFor="menu-category">Menu</label>
                <select id="menu-category" className={styles.menuSelect} value={menuCategory} onChange={(event) => setMenuCategory(event.target.value)}>
                  <option value="standard">Standard</option>
                  <option value="special">Special</option>
                </select>
                <button className={styles.primaryButton} type="button" disabled={busy} onClick={joinQueue}>{busy ? "Issuing ticket..." : "Take a ticket"}</button>
              </>
            )}
            </div>
          </section>
          <section className={styles.card}>
            <div className={styles.cardLabel}><Clock3 size={18} /> Sensor occupancy</div>
            <div className={styles.cardBody}>
            <div className={styles.metric}>{queue?.hasData ? queue.occupancy : "—"}{queue?.hasData && <> <span>{queue.occupancy === 1 ? "person" : "people"}</span></>}</div>
            <p className={styles.detail}>{!queue?.hasData ? "Sensor count unavailable. Your ticket position uses issued tickets." : queue.prediction ? `Estimated wait: ${Math.round(queue.prediction.waitMinutes)} minutes. Ticket position uses issued tickets.` : "Sensor count is separate from ticket position. Waiting for measured wait data."}</p>
            <p className={styles.polling}>Updates automatically every 5 seconds.</p>
            </div>
          </section>
        </div>
        {message && <p className={styles.message} role="status">{message}</p>}
      </main>
    </div>
  );
}
