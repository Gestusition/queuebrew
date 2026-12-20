"use client";

import { useEffect, useRef, useState } from "react";
import { apiFetch, POLL_INTERVAL_MS, postJson } from "./api";
import { useSession } from "./auth";
import type { DataMode } from "./cafeteria";
import styles from "./staff.module.css";
import { SUS_ITEMS, SUS_SCALE } from "./sus-tr";

type Availability = {
  mode: DataMode;
  serviceDate: string;
  available: boolean;
  round: { id: number; hasResponded: boolean } | null;
};

type Attempt = { roundId: number; date: string; step: number; answers: (number | null)[] };
const choices = [1, 2, 3, 4, 5];
const availabilityPath = "/api/sus/availability";
const thanks = "Yanıtınız için teşekkür ederiz.";
const unavailable = "Anket şu anda açık değil. Kasaya dönebilirsiniz.";

async function loadAvailability(signal: AbortSignal): Promise<Availability> {
  const response = await apiFetch(availabilityPath, { signal });
  if (!response.ok) throw new Error("Survey availability could not be loaded.");
  return response.json();
}

function dismissalKey(email: string, mode: DataMode, roundId: number) {
  return `queuebrew:sus:later:${encodeURIComponent(email)}:${mode}:${roundId}`;
}

function dismissalDate(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function StaffSurvey({ mode }: { mode: DataMode }) {
  const user = useSession()?.user;
  if (!user) return null;
  return <SurveyFlow key={`${user.email}:${mode}`} email={user.email} mode={mode} />;
}

function SurveyFlow({ email, mode }: { email: string; mode: DataMode }) {
  const [availability, setAvailability] = useState<Availability | null>(null);
  const [dismissed, setDismissed] = useState<{ roundId: number; date: string } | null>(null);
  const [attempt, setAttempt] = useState<Attempt | null>(null);
  const [completed, setCompleted] = useState<{ roundId: number; date: string; text: string } | null>(null);
  const [answeredRound, setAnsweredRound] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const operation = useRef<AbortController | null>(null);
  const question = useRef<HTMLHeadingElement>(null);
  const feedback = useRef<HTMLParagraphElement>(null);
  const previousAnnouncement = useRef("");

  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    async function refresh() {
      try {
        const next = await loadAvailability(controller.signal);
        if (!controller.signal.aborted && !operation.current) setAvailability(next.mode === mode ? next : null);
      } catch {
        if (!controller.signal.aborted && !operation.current) setAvailability(null);
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(refresh, POLL_INTERVAL_MS);
      }
    }
    void refresh();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
      operation.current?.abort();
    };
  }, [mode]);

  const roundId = availability?.round?.id ?? null;
  const date = availability?.serviceDate ?? "";
  const answered = availability?.round?.hasResponded === true || (roundId !== null && answeredRound === roundId);
  const eligible = availability?.available === true && roundId !== null && !answered;
  const active = attempt !== null && eligible && attempt.roundId === roundId && attempt.date === date;
  const step = active ? attempt.step : -1;
  const dismissedToday = roundId !== null && (
    (dismissed?.roundId === roundId && dismissed.date === date) ||
    dismissalDate(dismissalKey(email, mode, roundId)) === date
  );
  const showInvite = eligible && !dismissedToday && attempt === null;
  const showCompletion = completed !== null && (
    availability === null || (completed.date === date && (roundId === null || roundId === completed.roundId))
  );
  const notice = showCompletion ? completed.text : attempt !== null && !active && !busy ? unavailable : "";

  useEffect(() => {
    if (step >= 0) question.current?.focus();
  }, [step]);

  useEffect(() => {
    if (notice && notice !== previousAnnouncement.current) feedback.current?.focus();
    previousAnnouncement.current = notice;
  }, [notice]);

  function focusRegister() {
    document.getElementById("register-heading")?.focus();
  }

  function later() {
    if (roundId === null) return;
    setDismissed({ roundId, date });
    try {
      window.localStorage.setItem(dismissalKey(email, mode, roundId), date);
    } catch {
      // The invitation still closes in this document when storage is unavailable.
    }
    focusRegister();
  }

  function leave() {
    setAttempt(null);
    setCompleted(null);
    setError("");
    focusRegister();
  }

  async function checkAndRespond(currentAttempt: Attempt | null) {
    if (roundId === null || operation.current) return;
    const controller = new AbortController();
    operation.current = controller;
    setBusy(true);
    setError("");
    const currentRound = roundId;
    const currentDate = date;
    try {
      const fresh = await loadAvailability(controller.signal);
      if (controller.signal.aborted) return;
      setAvailability(fresh.mode === mode ? fresh : null);

      if (fresh.mode === mode && fresh.round?.id === currentRound && fresh.round.hasResponded) {
        setAnsweredRound(currentRound);
        setCompleted({ roundId: currentRound, date: currentDate, text: "Bu anketi daha önce yanıtladınız." });
        setAttempt(null);
        return;
      }
      if (fresh.mode !== mode || fresh.serviceDate !== currentDate || fresh.round?.id !== currentRound || !fresh.available) {
        setCompleted({ roundId: currentRound, date: fresh.serviceDate, text: unavailable });
        setAttempt(null);
        return;
      }

      if (!currentAttempt) {
        setAttempt({ roundId: currentRound, date: currentDate, step: 0, answers: SUS_ITEMS.map(() => null) });
        return;
      }
      if (currentAttempt.answers.some((answer) => answer === null)) return;
      const response = await postJson(`/api/sus/rounds/${currentRound}/response`, { answers: currentAttempt.answers });
      if (controller.signal.aborted) return;
      if (response.ok) {
        setAnsweredRound(currentRound);
        setCompleted({ roundId: currentRound, date: currentDate, text: thanks });
      } else if (response.status === 409 || response.status === 404) {
        const detail = (await response.text()).trim();
        const duplicate = detail === "Survey response already submitted";
        if (duplicate) setAnsweredRound(currentRound);
        else setAvailability(null);
        setCompleted({
          roundId: currentRound,
          date: currentDate,
          text: duplicate ? "Bu anketi daha önce yanıtladınız." : unavailable,
        });
      } else {
        throw new Error("Submission failed.");
      }
      setAttempt(null);
    } catch {
      if (!controller.signal.aborted) setError("İşlem tamamlanamadı. Lütfen tekrar deneyin.");
    } finally {
      operation.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  if (!showInvite && !attempt && !notice) return null;

  if (notice) {
    return (
      <section className={`${styles.card} ${styles.survey}`} aria-label="Kısa anket" lang="tr">
        <h2>Kısa anket</h2>
        <p role="status" ref={feedback} tabIndex={-1} className={styles.detail}>{notice}</p>
        <button type="button" className={styles.surveyButton} onClick={leave}>Kasaya dön</button>
      </section>
    );
  }

  if (active) {
    const selected = attempt.answers[step];
    const lastQuestion = step === SUS_ITEMS.length - 1;
    return (
      <section className={`${styles.card} ${styles.survey}`} aria-labelledby="sus-title" lang="tr">
        <h2 id="sus-title">Kısa anket</h2>
        <p id="sus-progress" className={styles.detail}>Soru {step + 1} / {SUS_ITEMS.length}</p>
        <h3 ref={question} id="sus-question" tabIndex={-1} aria-describedby="sus-progress">{SUS_ITEMS[step]}</h3>
        <p id="sus-scale" className={styles.detail}>1 = {SUS_SCALE.first} · 5 = {SUS_SCALE.last}</p>
        <fieldset aria-labelledby="sus-question" aria-describedby="sus-scale" className={styles.surveyAnswers} disabled={busy}>
          {choices.map((choice) => (
            <label key={choice} className={styles.surveyChoice}>
              <input type="radio" name="sus-answer" checked={selected === choice} value={choice}
                onChange={() => setAttempt({ ...attempt, answers: attempt.answers.map((answer, index) => index === step ? choice : answer) })} />
              <span>{choice}</span>
            </label>
          ))}
        </fieldset>
        <p className={styles.detail}>{selected === null ? "Bir sayı seçin." : `Seçiminiz: ${selected}`}</p>
        {error && <p className={styles.error} role="alert">{error}</p>}
        {busy && <p className={styles.detail} role="status">Yanıt gönderiliyor…</p>}
        <div className={styles.surveyActions}>
          <button type="button" className={styles.surveyButton} onClick={leave} disabled={busy}>Kasaya dön</button>
          <button type="button" className={styles.surveyButton} disabled={step === 0 || busy}
            onClick={() => setAttempt({ ...attempt, step: step - 1 })}>Geri</button>
          {lastQuestion ? (
            <button type="button" className={styles.surveyPrimary} disabled={busy || attempt.answers.some((answer) => answer === null)}
              onClick={() => void checkAndRespond(attempt)}>Gönder</button>
          ) : (
            <button type="button" className={styles.surveyPrimary} disabled={busy || selected === null}
              onClick={() => setAttempt({ ...attempt, step: step + 1 })}>İleri</button>
          )}
        </div>
      </section>
    );
  }

  return (
    <section className={`${styles.card} ${styles.survey}`} aria-labelledby="sus-invite">
      <h2 id="sus-invite">Short survey, 2 minutes</h2>
      {busy && <p className={styles.detail} role="status">Checking survey availability…</p>}
      {error && <p className={styles.error} role="alert" lang="tr">{error}</p>}
      <div className={styles.surveyActions}>
        <button type="button" className={styles.surveyButton} disabled={busy} onClick={later}>Later</button>
        <button type="button" className={styles.surveyPrimary} disabled={busy}
          onClick={() => void checkAndRespond(null)}>Start</button>
      </div>
    </section>
  );
}
