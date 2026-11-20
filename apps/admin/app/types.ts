export type TrendPoint = { label: string; occupancy: number };
export type HeatCell = { day: string; hour: number; occupancy: number };
export type Prediction = {
  waitMinutes: number;
  recommendedStaff: number | null;
  validationMae: number | null;
  trainingSamples: number;
  trainedAt: string | null;
};
export type Dashboard = {
  occupancy: number;
  arrivals: number;
  departures: number;
  todayArrivals: number;
  recordedAt: string | null;
  dataSource: string;
  hasData: boolean;
  waitingTickets: number;
  prediction: Prediction | null;
  trend: TrendPoint[];
  heatmap: HeatCell[];
  notificationsEnabled: boolean;
  alertThreshold: number;
  now?: string;
};
export type PlanHour = {
  hour: number;
  arrivalRate: number;
  recommendedStaff: number | null;
  analyticalWaitMinutes: number | null;
  simulatedWaitMinutes: number | null;
};
export type Plan = {
  status: string;
  serviceSecondsMean: number | null;
  serviceSource?: "measured" | "profile";
  maxServers?: number;
  hours: PlanHour[];
  shifts: { startHour: number; endHour: number; staff: number }[];
};
