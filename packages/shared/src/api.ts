// Every surface reaches FastAPI through its own Next.js origin (`/api/*` rewrites),
// so the browser never needs the API host, CORS, or a build-time API URL.
export function apiUrl(path: string): string {
  return path;
}

export function apiFetch(path: string, init?: RequestInit): Promise<Response> {
  return fetch(apiUrl(path), { cache: "no-store", credentials: "same-origin", ...init });
}

export function postJson(path: string, body?: unknown): Promise<Response> {
  return apiFetch(path, {
    method: "POST",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

const configuredPoll = Number(process.env.NEXT_PUBLIC_POLL_INTERVAL_MS);
export const POLL_INTERVAL_MS = Number.isFinite(configuredPoll) && configuredPoll >= 1000 ? configuredPoll : 5000;
