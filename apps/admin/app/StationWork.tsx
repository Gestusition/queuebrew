"use client";

import { apiFetch, postJson } from "@queuebrew/shared/api";
import type { CafeteriaProfile, DataMode } from "@queuebrew/shared/cafeteria";
import { type FormEvent, useEffect, useState } from "react";
import styles from "./settings.module.css";
import field from "./stationWork.module.css";

type Station = "serving" | "payment";
type Comparison = { station: Station; start: string; end: string; ie: number; planned: number; actual: number | null; actualMinusIe: number | null };
type Observation = { station: Station; staffedMinutes: number; busyMinutes: number; utilization: number | null; samples: number };
type Report = { reference: string; actualConfirmed: boolean; comparison: Comparison[]; observedUtilization: Observation[] };
const path = "/api/admin/shift-plan/work-samples";
const percent = new Intl.NumberFormat("en", { style: "percent", maximumFractionDigits: 1 });

export function StationWork({ date, mode, profile }: { date: string; mode: DataMode; profile: CafeteriaProfile }) {
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [pending, setPending] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const stationName = (station: Station) => profile.stations.find((item) => item.id === station)?.name ?? station;

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const response = await apiFetch(`${path}?date=${date}`, { signal: controller.signal });
        if (!response.ok) throw new Error();
        setReport(await response.json());
      } catch {
        if (!controller.signal.aborted) setError("Staffing comparison is unavailable.");
      }
    }
    void load();
    return () => controller.abort();
  }, [date, refresh]);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    setPending(true);
    setError("");
    setSaved(false);
    try {
      const response = await postJson(path, {
        date, expectedMode: mode, station: values.get("station"),
        start: values.get("start"), end: values.get("end"),
        staffedMinutes: Number(values.get("staffed")), busyMinutes: Number(values.get("busy")),
      });
      if (!response.ok) throw new Error((await response.text()).trim());
      setSaved(true);
      setRefresh((value) => value + 1);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Work observation could not be saved.");
    } finally {
      setPending(false);
    }
  }

  return <section className={styles.surface} aria-labelledby="station-work-title">
    <div className={styles.surfaceHeading}><h2 id="station-work-title">IE staffing and observed utilization</h2><span>{date} · {mode === "simulation" ? "Simulation" : "Live"}</span></div>
    <div className={`${styles.inset} ${field.content}`}>
      <p>The IE recommendation is a supplied simulation reference. Observed utilization uses the busy minutes and staffed minutes recorded for the same station intervals.</p>
      {error && <p role="alert">{error}</p>}
      {saved && <p role="status">Work observation saved.</p>}
      {report && <>
        <p>Reference: {report.reference}. Recorded headcounts are {report.actualConfirmed ? "confirmed" : "unconfirmed or unavailable"}.</p>
        <div className={field.table} tabIndex={0} role="region" aria-label="IE staffing comparison table">
          <table><caption>Headcounts by interval</caption><thead><tr>
            <th scope="col">Station</th><th scope="col">Interval</th><th scope="col">IE</th><th scope="col">Planned</th><th scope="col">Recorded actual</th><th scope="col">Actual minus IE</th>
          </tr></thead><tbody>{report.comparison.map((row) => <tr key={`${row.station}:${row.start}`}>
            <th scope="row">{stationName(row.station)}</th><td>{row.start} to {row.end}</td><td>{row.ie}</td><td>{row.planned}</td>
            <td>{row.actual ?? "Unobserved"}</td><td>{row.actualMinusIe ?? "Unavailable"}</td>
          </tr>)}</tbody></table>
        </div>
        <dl>{(["serving", "payment"] as const).map((station) => {
          const row = report.observedUtilization.find((item) => item.station === station);
          return <div key={station}><dt>{stationName(station)} utilization</dt><dd>{row
            ? `${row.utilization === null ? "Unavailable" : percent.format(row.utilization)} · ${row.busyMinutes} busy / ${row.staffedMinutes} staffed server-minutes · ${row.samples} interval(s)`
            : "No observations"}</dd></div>;
        })}</dl>
      </>}
      <form onSubmit={(event) => void save(event)}>
        <fieldset className={field.fields} disabled={pending}>
          <legend>Record observed work</legend>
          <label>Observed station<select name="station">{(["serving", "payment"] as const).map((station) => <option key={station} value={station}>{stationName(station)}</option>)}</select></label>
          <label>Observation start<input name="start" type="time" required /></label>
          <label>Observation end<input name="end" type="time" required /></label>
          <label>Staffed server-minutes<input name="staffed" type="number" min="0" step="any" required /></label>
          <label>Busy server-minutes<input name="busy" type="number" min="0" step="any" required /></label>
          <button type="submit">{pending ? "Saving…" : "Save work observation"}</button>
        </fieldset>
      </form>
    </div>
  </section>;
}
