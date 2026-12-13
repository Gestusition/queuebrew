"use client";

import { apiFetch, postJson } from "@queuebrew/shared/api";
import { type AppConfig, STATION_IDS, type StationId } from "@queuebrew/shared/cafeteria";
import { Plus, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { ShiftPlanComparison } from "./ShiftPlanComparison";
import styles from "./settings.module.css";
import type { ShiftPlan, ShiftRow } from "./types";

function formatDate(day: string): string {
  return new Date(`${day}T12:00:00`).toLocaleDateString("en", { weekday: "long", month: "short", day: "numeric" });
}

function planState(plan: ShiftPlan): string {
  const day = formatDate(plan.date);
  if (plan.source === "manual") {
    const at = plan.updatedAt ? ` at ${new Date(plan.updatedAt).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" })}` : "";
    return `Plan saved by hand${plan.updatedBy ? ` by ${plan.updatedBy}` : ""}${at}; the automatic plan is not used for ${day}.`;
  }
  if (plan.source === "auto") return `Automatic plan for ${day}. Wait estimates use it.`;
  return plan.autoStaffing
    ? `No plan for ${day}: the automatic plan needs measured days, and only plans today and later dates. Estimates use the usual staff.`
    : `No plan for ${day}. Estimates use the usual staff of every station.`;
}

export function ShiftPlanEditor({ config, onConfigChange }: { config: AppConfig; onConfigChange: (config: AppConfig) => void }) {
  const profile = config.profile;
  const [date, setDate] = useState("");
  const [plan, setPlan] = useState<ShiftPlan | null>(null);
  const [rows, setRows] = useState<ShiftRow[]>([]);
  const [status, setStatus] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const stationName = (id: StationId) => profile.stations.find((station) => station.id === id)?.name ?? id;
  const usual = profile.stations.map((station) => `${station.name.toLowerCase()} ${station.staff}`).join(", ");
  const suggestion = plan?.suggestion;
  const customersSource = suggestion
    ? `median of ${suggestion.customersFrom} measured ${suggestion.sameWeekday ? `${formatDate(plan?.date ?? "").split(",")[0]}s` : `day${suggestion.customersFrom === 1 ? "" : "s"}`}`
    : "";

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

  async function send(path: string, body: unknown, success: (next: ShiftPlan) => string) {
    setSaving(true);
    setStatus(null);
    try {
      const response = await postJson(path, body);
      if (!response.ok) throw new Error((await response.text()).trim() || "The shift plan could not be saved.");
      const next = await response.json() as ShiftPlan;
      setPlan(next);
      setRows(next.rows);
      setStatus({ tone: "ok", text: success(next) });
    } catch (error) {
      setStatus({ tone: "error", text: error instanceof Error ? error.message : "The shift plan could not be saved." });
    } finally {
      setSaving(false);
    }
  }

  async function changeAutomatic(next: boolean) {
    setSaving(true);
    setStatus(null);
    try {
      const response = await postJson("/api/admin/config", { ...config.stored, autoStaffing: next });
      if (!response.ok) throw new Error((await response.text()).trim() || "The setting could not be saved.");
      onConfigChange(await response.json());
      await load(date);
    } catch (error) {
      setStatus({ tone: "error", text: error instanceof Error ? error.message : "The setting could not be saved." });
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className={styles.stack}>
      <section className={styles.surface} aria-labelledby="automatic-plan-heading">
        <div className={styles.surfaceHeading}>
          <h2 id="automatic-plan-heading">Automatic shift plan</h2>
          <span>{plan?.mode === "simulation" ? "Simulation plans, kept apart from live days" : "Staff needed each half-hour"}</span>
        </div>
        <div className={styles.inset}>
          <div className={styles.settingRow}>
            <div>
              <strong>Plan the staff automatically</strong>
              <p>Each day gets the fewest people that keep 90% of customers under the {profile.waitAlertMinutes}-minute long wait alert. A plan saved by hand replaces it for that day.</p>
            </div>
            <button type="button" className={styles.toggle} role="switch" aria-checked={profile.autoStaffing} disabled={saving}
              aria-label="Plan the staff automatically" onClick={() => void changeAutomatic(!profile.autoStaffing)}><span /></button>
          </div>
          <div className={styles.fieldGrid}>
            <label className={styles.field}>
              <span>Service date</span>
              <input type="date" value={date} onChange={(event) => { setStatus(null); if (event.target.value) void load(event.target.value); }} />
            </label>
          </div>
          {plan && suggestion && !suggestion.measured && (
            <p className={styles.planState}>
              No measured days yet. The automatic plan is built from door counts of earlier service days, so it starts after the
              first day the door counter records; until then the usual staff apply.
            </p>
          )}
          {plan && suggestion && suggestion.measured && (
            <>
              <p className={styles.planState}>
                Suggested for {formatDate(plan.date)}: {suggestion.expectedCustomers} expected customers ({customersSource}).
              </p>
              <div className={styles.suggestionScroll}>
                <table className={styles.suggestionTable}>
                  <thead>
                    <tr>
                      <th>Time</th><th>{stationName("serving")}</th><th>Of them, soup and side dish / main dish</th>
                      <th>{stationName("payment")}</th><th>Expected entries</th><th>90% wait under</th>
                    </tr>
                  </thead>
                  <tbody>{suggestion.slots.map((slot) => (
                    <tr key={slot.start} data-extra={slot.serving > (profile.stations[0]?.staff ?? 0) || slot.payment > (profile.stations[1]?.staff ?? 0)}>
                      <td>{slot.start} to {slot.end}</td>
                      <td>{slot.serving}</td>
                      <td>{slot.soup === null ? "one person, both" : `${slot.soup} / ${slot.main}`}</td>
                      <td>{slot.payment}</td>
                      <td>{slot.expectedEntries}</td>
                      <td>{slot.p90WaitMinutes.toFixed(1)} min{slot.meetsTarget ? "" : " (over the alert)"}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            </>
          )}
        </div>
      </section>

      <section className={styles.surface} aria-labelledby="shift-plan-heading">
        <div className={styles.surfaceHeading}>
          <h2 id="shift-plan-heading">Shift plan</h2>
          <span>Used by the wait estimate</span>
        </div>
        <div className={styles.inset}>
          {plan && <p className={styles.planState}>{planState(plan)}{plan.date === plan.today && " This is today."}</p>}
          <p className={styles.hint}>Rows change the usual staff ({usual}) for the times given. Saving makes this a plan by hand.</p>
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
            {plan && plan.source !== "manual" && plan.previous && (
              <button type="button" className={styles.addButton} onClick={() => { setRows(plan.previous!.rows); setStatus(null); }}>
                Copy plan of {formatDate(plan.previous.date)}
              </button>
            )}
          </div>
          <div className={styles.saveRow + " " + styles.saveSpacing}>
            <button type="button" className={styles.primaryButton} disabled={saving || !date}
              onClick={() => void send("/api/admin/shift-plan", { date, rows }, (next) => `Shift plan saved for ${formatDate(next.date)}. Wait estimates use it now.`)}>
              {saving ? "Saving..." : "Save shift plan"}
            </button>
            {plan?.source === "manual" && profile.autoStaffing && (
              <button type="button" className={styles.secondaryButton} disabled={saving}
                onClick={() => void send("/api/admin/shift-plan/auto", { date }, (next) => next.source === "auto" ? `Automatic plan in use for ${formatDate(next.date)}.` : `Saved plan removed for ${formatDate(next.date)}; the usual staff apply until measured days allow an automatic plan.`)}>
                Use automatic plan
              </button>
            )}
            <button type="button" className={styles.secondaryButton} disabled={saving} onClick={() => { setRows(plan?.rows ?? []); setStatus(null); }}>
              Discard changes
            </button>
            {status && <p className={styles.status} data-tone={status.tone} role="status">{status.text}</p>}
          </div>
        </div>
      </section>
      {plan && <ShiftPlanComparison key={`${plan.mode}:${plan.date}`} date={plan.date} initialRows={plan.rows}
        draftRows={rows} profile={profile} maxStaff={plan.maxStaff} />}
    </div>
  );
}
