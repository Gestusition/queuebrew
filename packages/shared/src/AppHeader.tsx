import { Coffee } from "@phosphor-icons/react/dist/ssr";
import type { ReactNode } from "react";
import styles from "./header.module.css";

export type HeaderBadge = { label: string; tone: "live" | "demo" | "simulation" | "offline" };

export function AppHeader({ surface, homeHref = "/", badge, children }: {
  surface: string;
  homeHref?: string;
  badge?: HeaderBadge | null;
  children?: ReactNode;
}) {
  return (
    <header className={styles.header}>
      <div className={styles.inner}>
        <div className={styles.identity}>
          <a className={styles.brand} href={homeHref}>
            <Coffee size={22} weight="bold" className={styles.brandIcon} aria-hidden="true" />
            QueueBrew
          </a>
          <span className={styles.slash} aria-hidden="true">/</span>
          <strong className={styles.surface}>{surface}</strong>
          {badge && <span className={styles.badge} data-tone={badge.tone}>{badge.label}</span>}
        </div>
        <div className={styles.actions}>{children}</div>
      </div>
    </header>
  );
}
