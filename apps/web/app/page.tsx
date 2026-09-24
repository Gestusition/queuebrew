"use client";

import { Coffee } from "@phosphor-icons/react";
import {
  Activity,
  Bell,
  CalendarDays,
  Check,
  ChevronDown,
  ChevronsUpDown,
  Home,
  Radio,
  SquarePen,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import styles from "./page.module.css";

type TrendPoint = { label: string; occupancy: number };
type HeatCell = { day: string; hour: number; occupancy: number };
type Prediction = {
  waitMinutes: number;
  recommendedStaff: number;
  validationMae: number;
  trainingSamples: number;
  trainedAt: string;
};
type Dashboard = {
  occupancy: number;
  arrivals: number;
  departures: number;
  todayArrivals: number;
  recordedAt: string;
  dataSource: string;
  prediction: Prediction | null;
  trend: TrendPoint[];
  heatmap: HeatCell[];
  notificationsEnabled: boolean;
};
type View = "dashboard" | "patterns" | "model";
type RangeDays = 7 | 30;

const hours = Array.from({ length: 13 }, (_, index) => index + 8);
const periods = [
  { label: "Morning", start: 8, end: 11, color: "#3378f6" },
  { label: "Lunch", start: 11, end: 14, color: "#7f9cd8" },
  { label: "Afternoon", start: 14, end: 17, color: "#a8b3ca" },
  { label: "Evening", start: 17, end: 21, color: "#9e86e8" },
] as const;

function previewData(): Dashboard {
  const heatmap: HeatCell[] = [];
  for (let daysAgo = 29; daysAgo >= 0; daysAgo--) {
    const date = new Date();
    date.setDate(date.getDate() - daysAgo);
    const day = [date.getFullYear(), String(date.getMonth() + 1).padStart(2, "0"), String(date.getDate()).padStart(2, "0")].join("-");
    for (const hour of hours) {
      const occupancy = Math.max(4, Math.round(
        8 + 29 * Math.exp(-Math.pow((hour - 12.5) / 2.1, 2))
          + 9 * Math.exp(-Math.pow((hour - 18) / 2.4, 2))
          + 3 * Math.cos(daysAgo * 0.9),
      ));
      heatmap.push({ day, hour, occupancy });
    }
  }
  return {
    occupancy: 26,
    arrivals: 18,
    departures: 12,
    todayArrivals: 118,
    recordedAt: new Date().toISOString(),
    dataSource: "demo",
    prediction: { waitMinutes: 23.5, recommendedStaff: 4, validationMae: 1.5, trainingSamples: 380, trainedAt: new Date().toISOString() },
    trend: hours.slice(0, 9).map((hour) => ({ label: `${String(hour).padStart(2, "0")}:00`, occupancy: heatmap.find((cell) => cell.day === heatmap.at(-1)?.day && cell.hour === hour)?.occupancy ?? 0 })),
    heatmap,
    notificationsEnabled: false,
  };
}

function StatCard({ label, value, note }: { label: string; value: number | string; note: string }) {
  return (
    <section className={styles.statCard}>
      <div className={styles.statLabel}>
        <span>{label}</span>
        <span className={styles.statInfo} title={note} aria-hidden="true">i</span>
        <span className={styles.srOnly}>{note}</span>
      </div>
      <div className={styles.statValue}><strong>{value}</strong></div>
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

function ActivityChart({ data, days }: { data: Dashboard; days: RangeDays }) {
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
  const maximum = Math.max(40, ...points.map((point) => point.value));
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

function Breakdown({ data, days }: { data: Dashboard; days: RangeDays }) {
  const selectedDays = [...new Set(data.heatmap.map((cell) => cell.day))].sort().slice(-days);
  const cells = data.heatmap.filter((cell) => selectedDays.includes(cell.day));
  const total = cells.reduce((sum, cell) => sum + cell.occupancy, 0);
  return (
    <section className={styles.analyticsSurface}>
      <div className={styles.surfaceHeading}><h2>By service period</h2><span>Share of occupancy</span></div>
      <div className={styles.analyticsInset + " " + styles.breakdown}>
        {periods.map((period) => {
          const matching = cells.filter((cell) => cell.hour >= period.start && cell.hour < period.end);
          const sum = matching.reduce((value, cell) => value + cell.occupancy, 0);
          return (
            <div className={styles.breakdownRow} key={period.label}>
              <span className={styles.breakdownDot} style={{ background: period.color }} />
              <span className={styles.breakdownName}>{period.label}</span>
              <strong>{matching.length ? Math.round(sum / matching.length) : "—"}</strong>
              <span className={styles.breakdownPercent}>{total ? Math.round(sum / total * 100) : 0}%</span>
            </div>
          );
        })}
      </div>
    </section>
  );
}

function Heatmap({ cells }: { cells: HeatCell[] }) {
  const days = [...new Set(cells.map((cell) => cell.day))].sort().slice(-7);
  const lookup = new Map(cells.map((cell) => [`${cell.day}-${cell.hour}`, cell.occupancy]));
  return (
    <div className={styles.heatScroll}>
      <div className={styles.heatmap}>
        <div className={styles.heatCorner}>Day / hour</div>
        {hours.map((hour) => <div className={styles.heatHour} key={hour}>{hour}:00</div>)}
        {days.map((day) => (
          <div className={styles.heatRow} key={day}>
            <div className={styles.heatDay}>{new Date(`${day}T12:00:00`).toLocaleDateString("en", { weekday: "short", day: "numeric" })}</div>
            {hours.map((hour) => {
              const value = lookup.get(`${day}-${hour}`);
              const level = value === undefined ? 0 : value >= 34 ? 4 : value >= 26 ? 3 : value >= 18 ? 2 : 1;
              return <div className={styles.heatCell} data-level={level} key={hour}
                title={value === undefined ? "No reading" : `${day} ${hour}:00 · ${value} people`}
                aria-label={value === undefined ? `${day} ${hour}:00 no reading` : `${day} ${hour}:00 ${value} people`} />;
            })}
          </div>
        ))}
      </div>
    </div>
  );
}

export default function HomePage() {
  const [data, setData] = useState<Dashboard>(previewData);
  const [connection, setConnection] = useState<"loading" | "live" | "preview" | "offline">("loading");
  const [view, setView] = useState<View>("dashboard");
  const [days, setDays] = useState<RangeDays>(30);

  useEffect(() => {
    let active = true;
    async function refresh() {
      try {
        const response = await fetch("/api/dashboard", { cache: "no-store" });
        if (!response.ok) throw new Error("API unavailable");
        const next = await response.json() as Dashboard;
        if (active) { setData(next); setConnection("live"); }
      } catch {
        if (active) setConnection((current) => current === "live" ? "offline" : "preview");
      }
    }
    void refresh();
    const timer = window.setInterval(() => void refresh(), 5000);
    return () => { active = false; window.clearInterval(timer); };
  }, []);

  const prediction = data.prediction;
  const title = view === "dashboard" ? "Dashboard" : view === "patterns" ? "Queue patterns" : "Model health";
  const subtitle = view === "dashboard"
    ? "A little clarity on the queue and what needs your attention."
    : view === "patterns"
      ? "Find the service hours that need more capacity."
      : "Track forecast quality and staff alerts.";

  return (
    <div className={styles.page}>
      <header className={styles.topbar}>
        <div className={styles.topbarInner}>
          <div className={styles.identity}>
            <a href="#dashboard" className={styles.brand} onClick={() => setView("dashboard")} aria-label="QueueBrew dashboard">
              <span className={styles.brandMark}><Coffee size={20} weight="bold" /></span>
              <span>QueueBrew</span>
            </a>
            <span className={styles.identitySlash} aria-hidden="true">/</span>
            <span className={styles.workspaceAvatar}>C</span>
            <strong className={styles.workspaceName}>Cafeteria</strong>
            <ChevronsUpDown size={17} className={styles.workspaceChevron} aria-hidden="true" />
          </div>
          <div className={styles.profile} title={connection === "live" ? (data.dataSource === "demo" ? "Live demo data" : "Live sensor data") : "Preview data"}>
            Q<span className={styles.connectionDot} data-state={connection} />
          </div>
        </div>
      </header>

      <main className={styles.workspaceContent} id="dashboard">
        <div className={styles.pageHeading}>
          <div><h1>{title}</h1><p>{subtitle}</p></div>
          {view === "dashboard" && <DateRangeMenu days={days} onChange={setDays} />}
        </div>
        {(connection === "preview" || connection === "offline") && (
          <div className={styles.previewNotice} role="status">
            {connection === "offline" ? "Connection lost. Showing the last received data." : "Showing preview data while the API starts."}
          </div>
        )}

        {view === "dashboard" && (
          <>
            <div className={styles.statsGrid}>
              <StatCard label="Current queue" value={data.occupancy} note="People currently counted in the queue" />
              <StatCard label="Estimated wait" value={prediction ? Math.round(prediction.waitMinutes) : "—"} note="Predicted waiting time in minutes" />
              <StatCard label="Arrivals today" value={data.todayArrivals} note="People counted entering today" />
              <StatCard label="Staff needed" value={prediction?.recommendedStaff ?? "—"} note="Suggested staff for the next service hour" />
            </div>
            <div className={styles.dashboardGrid}>
              <section className={styles.analyticsSurface + " " + styles.activityPanel} aria-label="Queue activity">
                <div className={styles.analyticsInset + " " + styles.chartInset}>
                  <ActivityChart data={data} days={days} />
                </div>
              </section>
              <Breakdown data={data} days={days} />
            </div>
          </>
        )}

        {view === "patterns" && (
          <section className={styles.analyticsSurface + " " + styles.patternsPanel}>
            <div className={styles.surfaceHeading}><h2>Historical occupancy</h2><span>Past 7 days</span></div>
            <div className={styles.analyticsInset + " " + styles.heatInset}>
              <p>Hourly queue length highlights recurring rush periods.</p>
              <Heatmap cells={data.heatmap} />
            </div>
          </section>
        )}

        {view === "model" && (
          <>
            <div className={styles.statsGrid}>
              <StatCard label="Estimated wait" value={prediction ? Math.round(prediction.waitMinutes) : "—"} note="Minutes for the current queue" />
              <StatCard label="Staff needed" value={prediction?.recommendedStaff ?? "—"} note="Next service hour" />
              <StatCard label="Validation error" value={prediction ? prediction.validationMae.toFixed(1) : "—"} note="Mean absolute error in minutes on held-out observations" />
              <StatCard label="Training readings" value={prediction?.trainingSamples ?? "—"} note="Historical waits used to train the model" />
            </div>
            <div className={styles.dashboardGrid}>
              <section className={styles.analyticsSurface}>
                <div className={styles.surfaceHeading}><h2>Prediction quality</h2><span>Held-out data</span></div>
                <div className={styles.analyticsInset + " " + styles.infoInset}>
                  <strong>{prediction ? `${prediction.validationMae.toFixed(1)} minutes` : "Training"} mean absolute error</strong>
                  <p>The service retrains every minute as measured waits arrive. This metric is based on historical validation data.</p>
                </div>
              </section>
              <section className={styles.analyticsSurface}>
                <div className={styles.surfaceHeading}><h2>Staff notifications</h2><span>Pushover</span></div>
                <div className={styles.analyticsInset + " " + styles.infoInset}>
                  <strong>{data.notificationsEnabled ? "Alerts enabled" : "Ready to configure"}</strong>
                  <p>{data.notificationsEnabled ? "High demand alerts are sent when occupancy reaches the configured threshold." : "Add Pushover keys to the local environment to enable high demand alerts."}</p>
                </div>
              </section>
            </div>
          </>
        )}
      </main>

      <div className={styles.quickActions} aria-label="Quick navigation">
        <button type="button" onClick={() => setView("patterns")} aria-label="View queue patterns"><SquarePen size={19} /></button>
        <span aria-hidden="true" />
        <button type="button" onClick={() => setView("model")} aria-label="View model health"><Radio size={19} /></button>
        <span aria-hidden="true" />
        <button type="button" onClick={() => setView("model")} aria-label="View staff alerts"><Bell size={19} />{!data.notificationsEnabled && <i />}</button>
      </div>
      <nav className={styles.bottomNav} aria-label="Dashboard sections">
        {([
          { id: "dashboard", label: "Dashboard", icon: Home },
          { id: "patterns", label: "Patterns", icon: CalendarDays },
          { id: "model", label: "Model", icon: Activity },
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
