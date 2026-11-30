"use client";

import { apiFetch, postJson } from "@queuebrew/shared/api";
import type { CafeteriaProfile, StationId } from "@queuebrew/shared/cafeteria";
import { useState } from "react";
import styles from "./page.module.css";
import type { ShiftPlan, ShiftRow } from "./types";

const STATIONS: { id: StationId; label: string }[] = [
  { id: "serving", label: "Serving counter" },
  { id: "payment", label: "Register" },
];

function localClock(now: Date, timeZone: string): string {
  return now.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone });
}

// Today's plan with `staff` from `start` until closing; earlier hours stay as planned.
export function planFromNow(rows: ShiftRow[], staff: Record<StationId, number>, start: string, close: string): ShiftRow[] {
  const next: ShiftRow[] = [];
  for (const row of rows) {
    if (row.end <= start) next.push(row);
    else if (row.start < start) next.push({ ...row, end: start });
  }
  for (const { id } of STATIONS) next.push({ station: id, start, end: close, staff: staff[id] });
  return next;
}

export function StaffNowEditor({ staff, profile, now, maxStaff = 6, disabled, onSaved }: {
  staff: Record<StationId, number>;
  profile: CafeteriaProfile;
  now?: string;
  maxStaff?: number;
  disabled?: boolean;
  onSaved: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(staff);
  const [saving, setSaving] = useState(false);
  const [status, setStatus] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const start = localClock(now ? new Date(now) : new Date(), profile.timezone);
  const closed = start < profile.openTime || start >= profile.closeTime;

  async function save() {
    setSaving(true);
    setStatus(null);
    try {
      const current = await apiFetch("/api/admin/shift-plan");
      if (!current.ok) throw new Error("Today's plan could not be loaded.");
      const plan = await current.json() as ShiftPlan;
      const rows = planFromNow(plan.rows, draft, start, profile.closeTime);
      const response = await postJson("/api/admin/shift-plan", { date: plan.today, rows });
      if (!response.ok) throw new Error((await response.text()).trim() || "Staff could not be saved.");
      setStatus({ tone: "ok", text: `Saved from ${start} until ${profile.closeTime}. The estimate uses it now.` });
      setOpen(false);
      onSaved();
    } catch (error) {
      setStatus({ tone: "error", text: error instanceof Error ? error.message : "Staff could not be saved." });
    } finally {
      setSaving(false);
    }
  }

  if (!open) {
    return (
      <div className={styles.staffEdit}>
        <button type="button" className={styles.linkButton} disabled={disabled || closed}
          onClick={() => { setDraft(staff); setStatus(null); setOpen(true); }}>
          {closed ? "Service is closed" : "Change staff now"}
        </button>
        {status && <p className={styles.staffEditStatus} data-tone={status.tone} role="status">{status.text}</p>}
      </div>
    );
  }
  return (
    <form className={styles.staffEdit} onSubmit={(event) => { event.preventDefault(); void save(); }}>
      {STATIONS.map(({ id, label }) => (
        <label key={id}>
          <span>{label}</span>
          <input type="number" min={1} max={maxStaff} step={1} required value={draft[id]}
            onChange={(event) => setDraft({ ...draft, [id]: Math.min(maxStaff, Math.max(1, Number(event.target.value) || 1)) })} />
        </label>
      ))}
      <div className={styles.staffEditActions}>
        <button type="submit" disabled={saving}>{saving ? "Saving" : `Save from ${start}`}</button>
        <button type="button" className={styles.linkButton} onClick={() => setOpen(false)} disabled={saving}>Cancel</button>
      </div>
      {status && <p className={styles.staffEditStatus} data-tone={status.tone} role="status">{status.text}</p>}
    </form>
  );
}
