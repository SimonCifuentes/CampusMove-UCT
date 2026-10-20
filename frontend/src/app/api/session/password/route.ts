import { cookies } from "next/headers";
import { NextRequest, NextResponse } from "next/server";
import { backend, COOKIE_NAME, requestOriginAllowed, responseBody, sessionCookieOptions } from "@/lib/server-api";

export async function POST(request: NextRequest) {
  if (!requestOriginAllowed(request)) return NextResponse.json({ detail: "Origen no permitido" }, { status: 403 });
  const token = (await cookies()).get(COOKIE_NAME)?.value;
  if (!token) return NextResponse.json({ detail: "Sesión requerida" }, { status: 401 });
  const response = await backend("auth/change-password", token, { method: "POST", body: await request.text() });
  if (!response.ok) return NextResponse.json(await responseBody(response), { status: response.status });
  const result = new NextResponse(null, { status: 204 });
  result.cookies.set(COOKIE_NAME, "", sessionCookieOptions(0));
  return result;
}
