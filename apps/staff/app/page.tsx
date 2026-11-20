import { AuthGate } from "@queuebrew/shared/auth";
import { StaffConsole } from "@queuebrew/shared/StaffConsole";

export default function StaffPage() {
  return (
    <AuthGate role="staff" surface="Staff">
      <StaffConsole />
    </AuthGate>
  );
}
