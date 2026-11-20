import { type CafeteriaProfile, profileHours, WEEKDAYS } from "@queuebrew/shared/cafeteria";
import type { Dashboard, HeatCell, Plan } from "./types";

function minutesOf(clock: string): number {
  const [hours, minutes] = clock.split(":").map(Number);
  return hours * 60 + minutes;
}

// Share of the day's customers expected to arrive within each clock hour.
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

function averageServiceSeconds(profile: CafeteriaProfile): number {
  return Math.max(...profile.stations.map((station) =>
    station.wetServiceSeconds === null
      ? station.serviceSeconds
      : station.serviceSeconds * (1 - profile.wetShare) + station.wetServiceSeconds * profile.wetShare));
}

// Browser-only sample data shaped by the cafeteria profile. It is never sent to the API.
export function demoDashboard(profile: CafeteriaProfile): Dashboard {
  const hours = profileHours(profile);
  const peakShare = Math.max(...hours.map((hour) => hourlyArrivalShare(profile, hour)), 0.0001);
  const peakOccupancy = Math.round(profile.occupancyAlertThreshold * 1.05);
  const heatmap: HeatCell[] = [];
  let busiestDay = 1;
  for (let daysAgo = 29; daysAgo >= 0; daysAgo--) {
    const date = new Date();
    date.setDate(date.getDate() - daysAgo);
    busiestDay = Math.max(busiestDay, customersOn(profile, date));
  }
  for (let daysAgo = 29; daysAgo >= 0; daysAgo--) {
    const date = new Date();
    date.setDate(date.getDate() - daysAgo);
    const customers = customersOn(profile, date);
    if (!customers) continue;
    const day = [date.getFullYear(), String(date.getMonth() + 1).padStart(2, "0"), String(date.getDate()).padStart(2, "0")].join("-");
    const trend = daysAgo < 7 ? 1.08 : 0.92;
    for (const hour of hours) {
      const shape = hourlyArrivalShare(profile, hour) / peakShare;
      const occupancy = Math.max(1, Math.round(peakOccupancy * shape * customers / busiestDay * trend + 2 * Math.cos(daysAgo * 0.9 + hour)));
      heatmap.push({ day, hour, occupancy });
    }
  }
  const today = heatmap.at(-1)?.day;
  const todayCells = heatmap.filter((cell) => cell.day === today);
  const current = todayCells[Math.floor(todayCells.length / 2)]?.occupancy ?? peakOccupancy;
  return {
    occupancy: current,
    arrivals: 18,
    departures: 12,
    todayArrivals: customersOn(profile, new Date()) || busiestDay,
    recordedAt: new Date().toISOString(),
    dataSource: "demo",
    hasData: true,
    waitingTickets: 4,
    prediction: {
      waitMinutes: current * averageServiceSeconds(profile) / 60,
      recommendedStaff: Math.min(profile.maxServers, 2),
      validationMae: 1.5,
      trainingSamples: 380,
      trainedAt: new Date().toISOString(),
    },
    trend: todayCells.map((cell) => ({ label: `${String(cell.hour).padStart(2, "0")}:00`, occupancy: cell.occupancy })),
    heatmap,
    notificationsEnabled: false,
    alertThreshold: profile.occupancyAlertThreshold,
  };
}

export function demoPlan(profile: CafeteriaProfile): Plan {
  const serviceSeconds = averageServiceSeconds(profile);
  const servicePerHour = 3600 / serviceSeconds;
  const customers = Math.max(...Object.values(profile.dailyCustomers));
  const rows = profileHours(profile).map((hour) => {
    const arrivalRate = customers * hourlyArrivalShare(profile, hour);
    const staff = Math.min(profile.maxServers, Math.max(1, Math.ceil(arrivalRate / servicePerHour / profile.maxUtilization)));
    const utilization = arrivalRate / (staff * servicePerHour);
    const wait = utilization > 0 ? Math.min(profile.targetWaitMinutes, 60 * utilization / (staff * servicePerHour * (1 - Math.min(utilization, 0.95)))) : 0;
    return {
      hour,
      arrivalRate,
      recommendedStaff: staff,
      analyticalWaitMinutes: wait,
      simulatedWaitMinutes: wait * 1.08,
    };
  });
  const shifts: Plan["shifts"] = [];
  for (const row of rows) {
    const last = shifts.at(-1);
    if (last && last.staff === row.recommendedStaff && last.endHour === row.hour) last.endHour = row.hour + 1;
    else shifts.push({ startHour: row.hour, endHour: row.hour + 1, staff: row.recommendedStaff });
  }
  return { status: "ready", serviceSecondsMean: serviceSeconds, maxServers: profile.maxServers, hours: rows, shifts };
}
