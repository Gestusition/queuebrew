"use client";

import { useEffect, useRef, useState } from "react";
import styles from "./timed-task-recorder.module.css";

const STORAGE_KEY = "queuebrew-task-timer-results";

function readCompletedAttempts(): number[] {
  try {
    const saved: unknown = JSON.parse(window.sessionStorage.getItem(STORAGE_KEY) ?? "[]");
    if (Array.isArray(saved)) {
      return saved.filter((value): value is number => typeof value === "number" && Number.isSafeInteger(value) && value >= 0);
    }
  } catch {
    // Browsers can disable storage, and a corrupted session should still open the recorder.
  }
  return [];
}

function seconds(elapsedMs: number): string {
  return `${(elapsedMs / 1000).toFixed(3)} s`;
}

function exportAttempts(attempts: number[]) {
  const rows = ["attempt,elapsed_ms", ...attempts.map((elapsedMs, index) => `${index + 1},${elapsedMs}`)];
  const url = URL.createObjectURL(new Blob([rows.join("\r\n"), "\r\n"], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "queuebrew-task-timings.csv";
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 0);
}

export function TimedTaskRecorder() {
  const [completed, setCompleted] = useState<number[]>([]);
  const [running, setRunning] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [announcement, setAnnouncement] = useState("");
  const [storageError, setStorageError] = useState(false);
  const startedAt = useRef<number | null>(null);
  const startButton = useRef<HTMLButtonElement>(null);
  const finishButton = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    setCompleted(readCompletedAttempts());
  }, []);

  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => {
      if (startedAt.current !== null) setElapsed(performance.now() - startedAt.current);
    }, 250);
    return () => window.clearInterval(timer);
  }, [running]);

  useEffect(() => {
    if (announcement) (running ? finishButton : startButton).current?.focus();
  }, [announcement, running]);

  function start() {
    if (startedAt.current !== null) return;
    startedAt.current = performance.now();
    setElapsed(0);
    setRunning(true);
    setAnnouncement("Task timer started.");
  }

  function finish() {
    if (startedAt.current === null) return;
    const duration = Math.round(performance.now() - startedAt.current);
    startedAt.current = null;
    const attempts = [...completed, duration];
    setCompleted(attempts);
    setRunning(false);
    setAnnouncement(`Task completed in ${seconds(duration)}.`);
    try {
      window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(attempts));
      setStorageError(false);
    } catch {
      setStorageError(true);
    }
  }

  const latest = completed.at(-1);
  const display = running ? elapsed : latest ?? 0;

  return (
    <section aria-label="Timed task recorder" className={styles.panel}>
      <details>
        <summary>Timed task recorder</summary>
        <div className={styles.content}>
          <p className={styles.hint}>Measure how long a usability task takes.</p>
          <p className={styles.reading}>
            <span>{running ? "Running" : latest === undefined ? "Ready" : "Completed"}</span>
            <span role="timer" aria-label="Elapsed time" aria-live="off">{seconds(display)}</span>
          </p>
          <div className={styles.actions}>
            <button ref={startButton} type="button" onClick={start} disabled={running}>Start</button>
            <button ref={finishButton} type="button" onClick={finish} disabled={!running}>Finish</button>
            <button type="button" onClick={() => exportAttempts(completed)} disabled={latest === undefined}>Export CSV</button>
          </div>
          <p role="status" className={styles.announcement}>{announcement}</p>
          {storageError && <p role="alert" className={styles.hint}>Browser storage is unavailable. Export your results before leaving.</p>}
          {completed.length > 0 && (
            <ol className={styles.attempts} role="list" aria-label="Completed attempts">
              {completed.map((duration, index) => (
                <li key={index}>Attempt {index + 1} <strong>{seconds(duration)}</strong></li>
              ))}
            </ol>
          )}
        </div>
      </details>
    </section>
  );
}
