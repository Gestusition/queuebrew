import { AuthGate } from "@queuebrew/shared/auth";
import { StaffConsole } from "@queuebrew/shared/StaffConsole";

export default function AdminStaffPage() {
  return (
    <AuthGate role="admin" surface="Admin">
      <StaffConsole backHref="/" />
    </AuthGate>
  );
}
