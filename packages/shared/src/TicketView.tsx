"use client";

import { ArrowLeft, Bell, Clock3, Ticket as TicketIcon } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { apiFetch, POLL_INTERVAL_MS, postJson } from "./api";
import { AppHeader } from "./AppHeader";
import { AccountMenu } from "./auth";
import { titleCase, useAppConfig } from "./cafeteria";
import styles from "./ticket.module.css";

type Ticket = {
  id: string;
  number: number;
  status: "waiting" | "called" | "completed" | "cancelled";
  waitingAhead: number;
};
type Queue = { hasData: boolean; occupancy: number; prediction: { waitMinutes: number } | null };

const TICKET_ID = /^[0-9a-fA-F-]{36}$/;
const STORAGE_KEY = "queuebrew-ticket-id";

function vapidKeyBytes(key: string): Uint8Array<ArrayBuffer> {
  const padded = key.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(key.length / 4) * 4, "=");
  return Uint8Array.from(atob(padded), (character) => character.charCodeAt(0));
}

function readStoredTicket(): string | null {
  try {
    return window.localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

function storeTicket(id: string | null) {
  try {
    if (id) window.localStorage.setItem(STORAGE_KEY, id);
    else window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    // Private browsing can block storage; the URL still carries the ticket id.
  }
}

export function TicketView({ backHref, headerActions }: { backHref?: string; headerActions?: ReactNode }) {
  const [config] = useAppConfig();
  const [ticket, setTicket] = useState<Ticket | null>(null);
  const [ticketID, setTicketID] = useState<string | null>(null);
  const [queue, setQueue] = useState<Queue | null>(null);
  const [pushKey, setPushKey] = useState("");
  const [menuCategory, setMenuCategory] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const categories = config?.profile.menuCategories ?? [];
  const selectedCategory = categories.includes(menuCategory) ? menuCategory : categories[0] ?? "";

  useEffect(() => {
    const saved = new URLSearchParams(window.location.search).get("id") ?? readStoredTicket();
    if (saved && TICKET_ID.test(saved)) setTicketID(saved);
    void apiFetch("/api/push/config").then((response) => response.json()).then((data) => {
      if (data.enabled && window.isSecureContext && "PushManager" in window) setPushKey(data.publicKey);
    }).catch(() => {});
  }, []);

  useEffect(() => {
    let active = true;
    async function refresh() {
      try {
        const response = await apiFetch("/api/dashboard");
        if (response.ok && active) setQueue(await response.json());
        if (ticketID) {
          const ticketResponse = await apiFetch(`/api/tickets/${ticketID}`);
          if (!active) return;
          if (ticketResponse.ok) setTicket(await ticketResponse.json());
          else if (ticketResponse.status === 404) {
            storeTicket(null);
            setTicketID(null);
            setTicket(null);
          }
        }
        if (active) setMessage((current) => current === "Live status is temporarily unavailable." ? "" : current);
      } catch {
        if (active) setMessage("Live status is temporarily unavailable.");
      }
    }
    void refresh();
    const timer = window.setInterval(() => void refresh(), POLL_INTERVAL_MS);
    return () => { active = false; window.clearInterval(timer); };
  }, [ticketID]);

  function showTicketInUrl(id: string | null) {
    const url = new URL(window.location.href);
    if (id) url.searchParams.set("id", id);
    else url.searchParams.delete("id");
    window.history.replaceState({}, "", url);
  }

  async function joinQueue() {
    setBusy(true);
    setMessage("");
    try {
      const response = await postJson("/api/tickets", { menuCategory: selectedCategory });
      if (!response.ok) throw new Error("Could not issue a ticket");
      const next: Ticket = await response.json();
      setTicket(next);
      setTicketID(next.id);
      storeTicket(next.id);
      showTicketInUrl(next.id);
    } catch {
      setMessage("Could not issue a ticket. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  function clearCurrentTicket() {
    storeTicket(null);
    showTicketInUrl(null);
    setTicket(null);
    setTicketID(null);
    setMessage("");
  }

  async function cancelWaitingTicket() {
    if (!ticket || ticket.status !== "waiting") return;
    setBusy(true);
    setMessage("");
    try {
      const response = await postJson(`/api/tickets/${ticket.id}/cancel`);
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
      const response = await postJson(`/api/tickets/${ticket.id}/subscription`, subscription.toJSON());
      if (!response.ok) throw new Error("Subscription could not be saved");
      setMessage("Turn notifications enabled for this ticket.");
    } catch {
      setMessage("Could not enable notifications on this browser.");
    }
  }

  const pollSeconds = Math.round(POLL_INTERVAL_MS / 1000);

  return (
    <div className={styles.page}>
      <AppHeader surface={config?.profile.name ?? "Cafeteria"} homeHref={backHref ?? "/"}>
        {backHref && <a className={styles.back} href={backHref}><ArrowLeft size={16} aria-hidden="true" /> Dashboard</a>}
        {headerActions}
        <AccountMenu />
      </AppHeader>
      <main className={styles.main}>
        <div className={styles.heading}><h1>Your place in line.</h1><p>Take a ticket and follow its status here.</p></div>
        <div className={styles.grid}>
          <section className={styles.card}>
            <div className={styles.cardLabel}><TicketIcon size={18} aria-hidden="true" /> Your ticket</div>
            <div className={styles.cardBody}>
            {ticket ? (
              <>
                <div className={styles.ticketNumber}>#{ticket.number}</div>
                <div className={styles.status} data-status={ticket.status}>{ticket.status === "waiting" ? `${ticket.waitingAhead} ahead of you` : ticket.status === "called" ? "It's your turn" : ticket.status === "completed" ? "Service complete" : "Ticket cancelled"}</div>
                {ticket.status === "waiting" && <p className={styles.ticketRule}>You can hold one active ticket at a time. Cancel it if you leave the queue.</p>}
                {ticket.status === "called" && <p className={styles.ticketRule}>Staff will complete this ticket after service. You can then take another.</p>}
                <div className={styles.buttonRow}>
                  {ticket.status === "waiting" && pushKey && (
                    <button className={styles.secondaryButton} type="button" onClick={enableNotifications}><Bell size={16} aria-hidden="true" /> Notify me when called</button>
                  )}
                  {ticket.status === "waiting" && (
                    <button className={styles.cancelButton} type="button" disabled={busy} onClick={cancelWaitingTicket}>Cancel ticket</button>
                  )}
                  {(ticket.status === "completed" || ticket.status === "cancelled") && (
                    <button className={styles.primaryButton} type="button" onClick={clearCurrentTicket}>Take another ticket</button>
                  )}
                </div>
              </>
            ) : (
              <>
                <p className={styles.empty}>You do not have an active ticket.</p>
                <label className={styles.menuLabel} htmlFor="menu-category">Menu</label>
                <select id="menu-category" className={styles.menuSelect} value={selectedCategory} disabled={!categories.length}
                  onChange={(event) => setMenuCategory(event.target.value)}>
                  {categories.map((category) => <option key={category} value={category}>{titleCase(category)}</option>)}
                </select>
                <button className={styles.primaryButton} type="button" disabled={busy || !categories.length} onClick={joinQueue}>{busy ? "Issuing ticket..." : "Take a ticket"}</button>
              </>
            )}
            </div>
          </section>
          <section className={styles.card}>
            <div className={styles.cardLabel}><Clock3 size={18} aria-hidden="true" /> Sensor occupancy</div>
            <div className={styles.cardBody}>
            <div className={styles.metric}>{queue?.hasData ? <>{queue.occupancy} <span>{queue.occupancy === 1 ? "person" : "people"}</span></> : <span className={styles.metricEmpty}>No reading yet</span>}</div>
            <p className={styles.detail}>{!queue?.hasData ? "Sensor count unavailable. Your ticket position uses issued tickets." : queue.prediction ? `Estimated wait: ${Math.round(queue.prediction.waitMinutes)} minutes. Ticket position uses issued tickets.` : "Sensor count is separate from ticket position. Waiting for measured wait data."}</p>
            <p className={styles.polling}>Updates automatically every {pollSeconds} seconds.</p>
            </div>
          </section>
        </div>
        {message && <p className={styles.message} role="status">{message}</p>}
      </main>
    </div>
  );
}
