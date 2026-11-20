"use client";

import { apiFetch, apiUrl, POLL_INTERVAL_MS } from "@queuebrew/shared/api";
import { AppHeader, type HeaderBadge } from "@queuebrew/shared/AppHeader";
import { AccountMenu, AuthGate } from "@queuebrew/shared/auth";
import { type CafeteriaProfile, hourLabel, profileHours, useAppConfig } from "@queuebrew/shared/cafeteria";
import {
  Activity,
  Bell,
  CalendarDays,
  Check,
  ChevronDown,
  Home,
  Info,
  Radio,
  Settings,
  SquarePen,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { demoDashboard, demoPlan } from "./demo";
import styles from "./page.module.css";
import { SettingsView } from "./settings";
import { SimulationPanel, useSimulationStatus } from "./SimulationPanel";
import type { Dashboard, HeatCell, Plan } from "./types";

type View = "dashboard" | "patterns" | "model" | "settings";
type RangeDays = 7 | 30;

const PERIOD_COLORS = ["#3378f6", "#7f9cd8", "#a8b3ca", "#9e86e8", "#4fb3a9", "#e0a458", "#c97b9a", "#6b7a99"];
const DEMO_STORAGE_KEY = "queuebrew-demo-mode";

const EMPTY_DASHBOARD: Dashboard = {
  occupancy: 0,
  arrivals: 0,
  departures: 0,
  todayArrivals: 0,
  recordedAt: null,
  dataSource: "",
  hasData: false,
  waitingTickets: 0,
  prediction: null,
  trend: [],
  heatmap: [],
  notificationsEnabled: false,
  alertThreshold: 0,
};

function readDemoPreference(): boolean {
  try {
    return window.localStorage.getItem(DEMO_STORAGE_KEY) === "enabled";
  } catch {
    return false;
  }
}

function StatCard({ label, value, note }: { label: string; value: number | string | null; note: string }) {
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
        {value === null ? <span className={styles.statEmpty}>No data</span> : <strong>{value}</strong>}
      </div>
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

function ActivityChart({ data, days, threshold }: { data: Dashboard; days: RangeDays; threshold: number }) {
  const [activeIndex, setActiveIndex] = useState<number | null>(null);
  const points = useMemo(() => {
    const daily = new Map<string, number>();
    for (const cell of data.heatmap) daily.set(cell.day, Math.max(daily.get(cell.day) ?? 0, cell.occupancy));
    return [...daily.entries()].sort(([a], [b]) => a.localeCompare(b)).slice(-days).map(([day, value]) => ({
      key: day,
      label: new Date(`${day}T12:00:00`).toLocaleDateString("en", { month: "short", day: "numeric" }),
      value,
    }));
  }, [data.heatmap, days]);
  const maximum = Math.max(threshold, 1, ...points.map((point) => point.value));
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
      <svg viewBox="0 0 860 290" role="img" aria-label={`Peak queue length over the last ${days} days`}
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
          <strong>{active.label}</strong><span>Peak queue <b>{active.value}</b></span>
        </div>
      )}
    </div>
  );
}

function Breakdown({ data, days, profile }: { data: Dashboard; days: RangeDays; profile: CafeteriaProfile }) {
  const selectedDays = [...new Set(data.heatmap.map((cell) => cell.day))].sort().slice(-days);
  const cells = data.heatmap.filter((cell) => selectedDays.includes(cell.day));
  const total = cells.reduce((sum, cell) => sum + cell.occupancy, 0);
  return (
    <section className={styles.analyticsSurface} aria-label={`Service period occupancy over the last ${days} days`}>
      <div className={styles.surfaceHeading}><h2>By service period</h2><span>Average queue and share</span></div>
      <div className={styles.analyticsInset + " " + styles.breakdown}>
        {profile.periods.map((period, index) => {
          const matching = cells.filter((cell) => cell.hour >= period.startHour && cell.hour < period.endHour);
          const sum = matching.reduce((value, cell) => value + cell.occupancy, 0);
          return (
            <div className={styles.breakdownRow} key={`${period.label}-${period.startHour}`}>
              <span className={styles.breakdownDot} style={{ background: PERIOD_COLORS[index % PERIOD_COLORS.length] }} />
              <span className={styles.breakdownName}>{period.label} <small>{hourLabel(period.startHour)}-{hourLabel(period.endHour)}</small></span>
              <strong>{matching.length ? Math.round(sum / matching.length) : "None"}</strong>
              <span className={styles.breakdownPercent}>{total ? Math.round(sum / total * 100) : 0}%</span>
            </div>
          );
        })}
      </div>
    </section>
  );
}

function Heatmap({ cells, profile }: { cells: HeatCell[]; profile: CafeteriaProfile }) {
  const hours = profileHours(profile);
  const threshold = profile.occupancyAlertThreshold;
  const days = [...new Set(cells.map((cell) => cell.day))].sort().slice(-7);
  const lookup = new Map(cells.map((cell) => [`${cell.day}-${cell.hour}`, cell.occupancy]));
  return (
    <div className={styles.heatScroll}>
      <div className={styles.heatmap} style={{ gridTemplateColumns: `95px repeat(${hours.length}, minmax(52px, 1fr))` }}>
        <div className={styles.heatCorner}>Day / hour</div>
        {hours.map((hour) => <div className={styles.heatHour} key={hour}>{hourLabel(hour)}</div>)}
        {days.map((day) => (
          <div className={styles.heatRow} key={day}>
            <div className={styles.heatDay}>{new Date(`${day}T12:00:00`).toLocaleDateString("en", { weekday: "short", day: "numeric" })}</div>
            {hours.map((hour) => {
              const value = lookup.get(`${day}-${hour}`);
              const level = value === undefined ? 0 : value >= threshold ? 4 : value >= threshold * 0.75 ? 3 : value >= threshold * 0.5 ? 2 : 1;
              return <div className={styles.heatCell} data-level={level} key={hour}
                title={value === undefined ? "No reading" : `${day} ${hourLabel(hour)}: ${value} people`}
                aria-label={value === undefined ? `${day} ${hourLabel(hour)} no reading` : `${day} ${hourLabel(hour)} ${value} people`} />;
            })}
          </div>
        ))}
      </div>
      {!days.length && <p className={styles.planWaiting}>No readings in the last 7 days.</p>}
    </div>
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
  const [livePlan, setLivePlan] = useState<Plan | null>(null);
  const [demoEnabled, setDemoEnabled] = useState(false);
  const demo = useMemo(() => profile ? { data: demoDashboard(profile), plan: demoPlan(profile) } : null, [profile]);
  const data = demoEnabled && demo ? demo.data : liveData ?? EMPTY_DASHBOARD;
  const plan = demoEnabled && demo ? demo.plan : livePlan;
  const [connection, setConnection] = useState<"loading" | "live" | "offline">("loading");
  const [view, setView] = useState<View>("dashboard");
  const [days, setDays] = useState<RangeDays>(30);

  useEffect(() => {
    setDemoEnabled(readDemoPreference());
  }, []);

  useEffect(() => {
    let active = true;
    async function refreshPlan() {
      try {
        const response = await apiFetch("/api/plan");
        if (response.ok && active) setLivePlan(await response.json());
      } catch { /* The plan panel keeps its last valid result. */ }
    }
    void refreshPlan();
    const timer = window.setInterval(() => void refreshPlan(), POLL_INTERVAL_MS * 6);
    return () => { active = false; window.clearInterval(timer); };
  }, []);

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
  }, []);

  function changeDemo(next: boolean) {
    setDemoEnabled(next);
    try {
      window.localStorage.setItem(DEMO_STORAGE_KEY, next ? "enabled" : "disabled");
    } catch { /* The choice still applies to this page view. */ }
  }

  const prediction = data.prediction;
  const hasValidationError = prediction?.validationMae !== null && prediction?.validationMae !== undefined;
  const simulation = config?.mode === "simulation";
  const { status: simulationStatus } = useSimulationStatus(simulation && !demoEnabled, POLL_INTERVAL_MS);
  const badge: HeaderBadge = demoEnabled
    ? { label: "Demo mode", tone: "demo" }
    : connection === "offline"
      ? { label: "Offline", tone: "offline" }
      : simulation
        ? { label: simulationStatus?.paused ? "Simulation paused" : `Simulation ${simulationStatus ? `${simulationStatus.speed}x` : ""}`.trim(), tone: "simulation" }
        : { label: "Live", tone: "live" };
  const title = view === "dashboard" ? "Dashboard" : view === "patterns" ? "Queue patterns" : view === "model" ? "Model health" : "Settings";
  const subtitle = view === "dashboard"
    ? "A little clarity on the queue and what needs your attention."
    : view === "patterns"
      ? "Find the service hours that need more capacity."
      : view === "model" ? "Track forecast quality and staff alerts." : "Configure the cafeteria, data sources, and access.";
  const threshold = profile?.occupancyAlertThreshold ?? 0;

  return (
    <div className={styles.page}>
      <AppHeader surface="Admin" badge={badge}>
        <AccountMenu />
      </AppHeader>

      <main className={styles.workspaceContent} id="dashboard">
        <div className={styles.pageHeading}>
          <div><h1>{title}</h1><p>{subtitle}</p></div>
          {view === "dashboard" && <DateRangeMenu days={days} onChange={setDays} />}
        </div>
        {connection === "offline" && !demoEnabled && (
          <div className={styles.previewNotice} role="status">
            API connection unavailable. Live data may be stale.
          </div>
        )}

        {view === "dashboard" && simulation && !demoEnabled && <SimulationPanel compact />}

        {view === "dashboard" && profile && (
          <>
            <div className={styles.statsGrid}>
              <StatCard label="Current queue" value={data.hasData ? data.occupancy : null} note="People currently counted in the queue" />
              <StatCard label="Estimated wait" value={prediction ? Math.round(prediction.waitMinutes) : null} note="Predicted waiting time in minutes" />
              <StatCard label="Arrivals today" value={data.hasData ? data.todayArrivals : null} note="People counted entering today" />
              <StatCard label="Staff needed" value={prediction?.recommendedStaff ?? null} note="Suggested staff for the current service hour" />
            </div>
            <div className={styles.dashboardGrid}>
              <section className={styles.analyticsSurface + " " + styles.activityPanel} aria-label="Queue activity">
                <div className={styles.analyticsInset + " " + styles.chartInset}>
                  <ActivityChart data={data} days={days} threshold={threshold} />
                </div>
              </section>
              <Breakdown data={data} days={days} profile={profile} />
            </div>
            {!data.hasData && <p className={styles.emptyHint}>{simulation ? "Waiting for the virtual circuit. It runs with bun run dev." : "Waiting for live sensor readings. Use Settings to enable demo mode for a presentation."}</p>}
          </>
        )}

        {view === "patterns" && profile && (
          <section className={styles.analyticsSurface + " " + styles.patternsPanel}>
            <div className={styles.surfaceHeading}><h2>Historical occupancy</h2><span>Past 7 days</span></div>
            <div className={styles.analyticsInset + " " + styles.heatInset}>
              <p>Hourly queue length highlights recurring rush periods. The darkest cells reach the alert threshold of {threshold} people.</p>
              <Heatmap cells={data.heatmap} profile={profile} />
            </div>
          </section>
        )}

        {view === "model" && (
          <>
            <div className={styles.statsGrid}>
              <StatCard label="Estimated wait" value={prediction ? Math.round(prediction.waitMinutes) : null} note="Minutes for the current queue" />
              <StatCard label="Staff needed" value={prediction?.recommendedStaff ?? null} note="Current service hour" />
              <StatCard label="Validation error" value={hasValidationError ? prediction.validationMae!.toFixed(1) : null} note="Mean absolute error in minutes on held-out observations" />
              <StatCard label="Training readings" value={prediction?.trainingSamples ?? null} note="Historical waits used to train the model" />
            </div>
            <div className={styles.dashboardGrid}>
              <section className={styles.analyticsSurface}>
                <div className={styles.surfaceHeading}><h2>Prediction quality</h2><span>Held-out data</span></div>
                <div className={styles.analyticsInset + " " + styles.infoInset}>
                  <strong>{hasValidationError ? `${prediction.validationMae!.toFixed(1)} minutes mean absolute error` : "Waiting for measured waits"}</strong>
                  <p>FastAPI retrains on measured service waits on a fixed interval. Validation error appears after enough observations are available.</p>
                </div>
              </section>
              <section className={styles.analyticsSurface}>
                <div className={styles.surfaceHeading}><h2>Staff notifications</h2><span>Pushover</span></div>
                <div className={styles.analyticsInset + " " + styles.infoInset}>
                  <strong>{data.notificationsEnabled ? "Alerts enabled" : "Ready to configure"}</strong>
                  <p>{data.notificationsEnabled
                    ? `High demand alerts are sent when occupancy reaches ${threshold} people.`
                    : "Add Pushover keys to the local environment to enable high demand alerts."}</p>
                </div>
              </section>
            </div>
            <section className={styles.analyticsSurface + " " + styles.planPanel}>
              <div className={styles.surfaceHeading}>
                <h2>Hourly staffing plan</h2>
                <span>M/M/c queue model and discrete-event simulation</span>
              </div>
              <div className={styles.analyticsInset + " " + styles.planInset}>
                {plan?.status === "ready" ? (
                  <>
                    <div className={styles.shiftSummary}>
                      <strong>Suggested shift blocks</strong>
                      {plan.shifts.map((shift) => (
                        <span key={shift.startHour}>
                          {hourLabel(shift.startHour)} to {hourLabel(shift.endHour)}: {shift.staff} staff
                        </span>
                      ))}
                    </div>
                    <div className={styles.planScroll}>
                      <table className={styles.planTable}>
                        <thead><tr><th>Hour</th><th>Arrivals / hour</th><th>Suggested staff</th><th>M/M/c wait</th><th>Simulated wait</th></tr></thead>
                        <tbody>{plan.hours.map((row) => (
                          <tr key={row.hour}>
                            <td>{hourLabel(row.hour)}</td>
                            <td>{row.arrivalRate.toFixed(1)}</td>
                            <td>{row.recommendedStaff ?? `Needs more than ${plan.maxServers ?? profile?.maxServers ?? ""}`}</td>
                            <td>{row.analyticalWaitMinutes === null ? "Not stable" : `${row.analyticalWaitMinutes.toFixed(1)} min`}</td>
                            <td>{row.simulatedWaitMinutes === null ? "Not stable" : `${row.simulatedWaitMinutes.toFixed(1)} min`}</td>
                          </tr>
                        ))}</tbody>
                      </table>
                    </div>
                    {!demoEnabled && <a className={styles.arenaLink} href={apiUrl("/api/arena.csv")}>Download Arena input CSV</a>}
                    <p className={styles.arenaNote}>
                      {plan.serviceSource === "profile"
                        ? `Service time: ${plan.serviceSecondsMean?.toFixed(1)} s from the cafeteria profile until measured service times exist. `
                        : plan.serviceSecondsMean !== null ? `Service time: ${plan.serviceSecondsMean.toFixed(1)} s measured. ` : ""}
                      Arena comparison requires the external Arena model and physical measurements.
                    </p>
                  </>
                ) : (
                  <p className={styles.planWaiting}>
                    {plan?.status === "needs-service-data"
                      ? "Service-time measurements are needed before staffing can be calculated."
                      : "Arrival and service measurements are needed before staffing can be calculated."}
                  </p>
                )}
              </div>
            </section>
          </>
        )}

        {view === "settings" && config && (
          <SettingsView config={config} onConfigChange={setConfig} demoEnabled={demoEnabled} onDemoChange={changeDemo} />
        )}
      </main>

      <div className={styles.quickActions} aria-label="Quick navigation">
        <a href="/ticket" aria-label="Get a queue ticket"><SquarePen size={19} /></a>
        <span aria-hidden="true" />
        <a href="/staff" aria-label="Open staff console"><Radio size={19} /></a>
        <span aria-hidden="true" />
        <button type="button" onClick={() => setView("model")} aria-label="View staff alerts"><Bell size={19} />{!data.notificationsEnabled && <i />}</button>
      </div>
      <nav className={styles.bottomNav} aria-label="Dashboard sections">
        {([
          { id: "dashboard", label: "Dashboard", icon: Home },
          { id: "patterns", label: "Patterns", icon: CalendarDays },
          { id: "model", label: "Model", icon: Activity },
          { id: "settings", label: "Settings", icon: Settings },
        ] as const).map((item) => {
          const Icon = item.icon;
          return (
            <button key={item.id} type="button" data-active={view === item.id}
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
