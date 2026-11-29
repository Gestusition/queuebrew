"use client";

import { apiFetch, postJson } from "@queuebrew/shared/api";
import { Pause, Play, RotateCcw, SkipForward } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import styles from "./settings.module.css";

type SimulationStatus = {
  enabled: boolean;
  clock: string;
  localClock: string;
  speed: number;
  paused: boolean;
  minSpeed: number;
  maxSpeed: number;
  circuitConnected: boolean;
};

const SPEED_STEPS = [0.25, 0.5, 1, 2, 5, 10, 20, 30, 60, 120, 180, 300];
const SCALE_MARKS = [
  { speed: 0.25, label: "0.25x" },
  { speed: 1, label: "Real time" },
  { speed: 60, label: "60x" },
  { speed: 300, label: "300x" },
];

function speedLabel(speed: number): string {
  if (speed === 1) return "Real time (1x)";
  return `${speed < 1 ? speed : Math.round(speed)}x`;
}

function nearestStep(speed: number): number {
  let best = 0;
  SPEED_STEPS.forEach((step, index) => {
    if (Math.abs(Math.log(step) - Math.log(speed)) < Math.abs(Math.log(SPEED_STEPS[best]) - Math.log(speed))) best = index;
  });
  return best;
}

// The API reports the simulated wall clock in the cafeteria's time zone; show it as written there.
function formatLocal(localClock: string): string {
  const [date, time] = localClock.split("T");
  const weekday = new Date(`${date}T12:00:00`).toLocaleDateString("en", { weekday: "long", month: "short", day: "numeric" });
  return `${weekday}, ${time.slice(0, 8)}`;
}

function advanceLocal(status: SimulationStatus, elapsedMs: number): string {
  if (status.paused) return status.localClock;
  const offset = status.localClock.slice(19).replace(/^\.\d+/, "");
  const base = new Date(status.clock).getTime() + elapsedMs * status.speed;
  const offsetMinutes = offset === "Z" || !offset ? 0 : (offset.startsWith("-") ? -1 : 1) * (Number(offset.slice(1, 3)) * 60 + Number(offset.slice(4, 6)));
  const local = new Date(base + offsetMinutes * 60000).toISOString().slice(0, 19);
  return `${local}${offset}`;
}

export function useSimulationStatus(enabled: boolean, intervalMs = 1000) {
  const [status, setStatus] = useState<SimulationStatus | null>(null);
  const [receivedAt, setReceivedAt] = useState(0);
  const refresh = useCallback(async () => {
    try {
      const response = await apiFetch("/api/simulation");
      if (response.ok) { setStatus(await response.json()); setReceivedAt(Date.now()); }
    } catch { /* Keep the last status. */ }
  }, []);
  useEffect(() => {
    if (!enabled) return;
    void refresh();
    const timer = window.setInterval(() => void refresh(), intervalMs);
    return () => window.clearInterval(timer);
  }, [enabled, intervalMs, refresh]);
  return { status, receivedAt, refresh, setStatus: (next: SimulationStatus) => { setStatus(next); setReceivedAt(Date.now()); } };
}

export function SimulationPanel({ compact = false }: { compact?: boolean }) {
  const { status, receivedAt, setStatus } = useSimulationStatus(true);
  const [stepIndex, setStepIndex] = useState<number | null>(null);
  const [message, setMessage] = useState("");
  const [now, setNow] = useState(() => Date.now());
  const pending = useRef<number | undefined>(undefined);

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 250);
    return () => window.clearInterval(timer);
  }, []);

  async function control(body: Record<string, unknown>) {
    setMessage("");
    const response = await postJson("/api/simulation", body);
    if (!response.ok) {
      setMessage((await response.text()).trim() || "The simulation could not be changed.");
      return;
    }
    setStatus(await response.json());
  }

  function changeSpeed(index: number) {
    setStepIndex(index);
    window.clearTimeout(pending.current);
    pending.current = window.setTimeout(() => {
      void control({ speed: SPEED_STEPS[index] }).finally(() => setStepIndex(null));
    }, 200);
  }

  if (!status?.enabled) return null;
  const index = stepIndex ?? nearestStep(status.speed);
  const shownClock = formatLocal(advanceLocal(status, Math.max(0, now - receivedAt)));

  return (
    <section className={styles.surface + (compact ? " " + styles.compactSurface : "")} aria-labelledby="simulation-heading">
      <div className={styles.surfaceHeading}>
        <h2 id="simulation-heading">Simulation</h2>
        <span>{status.circuitConnected ? "Virtual circuit connected" : "Virtual circuit not connected"}</span>
      </div>
      <div className={styles.inset}>
        <div className={styles.metrics}>
          <div className={styles.metric}><span>Simulated time</span><strong>{shownClock}</strong></div>
          <div className={styles.metric}><span>Speed</span><strong>{speedLabel(SPEED_STEPS[index])}</strong></div>
          <div className={styles.metric}>
            <span>Clock</span>
            <strong className={styles.runState} data-paused={status.paused}>{status.paused ? "Paused" : "Running"}</strong>
          </div>
        </div>
        <label className={styles.slider}>
          <span>Simulation speed: {speedLabel(SPEED_STEPS[index])}</span>
          <input type="range" min={0} max={SPEED_STEPS.length - 1} step={1} value={index}
            aria-valuetext={speedLabel(SPEED_STEPS[index])}
            onChange={(event) => changeSpeed(Number(event.target.value))} />
          <span className={styles.sliderScale} aria-hidden="true">
            {SCALE_MARKS.map((mark) => (
              <span key={mark.speed} style={{ left: `${SPEED_STEPS.indexOf(mark.speed) / (SPEED_STEPS.length - 1) * 100}%` }}>{mark.label}</span>
            ))}
          </span>
        </label>
        <div className={styles.saveRow}>
          <button type="button" className={styles.primaryButton} onClick={() => void control({ paused: !status.paused })}>
            {status.paused ? <Play size={15} aria-hidden="true" /> : <Pause size={15} aria-hidden="true" />}
            {status.paused ? "Resume" : "Pause"}
          </button>
          <button type="button" className={styles.secondaryButton} onClick={() => void control({ action: "restart-day" })}>
            <RotateCcw size={15} aria-hidden="true" /> Restart day
          </button>
          <button type="button" className={styles.secondaryButton} onClick={() => void control({ action: "next-day" })}>
            <SkipForward size={15} aria-hidden="true" /> Next service day
          </button>
          {message && <p className={styles.status} data-tone="error" role="status">{message}</p>}
        </div>
        {!compact && (
          <p className={styles.simulationNote}>
            The virtual circuit stands in for the USB card: it generates door entries from the cafeteria profile, staffs the
            stations from the simulated day&apos;s shift plan, and records a payment when each customer leaves the register.
            Simulation records are tagged and never mix with live sensor history.
            {!status.circuitConnected && " The circuit starts with bun run dev; run bun run sensor:simulate if the API runs elsewhere."}
          </p>
        )}
      </div>
    </section>
  );
}
