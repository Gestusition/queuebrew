import { backend, passThrough } from "../../../lib/backend";

export async function POST(request: Request) {
  return passThrough(await backend("/api/tickets", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: await request.text(),
  }));
}
