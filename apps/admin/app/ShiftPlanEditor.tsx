"use client";

import { apiFetch, postJson } from "@queuebrew/shared/api";
import { type AppConfig, STATION_IDS, type StationId } from "@queuebrew/shared/cafeteria";
import { Plus, Trash2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { ShiftPlanComparison } from "./ShiftPlanComparison";
import { StationWork } from './StationWork';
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
  if (plan.source === "auto") {
    return `Automatic plan for ${day}. ${plan.actual ? "It covers times without a recorded headcount." : "Wait estimates use it."}`;
  }
  if (plan.actual) return `No separate staffing plan for ${day}. Times without a recorded headcount use the usual staffing.`;
  return plan.autoStaffing
    ? `No plan for ${day}: the automatic plan needs measured days, and only plans today and later dates. Estimates use the usual staff.`
    : `No plan for ${day}. Estimates use the usual staff of every station.`;
}

export function ShiftPlanEditor({ config, onConfigChange }: { config: AppConfig; onConfigChange: (config: AppConfig) => void }) {
  const profile = config.profile;
  const [date, setDate] = useState("");
  const [plan, setPlan] = useState<ShiftPlan | null>(null);
  const [rows, setRows] = useState<ShiftRow[]>([]);
  const [status, setStatus] = useState<{ area: "planned" | "actual"; tone: "ok" | "error"; text: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const [loading, setLoading] = useState(true);
  const pendingLoad = useRef<AbortController>(null);
  const selectedPlan = plan?.date === date ? plan : null;
  const canEdit = selectedPlan !== null && !saving && !loading;
  const actual = selectedPlan?.actual;
  const stationName = (id: StationId) => profile.stations.find((station) => station.id === id)?.name ?? id;
  const usual = profile.stations.map((station) => `${station.name.toLowerCase()} ${station.staff}`).join(", ");
  const suggestion = selectedPlan?.suggestion;
  const customersSource = suggestion
    ? `median of ${suggestion.customersFrom} measured ${suggestion.sameWeekday ? `${formatDate(plan?.date ?? "").split(",")[0]}s` : `day${suggestion.customersFrom === 1 ? "" : "s"}`}`
    : "";

  const load = useCallback(async (day: string) => {
    pendingLoad.current?.abort();
    const request = new AbortController();
    pendingLoad.current = request;
    setLoading(true);
    try {
      const response = await apiFetch(`/api/admin/shift-plan${day ? `?date=${day}` : ""}`, { signal: request.signal });
      if (!response.ok) throw new Error((await response.text()).trim() || "The shift plan could not be loaded.");
      const next = await response.json() as ShiftPlan;
      if (request.signal.aborted) return;
      setPlan(next);
      setDate(next.date);
      setRows(next.rows);
    } catch (error) {
      if (!request.signal.aborted) {
        setStatus({ area: "planned", tone: "error", text: error instanceof Error ? error.message : "The shift plan could not be loaded." });
      }
    } finally {
      if (!request.signal.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load("");
    return () => pendingLoad.current?.abort();
  }, [load]);

  function updateRow(index: number, patch: Partial<ShiftRow>) {
    setRows((current) => current.map((row, rowIndex) => rowIndex === index ? { ...row, ...patch } : row));
    setStatus(null);
  }

  async function send(path: string, body: unknown, success: (next: ShiftPlan) => string, area: "planned" | "actual" = "planned") {
    if (!canEdit) return;
    setSaving(true);
    setStatus(null);
    try {
      const response = await postJson(path, body);
      if (!response.ok) throw new Error((await response.text()).trim() || "The shift plan could not be saved.");
      const next = await response.json() as ShiftPlan;
      setPlan(next);
      if (area === "planned") setRows(next.rows);
      setStatus({ area, tone: "ok", text: success(next) });
    } catch (error) {
      setStatus({ area, tone: "error", text: error instanceof Error ? error.message : "The shift plan could not be saved." });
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
      setStatus({ area: "planned", tone: "error", text: error instanceof Error ? error.message : "The setting could not be saved." });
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
            <button type="button" className={styles.toggle} role="switch" aria-checked={profile.autoStaffing} disabled={saving || loading}
              aria-label="Plan the staff automatically" onClick={() => void changeAutomatic(!profile.autoStaffing)}><span /></button>
          </div>
          <div className={styles.fieldGrid}>
            <label className={styles.field}>
              <span>Service date</span>
              <input type="date" className={styles.serviceDate} value={date} disabled={saving} onChange={(event) => {
                const selected = event.target.value;
                if (selected) {
                  setStatus(null);
                  setDate(selected);
                  void load(selected);
                }
              }} />
            </label>
          </div>
          {loading && <p className={styles.planState} role="status">Loading shift plan…</p>}
          {selectedPlan && suggestion && !suggestion.measured && (
            <p className={styles.planState}>
              No measured days yet. The automatic plan is built from door counts of earlier service days, so it starts after the
              first day the door counter records; until then the usual staff apply.
            </p>
          )}
          {selectedPlan && suggestion && suggestion.measured && (
            <>
              <p className={styles.planState}>
                Suggested for {formatDate(selectedPlan.date)}: {suggestion.expectedCustomers} expected customers ({customersSource}).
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
          <span>Planned staffing</span>
        </div>
        <div className={styles.inset}>
          {selectedPlan && <p className={styles.planState}>{planState(selectedPlan)}{selectedPlan.date === selectedPlan.today && " This is today."}</p>}
          <p className={styles.hint}>Rows change the usual staff ({usual}) for the times given. Saving makes this a plan by hand.</p>
          <div className={styles.table} role="group" aria-label="Shifts">
            {selectedPlan && rows.map((row, index) => (
              <div className={styles.tableRow + " " + styles.shiftRow} key={index}>
                <label className={styles.field}>
                  <span>Station</span>
                  <select value={row.station} disabled={!canEdit}
                    onChange={(event) => updateRow(index, { station: event.target.value as StationId })}>
                    {STATION_IDS.map((id) => <option key={id} value={id}>{stationName(id)}</option>)}
                  </select>
                </label>
                <label className={styles.field}>
                  <span>From</span>
                  <input type="text" value={row.start} placeholder="12:00" disabled={!canEdit}
                    onChange={(event) => updateRow(index, { start: event.target.value })} />
                </label>
                <label className={styles.field}>
                  <span>To</span>
                  <input type="text" value={row.end} placeholder="13:00" disabled={!canEdit}
                    onChange={(event) => updateRow(index, { end: event.target.value })} />
                </label>
                <label className={styles.field}>
                  <span>Staff</span>
                  <input type="number" min={1} max={plan?.maxStaff ?? 6} disabled={!canEdit}
                    value={Number.isFinite(row.staff) ? row.staff : ""}
                    onChange={(event) => updateRow(index, { staff: event.target.value === "" ? Number.NaN : Number(event.target.value) })} />
                </label>
                <button type="button" className={styles.iconButton} aria-label={`Remove shift ${index + 1}`} title={`Remove shift ${index + 1}`} disabled={!canEdit}
                  onClick={() => { setRows((current) => current.filter((_, rowIndex) => rowIndex !== index)); setStatus(null); }}>
                  <Trash2 size={16} aria-hidden="true" />
                </button>
              </div>
            ))}
          </div>
          {selectedPlan && !rows.length && <p className={styles.hint}>No planned changes. The plan uses the usual staffing.</p>}
          <div className={styles.saveRow}>
            <button type="button" className={styles.addButton} disabled={!canEdit} onClick={() => {
              const serving = profile.stations.find((station) => station.id === "serving");
              setRows((current) => [...current, { station: "serving", start: "12:00", end: "13:00", staff: (serving?.staff ?? 2) + 1 }]);
              setStatus(null);
            }}><Plus size={15} aria-hidden="true" /> Add shift</button>
            {selectedPlan && selectedPlan.source !== "manual" && selectedPlan.previous && (
              <button type="button" className={styles.addButton} disabled={!canEdit}
                onClick={() => { setRows(selectedPlan.previous!.rows); setStatus(null); }}>
                Copy plan of {formatDate(selectedPlan.previous.date)}
              </button>
            )}
          </div>
          <div className={styles.saveRow + " " + styles.saveSpacing}>
            <button type="button" className={styles.primaryButton} disabled={!canEdit}
              onClick={() => void send("/api/admin/shift-plan", { date, rows }, (next) =>
                `Shift plan saved for ${formatDate(next.date)}. ${next.actual ? "Actual staffing takes precedence where recorded." : "Wait estimates use it now."}`)}>
              {saving ? "Saving..." : "Save shift plan"}
            </button>
            {selectedPlan?.source === "manual" && profile.autoStaffing && (
              <button type="button" className={styles.secondaryButton} disabled={!canEdit}
                onClick={() => void send("/api/admin/shift-plan/auto", { date }, (next) => {
                  const nextDate = formatDate(next.date);
                  if (next.actual) return `Saved plan removed for ${nextDate}. Recorded staffing still takes precedence.`;
                  return next.source === "auto"
                    ? `Automatic plan in use for ${nextDate}.`
                    : `Saved plan removed for ${nextDate}. The usual staff apply until measured days allow an automatic plan.`;
                })}>
                Use automatic plan
              </button>
            )}
            <button type="button" className={styles.secondaryButton} disabled={!canEdit} onClick={() => { setRows(selectedPlan?.rows ?? []); setStatus(null); }}>
              Discard changes
            </button>
            {status?.area === "planned" && <p className={styles.status} data-tone={status.tone} role="status">{status.text}</p>}
          </div>
        </div>
      </section>
      <section className={styles.surface} aria-labelledby="actual-staffing-heading">
        <div className={styles.surfaceHeading}>
          <h2 id="actual-staffing-heading">Actual staffing</h2>
          <span>{selectedPlan?.mode === "simulation" ? "Simulation" : "Recorded headcounts"}</span>
        </div>
        <div className={styles.inset}>
          {selectedPlan && !actual && <p className={styles.actualNote}>
            No actual staffing recorded for this day. The estimate uses {selectedPlan.source === "usual" ? "the usual staffing" : "the shift plan"}.
          </p>}
          {actual && selectedPlan && (
            <>
              <p className={styles.actualNote}>
                {actual.confirmedAt
                  ? `Confirmed actual staffing on ${new Date(actual.confirmedAt).toLocaleDateString("en-GB", { timeZone: profile.timezone, dateStyle: "medium" })}.`
                  : "Recorded staffing is awaiting confirmation."}
              </p>
              <table className={styles.actualTable}>
                <caption className={styles.srOnlyLabel}>Recorded staffing intervals</caption>
                <thead><tr>
                  <th scope="col">Station</th><th scope="col">From</th><th scope="col">To</th><th scope="col">Staff</th>
                </tr></thead>
                <tbody>{actual.rows.map((row) => (
                  <tr key={`${row.station}-${row.start}`}>
                    <th scope="row">{stationName(row.station)}</th>
                    <td>{row.start}</td><td>{row.end}</td><td>{row.staff}</td>
                  </tr>
                ))}</tbody>
              </table>
              <p className={styles.actualNote}>
                The latest recorded count carries forward through closing. The estimate uses the shift plan or usual staffing outside these intervals.
              </p>
              {!actual.confirmedAt && (
                <>
                  {date >= selectedPlan.today && <p id="actual-staffing-confirm-hint" className={styles.actualNote}>
                    Confirmation is available after this cafeteria day ends.
                  </p>}
                  <button type="button" className={`${styles.primaryButton} ${styles.confirmActual}`}
                    disabled={!canEdit || date >= selectedPlan.today}
                    aria-describedby={date >= selectedPlan.today ? "actual-staffing-confirm-hint" : undefined}
                    onClick={() => void send("/api/admin/shift-plan/actual/confirm", { date, expectedMode: selectedPlan.mode },
                      () => "Actual plan confirmed.", "actual")}>
                    Confirm actual plan
                  </button>
                </>
              )}
                </>
          )}
          {status?.area === "actual" && <p className={styles.status} data-tone={status.tone}
            role={status.tone === "error" ? "alert" : "status"}>{status.text}</p>}
        </div>
      </section>
      {selectedPlan && <ShiftPlanComparison key={`${selectedPlan.mode}:${selectedPlan.date}`}
        date={selectedPlan.date} initialRows={selectedPlan.rows} draftRows={rows} profile={profile} maxStaff={selectedPlan.maxStaff} />}
      {selectedPlan && <StationWork key={JSON.stringify([date, selectedPlan.mode, selectedPlan.rows, selectedPlan.actual])}
        date={date} mode={selectedPlan.mode} profile={profile} />}
    </div>
  );
}
