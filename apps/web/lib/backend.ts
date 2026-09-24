export async function backend(path: string, init?: RequestInit): Promise<Response> {
  try {
    return await fetch(`${process.env.API_URL ?? "http://localhost:8080"}${path}`, {
      ...init,
      cache: "no-store",
      signal: AbortSignal.timeout(8000),
    });
  } catch {
    return new Response(JSON.stringify({ error: "QueueBrew API unavailable" }), {
      status: 503,
      headers: { "Content-Type": "application/json" },
    });
  }
}

export async function passThrough(response: Response): Promise<Response> {
  const headers = new Headers({
    "Content-Type": response.headers.get("Content-Type") ?? "application/json",
    "Cache-Control": "no-store",
  });
  const disposition = response.headers.get("Content-Disposition");
  if (disposition) headers.set("Content-Disposition", disposition);
  return new Response(await response.arrayBuffer(), { status: response.status, headers });
}
