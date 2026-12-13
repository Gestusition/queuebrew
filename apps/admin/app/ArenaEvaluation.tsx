"use client";

import { apiFetch } from "@queuebrew/shared/api";
import { BarController, BarElement, CategoryScale, Chart, LinearScale } from "chart.js";
import { useEffect, useRef, useState } from "react";
import styles from "./page.module.css";
import evaluation from "./arenaEvaluation.module.css";

Chart.register(BarController, BarElement, CategoryScale, LinearScale);
type Scenario = { id: string; definition: string; extraStaffMinutes: number; averageWaitMinutes: number; shareOverFive: number; recommended: boolean; source: string; replications: number };
type Comparison = { measure: string; arena: number; python: number; diff: number; ciLow: number | null; ciHigh: number | null };
type Report = {
  averageDailyCustomers: number;
  scenarios: Scenario[];
  comparisons: Record<string, Comparison[]>;
  customerBenchmark: { days: number; customers: number; estimates: { method: string; mae: number; rmse: number }[] };
  matchedS4: {
    days: number; arrivals: number; completed: number;
    methods: { label: string; meanWaitMinutes: number; differenceMinutes: number; pairedInterval: [number, number] | null }[];
    arenaComparison: { replications: number; meanWaitMinutes: number; ieMinusArenaMinutes: number; welchInterval: [number, number] };
  };
};
const number = new Intl.NumberFormat("en", { maximumFractionDigits: 3 });
const pct = new Intl.NumberFormat("en", { style: "percent", maximumFractionDigits: 1 });
const measureNames: Record<string, string> = {
  avg_wait: "Mean wait", pct_over_5: "Share over five minutes",
  wq_soup: "Soup and side dish wait", wq_main: "Main dish wait", wq_payment: "Payment wait",
};

function ScenarioChart({ rows, metric, title }: { rows: Scenario[]; metric: "averageWaitMinutes" | "extraStaffMinutes"; title: string }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    if (!canvas.current) return;
    const chart = new Chart(canvas.current, {
      type: "bar",
      data: { labels: rows.map((row) => row.id), datasets: [{ data: rows.map((row) => row[metric]),
        backgroundColor: rows.map((row) => row.recommended ? "#27634e" : "#294a77") }] },
      options: { animation: false, maintainAspectRatio: false, indexAxis: "y",
        scales: { x: { beginAtZero: true }, y: { ticks: { color: "#303743" } } } },
    });
    return () => chart.destroy();
  }, [metric, rows]);
  return <div className={evaluation.chart}><h3>{title}</h3><div>
    <canvas ref={canvas} role="img" aria-label={`${title}. Values for S0 through S5 are in the scenario table.`} />
  </div></div>;
}

export function ArenaEvaluation() {
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState(false);
  const [scenario, setScenario] = useState("S4");
  const [comparison, setComparison] = useState("S5");

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const response = await apiFetch("/api/admin/ie-evaluation", { signal: controller.signal });
        if (!response.ok) throw new Error();
        setReport(await response.json());
      } catch {
        if (!controller.signal.aborted) setError(true);
      }
    }
    void load();
    return () => controller.abort();
  }, []);

  const first = report?.scenarios.find((row) => row.id === scenario);
  const second = report?.scenarios.find((row) => row.id === comparison);
  const benchmark = report?.matchedS4.arenaComparison;
  return (
    <section className={styles.analyticsSurface} aria-labelledby="arena-evaluation-title">
      <div className={styles.surfaceHeading}><h2 id="arena-evaluation-title">Arena and scenario comparison</h2></div>
      <div className={`${styles.analyticsInset} ${evaluation.content}`}>
        {error && <p role="alert">Supplied evaluation results are unavailable.</p>}
        {!report && !error && <p role="status">Loading supplied evaluation.</p>}
        {report && first && second && benchmark && <>
          <p>Supplied average-day simulations assume {report.averageDailyCustomers} entrants. S4 is the supplied average-day recommendation. The IE study proposes an earlier main-dish helper on higher-demand 500-entrant days. These comparisons use simulated results.</p>
          <div className={evaluation.charts}>
            <ScenarioChart rows={report.scenarios} metric="averageWaitMinutes" title="Mean simulated queue wait (minutes)" />
            <ScenarioChart rows={report.scenarios} metric="extraStaffMinutes" title="Extra staff-minutes" />
          </div>
          <div className={evaluation.table} tabIndex={0} role="region" aria-label="Scenario results table">
            <table><caption>Supplied scenario results</caption><thead><tr><th scope="col">Scenario</th><th scope="col">Source and runs</th><th scope="col">Mean wait</th><th scope="col">Over 5 min</th><th scope="col">Extra staff-min</th></tr></thead>
              <tbody>{report.scenarios.map((row) => <tr key={row.id}><th scope="row">{row.id}{row.recommended && " (recommended)"}</th>
                <td>{row.source}, {number.format(row.replications)}</td><td>{number.format(row.averageWaitMinutes)} min</td>
                <td>{pct.format(row.shareOverFive)}</td><td>{number.format(row.extraStaffMinutes)}</td></tr>)}</tbody>
            </table>
          </div>
          <div className={evaluation.selectors}>
            <label>Baseline scenario<select value={scenario} onChange={(event) => setScenario(event.target.value)}>{report.scenarios.map((row) => <option key={row.id}>{row.id}</option>)}</select></label>
            <label>Comparison scenario<select value={comparison} onChange={(event) => setComparison(event.target.value)}>{report.scenarios.map((row) => <option key={row.id}>{row.id}</option>)}</select></label>
          </div>
          <p>{first.id}: {first.definition}. {second.id}: {second.definition}.</p>
          <p role="status">{first.source !== second.source
            ? "These scenarios use different tally windows. A like-for-like wait change is unavailable."
            : `${second.id} minus ${first.id}: ${number.format(second.averageWaitMinutes - first.averageWaitMinutes)} min mean wait and ${number.format(second.extraStaffMinutes - first.extraStaffMinutes)} extra staff-minutes.`}</p>
          <h3>Arena versus Python DES for {first.id}</h3>
          {first.id === "S0" ? <p>The supplied Arena S0 runs used a different tally window. The table uses the completed Python DES scenario for S0.</p> :
            <div className={evaluation.table} tabIndex={0} role="region" aria-label="Arena and Python comparison table">
              <table><caption>Source comparison with 95% intervals for Python minus Arena</caption>
                <thead><tr><th scope="col">Measure</th><th scope="col">Arena</th><th scope="col">Python DES</th><th scope="col">Difference</th><th scope="col">95% interval</th></tr></thead>
                <tbody>{report.comparisons[first.id].map((row) => {
                  const share = row.measure === "pct_over_5";
                  const format = (value: number) => share ? pct.format(value) : `${number.format(value)} min`;
                  return <tr key={row.measure}><th scope="row">{measureNames[row.measure]}</th>
                    <td>{format(row.arena)}</td><td>{format(row.python)}</td><td>{format(row.diff)}</td>
                    <td>{row.ciLow === null || row.ciHigh === null ? "Unavailable" : `${format(row.ciLow)} to ${format(row.ciHigh)}`}</td></tr>;
                })}</tbody>
              </table>
            </div>}
          <h3>S4 Arena versus the IE v2b model</h3>
          <p>Arena: {number.format(benchmark.meanWaitMinutes)} min over {number.format(benchmark.replications)} supplied replications.
            IE v2b: {number.format(report.matchedS4.methods[2].meanWaitMinutes)} min using {report.matchedS4.days} independent Python traces and the by-closing completion rule.
            Model minus Arena: {number.format(benchmark.ieMinusArenaMinutes)} min (95% Welch interval {benchmark.welchInterval.map((value) => number.format(value)).join(" to ")} min).</p>
          <p>The paired Python experiment uses the same traces and retains {number.format(report.matchedS4.completed)} of {number.format(report.matchedS4.arrivals)} arrivals.
            The Python DES wait, fluid proxy, and learned queue wait use different methods.</p>
          <ul>{report.matchedS4.methods.map((method) => <li key={method.label}>{method.label}: {number.format(method.meanWaitMinutes)} min
            {method.pairedInterval && `; difference vs Python DES ${number.format(method.differenceMinutes)} min, paired 95% interval ${method.pairedInterval.map((value) => number.format(value)).join(" to ")} min`}.</li>)}</ul>
          <p>Held-out simulation benchmark: {number.format(report.customerBenchmark.customers)} entrants over {report.customerBenchmark.days} simulated days.</p>
          <ul>{report.customerBenchmark.estimates.map((estimate) => <li key={estimate.method}>{estimate.method}: MAE {number.format(estimate.mae)} min, RMSE {number.format(estimate.rmse)} min.</li>)}</ul>
        </>}
      </div>
    </section>
  );
}
