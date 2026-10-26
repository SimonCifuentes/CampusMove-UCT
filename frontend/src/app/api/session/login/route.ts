import { NextRequest, NextResponse } from "next/server";
import { backend, responseBody, COOKIE_NAME, requestOriginAllowed, sessionCookieOptions } from "@/lib/server-api";

export async function POST(request: NextRequest) {
  if (!requestOriginAllowed(request)) return NextResponse.json({ detail: "Origen no permitido" }, { status: 403 });
  const credentials = await request.json();
  const response = await backend("auth/login", undefined, { method: "POST", body: JSON.stringify(credentials) });
  const payload = await responseBody(response);
  if (!response.ok) return NextResponse.json(payload, { status: response.status });
  const userResponse = await backend("auth/me", payload.access_token);
  const user = await responseBody(userResponse);
  if (!userResponse.ok) return NextResponse.json(user, { status: userResponse.status });
  const result = NextResponse.json(user);
  result.cookies.set(COOKIE_NAME, payload.access_token, sessionCookieOptions(credentials.remember_me === true ? payload.expires_in : undefined));
  return result;
}
