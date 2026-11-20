"use client";

import type { AppConfig } from "@queuebrew/shared/cafeteria";
import { ProfileEditor } from "./ProfileEditor";
import { SimulationPanel } from "./SimulationPanel";
import { UsersPanel } from "./UsersPanel";
import styles from "./settings.module.css";

export function SettingsView({ config, onConfigChange, demoEnabled, onDemoChange }: {
  config: AppConfig;
  onConfigChange: (config: AppConfig) => void;
  demoEnabled: boolean;
  onDemoChange: (enabled: boolean) => void;
}) {
  return (
    <div className={styles.stack}>
      {config.mode === "simulation" && <SimulationPanel />}
      <section className={styles.surface} aria-labelledby="data-source-heading">
        <div className={styles.surfaceHeading}><h2 id="data-source-heading">Data source</h2><span>Display preference</span></div>
        <div className={styles.inset + " " + styles.settingRow}>
          <div>
            <strong>Enable demo mode</strong>
            <p>Show sample queue activity shaped by the cafeteria profile. Demo data stays in this browser; {config.mode === "simulation" ? "simulation" : "live"} records are shown when this is off.</p>
          </div>
          <button type="button" className={styles.toggle} role="switch" aria-checked={demoEnabled}
            aria-label="Enable demo mode" onClick={() => onDemoChange(!demoEnabled)}><span /></button>
        </div>
      </section>
      <ProfileEditor profile={config.profile} onSaved={(profile) => onConfigChange({ ...config, profile })} />
      <UsersPanel />
    </div>
  );
}
