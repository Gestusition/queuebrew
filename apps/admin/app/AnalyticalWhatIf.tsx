"use client";

import { postJson } from "@queuebrew/shared/api";
import type { CafeteriaProfile } from "@queuebrew/shared/cafeteria";
import { type FormEvent, useState } from "react";
import styles from "./page.module.css";
import tool from "./analytical.module.css";

type Result = {
  selected: { capacityPerHour: number; utilization: number; probabilityOfWaiting: number | null; waitMinutes: number | null; stable: boolean };
  suggestedServers: number | null;
};

const number = new Intl.NumberFormat("en", { maximumFractionDigits: 2 });
const percent = new Intl.NumberFormat("en", { style: "percent", maximumFractionDigits: 1 });

function minute(clock: string) {
  const [hours, minutes] = clock.split(":").map(Number);
  return hours * 60 + minutes;
}

export function AnalyticalWhatIf({ profile, now }: { profile: CafeteriaProfile; now?: string }) {
  const [interval, setInterval] = useState("");
  const [arrivals, setArrivals] = useState("30");
  const [service, setService] = useState("60");
  const [servers, setServers] = useState("1");
  const [target, setTarget] = useState("5");
  const [result, setResult] = useState<Result | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const weekday = new Intl.DateTimeFormat("en", { weekday: "long", timeZone: profile.timezone })
    .format(now ? new Date(now) : new Date()).toLowerCase() as keyof CafeteriaProfile["dailyCustomers"];

  function selectInterval(value: string) {
    setInterval(value);
    setResult(null);
    const selected = profile.arrivalIntervals.find((item) => item.start === value);
    const totalWeight = profile.arrivalIntervals.reduce((sum, item) => sum + item.weight, 0);
    if (selected && totalWeight > 0) {
      const hourly = (profile.dailyCustomers[weekday] * selected.weight * 60)
        / (totalWeight * (minute(selected.end) - minute(selected.start)));
      setArrivals(String(Number(hourly.toFixed(2))));
    }
  }

  async function calculate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setResult(null);
    try {
      const response = await postJson("/api/admin/analytical-what-if", {
        arrivalsPerHour: Number(arrivals), serviceSeconds: Number(service), servers: Number(servers), targetWaitMinutes: Number(target),
      });
      if (!response.ok) throw new Error("Could not calculate. Check the inputs and try again.");
      setResult(await response.json());
    } catch {
      setError("Could not calculate. Check the inputs and try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className={styles.analyticsSurface} aria-labelledby="analytical-title">
      <div className={styles.surfaceHeading}><h2 id="analytical-title">Analytical What-if</h2></div>
      <div className={`${styles.analyticsInset} ${tool.content}`}>
        <p>M/M/c steady-state estimate for one station with identical servers. Use an interval to fill its planned hourly arrival rate, or enter an assumption.</p>
        <form onSubmit={(event) => void calculate(event)}>
          <fieldset className={tool.fields} disabled={busy}>
            <label>Service interval<select value={interval} onChange={(event) => selectInterval(event.target.value)}>
              <option value="">Custom</option>
              {profile.arrivalIntervals.map((item) => <option key={item.start} value={item.start}>{item.start} to {item.end}</option>)}
            </select></label>
            <label>Arrivals per hour<input type="number" min="0" max="100000" step="any" required value={arrivals}
              onChange={(event) => { setArrivals(event.target.value); setResult(null); }} /></label>
            <label>Mean service seconds<input type="number" min="1" max="3600" step="any" required value={service}
              onChange={(event) => { setService(event.target.value); setResult(null); }} /></label>
            <label>Identical servers<input type="number" min="1" max="20" required value={servers}
              onChange={(event) => { setServers(event.target.value); setResult(null); }} /></label>
            <label>Wait target (minutes)<input type="number" min="0.01" max="180" step="any" required value={target}
              onChange={(event) => { setTarget(event.target.value); setResult(null); }} /></label>
            <button type="submit">{busy ? "Calculating…" : "Calculate"}</button>
          </fieldset>
        </form>
        {error && <p role="alert">{error}</p>}
        {result && <div role="status">
          <p>{result.selected.stable ? "Stable under these assumptions." : "Unstable at this load. There is no finite steady-state queue wait."}</p>
          <dl className={tool.fields}>
            <div><dt>Queue wait</dt><dd>{result.selected.waitMinutes === null ? "Unavailable" : `${number.format(result.selected.waitMinutes)} min`}</dd></div>
            <div><dt>Offered utilization</dt><dd>{percent.format(result.selected.utilization)}</dd></div>
            <div><dt>Service capacity</dt><dd>{number.format(result.selected.capacityPerHour)} per hour</dd></div>
            <div><dt>Probability of waiting</dt><dd>{result.selected.probabilityOfWaiting === null ? "Unavailable" : percent.format(result.selected.probabilityOfWaiting)}</dd></div>
            <div><dt>Minimum servers for target</dt><dd>{result.suggestedServers ?? "Outside supported range"}</dd></div>
          </dl>
        </div>}
      </div>
    </section>
  );
}
