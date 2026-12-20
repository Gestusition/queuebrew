"use client";

import { postJson } from "@queuebrew/shared/api";
import { type CafeteriaProfile, type DataMode, STATION_IDS, type StationId } from "@queuebrew/shared/cafeteria";
import { type FormEvent, useRef, useState } from "react";
import css from "./shift-comparison.module.css";
import styles from "./settings.module.css";
import type { ShiftRow } from "./types";

type Candidate = { id: number; rows: ShiftRow[] };
type HalfHour = {
  start: string;
  end: string;
  recordedEntries: number;
  estimatedEntries: number;
  meanWaitMinutes: number | null;
  p90WaitMinutes: number | null;
  shareOverAlert: number | null;
  extraStaffMinutes: number;
};
type Comparison = {
  date: string;
  mode: DataMode;
  waitAlertMinutes: number;
  replayThrough?: string | null;
  plans: { label: string; halfHours: HalfHour[] }[];
};

function minutes(value: number | null) {
  return value === null ? "Unavailable" : `${value} min`;
}

function ComparisonResults({ result, timezone }: { result: Comparison; timezone: string }) {
  const halfHours = result.plans[0]?.halfHours ?? [];
  return (
    <div className={css.results} aria-label="Comparison results" role="region">
      <h3>Model estimates for {result.date}</h3>
      {result.replayThrough && <p>Recorded arrivals available as of <time dateTime={result.replayThrough}>{new Date(result.replayThrough).toLocaleString("en-GB", { timeZone: timezone })}</time>.</p>}
      <p className={css.note}>
        {result.mode === "simulation" ? "Simulation entries" : "Recorded live entries"}.
        The alert threshold is {result.waitAlertMinutes} min. These estimates use the same arrivals for every plan.
      </p>
      {halfHours.length === 0 && <p className={css.note}>Service hours fall outside the model’s supported window.</p>}
      {halfHours.map(({ start, end, recordedEntries }, index) => (
        <section className={css.slot} key={start} aria-label={`${start} to ${end}`}>
          <h4>{start} to {end}</h4>
          <p className={css.note}>Recorded entries: {recordedEntries}</p>
          <div className={css.planCards}>
            {result.plans.map(({ label, halfHours: planHours }) => {
              const slot = planHours[index];
              return (
                <div className={css.resultPlan} key={label}>
                  <h5>{label}</h5>
                  <dl>
                    <div><dt>Available estimates</dt><dd>{slot.estimatedEntries}</dd></div>
                    <div><dt>Mean estimated wait</dt><dd>{minutes(slot.meanWaitMinutes)}</dd></div>
                    <div><dt>90th percentile wait</dt><dd>{minutes(slot.p90WaitMinutes)}</dd></div>
                    <div><dt>Share over alert</dt><dd>{slot.shareOverAlert === null ? "Unavailable" : `${(slot.shareOverAlert * 100).toFixed(1)}%`}</dd></div>
                    <div><dt>Extra staff-minutes</dt><dd>{slot.extraStaffMinutes}</dd></div>
                  </dl>
                </div>
              );
            })}
          </div>
        </section>
      ))}
    </div>
  );
}

export function ShiftPlanComparison({ date, initialRows, draftRows, profile, maxStaff }: {
  date: string;
  initialRows: ShiftRow[];
  draftRows: ShiftRow[];
  profile: CafeteriaProfile;
  maxStaff: number;
}) {
  const [asOf, setAsOf] = useState("");
  const [candidates, setCandidates] = useState<Candidate[]>([{ id: 1, rows: initialRows }]);
  const [result, setResult] = useState<Comparison | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const nextId = useRef(2);

  function change(update: (current: Candidate[]) => Candidate[]) {
    setCandidates(update);
    setResult(null);
    setError("");
  }

  function updateCandidate(id: number, update: (rows: ShiftRow[]) => ShiftRow[]) {
    change((current) => current.map((plan) => plan.id === id ? { ...plan, rows: update(plan.rows) } : plan));
  }

  function updateRow(id: number, index: number, row: Partial<ShiftRow>) {
    updateCandidate(id, (rows) => rows.map((current, rowIndex) => rowIndex === index ? { ...current, ...row } : current));
  }

  async function compare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    setResult(null);
    try {
      const response = await postJson("/api/admin/shift-plan/compare", {
        date,
        asOf: asOf || undefined,
        plans: candidates.map((candidate) => ({ label: `Plan ${candidate.id}`, rows: candidate.rows })),
      });
      if (!response.ok) throw new Error((await response.text()).trim() || "The plans could not be compared.");
      setResult(await response.json() as Comparison);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The plans could not be compared.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className={`${styles.surface} ${css.comparison}`} aria-labelledby="compare-plans-heading">
      <div className={styles.surfaceHeading}>
        <h2 id="compare-plans-heading">Plan comparison</h2>
        <span>Service date {date}</span>
      </div>
      <div className={styles.inset}>
        <p className={css.note}>Compare up to three draft plans using this day’s recorded arrivals. Your saved staffing stays separate.</p>
        <form onSubmit={(event) => void compare(event)} aria-busy={busy}>
          <div className={css.actions}>
            <label className={styles.field}>As of (local time)<input type="time" className={css.control} value={asOf} disabled={busy}
              onChange={(event) => { setAsOf(event.target.value); setResult(null); setError(""); }} /></label>
            <a className={`${styles.secondaryButton} ${css.control} ${css.exportLink}`} href={`/api/admin/entry-history/${date}.csv${asOf ? `?asOf=${encodeURIComponent(asOf)}` : ""}`}>Download anonymous arrivals CSV</a>
          </div>
          {candidates.map(({ id, rows }) => {
            const label = `Plan ${id}`;
            return (
              <fieldset className={css.candidate} key={id} disabled={busy}>
                <legend>{label}</legend>
                {rows.length === 0 && <p className={css.note}>Usual staffing for the full service window.</p>}
                {rows.map((row, index) => {
                  const description = `for ${label}, row ${index + 1}`;
                  return (
                    <div className={css.row} key={index}>
                      <label className={styles.field}>Station
                        <select className={css.control} aria-label={`Station ${description}`} value={row.station}
                          onChange={(event) => updateRow(id, index, { station: event.target.value as StationId })}>
                          {STATION_IDS.map((station) => (
                            <option key={station} value={station}>{profile.stations.find((item) => item.id === station)?.name ?? station}</option>
                          ))}
                        </select>
                      </label>
                      <label className={styles.field}>From
                        <input className={css.control} type="time" aria-label={`From ${description}`} required value={row.start}
                          onChange={(event) => updateRow(id, index, { start: event.target.value })} />
                      </label>
                      <label className={styles.field}>To
                        <input className={css.control} type="time" aria-label={`To ${description}`} required value={row.end}
                          onChange={(event) => updateRow(id, index, { end: event.target.value })} />
                      </label>
                      <label className={styles.field}>Staff
                        <input className={css.control} type="number" aria-label={`Staff ${description}`} min={1} max={maxStaff}
                          required value={Number.isFinite(row.staff) ? row.staff : ""}
                          onChange={(event) => updateRow(id, index, { staff: event.target.valueAsNumber })} />
                      </label>
                      <button className={`${styles.secondaryButton} ${css.control}`} type="button" aria-label={`Remove comparison shift ${description}`}
                        onClick={() => updateCandidate(id, (current) => current.filter((_, rowIndex) => rowIndex !== index))}>Remove</button>
                    </div>
                  );
                })}
                <div className={css.actions}>
                  <button className={`${styles.secondaryButton} ${css.control}`} type="button" aria-label={`Add comparison shift to ${label}`}
                    disabled={rows.length === 30} onClick={() => updateCandidate(id, (current) => [...current, {
                      station: "serving", start: profile.openTime, end: profile.closeTime, staff: profile.stations[0]?.staff ?? 2,
                    }])}>Add comparison shift</button>
                  <button className={`${styles.secondaryButton} ${css.control}`} type="button" aria-label={`Copy shift draft to ${label}`}
                    onClick={() => updateCandidate(id, () => draftRows)}>Copy shift draft</button>
                  {candidates.length > 1 && (
                    <button className={`${styles.secondaryButton} ${css.control}`} type="button" aria-label={`Remove ${label}`}
                      onClick={() => change((current) => current.filter((item) => item.id !== id))}>Remove plan</button>
                  )}
                </div>
              </fieldset>
            );
          })}
          <div className={css.actions}>
            <button className={`${styles.secondaryButton} ${css.control}`} type="button" disabled={busy || candidates.length === 3}
              onClick={() => {
                const id = nextId.current++;
                change((current) => [...current, { id, rows: [] }]);
              }}>Add comparison plan</button>
            <button className={`${styles.primaryButton} ${css.control} ${css.primary}`} disabled={busy} type="submit">
              {busy ? "Comparing…" : "Compare plans"}
            </button>
          </div>
        </form>
        {error && <p className={css.error} role="alert">{error}</p>}
        <p className={css.note} aria-live="polite">{result ? "Comparison complete." : ""}</p>
        {result && <ComparisonResults result={result} timezone={profile.timezone} />}
      </div>
    </section>
  );
}
