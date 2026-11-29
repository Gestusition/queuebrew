"use client";

import type { CafeteriaProfile, StationId } from "./cafeteria";
import styles from "./today.module.css";

export type Staffing = Record<StationId, number>;
export type PlanSlot = {
  start: string;
  end: string;
  suggestedServing: number;
  suggestedPayment: number;
  soup: number | null;
  main: number | null;
  serving: number;
  payment: number;
  expectedEntries: number;
  entries: number | null;
  suggestedWaitMinutes: number;
  current: boolean;
};
export type TodayPlan = {
  date: string;
  isToday: boolean;
  source: "manual" | "auto" | "usual";
  needed: (Staffing & { ratePerMinute: number; p90WaitMinutes: number; meetsTarget: boolean }) | null;
  measured: boolean;
  customersFrom: number;
  expectedCustomers: number | null;
  expectedToday: number | null;
  expectedSoFar: number;
  entriesSoFar: number;
  now: Staffing;
  next: (Staffing & { at: string; inMinutes: number }) | null;
  slots: PlanSlot[];
};
export type Action =
  | { kind: "addNow"; serving: number; payment: number; fromServing: number; fromPayment: number; ratePerMinute: number }
  | { kind: "longWait"; waitMinutes: number; station: StationId }
  | { kind: "change"; at: string; inMinutes: number; serving: number; payment: number; fromServing: number; fromPayment: number }
  | { kind: "busier"; percent: number; entries: number; expected: number }
  | { kind: "quiet"; entries: number; expected: number }
  | { kind: "slower"; percent: number }
  | (PlanSlot & { kind: "understaffed"; date: string; isToday: boolean })
  | { kind: "nextDay"; date: string; expectedCustomers: number; source: "manual" | "auto" | "usual"; rows: { station: StationId; start: string; end: string; staff: number }[] };

function names(profile: CafeteriaProfile | null) {
  const name = (id: StationId, fallback: string) => profile?.stations.find((station) => station.id === id)?.name ?? fallback;
  return { serving: name("serving", "Serving counter"), payment: name("payment", "Payment") };
}

function changeText(from: number, to: number, station: string): string | null {
  if (from === to) return null;
  return `${station} ${from} to ${to}`;
}

export function actionText(action: Action, profile: CafeteriaProfile | null): { title: string; detail: string; urgent: boolean } {
  const station = names(profile);
  switch (action.kind) {
    case "longWait":
      return {
        title: `Long wait: about ${Math.round(action.waitMinutes)} min`,
        detail: `Send one more person to the ${station[action.station].toLowerCase()}, where the line is slowest now.`,
        urgent: true,
      };
    case "addNow": {
      const parts = [changeText(action.fromServing, action.serving, station.serving), changeText(action.fromPayment, action.payment, station.payment)]
        .filter(Boolean).join(", ");
      return {
        title: `Add people now: ${parts}`,
        detail: `The door counter measured ${action.ratePerMinute} people a minute over the last 15 minutes; with the staff now the wait will pass the alert.`,
        urgent: true,
      };
    }
    case "change": {
      const parts = [changeText(action.fromServing, action.serving, station.serving), changeText(action.fromPayment, action.payment, station.payment)]
        .filter(Boolean).join(", ");
      return {
        title: `At ${action.at}, in ${action.inMinutes} min: ${parts}`,
        detail: action.serving + action.payment > action.fromServing + action.fromPayment
          ? "Have the extra people ready before the rush starts."
          : "The extra people can go back to the kitchen then.",
        urgent: false,
      };
    }
    case "busier":
      return {
        title: `${action.percent}% more people than expected so far`,
        detail: `${action.entries} came in by now, ${action.expected} were expected. Keep an extra person close in case the wait grows.`,
        urgent: false,
      };
    case "quiet":
      return {
        title: "Far fewer entries than expected",
        detail: `${action.entries} counted, ${action.expected} expected by now. Check that the door counter is connected.`,
        urgent: true,
      };
    case "understaffed":
      return {
        title: `The saved plan is short from ${action.start}${action.isToday ? "" : ` on ${dayName(action.date)}`}`,
        detail: `Suggested ${station.serving} ${action.suggestedServing} and ${station.payment} ${action.suggestedPayment}; the plan has ${action.serving} and ${action.payment}. Add people in Shifts or use the automatic plan.`,
        urgent: true,
      };
    case "nextDay": {
      const day = new Date(`${action.date}T12:00:00`).toLocaleDateString("en", { weekday: "long", month: "short", day: "numeric" });
      const changes = action.rows.map((row) => `${station[row.station]} ${row.staff} from ${row.start} to ${row.end}`).join("; ");
      return {
        title: `Next service: ${day}, about ${action.expectedCustomers} customers from measured days`,
        detail: changes
          ? `${action.source === "manual" ? "Saved plan" : "Plan"}: ${changes}. The usual staff the rest of the day.`
          : "The usual staff are enough all day.",
        urgent: false,
      };
    }
    case "slower":
      return {
        title: `The line moves ${action.percent}% slower than usual today`,
        detail: "Payment done presses show the slower pace; the estimate already allows for it.",
        urgent: false,
      };
  }
}

export function dayName(date: string): string {
  return new Date(`${date}T12:00:00`).toLocaleDateString("en", { weekday: "long", month: "short", day: "numeric" });
}

export function ActionList({ actions, profile, empty }: { actions: Action[]; profile: CafeteriaProfile | null; empty?: string }) {
  if (!actions.length) return empty ? <p className={styles.calm}>{empty}</p> : null;
  return (
    <ul className={styles.actions} aria-label="What to do now">
      {actions.map((action, index) => {
        const text = actionText(action, profile);
        return (
          <li key={`${action.kind}-${index}`} className={styles.action} data-urgent={text.urgent}>
            <strong>{text.title}</strong>
            <span>{text.detail}</span>
          </li>
        );
      })}
    </ul>
  );
}

export function StaffingLine({ plan, profile }: { plan: TodayPlan; profile: CafeteriaProfile | null }) {
  const station = names(profile);
  return (
    <p className={styles.staffing}>
      <span>Now: <strong>{station.serving} {plan.now.serving}</strong>, <strong>{station.payment} {plan.now.payment}</strong></span>
      {plan.next && <span>Next at {plan.next.at}: {station.serving} {plan.next.serving}, {station.payment} {plan.next.payment}</span>}
    </p>
  );
}

export function PlanTable({ plan, profile }: { plan: TodayPlan; profile: CafeteriaProfile | null }) {
  const station = names(profile);
  return (
    <div className={styles.tableScroll}>
      <table className={styles.table}>
        <thead>
          <tr>
            <th>Time</th><th>{station.serving} needed</th><th>{station.payment} needed</th><th>Plan in force</th><th>Expected entries</th>
            {plan.isToday && <th>Entries so far</th>}<th>Wait, 90% under</th>
          </tr>
        </thead>
        <tbody>{plan.slots.map((slot) => (
          <tr key={slot.start} data-current={slot.current} aria-current={slot.current ? "time" : undefined}>
            <td>{slot.start} to {slot.end}{slot.current ? " (now)" : ""}</td>
            <td>{slot.suggestedServing}{slot.soup !== null && slot.main !== null
              ? ` (${slot.soup} soup and side, ${slot.main} main)`
              : slot.suggestedServing === 1 ? " (serves all items)" : ""}</td>
            <td>{slot.suggestedPayment}</td>
            <td>{slot.serving === slot.suggestedServing && slot.payment === slot.suggestedPayment ? "Same" : `${slot.serving} / ${slot.payment}`}</td>
            <td>{slot.expectedEntries}</td>
            {plan.isToday && <td>{slot.entries ?? "Not yet"}</td>}
            <td>{slot.suggestedWaitMinutes.toFixed(1)} min</td>
          </tr>
        ))}</tbody>
      </table>
    </div>
  );
}
