"use client";

import { apiFetch, postJson } from "@queuebrew/shared/api";
import { type CafeteriaProfile, STATION_IDS, type StationId } from "@queuebrew/shared/cafeteria";
import { Plus, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import styles from "./settings.module.css";
import type { ShiftPlan, ShiftRow } from "./types";

function formatDate(day: string): string {
  return new Date(`${day}T12:00:00`).toLocaleDateString("en", { weekday: "long", month: "short", day: "numeric" });
}

export function ShiftPlanEditor({ profile }: { profile: CafeteriaProfile }) {
  const [date, setDate] = useState("");
  const [plan, setPlan] = useState<ShiftPlan | null>(null);
  const [rows, setRows] = useState<ShiftRow[]>([]);
  const [status, setStatus] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const stationName = (id: StationId) => profile.stations.find((station) => station.id === id)?.name ?? id;
  const usual = profile.stations.map((station) => `${station.name.toLowerCase()} ${station.staff}`).join(", ");

  const load = useCallback(async (day: string) => {
    try {
      const response = await apiFetch(`/api/admin/shift-plan${day ? `?date=${day}` : ""}`);
      if (!response.ok) throw new Error((await response.text()).trim() || "The shift plan could not be loaded.");
      const next = await response.json() as ShiftPlan;
      setPlan(next);
      setDate(next.date);
      setRows(next.rows);
    } catch (error) {
      setStatus({ tone: "error", text: error instanceof Error ? error.message : "The shift plan could not be loaded." });
    }
  }, []);

  useEffect(() => { void load(""); }, [load]);

  function updateRow(index: number, patch: Partial<ShiftRow>) {
    setRows((current) => current.map((row, rowIndex) => rowIndex === index ? { ...row, ...patch } : row));
    setStatus(null);
  }

  async function save() {
    setSaving(true);
    setStatus(null);
    try {
      const response = await postJson("/api/admin/shift-plan", { date, rows });
      if (!response.ok) throw new Error((await response.text()).trim() || "The shift plan could not be saved.");
      const next = await response.json() as ShiftPlan;
      setPlan(next);
      setRows(next.rows);
      setStatus({ tone: "ok", text: `Shift plan saved for ${formatDate(next.date)}. Wait estimates use it now.` });
    } catch (error) {
      setStatus({ tone: "error", text: error instanceof Error ? error.message : "The shift plan could not be saved." });
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className={styles.surface} aria-labelledby="shift-plan-heading">
      <div className={styles.surfaceHeading}>
        <h2 id="shift-plan-heading">Shift plan</h2>
        <span>{plan?.mode === "simulation" ? "Simulation plan, kept apart from live days" : "Used by the wait estimate"}</span>
      </div>
      <div className={styles.inset}>
        <p className={styles.hint}>
          Enter changes to the usual staff ({usual}) and when they apply. A station without a row keeps its usual staff.
          The model was simulated with at most two staff per station between 12:00 and 13:00; other staffing still gets an estimate with a range warning.
        </p>
        <div className={styles.fieldGrid}>
          <label className={styles.field}>
            <span>Service date</span>
            <input type="date" value={date} onChange={(event) => { setStatus(null); if (event.target.value) void load(event.target.value); }} />
          </label>
        </div>
        {plan && (
          <p className={styles.planState}>
            {plan.saved
              ? `Saved${plan.updatedBy ? ` by ${plan.updatedBy}` : ""}${plan.updatedAt ? ` at ${new Date(plan.updatedAt).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" })}` : ""}.`
              : `Not saved for ${formatDate(plan.date)}. Estimates use the usual staff of every station.`}
            {plan.date === plan.today && " This is today."}
          </p>
        )}
        <div className={styles.table} role="group" aria-label="Shifts">
          {rows.map((row, index) => (
            <div className={styles.tableRow + " " + styles.shiftRow} key={index}>
              <label className={styles.field}>
                <span>Station</span>
                <select value={row.station} onChange={(event) => updateRow(index, { station: event.target.value as StationId })}>
                  {STATION_IDS.map((id) => <option key={id} value={id}>{stationName(id)}</option>)}
                </select>
              </label>
              <label className={styles.field}>
                <span>From</span>
                <input type="text" value={row.start} placeholder="12:00" onChange={(event) => updateRow(index, { start: event.target.value })} />
              </label>
              <label className={styles.field}>
                <span>To</span>
                <input type="text" value={row.end} placeholder="13:00" onChange={(event) => updateRow(index, { end: event.target.value })} />
              </label>
              <label className={styles.field}>
                <span>Staff</span>
                <input type="number" min={1} max={plan?.maxStaff ?? 6} value={Number.isFinite(row.staff) ? row.staff : ""}
                  onChange={(event) => updateRow(index, { staff: event.target.value === "" ? Number.NaN : Number(event.target.value) })} />
              </label>
              <button type="button" className={styles.iconButton} aria-label={`Remove shift ${index + 1}`} title={`Remove shift ${index + 1}`}
                onClick={() => { setRows((current) => current.filter((_, rowIndex) => rowIndex !== index)); setStatus(null); }}>
                <Trash2 size={16} aria-hidden="true" />
              </button>
            </div>
          ))}
        </div>
        {!rows.length && <p className={styles.hint}>No changes: the usual staff serve all day.</p>}
        <div className={styles.saveRow}>
          <button type="button" className={styles.addButton} onClick={() => {
            const serving = profile.stations.find((station) => station.id === "serving");
            setRows((current) => [...current, { station: "serving", start: "12:00", end: "13:00", staff: (serving?.staff ?? 2) + 1 }]);
            setStatus(null);
          }}><Plus size={15} aria-hidden="true" /> Add shift</button>
          {plan && !plan.saved && plan.previous && (
            <button type="button" className={styles.addButton} onClick={() => { setRows(plan.previous!.rows); setStatus(null); }}>
              Copy plan of {formatDate(plan.previous.date)}
            </button>
          )}
        </div>
        <div className={styles.saveRow + " " + styles.saveSpacing}>
          <button type="button" className={styles.primaryButton} disabled={saving || !date} onClick={() => void save()}>
            {saving ? "Saving..." : "Save shift plan"}
          </button>
          <button type="button" className={styles.secondaryButton} disabled={saving} onClick={() => { setRows(plan?.rows ?? []); setStatus(null); }}>
            Discard changes
          </button>
          {status && <p className={styles.status} data-tone={status.tone} role="status">{status.text}</p>}
        </div>
      </div>
    </section>
  );
}
