"use client";

import { apiFetch, POLL_INTERVAL_MS } from "@queuebrew/shared/api";
import type { DataMode } from "@queuebrew/shared/cafeteria";
import { type FormEvent, useEffect, useState } from "react";
import styles from "./settings.module.css";

const ROUNDS_URL = "/api/admin/sus/rounds";
const SCORE_FORMAT = new Intl.NumberFormat("en", { maximumFractionDigits: 3 });
const ROUND_STATUS = { upcoming: "Upcoming", open: "Open", closed: "Closed" } as const;

type Round = {
  id: number;
  startDate: string;
  endDate: string;
  status: keyof typeof ROUND_STATUS;
  responseCount: number;
  aggregateScore: number | null;
};

type RoundSummary = { mode: DataMode; rounds: Round[] };

function SurveyRoundForm({ mode, disabled, onSaved }: { mode: DataMode; disabled: boolean; onSaved: () => void }) {
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [saving, setSaving] = useState(false);
  const [status, setStatus] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  async function createRound(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving || disabled) return;
    if (startDate > endDate) {
      setStatus({ tone: "error", text: "End date must be on or after the start date." });
      return;
    }
    setSaving(true);
    setStatus(null);
    try {
      const response = await apiFetch(ROUNDS_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-QueueBrew-Expected-Mode": mode },
        body: JSON.stringify({ startDate, endDate }),
      });
      if (!response.ok) throw new Error((await response.text()).trim() || "The survey round could not be created.");
      setStartDate("");
      setEndDate("");
      setStatus({ tone: "ok", text: "Survey round created." });
      onSaved();
    } catch (reason) {
      setStatus({
        tone: "error",
        text: reason instanceof Error && reason.message ? reason.message : "The survey round could not be created.",
      });
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <form className={styles.surveyForm} onSubmit={(event) => void createRound(event)}>
        <label className={styles.field}>
          <span>Start date</span>
          <input type="date" required value={startDate} disabled={disabled || saving}
            onChange={(event) => { setStatus(null); setStartDate(event.target.value); }} />
        </label>
        <label className={styles.field}>
          <span>End date</span>
          <input type="date" required value={endDate} disabled={disabled || saving}
            onChange={(event) => { setStatus(null); setEndDate(event.target.value); }} />
        </label>
        <button type="submit" className={styles.primaryButton} disabled={disabled || saving}>
          {saving ? "Creating round…" : "Create survey round"}
        </button>
      </form>
      {status && <p className={styles.status} data-tone={status.tone} role={status.tone === "error" ? "alert" : "status"}>
        {status.text}
      </p>}
    </>
  );
}

export function SurveyRoundsPanel({ mode, switching }: { mode: DataMode; switching: boolean }) {
  const [summary, setSummary] = useState<RoundSummary | null>(null);
  const [loadError, setLoadError] = useState("");
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    let retry = 0;

    async function loadRounds() {
      try {
        const response = await apiFetch(ROUNDS_URL, { signal: controller.signal });
        if (!response.ok) throw new Error((await response.text()).trim() || "Survey rounds could not be loaded.");
        const next: RoundSummary = await response.json();
        if (!controller.signal.aborted) {
          setSummary(next);
          setLoadError("");
        }
      } catch (reason) {
        if (!controller.signal.aborted) {
          setLoadError(reason instanceof Error && reason.message ? reason.message : "Survey rounds could not be loaded.");
        }
      } finally {
        if (!controller.signal.aborted) retry = window.setTimeout(loadRounds, POLL_INTERVAL_MS);
      }
    }

    void loadRounds();
    return () => {
      controller.abort();
      window.clearTimeout(retry);
    };
  }, [refresh]);

  const displayedMode = summary?.mode ?? mode;

  return (
    <section className={styles.surface} aria-labelledby="survey-rounds-heading">
      <div className={styles.surfaceHeading}>
        <h2 id="survey-rounds-heading">Staff usability survey</h2>
        <span>{displayedMode === "simulation" ? "Simulation rounds" : "Live rounds"}</span>
      </div>
      <div className={styles.inset}>
        <p className={styles.hint}>
          Both dates are included in cafeteria time. Staff can respond outside service hours.
        </p>
        <SurveyRoundForm key={displayedMode} mode={displayedMode} disabled={!summary || !!loadError || switching}
          onSaved={() => setRefresh((current) => current + 1)} />
        {loadError && (
          <div className={styles.surveyLoadError}>
            <p className={styles.status} data-tone="error" role="alert">{loadError}</p>
            <button type="button" className={styles.secondaryButton}
              onClick={() => setRefresh((current) => current + 1)}>Retry loading rounds</button>
          </div>
        )}
        {!summary && !loadError && <p className={styles.planState} role="status">Loading survey rounds…</p>}
        {summary?.rounds.length === 0 && <p className={styles.planState}>No survey rounds yet.</p>}
        {summary && summary.rounds.length > 0 && (
          <div className={styles.surveyRoundList}>
            {summary.rounds.map((round) => (
              <article className={styles.surveyRound} key={round.id} aria-labelledby={`survey-round-${round.id}`}>
                <h3 id={`survey-round-${round.id}`}>
                  <time dateTime={round.startDate}>{round.startDate}</time> to <time dateTime={round.endDate}>{round.endDate}</time>
                </h3>
                <dl>
                  <div><dt>Status</dt><dd>{ROUND_STATUS[round.status]}</dd></div>
                  <div><dt>Responses</dt><dd>{round.responseCount}</dd></div>
                  <div>
                    <dt>Aggregate SUS score</dt>
                    <dd>{round.aggregateScore === null ? "No responses yet" : SCORE_FORMAT.format(round.aggregateScore)}</dd>
                  </div>
                </dl>
              </article>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}
