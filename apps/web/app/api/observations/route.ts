import { backend, passThrough } from "../../../lib/backend";

export async function POST(request: Request) {
  return passThrough(await backend("/api/observations", {
    method: "POST",
    headers: {
      "Authorization": request.headers.get("Authorization") ?? "",
      "Content-Type": "application/json",
    },
    body: await request.text(),
  }));
}
