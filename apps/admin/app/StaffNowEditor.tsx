"use client";

import { postJson } from "@queuebrew/shared/api";
import type { CafeteriaProfile, DataMode, StationId } from "@queuebrew/shared/cafeteria";
import { useEffect, useRef, useState } from "react";
import styles from "./page.module.css";

const STATIONS: { id: StationId; label: string }[] = [
  { id: "serving", label: "Serving counter" },
  { id: "payment", label: "Register" },
];

function localClock(now: Date, timeZone: string): string {
  return now.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone });
}

export function StaffNowEditor({ staff, profile, now, mode, maxStaff = 6, disabled, onSaved }: {
  staff: Record<StationId, number>;
  profile: CafeteriaProfile;
  now?: string;
  mode: DataMode;
  maxStaff?: number;
  disabled?: boolean;
  onSaved: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(staff);
  const [saving, setSaving] = useState(false);
  const [status, setStatus] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const firstField = useRef<HTMLInputElement>(null);
  const moveFocus = useRef(false);
  const start = localClock(now ? new Date(now) : new Date(), profile.timezone);
  const closed = start < profile.openTime || start >= profile.closeTime;

  useEffect(() => {
    if (!moveFocus.current) return;
    moveFocus.current = false;
    if (open) firstField.current?.focus();
    else trigger.current?.focus();
  }, [open]);

  function showEditor(next: boolean) {
    moveFocus.current = true;
    setOpen(next);
  }

  async function save() {
    if (saving || disabled || closed) return;
    setSaving(true);
    setStatus(null);
    try {
      const response = await postJson("/api/admin/shift-plan/actual-now", { ...draft, expectedMode: mode });
      if (!response.ok) throw new Error((await response.text()).trim() || "Staff could not be saved.");
      const { effectiveFrom }: { effectiveFrom: string } = await response.json();
      setStatus({ tone: "ok", text: `Saved from ${effectiveFrom} as actual staffing. The estimate uses it now.` });
      showEditor(false);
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
        <button type="button" ref={trigger} className={styles.linkButton} disabled={disabled || closed}
          onClick={() => { setDraft(staff); setStatus(null); showEditor(true); }}>
          {closed ? "Service is closed" : "Change staff now"}
        </button>
        {status && <p className={styles.staffEditStatus} data-tone={status.tone} role="status">{status.text}</p>}
      </div>
    );
  }
  return (
    <form className={styles.staffEdit} aria-label="Record actual staffing"
      onSubmit={(event) => { event.preventDefault(); void save(); }}>
      {STATIONS.map(({ id, label }) => (
        <label key={id}>
          <span>{label}</span>
          <input type="number" ref={id === "serving" ? firstField : undefined}
            min={1} max={maxStaff} step={1} required value={draft[id]} disabled={saving || disabled || closed}
            onChange={(event) => setDraft({ ...draft, [id]: Math.min(maxStaff, Math.max(1, Number(event.target.value) || 1)) })} />
        </label>
      ))}
      <div className={styles.staffEditActions}>
        <button type="submit" disabled={saving || disabled || closed}>{saving ? "Saving" : `Save from ${start}`}</button>
        <button type="button" className={styles.linkButton} onClick={() => { setStatus(null); showEditor(false); }}
          disabled={saving}>Cancel</button>
      </div>
      {closed && <p className={styles.staffEditStatus} role="status">Service is closed.</p>}
      {status && <p className={styles.staffEditStatus} data-tone={status.tone} role="alert">{status.text}</p>}
    </form>
  );
}
