import { backend, passThrough } from "../../../../lib/backend";

export const dynamic = "force-dynamic";
export async function GET(_: Request, context: { params: Promise<{ id: string }> }) {
  const { id } = await context.params;
  if (!/^[0-9a-fA-F-]{36}$/.test(id)) return new Response("Invalid ticket", { status: 400 });
  return passThrough(await backend(`/api/tickets/${id}`));
}
