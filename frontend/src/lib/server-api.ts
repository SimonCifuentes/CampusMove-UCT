import "server-only";

export const API_BASE = process.env.API_INTERNAL_URL || "http://127.0.0.1:8000";
export const COOKIE_NAME = "uct_session";

export function sessionCookieOptions(maxAge: number) {
  return {
    httpOnly: true,
    sameSite: "lax" as const,
    secure: (process.env.APP_ORIGIN || "http://localhost:3000").startsWith("https://"),
    path: "/",
    maxAge,
  };
}

export async function backend(path: string, token?: string, init?: RequestInit) {
  const headers = new Headers(init?.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init?.body) headers.set("Content-Type", "application/json");
  return fetch(`${API_BASE}/api/v1/${path}`, { ...init, headers, cache: "no-store" });
}

export async function responseBody(response: Response) {
  const text = await response.text();
  try { return text ? JSON.parse(text) : null; }
  catch { return { detail: text || "Respuesta inesperada del servidor" }; }
}

export function requestOriginAllowed(request: Request) {
  const origin = request.headers.get("origin");
  if (origin) {
    return origin === new URL(request.url).origin || origin === process.env.APP_ORIGIN;
  }
  return request.headers.get("sec-fetch-site") !== "cross-site";
}
