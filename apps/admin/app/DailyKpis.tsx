"use client";

import { apiFetch, POLL_INTERVAL_MS } from "@queuebrew/shared/api";
import { useEffect, useState } from "react";
import { ArrivalCoverage } from "./ArrivalCoverage";
import styles from "./page.module.css";
import kpiStyles from "./dailyKpis.module.css";

type KpiDay = {
  date: string;
  recordedEntries: number;
  eligibleEntries: number;
  estimatedEntries: number;
  meanWaitMinutes: number | null;
  highestWaitMinutes: number | null;
  shareOverAlert: number | null;
  modeledWithinServiceTarget: number | null;
  matchedPayments: number;
  registerMaeMinutes: number | null;
  registerBiasMinutes: number | null;
  extraStaffMinutes: number;
  staffingSource: "actual" | "manual" | "auto" | "usual";
  partialDay: boolean;
};

type DailyKpiReport = {
  mode: "live" | "simulation";
  waitAlertMinutes: number;
  serviceTargetMinutes: number;
  serviceTargetShare: number;
  days: KpiDay[];
};

const staffingLabels: Record<KpiDay["staffingSource"], string> = {
  actual: "Actual staffing",
  manual: "Saved staff plan",
  auto: "Automatic staff plan",
  usual: "Usual staffing",
};

const number = new Intl.NumberFormat("en", { maximumFractionDigits: 2 });
const percent = new Intl.NumberFormat("en", { style: "percent", maximumFractionDigits: 1 });

function minutes(value: number | null) {
  return value === null ? "Unavailable" : `${number.format(value)} min`;
}

function DayMetrics({ day, target }: { day: KpiDay; target: number }) {
  const metrics = [
    { label: "Mean estimated wait", value: minutes(day.meanWaitMinutes) },
    { label: "Highest estimated wait", value: minutes(day.highestWaitMinutes) },
    { label: "Share over alert", value: day.shareOverAlert === null ? "Unavailable" : percent.format(day.shareOverAlert) },
    { label: `Modeled waits within ${target} min`, value: day.modeledWithinServiceTarget == null ? "Unavailable" : percent.format(day.modeledWithinServiceTarget) },
    { label: "Register error (MAE)", value: minutes(day.registerMaeMinutes) },
    { label: "Register bias", value: minutes(day.registerBiasMinutes) },
    { label: "Extra staff-minutes", value: number.format(day.extraStaffMinutes) },
  ];

  return (
    <article className={kpiStyles.day} aria-labelledby={`kpi-${day.date}`}>
      <h3 id={`kpi-${day.date}`}><time dateTime={day.date}>{day.date}</time>{day.partialDay && " (partial day)"}</h3>
      <p>{staffingLabels[day.staffingSource]}</p>
      <dl className={kpiStyles.metrics}>
        {metrics.map(({ label, value }) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
      </dl>
      <p className={kpiStyles.coverage}>
        {number.format(day.estimatedEntries)} estimated, {number.format(day.eligibleEntries)} eligible,
        {" "}{number.format(day.recordedEntries)} recorded entries. {number.format(day.matchedPayments)} matched payments.
      </p>
    </article>
  );
}

export function DailyKpis({ demo }: { demo: boolean }) {
  const [report, setReport] = useState<DailyKpiReport | null>(null);
  const [unavailable, setUnavailable] = useState(false);

  useEffect(() => {
    if (demo) return;
    const controller = new AbortController();
    let timer: number;
    async function load() {
      try {
        const response = await apiFetch("/api/admin/kpis", { signal: controller.signal });
        if (!response.ok) throw new Error("KPI request failed");
        const next: DailyKpiReport = await response.json();
        if (!controller.signal.aborted) {
          setReport(next);
          setUnavailable(false);
        }
      } catch {
        if (!controller.signal.aborted) setUnavailable(true);
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(load, POLL_INTERVAL_MS * 6);
      }
    }
    void load();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [demo]);

  const visible = !demo && !unavailable ? report : null;

  return (
    <section className={styles.analyticsSurface} aria-labelledby="daily-kpi-heading">
      <div className={styles.surfaceHeading}>
        <h2 id="daily-kpi-heading">Daily operational metrics</h2>
        {visible && <span>{visible.mode === "simulation" ? "Simulation records" : "Live records"}</span>}
      </div>
      <div className={`${styles.analyticsInset} ${kpiStyles.content}`}>
        {unavailable && !demo && <p role="alert">Daily metrics are unavailable.</p>}
        {demo && <p>Turn off demo mode in Settings to view daily metrics for the active data source.</p>}
        {!demo && !unavailable && !visible && <p role="status">Loading daily metrics.</p>}
        {visible && (
          <>
            <p>Wait alert: {number.format(visible.waitAlertMinutes)} min. Register errors use the with-pace check. Service-level target: {percent.format(visible.serviceTargetShare)} within {visible.serviceTargetMinutes} minutes.</p>
            {visible.days.length > 0 ? (
              <div className={kpiStyles.days}>{visible.days.map((day) => <DayMetrics key={day.date} day={day} target={visible.serviceTargetMinutes} />)}</div>
            ) : <p>No recorded arrivals in this period.</p>}
          </>
        )}
        {!demo && <ArrivalCoverage key={visible?.mode} />}
      </div>
    </section>
  );
}
