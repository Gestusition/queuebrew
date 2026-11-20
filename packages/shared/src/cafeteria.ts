"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "./api";

export type Period = { label: string; startHour: number; endHour: number };
export type ArrivalInterval = { start: string; end: string; weight: number };
export type Station = { id: string; name: string; servers: number; serviceSeconds: number; wetServiceSeconds: number | null };
export type Weekday = "monday" | "tuesday" | "wednesday" | "thursday" | "friday" | "saturday" | "sunday";
export const WEEKDAYS: Weekday[] = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];

export type CafeteriaProfile = {
  name: string;
  timezone: string;
  openHour: number;
  closeHour: number;
  periods: Period[];
  arrivalIntervals: ArrivalInterval[];
  dailyCustomers: Record<Weekday, number>;
  wetShare: number;
  menuCategories: string[];
  stations: Station[];
  occupancyAlertThreshold: number;
  targetWaitMinutes: number;
  maxUtilization: number;
  maxServers: number;
  sensorMissRate: number;
  sensorDoubleCountRate: number;
};

export type DataMode = "live" | "simulation";
export type AppConfig = { profile: CafeteriaProfile; mode: DataMode };

export function titleCase(value: string): string {
  return value.replace(/-/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export function hourLabel(hour: number): string {
  return `${String(hour).padStart(2, "0")}:00`;
}

export function profileHours(profile: CafeteriaProfile): number[] {
  return Array.from({ length: Math.max(0, profile.closeHour - profile.openHour) }, (_, index) => profile.openHour + index);
}

export function useAppConfig(): [AppConfig | null, (next: AppConfig) => void] {
  const [config, setConfig] = useState<AppConfig | null>(null);
  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const response = await apiFetch("/api/config");
        if (response.ok && active) setConfig(await response.json());
      } catch {
        if (active) window.setTimeout(() => void load(), 5000);
      }
    }
    void load();
    return () => { active = false; };
  }, []);
  return [config, setConfig];
}
