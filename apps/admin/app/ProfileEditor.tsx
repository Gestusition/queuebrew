"use client";

import { postJson } from "@queuebrew/shared/api";
import { type CafeteriaProfile, titleCase, WEEKDAYS } from "@queuebrew/shared/cafeteria";
import { Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import styles from "./settings.module.css";

type NumberFieldProps = {
  label: string;
  value: number;
  onChange: (value: number) => void;
  min?: number;
  max?: number;
  step?: number;
  suffix?: string;
};

function NumberField({ label, value, onChange, min, max, step = 1, suffix }: NumberFieldProps) {
  return (
    <label className={styles.field}>
      <span>{label}</span>
      <span className={styles.inputWithSuffix}>
        <input type="number" value={Number.isFinite(value) ? value : ""} min={min} max={max} step={step}
          onChange={(event) => onChange(event.target.value === "" ? Number.NaN : Number(event.target.value))} />
        {suffix && <em>{suffix}</em>}
      </span>
    </label>
  );
}

function TextField({ label, value, onChange, placeholder }: { label: string; value: string; onChange: (value: string) => void; placeholder?: string }) {
  return (
    <label className={styles.field}>
      <span>{label}</span>
      <input type="text" value={value} placeholder={placeholder} onChange={(event) => onChange(event.target.value)} />
    </label>
  );
}

function RemoveButton({ label, onClick, disabled }: { label: string; onClick: () => void; disabled?: boolean }) {
  return (
    <button type="button" className={styles.iconButton} onClick={onClick} disabled={disabled} aria-label={label} title={label}>
      <Trash2 size={16} aria-hidden="true" />
    </button>
  );
}

export function ProfileEditor({ profile, onSaved }: { profile: CafeteriaProfile; onSaved: (profile: CafeteriaProfile) => void }) {
  const [draft, setDraft] = useState<CafeteriaProfile>(profile);
  const [categories, setCategories] = useState(profile.menuCategories.join(", "));
  const [status, setStatus] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    setDraft(profile);
    setCategories(profile.menuCategories.join(", "));
  }, [profile]);

  function update<K extends keyof CafeteriaProfile>(key: K, value: CafeteriaProfile[K]) {
    setDraft((current) => ({ ...current, [key]: value }));
    setStatus(null);
  }

  function updateRow<K extends "periods" | "arrivalIntervals" | "stations">(key: K, index: number, patch: Partial<CafeteriaProfile[K][number]>) {
    setDraft((current) => ({
      ...current,
      [key]: current[key].map((row, rowIndex) => rowIndex === index ? { ...row, ...patch } : row),
    }));
    setStatus(null);
  }

  function removeRow(key: "periods" | "arrivalIntervals" | "stations", index: number) {
    setDraft((current) => ({ ...current, [key]: current[key].filter((_, rowIndex) => rowIndex !== index) }));
    setStatus(null);
  }

  async function save() {
    setSaving(true);
    setStatus(null);
    const next: CafeteriaProfile = {
      ...draft,
      menuCategories: categories.split(",").map((item) => item.trim().toLowerCase().replace(/\s+/g, "-")).filter(Boolean),
    };
    try {
      const response = await postJson("/api/admin/config", next);
      if (!response.ok) {
        const text = (await response.text()).trim();
        throw new Error(response.status === 403 ? "Only admins can change these settings." : text || "Settings could not be saved.");
      }
      const result = await response.json();
      onSaved(result.profile);
      setStatus({ tone: "ok", text: "Settings saved. Forecasts and staffing were recalculated." });
    } catch (error) {
      setStatus({ tone: "error", text: error instanceof Error ? error.message : "Settings could not be saved." });
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className={styles.surface} aria-labelledby="profile-heading">
      <div className={styles.surfaceHeading}><h2 id="profile-heading">Cafeteria profile</h2><span>Used by forecasts, staffing, demo, and simulation</span></div>
      <div className={styles.inset}>
        <fieldset className={styles.group}>
          <legend>General</legend>
          <div className={styles.fieldGrid}>
            <TextField label="Cafeteria name" value={draft.name} onChange={(value) => update("name", value)} />
            <TextField label="Time zone" value={draft.timezone} placeholder="Europe/Istanbul" onChange={(value) => update("timezone", value)} />
            <NumberField label="Opening hour" value={draft.openHour} min={0} max={23} onChange={(value) => update("openHour", value)} />
            <NumberField label="Closing hour" value={draft.closeHour} min={1} max={24} onChange={(value) => update("closeHour", value)} />
          </div>
        </fieldset>

        <fieldset className={styles.group}>
          <legend>Alerts and staffing</legend>
          <div className={styles.fieldGrid}>
            <NumberField label="High demand alert" value={draft.occupancyAlertThreshold} min={1} suffix="people" onChange={(value) => update("occupancyAlertThreshold", value)} />
            <NumberField label="Target wait" value={draft.targetWaitMinutes} min={1} step={0.5} suffix="min" onChange={(value) => update("targetWaitMinutes", value)} />
            <NumberField label="Maximum utilization" value={draft.maxUtilization} min={0.05} max={0.99} step={0.01} onChange={(value) => update("maxUtilization", value)} />
            <NumberField label="Most staff to suggest" value={draft.maxServers} min={1} max={50} onChange={(value) => update("maxServers", value)} />
          </div>
        </fieldset>

        <fieldset className={styles.group}>
          <legend>Expected customers</legend>
          <div className={styles.fieldGrid}>
            {WEEKDAYS.map((day) => (
              <NumberField key={day} label={titleCase(day)} value={draft.dailyCustomers[day]} min={0}
                onChange={(value) => update("dailyCustomers", { ...draft.dailyCustomers, [day]: value })} />
            ))}
            <NumberField label="Wet dish share" value={draft.wetShare} min={0} max={1} step={0.05} onChange={(value) => update("wetShare", value)} />
          </div>
        </fieldset>

        <fieldset className={styles.group}>
          <legend>Arrival pattern</legend>
          <p className={styles.hint}>Relative share of the day&apos;s customers arriving in each interval.</p>
          <div className={styles.table} role="table" aria-label="Arrival intervals">
            {draft.arrivalIntervals.map((interval, index) => (
              <div className={styles.tableRow} role="row" key={index}>
                <TextField label="Start" value={interval.start} placeholder="11:30" onChange={(value) => updateRow("arrivalIntervals", index, { start: value })} />
                <TextField label="End" value={interval.end} placeholder="12:00" onChange={(value) => updateRow("arrivalIntervals", index, { end: value })} />
                <NumberField label="Weight" value={interval.weight} min={0} onChange={(value) => updateRow("arrivalIntervals", index, { weight: value })} />
                <RemoveButton label={`Remove interval ${index + 1}`} disabled={draft.arrivalIntervals.length === 1} onClick={() => removeRow("arrivalIntervals", index)} />
              </div>
            ))}
          </div>
          <button type="button" className={styles.addButton} onClick={() => {
            const last = draft.arrivalIntervals.at(-1);
            update("arrivalIntervals", [...draft.arrivalIntervals, { start: last?.end ?? "12:00", end: last?.end ?? "12:30", weight: 0 }]);
          }}><Plus size={15} aria-hidden="true" /> Add interval</button>
        </fieldset>

        <fieldset className={styles.group}>
          <legend>Service periods</legend>
          <div className={styles.table} role="table" aria-label="Service periods">
            {draft.periods.map((period, index) => (
              <div className={styles.tableRow} role="row" key={index}>
                <TextField label="Label" value={period.label} onChange={(value) => updateRow("periods", index, { label: value })} />
                <NumberField label="From hour" value={period.startHour} min={0} max={23} onChange={(value) => updateRow("periods", index, { startHour: value })} />
                <NumberField label="To hour" value={period.endHour} min={1} max={24} onChange={(value) => updateRow("periods", index, { endHour: value })} />
                <RemoveButton label={`Remove period ${period.label}`} disabled={draft.periods.length === 1} onClick={() => removeRow("periods", index)} />
              </div>
            ))}
          </div>
          <button type="button" className={styles.addButton} onClick={() => update("periods", [...draft.periods, { label: "New period", startHour: draft.openHour, endHour: draft.closeHour }])}>
            <Plus size={15} aria-hidden="true" /> Add period
          </button>
        </fieldset>

        <fieldset className={styles.group}>
          <legend>Service stations</legend>
          <p className={styles.hint}>Customers pass the stations in this order. Service times are mean seconds per customer.</p>
          <div className={styles.table} role="table" aria-label="Service stations">
            {draft.stations.map((station, index) => (
              <div className={styles.tableRow + " " + styles.stationRow} role="row" key={index}>
                <TextField label="Id" value={station.id} onChange={(value) => updateRow("stations", index, { id: value })} />
                <TextField label="Name" value={station.name} onChange={(value) => updateRow("stations", index, { name: value })} />
                <NumberField label="Servers" value={station.servers} min={1} max={20} onChange={(value) => updateRow("stations", index, { servers: value })} />
                <NumberField label="Service" value={station.serviceSeconds} min={1} suffix="s" onChange={(value) => updateRow("stations", index, { serviceSeconds: value })} />
                <NumberField label="Wet dish service" value={station.wetServiceSeconds ?? Number.NaN} min={1} suffix="s"
                  onChange={(value) => updateRow("stations", index, { wetServiceSeconds: Number.isFinite(value) ? value : null })} />
                <RemoveButton label={`Remove station ${station.name}`} disabled={draft.stations.length === 1} onClick={() => removeRow("stations", index)} />
              </div>
            ))}
          </div>
          <button type="button" className={styles.addButton} onClick={() => update("stations", [...draft.stations, {
            id: `station-${draft.stations.length + 1}`, name: "New station", servers: 1, serviceSeconds: 10, wetServiceSeconds: null,
          }])}><Plus size={15} aria-hidden="true" /> Add station</button>
        </fieldset>

        <fieldset className={styles.group}>
          <legend>Menu and simulated sensors</legend>
          <div className={styles.fieldGrid}>
            <TextField label="Menu categories (comma separated)" value={categories} onChange={(value) => { setCategories(value); setStatus(null); }} />
            <NumberField label="Missed crossing rate" value={draft.sensorMissRate} min={0} max={0.5} step={0.005} onChange={(value) => update("sensorMissRate", value)} />
            <NumberField label="Double count rate" value={draft.sensorDoubleCountRate} min={0} max={0.5} step={0.005} onChange={(value) => update("sensorDoubleCountRate", value)} />
          </div>
        </fieldset>

        <div className={styles.saveRow}>
          <button type="button" className={styles.primaryButton} disabled={saving} onClick={() => void save()}>{saving ? "Saving..." : "Save profile"}</button>
          <button type="button" className={styles.secondaryButton} disabled={saving} onClick={() => { setDraft(profile); setCategories(profile.menuCategories.join(", ")); setStatus(null); }}>Discard changes</button>
          {status && <p className={styles.status} data-tone={status.tone} role="status">{status.text}</p>}
        </div>
      </div>
    </section>
  );
}
