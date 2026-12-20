"use client";

import { AnalyticalWhatIf } from "./AnalyticalWhatIf";
import { apiFetch, POLL_INTERVAL_MS } from "@queuebrew/shared/api";
import { AppHeader, type HeaderBadge } from "@queuebrew/shared/AppHeader";
import { AccountMenu, AuthGate } from "@queuebrew/shared/auth";
import { ActionList, counterSplit, dayName, PlanTable, StaffingLine } from "@queuebrew/shared/today";
import { type CafeteriaProfile, formatWait, hourLabel, profileHours, useAppConfig } from "@queuebrew/shared/cafeteria";
import {
  Activity,
  Bell,
  CalendarDays,
  ChartNoAxesColumn,
  Check,
  ChevronDown,
  ClipboardList,
  Home,
  Info,
  Radio,
  Settings,
} from "lucide-react";
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { DailyKpis } from "./DailyKpis";
import { OccupancyHistory } from "./OccupancyHistory";
import { demoDashboard, demoModelCheck } from "./demo";
import styles from "./page.module.css";
import { SettingsView } from "./settings";
import { ShiftPlanEditor } from "./ShiftPlanEditor";
import { ArenaEvaluation } from './ArenaEvaluation';
import { SimulationPanel, useSimulationStatus } from "./SimulationPanel";
import { StaffNowEditor } from "./StaffNowEditor";
import { StopwatchValidation } from "./StopwatchValidation";
import { TimedTaskRecorder } from "./TimedTaskRecorder";
import type { Dashboard, Estimate, HeatCell, ModelCheck } from "./types";

type View = "dashboard" | "patterns" | "model" | "shifts" | "kpis" | "settings";
const STAFFING_LABEL: Record<Estimate["staffSource"], string> = {
  actual: "recorded actual staffing where available",
  manual: "the plan saved by hand",
  auto: "the automatic plan",
  usual: "the cafeteria's usual staffing",
};
type RangeDays = 7 | 30;

const PERIOD_COLORS = ["#3378f6", "#7f9cd8", "#a8b3ca", "#9e86e8", "#4fb3a9", "#e0a458", "#c97b9a", "#6b7a99"];
const DEMO_STORAGE_KEY = "queuebrew-demo-mode";

const EMPTY_ESTIMATE: Estimate = {
  status: "unavailable",
  message: null,
  entriesToday: 0,
  entriesLast15: 0,
  entriesLast30: 0,
  paidToday: 0,
  waitMinutes: null,
  throughMinutes: null,
  fluidWaitMinutes: null,
  waitAlertMinutes: 0,
  longWait: false,
  method: "model",
  paceFactor: null,
  payRatio: null,
  paceNote: null,
  staff: { serving: 2, payment: 1 },
  staffSource: "usual",
  plan: {
    date: "", isToday: true, source: "usual", needed: null, measured: false, customersFrom: 0, expectedCustomers: null, expectedToday: null,
    expectedSoFar: 0, entriesSoFar: 0,
    now: { serving: 2, payment: 1 }, next: null, slots: [],
  },
  actions: [],
  outOfRange: [],
};
const EMPTY_DASHBOARD: Dashboard = {
  hasData: false,
  lastEntryAt: null,
  dataSource: "",
  estimate: EMPTY_ESTIMATE,
  exitsToday: 0,
  heatmap: [],
};

const VIEWS: Record<View, { title: string; subtitle: string }> = {
  dashboard: { title: "Dashboard", subtitle: "A little clarity on the line and what needs your attention." },
  patterns: { title: "Entry patterns", subtitle: "Find the service hours that bring the most people through the door." },
  model: { title: "Model health", subtitle: "How the wait estimate is made and how it compares with the register." },
  shifts: { title: "Shift plan", subtitle: "Tell the estimate who is serving at each station today." },
  kpis: { title: "Daily KPIs", subtitle: "Wait estimates, register accuracy and staffing by cafeteria day." },
  settings: { title: "Settings", subtitle: "Configure the cafeteria, data sources, and access." },
};

function readDemoPreference(): boolean {
  try {
    return window.localStorage.getItem(DEMO_STORAGE_KEY) === "enabled";
  } catch {
    return false;
  }
}

function minutes(value: number | null | undefined, digits = 0): string | null {
  return value === null || value === undefined ? null : `${value.toFixed(digits)} min`;
}

function StatCard({ label, value, note, empty = "No data", children }: { label: string; value: number | string | null; note: string; empty?: string; children?: ReactNode }) {
  return (
    <section className={styles.statCard}>
      <div className={styles.statLabel}>
        <span>{label}</span>
        <Info size={15} className={styles.statInfo} aria-hidden="true">
          <title>{note}</title>
        </Info>
        <span className={styles.srOnly}>{note}</span>
      </div>
      <div className={styles.statValue}>
        {value === null ? <span className={styles.statEmpty}>{empty}</span> : <strong>{value}</strong>}
      </div>
      {children}
    </section>
  );
}

function DateRangeMenu({ days, onChange }: { days: RangeDays; onChange: (days: RangeDays) => void }) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("pointerdown", close);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", close);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);
  return (
    <div className={styles.rangeRoot} ref={root}>
      <button className={styles.rangeTrigger} type="button" aria-label="Dashboard date range" aria-haspopup="menu"
        aria-expanded={open} onClick={() => setOpen((current) => !current)}>
        Last {days} days <ChevronDown size={16} aria-hidden="true" />
      </button>
      {open && (
        <div className={styles.rangeMenu} role="menu" aria-label="Dashboard date range">
          {([7, 30] as const).map((option) => (
            <button key={option} type="button" role="menuitemradio" aria-checked={days === option}
              onClick={() => { onChange(option); setOpen(false); }}>
              Last {option} days {days === option && <Check size={15} aria-hidden="true" />}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function dailyEntries(cells: HeatCell[], days: RangeDays): { day: string; entries: number }[] {
  const daily = new Map<string, number>();
  for (const cell of cells) daily.set(cell.day, (daily.get(cell.day) ?? 0) + cell.entries);
  return [...daily.entries()].sort(([a], [b]) => a.localeCompare(b)).slice(-days).map(([day, entries]) => ({ day, entries }));
}

function ActivityChart({ data, days }: { data: Dashboard; days: RangeDays }) {
  const [activeIndex, setActiveIndex] = useState<number | null>(null);
  const points = useMemo(() => dailyEntries(data.heatmap, days).map(({ day, entries }) => ({
    key: day,
    label: new Date(`${day}T12:00:00`).toLocaleDateString("en", { month: "short", day: "numeric" }),
    value: entries,
  })), [data.heatmap, days]);
  const maximum = Math.max(1, ...points.map((point) => point.value));
  const chartPoints = points.map((point, index) => ({
    ...point,
    x: 42 + index * 776 / Math.max(1, points.length - 1),
    y: 232 - point.value / maximum * 172,
  }));
  const path = chartPoints.reduce((result, point, index) => {
    if (index === 0) return `M ${point.x} ${point.y}`;
    const previous = chartPoints[index - 1];
    const middle = (previous.x + point.x) / 2;
    return `${result} C ${middle} ${previous.y}, ${middle} ${point.y}, ${point.x} ${point.y}`;
  }, "");
  const labelIndexes = [...new Set([0, Math.floor((points.length - 1) / 3), Math.floor((points.length - 1) * 2 / 3), points.length - 1])];
  const active = activeIndex === null ? null : chartPoints[activeIndex];

  return (
    <div className={styles.chartContainer}>
      <svg viewBox="0 0 860 290" role="img" aria-label={`Door entries per day over the last ${days} days`}
        onPointerLeave={() => setActiveIndex(null)}
        onPointerMove={(event) => {
          if (!points.length) return;
          const bounds = event.currentTarget.getBoundingClientRect();
          const x = (event.clientX - bounds.left) / bounds.width * 860;
          const index = Math.round((x - 42) / 776 * Math.max(1, points.length - 1));
          setActiveIndex(Math.max(0, Math.min(points.length - 1, index)));
        }}>
        <defs>
          <pattern id="queue-grid" width="12" height="12" patternUnits="userSpaceOnUse">
            <circle cx="1" cy="1" r="1" className={styles.chartGridDot} />
          </pattern>
        </defs>
        <rect x="22" y="24" width="816" height="220" fill="url(#queue-grid)" />
        <path d={path} className={styles.chartLine} />
        {labelIndexes.map((index) => {
          const point = chartPoints[index];
          if (!point) return null;
          return <text key={point.key} x={point.x} y="270"
            textAnchor={index === 0 ? "start" : index === points.length - 1 ? "end" : "middle"}
            className={styles.chartLabel}>{point.label}</text>;
        })}
        {active && (
          <g className={styles.chartFocus}>
            <line x1={active.x} x2={active.x} y1="34" y2="244" />
            <circle cx={active.x} cy={active.y} r="5" />
          </g>
        )}
      </svg>
      {active && (
        <div className={styles.chartTooltip} style={{ left: `${active.x / 860 * 100}%` }} role="status">
          <strong>{active.label}</strong><span>Entries <b>{active.value}</b></span>
        </div>
      )}
    </div>
  );
}

function Breakdown({ data, days, profile }: { data: Dashboard; days: RangeDays; profile: CafeteriaProfile }) {
  const selectedDays = new Set(dailyEntries(data.heatmap, days).map((item) => item.day));
  const cells = data.heatmap.filter((cell) => selectedDays.has(cell.day));
  const total = cells.reduce((sum, cell) => sum + cell.entries, 0);
  return (
    <section className={styles.analyticsSurface} aria-label={`Door entries by service period over the last ${days} days`}>
      <div className={styles.surfaceHeading}><h2>By service period</h2><span>Entries per day and share</span></div>
      <div className={styles.analyticsInset + " " + styles.breakdown}>
        {profile.periods.map((period, index) => {
          const sum = cells.filter((cell) => cell.hour >= period.startHour && cell.hour < period.endHour)
            .reduce((value, cell) => value + cell.entries, 0);
          return (
            <div className={styles.breakdownRow} key={`${period.label}-${period.startHour}`}>
              <span className={styles.breakdownDot} style={{ background: PERIOD_COLORS[index % PERIOD_COLORS.length] }} />
              <span className={styles.breakdownName}>{period.label} <small>{hourLabel(period.startHour)}-{hourLabel(period.endHour)}</small></span>
              <strong>{selectedDays.size ? Math.round(sum / selectedDays.size) : "None"}</strong>
              <span className={styles.breakdownPercent}>{total ? Math.round(sum / total * 100) : 0}%</span>
            </div>
          );
        })}
      </div>
    </section>
  );
}

function Heatmap({ cells, profile, occupancy = false }: {
  cells: { day: string; hour: number; value: number | null }[];
  profile: CafeteriaProfile;
  occupancy?: boolean;
}) {
  const hours = profileHours(profile);
  const days = [...new Set(cells.map((cell) => cell.day))].sort().slice(-7);
  const shown = cells.filter((cell) => days.includes(cell.day));
  const busiest = Math.max(1, ...shown.map((cell) => cell.value ?? 0));
  const lookup = new Map(shown.map((cell) => [`${cell.day}-${cell.hour}`, cell.value]));
  const title = occupancy ? "Peak people inside by service hour" : "Entries by hour";
  return (
    <div className={styles.heatScroll} tabIndex={0} role="region" aria-label={title}>
      <div className={styles.heatmap} data-occupancy={occupancy} role="table" aria-label={title}
        style={{ gridTemplateColumns: `95px repeat(${hours.length}, minmax(52px, 1fr))` }}>
        <div className={styles.heatRow} role="row">
          <div className={styles.heatCorner} role="columnheader">Day / hour</div>
          {hours.map((hour) => <div className={styles.heatHour} role="columnheader" key={hour}>{hourLabel(hour)}</div>)}
        </div>
        {days.map((day) => (
          <div className={styles.heatRow} role="row" key={day}>
            <div className={styles.heatDay} role="rowheader">{new Date(`${day}T12:00:00`).toLocaleDateString("en", { weekday: "short", day: "numeric" })}</div>
            {hours.map((hour) => {
              const value = lookup.get(`${day}-${hour}`) ?? null;
              const level = value === null ? 0 : Math.min(4, Math.max(1, Math.ceil(value / busiest * 4)));
              const text = value === null ? (occupancy ? "unavailable" : "no entries")
                : occupancy ? `${value} people inside at peak` : `${value} entries`;
              const label = `${day} ${hourLabel(hour)} ${text}`;
              return (
                <div className={styles.heatCell} data-level={level} key={hour} title={label} role="cell" aria-label={label}>
                  {occupancy ? (value ?? "?") : null}
                </div>
              );
            })}
          </div>
        ))}
      </div>
      {!days.length && <p className={styles.planWaiting}>No entries in the last 7 days.</p>}
    </div>
  );
}

function EstimateNotes({ estimate }: { estimate: Estimate }) {
  if (estimate.status !== "ready") {
    return estimate.message ? <p className={styles.emptyHint}>{estimate.message}</p> : null;
  }
  if (!estimate.outOfRange.length) return null;
  return (
    <div className={styles.previewNotice} role="note">
      <strong>Outside the simulated range.</strong> The estimate is less certain: {estimate.outOfRange.join(" ")}
    </div>
  );
}

function ModelView({ data, check, stopwatchMode }: { data: Dashboard; check: ModelCheck | null; stopwatchMode?: "live" | "simulation" }) {
  const estimate = data.estimate;
  const overall = check?.overall;
  return (
    <>
      <div className={styles.statsGrid}>
        <StatCard label="Estimated wait" value={minutes(estimate.waitMinutes, 1)} empty="No estimate"
          note={estimate.method === "calibrated" ? "Model with today's line pace, for someone entering now, service excluded" : "Model at the measured pace, for someone entering now, service excluded"} />
        <StatCard label="Line pace today" value={estimate.paceFactor === null ? null : `${estimate.paceFactor.toFixed(2)}x`} empty="Not yet"
          note="Speed of the line fitted to today's Payment done presses; 1.00x is the pace measured on 27 Nov 2026" />
        <StatCard label="Register error" value={minutes(overall?.calibratedMaeMinutes, 1)} empty="Not yet" note="Mean absolute error of the calibrated estimate against waits measured at the register" />
        <StatCard label="Matched payments" value={overall ? overall.count : null} note={`Register payments matched to door entries in the last ${check?.historyDays ?? 30} days`} />
      </div>
      <ArenaEvaluation />
      <EstimateNotes estimate={estimate} />
      {estimate.paceNote && <p className={styles.emptyHint}>{estimate.paceNote}</p>}
      <section className={styles.analyticsSurface}>
        <div className={styles.surfaceHeading}><h2>Register check</h2><span>{check?.mode === "simulation" ? "Simulation payments" : "Payment done presses"}</span></div>
        <div className={styles.analyticsInset + " " + styles.alertInset}>
          <strong>
            {check?.modelError
              ? check.modelError
              : overall?.calibratedMaeMinutes !== null && overall?.calibratedMaeMinutes !== undefined
                ? `${overall.calibratedMaeMinutes.toFixed(1)} min error with pace, ${overall.maeMinutes?.toFixed(1)} min without`
                : "Waiting for register payments"}
          </strong>
          <p>Pay ratio from earlier days: {check?.payRatio === null || check?.payRatio === undefined ? "not known yet" : check.payRatio.toFixed(2)}.</p>
        </div>
      </section>
      <section className={styles.analyticsSurface + " " + styles.planPanel}>
        <div className={styles.surfaceHeading}><h2>Register check by half-hour</h2><span>Last {check?.historyDays ?? 30} days, {check?.days ?? 0} service days</span></div>
        <div className={styles.analyticsInset + " " + styles.planInset}>
          {check?.halfHours.length ? (
            <div className={styles.planScroll}>
              <table className={styles.planTable}>
                <thead><tr><th>Entered</th><th>Matched</th><th>Measured wait</th><th>With pace</th><th>Error with pace</th><th>Model only</th><th>Error, model only</th></tr></thead>
                <tbody>{check.halfHours.map((row) => (
                  <tr key={row.start}>
                    <td>{row.start}</td>
                    <td>{row.count}</td>
                    <td>{minutes(row.measuredMinutes, 1)}</td>
                    <td>{minutes(row.calibratedMinutes, 1)}</td>
                    <td>{minutes(row.calibratedMaeMinutes, 1)}</td>
                    <td>{minutes(row.estimateMinutes, 1)}</td>
                    <td>{minutes(row.maeMinutes, 1)}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          ) : (
            <p className={styles.planWaiting}>Payments matched to door entries between 11:30 and 15:00 appear here.</p>
          )}
        </div>
      </section>
      {stopwatchMode && <StopwatchValidation key={stopwatchMode} mode={stopwatchMode} />}
      <section className={styles.analyticsSurface + " " + styles.planPanel}>
        <div className={styles.surfaceHeading}><h2>Long wait alert</h2><span>Staff console and dashboard</span></div>
        <div className={styles.analyticsInset + " " + styles.alertInset}>
          <strong>{estimate.longWait ? "Alert showing now" : `Shows at ${estimate.waitAlertMinutes} minutes`}</strong>
          <p>
            While the estimate is at or above {estimate.waitAlertMinutes} minutes, the staff console and this dashboard show a long wait
            alert. Change the threshold in Settings, Cafeteria profile.
          </p>
        </div>
      </section>
    </>
  );
}

export default function AdminHomePage() {
  return (
    <AuthGate role="admin" surface="Admin">
      <AdminDashboard />
    </AuthGate>
  );
}

function AdminDashboard() {
  const [config, setConfig] = useAppConfig();
  const profile = config?.profile ?? null;
  const [liveData, setLiveData] = useState<Dashboard | null>(null);
  const [liveCheck, setLiveCheck] = useState<ModelCheck | null>(null);
  const [demoEnabled, setDemoEnabled] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const demo = useMemo(() => profile ? { data: demoDashboard(profile), check: demoModelCheck() } : null, [profile]);
  const data = demoEnabled && demo ? demo.data : liveData ?? EMPTY_DASHBOARD;
  const check = demoEnabled && demo ? demo.check : liveCheck;
  const [connection, setConnection] = useState<"loading" | "live" | "offline">("loading");
  const [view, setView] = useState<View>("dashboard");
  const [days, setDays] = useState<RangeDays>(30);

  useEffect(() => {
    setDemoEnabled(readDemoPreference());
  }, []);

  useEffect(() => {
    if (view !== "model") return;
    let active = true;
    async function refreshCheck() {
      try {
        const response = await apiFetch("/api/admin/model");
        if (response.ok && active) setLiveCheck(await response.json());
      } catch { /* The register check keeps its last valid result. */ }
    }
    void refreshCheck();
    const timer = window.setInterval(() => void refreshCheck(), POLL_INTERVAL_MS * 6);
    return () => { active = false; window.clearInterval(timer); };
  }, [view]);

  useEffect(() => {
    let active = true;
    async function refresh() {
      try {
        const response = await apiFetch("/api/dashboard");
        if (!response.ok) throw new Error("API unavailable");
        const next = await response.json() as Dashboard;
        if (active) { setLiveData(next); setConnection("live"); }
      } catch {
        if (active) setConnection("offline");
      }
    }
    void refresh();
    const timer = window.setInterval(() => void refresh(), POLL_INTERVAL_MS);
    return () => { active = false; window.clearInterval(timer); };
  }, [refreshKey]);

  function changeDemo(next: boolean) {
    setDemoEnabled(next);
    try {
      window.localStorage.setItem(DEMO_STORAGE_KEY, next ? "enabled" : "disabled");
    } catch { /* The choice still applies to this page view. */ }
  }

  const estimate = data.estimate;
  const simulation = config?.mode === "simulation";
  const { status: simulationStatus } = useSimulationStatus(simulation && !demoEnabled, POLL_INTERVAL_MS);
  const badge: HeaderBadge = demoEnabled
    ? { label: "Demo mode", tone: "demo" }
    : connection === "offline"
      ? { label: "Offline", tone: "offline" }
      : simulation
        ? { label: simulationStatus?.paused ? "Simulation paused" : `Simulation ${simulationStatus ? `${simulationStatus.speed}x` : ""}`.trim(), tone: "simulation" }
        : { label: "Live", tone: "live" };
  const stationOrder = profile?.stations.map((station) => station.name).join(", ") ?? "";

  return (
    <div className={styles.page}>
      <AppHeader surface="Admin" badge={badge}>
        <AccountMenu />
      </AppHeader>

      <main className={styles.workspaceContent} id="dashboard">
        <div className={styles.pageHeading}>
          <div><h1>{VIEWS[view].title}</h1><p>{VIEWS[view].subtitle}</p></div>
          {view === "dashboard" && <DateRangeMenu days={days} onChange={setDays} />}
        </div>
        <TimedTaskRecorder />
        {connection === "offline" && !demoEnabled && (
          <div className={styles.previewNotice} role="status">
            API connection unavailable. Live data may be stale.
          </div>
        )}

        {view === "dashboard" && simulation && !demoEnabled && <SimulationPanel compact />}

        {view === "dashboard" && config && profile && (
          <>
            <section className={styles.analyticsSurface + " " + styles.nowPanel} aria-labelledby="now-heading">
              <div className={styles.surfaceHeading}><h2 id="now-heading">Right now</h2><span>{data.now ? new Date(data.now).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: profile.timezone }) : ""}</span></div>
              <div className={styles.analyticsInset + " " + styles.nowInset}>
                <ActionList actions={estimate.actions} profile={profile}
                  empty={estimate.status === "closed" ? "Service is closed. Staff needed is measured from the door counter during service." : "Everything is on plan. Nothing to do right now."} />
                <StaffingLine plan={estimate.plan} profile={profile} />
              </div>
            </section>
            <div className={styles.statsGrid + " " + styles.statsGridFive}>
              <StatCard label="Estimated time to pay" value={estimate.throughMinutes === null ? null : formatWait(estimate.throughMinutes)}
                empty={estimate.status === "closed" ? "Closed" : "No estimate"}
                note={`From the door to the register for someone entering now${estimate.waitMinutes === null ? "" : `, of which ${formatWait(estimate.waitMinutes)} queueing`}; the rest is the walk to the line and service${estimate.method === "calibrated" ? " at today's line pace" : ""}`} />
              <StatCard label="Entries today" value={data.hasData ? `${estimate.entriesToday}${estimate.plan.expectedToday ? ` of ${estimate.plan.expectedToday}` : ""}` : null}
                note={`People counted entering through the door today${estimate.plan.expectedToday ? `, of ${estimate.plan.expectedToday} expected` : ""}`} />
              <StatCard label="Exits today" value={data.exitsToday}
                note="People counted leaving through the door today; exits are not used for the estimated wait" />
              <StatCard label="Staff needed" value={estimate.plan.needed ? `${estimate.plan.needed.serving} / ${estimate.plan.needed.payment}` : null}
                empty="Not yet"
                note={estimate.plan.needed
                  ? `For the next 30 minutes at ${stationOrder} (counter: ${counterSplit(estimate.plan.needed.serving, profile)}), from ${estimate.plan.needed.ratePerMinute} people a minute counted at the door in the last 15 minutes`
                  : "Measured during service, once the door counter has counted 10 people today"} />
              <StatCard label="Staff now" value={`${estimate.staff.serving} / ${estimate.staff.payment}`}
                note={`People now at ${stationOrder} (counter: ${counterSplit(estimate.staff.serving, profile)}), using ${STAFFING_LABEL[estimate.staffSource]}`}>
                <StaffNowEditor key={config.mode} staff={estimate.staff} profile={profile} mode={config.mode} now={data.now}
                  disabled={demoEnabled || connection !== "live" || !data.now}
                  onSaved={() => setRefreshKey((key) => key + 1)} />
              </StatCard>
            </div>
            <EstimateNotes estimate={estimate} />
            <section className={styles.analyticsSurface + " " + styles.todayPanel} aria-labelledby="today-heading">
              <div className={styles.surfaceHeading}>
                <h2 id="today-heading">{!estimate.plan.measured ? "Daily plan" : estimate.plan.isToday ? "Staff needed today" : `Staff needed on ${dayName(estimate.plan.date)}`}</h2>
                <span>{estimate.plan.measured
                  ? `About ${estimate.plan.expectedCustomers} customers from ${estimate.plan.customersFrom} measured day${estimate.plan.customersFrom === 1 ? "" : "s"}. Using ${STAFFING_LABEL[estimate.plan.source]}.`
                  : "Waiting for measurements"}</span>
              </div>
              <div className={styles.analyticsInset + " " + styles.planInset}>
                {estimate.plan.measured && estimate.plan.slots.length
                  ? <PlanTable plan={estimate.plan} profile={profile} />
                  : <p className={styles.planWaiting}>The daily plan is built from measured days only. It appears after the door counter has recorded a service day; until then the usual staff apply, and Staff needed above follows the live door counts.</p>}
                <button type="button" className={styles.linkButton} onClick={() => setView("shifts")}>Change the plan in Shifts</button>
              </div>
            </section>
            <div className={styles.dashboardGrid}>
              <section className={styles.analyticsSurface + " " + styles.activityPanel} aria-label="Door entries">
                <div className={styles.analyticsInset + " " + styles.chartInset}>
                  <ActivityChart data={data} days={days} />
                </div>
              </section>
              <Breakdown data={data} days={days} profile={profile} />
            </div>
            {!data.hasData && <p className={styles.emptyHint}>{simulation ? "Waiting for the virtual circuit. It runs with bun run dev." : "Waiting for live sensor readings. Use Settings to enable demo mode for a presentation."}</p>}
          </>
        )}

        {view === "patterns" && profile && config && (
          <>
            <section className={styles.analyticsSurface + " " + styles.patternsPanel}>
              <div className={styles.surfaceHeading}><h2>Entries by hour</h2><span>Past 7 days</span></div>
              <div className={styles.analyticsInset + " " + styles.heatInset}>
                <p>Door entries per hour highlight recurring rush periods. The darkest cells are the busiest hours of the week shown.</p>
                <Heatmap cells={data.heatmap.map(({ day, hour, entries }) => ({ day, hour, value: entries }))} profile={profile} />
              </div>
            </section>
            <OccupancyHistory key={config.mode} mode={config.mode} demo={demoEnabled}
              renderGrid={(cells) => <Heatmap occupancy profile={profile}
                cells={cells.map(({ day, hour, peakPeople }) => ({ day, hour, value: peakPeople }))} />} />
          </>
        )}

        {view === "model" && profile && <>
          <ModelView data={data} check={check} stopwatchMode={demoEnabled ? undefined : config?.mode} />
          <AnalyticalWhatIf profile={profile} now={data.now} />
        </>}

        {view === "shifts" && config && <ShiftPlanEditor key={config.mode} config={config} onConfigChange={setConfig} />}

        {view === "kpis" && <DailyKpis key={liveData?.dataSource ?? config?.mode} demo={demoEnabled} />}

        {view === "settings" && config && (
          <SettingsView config={config} onConfigChange={setConfig} demoEnabled={demoEnabled} onDemoChange={changeDemo} />
        )}
      </main>

      <div className={styles.quickActions} aria-label="Quick navigation">
        <a href="/staff" aria-label="Open staff console"><Radio size={19} /></a>
        <span aria-hidden="true" />
        <button type="button" onClick={() => setView("model")} aria-label={estimate.longWait ? "Long wait alert, view model" : "View long wait alert"}><Bell size={19} />{estimate.longWait && <i />}</button>
      </div>
      <nav className={styles.bottomNav} aria-label="Dashboard sections">
        {([
          { id: "dashboard", label: "Dashboard", icon: Home },
          { id: "patterns", label: "Patterns", icon: CalendarDays },
          { id: "model", label: "Model", icon: Activity },
          { id: "shifts", label: "Shifts", icon: ClipboardList },
          { id: "kpis", label: "KPIs", icon: ChartNoAxesColumn },
          { id: "settings", label: "Settings", icon: Settings },
        ] as const).map((item) => {
          const Icon = item.icon;
          return (
            <button key={item.id} type="button" data-view={item.id} data-active={view === item.id}
              onClick={() => { setView(item.id); window.scrollTo({ top: 0, behavior: "smooth" }); }}
              aria-label={item.label} aria-current={view === item.id ? "page" : undefined}>
              <Icon size={20} aria-hidden="true" /><span>{item.label}</span>
            </button>
          );
        })}
      </nav>
    </div>
  );
}
