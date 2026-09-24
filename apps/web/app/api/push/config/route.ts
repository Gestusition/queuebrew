import { backend, passThrough } from "../../../../lib/backend";

export const dynamic = "force-dynamic";
export async function GET() {
  return passThrough(await backend("/api/push/config"));
}
