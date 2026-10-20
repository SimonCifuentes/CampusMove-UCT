import { cookies } from "next/headers";
import { NextRequest, NextResponse } from "next/server";
import { backend, COOKIE_NAME, requestOriginAllowed } from "@/lib/server-api";

type Context = { params: Promise<{ path: string[] }> };

async function proxy(request: NextRequest, { params }: Context) {
  const method = request.method;
  if (method !== "GET" && !requestOriginAllowed(request)) {
    return NextResponse.json({ detail: "Origen no permitido" }, { status: 403 });
  }
  const token = (await cookies()).get(COOKIE_NAME)?.value;
  if (!token) return NextResponse.json({ detail: "Sesión requerida" }, { status: 401 });
  const { path } = await params;
  const target = `${path.map(encodeURIComponent).join("/")}${request.nextUrl.search}`;
  const response = await backend(target, token, {
    method,
    headers: request.headers.has("last-event-id")
      ? { "Last-Event-ID": request.headers.get("last-event-id")! }
      : undefined,
    body: method === "GET" || method === "HEAD" ? undefined : await request.text(),
  });
  if (response.headers.get("content-type")?.includes("text/event-stream") && response.body) {
    return new NextResponse(response.body, { status: response.status, headers: {
      "Content-Type": "text/event-stream", "Cache-Control": "no-cache", "Connection": "keep-alive",
    } });
  }
  const result = new NextResponse(response.status === 204 ? null : await response.text(), {
    status: response.status,
    headers: { "Content-Type": response.headers.get("content-type") || "application/json" },
  });
  if (response.status === 401) result.cookies.set(COOKIE_NAME, "", { path: "/", maxAge: 0 });
  return result;
}

export const GET = proxy;
export const POST = proxy;
export const PUT = proxy;
export const PATCH = proxy;
export const DELETE = proxy;
