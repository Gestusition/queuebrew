import { backend, passThrough } from "../../../../../lib/backend";

export async function POST(request: Request, context: { params: Promise<{ id: string }> }) {
  const { id } = await context.params;
  if (!/^[0-9a-fA-F-]{36}$/.test(id)) return new Response("Invalid ticket", { status: 400 });
  return passThrough(await backend(`/api/tickets/${id}/subscription`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: await request.text(),
  }));
}
