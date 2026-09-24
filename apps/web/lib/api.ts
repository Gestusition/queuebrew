const baseUrl = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8080").replace(/\/$/, "");

export function apiUrl(path: string): string {
  return `${baseUrl}${path}`;
}
