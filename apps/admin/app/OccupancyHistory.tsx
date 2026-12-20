"use client";

import { apiFetch, POLL_INTERVAL_MS, postJson } from "@queuebrew/shared/api";
import type { DataMode } from "@queuebrew/shared/cafeteria";
import { type ReactNode, useEffect, useState } from "react";
import styles from "./page.module.css";

export type OccupancyCell = { day: string; hour: number; peakPeople: number | null };
type History = { mode: DataMode; cells: OccupancyCell[] };

export function OccupancyHistory({ mode, demo, renderGrid }: {
  mode: DataMode;
  demo: boolean;
  renderGrid: (cells: OccupancyCell[]) => ReactNode;
}) {
  const [history, setHistory] = useState<History | null>(null);
  const [loadingError, setLoadingError] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");

  useEffect(() => {
    if (demo) return;
    const controller = new AbortController();
    let timer: number;
    async function refresh() {
      try {
        const response = await apiFetch("/api/admin/occupancy", { signal: controller.signal });
        if (!response.ok) throw new Error();
        const next: History = await response.json();
        if (!controller.signal.aborted) {
          setHistory(next);
          setLoadingError(false);
        }
      } catch {
        if (!controller.signal.aborted) setLoadingError(true);
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(refresh, 3 * POLL_INTERVAL_MS);
      }
    }
    void refresh();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [demo]);

  async function confirmEmpty() {
    setBusy(true);
    setStatus("");
    try {
      const response = await postJson("/api/admin/occupancy/baseline", { empty: true });
      if (!response.ok) throw new Error((await response.text()).trim());
      setConfirm(false);
      setStatus("Empty cafeteria confirmed. Peaks appear after a complete covered service hour.");
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "Could not confirm the empty cafeteria.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className={styles.analyticsSurface + " " + styles.patternsPanel} aria-labelledby="occupancy-heading">
      <div className={styles.surfaceHeading}><h2 id="occupancy-heading">Historical occupancy</h2><span>Past 7 days</span></div>
      <div className={styles.analyticsInset + " " + styles.heatInset}>
        {demo ? <p>Historical occupancy is unavailable in browser demo mode.</p> : (
          <>
            <p>{mode === "simulation" ? "Simulated peak" : "Peak"} people inside during each covered service hour. A question mark means unavailable.</p>
            {loadingError ? <p role="status">Occupancy history could not be loaded.</p>
              : history?.mode === mode ? renderGrid(history.cells) : <p role="status">Loading occupancy history.</p>}
            {mode === "live" && (
              <div className={styles.occupancyConfirmation}>
                <label>
                  <input type="checkbox" checked={confirm} onChange={(event) => setConfirm(event.target.checked)} />
                  I checked that the cafeteria and doorway are empty.
                </label>
                <button type="button" disabled={!confirm || busy} onClick={() => void confirmEmpty()}>
                  Confirm empty cafeteria
                </button>
                {status && <div role="status">{status}</div>}
              </div>
            )}
          </>
        )}
      </div>
    </section>
  );
}
