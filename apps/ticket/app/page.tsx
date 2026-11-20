import { AuthGate } from "@queuebrew/shared/auth";
import { TicketView } from "@queuebrew/shared/TicketView";

export default function TicketPage() {
  return (
    <AuthGate role="student" surface="Ticket">
      <TicketView />
    </AuthGate>
  );
}
