import { AuthGate } from "@queuebrew/shared/auth";
import { TicketView } from "@queuebrew/shared/TicketView";

export default function AdminTicketPage() {
  return (
    <AuthGate role="admin" surface="Admin">
      <TicketView backHref="/" />
    </AuthGate>
  );
}
