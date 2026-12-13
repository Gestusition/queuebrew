"use client";

import { apiFetch, postJson } from "@queuebrew/shared/api";
import type { DataMode } from "@queuebrew/shared/cafeteria";
import { type FormEvent, useEffect, useState } from "react";
import layout from "./page.module.css";
import styles from "./stopwatch.module.css";

type Result = {
  start: string;
  pairCount: number;
  comparedCount: number;
  elapsedMinutes: number;
  adjustedQueueMinutes: number;
  predictedQueueMinutes: number | null;
  maeMinutes: number | null;
  biasMinutes: number | null;
};

type Summary = { date: string; mode: DataMode; halfHours: Result[] };
const url = "/api/admin/model/stopwatch";

function display(value: number | null) {
  return value === null ? "Unavailable" : value.toFixed(2);
}

export function StopwatchValidation({ mode }: { mode: DataMode }) {
  const [date, setDate] = useState("");
  const [summary, setSummary] = useState<Summary | null>(null);
  const [entry, setEntry] = useState("");
  const [payment, setPayment] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const response = await apiFetch(date ? `${url}?date=${date}` : url, { signal: controller.signal });
        if (!response.ok) throw new Error("The stopwatch summary could not be loaded.");
        const next: Summary = await response.json();
        if (!controller.signal.aborted) setSummary(next);
      } catch (reason) {
        if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : "Stopwatch summary unavailable.");
      }
    }
    void load();
    return () => controller.abort();
  }, [date, mode, refresh]);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving || mode !== "live" || summary?.mode !== "live") return;
    setSaving(true);
    setError("");
    setMessage("");
    try {
      const response = await postJson(url, { entryAt: entry.trim(), paymentAt: payment.trim() });
      if (!response.ok) throw new Error((await response.text()).trim() || "The stopwatch pair could not be saved.");
      const saved = await response.json() as { date: string };
      setDate(saved.date);
      setRefresh((value) => value + 1);
      setEntry("");
      setPayment("");
      setMessage("Stopwatch pair saved.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The stopwatch pair could not be saved.");
    } finally {
      setSaving(false);
    }
  }

  const simulated = mode === "simulation" || summary?.mode === "simulation";
  return (
    <section className={layout.analyticsSurface} aria-labelledby="stopwatch-heading">
      <div className={layout.surfaceHeading}><h2 id="stopwatch-heading">Stopwatch validation</h2><span>Physical observations</span></div>
      <div className={`${layout.analyticsInset} ${styles.content}`}>
        {simulated ? (
          <p>Switch to live mode to record or view physical stopwatch pairs.</p>
        ) : (
          <>
            <form className={styles.fields} onSubmit={(event) => void save(event)}>
              <label>Door entry timestamp<input required value={entry} onChange={(event) => setEntry(event.target.value)} aria-describedby="stopwatch-time-format" /></label>
              <label>Payment completion timestamp<input required value={payment} onChange={(event) => setPayment(event.target.value)} aria-describedby="stopwatch-time-format" /></label>
              <p id="stopwatch-time-format">Include a UTC offset, for example 2026-12-15T12:00:00+03:00.</p>
              <button type="submit" disabled={saving || summary?.mode !== "live"}>{saving ? "Saving…" : "Save stopwatch pair"}</button>
            </form>
            <label className={styles.date}>Service date
              <input type="date" value={date || summary?.date || ""} onChange={(event) => { setDate(event.target.value); setError(""); }} />
            </label>
            <p>Adjusted queue time subtracts mean service and the door-to-line walk from the measured duration.</p>
            {summary?.halfHours.length ? (
              <div className={styles.scroll} role="region" aria-label="Stopwatch results table" tabIndex={0}>
                <table className={styles.table}>
                  <thead><tr><th scope="col">Entered</th><th scope="col">Pairs</th><th scope="col">Compared</th><th scope="col">Measured elapsed (min)</th>
                    <th scope="col">Adjusted queue (min)</th><th scope="col">Predicted queue (min)</th><th scope="col">MAE (min)</th><th scope="col">Bias (min)</th></tr></thead>
                  <tbody>{summary.halfHours.map((row) => (
                    <tr key={row.start}><th scope="row">{row.start}</th><td>{row.pairCount}</td><td>{row.comparedCount}</td>
                      <td>{display(row.elapsedMinutes)}</td><td>{display(row.adjustedQueueMinutes)}</td><td>{display(row.predictedQueueMinutes)}</td>
                      <td>{display(row.maeMinutes)}</td><td>{display(row.biasMinutes)}</td></tr>
                  ))}</tbody>
                </table>
              </div>
            ) : <p>{summary ? "No stopwatch pairs for this date." : "Loading stopwatch pairs…"}</p>}
          </>
        )}
        {message && <p role="status">{message}</p>}
        {error && <p role="alert" className={styles.error}>{error}</p>}
      </div>
    </section>
  );
}
