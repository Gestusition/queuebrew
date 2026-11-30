"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "./api";

export type Period = { label: string; startHour: number; endHour: number };
export type ArrivalInterval = { start: string; end: string; weight: number };
export type StationId = "serving" | "payment";
export const STATION_IDS: StationId[] = ["serving", "payment"];
export type Task = { id: "soup" | "side" | "main" | "payment"; name: string; seconds: number; sdSeconds: number };
export type Station = { id: StationId; name: string; staff: number; tasks: Task[] };
export type Weekday = "monday" | "tuesday" | "wednesday" | "thursday" | "friday" | "saturday" | "sunday";
export const WEEKDAYS: Weekday[] = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];

export type CafeteriaProfile = {
  name: string;
  timezone: string;
  openTime: string;
  closeTime: string;
  periods: Period[];
  arrivalIntervals: ArrivalInterval[];
  dailyCustomers: Record<Weekday, number>;
  stations: Station[];
  waitAlertMinutes: number;
  walkSeconds: number;
  autoStaffing: boolean;
  autoDailyCustomers: boolean;
  autoArrivalPattern: boolean;
  sensorMissRate: number;
  sensorDoubleCountRate: number;
};

export type DataMode = "live" | "simulation";
export type Measured = {
  days: number;
  dailyCustomers: Partial<Record<Weekday, number>>;
  daysPerWeekday: Partial<Record<Weekday, number>>;
  arrivalShares: number[] | null;
};
// `profile` is in effect (measured values where automatic); `stored` is what admins edit.
export type AppConfig = { profile: CafeteriaProfile; stored: CafeteriaProfile; measured: Measured; mode: DataMode };

export function titleCase(value: string): string {
  return value.replace(/-/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export function hourLabel(hour: number): string {
  return `${String(hour).padStart(2, "0")}:00`;
}

export function profileHours(profile: CafeteriaProfile): number[] {
  const [openHour] = profile.openTime.split(":").map(Number);
  const [closeHour, closeMinute] = profile.closeTime.split(":").map(Number);
  const lastHour = closeMinute ? closeHour + 1 : closeHour;
  return Array.from({ length: Math.max(0, lastHour - openHour) }, (_, index) => openHour + index);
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

// Estimated wait for display: seconds under a minute, one decimal under ten minutes.
export function formatWait(minutes: number): string {
  if (minutes < 1) return `${Math.round(minutes * 60)} s`;
  if (minutes < 10) return `${(Math.round(minutes * 10) / 10).toFixed(1)} min`;
  return `${Math.round(minutes)} min`;
}
