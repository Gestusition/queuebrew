"use client";

import { postJson } from "@queuebrew/shared/api";
import type { AppConfig } from "@queuebrew/shared/cafeteria";
import { PushAlerts } from "@queuebrew/shared/PushAlerts";
import { useState } from "react";
import { ProfileEditor } from "./ProfileEditor";
import { SimulationPanel } from "./SimulationPanel";
import { SurveyRoundsPanel } from "./SurveyRoundsPanel";
import { UsersPanel } from "./UsersPanel";
import styles from "./settings.module.css";

export function SettingsView({ config, onConfigChange, demoEnabled, onDemoChange }: {
  config: AppConfig;
  onConfigChange: (config: AppConfig) => void;
  demoEnabled: boolean;
  onDemoChange: (enabled: boolean) => void;
}) {
  const simulation = config.mode === "simulation";
  const [switching, setSwitching] = useState(false);
  const [message, setMessage] = useState("");

  async function changeSimulation(next: boolean) {
    setSwitching(true);
    setMessage("");
    try {
      const response = await postJson("/api/simulation", { enabled: next });
      if (!response.ok) throw new Error((await response.text()).trim());
      onConfigChange({ ...config, mode: next ? "simulation" : "live" });
    } catch (error) {
      setMessage(error instanceof Error && error.message ? error.message : "Simulation mode could not be changed.");
    } finally {
      setSwitching(false);
    }
  }

  return (
    <div className={styles.stack}>
      <section className={styles.surface} aria-labelledby="data-source-heading">
        <div className={styles.surfaceHeading}><h2 id="data-source-heading">Data source</h2><span>Demo is per browser; simulation is for everyone</span></div>
        <div className={styles.inset}>
          <div className={styles.settingRow}>
            <div>
              <strong>Enable demo mode</strong>
              <p>Show sample entries and estimates shaped by the cafeteria profile in this browser only. Nothing is stored or sent to the API.</p>
            </div>
            <button type="button" className={styles.toggle} role="switch" aria-checked={demoEnabled}
              aria-label="Enable demo mode" onClick={() => onDemoChange(!demoEnabled)}><span /></button>
          </div>
          <div className={styles.settingRow + " " + styles.settingDivider}>
            <div>
              <strong>Enable simulation mode</strong>
              <p>Run the cafeteria as if the counter were connected: the virtual circuit sends door entries and register payments through the bridge.
                Every app then shows simulated data; simulation records and shift plans are kept apart from live ones.</p>
            </div>
            <button type="button" className={styles.toggle} role="switch" aria-checked={simulation} disabled={switching}
              aria-label="Enable simulation mode" onClick={() => void changeSimulation(!simulation)}><span /></button>
          </div>
          {message && <p className={styles.status} data-tone="error" role="status">{message}</p>}
        </div>
      </section>
      <section className={styles.surface} aria-labelledby="browser-alerts-heading">
        <div className={styles.surfaceHeading}><h2 id="browser-alerts-heading">Browser alerts</h2><span>Live service</span></div>
        <div className={styles.inset}><PushAlerts /></div>
      </section>
      {simulation && <SimulationPanel />}
      <SurveyRoundsPanel key={config.mode} mode={config.mode} switching={switching} />
      <ProfileEditor config={config} onSaved={onConfigChange} />
      <UsersPanel />
    </div>
  );
}
