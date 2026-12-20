"use client";

import { useEffect, useState } from "react";
import { apiFetch, postJson } from "./api";
import styles from "./staff.module.css";

type Setup = { registration: ServiceWorkerRegistration; publicKey: string };
const blocked = "Allow notifications in this site's browser settings to enable alerts.";

function applicationServerKey(value: string): Uint8Array<ArrayBuffer> {
  const padded = value.padEnd(Math.ceil(value.length / 4) * 4, "=");
  return Uint8Array.from(atob(padded.replace(/-/g, "+").replace(/_/g, "/")), (character) => character.charCodeAt(0));
}

function sameKey(subscription: PushSubscription, publicKey: Uint8Array<ArrayBuffer>) {
  const current = subscription.options.applicationServerKey;
  return current !== null && current.byteLength === publicKey.byteLength
    && new Uint8Array(current).every((byte, index) => byte === publicKey[index]);
}

export function PushAlerts() {
  const [setup, setSetup] = useState<Setup | null>(null);
  const [subscribed, setSubscribed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [availability, setAvailability] = useState("");

  useEffect(() => {
    if (!window.isSecureContext || !("serviceWorker" in navigator) || !("PushManager" in window)
      || !("Notification" in window)) {
      setAvailability("Browser alerts require a supported browser on HTTPS or localhost.");
      return;
    }
    const controller = new AbortController();
    async function load() {
      try {
        await navigator.serviceWorker.register("/sw.js", { scope: "/" });
        const response = await apiFetch("/api/push/config", { signal: controller.signal });
        if (!response.ok) throw new Error();
        const config: { enabled: boolean; publicKey: string } = await response.json();
        const registration = await navigator.serviceWorker.ready;
        const existing = await registration.pushManager.getSubscription();
        let active = false;
        if (existing) {
          const status = await postJson("/api/push/status", { endpoint: existing.endpoint });
          if (!status.ok) throw new Error();
          active = (await status.json()).subscribed;
        }
        if (controller.signal.aborted) return;
        setSetup({ registration, publicKey: config.enabled ? config.publicKey : "" });
        setSubscribed(active);
        if (!config.enabled) setAvailability("Browser alerts are unavailable until the server is configured.");
        else if (Notification.permission === "denied") setAvailability(blocked);
      } catch {
        if (!controller.signal.aborted) setAvailability("Browser alerts could not be loaded. Reload to try again.");
      }
    }
    void load();
    return () => controller.abort();
  }, []);

  async function changeSubscription() {
    if (!setup || busy) return;
    setBusy(true);
    setMessage("");
    try {
      if (!subscribed) {
        const permission = Notification.permission === "default" ? await Notification.requestPermission() : Notification.permission;
        if (permission !== "granted") {
          setMessage(permission === "denied" ? blocked : "Notification permission was not granted.");
          return;
        }
      }
      let existing = await setup.registration.pushManager.getSubscription();
      if (subscribed) {
        if (existing) {
          const response = await postJson("/api/push/unsubscribe", { endpoint: existing.endpoint });
          if (!response.ok) throw new Error(await response.text());
          await existing.unsubscribe();
        }
        setSubscribed(false);
        setMessage("Browser alerts turned off.");
        return;
      }
      const key = applicationServerKey(setup.publicKey);
      if (existing && !sameKey(existing, key)) {
        await existing.unsubscribe();
        existing = null;
      }
      const subscription = existing ?? await setup.registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: key,
      });
      const response = await postJson("/api/push/subscription", subscription.toJSON());
      if (!response.ok) throw new Error(await response.text());
      setSubscribed(true);
      setMessage("Browser alerts enabled for live service.");
    } catch (error) {
      setMessage(error instanceof Error && error.message ? error.message.trim() : "Browser alerts could not be updated.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <button type="button" className={styles.surveyButton} onClick={() => void changeSubscription()}
        disabled={!setup || busy || (!subscribed && !setup.publicKey)}>
        {subscribed ? "Disable browser alerts" : "Enable browser alerts"}
      </button>
      {!message && availability && <p className={styles.message}>{availability}</p>}
      {message && <p className={styles.message} role="status">{message}</p>}
    </div>
  );
}
