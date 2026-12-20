"use client";

import { apiFetch, POLL_INTERVAL_MS } from "@queuebrew/shared/api";
import { useEffect, useState } from "react";
import type { DataMode } from "@queuebrew/shared/cafeteria";
import styles from "./stationWork.module.css";

type Window = { start: string; end: string; through: string | null; coverage: "confirmed" | "partial" | "unavailable" | "not-elapsed"; forecast: number | null; forecastToDate: number | null; recordedArrivals: number | null; error: number | null };
type Report = {
  date: string;
  mode: DataMode;
  windows: Window[];
  matchedIntervals: number;
  meanAbsoluteError: number | null;
  bias: number | null;
  observedUtilization: { station: "serving" | "payment"; staffedMinutes: number; busyMinutes: number; utilization: number | null }[];
  observedService: { samples: number; shareWithinTarget: number | null };
};
const percentage = new Intl.NumberFormat("en", { style: "percent", maximumFractionDigits: 1 });
const labels: Record<Window["coverage"], string> = { confirmed: "Confirmed", partial: "Partial", unavailable: "Unavailable", "not-elapsed": "Scheduled" };

export function ArrivalCoverage() {
  const [date, setDate] = useState("");
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    async function load() {
      try {
        const response = await apiFetch(`/api/admin/kpis/arrival-coverage${date ? `?serviceDate=${date}` : ""}`, { signal: controller.signal });
        if (!response.ok) throw new Error();
        setReport(await response.json());
        setError(false);
      } catch {
        if (!controller.signal.aborted) setError(true);
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(load, POLL_INTERVAL_MS * 6);
      }
    }
    void load();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [date]);

  const shown = report && (!date || report.date === date) ? report : null;
  return <section aria-labelledby="coverage-title">
    <h3 id="coverage-title">Arrival forecast and counter coverage</h3>
    <p>Forecasts use the configured weekday total and interval weights. Error uses recorded arrivals minus forecast over confirmed elapsed intervals.</p>
    <label className={styles.dateLabel}>Coverage service date<input type="date" value={date || report?.date || ""} onChange={(event) => { setDate(event.target.value); setError(false); }} /></label>
    {error && <p role="alert">Arrival coverage is unavailable.</p>}
    {!shown && !error && <p role="status">Loading arrival coverage.</p>}
    {shown && !error && <>
      <p>{shown.mode === "simulation" ? "Simulation records. Confirmed physical counter coverage is unavailable in this mode." : "Live counter records."}</p>
      <p>{shown.matchedIntervals} matched intervals · MAE {shown.meanAbsoluteError ?? "Unavailable"} · Bias {shown.bias ?? "Unavailable"}</p>
      <div className={styles.table} tabIndex={0} role="region" aria-label="Arrival forecast table">
        <table><caption>Configured forecast and recorded arrivals</caption><thead><tr>
          <th scope="col">Service interval</th><th scope="col">Coverage</th><th scope="col">Full forecast</th><th scope="col">Elapsed forecast</th><th scope="col">Recorded</th><th scope="col">Error</th>
        </tr></thead><tbody>{shown.windows.map((row) => <tr key={row.start}>
          <th scope="row">{row.start} to {row.end}</th><td>{labels[row.coverage]}</td><td>{row.forecast ?? "Unavailable"}</td>
          <td>{row.forecastToDate ?? "Unavailable"}</td><td>{row.recordedArrivals ?? "Unavailable"}</td>
          <td>{row.error ?? "Unavailable"}</td>
        </tr>)}</tbody></table>
      </div>
      <h3>Observed service level and utilization</h3>
      <p>Target: 90% of people wait no more than 5 minutes. Adjusted stopwatch samples within target: {shown.observedService.shareWithinTarget === null ? "Unavailable" : percentage.format(shown.observedService.shareWithinTarget)} ({shown.observedService.samples} samples).</p>
      <ul>{(["serving", "payment"] as const).map((station) => {
        const row = shown.observedUtilization.find((item) => item.station === station);
        return <li key={station}>{station === "serving" ? "Serving counter" : "Register"}: {row
          ? `${row.utilization === null ? "Unavailable" : percentage.format(row.utilization)} · ${row.busyMinutes} busy / ${row.staffedMinutes} staffed server-minutes`
          : "No work observations"}.</li>;
      })}</ul>
    </>}
  </section>;
}
