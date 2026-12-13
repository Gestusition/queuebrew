import type { StationId } from "@queuebrew/shared/cafeteria";
import type { Action, StaffingSource, TodayPlan } from "@queuebrew/shared/today";

export type HeatCell = { day: string; hour: number; entries: number };
export type Estimate = {
  status: "ready" | "closed" | "unavailable";
  message: string | null;
  entriesToday: number;
  entriesLast15: number;
  entriesLast30: number;
  paidToday: number;
  waitMinutes: number | null;
  throughMinutes: number | null;
  fluidWaitMinutes: number | null;
  waitAlertMinutes: number;
  longWait: boolean;
  method: "model" | "calibrated";
  paceFactor: number | null;
  payRatio: number | null;
  paceNote: string | null;
  staff: Record<StationId, number>;
  staffSource: StaffingSource;
  outOfRange: string[];
  plan: TodayPlan;
  actions: Action[];
};
export type Dashboard = {
  hasData: boolean;
  lastEntryAt: string | null;
  dataSource: string;
  estimate: Estimate;
  exitsToday: number;
  heatmap: HeatCell[];
  now?: string;
};
export type CheckSummary = {
  count: number;
  measuredMinutes: number | null;
  estimateMinutes: number | null;
  maeMinutes: number | null;
  biasMinutes: number | null;
  calibratedMinutes: number | null;
  calibratedMaeMinutes: number | null;
  calibratedBiasMinutes: number | null;
};
export type ModelCheck = {
  mode: "live" | "simulation";
  historyDays: number;
  days: number;
  serviceMinutes: number;
  walkMinutes: number;
  payRatio: number | null;
  overall: CheckSummary;
  halfHours: (CheckSummary & { start: string })[];
  simulationMaeMinutes: number;
  modelError: string | null;
};
export type ShiftRow = { station: StationId; start: string; end: string; staff: number };
export type SuggestedSlot = {
  start: string;
  end: string;
  serving: number;
  payment: number;
  soup: number | null;
  main: number | null;
  expectedEntries: number;
  p90WaitMinutes: number;
  meetsTarget: boolean;
};
export type ShiftPlan = {
  date: string;
  today: string;
  mode: "live" | "simulation";
  source: Exclude<StaffingSource, "actual">;
  effectiveSource: StaffingSource;
  saved: boolean;
  rows: ShiftRow[];
  updatedAt: string | null;
  updatedBy: string | null;
  actual: {
    rows: ShiftRow[];
    updatedAt: string;
    confirmedAt: string | null;
    confirmedBy: string | null;
  } | null;
  previous: { date: string; rows: ShiftRow[] } | null;
  maxStaff: number;
  autoStaffing: boolean;
  suggestion: {
    rows: ShiftRow[];
    slots: SuggestedSlot[];
    targetMinutes: number;
    measured: boolean;
    expectedCustomers: number | null;
    customersFrom: number;
    sameWeekday: boolean;
  };
};
