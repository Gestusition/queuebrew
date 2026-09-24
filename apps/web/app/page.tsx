"use client";

import { Coffee } from "@phosphor-icons/react";
import { ArrowRight, ArrowUpRight, Bell, Clock3, RefreshCw, UsersRound } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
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
  recordedAt: string;
  dataSource: string;
  prediction: Prediction | null;
  trend: TrendPoint[];
  heatmap: HeatCell[];
  notificationsEnabled: boolean;
};
type Connection = "loading" | "live" | "preview" | "offline";

const hours = Array.from({ length: 13 }, (_, index) => index + 8);

function makePreviewData(): Dashboard {
  const heatmap: HeatCell[] = [];
  for (let daysAgo = 6; daysAgo >= 0; daysAgo--) {
    const day = new Date();
    day.setDate(day.getDate() - daysAgo);
    const date = [day.getFullYear(), String(day.getMonth() + 1).padStart(2, "0"), String(day.getDate()).padStart(2, "0")].join("-");
    for (const hour of hours) {
      const occupancy = Math.max(4, Math.round(15 + 11 * Math.sin((hour - 7) * 0.7) + 5 * Math.cos(daysAgo * 0.9)));
      heatmap.push({ day: date, hour, occupancy });
    }
  }
  return {
    occupancy: 26,
    arrivals: 18,
    departures: 12,
    recordedAt: new Date().toISOString(),
    dataSource: "demo",
    prediction: { waitMinutes: 23.5, recommendedStaff: 4, validationMae: 2.4, trainingSamples: 92, trainedAt: new Date().toISOString() },
    trend: [
      { label: "09:00", occupancy: 12 }, { label: "10:00", occupancy: 15 },
      { label: "11:00", occupancy: 20 }, { label: "12:00", occupancy: 31 },
      { label: "13:00", occupancy: 37 }, { label: "14:00", occupancy: 34 },
      { label: "15:00", occupancy: 28 }, { label: "16:00", occupancy: 26 },
    ],
    heatmap,
    notificationsEnabled: false,
  };
}

function TrendChart({ points }: { points: TrendPoint[] }) {
  const chart = useMemo(() => {
    if (points.length < 2) return "";
    const max = Math.max(40, ...points.map((point) => point.occupancy));
    return points.map((point, index) => {
      const x = 12 + (index * 536) / (points.length - 1);
      const y = 162 - (point.occupancy / max) * 132;
      return `${index === 0 ? "M" : "L"} ${x.toFixed(1)} ${y.toFixed(1)}`;
    }).join(" ");
  }, [points]);

  return (
    <div className={styles.chartWrap}>
      <div className={styles.chartScale}><span>40</span><span>20</span><span>0</span></div>
      <svg viewBox="0 0 560 190" preserveAspectRatio="none" role="img" aria-label="Recent occupancy trend">
        <line x1="0" y1="30" x2="560" y2="30" className={styles.gridLine} />
        <line x1="0" y1="96" x2="560" y2="96" className={styles.gridLine} />
        <line x1="0" y1="162" x2="560" y2="162" className={styles.gridLine} />
        {chart && <path d={`${chart} L 548 162 L 12 162 Z`} className={styles.chartFill} />}
        {chart && <path d={chart} className={styles.chartLine} />}
      </svg>
      <div className={styles.chartLabels}>
        <span>{points[0]?.label ?? "—"}</span>
        <span>{points[Math.floor(points.length / 2)]?.label ?? "—"}</span>
        <span>{points.at(-1)?.label ?? "—"}</span>
      </div>
    </div>
  );
}

function Heatmap({ cells }: { cells: HeatCell[] }) {
  const days = [...new Set(cells.map((cell) => cell.day))].sort().slice(-7);
  const cellMap = new Map(cells.map((cell) => [`${cell.day}-${cell.hour}`, cell.occupancy]));
  return (
    <div className={styles.heatScroll}>
      <div className={styles.heatmap}>
        <div className={styles.heatCorner}>Day / hour</div>
        {hours.map((hour) => <div className={styles.heatHour} key={hour}>{hour}:00</div>)}
        {days.map((day) => (
          <div className={styles.heatRow} key={day}>
            <div className={styles.heatDay}>{new Date(`${day}T12:00:00`).toLocaleDateString("en", { weekday: "short", day: "numeric" })}</div>
            {hours.map((hour) => {
              const value = cellMap.get(`${day}-${hour}`);
              const level = value === undefined ? 0 : value >= 34 ? 4 : value >= 26 ? 3 : value >= 18 ? 2 : 1;
              return (
                <div className={styles.heatCell} data-level={level} key={hour}
                  title={value === undefined ? "No reading" : `${day} ${hour}:00 · ${value} people`}
                  aria-label={value === undefined ? `${day} ${hour}:00 no reading` : `${day} ${hour}:00 ${value} people`} />
              );
            })}
          </div>
        ))}
      </div>
    </div>
  );
}

export default function HomePage() {
  const [data, setData] = useState<Dashboard>(makePreviewData);
  const [connection, setConnection] = useState<Connection>("loading");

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

  const load = data.occupancy >= 35 ? "High demand" : data.occupancy >= 20 ? "Steady flow" : "Quiet period";
  const updated = new Date(data.recordedAt).toLocaleTimeString("en", { hour: "2-digit", minute: "2-digit", timeZone: "Europe/Istanbul" });
  const prediction = data.prediction;

  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <div className={styles.headerInner}>
          <a className={styles.brand} href="#overview" aria-label="QueueBrew home">
            <span className={styles.brandMark}><Coffee size={22} weight="bold" /></span>
            <span>queuebrew<span className={styles.brandDot}>.</span></span>
          </a>
          <nav className={styles.nav} aria-label="Main navigation">
            <a href="#overview">Overview</a>
            <a href="#patterns">Patterns</a>
            <a href="#model">Model health</a>
          </nav>
          <div className={styles.headerRight}>
            <span className={styles.liveBadge}><span className={styles.liveDot} />{connection === "live" ? "Live system" : connection === "offline" ? "Connection lost" : connection === "loading" ? "Connecting" : "Preview mode"}</span>
          </div>
        </div>
      </header>

      <main className={styles.main} id="overview">
        <section className={styles.intro}>
          <div>
            <p className={styles.eyebrow}>CAFETERIA OPERATIONS / LIVE OVERVIEW</p>
            <h1>A clear view of<br /><span>the queue.</span></h1>
          </div>
          <div className={styles.introAside}>
            <p>See how busy the cafeteria is, what the wait looks like, and when to bring in more help.</p>
            <div className={styles.introMeta}><span className={styles.metaLine} /> Updated {updated} · {data.dataSource === "demo" ? "Demo observations" : "Sensor observations"}</div>
          </div>
        </section>

        {(connection === "preview" || connection === "offline") && (
          <div className={styles.previewNotice} role="status">
            <span>{connection === "offline" ? "The API connection was lost. Showing the last received data." : "Showing preview data while the API starts."}</span>
            <RefreshCw size={15} aria-hidden="true" />
          </div>
        )}

        <section className={styles.metricGrid} aria-label="Current cafeteria status">
          <article className={styles.metricCard}>
            <div className={styles.metricTop}><span>Current occupancy</span><UsersRound size={18} aria-hidden="true" /></div>
            <div className={styles.metricValue}>{data.occupancy}<span>people</span></div>
            <div className={styles.metricFoot}><span className={styles.statusPill}>{load}</span><span>{data.arrivals} in · {data.departures} out</span></div>
          </article>
          <article className={styles.metricCard}>
            <div className={styles.metricTop}><span>Estimated wait</span><Clock3 size={18} aria-hidden="true" /></div>
            <div className={styles.metricValue}>{prediction ? Math.round(prediction.waitMinutes) : "—"}<span>min</span></div>
            <div className={styles.metricFoot}><span>Based on current occupancy</span><ArrowUpRight size={17} aria-hidden="true" /></div>
          </article>
          <article className={styles.metricCard}>
            <div className={styles.metricTop}><span>Suggested staffing</span><ArrowUpRight size={18} aria-hidden="true" /></div>
            <div className={styles.metricValue}>{prediction?.recommendedStaff ?? "—"}<span>staff</span></div>
            <div className={styles.metricFoot}><span>For the next service hour</span><span className={styles.cardArrow}><ArrowRight size={16} aria-hidden="true" /></span></div>
          </article>
        </section>

        <section className={styles.contentGrid} id="patterns">
          <article className={styles.panel}>
            <div className={styles.panelHeader}>
              <div><p className={styles.sectionTag}>01 / TODAY</p><h2>Queue movement</h2><p className={styles.panelSubtitle}>Recent occupancy observations across service hours.</p></div>
              <span className={styles.panelNote}>People in queue</span>
            </div>
            <TrendChart points={data.trend} />
          </article>
          <article className={styles.recommendation}>
            <div><p className={styles.sectionTag}>NEXT DECISION</p><h2>Plan for the next rush.</h2></div>
            <p>With {data.occupancy} people currently in the queue, keep <strong>{prediction?.recommendedStaff ?? "—"} staff members</strong> available for the next service hour.</p>
            <div className={styles.recommendationBottom}><span>Updated from the latest observation</span><ArrowUpRight size={18} aria-hidden="true" /></div>
          </article>
        </section>

        <section className={styles.heatPanel}>
          <div className={styles.panelHeader}>
            <div><p className={styles.sectionTag}>02 / PATTERNS</p><h2>When it gets busy.</h2><p className={styles.panelSubtitle}>Occupancy by day and hour over the past week.</p></div>
            <div className={styles.heatLegend}><span>Less busy</span><i /><i /><i /><i /><span>More busy</span></div>
          </div>
          <Heatmap cells={data.heatmap} />
        </section>

        <section className={styles.bottomGrid} id="model">
          <article className={styles.bottomCard}>
            <div className={styles.bottomIcon}><RefreshCw size={19} aria-hidden="true" /></div>
            <div><p className={styles.sectionTag}>MODEL HEALTH</p><h2>{prediction ? `${prediction.validationMae.toFixed(1)} min` : "Training"} <span>validation error</span></h2><p>Mean absolute error on held-out historical observations. {prediction ? `Trained with ${prediction.trainingSamples} readings.` : "The prediction service is preparing its first model."}</p></div>
          </article>
          <article className={styles.bottomCard}>
            <div className={styles.bottomIcon}><Bell size={19} aria-hidden="true" /></div>
            <div><p className={styles.sectionTag}>STAFF ALERTS</p><h2>{data.notificationsEnabled ? "Pushover active" : "Pushover ready"} <span>for high demand</span></h2><p>{data.notificationsEnabled ? "Staff are notified when occupancy crosses the demand threshold." : "Add Pushover keys to the local environment to send high-demand alerts."}</p></div>
          </article>
        </section>
      </main>

      <footer className={styles.footer}><span>queuebrew<span className={styles.brandDot}>.</span></span><span>Cafeteria operations dashboard</span></footer>
    </div>
  );
}
