import { backend, passThrough } from "../../../../lib/backend";

export const dynamic = "force-dynamic";
export async function GET(request: Request) {
  return passThrough(await backend("/api/tickets/queue", {
    headers: { Authorization: request.headers.get("Authorization") ?? "" },
  }));
}
