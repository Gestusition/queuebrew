"use client";

import { postJson } from "@queuebrew/shared/api";
import { type AppConfig, type CafeteriaProfile, titleCase, WEEKDAYS } from "@queuebrew/shared/cafeteria";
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
  disabled?: boolean;
};

const ITEM_LABELS: Record<string, string> = { soup: "Soup", side: "Side dish", main: "Main dish", payment: "Payment" };

function NumberField({ label, value, onChange, min, max, step = 1, suffix, disabled }: NumberFieldProps) {
  return (
    <label className={styles.field}>
      <span>{label}</span>
      <span className={styles.inputWithSuffix}>
        <input type="number" value={Number.isFinite(value) ? value : ""} min={min} max={max} step={step} disabled={disabled}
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

function AutoSwitch({ label, checked, text, onChange }: { label: string; checked: boolean; text: string; onChange: (next: boolean) => void }) {
  return (
    <div className={styles.autoRow}>
      <button type="button" className={styles.toggle} role="switch" aria-checked={checked} aria-label={label} onClick={() => onChange(!checked)}><span /></button>
      <span><strong>{label}</strong> {text}</span>
    </div>
  );
}

export function ProfileEditor({ config, onSaved }: { config: AppConfig; onSaved: (config: AppConfig) => void }) {
  const profile = config.stored;
  const measured = config.measured;
  const [draft, setDraft] = useState<CafeteriaProfile>(profile);
  const [status, setStatus] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    setDraft(profile);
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

  function updateTask(stationIndex: number, taskIndex: number, patch: Partial<CafeteriaProfile["stations"][number]["tasks"][number]>) {
    setDraft((current) => ({
      ...current,
      stations: current.stations.map((station, index) => index !== stationIndex ? station : {
        ...station,
        tasks: station.tasks.map((task, position) => position === taskIndex ? { ...task, ...patch } : task),
      }),
    }));
    setStatus(null);
  }

  function removeRow(key: "periods" | "arrivalIntervals", index: number) {
    setDraft((current) => ({ ...current, [key]: current[key].filter((_, rowIndex) => rowIndex !== index) }));
    setStatus(null);
  }

  async function save() {
    setSaving(true);
    setStatus(null);
    try {
      const response = await postJson("/api/admin/config", draft);
      if (!response.ok) {
        const text = (await response.text()).trim();
        throw new Error(response.status === 403 ? "Only admins can change these settings." : text || "Settings could not be saved.");
      }
      const result = await response.json() as AppConfig;
      onSaved(result);
      setStatus({ tone: "ok", text: "Settings saved. Wait estimates and the simulation use them now." });
    } catch (error) {
      setStatus({ tone: "error", text: error instanceof Error ? error.message : "Settings could not be saved." });
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className={styles.surface} aria-labelledby="profile-heading">
      <div className={styles.surfaceHeading}><h2 id="profile-heading">Cafeteria profile</h2><span>Used by wait estimates, demo, and simulation</span></div>
      <div className={styles.inset}>
        <fieldset className={styles.group}>
          <legend>General</legend>
          <div className={styles.fieldGrid}>
            <TextField label="Cafeteria name" value={draft.name} onChange={(value) => update("name", value)} />
            <TextField label="Time zone" value={draft.timezone} placeholder="Europe/Istanbul" onChange={(value) => update("timezone", value)} />
            <TextField label="Opening time" value={draft.openTime} placeholder="11:30" onChange={(value) => update("openTime", value)} />
            <TextField label="Closing time" value={draft.closeTime} placeholder="15:00" onChange={(value) => update("closeTime", value)} />
          </div>
        </fieldset>

        <fieldset className={styles.group}>
          <legend>Alerts and staffing</legend>
          <div className={styles.fieldGrid}>
            <NumberField label="Long wait alert" value={draft.waitAlertMinutes} min={1} step={0.5} suffix="min" onChange={(value) => update("waitAlertMinutes", value)} />
            <NumberField label="Door to line walk" value={draft.walkSeconds} min={0} max={300} step={1} suffix="s" onChange={(value) => update("walkSeconds", value)} />
          </div>
          <div className={styles.settingRow + " " + styles.settingDivider}>
            <div>
              <strong>Automatic staffing</strong>
              <p>Staff needed and the daily plan are worked out from the door counts: live during service, and from measured days for the plan.</p>
            </div>
            <button type="button" className={styles.toggle} role="switch" aria-checked={draft.autoStaffing}
              aria-label="Automatic staffing" onClick={() => update("autoStaffing", !draft.autoStaffing)}><span /></button>
          </div>
        </fieldset>

        <fieldset className={styles.group}>
          <legend>Expected customers</legend>
          <AutoSwitch label="Automatic expected customers" checked={draft.autoDailyCustomers} onChange={(next) => update("autoDailyCustomers", next)}
            text={measured.days
              ? `Days with door counts show the median of their measured days; other days use the value entered.`
              : "No measured days yet: the values entered are used until the door counter records service days."} />
          <div className={styles.fieldGrid}>
            {WEEKDAYS.map((day) => {
              const learned = draft.autoDailyCustomers ? measured.dailyCustomers[day] : undefined;
              return learned === undefined
                ? <NumberField key={day} label={titleCase(day)} value={draft.dailyCustomers[day]} min={0}
                  onChange={(value) => update("dailyCustomers", { ...draft.dailyCustomers, [day]: value })} />
                : <NumberField key={day} label={titleCase(day)} value={learned} disabled onChange={() => undefined}
                  suffix={`measured, ${measured.daysPerWeekday[day]} day${measured.daysPerWeekday[day] === 1 ? "" : "s"}`} />;
            })}
          </div>
        </fieldset>

        <fieldset className={styles.group}>
          <legend>Arrival pattern</legend>
          <AutoSwitch label="Automatic arrival pattern" checked={draft.autoArrivalPattern} onChange={(next) => update("autoArrivalPattern", next)}
            text={measured.arrivalShares
              ? `Weights are the percent of door entries in each interval over ${measured.days} measured day${measured.days === 1 ? "" : "s"}.`
              : "No measured days yet: the weights entered are used until the door counter records service days."} />
          <div className={styles.table} role="group" aria-label="Arrival intervals">
            {draft.arrivalIntervals.map((interval, index) => (
              <div className={styles.tableRow} key={index}>
                <TextField label="Start" value={interval.start} placeholder="11:30" onChange={(value) => updateRow("arrivalIntervals", index, { start: value })} />
                <TextField label="End" value={interval.end} placeholder="12:00" onChange={(value) => updateRow("arrivalIntervals", index, { end: value })} />
                {draft.autoArrivalPattern && measured.arrivalShares && measured.arrivalShares.length === draft.arrivalIntervals.length
                  ? <NumberField label="Weight" value={measured.arrivalShares[index]} disabled suffix="% measured" onChange={() => undefined} />
                  : <NumberField label="Weight" value={interval.weight} min={0} onChange={(value) => updateRow("arrivalIntervals", index, { weight: value })} />}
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
          <div className={styles.table} role="group" aria-label="Service periods">
            {draft.periods.map((period, index) => (
              <div className={styles.tableRow} key={index}>
                <TextField label="Label" value={period.label} onChange={(value) => updateRow("periods", index, { label: value })} />
                <NumberField label="From hour" value={period.startHour} min={0} max={23} onChange={(value) => updateRow("periods", index, { startHour: value })} />
                <NumberField label="To hour" value={period.endHour} min={1} max={24} onChange={(value) => updateRow("periods", index, { endHour: value })} />
                <RemoveButton label={`Remove period ${period.label}`} disabled={draft.periods.length === 1} onClick={() => removeRow("periods", index)} />
              </div>
            ))}
          </div>
          <button type="button" className={styles.addButton} onClick={() => update("periods", [...draft.periods, { label: "New period", startHour: Number(draft.openTime.split(":")[0]), endHour: Number(draft.closeTime.split(":")[0]) }])}>
            <Plus size={15} aria-hidden="true" /> Add period
          </button>
        </fieldset>

        <fieldset className={styles.group}>
          <legend>Service stations</legend>
          <p className={styles.hint}>Every customer gets each item. Times are seconds per customer; the same person serves the soup and the side dish. Usual staff work whenever the day&apos;s shift plan has no row.</p>
          <div className={styles.table} role="group" aria-label="Service stations">
            {draft.stations.map((station, index) => (
              <div className={styles.stationBlock} key={station.id}>
                <div className={styles.tableRow + " " + styles.stationRow}>
                  <TextField label={`${station.id === "serving" ? "Serving counter" : "Register"} station name`} value={station.name} onChange={(value) => updateRow("stations", index, { name: value })} />
                  <NumberField label={`Usual staff at the ${station.id === "serving" ? "serving counter" : "register"}`} value={station.staff} min={1} max={6} onChange={(value) => updateRow("stations", index, { staff: value })} />
                </div>
                {station.tasks.map((task, position) => {
                  const item = ITEM_LABELS[task.id] ?? task.id;
                  return (
                    <div className={styles.tableRow + " " + styles.taskRow} key={task.id}>
                      <TextField label={`${item} name`} value={task.name} onChange={(value) => updateTask(index, position, { name: value })} />
                      <NumberField label={`${item} seconds per customer`} value={task.seconds} min={1} step={0.01} suffix="s" onChange={(value) => updateTask(index, position, { seconds: value })} />
                      <NumberField label={`${item} standard deviation`} value={task.sdSeconds} min={0} step={0.01} suffix="s" onChange={(value) => updateTask(index, position, { sdSeconds: value })} />
                    </div>
                  );
                })}
              </div>
            ))}
          </div>
        </fieldset>

        <fieldset className={styles.group}>
          <legend>Simulated sensors</legend>
          <div className={styles.fieldGrid}>
            <NumberField label="Missed crossing rate" value={draft.sensorMissRate} min={0} max={0.5} step={0.005} onChange={(value) => update("sensorMissRate", value)} />
            <NumberField label="Double count rate" value={draft.sensorDoubleCountRate} min={0} max={0.5} step={0.005} onChange={(value) => update("sensorDoubleCountRate", value)} />
          </div>
        </fieldset>

        <div className={styles.saveRow}>
          <button type="button" className={styles.primaryButton} disabled={saving} onClick={() => void save()}>{saving ? "Saving..." : "Save profile"}</button>
          <button type="button" className={styles.secondaryButton} disabled={saving} onClick={() => { setDraft(profile); setStatus(null); }}>Discard changes</button>
          {status && <p className={styles.status} data-tone={status.tone} role="status">{status.text}</p>}
        </div>
      </div>
    </section>
  );
}
