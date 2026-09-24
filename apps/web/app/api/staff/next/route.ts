import { backend, passThrough } from "../../../../lib/backend";

export async function POST(request: Request) {
  return passThrough(await backend("/api/tickets/next", {
    method: "POST",
    headers: { Authorization: request.headers.get("Authorization") ?? "" },
  }));
}
