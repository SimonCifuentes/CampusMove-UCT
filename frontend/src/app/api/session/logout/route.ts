import { cookies } from "next/headers";
import { NextRequest, NextResponse } from "next/server";
import { backend, COOKIE_NAME, requestOriginAllowed, sessionCookieOptions } from "@/lib/server-api";

export async function POST(request: NextRequest) {
  if (!requestOriginAllowed(request)) return NextResponse.json({ detail: "Origen no permitido" }, { status: 403 });
  const token = (await cookies()).get(COOKIE_NAME)?.value;
  if (token) await backend("auth/logout", token, { method: "POST" }).catch(() => null);
  const response = new NextResponse(null, { status: 204 });
  response.cookies.set(COOKIE_NAME, "", sessionCookieOptions(0));
  return response;
}
