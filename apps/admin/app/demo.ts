import { type CafeteriaProfile, profileHours, WEEKDAYS } from "@queuebrew/shared/cafeteria";
import type { Dashboard, HeatCell, ModelCheck } from "./types";

function minutesOf(clock: string): number {
  const [hours, minutes] = clock.split(":").map(Number);
  return hours * 60 + minutes;
}

// Share of the day's customers expected to enter within each clock hour.
export function hourlyArrivalShare(profile: CafeteriaProfile, hour: number): number {
  const total = profile.arrivalIntervals.reduce((sum, interval) => sum + interval.weight, 0);
  if (!total) return 0;
  let share = 0;
  for (const interval of profile.arrivalIntervals) {
    const start = minutesOf(interval.start);
    const end = minutesOf(interval.end);
    const overlap = Math.max(0, Math.min(end, (hour + 1) * 60) - Math.max(start, hour * 60));
    share += interval.weight / total * overlap / (end - start);
  }
  return share;
}

function customersOn(profile: CafeteriaProfile, date: Date): number {
  return profile.dailyCustomers[WEEKDAYS[(date.getDay() + 6) % 7]];
}

function isoDay(date: Date): string {
  return [date.getFullYear(), String(date.getMonth() + 1).padStart(2, "0"), String(date.getDate()).padStart(2, "0")].join("-");
}

// Browser-only sample data shaped by the cafeteria profile. It is never sent to the API.
export function demoDashboard(profile: CafeteriaProfile): Dashboard {
  const heatmap: HeatCell[] = [];
  for (let daysAgo = 29; daysAgo >= 0; daysAgo--) {
    const date = new Date();
    date.setDate(date.getDate() - daysAgo);
    const customers = customersOn(profile, date);
    if (!customers) continue;
    const trend = daysAgo < 7 ? 1.06 : 0.94;
    for (const hour of profileHours(profile)) {
      const expected = customers * hourlyArrivalShare(profile, hour) * trend;
      const entries = Math.max(0, Math.round(expected * (1 + 0.08 * Math.sin(daysAgo * 1.7 + hour))));
      if (entries) heatmap.push({ day: isoDay(date), hour, entries });
    }
  }
  const today = heatmap.filter((cell) => cell.day === heatmap.at(-1)?.day);
  const entriesToday = today.slice(0, Math.ceil(today.length / 2)).reduce((sum, cell) => sum + cell.entries, 0);
  return {
    hasData: true,
    lastEntryAt: new Date().toISOString(),
    dataSource: "demo",
    estimate: {
      status: "ready",
      message: null,
      entriesToday,
      entriesLast15: 41,
      entriesLast30: 86,
      paidToday: Math.round(entriesToday * 0.93),
      waitMinutes: 6.4,
      throughMinutes: 7.5,
      fluidWaitMinutes: 5.8,
      waitAlertMinutes: profile.waitAlertMinutes,
      longWait: 6.4 >= profile.waitAlertMinutes,
      method: "calibrated",
      basis: "learned",
      paceFactor: 0.92,
      payRatio: 0.96,
      paceNote: null,
      staff: { serving: 4, payment: 2 },
      staffSource: "auto",
      plan: {
        date: new Date().toISOString().slice(0, 10),
        isToday: true,
        source: "auto",
        needed: { serving: 4, payment: 2, ratePerMinute: 6.2, p90WaitMinutes: 8.1, meetsTarget: true },
        measured: true,
        customersFrom: 3,
        expectedCustomers: 500,
        expectedToday: 500,
        expectedSoFar: Math.round(entriesToday * 0.95),
        entriesSoFar: entriesToday,
        now: { serving: 4, payment: 2 },
        next: { at: "12:30", inMinutes: 12, serving: 4, payment: 1 },
        slots: [
          { start: "11:30", end: "12:00", suggestedServing: 2, suggestedPayment: 1, serving: 2, payment: 1, expectedEntries: 97, entries: 101, suggestedWaitMinutes: 4.1, current: false },
          { start: "12:00", end: "12:30", suggestedServing: 4, suggestedPayment: 2, serving: 4, payment: 2, expectedEntries: 205, entries: 156, suggestedWaitMinutes: 8, current: true },
          { start: "12:30", end: "13:00", suggestedServing: 4, suggestedPayment: 1, serving: 4, payment: 1, expectedEntries: 105, entries: null, suggestedWaitMinutes: 9.6, current: false },
          { start: "13:00", end: "13:30", suggestedServing: 2, suggestedPayment: 1, serving: 2, payment: 1, expectedEntries: 57, entries: null, suggestedWaitMinutes: 1.1, current: false },
        ],
      },
      actions: [{ kind: "change", at: "12:30", inMinutes: 12, serving: 4, payment: 1, fromServing: 4, fromPayment: 2 }],
      outOfRange: [],
    },
    exitsToday: Math.round(entriesToday * 0.7),
    heatmap,
  };
}

export function demoModelCheck(): ModelCheck {
  const row = (start: string, count: number, measured: number, model: number, calibrated: number) => ({
    start, count, measuredMinutes: measured, estimateMinutes: model, maeMinutes: Math.abs(model - measured) + 0.5,
    biasMinutes: model - measured, calibratedMinutes: calibrated, calibratedMaeMinutes: Math.abs(calibrated - measured) + 0.4,
    calibratedBiasMinutes: calibrated - measured,
  });
  const halfHours = [row("11:30", 34, 1.1, 1.3, 1.2), row("12:00", 58, 7.9, 6.2, 7.5), row("12:30", 41, 6.3, 5.1, 6.0), row("13:00", 22, 1.4, 1.5, 1.4)];
  return {
    mode: "live",
    historyDays: 30,
    days: 3,
    serviceMinutes: 0.8,
    walkMinutes: 0.33,
    payRatio: 0.96,
    overall: {
      count: 155, measuredMinutes: 4.9, estimateMinutes: 4.2, maeMinutes: 1.6, biasMinutes: -0.7,
      calibratedMinutes: 4.7, calibratedMaeMinutes: 1.1, calibratedBiasMinutes: -0.2,
    },
    halfHours,
    simulationMaeMinutes: 0.503,
    modelError: null,
  };
}
